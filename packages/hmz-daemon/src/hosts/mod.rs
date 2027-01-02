//! The hosts this daemon holds, and the epic subscriptions attached to them.
//!
//! Each host is a runner, a process of its own that outlives the daemon: started here, or left
//! running by a daemon before this one, and reached down the link it dialled to `daemon.sock`
//! and turned into one by `runners.hello`. A client never reaches a host: each subscription it
//! opens is a frontend this daemon attaches to the host for it, whose messages come back up the
//! link tagged with the subscription.

mod attempts;
mod following;
mod hosted;
mod outlasting;
mod rewinding;
mod sockets;
mod starting;
mod stopping;
mod subscription;
#[cfg(test)]
mod tests;

use std::collections::{HashMap, HashSet, VecDeque};
use std::path::PathBuf;
use std::sync::{Arc, Mutex, OnceLock};
use std::time::Duration;

use futures_util::future::join_all;
use serde_json::Value;
use tokio::sync::{Notify, oneshot, watch};
use tokio::time::Instant;

use crate::lifecycle::logs;
use crate::places::Places;
use crate::rpc::RpcError;
use crate::session::{Session, lock};

use hosted::ANSWERING;

pub use attempts::{Handing, checked};
pub use following::{Conversations, Left, Records, Settling};
pub use hosted::{CLOSED, Hosted};
pub use rewinding::Rewinding;
use rewinding::{Hold, Over};
pub use sockets::{DAEMON, left as sockets_left, whose};
use starting::Owed;
pub(crate) use starting::myself;
pub use starting::{exists, holding, recorded, running};
pub use subscription::Subscription;

/// How long a daemon coming up waits for the runners left running to dial it again.
const REDIALLING: Duration = Duration::from_secs(3);
/// How many hosts that went are kept as they last stood, where nobody asks.
const LEFT: usize = 200;

const WENT_AWAY: &str = "the host went away";

pub type Key = (String, String);

type Started = watch::Receiver<Option<Result<Arc<Hosted>, RpcError>>>;

#[derive(Default)]
struct State {
    held: Vec<Arc<Hosted>>,
    starting: HashMap<Key, Started>,
    /// Every slot of a chat or an `hmz run` whose host has gone, which is not started again.
    gone: HashSet<Key>,
    /// How each host that has gone stood as it went, until [`Hosts::left`] is asked.
    left: VecDeque<(Key, Value)>,
    /// The runners kept out by the version of the protocol they speak, by their records: the pid
    /// of each, and when it started.
    refused: HashMap<PathBuf, (Value, Value)>,
    /// The runner each record's host is waited for from, as it is started.
    waiting: HashMap<PathBuf, oneshot::Sender<Arc<Hosted>>>,
    /// Every start of an epic reserved, by workspace and what it is called: whose it is, and
    /// whether it is being handed to the host.
    attempts: HashMap<Key, (Arc<Subscription>, bool)>,
    /// Every runner whose record could be neither removed nor emptied, by that and what it says of
    /// it: killed and settled already, though it reads as neither.
    settled: HashSet<(PathBuf, Option<i64>, String)>,
    /// What dead runners left that is still to be settled, by workspace: one task sees to those
    /// of each, and is told of another that joins them.
    unsettled: HashMap<String, (Vec<Owed>, Arc<Notify>)>,
    /// Every rewind going, which each host taken on meanwhile is told of.
    holds: Vec<Hold>,
    /// Those over since, which a host that dials again may be waiting for still.
    over: Over,
    ever: bool,
    /// Whether this daemon is going, and leaves every runner to the next one.
    releasing: bool,
    since: Option<Instant>,
}

/// Every host this daemon took on, by workspace and slot.
pub struct Hosts {
    places: Places,
    state: Mutex<State>,
    /// The rewinds that flows are at, by the name of each, and the host each is of.
    rewinding: Mutex<HashMap<String, (Arc<Hosted>, Rewinding)>>,
    ai: OnceLock<Arc<dyn Conversations>>,
    settling: Mutex<Option<Arc<dyn Settling>>>,
}

/// How each of some hosts stands, all asked at once.
pub async fn stand(hosts: &[Arc<Hosted>]) -> Vec<Value> {
    join_all(hosts.iter().map(|one| one.status())).await
}

impl Hosts {
    pub fn new(places: Places) -> Arc<Self> {
        Arc::new(Self {
            places,
            state: Mutex::default(),
            rewinding: Mutex::default(),
            ai: OnceLock::new(),
            settling: Mutex::default(),
        })
    }

    /// Has the hosts of Ai-chan's conversations started and followed by this: until it is said,
    /// there is no such conversation.
    pub fn converses(&self, ai: Arc<dyn Conversations>) {
        let _ = self.ai.set(ai);
    }

    /// Has what a dead runner left settled by this: until it is said, that is tried again.
    pub fn settled_by(&self, settling: Arc<dyn Settling>) {
        *lock(&self.settling) = Some(settling);
    }

    pub fn listed(&self) -> Vec<Arc<Hosted>> {
        lock(&self.state).held.clone()
    }

    pub fn get(&self, workspace: &str, slot: &str) -> Option<Arc<Hosted>> {
        let state = lock(&self.state);
        state.find(workspace, slot).cloned()
    }

    /// Whether the host of a chat's or an `hmz run`'s slot has gone, not to come back.
    pub fn gone(&self, workspace: &str, slot: &str) -> bool {
        let key = (workspace.to_owned(), slot.to_owned());
        lock(&self.state).gone.contains(&key)
    }

    /// For how long no host has been held or started, or None while one is; and whether one
    /// ever was.
    pub fn alone(&self) -> (Option<Duration>, bool) {
        let state = lock(&self.state);
        let alone = state.held.is_empty() && state.starting.is_empty();
        let since = state.since.map_or(Duration::MAX, |one| one.elapsed());
        (alone.then_some(since), state.ever)
    }

    /// How each host that went since this was last asked stood as it went.
    pub fn left(&self) -> Vec<(Key, Value)> {
        std::mem::take(&mut lock(&self.state).left).into()
    }

    /// The host of a workspace and slot, started where none is; two who ask at once are
    /// answered the one. `chat:` or `exec:` alone is a new slot of that kind.
    pub async fn opened(
        self: &Arc<Self>,
        workspace: &str,
        slot: &str,
    ) -> Result<Arc<Hosted>, RpcError> {
        let slot = match slot {
            "chat:" | "exec:" => {
                let new = uuid::Uuid::new_v4().simple().to_string();
                format!("{slot}{}", &new[..12])
            }
            slot => slot.to_owned(),
        };
        let key = (workspace.to_owned(), slot.clone());
        let mut started = {
            let mut state = lock(&self.state);
            if let Some(held) = state.find(workspace, &slot) {
                return Ok(held.clone());
            }
            if slot.starts_with("ai:") && self.ai.get().is_none() {
                return Err(RpcError::not_found(format!(
                    "There is no Ai-chan conversation {slot}."
                )));
            }
            if state.gone.contains(&key) {
                return Err(RpcError::conflict(if slot.starts_with("chat:") {
                    "This chat has folded away."
                } else {
                    "This epic has ended."
                }));
            }
            if let Some(starting) = state.starting.get(&key) {
                starting.clone()
            } else {
                let (settles, starting) = watch::channel(None);
                state.starting.insert(key.clone(), starting.clone());
                let hosts = self.clone();
                let held = Starting(self.clone(), key.clone(), starting.clone());
                tokio::spawn(async move {
                    let _held = held;
                    let _ = settles.send(Some(hosts.comes_up(&key).await));
                });
                starting
            }
        };
        let said = started.wait_for(Option::is_some).await;
        said.map_err(|_| RpcError::internal("the host's start was given up"))?
            .clone()
            .expect("waited for")
    }

    /// Starts the host of a slot, and its conversation where it is Ai-chan's.
    async fn comes_up(self: &Arc<Self>, key: &Key) -> Result<Arc<Hosted>, RpcError> {
        let Some(ai) = self.ai.get().filter(|_| key.1.starts_with("ai:")) else {
            let said = self.starts(&key.0, &key.1, Vec::new()).await;
            return Ok(self.started(key, said)?.0);
        };
        let said = match ai.before(&key.0, &key.1).await {
            Ok(env) => self.starts(&key.0, &key.1, env).await,
            Err(why) => Err(why.into()),
        };
        if said.is_err() {
            ai.went(&key.1);
        }
        let (hosted, is_new) = self.started(key, said)?;
        if !is_new {
            // Followed since it dialled, by the conversation it has.
            return Ok(hosted);
        }
        // An older runner that dialled meanwhile holds its conversation still.
        let talks = if hosted.older {
            ai.again(&hosted).await
        } else {
            ai.after(&hosted).await
        };
        let Err(why) = talks else {
            return Ok(hosted);
        };
        if !hosted.older {
            hosted.stop();
        }
        Err(why
            .downcast::<RpcError>()
            .unwrap_or_else(|why| RpcError::conflict(format!("Ai-chan could not start: {why}"))))
    }

    /// Settles what those waiting on a start are answered, and whether the host is held only now.
    fn started(
        &self,
        key: &Key,
        said: anyhow::Result<Arc<Hosted>>,
    ) -> Result<(Arc<Hosted>, bool), RpcError> {
        let mut state = lock(&self.state);
        state.starting.remove(key);
        state.since = Some(Instant::now());
        match said {
            Err(why) => Err(match why.downcast::<RpcError>() {
                Ok(why) => why,
                Err(why) => RpcError::new(503, format!("The host could not be started: {why:#}")),
            }),
            // One that closed on its way here has gone already, with nothing to let go of.
            Ok(hosted) if hosted.peer.is_closed() => {
                Err(RpcError::new(503, "The host went as it came up."))
            }
            Ok(hosted) => {
                state.ever = true;
                let is_new = !state.held.iter().any(|one| Arc::ptr_eq(one, &hosted));
                if is_new {
                    state.held.push(hosted.clone());
                }
                Ok((hosted, is_new))
            }
        }
    }

    /// Takes on the runner a session is of, which said `runners.hello`: handed to whoever
    /// started it, or held from now on where nobody waits for it.
    pub fn hello(self: &Arc<Self>, session: &Session, said: &Value) -> Result<(), RpcError> {
        let Some(peer) = session.peer().cloned() else {
            return Err(RpcError::conflict(CLOSED));
        };
        let hosted = Arc::new(Hosted::new(&self.places, peer, said));
        let mut state = lock(&self.state);
        if let Some(held) = state.find(&hosted.workspace, &hosted.slot)
            && !held.peer.is_closed()
        {
            return Err(RpcError::conflict(format!(
                "The runner of {} {} is held here already.",
                hosted.workspace, hosted.slot
            )));
        }
        // Before anybody else can reach it: what it tells from now on is its own.
        let _ = session.runner.set(hosted.clone());
        for one in &mut state.holds {
            one.tells(&hosted);
        }
        state.over.tells(&hosted);
        state.ever = true;
        state.since = Some(Instant::now());
        let hosted = match state.waiting.remove(&hosted.record) {
            Some(waiting) => match waiting.send(hosted) {
                Ok(()) => return Ok(()),
                Err(hosted) => hosted,
            },
            None => hosted,
        };
        state.gone.remove(&hosted.key());
        state.held.push(hosted.clone());
        drop(state);
        if let Some(ai) = self.ai.get().filter(|_| hosted.is_ai()).cloned() {
            tokio::spawn(async move {
                if let Err(why) = ai.again(&hosted).await {
                    logs(format_args!("{} is not followed: {why:#}", hosted.slot));
                }
            });
        }
        Ok(())
    }

    /// Lets go of a host whose link has closed, and of every subscription to it.
    pub fn went(self: &Arc<Self>, hosted: &Arc<Hosted>) {
        if hosted.let_go.set(()).is_err() {
            return;
        }
        let (is_last, releasing) = {
            let mut state = lock(&self.state);
            let before = state.held.len();
            state.held.retain(|one| !Arc::ptr_eq(one, hosted));
            let mine = state.held.len() < before;
            // A new one may hold the slot already, this one's link being read to its end only now.
            let is_last = mine && state.find(&hosted.workspace, &hosted.slot).is_none();
            if mine && let Some(last) = hosted.last.get() {
                state.left.push_back((hosted.key(), last.clone()));
                if state.left.len() > LEFT {
                    state.left.pop_front();
                }
            }
            if is_last && !hosted.slot.is_empty() && !hosted.is_ai() {
                state.gone.insert(hosted.key());
            }
            state.since = Some(Instant::now());
            (is_last, state.releasing)
        };
        if let Some(ai) = self.ai.get().filter(|_| is_last && hosted.is_ai()) {
            ai.went(&hosted.slot);
        }
        self.rewinds_on(hosted);
        let subs: Vec<_> = lock(&hosted.subs).values().cloned().collect();
        for sub in subs {
            sub.ends(WENT_AWAY, false);
        }
        if !releasing {
            let (hosts, hosted) = (self.clone(), hosted.clone());
            tokio::spawn(async move { hosts.outlasts(&hosted).await });
        }
    }

    /// Whether a host that says it has closed goes, as its link closes, within a while.
    pub async fn outwaited(&self, hosted: &Arc<Hosted>) -> bool {
        let held = || self.listed().iter().any(|one| Arc::ptr_eq(one, hosted));
        let until = Instant::now() + ANSWERING;
        while held() {
            if Instant::now() > until {
                return false;
            }
            tokio::time::sleep(Duration::from_millis(50)).await;
        }
        true
    }

    /// Has nobody attach to a host any more, as is said before it is stopped, and has it hear of
    /// that though this daemon goes before. False where this goes already, and has left that one
    /// to the next daemon.
    pub fn closes(&self, hosted: &Hosted) -> bool {
        let state = lock(&self.state);
        if state.releasing && !hosted.is_closing() {
            return false;
        }
        hosted.closes();
        true
    }

    /// Lets go of every host, as this daemon goes, leaving each running for the next one but those
    /// that were to close. These are given, whose links are to stay until they have heard of it.
    pub fn release_all(&self) -> Vec<Arc<Hosted>> {
        let held = {
            let mut state = lock(&self.state);
            state.releasing = true;
            state.held.clone()
        };
        let (closing, kept): (Vec<_>, Vec<_>) = held.into_iter().partition(|one| one.is_closing());
        for one in kept {
            one.peer.close();
        }
        closing
    }
}

/// A start under way, whose slot is let go of however it ends, a panic among them.
struct Starting(Arc<Hosts>, Key, Started);

impl Drop for Starting {
    fn drop(&mut self) {
        let mut state = lock(&self.0.state);
        // Not another's, begun since this one was settled.
        let own = state.starting.get(&self.1);
        if own.is_some_and(|one| one.same_channel(&self.2)) {
            state.starting.remove(&self.1);
            state.since = Some(Instant::now());
        }
    }
}

impl State {
    fn find(&self, workspace: &str, slot: &str) -> Option<&Arc<Hosted>> {
        self.held
            .iter()
            .find(|one| one.workspace == workspace && one.slot == slot)
    }
}

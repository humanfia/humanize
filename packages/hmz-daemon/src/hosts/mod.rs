//! The hosts this daemon holds, and the epic subscriptions attached to them.
//!
//! Each host is a runner, a process of its own that outlives the daemon: started here, or left
//! running by a daemon before this one, and reached down the link it dialled to `daemon.sock`
//! and turned into one by `runners.hello`. A client never reaches a host: each subscription it
//! opens is a frontend this daemon attaches to the host for it, whose messages come back up the
//! link tagged with the subscription.

mod starting;
mod subscription;

use std::collections::{HashMap, HashSet, VecDeque};
use std::path::PathBuf;
use std::sync::{Arc, Mutex, OnceLock};
use std::time::{Duration, Instant};

use async_trait::async_trait;
use hmz_wire::peer::CallError;
use hmz_wire::{Call, Peer};
use serde_json::{Map, Value, json};
use tokio::sync::{oneshot, watch};

use crate::places::Places;
use crate::rpc::RpcError;
use crate::session::{Session, lock};

pub use starting::{holding, recorded};
pub use subscription::Subscription;

/// How long a daemon coming up waits for the runners left running to dial it again.
const REDIALLING: Duration = Duration::from_secs(3);
/// How long a host is given to say how it stands before it is answered for.
const ANSWERING: Duration = Duration::from_secs(5);
/// How long a host told to close is given before its runner is terminated, and then killed.
const FORCING: Duration = Duration::from_secs(20);
/// How many hosts that went are kept as they last stood, where nobody asks.
const LEFT: usize = 200;

/// What a host that is going, or has gone, refuses what it is asked with.
pub const CLOSED: &str = "this host has closed";
const WENT_AWAY: &str = "the host went away";

pub type Key = (String, String);

/// One host this daemon took on, reached down its link.
pub struct Hosted {
    pub workspace: String,
    pub slot: String,
    /// What it said of itself: `pid`, `workspace`, `started`, `slot`, `kind`, `protocol`.
    pub said: Map<String, Value>,
    pub peer: Peer,
    /// Whether its runner is of an earlier release than this daemon.
    pub older: bool,
    /// The record of its runner, whose `pid` is what ends it by force.
    pub record: PathBuf,
    /// How it stood as it went, as it said last of all.
    last: OnceLock<Value>,
    let_go: OnceLock<()>,
    subs: Mutex<HashMap<String, Arc<Subscription>>>,
}

impl Hosted {
    fn keyed(&self, keys: &[&str]) -> Map<String, Value> {
        keys.iter()
            .map(|key| {
                let said = self.said.get(*key).cloned().unwrap_or(Value::Null);
                ((*key).to_owned(), said)
            })
            .collect()
    }

    /// Its entry in `hosts.list`.
    pub fn listed(&self) -> Value {
        Value::Object(self.keyed(&["pid", "workspace", "started", "slot"]))
    }

    /// Its host-process keys.
    pub fn keys(&self) -> Map<String, Value> {
        self.keyed(&["pid", "workspace", "started", "kind", "protocol"])
    }

    pub fn key(&self) -> Key {
        (self.workspace.clone(), self.slot.clone())
    }

    /// Takes one message the host sent up its link, for the subscription it names.
    pub fn told(&self, mut call: Call) {
        match call.method.as_str() {
            "went" => {
                let last = std::mem::take(&mut call.params);
                let _ = self.last.set(Value::Object(last));
            }
            "told" => {
                let tag = call.params.get("tag").and_then(Value::as_str);
                let sub = tag.and_then(|tag| lock(&self.subs).get(tag).cloned());
                if let (Some(sub), Some(message @ Value::Object(_))) =
                    (sub, call.params.remove("message"))
                {
                    sub.told(message);
                }
            }
            _ => {}
        }
    }

    /// Attaches one frontend for a subscription, and keeps its client id there.
    pub async fn attach(
        &self,
        sub: &Arc<Subscription>,
        replay: bool,
        since: Option<&Value>,
        user: &str,
    ) -> Result<(), RpcError> {
        lock(&self.subs).insert(sub.tag.clone(), sub.clone());
        let (name, kind) = (sub.session.name(), sub.session.kind());
        let name = if name.is_empty() {
            format!("{user}@{kind}")
        } else {
            name.to_owned()
        };
        let said = json!({
            "tag": sub.tag, "name": name, "kind": kind, "replay": replay, "since": since,
        });
        match self.call("attach", said).await {
            Ok(said) => {
                sub.is_client(said["client"].as_str().unwrap_or(""));
                Ok(())
            }
            Err(why) => {
                self.forget(sub);
                Err(why)
            }
        }
    }

    /// Asks the host what one frontend asked: what it answered, or what it refused it with.
    pub async fn ask(&self, client: &str, said: Map<String, Value>) -> Result<Value, RpcError> {
        accepted(
            self.call("ask", json!({"client": client, "said": said}))
                .await?,
        )
    }

    /// Asks the chat held there what `chat.*` asks.
    pub async fn chat(&self, said: Value) -> Result<Value, RpcError> {
        if said["do"] == "start" {
            self.starts()?;
        }
        accepted(self.call("chat", json!({ "said": said })).await?)
    }

    /// Asks the host for one `hosts.env.*`, attaching nobody.
    pub async fn env(&self, said: Map<String, Value>) -> Result<Value, RpcError> {
        accepted(self.call("env", json!({ "said": said })).await?)
    }

    /// Refuses a new run on a runner of an earlier release, leaving what it runs alone.
    pub fn starts(&self) -> Result<(), RpcError> {
        if !self.older {
            return Ok(());
        }
        let quoted = |one: &str| format!("'{}'", one.replace('\'', r"'\''"));
        let mut stop = format!("hmz host stop -w {}", quoted(&self.workspace));
        if !self.slot.is_empty() {
            stop.push_str(&format!(" --slot {}", self.slot));
        }
        Err(RpcError::conflict(format!(
            "The host (pid {}) runs an earlier release of hmz, so once its runs end, run \
             `{stop}` on the daemon's machine and retry.",
            self.said["pid"]
        )))
    }

    /// Lets one frontend go, without waiting on the host.
    pub fn detach(self: &Arc<Self>, client: &str) {
        let (hosted, said) = (self.clone(), json!({ "client": client }));
        tokio::spawn(async move {
            let _ = tokio::time::timeout(ANSWERING, hosted.call("detach", said)).await;
        });
    }

    /// How the host stands, or what is known of it where it will not say.
    pub async fn status(&self) -> Value {
        let said = tokio::time::timeout(ANSWERING, self.call("status", json!({}))).await;
        if let Ok(Ok(said @ Value::Object(_))) = said {
            return said;
        }
        let mut said = self.keys();
        said.insert("slot".into(), json!(self.slot));
        said.insert("attached".into(), json!(0));
        said.insert("flows".into(), json!([]));
        said.insert("calls".into(), json!([]));
        Value::Object(said)
    }

    /// Lets every frontend go, and answers how many.
    pub async fn detach_all(&self) -> u64 {
        let said = tokio::time::timeout(ANSWERING, self.call("detach_all", json!({}))).await;
        match said {
            Ok(Ok(said)) => said["let_go"].as_u64().unwrap_or(0),
            _ => 0,
        }
    }

    /// Closes the host, which then goes: by force, where it has not within a while.
    pub fn stop(self: &Arc<Self>) {
        let _ = self.peer.notify("close", json!({}));
        let hosted = self.clone();
        tokio::spawn(async move {
            if tokio::time::timeout(FORCING, hosted.peer.closed())
                .await
                .is_ok()
            {
                return;
            }
            for how in [libc::SIGTERM, libc::SIGKILL] {
                let pid = starting::recorded(&hosted.record)["pid"].as_i64();
                let Some(pid) = pid.filter(|_| starting::running(&hosted.record)) else {
                    return;
                };
                starting::signal(pid as i32, how);
                let until = Instant::now() + FORCING;
                while Instant::now() < until && starting::running(&hosted.record) {
                    tokio::time::sleep(Duration::from_millis(200)).await;
                }
            }
        });
    }

    fn forget(&self, sub: &Subscription) {
        let mut subs = lock(&self.subs);
        if subs.get(&sub.tag).is_some_and(|one| one.is(sub)) {
            subs.remove(&sub.tag);
        }
    }

    async fn call(&self, method: &str, params: Value) -> Result<Value, RpcError> {
        self.peer
            .call(method, params)
            .await
            .map_err(|why| match why {
                // It never went, so it was never carried out.
                CallError::Unsent => RpcError::conflict(CLOSED),
                // It may have been carried out, which is said apart.
                CallError::Closed => RpcError::with_data(409, CLOSED, json!({"lost": true})),
                CallError::Refused(why) => RpcError::conflict(
                    why.message
                        .strip_prefix("Something went wrong here: ")
                        .unwrap_or(&why.message),
                ),
            })
    }
}

/// What a host answered without its `ok`; refused with the code and data it says, 409 without.
fn accepted(answer: Value) -> Result<Value, RpcError> {
    let Value::Object(mut answer) = answer else {
        return Err(RpcError::conflict("no answer"));
    };
    if answer.shift_remove("ok") == Some(json!(true)) {
        return Ok(Value::Object(answer));
    }
    Err(RpcError {
        code: answer.get("code").and_then(Value::as_i64).unwrap_or(409),
        message: answer
            .get("why")
            .and_then(Value::as_str)
            .filter(|why| !why.is_empty())
            .unwrap_or("refused")
            .to_owned(),
        data: answer.remove("data").filter(Value::is_object),
    })
}

type Started = watch::Receiver<Option<Result<Arc<Hosted>, RpcError>>>;

#[derive(Default)]
struct State {
    held: Vec<Arc<Hosted>>,
    starting: HashMap<Key, Started>,
    /// Every slot of a chat or an `hmz run` whose host has gone, which is not started again.
    gone: HashSet<Key>,
    /// How each host that has gone stood as it went, until [`Hosts::left`] is asked.
    left: VecDeque<(Key, Value)>,
    /// The runner each record's host is waited for from, as it is started.
    waiting: HashMap<PathBuf, oneshot::Sender<Arc<Hosted>>>,
    /// Every start of an epic reserved, by workspace and what it is called: whose it is, and
    /// whether it is being handed to the host.
    attempts: HashMap<Key, (Arc<Subscription>, bool)>,
    ever: bool,
    /// Whether this daemon is going, and leaves every runner to the next one.
    releasing: bool,
    since: Option<Instant>,
}

/// What keeps the hosts of `ai:` slots, each of which is started as its conversation's.
#[async_trait]
pub trait Keeps: Send + Sync {
    /// Readies a slot whose host is about to start, refused where it is of no conversation.
    fn before(&self, workspace: &str, slot: &str) -> anyhow::Result<()>;
    /// Has the conversation started, or carried on, on its host, which has come up.
    async fn after(&self, hosted: &Arc<Hosted>) -> Result<(), RpcError>;
    /// Takes on a host that has its conversation already, from a daemon before this one.
    fn again(&self, hosted: &Arc<Hosted>);
    /// Lets go of a slot whose host has gone, or never came up.
    fn went(&self, slot: &str);
    /// Lets go of every slot, as this daemon goes.
    fn closes(&self);
}

/// Every host this daemon took on, by workspace and slot.
pub struct Hosts {
    /// What keeps those of `ai:` slots; there are none until something does.
    pub ai: OnceLock<Arc<dyn Keeps>>,
    places: Places,
    state: Mutex<State>,
}

impl Hosts {
    pub fn new(places: Places) -> Arc<Self> {
        Arc::new(Self {
            ai: OnceLock::new(),
            places,
            state: Mutex::default(),
        })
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
                tokio::spawn(async move {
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

    /// The keeper of a slot, where it is one of Ai-chan's.
    fn keeper(&self, slot: &str) -> Option<&Arc<dyn Keeps>> {
        self.ai.get().filter(|_| slot.starts_with("ai:"))
    }

    /// Starts the host of a slot, one of Ai-chan's as its conversation's.
    async fn comes_up(&self, key: &Key) -> Result<Arc<Hosted>, RpcError> {
        let (workspace, slot) = key;
        let keeper = self.keeper(slot);
        let readied = match keeper {
            Some(keeper) => keeper.before(workspace, slot),
            None if slot.starts_with("ai:") => {
                let why = format!("There is no Ai-chan conversation {slot}.");
                Err(RpcError::not_found(why).into())
            }
            None => Ok(()),
        };
        let started = match readied {
            Ok(()) => self.starts(workspace, slot).await,
            Err(why) => Err(why),
        };
        let hosted = self.started(key, started);
        let Some(keeper) = keeper else {
            return hosted;
        };
        let hosted = hosted.inspect_err(|_| keeper.went(slot))?;
        // One left by a daemon before this one, which dialed as it was waited for, may have its
        // conversation already.
        if hosted.older || hosted.status().await["state"] == "running" {
            keeper.again(&hosted);
            return Ok(hosted);
        }
        if let Err(why) = keeper.after(&hosted).await {
            hosted.stop();
            return Err(why);
        }
        Ok(hosted)
    }

    /// Settles what those waiting on a start are answered.
    fn started(
        &self,
        key: &Key,
        said: anyhow::Result<Arc<Hosted>>,
    ) -> Result<Arc<Hosted>, RpcError> {
        let mut state = lock(&self.state);
        state.starting.remove(key);
        state.since = Some(Instant::now());
        match said {
            Err(why) => Err(match why.downcast::<RpcError>() {
                Ok(why) => why,
                Err(why) => RpcError::new(503, format!("The host could not be started: {why}")),
            }),
            // One that closed on its way here has gone already, with nothing to let go of.
            Ok(hosted) if hosted.peer.is_closed() => {
                Err(RpcError::new(503, "The host went as it came up."))
            }
            Ok(hosted) => {
                state.ever = true;
                state.held.push(hosted.clone());
                Ok(hosted)
            }
        }
    }

    /// Takes on the runner a session is of, which said `runners.hello`: handed to whoever
    /// started it, or held from now on where nobody waits for it.
    pub fn hello(&self, session: &Session, said: &Value) -> Result<(), RpcError> {
        let text = |name: &str| said[name].as_str().unwrap_or("").to_owned();
        let (workspace, slot) = (text("workspace"), text("slot"));
        let own = semver::Version::parse(env!("CARGO_PKG_VERSION")).ok();
        let theirs = semver::Version::parse(&text("version")).ok();
        let Some(peer) = session.peer().cloned() else {
            return Err(RpcError::conflict(CLOSED));
        };
        let hosted = Arc::new(Hosted {
            said: json!({
                "pid": said["pid"], "workspace": workspace, "started": said["started"],
                "slot": slot, "kind": "host", "protocol": said["protocol"],
            })
            .as_object()
            .cloned()
            .unwrap_or_default(),
            record: self.places.host_record(&workspace, &slot),
            older: theirs.is_none() || theirs < own,
            workspace,
            slot,
            peer,
            last: OnceLock::new(),
            let_go: OnceLock::new(),
            subs: Mutex::default(),
        });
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
        if let Some(keeper) = self.keeper(&hosted.slot) {
            keeper.again(&hosted);
        }
        Ok(())
    }

    /// Lets go of a host whose link has closed, and of every subscription to it.
    pub fn went(self: &Arc<Self>, hosted: &Arc<Hosted>) {
        if hosted.let_go.set(()).is_err() {
            return;
        }
        let (releasing, held) = {
            let mut state = lock(&self.state);
            let before = state.held.len();
            state.held.retain(|one| !Arc::ptr_eq(one, hosted));
            let held = state.held.len() < before;
            if held {
                if let Some(last) = hosted.last.get() {
                    state.left.push_back((hosted.key(), last.clone()));
                    if state.left.len() > LEFT {
                        state.left.pop_front();
                    }
                }
                if !hosted.slot.is_empty() && !hosted.slot.starts_with("ai:") {
                    state.gone.insert(hosted.key());
                }
            }
            state.since = Some(Instant::now());
            (state.releasing, held)
        };
        if let Some(keeper) = self.keeper(&hosted.slot).filter(|_| held) {
            keeper.went(&hosted.slot);
        }
        let subs: Vec<_> = lock(&hosted.subs).values().cloned().collect();
        for sub in subs {
            sub.ends(WENT_AWAY, false);
        }
        if !releasing {
            let (hosts, hosted) = (self.clone(), hosted.clone());
            tokio::spawn(async move { hosts.outlasts(&hosted).await });
        }
    }

    /// Lets go of every host, as this daemon goes, leaving each running for the next one.
    pub fn release_all(&self) {
        let held = {
            let mut state = lock(&self.state);
            state.releasing = true;
            state.held.clone()
        };
        if let Some(keeper) = self.ai.get() {
            keeper.closes();
        }
        for one in held {
            one.peer.close();
        }
    }

    /// Reserves a start of an epic of a workspace for the subscription that is to ask it: from
    /// now until the host answered that start, or the subscription ended before asking it.
    pub fn reserve(
        self: &Arc<Self>,
        workspace: &str,
        attempt: &str,
        sub: &Arc<Subscription>,
    ) -> Result<(), RpcError> {
        let key = (workspace.to_owned(), attempt.to_owned());
        let (hosts, held, mine) = (self.clone(), key.clone(), sub.clone());
        sub.holding(
            || {
                let mut state = lock(&self.state);
                if state.attempts.contains_key(&key) {
                    let why = format!("{attempt} is starting already.");
                    return Err(RpcError::conflict(why));
                }
                state.attempts.insert(key.clone(), (mine.clone(), false));
                Ok(())
            },
            Box::new(move || {
                let mut state = lock(&hosts.state);
                if state.attempts.get(&held).is_some_and(|one| !one.1) {
                    state.attempts.remove(&held);
                }
            }),
        )
    }

    /// Whether a start of that name is reserved here.
    pub fn attempted(&self, workspace: &str, attempt: &str) -> bool {
        let key = (workspace.to_owned(), attempt.to_owned());
        lock(&self.state).attempts.contains_key(&key)
    }

    /// Holds a reserved start while its subscription hands it to the host.
    pub fn handing(
        self: &Arc<Self>,
        workspace: &str,
        attempt: &str,
        sub: &Subscription,
    ) -> Result<Handing, RpcError> {
        let key = (workspace.to_owned(), attempt.to_owned());
        let mut state = lock(&self.state);
        match state.attempts.get_mut(&key) {
            Some(held) if held.0.is(sub) => held.1 = true,
            _ => {
                let why = format!("{attempt} is no start this frontend reserved.");
                return Err(RpcError::conflict(why));
            }
        }
        Ok(Handing(self.clone(), key))
    }
}

impl State {
    fn find(&self, workspace: &str, slot: &str) -> Option<&Arc<Hosted>> {
        self.held
            .iter()
            .find(|one| one.workspace == workspace && one.slot == slot)
    }
}

/// A reserved start being handed to its host, let go of as this is dropped.
pub struct Handing(Arc<Hosts>, Key);

impl Drop for Handing {
    fn drop(&mut self) {
        lock(&self.0.state).attempts.remove(&self.1);
    }
}

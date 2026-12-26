//! Side questions: conversations a frontend opens beside a run, which the run never sees.
//!
//! One is about a session of the last run -- a fork of it, or a new session of its agent -- or
//! is of an agent named outright, carrying on what an earlier run kept. It writes nothing
//! where it works, and what of it is the host's to keep is in a directory of its own.

use std::collections::VecDeque;
use std::fs::DirBuilder;
use std::os::unix::fs::DirBuilderExt;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::Duration;

use hmz_wire::harness::Access;
use hmz_wire::harness::{Grant, Kept, Permission, Preset};
use serde_json::{Map, Value, json};
use tokio::sync::watch;
use tokio_util::sync::CancellationToken;

use super::{By, Done, Host, No, State, members};
use crate::lifecycle::logs;
use crate::places::ensure_private_dir;
use crate::rpc::RpcError;
use crate::seam::Failure;
use crate::seam::agent::{
    AgentDriver, AgentSession, HookTable, Opened, Opening, TurnRequest, Unwatched,
};
use crate::seam::env::{EnvDriver, Placement};
use crate::seam::money::{Usage, UsageSink};
use crate::seam::reach::{Driving, Parts};
use crate::seam::record::{Ending, Record, SessionLine};
use crate::session::lock;

#[cfg(test)]
mod tests;

/// How many of a run's conversations one can be opened about, the newest kept.
const KNOWN: usize = 256;
/// How long closing one is waited for by whoever asked, before it goes on by itself.
const CLOSING: Duration = Duration::from_secs(2);
/// What each is opened as.
const ROLE: &str = "btw";
/// The code a part not finished yet is refused with.
const UNFINISHED: i64 = -32603;

/// One conversation of the last run, open or not.
struct Known {
    key: String,
    session: Arc<dyn AgentSession>,
    about: Opened,
}

/// One side conversation of a frontend.
struct Side {
    id: String,
    client: String,
    talk: Arc<Beside>,
    busy: bool,
    /// Whether its turn has begun.
    working: bool,
}

/// The side conversations open here, and what one can be opened about.
#[derive(Default)]
pub(super) struct Asides {
    known: VecDeque<Known>,
    sides: Vec<Side>,
    opened: u64,
    /// How many are being opened or closed.
    underway: Arc<watch::Sender<usize>>,
    /// Said once the host closes: none is opened from there on.
    over: CancellationToken,
}

/// One side conversation being opened or closed, until this is dropped.
struct Underway(Arc<watch::Sender<usize>>);

impl Drop for Underway {
    fn drop(&mut self) {
        self.0.send_modify(|count| *count -= 1);
    }
}

impl Asides {
    /// Takes on a conversation of the last run.
    pub fn knows(&mut self, key: &str, session: &Arc<dyn AgentSession>, about: &Opened) {
        self.known.push_back(Known {
            key: key.to_owned(),
            session: session.clone(),
            about: about.clone(),
        });
        if self.known.len() > KNOWN {
            self.known.pop_front();
        }
    }

    /// Closes the side conversations of one client, or all, with what they could be about.
    pub fn lets_go(&mut self, client: Option<&str>) {
        if client.is_none() {
            self.known.clear();
        }
        let going = |one: &mut Side| client.is_none_or(|client| one.client == client);
        let going: Vec<_> = self.sides.extract_if(.., going).collect();
        for one in going {
            self.closes(one);
        }
    }

    fn underway(&self) -> Underway {
        self.underway.send_modify(|count| *count += 1);
        Underway(self.underway.clone())
    }

    /// Closes one apart from whoever asked, and answers what waits for that.
    fn closes(&self, one: Side) -> tokio::task::JoinHandle<()> {
        let underway = self.underway();
        tokio::spawn(async move {
            one.talk.close().await;
            drop(underway);
        })
    }

    /// Closes them all, opens no more, and waits until none is being opened or closed.
    pub fn ends(&mut self) -> impl Future<Output = ()> + use<> {
        self.over.cancel();
        self.lets_go(None);
        let mut underway = self.underway.subscribe();
        async move {
            let _ = underway.wait_for(|count| *count == 0).await;
        }
    }

    /// Those with a turn open, by the role each is opened for.
    pub fn working(&self) -> impl Iterator<Item = (String, Arc<dyn AgentSession>)> {
        let working = self.sides.iter().filter(|one| one.working);
        working.map(|one| (ROLE.to_owned(), one.talk.session.clone()))
    }

    fn of(&mut self, client: &str, side: &str) -> Result<usize, No> {
        let mut sides = self.sides.iter();
        let at = sides.position(|one| one.id == side && one.client == client);
        at.ok_or_else(|| No::new(format!("no aside {side} is open")))
    }
}

/// A conversation beside a run, and everything opened for it.
struct Beside {
    session: Arc<dyn AgentSession>,
    driver: Arc<dyn AgentDriver>,
    /// The environment opened for it, where it is not one the run holds.
    env: Option<Arc<dyn EnvDriver>>,
    scratch: Scratch,
}

impl Beside {
    async fn close(&self) {
        self.session.close().await;
        self.driver.close().await;
        if let Some(env) = &self.env {
            env.close().await;
        }
        self.scratch.removes();
    }
}

/// A directory of one side conversation's own, removed with it.
struct Scratch(PathBuf);

impl Scratch {
    fn makes(state: &Path) -> anyhow::Result<Self> {
        let under = state.join("asides");
        ensure_private_dir(&under)?;
        let at = under.join(format!("hmz.{}", hex::encode(rand::random::<[u8; 8]>())));
        DirBuilder::new().mode(0o700).create(&at)?;
        Ok(Self(at))
    }

    fn removes(&self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        self.removes();
    }
}

/// What a side conversation's turns say of themselves: nothing, to nobody.
struct Unrecorded(PathBuf);

impl Record for Unrecorded {
    fn path(&self) -> &Path {
        &self.0
    }
    fn write(&self, _event: &str, _said: Map<String, Value>) -> std::io::Result<()> {
        Ok(())
    }
    fn keep(&self, _event: &str, _said: Map<String, Value>) -> std::io::Result<()> {
        Ok(())
    }
    fn session(&self, _line: &SessionLine) -> std::io::Result<()> {
        Ok(())
    }
    fn held(&self, _line: &SessionLine) -> std::io::Result<()> {
        Ok(())
    }
    fn called(&self, _: &str, _: &str, _: bool) -> std::io::Result<Arc<dyn Record>> {
        Err(std::io::ErrorKind::Unsupported.into())
    }
    fn end(&self, _how: Ending) -> std::io::Result<()> {
        Ok(())
    }
}

struct Uncounted;

impl UsageSink for Uncounted {
    fn add(&self, _more: Usage) {}
}

/// What an agent may touch with everything it may write made something it may read. One whose
/// permission is not known reads the whole machine.
fn reading(permission: Option<&Permission>) -> Permission {
    let granular = permission.and_then(|one| one.granular.as_ref());
    let reads = |one: &Grant| Grant {
        path: one.path.clone(),
        access: match one.access {
            Access::Write => Access::Read,
            access => access,
        },
    };
    Permission {
        preset: Preset::ReadOnly,
        network: permission.is_none_or(|one| one.network),
        granular: granular.map(|some| some.iter().map(reads).collect()),
    }
}

/// How a side conversation goes on from one there is, the best way first.
enum From {
    /// A fork of a session of the last run: of one still open, kept beside it.
    Session(Arc<dyn AgentSession>, Option<PathBuf>),
    /// A copy of a conversation nothing has open.
    Kept(Kept),
}

/// Who answers a side question.
enum Asks {
    /// Another agent like the one a session is of, wherever that answers now.
    Like(Arc<dyn AgentSession>),
    /// The one a spec names.
    Named(String),
}

/// What a side conversation is opened with.
struct Asked {
    who: Asks,
    name: String,
    /// Where it works, or None for `cwd` of this machine.
    placement: Option<Placement>,
    cwd: PathBuf,
    permission: Permission,
    from: Option<From>,
}

/// Opens a side conversation, and says whether it carries the history of what it is about.
async fn opens(parts: &Parts, state: &Path, asked: Asked) -> Result<(Beside, bool), No> {
    let made = Scratch::makes(state);
    let scratch = made.map_err(|why| No::new(format!("{why:#}")))?;
    let name = asked.name.clone();
    let driver = match asked.who {
        Asks::Like(session) => session.copies(&name),
        Asks::Named(spec) => {
            let driving = Driving {
                name: asked.name,
                copies: true,
                beside: true,
                ..Driving::default()
            };
            let driver = parts.agents.open(&spec, driving).await;
            driver.map_err(|why| match why.code {
                Some(UNFINISHED) => refused(why),
                _ => No::new(format!("{spec} is not an agent that can be made here")),
            })?
        }
    };
    let (placement, env) = match asked.placement {
        Some(placement) => (placement, None),
        None => match parts.envs.local(&asked.cwd).await {
            Ok(env) => (env.placement(), Some(env)),
            Err(why) => {
                driver.close().await;
                return Err(refused(why));
            }
        },
    };
    let opening = |fork_of, carry_on, sessions| Opening {
        role: ROLE.to_owned(),
        placement: placement.clone(),
        permission: asked.permission.clone(),
        skills: Vec::new(),
        hooks: Arc::new(HookTable::default()),
        tools: Vec::new(),
        fork_of,
        carry_on,
        sessions,
        memory: None,
        watch: Arc::new(Unwatched),
        record: Arc::new(Unrecorded(scratch.0.clone())),
    };
    let forked = match asked.from {
        None => None,
        Some(From::Session(of, sessions)) => {
            let sessions = sessions.unwrap_or_else(|| scratch.0.clone());
            Some(driver.open(opening(Some(of), None, sessions)).await)
        }
        Some(From::Kept(kept)) => {
            let sessions = scratch.0.clone();
            Some(driver.open(opening(None, Some(kept), sessions)).await)
        }
    };
    // One that cannot be forked is asked about from what was seen of it, which `forked` says.
    let forked = forked.and_then(|forked| {
        let why = forked.as_ref().err().map(|why| &why.message);
        if let Some(why) = why {
            logs(format_args!("{name} is no fork of what it is about: {why}"));
        }
        forked.ok()
    });
    let (session, forked) = match forked {
        Some(session) => (session, true),
        None => match driver.open(opening(None, None, scratch.0.clone())).await {
            Ok(session) => (session, false),
            Err(why) => {
                driver.close().await;
                if let Some(env) = env {
                    env.close().await;
                }
                return Err(refused(why));
            }
        },
    };
    let beside = Beside {
        session,
        driver,
        env,
        scratch,
    };
    Ok((beside, forked))
}

/// Why a side question fails: what the harness said of it, and an unfinished part as one.
fn refused(why: Failure) -> No {
    if why.code == Some(UNFINISHED) {
        return why.into();
    }
    No::new(why.message)
}

impl State {
    /// What a side question of a session of the last run is opened with.
    fn beside(&self, key: &str, fork: bool) -> Option<Asked> {
        let mut known = self.asides.known.iter();
        let Known { session, about, .. } = known.find(|one| one.key == key)?;
        let run = self.held.get(&self.last?)?;
        // A chat moves between its turns, and a flow a session: it is asked where it works now.
        let moved = run.driven.chat().and_then(|chat| {
            let envs = chat.envs();
            Some(envs.first()?.driver.placement())
        });
        let is_open = run
            .seats
            .iter()
            .any(|one| Arc::ptr_eq(&one.session, session));
        let from = Path::new(&about.kept)
            .parent()
            .filter(|_| fork && session.forks())
            .map(|sessions| {
                let beside = is_open.then(|| sessions.to_owned());
                From::Session(session.clone(), beside)
            });
        Some(Asked {
            who: Asks::Like(session.clone()),
            name: format!("btw-{key}"),
            placement: moved
                .or_else(|| session.placement())
                .or_else(|| about.placement.clone()),
            cwd: PathBuf::from(&self.workspace),
            permission: reading(about.permission.as_ref()),
            from,
        })
    }
}

impl Host {
    /// Opens a side conversation of a frontend, or takes one turn of one it opened.
    pub(super) async fn aside(&self, by: &By, said: &Map<String, Value>) -> Done {
        let text = |name: &str| said.get(name).and_then(Value::as_str).unwrap_or("");
        let (side, key, runs) = (text("side"), text("key"), text("runs"));
        if !side.is_empty() {
            return self.asks(by, side, text("prompt")).await;
        }
        let fork = said.get("fork") == Some(&json!(true));
        let (asked, about) = if !key.is_empty() {
            let state = lock(&self.state);
            let asked = state.beside(key, fork);
            let none = || No::new(format!("{key} has no conversation to ask"));
            (asked.ok_or_else(none)?, state.last)
        } else if !runs.is_empty() {
            let (recall, kept, cwd) = (text("recall"), text("kept"), text("cwd"));
            let kept = (fork && !kept.is_empty() && !recall.is_empty()).then(|| Kept {
                // As a spec names one: `<cli>[@<account>]/...`.
                harness: runs.split(['/', '@']).next().unwrap_or("").to_owned(),
                id: recall.to_owned(),
                at: kept.to_owned(),
            });
            let asked = Asked {
                who: Asks::Named(runs.to_owned()),
                name: format!("btw-{}", recall.chars().take(8).collect::<String>()),
                placement: None,
                cwd: match cwd {
                    "" => PathBuf::from(&lock(&self.state).workspace),
                    cwd => PathBuf::from(cwd),
                },
                permission: reading(None),
                from: kept.map(From::Kept),
            };
            (asked, None)
        } else {
            return Err(No::new(
                "an aside is about a conversation, or asks an agent",
            ));
        };
        let Some(parts) = self.runs.parts() else {
            return Err(RpcError::unfinished("epic.aside").into());
        };
        let (_underway, over) = {
            let asides = &lock(&self.state).asides;
            (asides.underway(), asides.over.clone())
        };
        let (opened, forked) = tokio::select! {
            biased;
            () = over.cancelled() => return Err(No::new("the host was closed")),
            opened = opens(&parts, &self.places.state, asked) => opened?,
        };
        let opened = Arc::new(opened);
        let refused = {
            let mut state = lock(&self.state);
            if !state.frontends.contains_key(&by.id) {
                "this frontend has gone".to_owned()
            } else if about.is_some() && about != state.last {
                format!("{key} has no conversation to ask")
            } else {
                state.asides.opened += 1;
                let id = format!("s{}", state.asides.opened);
                state.asides.sides.push(Side {
                    id: id.clone(),
                    client: by.client.clone(),
                    talk: opened,
                    busy: false,
                    working: false,
                });
                return Ok(members(json!({"side": id, "forked": forked})));
            }
        };
        opened.close().await;
        Err(No::new(refused))
    }

    async fn asks(&self, by: &By, side: &str, prompt: &str) -> Done {
        let talk = {
            let mut state = lock(&self.state);
            let at = state.asides.of(&by.client, side)?;
            let one = &mut state.asides.sides[at];
            if one.busy {
                return Err(No::new("the aside is still answering the last question"));
            }
            one.busy = true;
            one.talk.clone()
        };
        let _busy = Busy(self, by, side);
        let turn = TurnRequest {
            prompt: prompt.to_owned(),
            ..TurnRequest::default()
        };
        let begin = |state: &mut State| {
            if let Ok(at) = state.asides.of(&by.client, side) {
                state.asides.sides[at].working = true;
            }
        };
        self.clears(&talk.session, begin).await;
        let answer = talk.session.turn(turn, Arc::new(Uncounted)).await;
        let answer = answer.map_err(refused)?.text();
        Ok(members(json!({"answer": answer.trim()})))
    }

    /// Closes a side conversation of a frontend.
    pub(super) async fn unaside(&self, by: &By, said: &Map<String, Value>) -> Done {
        let side = said.get("side").and_then(Value::as_str).unwrap_or("");
        let closes = {
            let mut state = lock(&self.state);
            let at = state.asides.of(&by.client, side)?;
            let gone = state.asides.sides.remove(at);
            state.asides.closes(gone)
        };
        // One that is slow to go holds up nothing else its frontend asks.
        let _ = tokio::time::timeout(CLOSING, closes).await;
        Ok(Map::new())
    }
}

/// A side conversation answering, until this is dropped.
struct Busy<'a>(&'a Host, &'a By, &'a str);

impl Drop for Busy<'_> {
    fn drop(&mut self) {
        let mut state = lock(&self.0.state);
        if let Ok(at) = state.asides.of(&self.1.client, self.2) {
            state.asides.sides[at].busy = false;
            state.asides.sides[at].working = false;
        }
    }
}

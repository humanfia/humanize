//! One workspace's runs, or one chat's, shared by every frontend attached to them.
//!
//! A frontend is told everything as messages and asks for everything as requests. What a run
//! did is kept as records, which a frontend arriving late is told whole; how things stand is
//! kept as one snapshot of each kind, said again whenever it changes.
//!
//! Everything is under one lock, which nothing waits under and which is never held while a run
//! is asked to do something. What a run answers of itself (`at`, `usage`, `between`, `calls`) is
//! read under it, so a run calls its [`Told`](crate::seam::run::Told) holding no lock of its own.

mod alone;
mod asides;
mod attach;
mod board;
mod bus;
mod chats;
#[cfg(test)]
mod closing;
mod desk;
mod holds;
mod lines;
mod questions;
mod runs;
mod status;
#[cfg(test)]
pub(crate) mod tests;

use std::collections::{BTreeMap, HashMap, HashSet, VecDeque};
use std::sync::{Arc, Mutex, Weak};
use std::time::Duration;

use serde_json::{Map, Value, json};
use tokio::sync::watch;
use tokio::time::Instant;
use tokio_util::sync::CancellationToken;

use crate::desk::Desk;
use crate::places::Places;
use crate::rpc::RpcError;
use crate::seam::Failure;
use crate::seam::run::Runs;
use crate::session::lock;

use asides::Asides;
pub use board::{Board, Whose};
use bus::Frontend;
pub use bus::{Heard, Since};
use holds::Holds;
use lines::{Given, Line};
use questions::{Mounted, Question};
use runs::Run;

/// How often what nothing announces is looked at.
const TICK: Duration = Duration::from_millis(500);
/// How long the daemon may take to pass on to its clients what it was told as a run ended: one that
/// goes sooner may have told nobody.
const TELLING: Duration = Duration::from_secs(1);
/// How long a chat waits, between turns and with nobody attached, before it folds away.
const FOLD: Duration = Duration::from_secs(60);
/// How long closing waits for the runs it stopped to let go of what they made.
const LETTING_GO: Duration = Duration::from_secs(15);
/// How long after it was first told to close its runs are waited for at most: a runner is given
/// 40 s before it is killed, and closes its environments after them.
const SETTLING: Duration = Duration::from_secs(35);
/// How long they are waited for at least, once their workers went: one may have been slow to go
/// where nothing kills the runner.
const RECORDING: Duration = Duration::from_secs(5);

/// What a frontend may ask, beside what `env.` and `chat.` begin.
const ASKED: [&str; 16] = [
    "start", "say", "unsay", "answer", "face", "stop", "force", "afk", "claim", "release", "board",
    "aside", "unaside", "status", "detach", "quit",
];

/// Why a request is refused, with the code and data it is refused with where it says any: the
/// daemon refuses one that says none with 409.
#[derive(Debug, Clone, PartialEq)]
pub struct No {
    pub why: String,
    pub code: Option<i64>,
    pub data: Option<Value>,
}

impl No {
    fn new(why: impl Into<String>) -> Self {
        Self {
            why: why.into(),
            code: None,
            data: None,
        }
    }

    fn with(code: i64, why: impl Into<String>) -> Self {
        Self {
            code: Some(code),
            ..Self::new(why)
        }
    }
}

impl From<Failure> for No {
    fn from(why: Failure) -> Self {
        let data = (!why.fields.is_empty()).then_some(Value::Object(*why.fields));
        Self {
            why: why.message,
            code: why.code,
            data,
        }
    }
}

impl From<RpcError> for No {
    fn from(why: RpcError) -> Self {
        Self {
            why: why.message,
            code: Some(why.code),
            data: why.data,
        }
    }
}

pub type Done = Result<Map<String, Value>, No>;

/// Why nothing is done for a frontend that is not there, or no more.
pub const UNATTACHED: &str = "this frontend is not attached";

/// The members of a `json!` object.
fn members(said: Value) -> Map<String, Value> {
    match said {
        Value::Object(said) => said,
        _ => Map::new(),
    }
}

/// An answer as the runner's link carries it.
pub fn answered(done: Done) -> Value {
    match done {
        Ok(said) => {
            let mut answer = members(json!({"ok": true}));
            answer.extend(said);
            Value::Object(answer)
        }
        Err(no) => {
            let mut answer = members(json!({"ok": false, "why": no.why}));
            if let Some(code) = no.code {
                answer.insert("code".into(), json!(code));
            }
            if let Some(data) = no.data {
                answer.insert("data".into(), data);
            }
            Value::Object(answer)
        }
    }
}

/// One workspace's runs, or one chat's.
pub struct Host {
    pub places: Places,
    runs: Arc<dyn Runs>,
    state: Mutex<State>,
    desk: Desk,
    daemon: alone::Daemon,
}

struct State {
    workspace: String,
    slot: String,
    /// What names this life of the host, by which a frontend attaching again is told only the
    /// records it has not been told.
    epoch: String,

    clients: u64,
    frontends: BTreeMap<u64, Frontend>,
    /// Each record with its size, the oldest first; how much they come to; how many went.
    history: VecDeque<(Value, usize)>,
    kept: usize,
    elided: u64,
    seq: u64,
    snapshots: Vec<(&'static str, Value)>,

    /// Every run shown or stopping, by number, and which each of them is.
    held: BTreeMap<u64, Run>,
    current: Option<u64>,
    stopping: Option<u64>,
    last: Option<u64>,
    /// How many runs there have been.
    numbered: u64,
    starting: bool,
    /// Who asked for an epic that is not admitted yet, and what gives that up.
    admitting: Option<(String, CancellationToken)>,
    /// Every start whose run has neither put its epic in place nor ended, by what it is called:
    /// its run, or None while its flow loads.
    unsettled: Vec<(String, Option<u64>)>,
    /// How the last run to end here ended.
    ended: Option<Value>,
    /// Whether a run that ended with nobody there waits for somebody to come and read it.
    keeps: bool,
    /// When the end of a run that nobody asked to end was last said to a frontend of a daemon.
    told_at: Option<Instant>,
    spent_at: Option<Instant>,
    budgeted: Value,

    claims: Map<String, Value>,
    away_all: bool,
    away_of: Map<String, Value>,
    questions: Vec<Question>,
    asking: u64,
    /// Who answered each question answered.
    answered: HashMap<String, String>,
    faces: HashMap<String, Mounted>,

    queue: VecDeque<Line>,
    given: Vec<Given>,
    saying: u64,
    claimed_lines: HashSet<String>,
    /// Whether the turn about to start is a line's own, and takes none said to the run at large.
    handed: bool,
    /// The turns that wait to begin for a line that may be given back yet.
    folding: Vec<lines::Waiting>,

    asides: Asides,
    holds: Holds,

    /// Since when a chat has been between turns with nobody attached.
    alone: Option<Instant>,
    folded: bool,
    closed: bool,
    /// Until when closing waits for the runs, however often this is closed.
    letting_go: Option<Instant>,
    /// Moved on whenever something a wait of this host is on may have changed.
    spoke: watch::Sender<u64>,
}

impl State {
    /// Whether nothing is left for a process holding this to hold it for.
    fn is_idle(&self) -> bool {
        !(self.closed
            || !self.frontends.is_empty()
            || self.current.is_some()
            || self.stopping.is_some()
            || self.starting
            || self.keeps)
    }

    fn wakes(&self) {
        self.spoke.send_modify(|count| *count += 1);
    }
}

impl Host {
    /// Holds a workspace, or one slot of it, and no run, with nobody attached.
    pub fn new(places: Places, workspace: &str, slot: &str, runs: Arc<dyn Runs>) -> Arc<Self> {
        let mut state = State {
            workspace: workspace.to_owned(),
            slot: slot.to_owned(),
            epoch: hex::encode(rand::random::<[u8; 8]>()),
            clients: 0,
            frontends: BTreeMap::new(),
            history: VecDeque::new(),
            kept: 0,
            elided: 0,
            seq: 0,
            snapshots: Vec::new(),
            held: BTreeMap::new(),
            current: None,
            stopping: None,
            last: None,
            numbered: 0,
            starting: false,
            admitting: None,
            unsettled: Vec::new(),
            ended: None,
            keeps: false,
            told_at: None,
            spent_at: None,
            budgeted: Value::Null,
            claims: Map::new(),
            away_all: false,
            away_of: Map::new(),
            questions: Vec::new(),
            asking: 0,
            answered: HashMap::new(),
            faces: HashMap::new(),
            queue: VecDeque::new(),
            given: Vec::new(),
            saying: 0,
            claimed_lines: HashSet::new(),
            handed: false,
            folding: Vec::new(),
            asides: Asides::default(),
            holds: Holds::default(),
            alone: None,
            folded: false,
            closed: false,
            letting_go: None,
            spoke: watch::Sender::new(0),
        };
        state.snap_clients(None);
        state.snap("claims", json!({"claims": {}}));
        state.snap("away", json!({"all": false, "of": {}}));
        state.snap_run();
        state.snap_sessions(None);
        state.snap("calls", json!({"calls": []}));
        state.snap_waiting();
        state.snap_pending();
        state.snap_usage(0, None, Value::Null);
        state.snap("board", json!({"items": null}));
        state.snap("envs", json!({"envs": []}));
        let host = Arc::new_cyclic(|host: &Weak<Self>| Self {
            places,
            runs,
            state: Mutex::new(state),
            desk: Desk::new(host.clone()),
            daemon: watch::Sender::new(None),
        });
        let looks = Arc::downgrade(&host);
        tokio::spawn(async move {
            loop {
                tokio::time::sleep(TICK).await;
                match looks.upgrade() {
                    Some(host) if !host.is_closed() => host.polls(),
                    _ => return,
                }
            }
        });
        host
    }

    /// Whether nothing is left for a process holding this to hold it for.
    pub fn is_idle(&self) -> bool {
        lock(&self.state).is_idle()
    }

    pub fn is_closed(&self) -> bool {
        lock(&self.state).closed
    }

    /// The record of the run in view, where what this process writes on its own is kept.
    pub fn record(&self) -> Option<std::path::PathBuf> {
        let state = lock(&self.state);
        let shown = state.current.or(state.stopping).or(state.last)?;
        state.held.get(&shown)?.driven.running().at()
    }

    /// Moves on when [`Host::record`] may be another, and at whatever else a wait may be on.
    pub fn changes(&self) -> watch::Receiver<u64> {
        lock(&self.state).spoke.subscribe()
    }

    /// Does what one frontend asked, and answers it.
    pub async fn asked(self: &Arc<Self>, client: &str, said: Map<String, Value>) -> Done {
        let does = said.get("do").and_then(Value::as_str).unwrap_or("");
        let known = |one: &&str| one.starts_with("env.") || one.starts_with("chat.");
        if !ASKED.contains(&does) && !known(&does) {
            return Err(No::new(format!("no such request: '{does}'")));
        }
        let (id, name) = {
            let state = lock(&self.state);
            let found = state.frontends.iter().find(|one| one.1.client == client);
            match found {
                Some((id, one)) => (*id, one.name.clone()),
                None => return Err(No::new(UNATTACHED)),
            }
        };
        let by = By {
            id,
            client: client.to_owned(),
            name,
        };
        match does {
            "start" => self.start(&by, said).await,
            "say" => self.say(&by, &said),
            "unsay" => self.unsay(&by, &said),
            "answer" => self.answer(&by, &said).await,
            "face" => self.face(&said),
            "stop" => self.stop(&by),
            "force" => self.force(&by),
            "afk" => self.afk(&by, &said),
            "claim" => self.claim(&by, &said),
            "release" => self.release(&by, &said),
            "board" => self.board(&by, &said),
            "aside" => self.aside(&by, &said).await,
            "unaside" => self.unaside(&by, &said).await,
            "status" => Ok(self.status()),
            "detach" => {
                self.detach(client);
                Ok(Map::new())
            }
            "quit" => {
                self.close().await;
                Ok(Map::new())
            }
            _ if does.starts_with("env.") => self.env_asked(&by, does, &said).await,
            _ => match does.strip_prefix("chat.") {
                Some(does) => {
                    let mut said = said.clone();
                    said.insert("do".into(), json!(does));
                    self.chats(&by.name, &by.client, &said).await
                }
                None => Err(No::new(format!("no such request: '{does}'"))),
            },
        }
    }

    /// Does what was asked of the chat here from outside every frontend, and answers it.
    pub async fn chatted(self: &Arc<Self>, said: Map<String, Value>) -> Done {
        let by = said.get("by").and_then(Value::as_str).unwrap_or("");
        self.chats(by, "", &said).await
    }

    /// Closes this where it is idle and `may` allows it, and answers whether it did. Whoever comes
    /// meanwhile either keeps it up or is refused as by one that has closed: never taken on and
    /// let go of at once.
    pub async fn closes_idle(self: &Arc<Self>, may: impl FnOnce() -> bool) -> bool {
        self.is_idle() && may() && self.closes(true).await
    }

    /// Closes every run here and lets every frontend go, telling each why, and waits a while
    /// for the runs to let go of what they made.
    pub async fn close(self: &Arc<Self>) {
        self.closes(false).await;
    }

    /// Closes this, or answers false where it is to be idle for that and is not.
    async fn closes(self: &Arc<Self>, only_idle: bool) -> bool {
        let (runs, until, sides) = {
            let mut state = lock(&self.state);
            if only_idle && !state.is_idle() {
                return false;
            }
            let going: Vec<u64> = state.current.into_iter().chain(state.stopping).collect();
            let runs: Vec<_> = going
                .iter()
                .filter_map(|one| Some(state.held.get(one)?.driven.running()))
                .collect();
            if !state.closed {
                // Told before what they ask is let go of, as where one is stopped.
                for one in &runs {
                    one.stop();
                }
                for one in &going {
                    state.releases(*one);
                }
                if let Some(current) = state.current {
                    state.drops(current, "stopped");
                }
                state.current = None;
                state.stopping = None;
                state.snap_run();
                for one in state.frontends.keys().copied().collect::<Vec<_>>() {
                    state.lets_go(one, "the host was closed");
                }
                state.gives_up(None);
                state.closed = true;
                state.wakes();
            }
            let sides = state.asides.ends();
            let until = *state
                .letting_go
                .get_or_insert_with(|| Instant::now() + LETTING_GO);
            (runs, until, sides)
        };
        for one in runs {
            one.force();
        }
        let ends = futures_util::future::join(self.runs_ended(), sides);
        let ends = tokio::time::timeout_at(until, ends);
        let _ = tokio::join!(self.desk.closes(), ends);
        true
    }

    /// Waits a while longer for the runs of a host that is closed: one waits for its worker, and
    /// writes down how it ended after.
    pub async fn settles(&self) {
        let given_up = lock(&self.state).letting_go;
        let least = Instant::now() + RECORDING;
        let until = given_up.map_or(least, |at| least.max(at + (SETTLING - LETTING_GO)));
        let _ = tokio::time::timeout_at(until, self.runs_ended()).await;
    }

    async fn runs_ended(&self) {
        let mut spoke = lock(&self.state).spoke.subscribe();
        while lock(&self.state).held.values().any(|one| one.going) {
            if spoke.changed().await.is_err() {
                return;
            }
        }
    }

    /// Says what is open, what is running and what it spent, as it changes.
    fn polls(self: &Arc<Self>) {
        let mut state = lock(&self.state);
        let shown = state.current.or(state.stopping).or(state.last);
        state.snap_sessions(shown);
        state.snap_calls();
        state.snap_spending();
        // The record is named a moment after its run starts, and nothing announces it.
        state.snap_run();
        state.snap_board();
        state.folds();
        drop(state);
        self.lists_envs();
        self.desk.ticks();
    }
}

/// The frontend that asks something.
struct By {
    id: u64,
    client: String,
    name: String,
}

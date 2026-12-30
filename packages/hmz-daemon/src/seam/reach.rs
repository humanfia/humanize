//! What opens agents and environments, and what they are kept and charged by.

use std::collections::HashMap;
use std::path::Path;
use std::sync::{Arc, Mutex, OnceLock};
use std::time::{Duration, Instant, SystemTime};

use crate::wire::harness::{Account, Model, Strictness, Usage as Tokens};
use async_trait::async_trait;
use serde_json::Value;
use tokio::sync::mpsc;
use tokio_util::sync::CancellationToken;

use super::agent::AgentDriver;
use super::env::EnvDriver;
use super::failure::Failure;
use super::money::Counting;

/// How an agent is to be driven, beyond what its spec says.
#[derive(Clone, Default)]
pub struct Driving {
    /// What the run calls it, or "" for a name of its own.
    pub name: String,
    /// What whoever gave it knows it by, as `-a` spells that before it, or "" for its name.
    pub role: String,
    /// Whether the harness's own memory across sessions is left on.
    pub memory: bool,
    /// What puts its fence up, or "" for what the settings choose.
    pub fence: String,
    /// How well what its turns spend is to be counted, for the finite cost limits of its run to
    /// hold them; None where any counting will do.
    pub strictness: Option<Strictness>,
    /// The nous book its run goes by to its end, or None for it to be read for each turn.
    pub nous: Option<Arc<dyn Nous>>,
    /// The price list its run goes by to its end, set before a session of it is opened; or None
    /// for the one kept as it is opened.
    pub prices: Option<Arc<OnceLock<Arc<dyn Prices>>>>,
    /// Whether it is a copy of another agent opened here, whose sessions it may fork then.
    pub copies: bool,
    /// Whether it answers beside the work alone, and is to start nothing that goes on by itself:
    /// its harness is given no goals.
    pub beside: bool,
}

/// Opens agents.
#[async_trait]
pub trait Agents: Send + Sync {
    /// The agent an `-a` spells: refused where it cannot be read, or its account is not saved.
    async fn open(&self, spec: &str, driving: Driving) -> Result<Arc<dyn AgentDriver>, Failure>;
}

/// What a role of a flow asks of its environment. An amount that is 0 asks for none.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Need {
    /// The flow, as a message names it.
    pub flow: String,
    pub role: String,
    /// The one driver the role is typed as, which it never falls back off.
    pub driver: Option<String>,
    /// The machine mixins it declares, by the names of their classes: it never falls back onto a
    /// driver that does not serve them all.
    pub mixins: Vec<String>,
    pub cpu_count: u64,
    /// Bytes.
    pub memory: u64,
    pub gpu_count: u64,
    /// Bytes each GPU must have.
    pub gpu_memory: u64,
    pub image: String,
}

/// Opens environments.
#[async_trait]
pub trait Envs: Send + Sync {
    /// A directory of this machine.
    async fn local(&self, workdir: &Path) -> Result<Arc<dyn EnvDriver>, Failure>;
    /// The environment an `-e` spells, on the machine it names and no other.
    async fn open(&self, spec: &str) -> Result<Arc<dyn EnvDriver>, Failure>;
    /// The environment an `-e` spells for a role, opened on the first machine that can hold it:
    /// the one named, and then each it falls back to, which `moved` is told of in a line, with
    /// what an `-e` of it spells.
    /// Dropped before it answers, it leaves nothing open.
    async fn open_for(
        &self,
        spec: &str,
        _need: &Need,
        _moved: &(dyn Fn(String, String) + Send + Sync),
    ) -> Result<Arc<dyn EnvDriver>, Failure> {
        self.open(spec).await
    }
    /// Whether no machine that a driver's settings, saved under a name, bring up can fence what
    /// runs there; None where the driver does not say. Nothing is brought up for it.
    async fn unfenced(&self, _driver: &str, _name: &str, _saved: &Value) -> Option<bool> {
        None
    }
}

/// The accounts agents run as.
pub trait Accounts: Send + Sync {
    /// The account of a harness by its name, or None where none is saved under it.
    fn find(&self, harness: &str, name: &str) -> Result<Option<Account>, Failure>;
}

/// The models an account was last offered.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Offered {
    pub models: Vec<Model>,
    /// The day it was asked for them, as `2026-09-09`, or "" where nothing says.
    pub asked: String,
}

/// The models accounts were offered, as they are kept. Nothing is asked of a harness.
pub trait Models: Send + Sync {
    /// What an account of a harness was offered, or None where it was never asked. `account` is
    /// "" for whoever this machine's CLI is signed in as.
    fn offered(&self, harness: &str, account: &str) -> Option<Offered>;
}

/// One route a turn is taken at: a harness, an account, a model and an effort.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Route {
    /// The nous it is a route of, by the name the book gives it.
    pub nous: String,
    pub harness: String,
    pub provider: String,
    pub model: String,
    pub effort: String,
}

/// What a walk through a nous comes to next.
#[derive(Debug, Clone, PartialEq)]
pub enum Step {
    Take(Route),
    Wait(Duration),
    /// Every way is tried: the last failure is the turn's.
    Spent,
}

/// What a walk waits before, as whoever follows the turn is told of it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Again {
    /// The route just tried is tried again: for the `taken`th time beyond the first, of `goes`.
    Route { taken: u32, goes: u32 },
    /// The whole of a virtual nous is walked again.
    Nous { name: String, taken: u32, goes: u32 },
}

/// One turn's walk through a nous.
pub trait Walk: Send {
    /// Where to go, after an attempt that failed with `fault`, or None for the first.
    /// `skipped` for a route given up before anything was asked of it.
    ///
    /// After a [`Step::Wait`] that was waited out it is asked again with the same fault.
    fn next(&mut self, fault: Option<&str>, skipped: bool) -> Step;
    /// What the wait just given is before, or None where there is nothing to say of it.
    fn again(&self) -> Option<Again> {
        None
    }
    /// The turn landed on the last route given.
    fn landed(&mut self);
    /// Tokens the attempt at the last route given has spent, beyond those said before.
    fn spent(&mut self, _tokens: u64) {}
}

/// What each balance node a conversation walked through picked the last time a turn of it
/// landed, which its next turn tries first. One of its own for each conversation.
#[derive(Debug, Clone, Default)]
pub struct Picked(pub Arc<Mutex<HashMap<String, String>>>);

/// Somewhere a turn at a nous may be taken.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Reached {
    pub route: Route,
    /// Whether the driver there has not said what it is, still getting ready or having failed in a
    /// way that passes, so that nothing is known of what it takes.
    pub unsaid: bool,
}

/// The nous book, as it was once read: a run holds one reading, and a chat reads it for each turn.
/// Only [`Nous::routes`] asks a harness driver anything.
#[async_trait]
pub trait Nous: Send + Sync {
    /// The walk of the first turn of a conversation.
    fn walk(&self, root: &str) -> Result<Box<dyn Walk>, Failure>;
    /// The walk of a turn of a conversation whose earlier ones landed as `picked` holds. `prices`
    /// is what the `cost` strategy goes by.
    fn carries(
        &self,
        root: &str,
        _picked: &Picked,
        _prices: Option<Arc<dyn Prices>>,
    ) -> Result<Box<dyn Walk>, Failure> {
        self.walk(root)
    }
    /// Everywhere a turn at each of these nous may be taken, for which each driver there is asked
    /// what it is: all of them at once, so that those not ready are waited for only once.
    async fn routes(&self, roots: &[String]) -> Vec<Result<Vec<Reached>, Failure>>;
    /// The routes a turn at a nous comes to where none of them can take it, in that order.
    fn candidates(&self, root: &str) -> Result<Vec<Route>, Failure>;
    /// Where an agent configured at a nous starts: the first route its walk names, whatever has
    /// been seen to fail.
    fn entry(&self, root: &str) -> Result<Route, Failure>;
}

/// Reads the nous book as it now stands.
pub trait Books: Send + Sync {
    fn read(&self) -> Result<Arc<dyn Nous>, Failure>;
}

/// What some tokens came to.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Quote {
    pub dollars: f64,
    /// Whether every token of it had a price.
    pub complete: bool,
    pub counting: Counting,
}

/// The price list, as a run read it when it started.
pub trait Prices: Send + Sync {
    fn quote(&self, model: &str, tokens: &Tokens) -> Result<Quote, Failure>;
    /// What `session.open` hands a harness driver of the list.
    fn sheet(&self) -> Value;
    /// These prices as they stand now, where there are any that may change: a session is priced by
    /// the list its driver marks its requests by.
    fn pinned(&self) -> Option<Arc<dyn Prices>> {
        None
    }
}

/// The coganchor controller of this machine.
#[async_trait]
pub trait Controller: Send + Sync {
    /// Opens a session with it, which ends with all it started once dropped or closed.
    async fn open(&self) -> Result<Arc<dyn ControllerSession>, Failure>;
}

#[async_trait]
pub trait ControllerSession: Send + Sync {
    async fn call(&self, method: &str, params: Value) -> Result<Value, Failure>;
    /// The notifications for one id of this session: a turn, an exec, a tunnel, a worker.
    ///
    /// From its first to its last; `closed` instead of the rest where the session goes first, or
    /// a worker is stopped.
    fn follow(&self, id: &str) -> mpsc::UnboundedReceiver<(String, Value)>;
    /// Opens a callbacks handle, whose every line is answered by this until the handle is
    /// closed by `callbacks.close`, or the session is.
    async fn answers(&self, _answering: Arc<dyn Answers>) -> Result<String, Failure> {
        Err(Failure::refused(501, "This session serves no callbacks."))
    }
    fn close(&self);
}

/// A line a turn's command, or a flow's worker, sent back.
#[derive(Debug, Clone)]
pub struct Asked {
    /// The turn or the worker, by its handle.
    pub of: String,
    /// `flow` for a worker's; `tools`, `cli`, `hook` or `said` for a turn's.
    pub kind: String,
    pub line: String,
    /// Set once nobody waits for the answer.
    pub cancelled: CancellationToken,
}

/// Answers what is sent back to a callbacks handle.
#[async_trait]
pub trait Answers: Send + Sync {
    /// The line to answer, or None for none. A failure closes the connection it came on.
    async fn answer(&self, asked: Asked) -> Result<Option<String>, Failure>;
}

/// The clock limits and waits go by, which a test sets.
#[async_trait]
pub trait Clock: Send + Sync {
    fn now(&self) -> Instant;
    fn wall(&self) -> SystemTime;
    async fn sleep(&self, lasting: Duration);
}

/// The machine's.
pub struct SystemClock;

#[async_trait]
impl Clock for SystemClock {
    fn now(&self) -> Instant {
        Instant::now()
    }
    fn wall(&self) -> SystemTime {
        SystemTime::now()
    }
    async fn sleep(&self, lasting: Duration) {
        tokio::time::sleep(lasting).await;
    }
}

/// Everything a run is made with.
#[derive(Clone)]
pub struct Parts {
    pub agents: Arc<dyn Agents>,
    pub envs: Arc<dyn Envs>,
    pub records: Arc<dyn super::record::Records>,
    pub clock: Arc<dyn Clock>,
}

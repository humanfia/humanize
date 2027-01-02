//! Flows: found by a path or an id, asked what they declare, and run.

use std::path::{Path, PathBuf};
use std::sync::{Arc, OnceLock};

use crate::wire::flow::FlowSpec;
use async_trait::async_trait;
use serde_json::{Map, Value};

use super::failure::Failure;
use super::money::{Budget, Cap};
use super::reach::{Nous, Prices};
use super::run::{Outworlder, Running};
use crate::flow::{Printed, Ready};

/// The flow a reference names, its files on the machine it was read on.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Found {
    /// The reference, as it was written.
    pub named: String,
    /// The directory of its package, on the machine it was read on.
    pub at: PathBuf,
    /// Which of the package's flows it is.
    pub entry: String,
    /// The id without its version, or the absolute path of its package, links resolved: what its
    /// `ref` is of, before `:` and its entry.
    pub place: String,
    /// The entry's name and line in its `hmz.toml`, or the package's where the entry says none.
    pub name: String,
    pub description: String,
    /// Every entry its `hmz.toml` has: key, name and line.
    pub entries: Vec<(String, String, String)>,
    /// The package's format: `0` runs in Humanize's own worker, `1` in what `exec` says.
    pub format: String,
    /// `[exec].command` of a format 1 package.
    pub exec: Option<Vec<String>>,
    /// `[exec].setup` of its package, as its `hmz.toml` says it.
    pub setup: Option<Vec<String>>,
    /// The PEP 508 requirements of what it imports beside `hmz.flows`, as its package writes them.
    pub dependencies: Vec<String>,
    /// Where it was named by an id: the commit fetched, which a worker on another machine is
    /// fetched at too.
    pub pinned: Option<crate::flow_ids::Pinned>,
    /// Whether it was read on the machine of the flow_env, being another than this one.
    pub far: bool,
}

impl Found {
    /// Its `ref`: its place, `:` and its entry.
    pub fn reference(&self) -> String {
        format!("{}:{}", self.place, self.entry)
    }

    /// The id without its version, for a flow named by an id.
    pub fn id_place(&self) -> Option<String> {
        self.pinned.as_ref().map(|_| self.place.clone())
    }

    /// The directory of its checkout, or of the copy its setup ran in, for a flow named by an id.
    pub fn root(&self) -> Option<String> {
        self.pinned.as_ref().map(|one| one.fetched.root.clone())
    }
}

/// The machine a flow is read on.
pub use crate::flow_ids::fetching::Machine;

/// Flows, by a path or an id.
#[async_trait]
pub trait Flows: Send + Sync {
    /// Finds a flow, on the machine `on`: a path taken from the directory `from` there, an id
    /// fetched there at `commit` where that is given, and set up: `FlowNotFound` where there is
    /// none, `FlowRefError` for a text that is no path and no id.
    async fn find(
        &self,
        from: &Path,
        named: &str,
        on: &Machine,
        commit: Option<&str>,
    ) -> Result<Found, Failure>;
    /// What the `hmz.toml` of a flow says, fetching nothing and running nothing: for an id, of a
    /// checkout already there, or as the catalogue lists it.
    async fn look(&self, from: &Path, named: &str, on: &Machine) -> Result<Found, Failure>;
}

/// Asks flows what they declare, in a worker started for it.
#[async_trait]
pub trait Declares: Send + Sync {
    async fn describe(&self, flow: &Found) -> Result<FlowSpec, Failure>;
    /// The params of a call as the flow's model writes them, or `ParamsError`.
    async fn params(
        &self,
        flow: &Found,
        given: Map<String, Value>,
    ) -> Result<Map<String, Value>, Failure>;
    /// Both at once, the code of the flow run but once for them.
    async fn both(&self, flow: &Found, given: Map<String, Value>) -> Result<Both, Failure> {
        let spec = self.describe(flow).await?;
        Ok((spec, self.params(flow, given).await))
    }
    /// The same, for an epic that starts: the worker that answered may be kept to run it. What the
    /// flow printed as it was loaded is in `printed`, whatever came of it.
    async fn stays(
        &self,
        flow: &Found,
        given: Map<String, Value>,
        _printed: &Arc<Printed>,
    ) -> Result<(Both, Option<Arc<Ready>>), Failure> {
        Ok((self.both(flow, given).await?, None))
    }
}

/// What a flow declares, and the params of a call or why they are refused.
pub type Both = (FlowSpec, Result<Map<String, Value>, Failure>);

/// What an epic was admitted with, beside what it was given.
#[derive(Clone, Default)]
pub struct Admitted {
    /// What it may spend as it was asked for, and what is left of that once it has picked another
    /// epic up: [`Launch::budget`] is what was left as it was admitted.
    pub cap: Cap,
    /// Both as pydantic writes them, whether a limit nobody set is graceful too: as asked, and as
    /// left.
    pub budgets: [Value; 2],
    /// Its params as the flow's own model writes them.
    pub params: Map<String, Value>,
    /// Whether it is started in a conversation of Ai-chan's.
    pub ai: bool,
    /// Where the first turn of each agent of each role is taken, as `-a` spells it: what a role
    /// named by a virtual nous is recorded as.
    pub concrete: Vec<(String, Vec<String>)>,
    /// Where else a role nobody gave an environment may go, in order, as `-e` spells it: tried
    /// where the one of [`Launch::envs`], or [`Launch::flow_env`] by that name, cannot be reached
    /// or falls short of what the role asks for. Each environment acquired of a pool is on
    /// the first that holds it.
    pub others: Vec<(String, Vec<String>)>,
    /// What [`Running::about`] says of it, but for `names`, which are the engine's to give.
    pub about: Map<String, Value>,
    /// The nous book its turns are walked through until it ends.
    pub nous: Option<Arc<dyn Nous>>,
    /// The price list it is priced by until it ends, set before it is run.
    pub prices: Arc<OnceLock<Arc<dyn Prices>>>,
    /// The worker that answered what its flow declares, for it to run in where its flow runs in
    /// the workspace.
    pub ready: Option<Arc<Ready>>,
    /// What its flow printed as it was loaded for that, where it was told already: what another
    /// worker prints as it loads the flow again is not.
    pub printed: Option<Arc<[String]>>,
}

impl std::fmt::Debug for Admitted {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        let mut said = f.debug_struct("Admitted");
        said.field("cap", &self.cap)
            .field("ai", &self.ai)
            .field("concrete", &self.concrete)
            .finish_non_exhaustive()
    }
}

/// An epic to be run, everything it was given checked against what the flow declares.
#[derive(Debug, Clone)]
pub struct Launch {
    pub workspace: PathBuf,
    pub flow: Found,
    pub spec: FlowSpec,
    pub task: String,
    pub attempt: String,
    /// As they were given.
    pub params: Map<String, Value>,
    /// The agents of each role, as `-a` spells them, in the order they were given.
    pub agents: Vec<(String, Vec<String>)>,
    /// The environment of each role and pool, as `-e` spells one.
    pub envs: Vec<(String, String)>,
    pub flow_env: Option<String>,
    pub budget: Budget,
    /// Whether nothing may be spent that the budget cannot hold to the cent.
    pub strictly_capped: bool,
    pub profile_flow: bool,
    pub profile_environment: bool,
    /// The backup targets the epic goes to, by name.
    pub backup: Vec<String>,
    /// The epic picked up, by its directory.
    pub resume: Option<PathBuf>,
    pub admitted: Admitted,
}

impl Launch {
    /// What it may spend: what was left of that as it was admitted, until it has picked another
    /// epic up, and from then on what its line had left by then.
    pub fn may_spend(&self) -> Budget {
        let left = self.admitted.cap.left.get();
        left.copied().unwrap_or(self.budget)
    }

    /// Where else a role may go, in order, as [`Admitted::others`] has it.
    pub fn others(&self, role: &str) -> impl Iterator<Item = &str> {
        let others = self.admitted.others.iter();
        let others = others.filter(move |one| one.0 == role);
        others.flat_map(|one| &one.1).map(String::as_str)
    }

    /// The same, as clients are told of it: only the cost may be another than as it was admitted.
    pub fn told(&self) -> Value {
        let mut told = self.admitted.budgets[1].clone();
        if self.admitted.cap.left.get().is_some() {
            told["cost"] = self.may_spend().to_json()["cost"].take();
        }
        told
    }
}

/// What runs a flow.
#[async_trait]
pub trait Engine: Send + Sync {
    /// Makes a run ready. Nothing of the flow runs, and nothing is written down, before
    /// [`Running::run`] is called.
    ///
    /// It opens no environment and reaches no other machine: nothing can stop a start before it is
    /// answered, so whatever may take long is done as the run runs, where a stop ends it.
    async fn load(
        &self,
        launch: Launch,
        outworlder: Arc<dyn Outworlder>,
    ) -> Result<Arc<dyn Running>, Failure>;
}

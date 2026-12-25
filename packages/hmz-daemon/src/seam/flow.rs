//! Flows: found by a name, asked what they declare, and run.

use std::path::{Path, PathBuf};
use std::sync::Arc;

use async_trait::async_trait;
use hmz_wire::flow::FlowSpec;
use serde_json::{Map, Value};

use super::failure::Failure;
use super::money::Budget;
use super::run::{Outworlder, Running};

/// The flow a name means in a workspace, its files on this machine.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Found {
    /// The name, as it is to be said to mean this flow again.
    pub named: String,
    /// The directory of its package.
    pub at: PathBuf,
    /// Which of the package's flows it is.
    pub entry: String,
    /// The package's format: `0` runs in Humanize's own worker, `1` in what `exec` says.
    pub format: String,
    /// `[exec].command` of a format 1 package.
    pub exec: Option<Vec<String>>,
}

/// What flows there are, by name.
#[async_trait]
pub trait Flows: Send + Sync {
    /// Finds a flow, fetching what is not here yet: `FlowNotFound` where there is none, saying what
    /// may have been meant. `from` is the directory of the flow that names it, None for a person.
    async fn find(
        &self,
        workspace: &Path,
        named: &str,
        from: Option<&Path>,
    ) -> Result<Found, Failure>;
    /// The flows a workspace offers by a bare name, each with what it is about.
    async fn offered(&self, workspace: &Path) -> Vec<(String, String)>;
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
}

/// What runs a flow.
#[async_trait]
pub trait Engine: Send + Sync {
    /// Makes a run ready. Nothing of the flow runs, and nothing is written down, before
    /// [`Running::run`] is called.
    async fn load(
        &self,
        launch: Launch,
        outworlder: Arc<dyn Outworlder>,
    ) -> Result<Arc<dyn Running>, Failure>;
}

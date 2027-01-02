//! What everything an epic is given is checked against.

use std::sync::Arc;

use crate::wire::harness::{AgentCheckResult, Permission, Strictness};
use async_trait::async_trait;
use serde_json::Value;

use super::drivers::Drivers;
use super::holding::Reach;
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::flow::{Declares, Flows};
pub use crate::seam::reach::Books;
use crate::seam::reach::{Accounts, Prices, Route as Turn};

/// The price list, kept and fetched.
#[async_trait]
pub trait Listings: Send + Sync {
    /// Whether what is kept is stale or missing, and fetching it is not turned off.
    fn due(&self) -> bool;
    /// Has it fetched, where it is due, and goes on.
    fn refresh(&self);
    /// Has it fetched, where it is due, and waits for no longer than a fetch may take. Every way
    /// that goes wrong leaves what was kept.
    async fn ready(&self);
    /// Reads what is kept: refused where it gives a price that is not a finite number.
    fn read(&self) -> Result<Arc<dyn Prices>, Failure>;
}

/// What an agent is asked before it is opened.
#[derive(Debug, Clone, PartialEq)]
pub struct Check {
    /// The role it is given to, which what it is refused with is said of.
    pub role: String,
    pub at: Turn,
    pub strictness: Strictness,
    pub permission: Permission,
    pub reach: Reach,
    /// Whether this machine is asked what it can put up.
    pub probe: bool,
}

/// Asks the drivers what admission turns on, and starts no session.
#[async_trait]
pub trait Checks: Send + Sync {
    /// `HarnessUnrecoverable` for a model, an effort or an account the harness cannot be
    /// configured at.
    async fn agent(&self, check: Check) -> Result<AgentCheckResult, Failure>;
    /// Has the driver of an agent that a role is given load what it is to answer by. What is wrong
    /// is told once it is asked.
    async fn readies(&self, _role: &str, _at: Turn) {}
    /// Whether no machine of an env driver's settings, saved under a name, can fence what runs
    /// there; None for one that does not say.
    async fn unfenced(&self, _driver: &str, _name: &str, _config: &Value) -> Option<bool> {
        None
    }
}

/// What everything an epic is given is checked against, in one workspace.
#[derive(Clone)]
pub struct Grounds {
    pub places: Places,
    pub flows: Arc<dyn Flows>,
    pub declares: Arc<dyn Declares>,
    /// What asks a flow on the machine of a flow_env what it declares, where that is another.
    pub loads: Option<crate::flow_names::serving::Loads>,
    pub drivers: Arc<dyn Drivers>,
    pub accounts: Arc<dyn Accounts>,
    pub books: Arc<dyn Books>,
    pub listings: Arc<dyn Listings>,
    pub checks: Arc<dyn Checks>,
}

//! What a harness says of an agent before any session of it is opened.

use crate::wire::harness::{
    Account, Agent, AgentCheckParams, AgentCheckResult, Permission, Strictness,
};

use super::Harnesses;
use super::plan::Plan;
use crate::plugins::Wanted;
use crate::seam::Failure;

/// What is asked of it.
#[derive(Debug, Clone)]
pub struct Asking {
    /// What the run calls the agent.
    pub name: String,
    pub harness: String,
    pub model: String,
    pub effort: String,
    pub account: Option<Account>,
    pub strictness: Strictness,
    pub permission: Permission,
    /// The directories of this machine it may work in.
    pub dirs: Vec<String>,
    pub elsewhere: bool,
    pub fenceless: bool,
    /// Whether this machine is asked what it can put up.
    pub probe: bool,
}

impl Harnesses {
    /// How well what its turns spend is known, and what would hold it: nothing is started for it
    /// but its driver.
    pub async fn check(&self, asked: Asking) -> Result<AgentCheckResult, Failure> {
        let found = self.finds(&asked.harness, Wanted::Driven).await?;
        let (plugin, command, harness) = found.ok_or_else(|| {
            let why = format!("There is no harness driver {}.", asked.harness);
            Failure::new("HarnessNotInstalled", why)
        })?;
        let plan = Plan {
            plugin,
            harness,
            command,
            provider: String::new(),
            account: asked.account,
            model: asked.model,
            effort: asked.effort,
        };
        let agent = Agent {
            name: asked.name,
            harness: plan.harness.clone(),
            command: plan.command.clone(),
            model: plan.model.clone(),
            effort: plan.effort.clone(),
            service_tier: None,
            account: plan.account.clone(),
            goals: None,
            memory: None,
            memory_dir: None,
            fence_backend: None,
            strictness: asked.strictness,
            offered: None,
        };
        let params = AgentCheckParams {
            agent,
            permission: asked.permission,
            dirs: asked.dirs,
            elsewhere: asked.elsewhere,
            fenceless: asked.fenceless,
            probe: asked.probe,
        };
        self.checks(&plan, params).await
    }
}

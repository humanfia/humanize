//! Whether an agent whose CLI its driver has this process start could be held to its permission
//! at all, before anything is opened for it.

use std::path::Path;

use super::Harnesses;
use super::composing::fence::{Fence, Machine, holds_nothing, rules};
use super::composing::guard::stores;
use super::composing::session::is_native;
use super::plan::Plan;
use crate::coganchor::fence::{able, chosen};
use crate::seam::Failure;
use crate::store::settings::read;
use crate::wire::harness::{AgentCheckParams, AgentCheckResult, Predicted, Prediction, method};

/// Where a fence is drawn where no directory is known: any but `/` stands for one made later, as
/// what is asked of it reads no path.
const SOMEWHERE: &str = "/somewhere";

impl Harnesses {
    /// Asks a harness driver whether an agent can be driven so, and this machine what would hold it
    /// where that is not its driver's to say.
    pub(super) async fn checks(
        &self,
        plan: &Plan,
        mut asked: AgentCheckParams,
    ) -> Result<AgentCheckResult, Failure> {
        let driving = self.driving(&plan.plugin).await?;
        if !driving.starts() {
            return driving.call(method::AGENT_CHECK, &asked).await;
        }
        // What its owner starts is held by that, which the driver knows nothing of.
        let probes = std::mem::replace(&mut asked.probe, false);
        let mut said = driving.call(method::AGENT_CHECK, &asked).await?;
        asked.probe = probes;
        self.admits(plan, &asked, &mut said).await?;
        Ok(said)
    }

    /// Says what would hold such an agent, over what its driver said of its CLI alone.
    async fn admits(
        &self,
        plan: &Plan,
        asked: &AgentCheckParams,
        said: &mut AgentCheckResult,
    ) -> Result<(), Failure> {
        let is_native_holding = |said: &AgentCheckResult| {
            let predicted = said.prediction.as_ref();
            predicted.is_some_and(|one| one.holder == Predicted::Native)
        };
        // One that starts no program is held by its driver, which has said how.
        if !plan.needs_environment() {
            return Ok(());
        }
        if !said.unheld.is_empty() {
            // Refused by the CLI itself, wherever it is put.
            said.prediction = Some(Prediction {
                holder: Predicted::Refused,
                why: said.unheld.clone(),
            });
            return Ok(());
        }
        let settings = read(&self.places.settings_toml());
        let rules = rules(&asked.permission)?;
        let is_free = holds_nothing(&rules, asked.permission.network);
        let is_native = is_native_holding(said) && is_native(&settings, &plan.harness);
        said.prediction = Some(Prediction {
            holder: match asked.elsewhere && !asked.fenceless {
                _ if is_free => Predicted::None,
                true => Predicted::Placement,
                false if is_native => Predicted::Native,
                false => Predicted::Start,
            },
            why: String::new(),
        });
        // One that may be put where a machine can fence it is judged there.
        let is_placed = asked.elsewhere && !asked.fenceless;
        if !asked.probe || is_free || is_native || is_placed {
            return Ok(());
        }
        let machine = Machine::known();
        let network = asked.permission.network;
        let draws =
            |at: &str| Fence::of(rules.clone(), network, Path::new(at), Vec::new(), &machine);
        let mut fence = draws(SOMEWHERE)?;
        fence.private = stores(&self.places)?;
        let fences = asked.dirs.iter().map(|one| draws(one));
        let fences = fences.collect::<Result<Vec<_>, _>>()?;
        if std::iter::once(&fence).chain(&fences).any(Fence::is_open) {
            // Somewhere a session of it may work, that holds nothing.
            return Ok(());
        }
        let harness = &plan.harness;
        let why = match self.controller() {
            None => "there is no coganchor controller to put a fence up by".to_owned(),
            Some(controller) => {
                let session = controller.open().await?;
                let own = asked.agent.fence_backend.as_ref().map(|one| one.as_str());
                let backend = own.unwrap_or_else(|| chosen(&settings));
                let told = able(&session, Some(fence.told()), backend, false).await;
                session.close();
                let told = told?;
                // Whether it can hold what that carves out of a path is asked of each session.
                if told["fs"] == true && (network || told["net"] == true) {
                    return Ok(());
                }
                let none = || "this machine has nothing that puts one up".to_owned();
                told["unheld"].as_str().map_or_else(none, str::to_owned)
            }
        };
        let mut unheld = format!(
            "{harness} cannot be held to its permission on this machine: it does not hold itself \
             to that, and no fence can be put around it here: {why}"
        );
        if asked.elsewhere {
            unheld.push_str(
                "; nor elsewhere: every runtime it may be put on says its machines cannot fence",
            );
        }
        said.unheld = unheld;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use serde_json::json;

    use super::*;

    /// A fence of a directory that is `/` holds nothing where the agent may write all of it.
    #[test]
    fn a_fence_at_the_root_is_open() {
        let said = json!({"preset": "workspace-write", "network": true});
        let rules = rules(&serde_json::from_value(said).unwrap()).unwrap();
        let machine = Machine::known();
        let at = |at: &str| Fence::of(rules.clone(), true, Path::new(at), Vec::new(), &machine);
        assert!(at("/").unwrap().is_open());
        assert!(!at(SOMEWHERE).unwrap().is_open());
    }
}

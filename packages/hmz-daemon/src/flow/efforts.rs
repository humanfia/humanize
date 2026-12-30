//! The effort of one turn: refused, where it cannot be had, before anything of the turn is begun.

use std::collections::BTreeSet;

use crate::wire::flow::{ErrorKind, Mode};

use super::epic::Agent;
use super::failing::failure;
use super::permission;
use super::sessions::Session;
use crate::seam::Failure;
use crate::seam::agent::Rung;

/// The effort of one turn as it is asked for, None for the agent's own.
pub async fn asked(agent: &Agent, said: Option<String>) -> Result<Option<String>, Failure> {
    let said = said.filter(|one| !one.is_empty());
    if agent.driver.harness() == "acp" {
        if said.is_none_or(|one| one == "auto") {
            return Ok(None);
        }
        let why = format!("{}: no per-turn reasoning effort", agent.role);
        return Err(failure(ErrorKind::UnsupportedOperation, why));
    }
    if let Some(effort) = &said {
        let has = agent.driver.words(effort).await;
        has.map_err(|why| Failure {
            message: format!("{}: {}", agent.role, why.message),
            ..why
        })?;
    }
    Ok(said)
}

/// Refuses a turn at an effort that nothing its session may go on at takes, under the grant of
/// the agent that opened it.
pub async fn is_met(session: &Session, effort: Option<&str>, prompt: &str) -> Result<(), Failure> {
    let Some(effort) = effort.filter(|one| *one != "auto") else {
        return Ok(());
    };
    let owner = &session.agent;
    let (of, forking) = session.goes_on_from();
    let modes = owner.grant.tools.iter().map(|one| match one.mode {
        Mode::Cli => "cli",
        Mode::Mcp => "mcp",
    });
    let asked = Rung {
        effort: effort.to_owned(),
        prompt: prompt.to_owned(),
        permission: permission::driven(&owner.grant.permission),
        modes: modes.map(str::to_owned).collect::<BTreeSet<_>>(),
        session: of,
        forking,
    };
    owner.driver.reaches(&asked).await
}

//! A chat's conversation taken to the model, the effort and the permission the chat was given.

use std::sync::Arc;

use crate::wire::harness::{How, Sigil};
use serde_json::{Map, json};

use super::runs;
use super::talk::Chat;
use super::turns::{Conversation, ahead};
use crate::harness::spec::AUTO;
use crate::seam::Failure;
use crate::seam::agent::AgentSession;
use crate::seam::record::Record;
use crate::session::lock;

impl Chat {
    /// Whether it was given another model or effort than its conversation runs at.
    pub(super) fn lags(&self) -> bool {
        let state = lock(&self.state);
        runs(&state.agent) != runs(&state.runs)
    }

    /// Has the harness's own commands move the conversation open to what the chat was given,
    /// where it calls each that is needed; else it is left as it runs. Whether the person stopped
    /// it meanwhile.
    pub(super) async fn shifts(&self, session: &Arc<dyn AgentSession>) -> bool {
        let (wanted, now, natives) = {
            let state = lock(&self.state);
            (
                state.agent.clone(),
                state.runs.clone(),
                state.natives.clone(),
            )
        };
        let ((model, effort), now) = (runs(&wanted), runs(&now));
        let mut lines = Vec::new();
        if model != now.0 {
            lines.push(("model", model));
        }
        if effort != now.1 {
            lines.push(("effort", effort));
        }
        let called = |name: &str| {
            let mut natives = natives.iter();
            natives.any(|one| one.sigil == Sigil::Slash && one.how == How::Call && one.name == name)
        };
        // No rung at all is not one a command can be told.
        if effort == AUTO || !lines.iter().all(|one| called(one.0)) {
            return false;
        }
        for (name, to) in &lines {
            let moved = self
                .turn(session, &format!("/{name} {to}"), (true, false))
                .await;
            {
                let mut state = lock(&self.state);
                // Also of one whose conversation is lost: what it is had in next is for the turn
                // after it, which is yet to be there to stop.
                state.turning = None;
                if std::mem::take(&mut state.interrupted) {
                    return true;
                }
            }
            if moved.is_err() {
                return false;
            }
        }
        if runs_at(session) == (model.to_owned(), effort.to_owned()) {
            lock(&self.state).runs = wanted;
        }
        false
    }

    /// Goes on in a conversation of a driver at the model and effort the chat was given: never in
    /// a new one where it cannot be carried on, but as it ran, saying why.
    pub(super) async fn driven(
        &self,
        record: &Arc<dyn Record>,
        session: &Arc<dyn AgentSession>,
        says: &str,
    ) -> Result<Conversation, Failure> {
        let (wanted, had, permission, held_to) = {
            let state = lock(&self.state);
            let permission = (state.permission.clone(), state.held_to.clone());
            let (agent, driver) = (state.agent.clone(), state.driver.clone());
            (agent, driver, permission.0, permission.1)
        };
        self.closes(session).await;
        let (kept, why) = self.kept(record);
        let says = ahead(says, &why);
        let carries = kept.is_some();
        let opened = match self.drives(&wanted).await {
            Err(why) => Err(why),
            Ok(driver) => match self.opens(&driver, kept.clone(), &permission, false).await {
                Ok(session) => Ok((driver, session)),
                Err(why) => {
                    driver.close().await;
                    Err(why)
                }
            },
        };
        match opened {
            Ok((driver, session)) => {
                {
                    let mut state = lock(&self.state);
                    state.driver = Some(driver);
                    state.runs = wanted;
                }
                if let Some(had) = had {
                    had.close().await;
                }
                Ok(Conversation {
                    session,
                    says,
                    carries,
                })
            }
            Err(why) => {
                let stays = {
                    let mut state = lock(&self.state);
                    state.agent = state.runs.clone();
                    let mut said = Map::new();
                    said.insert("agents".into(), json!([state.agent.to_json()]));
                    let (model, effort) = runs(&state.agent);
                    let stays = format!("This chat goes on with {model} at {effort}: {why}");
                    self.sets(state, said);
                    stays
                };
                let says = ahead(&says, &stays);
                let opened = self
                    .carries_on(kept.clone(), says.clone(), &permission, false)
                    .await;
                if opened.is_ok() || permission == held_to {
                    return opened;
                }
                // It may be the permission that refuses it, which is taken up next.
                self.carries_on(kept, says, &held_to, false).await
            }
        }
    }

    /// Goes on in a conversation held to the permission the chat was set: one that cannot be held
    /// here leaves the chat with the one it had, saying so.
    pub(super) async fn permitted(
        &self,
        record: &Arc<dyn Record>,
        session: &Arc<dyn AgentSession>,
        says: &str,
    ) -> Result<Conversation, Failure> {
        let had = lock(&self.state).held_to.clone();
        self.closes(session).await;
        let why = match self.goes_on(record, says).await {
            Ok(opened) => return Ok(opened),
            Err(why) => why,
        };
        {
            let mut state = lock(&self.state);
            state.permission.clone_from(&had);
            let mut said = Map::new();
            said.insert("permission".into(), json!(had));
            self.sets(state, said);
        }
        let stays = format!("The permission stays {had}: {why}");
        self.goes_on(record, &ahead(says, &stays)).await
    }
}

/// The model and the effort a conversation runs at, the effort as a line names it.
pub(super) fn runs_at(session: &Arc<dyn AgentSession>) -> (String, String) {
    let (model, effort) = session.runs_at();
    let effort = if effort.is_empty() {
        AUTO.to_owned()
    } else {
        effort
    };
    (model, effort)
}

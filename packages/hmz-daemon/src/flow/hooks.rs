//! The hooks a flow hangs on its agents, each fired in the flow's worker.

use std::sync::{Arc, Weak};
use std::time::Duration;

use crate::wire::flow::{ErrorKind, Hook as Kind, HookFireParams, Moment, Verdict, WorkerCall};
use async_trait::async_trait;

use super::epic::Epic;
use super::failing::{answered, failure};
use super::mixins;
use super::sessions::Session;
use crate::seam::Failure;
use crate::seam::agent::{AgentSession, Hook};

/// How long a moment of a turn may be held by a hook. One the turn begins or ends with, or a
/// question somebody is to answer, is held for as long as it takes.
const PATIENCE: Duration = Duration::from_secs(900);

/// Every moment, its name, and the mixin it takes, if any.
pub const KINDS: [(Kind, &str, Option<&str>); 10] = [
    (Kind::SessionStart, "session_start", None),
    (Kind::UserPromptSubmit, "user_prompt_submit", None),
    (Kind::PreToolUse, "pre_tool_use", None),
    (
        Kind::PermissionRequest,
        "permission_request",
        Some(mixins::PERMISSION_REQUEST),
    ),
    (Kind::Notification, "notification", None),
    (Kind::Stop, "stop", None),
    (Kind::SessionEnd, "session_end", None),
    (
        Kind::SubagentStart,
        "subagent_start",
        Some(mixins::SUBAGENT_START),
    ),
    (
        Kind::SubagentStop,
        "subagent_stop",
        Some(mixins::SUBAGENT_STOP),
    ),
    (Kind::AskUser, "ask_user", Some(mixins::ASK_USER)),
];

pub fn about(kind: Kind) -> (Kind, &'static str, Option<&'static str>) {
    let one = KINDS.iter().find(|one| one.0 == kind);
    *one.expect("every moment is listed")
}

/// What a moment comes to with no hook on it, which changes nothing.
fn unhooked(kind: Kind) -> Verdict {
    let nothing = String::new;
    match kind {
        Kind::SessionStart => Verdict::SessionStart { context: nothing() },
        Kind::UserPromptSubmit => Verdict::UserPromptSubmit {
            block: false,
            reason: nothing(),
            context: nothing(),
        },
        Kind::PreToolUse => Verdict::PreToolUse {
            block: false,
            reason: nothing(),
        },
        Kind::PermissionRequest => Verdict::PermissionRequest {
            allow: true,
            reason: nothing(),
        },
        Kind::Notification => Verdict::Notification {},
        Kind::Stop => Verdict::Stop {
            block: false,
            reason: nothing(),
        },
        Kind::SessionEnd => Verdict::SessionEnd {},
        Kind::SubagentStart => Verdict::SubagentStart { context: nothing() },
        Kind::SubagentStop => Verdict::SubagentStop {
            block: false,
            reason: nothing(),
        },
        Kind::AskUser => Verdict::AskUser { answer: None },
    }
}

/// The hooks of one session.
struct Hung {
    epic: Weak<Epic>,
    session: Weak<Session>,
}

#[async_trait]
impl Hook for Hung {
    async fn fire(
        &self,
        _session: Arc<dyn AgentSession>,
        moment: Moment,
    ) -> Result<Verdict, Failure> {
        let kind = moment.hook();
        let (Some(epic), Some(session)) = (self.epic.upgrade(), self.session.upgrade()) else {
            return Ok(unhooked(kind));
        };
        // Told to stop, it may answer nothing any more, and an end is not held up for that. What
        // would let something happen is asked still, and fails with the worker.
        if epic.talk().is_over() || kind == Kind::SessionEnd && epic.talk().is_ending() {
            return Ok(unhooked(kind));
        }
        let asked = epic.talk().asks(WorkerCall::HookFire(HookFireParams {
            session: session.id.clone(),
            moment,
        }));
        let limited = matches!(
            kind,
            Kind::PreToolUse
                | Kind::PermissionRequest
                | Kind::Notification
                | Kind::SubagentStart
                | Kind::SubagentStop
        );
        let said = tokio::select! {
            said = asked => said,
            () = epic.parts.clock.sleep(PATIENCE), if limited => return Ok(unhooked(kind)),
        };
        let failed = match said {
            Ok(said) => match serde_json::from_value::<Verdict>(said) {
                Ok(verdict) if verdict.hook() == kind => return Ok(verdict),
                Ok(_) => failure(
                    ErrorKind::FlowRuntimeError,
                    format!("a {} hook answered for another", about(kind).1),
                ),
                Err(why) => failure(ErrorKind::FlowRuntimeError, why.to_string()),
            },
            Err(why) => answered(why),
        };
        // Whoever takes the turn it came in stops that turn, which fails with it.
        session.notes(failed.clone());
        Err(failed)
    }
}

impl Epic {
    pub fn hooks_on(&self, session: &Arc<Session>) -> Arc<dyn Hook> {
        Arc::new(Hung {
            epic: self.me.clone(),
            session: Arc::downgrade(session),
        })
    }
}

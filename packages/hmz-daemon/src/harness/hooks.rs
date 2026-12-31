//! What is hung on an agent, as its harness driver asks of it and as its turns are bracketed by it.

use std::collections::BTreeSet;
use std::sync::Arc;

use crate::wire::Fault;
use crate::wire::flow::{self, Moment, Verdict};
use crate::wire::harness::{self, ErrorKind, HookKind};

use crate::lifecycle::logs;
use crate::seam::Failure;
use crate::seam::agent::{AgentSession, HookTable};

/// Why a tool is refused where its hook gave no reason.
const REFUSED: &str = "refused by a hook";
/// Why one is refused once its turn is being cut off.
pub(super) const CUT: &str = "the turn was cut off";

/// The mixin a harness must serve for a moment of it to reach the hook hung there.
fn needs(hook: flow::Hook) -> Option<&'static str> {
    match hook {
        flow::Hook::PermissionRequest => Some("permission-request-hook"),
        flow::Hook::SubagentStart => Some("subagent-start-hook"),
        flow::Hook::SubagentStop => Some("subagent-stop-hook"),
        flow::Hook::AskUser => Some("ask-user-hook"),
        _ => None,
    }
}

fn serves(capabilities: &BTreeSet<String>, hook: flow::Hook) -> bool {
    needs(hook).is_none_or(|one| capabilities.contains(one))
}

/// Which moments a harness driver is told are hung.
pub fn hung(hooks: &HookTable, capabilities: &BTreeSet<String>) -> Vec<HookKind> {
    let all = [
        (flow::Hook::PreToolUse, HookKind::PreToolUse),
        (flow::Hook::PermissionRequest, HookKind::PermissionRequest),
        (flow::Hook::AskUser, HookKind::AskUser),
    ];
    let hung = hooks.kinds();
    let hung = all
        .into_iter()
        .filter(|(one, _)| hung.contains(one) && serves(capabilities, *one));
    hung.map(|(_, one)| one).collect()
}

/// The verdict on a moment no hook has a word on: `refusing` a gate, for that reason, or none.
fn unchanged(moment: &harness::Moment, refusing: Option<&str>) -> harness::Verdict {
    use harness::{Moment as At, Verdict as Said};
    let reason = refusing.unwrap_or_default().to_owned();
    let block = refusing.is_some();
    match moment {
        At::PreToolUse { .. } => Said::PreToolUse { block, reason },
        At::PermissionRequest { .. } => Said::PermissionRequest {
            allow: !block,
            reason,
        },
        At::Notification { .. } => Said::Notification {},
        At::SubagentStart { .. } => Said::SubagentStart {
            context: String::new(),
        },
        At::SubagentStop { .. } => Said::SubagentStop {
            block: false,
            reason: String::new(),
        },
        At::AskUser { .. } => Said::AskUser { answer: None },
    }
}

/// The same message of the other contract, which says it in the same words.
fn as_said<T: serde::de::DeserializeOwned>(one: &impl serde::Serialize) -> Result<T, Failure> {
    let said = serde_json::to_value(one).and_then(serde_json::from_value);
    said.map_err(|why| Failure::new(ErrorKind::InternalError.as_str(), why.to_string()))
}

/// Puts a moment of a harness to the hook hung there. A tool its hook does not refuse is refused
/// all the same where its turn has been `cut` off by then. What the hook failed with is the turn's,
/// which it stops. No hook is asked once its session has `ended`.
pub async fn answers(
    hooks: &HookTable,
    capabilities: &BTreeSet<String>,
    session: Arc<dyn AgentSession>,
    asked: &harness::Moment,
    cut: &(dyn Fn() -> bool + Send + Sync),
    ended: bool,
) -> Result<harness::Verdict, Failure> {
    let moment: Moment = as_said(asked)?;
    let kind = moment.hook();
    let hook = hooks.get(kind).filter(|_| serves(capabilities, kind));
    let Some(hook) = hook else {
        return Ok(unchanged(asked, None));
    };
    if ended {
        return Ok(unchanged(asked, Some(CUT)));
    }
    let mut verdict = hook.fire(session, moment).await?;
    if verdict.hook() != kind {
        let why = format!("A hook answered {verdict:?} to a moment of another kind.");
        return Err(Failure::new(ErrorKind::InternalError.as_str(), why));
    }
    let lets = matches!(
        verdict,
        Verdict::PreToolUse { block: false, .. } | Verdict::PermissionRequest { allow: true, .. }
    );
    if lets && cut() {
        return Ok(unchanged(asked, Some(CUT)));
    }
    if let Verdict::PreToolUse {
        block: true,
        reason,
    }
    | Verdict::PermissionRequest {
        allow: false,
        reason,
    }
    | Verdict::SubagentStop {
        block: true,
        reason,
    } = &mut verdict
        && reason.is_empty()
    {
        REFUSED.clone_into(reason);
    }
    as_said(&verdict)
}

/// Writes down what a hook failed with that was of no turn to fail with it.
pub fn astray(why: &Failure) {
    logs(format_args!("a hook failed outside of any turn: {why}"));
}

/// What a driver whose hook failed is answered.
pub fn fault(why: &Failure) -> Fault {
    ErrorKind::InternalError.fault(why.message.clone())
}

/// The same of the hook of a moment. An agent is told what its tool is refused for, and what went
/// wrong in a flow is not for it to read.
pub fn failed(asked: &harness::Moment, why: &Failure) -> Fault {
    use harness::Moment as At;
    match asked {
        At::PreToolUse { .. } | At::PermissionRequest { .. } => ErrorKind::InternalError.fault(CUT),
        _ => fault(why),
    }
}

/// Fires a moment that brackets a turn, where a hook is hung there.
pub async fn fires(
    hooks: &HookTable,
    session: Arc<dyn AgentSession>,
    moment: Moment,
) -> Result<Option<Verdict>, Failure> {
    match hooks.get(moment.hook()) {
        Some(hook) => hook.fire(session, moment).await.map(Some),
        None => Ok(None),
    }
}

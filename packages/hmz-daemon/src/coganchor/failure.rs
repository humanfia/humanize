//! What the controller, or the machine it reached, turned a call down with.

use crate::wire::Fault;
use crate::wire::fault::code;
use serde_json::Value;

use crate::seam::Failure;

/// The way to the machine is gone, or never was: nothing about what was asked of it.
const GONE: &str = "EnvConnectionError";
const REFUSED: &str = "EnvError";

/// The node ended under the call.
const UPSTREAM: i64 = 502;
/// The machine, or the controller, cannot be reached.
const UNAVAILABLE: i64 = 503;

/// What a call was answered with. One of an operating system's keeps its `errno`, `strerror`
/// and `filename`.
pub(super) fn refused(fault: Fault) -> Failure {
    let kind = match fault.code {
        UPSTREAM | UNAVAILABLE => GONE,
        code::CANCELLED => "Cancelled",
        _ => REFUSED,
    };
    let code = fault.code;
    Failure {
        kind: kind.to_owned(),
        code: Some(code),
        ..Failure::from(fault)
    }
}

pub(super) fn lost(why: impl Into<String>) -> Failure {
    Failure {
        code: Some(UPSTREAM),
        ..Failure::new(GONE, why)
    }
}

pub(super) fn unreachable(why: impl Into<String>) -> Failure {
    Failure {
        code: Some(UNAVAILABLE),
        ..Failure::new(GONE, why)
    }
}

/// An answer that is not what the contract says it is.
pub(super) fn unreadable(method: &str) -> Failure {
    let why = format!("The coganchor controller answered {method} with something else.");
    Failure::new(REFUSED, why)
}

/// Whether the way to the machine is gone, rather than the machine having said no.
pub fn is_gone(why: &Failure) -> bool {
    why.kind == GONE
}

/// The error number the machine itself answered, by its own numbering.
pub fn errno(why: &Failure) -> Option<i32> {
    let number = why.fields.get("errno").and_then(Value::as_i64)?;
    number.try_into().ok()
}

//! What a call of the engine fails with, as the worker is answered it and as the run reads it.

use hmz_wire::Fault;
use hmz_wire::flow::{ErrorData, ErrorKind};
use serde_json::Value;
use tokio::task::JoinError;

use crate::seam::Failure;

/// A failure of one kind of the flow API.
pub fn failure(kind: ErrorKind, why: impl Into<String>) -> Failure {
    Failure::new(kind.as_str(), why)
}

/// What a task that gave no answer fails with. One that panicked has been told of, and is not
/// quoted: what a panic says may be anything, and a failure may be reported.
pub fn unanswered(why: &JoinError) -> Failure {
    let why = if why.is_panic() {
        "The daemon went wrong on the way.".to_owned()
    } else {
        why.to_string()
    };
    failure(ErrorKind::InternalError, why)
}

/// A failure as the error its call is answered with. One of no kind the contract has is this
/// process's own.
pub fn fault(why: Failure) -> Fault {
    let Ok(kind) = why.kind.parse::<ErrorKind>() else {
        let said = format!("{}: {}", why.kind, why.message);
        let internal = why.kind == "Refused" || why.kind.is_empty();
        return ErrorKind::InternalError.fault(if internal { why.message } else { said });
    };
    if kind == ErrorKind::Cancelled {
        return Fault::cancelled();
    }
    let mut data = ErrorData::new(kind);
    let text = |name: &str| why.fields.get(name).and_then(Value::as_str);
    data.r#type = text("type").map(str::to_owned);
    data.raised = text("raised").map(str::to_owned);
    data.traceback = text("traceback").map(str::to_owned);
    data.stdout = text("stdout").map(str::to_owned);
    data.stderr = text("stderr").map(str::to_owned);
    data.own = why.fields.get("own").and_then(Value::as_bool);
    data.returncode = why.fields.get("returncode").and_then(Value::as_i64);
    data.errors = why
        .fields
        .get("errors")
        .and_then(|one| serde_json::from_value(one.clone()).ok());
    data.fault(why.message)
}

/// Whether a failure is one of `BudgetExceeded`.
pub fn is_spent(why: &Failure) -> bool {
    matches!(
        why.kind.as_str(),
        "BudgetExceeded" | "DurationExceeded" | "CostExceeded" | "OutputTokensExceeded"
    )
}

/// What a worker answered a call with, its message whole.
pub fn answered(fault: Fault) -> Failure {
    let mut why = Failure::from(fault);
    if let Some(Value::String(whole)) = why.fields.shift_remove("message") {
        why.message = whole;
    }
    why
}

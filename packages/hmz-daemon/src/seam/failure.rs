//! What stops a turn, a call or a run: an exception of the flow API, by name.

use std::fmt;

use hmz_wire::Fault;
use serde_json::{Map, Value};

use crate::rpc::RpcError;

/// A conversation whose process went, and which could not be opened again in another.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Lost {
    /// What it was refused with, which the turn may have failed of something else than.
    pub why: String,
    /// Whether an agent had been asked for the turn before that, and may have acted on it.
    pub asked: bool,
    /// What the last attempt of the turn failed with, where one did.
    pub went: Option<Box<Failure>>,
}

/// Why something did not come to an end of its own.
///
/// `kind` is the class of `hmz.flows` or `hmz.envdrivers` whose exception it is, as the plugin
/// contracts' `ErrorKind` spells it, and `fields` what that class adds to its message.
#[derive(Debug, Clone, PartialEq)]
pub struct Failure {
    pub kind: String,
    pub message: String,
    pub fields: Box<Map<String, Value>>,
    /// The code a client is refused with, where what failed is a start or a call of its own.
    pub code: Option<i64>,
    /// The conversation that is lost with it, where nothing can be carried on of one.
    pub lost: Option<Lost>,
}

impl Failure {
    pub fn new(kind: &str, message: impl Into<String>) -> Self {
        Self {
            kind: kind.to_owned(),
            message: message.into(),
            fields: Box::default(),
            code: None,
            lost: None,
        }
    }

    /// A start or a request turned down before anything of it ran.
    pub fn refused(code: i64, message: impl Into<String>) -> Self {
        Self {
            code: Some(code),
            ..Self::new("Refused", message)
        }
    }

    pub fn with(mut self, field: &str, value: Value) -> Self {
        self.fields.insert(field.to_owned(), value);
        self
    }

    /// Whether it is a `HarnessError`, which a turn that failed raises.
    pub fn is_harness(&self) -> bool {
        matches!(
            self.kind.as_str(),
            "HarnessError"
                | "HarnessNotInstalled"
                | "HarnessContended"
                | "HarnessThrottled"
                | "HarnessRefused"
                | "ModelUnavailable"
                | "HarnessMissing"
                | "HarnessSandboxed"
                | "HarnessKilled"
                | "HarnessDropped"
                | "HarnessUnrecoverable"
                | "SessionError"
                | "UnsupportedOperation"
                | "OutputSchemaError"
        )
    }

    pub fn is_cancelled(&self) -> bool {
        self.kind == "Cancelled"
    }
}

impl fmt::Display for Failure {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.message)
    }
}

impl std::error::Error for Failure {}

/// What a plugin's process answered.
impl From<Fault> for Failure {
    fn from(fault: Fault) -> Self {
        let mut fields = match fault.data {
            Some(Value::Object(data)) => data,
            _ => Map::new(),
        };
        let kind = match fields.shift_remove("kind") {
            Some(Value::String(kind)) => kind,
            _ => "InternalError".to_owned(),
        };
        Self {
            kind,
            message: fault.message,
            fields: Box::new(fields),
            code: None,
            lost: None,
        }
    }
}

/// What a client is answered.
impl From<Failure> for RpcError {
    fn from(why: Failure) -> Self {
        let data = (!why.fields.is_empty()).then_some(Value::Object(*why.fields));
        Self {
            code: why.code.unwrap_or(400),
            message: why.message,
            data,
        }
    }
}

/// What a start, or a request made of the daemon's own parts, was refused with.
impl From<RpcError> for Failure {
    fn from(why: RpcError) -> Self {
        let fields = match why.data {
            Some(Value::Object(data)) => data,
            _ => Map::new(),
        };
        // Below zero are the codes of what went wrong, rather than of what was refused.
        let kind = if why.code < 0 {
            "InternalError"
        } else {
            "Refused"
        };
        Self {
            fields: Box::new(fields),
            code: Some(why.code),
            ..Self::new(kind, why.message)
        }
    }
}

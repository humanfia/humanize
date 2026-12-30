//! What a call is refused with: a JSON-RPC error, whose `data.kind` the contracts decide by.

use std::fmt;

use serde_json::{Map, Value, json};

/// The codes the contracts share. Those of an error class are each contract's own.
pub mod code {
    pub const PARSE: i64 = -32700;
    pub const INVALID_REQUEST: i64 = -32600;
    pub const METHOD_NOT_FOUND: i64 = -32601;
    pub const INVALID_PARAMS: i64 = -32602;
    pub const INTERNAL: i64 = -32603;
    pub const CANCELLED: i64 = -32800;
    pub const REFUSED: i64 = 400;
    pub const FORBIDDEN: i64 = 403;
    pub const NOT_FOUND: i64 = 404;
    pub const CONFLICT: i64 = 409;
    pub const GONE: i64 = 410;
    pub const TOO_LARGE: i64 = 413;
    pub const PROTOCOL_MISMATCH: i64 = 426;
    pub const FAILED: i64 = 502;
    pub const UNAVAILABLE: i64 = 503;
}

/// The error a call was, or is to be, answered with.
#[derive(Debug, Clone, PartialEq)]
pub struct Fault {
    pub code: i64,
    pub message: String,
    pub data: Option<Value>,
}

impl Fault {
    pub fn new(code: i64, message: impl Into<String>) -> Self {
        Self {
            code,
            message: message.into(),
            data: None,
        }
    }

    /// One of a plugin wire, which carries what it is in `data.kind`.
    pub fn of(code: i64, kind: &str, message: impl Into<String>) -> Self {
        Self::new(code, message).with("kind", kind.into())
    }

    /// The same with one more member in `data`.
    pub fn with(mut self, key: &str, value: Value) -> Self {
        match &mut self.data {
            Some(Value::Object(held)) => {
                held.insert(key.into(), value);
            }
            _ => self.data = Some(json!({ key: value })),
        }
        self
    }

    /// `data.kind`, or "" where it has none.
    pub fn kind(&self) -> &str {
        self.member("kind")
    }

    /// A member of `data` that is text, or "".
    pub fn member(&self, key: &str) -> &str {
        self.data
            .as_ref()
            .and_then(|data| data.get(key))
            .and_then(Value::as_str)
            .unwrap_or("")
    }

    pub fn cancelled() -> Self {
        Self::of(code::CANCELLED, "Cancelled", "The call was given up.")
    }

    pub fn is_cancelled(&self) -> bool {
        self.code == code::CANCELLED
    }

    pub fn to_json(&self) -> Value {
        let mut said = Map::new();
        said.insert("code".into(), self.code.into());
        said.insert("message".into(), self.message.clone().into());
        if let Some(data) = &self.data {
            said.insert("data".into(), data.clone());
        }
        Value::Object(said)
    }

    /// Reads the `error` of a response; what is missing or no error object is an internal one.
    pub fn from_json(said: &Value) -> Self {
        Self {
            code: said
                .get("code")
                .and_then(Value::as_i64)
                .unwrap_or(code::INTERNAL),
            message: said
                .get("message")
                .and_then(Value::as_str)
                .unwrap_or("")
                .to_owned(),
            data: said.get("data").filter(|data| data.is_object()).cloned(),
        }
    }
}

impl fmt::Display for Fault {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.message)
    }
}

impl std::error::Error for Fault {}

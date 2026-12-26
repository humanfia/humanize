//! JSON-RPC 2.0 protocol definitions, OpenRPC strict validator, reach checks, and idempotency store.

use std::collections::HashMap;
use std::sync::OnceLock;

use hmz_wire::Fault;
use serde_json::{Map, Value, json};

/// Canonical daemon protocol version (synchronized with `protocol/daemon/openrpc.json`).
pub const PROTOCOL_VERSION: &str = "4.16.0";

/// Canonical OpenRPC document embedded at compile time from `protocol/daemon/openrpc.json`.
pub const OPENRPC_RAW: &str = include_str!("../../../../protocol/daemon/openrpc.json");

/// What a call is refused with.
#[derive(Debug, Clone, PartialEq)]
pub struct RpcError {
    pub code: i64,
    pub message: String,
    pub data: Option<Value>,
}

impl From<Fault> for RpcError {
    fn from(fault: Fault) -> Self {
        Self {
            code: fault.code,
            message: fault.message,
            data: fault.data,
        }
    }
}

impl From<RpcError> for Fault {
    fn from(why: RpcError) -> Self {
        Self {
            code: why.code,
            message: why.message,
            data: why.data,
        }
    }
}

impl std::fmt::Display for RpcError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.message)
    }
}

impl std::error::Error for RpcError {}

impl RpcError {
    pub fn new(code: i64, message: impl Into<String>) -> Self {
        Self {
            code,
            message: message.into(),
            data: None,
        }
    }

    pub fn with_data(code: i64, message: impl Into<String>, data: Value) -> Self {
        Self {
            code,
            message: message.into(),
            data: Some(data),
        }
    }

    pub fn parse_error() -> Self {
        Self::new(-32700, "Send JSON.")
    }

    pub fn invalid_request(msg: impl Into<String>) -> Self {
        Self::new(-32600, msg)
    }

    pub fn method_not_found(method: &str) -> Self {
        Self::new(-32601, format!("There is no method {method}."))
    }

    pub fn invalid_params(msg: impl Into<String>) -> Self {
        Self::new(-32602, msg)
    }

    pub fn internal(msg: impl Into<String>) -> Self {
        Self::new(-32603, format!("Something went wrong here: {}", msg.into()))
    }

    /// A method openrpc.json declares and this daemon does not carry out yet.
    pub fn unfinished(method: &str) -> Self {
        Self::internal(format!("{method} is not implemented yet."))
    }

    /// What a call given up is answered with, or one of a session no longer served.
    pub fn cancelled() -> Self {
        Self::new(-32800, "The call was cancelled.")
    }

    pub fn bad_request(msg: impl Into<String>) -> Self {
        Self::new(400, msg)
    }

    pub fn forbidden(msg: impl Into<String>) -> Self {
        Self::new(403, msg)
    }

    pub fn not_found(msg: impl Into<String>) -> Self {
        Self::new(404, msg)
    }

    pub fn conflict(msg: impl Into<String>) -> Self {
        Self::new(409, msg)
    }

    pub fn gone(sub: &str) -> Self {
        Self::new(410, format!("There is no subscription {sub}."))
    }

    pub fn to_json(&self) -> Value {
        let mut obj = Map::new();
        obj.insert("code".into(), json!(self.code));
        obj.insert("message".into(), json!(self.message));
        if let Some(d) = &self.data {
            obj.insert("data".into(), d.clone());
        }
        Value::Object(obj)
    }
}

pub type RpcResult = Result<Value, RpcError>;

/// One parameter a method takes, and the JSON types it may be.
#[derive(Debug, Clone)]
pub struct ParamSpec {
    pub name: String,
    pub required: bool,
    pub types: Vec<String>,
    pub schema: Value,
}

#[derive(Debug, Clone)]
pub struct MethodSpec {
    pub name: String,
    pub writes: bool,
    /// Whether it says of a value that it is refused.
    pub refuses: bool,
    pub reach_scope: String,
    /// In the order declared, which is the order they are checked in.
    pub params: Vec<ParamSpec>,
}

pub struct OpenRpcCatalog {
    pub doc: Value,
    /// The methods a call may name, which its notifications are not among.
    pub methods: HashMap<String, MethodSpec>,
}

pub fn catalog() -> &'static OpenRpcCatalog {
    static CATALOG: OnceLock<OpenRpcCatalog> = OnceLock::new();
    CATALOG.get_or_init(|| {
        let doc: Value = serde_json::from_str(OPENRPC_RAW).expect("valid embedded openrpc.json");
        let listed = doc["methods"].as_array().into_iter().flatten();
        let methods = listed
            .filter(|one| one.get("x-notification").and_then(Value::as_bool) != Some(true))
            .map(|one| {
                let spec = MethodSpec {
                    name: one["name"].as_str().unwrap_or_default().to_owned(),
                    writes: one.get("x-hmz-writes").and_then(Value::as_bool) == Some(true),
                    refuses: refuses(one),
                    reach_scope: one["x-hmz-reach"]["scope"]
                        .as_str()
                        .unwrap_or("any")
                        .to_owned(),
                    params: one["params"]
                        .as_array()
                        .into_iter()
                        .flatten()
                        .map(|param| param_spec(&doc, param))
                        .collect(),
                };
                (spec.name.clone(), spec)
            })
            .collect();
        OpenRpcCatalog { doc, methods }
    })
}

fn refuses(method: &Value) -> bool {
    let mut errors = method["errors"].as_array().into_iter().flatten();
    errors.any(|one| one["$ref"] == "#/components/errors/Refused")
}

fn param_spec(doc: &Value, param: &Value) -> ParamSpec {
    let mut schema = &param["schema"];
    if let Some(named) = schema["$ref"]
        .as_str()
        .and_then(|at| at.strip_prefix("#/components/schemas/"))
    {
        schema = &doc["components"]["schemas"][named];
    }
    let types = match &schema["type"] {
        Value::String(one) => vec![one.clone()],
        Value::Array(some) => some
            .iter()
            .filter_map(Value::as_str)
            .map(ToOwned::to_owned)
            .collect(),
        _ => Vec::new(),
    };
    ParamSpec {
        name: param["name"].as_str().unwrap_or_default().to_owned(),
        required: param.get("required").and_then(Value::as_bool) == Some(true),
        types,
        schema: schema.clone(),
    }
}

/// Refuses what a method does not take, what it needs and was not given, and what is of another
/// JSON type (`REQ-DAEMON-002`). What a schema says beneath its type is the method's to refuse.
pub fn validate_params(spec: &MethodSpec, params: &Map<String, Value>) -> Result<(), RpcError> {
    let method = &spec.name;
    let extra: Vec<&str> = params
        .keys()
        .map(String::as_str)
        .filter(|name| !spec.params.iter().any(|one| one.name == *name))
        .collect();
    if !extra.is_empty() {
        let extra = extra.join(", ");
        return Err(RpcError::invalid_params(format!(
            "{method} takes no {extra}."
        )));
    }
    for one in &spec.params {
        let name = &one.name;
        match params.get(name) {
            None if one.required => {
                return Err(RpcError::invalid_params(format!("{method} needs {name}.")));
            }
            Some(value) if !one.types.is_empty() && !is_any(value, &one.types) => {
                let types = one.types.join(" or ");
                return Err(RpcError::invalid_params(format!(
                    "{method} takes {name} as {types}."
                )));
            }
            _ => {}
        }
    }
    Ok(())
}

fn is_any(value: &Value, types: &[String]) -> bool {
    types.iter().any(|one| match one.as_str() {
        "null" => value.is_null(),
        "boolean" => value.is_boolean(),
        "integer" => value.is_i64() || value.is_u64(),
        "number" => value.is_number(),
        "string" => value.is_string(),
        "array" => value.is_array(),
        "object" => value.is_object(),
        _ => false,
    })
}

/// Admits a client of the same major protocol version and a minor one no later than this daemon's
/// (`protocol/daemon/asyncapi.yaml`, message `Call`).
pub fn check_protocol_compat(said: &str) -> Result<(), RpcError> {
    let own = semver::Version::parse(PROTOCOL_VERSION).expect("a version");
    let client = semver::Version::parse(said)
        .map_err(|_| RpcError::invalid_params("session.hello takes protocol as a version."))?;
    if client.major == own.major && client.minor <= own.minor {
        return Ok(());
    }
    let why = if client < own {
        "held for frontends by a newer Humanize; `hmz` of it reads it".to_owned()
    } else {
        format!(
            "the runs on this machine are held by an older Humanize (pid {}); stop it with that \
             version",
            std::process::id()
        )
    };
    let own = json!({ "protocol": PROTOCOL_VERSION });
    Err(RpcError::with_data(426, why, own))
}

#[cfg(test)]
mod tests {
    use super::*;

    /// REQ-DAEMON-002: a type is read through what a schema refers to and through a list of
    /// them; a float or a boolean is no integer; and every name a method does not take is said.
    #[test]
    fn req_daemon_002_what_is_no_integer_and_what_is_not_taken() {
        let number = json!({"type": ["integer", "null"]});
        let doc = json!({"components": {"schemas": {"N": number}}});
        let named = json!({"name": "n", "schema": {"$ref": "#/components/schemas/N"}});
        let spec = MethodSpec {
            name: "m".to_owned(),
            writes: false,
            reach_scope: "any".to_owned(),
            refuses: false,
            params: vec![param_spec(&doc, &named)],
        };
        let checked = |params: Value| {
            let done = validate_params(&spec, params.as_object().unwrap());
            done.map_err(|why| (why.code, why.message))
        };
        for taken in [
            json!({}),
            json!({"n": 0}),
            json!({"n": -3}),
            json!({"n": null}),
        ] {
            assert_eq!(checked(taken), Ok(()));
        }
        let refused = Err((-32602, "m takes n as integer or null.".to_owned()));
        for other in [json!(0.0), json!(true), json!("1"), json!([])] {
            assert_eq!(checked(json!({"n": other})), refused);
        }
        let refused = Err((-32602, "m takes no x, y.".to_owned()));
        assert_eq!(checked(json!({"x": 1, "n": 1, "y": 2})), refused);
    }
}

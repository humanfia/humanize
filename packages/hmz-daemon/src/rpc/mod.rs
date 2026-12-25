//! JSON-RPC 2.0 protocol definitions, OpenRPC strict validator, reach checks, and idempotency store.

use std::collections::{HashMap, HashSet};
use std::sync::OnceLock;
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use serde_json::{Map, Value, json};
use tokio::sync::Mutex;

/// Canonical daemon protocol version (synchronized with `protocol/daemon/openrpc.json`).
pub const PROTOCOL_VERSION: &str = "4.16.0";

/// Maximum NDJSON line size (32 MiB) per `protocol/daemon/asyncapi.yaml`.
pub const MAX_LINE_BYTES: usize = 33_554_432;

/// Backpressure notification shedding threshold (64 MiB).
pub const MAX_QUEUE_BYTES: usize = 64 * 1024 * 1024;

/// Idempotency retention window (600 seconds) per `REQ-DAEMON-003`.
pub const IDEM_TTL: Duration = Duration::from_secs(600);

/// Canonical OpenRPC document embedded at compile time from `protocol/daemon/openrpc.json`.
pub const OPENRPC_RAW: &str = include_str!("../../../../protocol/daemon/openrpc.json");

#[derive(Debug, Clone)]
pub struct RpcError {
    pub code: i64,
    pub message: String,
    pub data: Option<Value>,
}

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

#[derive(Debug, Clone)]
pub struct ParamSpec {
    pub name: String,
    pub required: bool,
    pub schema: Value,
}

#[derive(Debug, Clone)]
pub struct MethodSpec {
    pub name: String,
    pub writes: bool,
    pub reach_scope: String,
    pub params: HashMap<String, ParamSpec>,
    pub required_params: Vec<String>,
}

pub struct OpenRpcCatalog {
    pub doc: Value,
    pub methods: HashMap<String, MethodSpec>,
}

pub fn catalog() -> &'static OpenRpcCatalog {
    static CATALOG: OnceLock<OpenRpcCatalog> = OnceLock::new();
    CATALOG.get_or_init(|| {
        let doc: Value = serde_json::from_str(OPENRPC_RAW).expect("valid embedded openrpc.json");
        let mut methods = HashMap::new();
        if let Some(arr) = doc.get("methods").and_then(Value::as_array) {
            for m in arr {
                let name = m["name"].as_str().unwrap_or_default().to_owned();
                let writes = m
                    .get("x-hmz-writes")
                    .and_then(Value::as_bool)
                    .unwrap_or(false);
                let reach_scope = m
                    .get("x-hmz-reach")
                    .and_then(|r| r.get("scope"))
                    .and_then(Value::as_str)
                    .unwrap_or("any")
                    .to_owned();
                let mut params = HashMap::new();
                let mut required_params = Vec::new();
                if let Some(parr) = m.get("params").and_then(Value::as_array) {
                    for p in parr {
                        let pname = p["name"].as_str().unwrap_or_default().to_owned();
                        let req = p.get("required").and_then(Value::as_bool).unwrap_or(false);
                        if req {
                            required_params.push(pname.clone());
                        }
                        params.insert(
                            pname.clone(),
                            ParamSpec {
                                name: pname,
                                required: req,
                                schema: p.get("schema").cloned().unwrap_or_else(|| json!({})),
                            },
                        );
                    }
                }
                methods.insert(
                    name.clone(),
                    MethodSpec {
                        name,
                        writes,
                        reach_scope,
                        params,
                        required_params,
                    },
                );
            }
        }
        OpenRpcCatalog { doc, methods }
    })
}

/// Strictly validate named parameters against `protocol/daemon/openrpc.json` (`REQ-DAEMON-002`).
pub fn validate_params(spec: &MethodSpec, params: &Map<String, Value>) -> Result<(), RpcError> {
    for k in params.keys() {
        if !spec.params.contains_key(k) {
            return Err(RpcError::invalid_params(format!(
                "Unknown parameter `{k}` for `{}`.",
                spec.name
            )));
        }
    }
    for req in &spec.required_params {
        if !params.contains_key(req) {
            return Err(RpcError::invalid_params(format!(
                "Missing required parameter `{req}` for `{}`.",
                spec.name
            )));
        }
    }
    for (k, v) in params {
        if let Some(pspec) = spec.params.get(k) {
            validate_value_type(k, v, &pspec.schema)?;
        }
    }
    Ok(())
}

fn validate_value_type(param: &str, val: &Value, schema: &Value) -> Result<(), RpcError> {
    if let Some(t) = schema.get("type") {
        let allowed: Vec<&str> = match t {
            Value::String(s) => vec![s.as_str()],
            Value::Array(arr) => arr.iter().filter_map(Value::as_str).collect(),
            _ => vec![],
        };
        if !allowed.is_empty() && !matches_any_json_type(val, &allowed) {
            return Err(RpcError::invalid_params(format!(
                "Parameter `{param}` has wrong type (expected {}).",
                allowed.join(" | ")
            )));
        }
    }
    if let Some(en) = schema.get("enum").and_then(Value::as_array)
        && !val.is_null()
        && !en.contains(val)
    {
        return Err(RpcError::invalid_params(format!(
            "Parameter `{param}` is not one of the allowed values."
        )));
    }
    if let Some(s) = val.as_str() {
        if let Some(min_len) = schema.get("minLength").and_then(Value::as_u64)
            && (s.chars().count() as u64) < min_len
        {
            return Err(RpcError::invalid_params(format!(
                "Parameter `{param}` is shorter than minimum length {min_len}."
            )));
        }
        if let Some(max_len) = schema.get("maxLength").and_then(Value::as_u64)
            && (s.chars().count() as u64) > max_len
        {
            return Err(RpcError::invalid_params(format!(
                "Parameter `{param}` exceeds maximum length {max_len}."
            )));
        }
    }
    Ok(())
}

fn matches_any_json_type(val: &Value, allowed: &[&str]) -> bool {
    allowed.iter().any(|t| match *t {
        "null" => val.is_null(),
        "boolean" => val.is_boolean(),
        "integer" => val.is_i64() || val.is_u64(),
        "number" => val.is_number(),
        "string" => val.is_string(),
        "array" => val.is_array(),
        "object" => val.is_object(),
        _ => true,
    })
}

/// Session identity & reach context.
#[derive(Debug, Clone)]
pub struct SessionIdentity {
    pub trusted: bool,
    pub device: String,
    pub client_kind: String,
    pub client_name: String,
    pub scoped_ai: Option<AiScope>,
    pub said_hello: bool,
}

#[derive(Debug, Clone)]
pub struct AiScope {
    pub conversation_id: String,
    pub scope: String,
    pub workspace: Option<String>,
    pub epic: Option<String>,
}

impl SessionIdentity {
    pub fn trusted_local() -> Self {
        Self {
            trusted: true,
            device: "local".to_owned(),
            client_kind: String::new(),
            client_name: String::new(),
            scoped_ai: None,
            said_hello: false,
        }
    }

    pub fn downgraded(device: String) -> Self {
        Self {
            trusted: false,
            device,
            client_kind: String::new(),
            client_name: String::new(),
            scoped_ai: None,
            said_hello: false,
        }
    }

    pub fn scoped_aichan(scope: AiScope) -> Self {
        Self {
            trusted: true,
            device: "local".to_owned(),
            client_kind: String::new(),
            client_name: String::new(),
            scoped_ai: Some(scope),
            said_hello: false,
        }
    }

    pub fn check_reach(&self, spec: &MethodSpec) -> Result<(), RpcError> {
        if self.scoped_ai.is_some() && spec.reach_scope == "never" {
            return Err(RpcError::forbidden(format!(
                "Method `{}` is not reachable from an Ai-chan scoped link.",
                spec.name
            )));
        }
        if !self.trusted && spec.name.starts_with("secrets.") {
            return Err(RpcError::forbidden(
                "Secrets management requires a trusted local session.",
            ));
        }
        Ok(())
    }
}

/// Idempotency replay & conflict store (`REQ-DAEMON-003`, `INV-DAEMON-003`).
#[derive(Debug, Clone)]
struct IdemEntry {
    method: String,
    stored_at: Instant,
    outcome: Result<Value, RpcError>,
}

pub struct IdemStore {
    entries: Mutex<HashMap<(String, String), IdemEntry>>,
}

impl Default for IdemStore {
    fn default() -> Self {
        Self::new()
    }
}

impl IdemStore {
    pub fn new() -> Self {
        Self {
            entries: Mutex::new(HashMap::new()),
        }
    }

    pub fn validate_key(key: &str) -> Result<(), RpcError> {
        if key.is_empty() || key.len() > 64 {
            return Err(RpcError::invalid_params(
                "Parameter `idem` must be 1 to 64 characters.",
            ));
        }
        Ok(())
    }

    /// Look up `(device, key)`.
    /// - `Ok(Some(res))` → replay stored outcome.
    /// - `Err(409)` → key reused on a different method.
    /// - `Ok(None)` → fresh key.
    pub async fn lookup(
        &self,
        device: &str,
        method: &str,
        key: &str,
    ) -> Result<Option<RpcResult>, RpcError> {
        let mut map = self.entries.lock().await;
        let now = Instant::now();
        map.retain(|_, v| now.duration_since(v.stored_at) < IDEM_TTL);
        if let Some(entry) = map.get(&(device.to_owned(), key.to_owned())) {
            if entry.method != method {
                return Err(RpcError::conflict(format!(
                    "Idempotency key `{key}` was already used for `{}`.",
                    entry.method
                )));
            }
            return Ok(Some(entry.outcome.clone()));
        }
        Ok(None)
    }

    pub async fn record(&self, device: &str, method: &str, key: &str, outcome: RpcResult) {
        let mut map = self.entries.lock().await;
        let now = Instant::now();
        map.retain(|_, v| now.duration_since(v.stored_at) < IDEM_TTL);
        map.insert(
            (device.to_owned(), key.to_owned()),
            IdemEntry {
                method: method.to_owned(),
                stored_at: now,
                outcome,
            },
        );
    }
}

/// Check protocol SemVer compatibility per `protocol/daemon/asyncapi.yaml`.
pub fn check_protocol_compat(client_proto: &str) -> Result<(), RpcError> {
    let daemon = semver::Version::parse(PROTOCOL_VERSION).unwrap();
    let client = semver::Version::parse(client_proto)
        .map_err(|_| RpcError::invalid_params("Invalid SemVer in `protocol`."))?;
    if client.major != daemon.major || client.minor > daemon.minor {
        let msg = if client.major < daemon.major {
            "held for frontends by a newer Humanize; `hmz` of it reads it".to_owned()
        } else {
            format!(
                "the runs on this machine are held by an older Humanize (pid {}); stop it with that version",
                std::process::id()
            )
        };
        return Err(RpcError::with_data(
            426,
            msg,
            json!({ "protocol": PROTOCOL_VERSION }),
        ));
    }
    Ok(())
}

/// The first line of a session over `ingress.sock`: these two members, and no other.
#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct IngressPreamble {
    pub trusted: bool,
    pub device: String,
}

pub fn format_response(id: Value, result: RpcResult) -> String {
    let obj = match result {
        Ok(res) => json!({ "jsonrpc": "2.0", "id": id, "result": res }),
        Err(err) => json!({ "jsonrpc": "2.0", "id": id, "error": err.to_json() }),
    };
    serde_json::to_string(&obj).unwrap_or_else(|_| {
        r#"{"jsonrpc":"2.0","id":null,"error":{"code":-32603,"message":"Serialization failure."}}"#
            .to_owned()
    })
}

pub fn format_notification(method: &str, params: Value) -> String {
    let obj = json!({ "jsonrpc": "2.0", "method": method, "params": params });
    serde_json::to_string(&obj).unwrap()
}

pub fn all_declared_method_names() -> HashSet<String> {
    catalog().methods.keys().cloned().collect()
}

//! The Model Context Protocol, as much of it as serves tools: one JSON-RPC message a line.

use serde_json::{Map, Value, json};

use crate::epic::json::{loads, text};
use crate::wire::harness::ToolOffer;
use crate::wire::pyjson::quoted;

/// The revision that is served, which a client of another says whether it takes.
const PROTOCOL: &str = "2025-06-18";
/// What the server is called.
const SERVER: &str = "humanize";

const NO_JSON: i32 = -32700;
const NO_METHOD: i32 = -32601;
const BAD_PARAMS: i32 = -32602;

/// What a line of a client asks.
#[derive(Debug, PartialEq)]
pub(super) enum Read {
    /// What nothing answers: a notification, an answer, or an empty line.
    Nothing,
    /// What is answered so, whatever the tools do.
    Answered(Value),
    /// A tool to call, which is one of those offered: the id to answer, its name and what it takes.
    Calls(Value, String, Map<String, Value>),
}

fn answered(id: &Value, result: Value) -> Read {
    Read::Answered(json!({ "jsonrpc": "2.0", "id": id, "result": result }))
}

fn refused(id: &Value, code: i32, why: &str) -> Read {
    let error = json!({ "code": code, "message": why });
    Read::Answered(json!({ "jsonrpc": "2.0", "id": id, "error": error }))
}

/// Reads one line, `offered` being the tools there are.
pub(super) fn read(line: &str, offered: &[ToolOffer]) -> Read {
    if line.trim().is_empty() {
        return Read::Nothing;
    }
    let mut said = match loads(line.as_bytes()) {
        Some(Value::Object(said)) => said,
        Some(_) => return Read::Nothing,
        None => return refused(&Value::Null, NO_JSON, "that is no JSON"),
    };
    let id = said.remove("id").unwrap_or_default();
    let (Some(method), false) = (said.remove("method"), id.is_null()) else {
        return Read::Nothing;
    };
    let method = text(Some(&method));
    let mut params = match said.remove("params") {
        Some(Value::Object(params)) => params,
        _ => Map::new(),
    };
    match method.as_str() {
        "initialize" => answered(
            &id,
            json!({
                "protocolVersion": PROTOCOL,
                "capabilities": { "tools": { "listChanged": false } },
                "serverInfo": { "name": SERVER, "version": env!("CARGO_PKG_VERSION") },
            }),
        ),
        "ping" => answered(&id, json!({})),
        "tools/list" => {
            let one = |one: &ToolOffer| json!({ "name": one.name, "description": one.about, "inputSchema": one.takes });
            let tools: Vec<_> = offered.iter().map(one).collect();
            answered(&id, json!({ "tools": tools }))
        }
        "tools/call" => {
            let name = text(params.get("name"));
            if offered.iter().all(|one| one.name != name) {
                let why = format!("there is no tool called {}", quoted(&name));
                return refused(&id, BAD_PARAMS, &why);
            }
            let arguments = match params.remove("arguments") {
                Some(Value::Object(arguments)) => arguments,
                None | Some(Value::Null) => Map::new(),
                Some(_) => return refused(&id, BAD_PARAMS, "`arguments` is no object"),
            };
            Read::Calls(id, name, arguments)
        }
        _ => {
            let why = format!("{method} is not something Humanize serves");
            refused(&id, NO_METHOD, &why)
        }
    }
}

/// What a tool that was called said.
pub(super) fn called(id: &Value, said: &str, failed: bool) -> Value {
    json!({ "jsonrpc": "2.0", "id": id, "result": {
        "content": [{ "type": "text", "text": said }], "isError": failed,
    }})
}

//! `flows.*`: the flows found, checked and set up.

use super::{Ask, unfinished};
use crate::placement::parse_env_spec;
use crate::plugins::{Kind, discover_plugins};
use crate::rpc::{RpcError, RpcResult};
use serde_json::{Value, json};

methods! {
    "flows.list" => list,
    "flows.get" => get,
    "flows.backends" => backends,
    "flows.setup" => unfinished,
    "flows.check" => check,
    "flows.parse" => unfinished,
    "flows.params" => unfinished,
    "flows.fork" => unfinished,
}

async fn list(ask: Ask) -> RpcResult {
    let found = discover_plugins(&ask.app.places, Kind::Flow);
    let flows: Vec<Value> = found
        .values()
        .map(|p| {
            json!({
                "name": p.manifest.id,
                "ref": p.root.to_string_lossy(),
                "description": p.manifest.description,
                "origin": p.origin,
            })
        })
        .collect();
    Ok(json!({ "flows": flows }))
}

async fn get(ask: Ask) -> RpcResult {
    let name = ask.params["name"].as_str().unwrap_or("");
    let found = discover_plugins(&ask.app.places, Kind::Flow);
    let p = found
        .get(name)
        .ok_or_else(|| RpcError::not_found(format!("No such flow `{name}`.")))?;
    Ok(json!({
        "name": p.manifest.id,
        "ref": p.root.to_string_lossy(),
        "description": p.manifest.description,
        "resumable": false,
        "resumes": [],
        "resumed": null,
        "agents": [],
        "envs": [],
        "params": {},
        "remembered": null
    }))
}

async fn backends(ask: Ask) -> RpcResult {
    let drivers = discover_plugins(&ask.app.places, Kind::Harness);
    let list: Vec<Value> = drivers
        .values()
        .map(|d| json!({ "id": d.manifest.id, "name": d.manifest.name }))
        .collect();
    Ok(json!({ "backends": list }))
}

async fn check(ask: Ask) -> RpcResult {
    if let Some(fe) = ask.params.get("flow_env").and_then(Value::as_str) {
        parse_env_spec(fe)?;
    }
    if let Some(envs) = ask.params.get("envs").and_then(Value::as_object) {
        for (_, v) in envs {
            if let Some(s) = v.as_str() {
                parse_env_spec(s)?;
            }
        }
    }
    let flow_name = ask.params["flow"].as_str().unwrap_or("");
    let found = discover_plugins(&ask.app.places, Kind::Flow);
    if !found.contains_key(flow_name) {
        return Err(RpcError::not_found(format!("No such flow `{flow_name}`.")));
    }
    Ok(json!({ "ok": true, "problems": [] }))
}

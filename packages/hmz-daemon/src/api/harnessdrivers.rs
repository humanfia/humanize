//! `harnessdrivers.*`: the harness drivers installed.

use super::{Ask, unfinished};
use crate::plugins::{DiscoveredPlugin, Kind, discover_plugins, install_plugin};
use crate::rpc::{RpcError, RpcResult};
use serde_json::{Value, json};

methods! {
    "harnessdrivers.list" => list,
    "harnessdrivers.get" => get,
    "harnessdrivers.install" => install,
    "harnessdrivers.remove" => unfinished,
}

async fn list(ask: Ask) -> RpcResult {
    Ok(listed(&ask))
}

fn said(one: &DiscoveredPlugin) -> Value {
    json!({
        "id": one.manifest.id,
        "name": one.manifest.name,
        "description": one.manifest.description,
        "origin": one.origin,
        "format": one.manifest.format,
        "exec": one.manifest.exec,
    })
}

fn listed(ask: &Ask) -> Value {
    let found = discover_plugins(&ask.app.places, Kind::Harness);
    let found: Vec<Value> = found.values().map(said).collect();
    json!({ "harness_drivers": found, "shadowed": [], "skipped": [] })
}

async fn get(ask: Ask) -> RpcResult {
    let id = ask.text("id");
    let found = discover_plugins(&ask.app.places, Kind::Harness);
    let one = found.get(id);
    let why = || RpcError::not_found(format!("No such harness driver `{id}`."));
    one.map(said).ok_or_else(why)
}

async fn install(ask: Ask) -> RpcResult {
    let made = install_plugin(&ask.app.places, ask.text("source"), Kind::Harness)?;
    let mut answer = listed(&ask);
    let found = answer["harness_drivers"].as_array().into_iter().flatten();
    let touched = found.into_iter().find(|one| one["id"] == json!(made.id));
    let touched = touched.cloned().unwrap_or_else(|| json!({}));
    answer["said"] = json!(format!("installed {}", made.id));
    answer["touched"] = touched;
    Ok(answer)
}

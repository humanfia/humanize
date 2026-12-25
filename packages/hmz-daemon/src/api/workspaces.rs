//! `workspaces.*`: the workspaces kept.

use super::{Ask, DaemonApp};
use crate::rpc::{RpcError, RpcResult};
use crate::store::settings::{read_settings_json, update_settings};
use serde_json::{Value, json};

methods! {
    "workspaces.list" => list,
    "workspaces.add" => add,
    "workspaces.forget" => forget,
}

async fn list(ask: Ask) -> RpcResult {
    view(&ask.app, ask.params.get("here").and_then(Value::as_str))
}

async fn add(ask: Ask) -> RpcResult {
    let ws = super::workspace::resolved(&super::workspace::absolute(
        ask.params["workspace"].as_str().unwrap_or(""),
    )?);
    update_settings(&ask.app.places.settings_toml(), |doc| {
        workspaces_of(doc)?
            .entry(ws.clone())
            .or_insert_with(|| json!({}));
        Ok(())
    })?;
    let mut said = view(&ask.app, ask.params.get("here").and_then(Value::as_str))?;
    said["kept"] = json!(ws);
    Ok(said)
}

async fn forget(ask: Ask) -> RpcResult {
    let ws = super::workspace::resolved(&super::workspace::absolute(
        ask.params["workspace"].as_str().unwrap_or(""),
    )?);
    update_settings(&ask.app.places.settings_toml(), |doc| {
        workspaces_of(doc)?.shift_remove(&ws);
        Ok(())
    })?;
    view(&ask.app, ask.params.get("here").and_then(Value::as_str))
}

fn view(app: &DaemonApp, here: Option<&str>) -> RpcResult {
    let doc = read_settings_json(&app.places.settings_toml()).unwrap_or_else(|_| json!({}));
    let list = doc
        .get("workspaces")
        .and_then(Value::as_object)
        .map(|held| held.keys().cloned().collect::<Vec<_>>())
        .unwrap_or_default();
    Ok(json!({ "here": here, "workspaces": list }))
}

/// The workspaces the settings hold, by absolute path, as `settings.schema.json` declares them.
fn workspaces_of(doc: &mut Value) -> Result<&mut serde_json::Map<String, Value>, RpcError> {
    doc.as_object_mut()
        .and_then(|root| {
            root.entry("workspaces")
                .or_insert_with(|| json!({}))
                .as_object_mut()
        })
        .ok_or_else(|| RpcError::bad_request("`workspaces` in the settings is not a table."))
}

//! `settings.*`.

use super::{Ask, DaemonApp, unfinished};
use crate::rpc::RpcResult;
use crate::store::settings::{read_settings_json, update_settings};
use serde_json::{Value, json};

methods! {
    "settings.get" => get,
    "settings.set" => set,
    "settings.forget" => unfinished,
}

async fn get(ask: Ask) -> RpcResult {
    settings_view(
        &ask.app,
        ask.params.get("workspace").and_then(Value::as_str),
        ask.params.get("flow").and_then(Value::as_str),
    )
}

async fn set(ask: Ask) -> RpcResult {
    update_settings(&ask.app.places.settings_toml(), |doc| {
        let obj = doc.as_object_mut().unwrap();
        for key in [
            "details",
            "reports",
            "backup",
            "listen",
            "ice_servers",
            "chat",
            "prefer",
            "harness_sessions",
            "ai_chan",
            "notifications",
            "look",
            "every_epic",
        ] {
            if let Some(v) = ask.params.get(key) {
                obj.insert(key.to_owned(), v.clone());
            }
        }
        Ok(())
    })?;
    settings_view(
        &ask.app,
        ask.params.get("workspace").and_then(Value::as_str),
        ask.params.get("flow").and_then(Value::as_str),
    )
}

fn settings_view(app: &DaemonApp, workspace: Option<&str>, flow: Option<&str>) -> RpcResult {
    let doc = read_settings_json(&app.places.settings_toml()).unwrap_or_else(|_| json!({}));
    Ok(json!({
        "workspace": workspace,
        "flow": flow,
        "ai_chan": doc.get("ai_chan").cloned().unwrap_or(Value::Null),
        "details": doc.get("details").cloned().unwrap_or_else(|| json!({})),
        "reports": doc.get("reports").cloned().unwrap_or_else(|| json!({})),
        "flows": doc.get("flows").cloned().unwrap_or_else(|| json!({})),
        "backup": doc.get("backup").cloned().unwrap_or_else(|| json!({})),
        "listen": doc.get("listen").cloned().unwrap_or_else(|| json!({})),
        "ice_servers": doc.get("ice_servers").cloned().unwrap_or_else(|| json!([])),
        "chat": doc.get("chat").and_then(Value::as_str).unwrap_or("default"),
        "prefer": doc.get("prefer").and_then(Value::as_str).unwrap_or("native"),
        "harness_sessions": doc.get("harness_sessions").and_then(Value::as_bool).unwrap_or(true),
        "every_epic": doc.get("every_epic").and_then(Value::as_bool).unwrap_or(false),
        "notifications": doc.get("notifications").cloned().unwrap_or_else(|| json!({ "kinds": [], "system": false })),
        "look": doc.get("look").cloned().unwrap_or_else(|| json!({ "theme": "default", "appearance": "system", "language": "en" })),
        "remembered": null,
    }))
}

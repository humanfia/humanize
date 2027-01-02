//! `hosts.*`: the runs held on this machine.

use std::sync::Arc;

use serde_json::{Map, Value, json};

use super::{Ask, workspace};
use crate::hosts::{CLOSED, Hosted, stand};
use crate::rpc::{RpcError, RpcResult};
use crate::seam::run::mono;

methods! {
    "hosts.list" => list,
    "hosts.running" => running,
    "hosts.open" => open,
    "hosts.status" => status,
    "hosts.detach" => detach,
    "hosts.stop" => stop,
}

/// The host a call names by its workspace and slot, already held.
pub(super) fn held(ask: &Ask) -> Result<Arc<Hosted>, RpcError> {
    let workspace = workspace::named(ask, true)?;
    let slot = workspace::slot(ask.said("slot"), false)?;
    let held = ask.app.hosts.get(&workspace, &slot);
    held.ok_or_else(|| none_held(&workspace, &slot))
}

pub(super) fn none_held(workspace: &str, slot: &str) -> RpcError {
    let of = if slot.is_empty() {
        String::new()
    } else {
        format!(" for {slot}")
    };
    RpcError::not_found(format!("no runs are held in {workspace}{of}"))
}

async fn list(ask: Ask) -> RpcResult {
    let held = ask.app.hosts.listed();
    let held: Vec<Value> = held.iter().map(|one| one.listed()).collect();
    Ok(json!({ "held": held }))
}

async fn running(ask: Ask) -> RpcResult {
    let mut running = Vec::new();
    let held = ask.app.hosts.listed();
    for (hosted, status) in held.iter().zip(stand(&held).await) {
        if !matches!(status["state"].as_str(), Some("running" | "stopping")) {
            continue;
        }
        let mut row = Map::new();
        for key in ["state", "run", "flow", "epic", "chat", "task", "turn"] {
            if let Some(said) = status.get(key) {
                row.insert(key.to_owned(), said.clone());
            }
        }
        let pending = status["pending"].as_array().into_iter().flatten();
        let asking: Vec<String> = pending
            .filter_map(|one| one["question"].as_str())
            .map(|one| format!("{}:{one}", status["run"]))
            .collect();
        row.insert(
            "kind".into(),
            json!(status["epic_kind"].as_str().unwrap_or("")),
        );
        row.insert("workspace".into(), json!(hosted.workspace));
        row.insert("slot".into(), json!(hosted.slot));
        row.insert("asking".into(), json!(asking));
        row.insert("calls".into(), json!(calls(&status)));
        running.push(Value::Object(row));
    }
    Ok(json!({ "running": running }))
}

/// The flow calls going in a host's epic, as `hosts.running` tells of them: since when by this
/// daemon's clock, and with the epic's task. A chat makes none.
fn calls(status: &Value) -> Vec<Value> {
    let now = mono();
    let task = status["task"].clone();
    let all = status["calls"].as_array().into_iter().flatten();
    let all = all.map(|one| {
        let lasted = one["seconds"].as_f64().unwrap_or(0.0);
        json!({
            "ref": one["ref"], "name": one["name"], "depth": one["depth"],
            "since": now - lasted, "id": one["id"], "parent": one["parent"], "task": task,
            "resumable": one["resumable"].as_bool().unwrap_or(false),
        })
    });
    all.collect()
}

async fn open(ask: Ask) -> RpcResult {
    let workspace = workspace::named(&ask, false)?;
    let slot = workspace::slot(ask.said("slot"), true)?;
    let hosted = ask.app.hosts.opened(&workspace, &slot).await?;
    let mut said = hosted.keys();
    said.insert("slot".into(), json!(hosted.slot));
    Ok(Value::Object(said))
}

async fn status(ask: Ask) -> RpcResult {
    Ok(held(&ask)?.status().await)
}

async fn detach(ask: Ask) -> RpcResult {
    let held = held(&ask)?;
    match held.detach_all().await {
        Ok(gone) => Ok(json!({ "let_go": gone })),
        // Gone between being found and being asked, as one never held.
        Err(why) if why.message == CLOSED => Err(none_held(&held.workspace, &held.slot)),
        Err(why) => Err(RpcError::internal(why.message)),
    }
}

async fn stop(ask: Ask) -> RpcResult {
    let held = held(&ask)?;
    if !ask.app.hosts.closes(&held) {
        return Err(RpcError::conflict("the daemon is going"));
    }
    tokio::spawn(async move {
        ask.answered.cancelled().await;
        held.stop();
    });
    Ok(json!({}))
}

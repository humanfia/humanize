//! `paths.*`: what is on this machine, for whoever picks a directory.

use super::{Ask, unfinished};
use crate::rpc::{RpcError, RpcResult};
use serde_json::{Value, json};
use std::path::Path;

methods! {
    "paths.list" => list,
    "paths.complete" => unfinished,
}

async fn list(ask: Ask) -> RpcResult {
    let at = ask.params.get("at").and_then(Value::as_str).unwrap_or(".");
    let show_files = ask
        .params
        .get("files")
        .and_then(Value::as_bool)
        .unwrap_or(false);
    let hidden = ask
        .params
        .get("hidden")
        .and_then(Value::as_bool)
        .unwrap_or(false);
    let dir = Path::new(at);
    let rd = std::fs::read_dir(dir)
        .map_err(|_| RpcError::not_found(format!("Directory `{at}` not found.")))?;
    let mut entries = Vec::new();
    for e in rd.flatten() {
        let name = e.file_name().to_string_lossy().to_string();
        if !hidden && name.starts_with('.') {
            continue;
        }
        let is_dir = e.file_type().map(|t| t.is_dir()).unwrap_or(false);
        if !show_files && !is_dir {
            continue;
        }
        entries.push(json!({
            "name": name,
            "path": e.path().to_string_lossy(),
            "dir": is_dir,
        }));
    }
    Ok(json!({ "at": at, "entries": entries }))
}

//! Persistent epic (`epic.jsonl`, `resume.jsonl`, `artifacts/`), chat, and Ai-chan conversation stores.

use std::fs;
use std::path::{Path, PathBuf};

use serde_json::{Value, json};
use sha2::{Digest, Sha256};

use crate::places::{Places, atomic_write, ensure_private_dir};
use crate::rpc::{RpcError, RpcResult};
use crate::store::secrets::utc_stamp;

pub fn list_runs(
    places: &Places,
    workspace: Option<&str>,
    status: Option<&str>,
    flow: Option<&str>,
    q: Option<&str>,
    offset: usize,
    limit: usize,
) -> RpcResult {
    let root = places.epics_dir();
    let mut rows = Vec::new();
    if root.is_dir() {
        for entry in walkdir::WalkDir::new(&root)
            .min_depth(1)
            .max_depth(3)
            .into_iter()
            .flatten()
        {
            if entry.file_name() == "epic.jsonl"
                && let Some(meta) = summarize_epic(entry.path())
            {
                if let Some(ws) = workspace
                    && meta["workspace"].as_str() != Some(ws)
                {
                    continue;
                }
                if let Some(st) = status
                    && meta["status"].as_str() != Some(st)
                {
                    continue;
                }
                if let Some(fl) = flow
                    && meta["flow"].as_str() != Some(fl)
                {
                    continue;
                }
                if let Some(query) = q {
                    let ql = query.to_lowercase();
                    let hay = meta.to_string().to_lowercase();
                    if !hay.contains(&ql) {
                        continue;
                    }
                }
                rows.push(meta);
            }
        }
    }
    let total = rows.len();
    let slice: Vec<Value> = rows.into_iter().skip(offset).take(limit).collect();
    Ok(json!({ "runs": slice, "total": total }))
}

pub fn find_epic_dir(places: &Places, name: &str) -> Option<PathBuf> {
    let direct = places.epics_dir().join(name);
    if direct.join("epic.jsonl").is_file() {
        return Some(direct);
    }
    if places.epics_dir().is_dir() {
        for entry in walkdir::WalkDir::new(places.epics_dir())
            .min_depth(1)
            .max_depth(3)
            .into_iter()
            .flatten()
        {
            if entry.file_type().is_dir()
                && entry.file_name().to_str() == Some(name)
                && entry.path().join("epic.jsonl").is_file()
            {
                return Some(entry.path().to_path_buf());
            }
        }
    }
    None
}

fn summarize_epic(jsonl_path: &Path) -> Option<Value> {
    let dir = jsonl_path.parent()?;
    let name = dir.file_name()?.to_str()?.to_owned();
    let raw = fs::read_to_string(jsonl_path).ok()?;
    let mut began = json!({});
    let mut status = "ended".to_owned();
    let mut cost = 0.0f64;
    for line in raw.lines() {
        let Ok(v) = serde_json::from_str::<Value>(line) else {
            continue;
        };
        if v.get("kind").and_then(Value::as_str) == Some("began") {
            began = v.clone();
        } else if let Some(st) = v.get("status").and_then(Value::as_str) {
            status = st.to_owned();
        }
        if let Some(c) = v.get("cost").and_then(Value::as_f64) {
            cost += c;
        }
    }
    Some(json!({
        "name": name,
        "workspace": began.get("workspace").and_then(Value::as_str).unwrap_or(""),
        "flow": began.get("flow").and_then(Value::as_str).unwrap_or(""),
        "task": began.get("task").and_then(Value::as_str).unwrap_or(""),
        "started": began.get("started").and_then(Value::as_str).unwrap_or(""),
        "status": status,
        "cost": cost,
    }))
}

pub fn get_run(places: &Places, name: &str) -> RpcResult {
    let dir = find_epic_dir(places, name)
        .ok_or_else(|| RpcError::not_found(format!("No such run `{name}`.")))?;
    let jsonl = dir.join("epic.jsonl");
    let raw = fs::read_to_string(&jsonl).map_err(|e| RpcError::internal(e.to_string()))?;
    let events: Vec<Value> = raw
        .lines()
        .filter_map(|l| serde_json::from_str::<Value>(l).ok())
        .collect();
    let summary = summarize_epic(&jsonl).unwrap_or_else(|| json!({ "name": name }));
    Ok(json!({ "name": name, "summary": summary, "events": events }))
}

pub fn list_artifacts(places: &Places, name: &str) -> RpcResult {
    let dir = find_epic_dir(places, name)
        .ok_or_else(|| RpcError::not_found(format!("No such run `{name}`.")))?;
    let art_dir = dir.join("artifacts");
    let mut items = Vec::new();
    if art_dir.is_dir() {
        for entry in fs::read_dir(&art_dir).into_iter().flatten().flatten() {
            if let Ok(meta) = entry.metadata()
                && meta.is_file()
            {
                let fname = entry.file_name().to_string_lossy().to_string();
                let bytes = fs::read(entry.path()).unwrap_or_default();
                let digest = hex::encode(Sha256::digest(&bytes));
                items.push(json!({
                    "name": fname,
                    "digest": digest,
                    "size": meta.len(),
                }));
            }
        }
    }
    Ok(json!({ "artifacts": items }))
}

pub fn list_chats(
    places: &Places,
    workspace: Option<&str>,
    archived: bool,
    q: Option<&str>,
    offset: usize,
    limit: usize,
) -> RpcResult {
    let dir = places.chats_dir();
    let mut rows = Vec::new();
    if dir.is_dir() {
        for entry in fs::read_dir(&dir).into_iter().flatten().flatten() {
            let meta_path = entry.path().join("chat.json");
            if let Ok(raw) = fs::read_to_string(&meta_path)
                && let Ok(v) = serde_json::from_str::<Value>(&raw)
            {
                let is_arch = v.get("archived").and_then(Value::as_bool).unwrap_or(false);
                if is_arch != archived {
                    continue;
                }
                if let Some(ws) = workspace
                    && v.get("workspace").and_then(Value::as_str) != Some(ws)
                {
                    continue;
                }
                if let Some(query) = q
                    && !v.to_string().to_lowercase().contains(&query.to_lowercase())
                {
                    continue;
                }
                rows.push(v);
            }
        }
    }
    let total = rows.len();
    let slice: Vec<Value> = rows.into_iter().skip(offset).take(limit).collect();
    Ok(json!({ "chats": slice, "total": total }))
}

pub fn write_chat_record(places: &Places, id: &str, record: &Value) -> Result<(), RpcError> {
    let cdir = places.chats_dir().join(id);
    ensure_private_dir(&cdir).map_err(|e| RpcError::internal(e.to_string()))?;
    let bytes = serde_json::to_vec_pretty(record).map_err(|e| RpcError::internal(e.to_string()))?;
    atomic_write(&cdir.join("chat.json"), &bytes, 0o600)
        .map_err(|e| RpcError::internal(e.to_string()))
}

pub fn read_chat_record(places: &Places, id: &str) -> Result<Value, RpcError> {
    let path = places.chats_dir().join(id).join("chat.json");
    let raw = fs::read_to_string(&path)
        .map_err(|_| RpcError::not_found(format!("No such chat `{id}`.")))?;
    serde_json::from_str(&raw).map_err(|e| RpcError::internal(e.to_string()))
}

pub fn read_aichan_list(places: &Places) -> Vec<Value> {
    let path = places.ai_dir().join("conversations.json");
    let Ok(raw) = fs::read_to_string(&path) else {
        return Vec::new();
    };
    serde_json::from_str(&raw).unwrap_or_default()
}

pub fn write_aichan_list(places: &Places, items: &[Value]) -> Result<(), RpcError> {
    let path = places.ai_dir().join("conversations.json");
    let bytes = serde_json::to_vec_pretty(items).map_err(|e| RpcError::internal(e.to_string()))?;
    atomic_write(&path, &bytes, 0o600).map_err(|e| RpcError::internal(e.to_string()))
}

pub fn create_aichan_record(
    places: &Places,
    scope: &str,
    workspace: Option<&str>,
    epic: Option<&str>,
    nous: Option<&str>,
    task: &str,
) -> Result<Value, RpcError> {
    let mut items = read_aichan_list(places);
    let id = hex::encode(&uuid::Uuid::new_v4().as_bytes()[..8]);
    let rec = json!({
        "id": id,
        "scope": scope,
        "workspace": workspace,
        "epic": epic,
        "nous": nous,
        "title": task.chars().take(60).collect::<String>(),
        "task": task,
        "slot": format!("ai:{id}"),
        "socket": places.machine.join(format!("ai-{id}.sock")).to_string_lossy(),
        "created": utc_stamp(),
    });
    items.push(rec.clone());
    write_aichan_list(places, &items)?;
    Ok(rec)
}

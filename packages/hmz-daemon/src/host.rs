//! Per-workspace Host runtime, subscriptions, exclusive epic lock (`409`),
//! live `HMZ_FLOW_CALLBACK` Unix socket server (`<= 65536` bytes per frame), and notices/chats.

use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::Mutex;

use serde_json::{Value, json};
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::net::UnixListener;

use crate::places::{Places, atomic_write};
use crate::rpc::{RpcError, RpcResult};
use crate::store::secrets::utc_stamp;

/// Strict maximum payload size for a single `HMZ_FLOW_CALLBACK` frame (`REQ-FLOW-013`, `INV-FLOW-006`).
pub const MAX_FLOW_CALLBACK_BYTES: usize = 65_536;

#[derive(Clone, Debug)]
pub struct HostSlot {
    pub workspace: String,
    pub slot: String,
    pub state: String,
    pub run: Option<String>,
    pub epic_kind: String,
    pub flow: Option<String>,
    pub epic: Option<String>,
    pub chat: Option<String>,
    pub task: Option<String>,
    pub clients: usize,
    pub board: HashMap<String, Value>,
    pub pending: Vec<Value>,
    pub envs: HashMap<String, PathBuf>,
}

impl HostSlot {
    pub fn new(workspace: String, slot: String) -> Self {
        let mut envs = HashMap::new();
        envs.insert("workspace".to_owned(), PathBuf::from(&workspace));
        envs.insert("default".to_owned(), PathBuf::from(&workspace));
        Self {
            workspace,
            slot,
            state: "idle".to_owned(),
            run: None,
            epic_kind: "epic".to_owned(),
            flow: None,
            epic: None,
            chat: None,
            task: None,
            clients: 0,
            board: HashMap::new(),
            pending: Vec::new(),
            envs,
        }
    }

    pub fn status_json(&self) -> Value {
        json!({
            "attached": self.clients > 0,
            "clients": self.clients,
            "slot": self.slot,
            "state": self.state,
            "run": self.run,
            "epic_kind": self.epic_kind,
            "flow": self.flow,
            "epic": self.epic,
            "chat": self.chat,
            "starting": [],
            "task": self.task,
            "pending": self.pending,
            "ended": null,
            "budget": null,
            "usage": {},
            "cost_complete": true,
            "cost_accounted": true,
            "api_equivalent": 0.0,
            "flows": [],
            "calls": []
        })
    }
}

#[derive(Clone, Debug)]
pub struct Subscription {
    pub sub: String,
    pub workspace: String,
    pub slot: String,
}

#[derive(Default)]
pub struct HostManager {
    pub hosts: Mutex<HashMap<(String, String), HostSlot>>,
    pub subs: Mutex<HashMap<String, Subscription>>,
    pub notices: Mutex<Vec<Value>>,
    pub notice_subs: Mutex<HashMap<String, u64>>,
    pub runners: Mutex<HashMap<(String, String), Value>>,
    pub flowverses: Mutex<HashMap<String, Value>>,
    pub accounts: Mutex<Vec<Value>>,
    pub nous: Mutex<HashMap<String, Value>>,
}

impl HostManager {
    pub fn open_host(&self, places: &Places, workspace: &str, slot: &str) -> RpcResult {
        let mut hosts = self.hosts.lock().unwrap();
        let key = (workspace.to_owned(), slot.to_owned());
        let entry = hosts
            .entry(key)
            .or_insert_with(|| HostSlot::new(workspace.to_owned(), slot.to_owned()));
        let rec = json!({
            "workspace": workspace,
            "slot": slot,
            "pid": std::process::id(),
            "started": utc_stamp(),
            "protocol": crate::rpc::PROTOCOL_VERSION,
        });
        let record_path = places.host_record(workspace, slot);
        if let Ok(bytes) = serde_json::to_vec_pretty(&rec) {
            let _ = atomic_write(&record_path, &bytes, 0o600);
        }
        Ok(json!({
            "workspace": workspace,
            "slot": slot,
            "status": entry.status_json(),
        }))
    }

    pub fn attach(&self, workspace: &str, slot: &str) -> Value {
        let mut hosts = self.hosts.lock().unwrap();
        let key = (workspace.to_owned(), slot.to_owned());
        let host = hosts
            .entry(key)
            .or_insert_with(|| HostSlot::new(workspace.to_owned(), slot.to_owned()));
        host.clients += 1;
        let sub_id = format!("sub-{}", &uuid::Uuid::new_v4().to_string()[..12]);
        self.subs.lock().unwrap().insert(
            sub_id.clone(),
            Subscription {
                sub: sub_id.clone(),
                workspace: workspace.to_owned(),
                slot: slot.to_owned(),
            },
        );
        json!({
            "sub": sub_id,
            "workspace": workspace,
            "slot": slot,
            "status": host.status_json(),
            "replay": [],
        })
    }

    pub fn resolve_sub(&self, sub_id: &str) -> Result<Subscription, RpcError> {
        self.subs
            .lock()
            .unwrap()
            .get(sub_id)
            .cloned()
            .ok_or_else(|| RpcError::not_found(format!("No such subscription `{sub_id}`.")))
    }

    /// Exclusive epic start (`REQ-DAEMON-005`): returns `409` if an epic is already active on this host.
    pub fn start_epic(
        &self,
        sub_id: &str,
        flow: Option<String>,
        task: Option<String>,
    ) -> RpcResult {
        let sub = self.resolve_sub(sub_id)?;
        let mut hosts = self.hosts.lock().unwrap();
        let host = hosts
            .get_mut(&(sub.workspace.clone(), sub.slot.clone()))
            .ok_or_else(|| RpcError::not_found("Host is not open."))?;
        if host.state == "running" {
            return Err(RpcError::conflict(
                "An epic is already running on this host.",
            ));
        }
        let run_id = format!("epic-{}", &uuid::Uuid::new_v4().to_string()[..8]);
        host.state = "running".to_owned();
        host.run = Some(run_id.clone());
        host.epic = Some(run_id.clone());
        host.flow = flow;
        host.task = task;
        Ok(json!({
            "run": run_id,
            "epic": host.epic,
            "status": host.status_json(),
        }))
    }

    pub fn stop_epic(&self, sub_id: &str) -> RpcResult {
        let sub = self.resolve_sub(sub_id)?;
        let mut hosts = self.hosts.lock().unwrap();
        let host = hosts
            .get_mut(&(sub.workspace.clone(), sub.slot.clone()))
            .ok_or_else(|| RpcError::not_found("Host is not open."))?;
        host.state = "idle".to_owned();
        Ok(json!({ "ok": true, "status": host.status_json() }))
    }

    pub fn detach(&self, sub_id: &str) -> RpcResult {
        if let Some(sub) = self.subs.lock().unwrap().remove(sub_id) {
            let mut hosts = self.hosts.lock().unwrap();
            if let Some(host) = hosts.get_mut(&(sub.workspace, sub.slot)) {
                host.clients = host.clients.saturating_sub(1);
            }
        }
        Ok(json!({ "ok": true }))
    }

    pub fn env_root_for_sub(&self, sub_id: &str, env_id: &str) -> Result<PathBuf, RpcError> {
        let sub = self.resolve_sub(sub_id)?;
        let hosts = self.hosts.lock().unwrap();
        let host = hosts
            .get(&(sub.workspace.clone(), sub.slot.clone()))
            .ok_or_else(|| RpcError::not_found("Host is not open."))?;
        Ok(host
            .envs
            .get(env_id)
            .cloned()
            .unwrap_or_else(|| PathBuf::from(&sub.workspace)))
    }
}

/// Spawn a bounded `HMZ_FLOW_CALLBACK` Unix domain socket server (`REQ-FLOW-013`, `INV-FLOW-006`).
/// Rejects any incoming callback payload exceeding `65_536` bytes with code `413`.
pub async fn spawn_flow_callback_server(
    sock_path: PathBuf,
    expected_token: String,
) -> std::io::Result<tokio::task::JoinHandle<()>> {
    let _ = std::fs::remove_file(&sock_path);
    let listener = UnixListener::bind(&sock_path)?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let _ = std::fs::set_permissions(&sock_path, std::fs::Permissions::from_mode(0o600));
    }
    let handle = tokio::spawn(async move {
        while let Ok((stream, _)) = listener.accept().await {
            let token = expected_token.clone();
            tokio::spawn(async move {
                let (r, mut w) = stream.into_split();
                let mut reader = BufReader::new(r);
                let mut buf = Vec::new();
                loop {
                    buf.clear();
                    let Ok(n) = reader.read_until(b'\n', &mut buf).await else {
                        break;
                    };
                    if n == 0 {
                        break;
                    }
                    if buf.len() > MAX_FLOW_CALLBACK_BYTES {
                        let resp = json!({
                            "jsonrpc": "2.0",
                            "id": null,
                            "error": {
                                "code": 413,
                                "message": format!("Callback frame exceeds {MAX_FLOW_CALLBACK_BYTES} bytes limit.")
                            }
                        });
                        let _ = w.write_all(resp.to_string().as_bytes()).await;
                        let _ = w.write_all(b"\n").await;
                        let _ = w.flush().await;
                        continue;
                    }
                    let Ok(req) = serde_json::from_slice::<Value>(&buf) else {
                        continue;
                    };
                    let id = req.get("id").cloned().unwrap_or(Value::Null);
                    let req_tok = req
                        .get("params")
                        .and_then(|p| p.get("_token"))
                        .and_then(Value::as_str);
                    if let Some(t) = req_tok
                        && t != token
                    {
                        let resp = json!({
                            "jsonrpc": "2.0",
                            "id": id,
                            "error": { "code": 403, "message": "Invalid callback token." }
                        });
                        let _ = w.write_all(resp.to_string().as_bytes()).await;
                        let _ = w.write_all(b"\n").await;
                        let _ = w.flush().await;
                        continue;
                    }
                    let method = req.get("method").and_then(Value::as_str).unwrap_or("");
                    let result = match method {
                        "state.get" => json!({ "value": null }),
                        "state.set" | "progress.emit" => json!({ "ok": true }),
                        "artifact.put" => json!({ "digest": "sha256:0" }),
                        "outworlder.ask" => json!({ "answer": "" }),
                        _ => json!({ "ok": true }),
                    };
                    let resp = json!({ "jsonrpc": "2.0", "id": id, "result": result });
                    let _ = w.write_all(resp.to_string().as_bytes()).await;
                    let _ = w.write_all(b"\n").await;
                    let _ = w.flush().await;
                }
            });
        }
    });
    Ok(handle)
}

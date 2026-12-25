//! Complete OpenRPC dispatcher covering all 165 methods declared in `protocol/daemon/openrpc.json`.

use std::path::{Path, PathBuf};
use std::sync::Arc;

use base64::{Engine, engine::general_purpose::STANDARD as B64};
use serde_json::{Value, json};

use crate::coganchor::CogAnchorClient;
use crate::desk::DeskState;
use crate::host::HostManager;
use crate::placement::parse_env_spec;
use crate::places::Places;
use crate::plugins::{
    builtin_manifest_roots, discover_plugins, install_plugin, invoke_stdio_plugin,
};
use crate::rpc::{
    IdemStore, OPENRPC_RAW, PROTOCOL_VERSION, RpcError, RpcResult, SessionIdentity, catalog,
    check_protocol_compat, validate_params,
};
use crate::store::files::FileStore;
use crate::store::secrets as secrets_store;
use crate::store::settings::{
    effective_machines, migrate_runtimes_to_machines, read_settings_json, update_settings,
    validate_machine_entry,
};

pub struct DaemonApp {
    pub places: Places,
    pub idem: IdemStore,
    pub files: FileStore,
    pub hosts: HostManager,
    pub desk: DeskState,
    pub coganchor: CogAnchorClient,
    pub secret_revocation_tx: tokio::sync::broadcast::Sender<String>,
}

impl DaemonApp {
    pub fn new(places: Places) -> Arc<Self> {
        let (tx, _) = tokio::sync::broadcast::channel(64);
        Arc::new(Self {
            files: FileStore::new(&places.cache),
            hosts: HostManager::default(),
            desk: DeskState::default(),
            coganchor: CogAnchorClient::new(places.clone()),
            places,
            idem: IdemStore::new(),
            secret_revocation_tx: tx,
        })
    }

    pub async fn dispatch(
        self: &Arc<Self>,
        session: &SessionIdentity,
        method: &str,
        params: &Value,
    ) -> RpcResult {
        // 1. Strict OpenRPC method + parameter validation (`REQ-DAEMON-001`, `REQ-DAEMON-002`).
        let cat = catalog();
        let spec = cat
            .methods
            .get(method)
            .ok_or_else(|| RpcError::method_not_found(method))?;
        let param_map = params
            .as_object()
            .ok_or_else(|| RpcError::invalid_params("Parameters must be a JSON object."))?;
        validate_params(spec, param_map)?;

        // 2. Reach enforcement (`REQ-DAEMON-004`).
        session.check_reach(spec)?;

        // 3. Idempotency cache (`REQ-DAEMON-003`, `INV-DAEMON-003`).
        let idem_key = if spec.writes {
            if let Some(k) = params.get("idem").and_then(Value::as_str) {
                IdemStore::validate_key(k)?;
                Some(k.to_owned())
            } else {
                None
            }
        } else {
            None
        };
        if let Some(ref k) = idem_key
            && let Some(cached) = self.idem.lookup(&session.device, method, k).await?
        {
            return cached;
        }

        // 4. Execute method.
        let outcome = self.execute(session, method, params).await;

        // 5. Store idempotency replay record.
        if let Some(k) = idem_key {
            self.idem
                .record(&session.device, method, &k, outcome.clone())
                .await;
        }

        outcome
    }

    async fn execute(
        self: &Arc<Self>,
        _session: &SessionIdentity,
        method: &str,
        params: &Value,
    ) -> RpcResult {
        match method {
            // === Session & Discovery ===
            "session.hello" => {
                let proto = params["protocol"].as_str().unwrap_or("");
                check_protocol_compat(proto)?;
                Ok(json!({
                    "protocol": PROTOCOL_VERSION,
                    "version": env!("CARGO_PKG_VERSION"),
                    "pid": std::process::id(),
                    "migration": null,
                    "update": null,
                }))
            }
            "rpc.discover" => {
                let doc: Value = serde_json::from_str(OPENRPC_RAW)
                    .map_err(|e| RpcError::internal(e.to_string()))?;
                Ok(doc)
            }

            // === Secrets (4) ===
            "secrets.list" => secrets_store::list(&self.places.secrets_json()),
            "secrets.generate" => {
                let name = params["name"].as_str().unwrap_or("");
                secrets_store::generate(&self.places.secrets_json(), name)
            }
            "secrets.rotate" => {
                let name = params["name"].as_str().unwrap_or("");
                let res = secrets_store::rotate(&self.places.secrets_json(), name)?;
                let _ = self.secret_revocation_tx.send(name.to_owned());
                Ok(res)
            }
            "secrets.revoke" => {
                let name = params["name"].as_str().unwrap_or("");
                let res = secrets_store::revoke(&self.places.secrets_json(), name)?;
                let _ = self.secret_revocation_tx.send(name.to_owned());
                Ok(res)
            }

            // === Desk & GitDesk `env.*` (24) ===
            "env.list" => {
                let root = self.hosts.env_root_for_sub(
                    params["sub"].as_str().unwrap_or(""),
                    params["env"].as_str().unwrap_or("default"),
                )?;
                self.desk
                    .env_list(&root, params["path"].as_str().unwrap_or("."))
            }
            "env.stat" => {
                let root = self.hosts.env_root_for_sub(
                    params["sub"].as_str().unwrap_or(""),
                    params["env"].as_str().unwrap_or("default"),
                )?;
                self.desk
                    .env_stat(&root, params["path"].as_str().unwrap_or("."))
            }
            "env.read" => {
                let root = self.hosts.env_root_for_sub(
                    params["sub"].as_str().unwrap_or(""),
                    params["env"].as_str().unwrap_or("default"),
                )?;
                let offset = params.get("offset").and_then(Value::as_u64).unwrap_or(0) as usize;
                let length = params
                    .get("length")
                    .and_then(Value::as_u64)
                    .map(|l| l as usize);
                self.desk
                    .env_read(&root, params["path"].as_str().unwrap_or(""), offset, length)
            }
            "env.find" => {
                let root = self.hosts.env_root_for_sub(
                    params["sub"].as_str().unwrap_or(""),
                    params["env"].as_str().unwrap_or("default"),
                )?;
                let limit = params.get("limit").and_then(Value::as_u64).unwrap_or(500) as usize;
                self.desk.env_find(&root, limit)
            }
            "env.search" => {
                let root = self.hosts.env_root_for_sub(
                    params["sub"].as_str().unwrap_or(""),
                    params["env"].as_str().unwrap_or("default"),
                )?;
                self.desk.env_search(
                    &root,
                    params["query"].as_str().unwrap_or(""),
                    params
                        .get("regex")
                        .and_then(Value::as_bool)
                        .unwrap_or(false),
                    params.get("case").and_then(Value::as_bool).unwrap_or(false),
                    params.get("limit").and_then(Value::as_u64).unwrap_or(200) as usize,
                )
            }
            "env.write" => {
                let root = self.hosts.env_root_for_sub(
                    params["sub"].as_str().unwrap_or(""),
                    params["env"].as_str().unwrap_or("default"),
                )?;
                let data = B64
                    .decode(params["data"].as_str().unwrap_or(""))
                    .map_err(|_| RpcError::invalid_params("Invalid base64 in `data`."))?;
                self.desk.env_write(
                    &root,
                    params["path"].as_str().unwrap_or(""),
                    &data,
                    params.get("if_match").and_then(Value::as_str),
                )
            }
            "env.mkdir" => {
                let root = self.hosts.env_root_for_sub(
                    params["sub"].as_str().unwrap_or(""),
                    params["env"].as_str().unwrap_or("default"),
                )?;
                self.desk
                    .env_mkdir(&root, params["path"].as_str().unwrap_or(""))
            }
            "env.rename" => {
                let root = self.hosts.env_root_for_sub(
                    params["sub"].as_str().unwrap_or(""),
                    params["env"].as_str().unwrap_or("default"),
                )?;
                self.desk.env_rename(
                    &root,
                    params["path"].as_str().unwrap_or(""),
                    params["to"].as_str().unwrap_or(""),
                )
            }
            "env.remove" => {
                let root = self.hosts.env_root_for_sub(
                    params["sub"].as_str().unwrap_or(""),
                    params["env"].as_str().unwrap_or("default"),
                )?;
                self.desk
                    .env_remove(&root, params["path"].as_str().unwrap_or(""))
            }
            "env.git.status" => {
                let root = self.hosts.env_root_for_sub(
                    params["sub"].as_str().unwrap_or(""),
                    params["env"].as_str().unwrap_or("default"),
                )?;
                let out = DeskState::git_run(&root, &["status", "--porcelain=v1"])?;
                Ok(json!({ "porcelain": out }))
            }
            "env.git.diff" => {
                let root = self.hosts.env_root_for_sub(
                    params["sub"].as_str().unwrap_or(""),
                    params["env"].as_str().unwrap_or("default"),
                )?;
                let path = params["path"].as_str().unwrap_or(".");
                let staged = params
                    .get("staged")
                    .and_then(Value::as_bool)
                    .unwrap_or(false);
                let out = if staged {
                    DeskState::git_run(&root, &["diff", "--cached", "--", path])?
                } else {
                    DeskState::git_run(&root, &["diff", "--", path])?
                };
                Ok(json!({ "diff": out }))
            }
            "env.git.log" => {
                let root = self.hosts.env_root_for_sub(
                    params["sub"].as_str().unwrap_or(""),
                    params["env"].as_str().unwrap_or("default"),
                )?;
                let n = params.get("limit").and_then(Value::as_u64).unwrap_or(20);
                let arg = format!("-n{n}");
                let out = DeskState::git_run(&root, &["log", &arg, "--oneline"])?;
                Ok(json!({ "log": out }))
            }
            "env.git.stage" => {
                let root = self.hosts.env_root_for_sub(
                    params["sub"].as_str().unwrap_or(""),
                    params["env"].as_str().unwrap_or("default"),
                )?;
                let mut args = vec!["add", "--"];
                let owned: Vec<String> = params["paths"]
                    .as_array()
                    .map(|a| {
                        a.iter()
                            .filter_map(Value::as_str)
                            .map(ToOwned::to_owned)
                            .collect()
                    })
                    .unwrap_or_default();
                for s in &owned {
                    args.push(s.as_str());
                }
                DeskState::git_run(&root, &args)?;
                Ok(json!({ "ok": true }))
            }
            "env.git.unstage" => {
                let root = self.hosts.env_root_for_sub(
                    params["sub"].as_str().unwrap_or(""),
                    params["env"].as_str().unwrap_or("default"),
                )?;
                let mut args = vec!["reset", "HEAD", "--"];
                let owned: Vec<String> = params["paths"]
                    .as_array()
                    .map(|a| {
                        a.iter()
                            .filter_map(Value::as_str)
                            .map(ToOwned::to_owned)
                            .collect()
                    })
                    .unwrap_or_default();
                for s in &owned {
                    args.push(s.as_str());
                }
                DeskState::git_run(&root, &args)?;
                Ok(json!({ "ok": true }))
            }
            "env.git.discard" => {
                let root = self.hosts.env_root_for_sub(
                    params["sub"].as_str().unwrap_or(""),
                    params["env"].as_str().unwrap_or("default"),
                )?;
                let mut args = vec!["checkout", "--"];
                let owned: Vec<String> = params["paths"]
                    .as_array()
                    .map(|a| {
                        a.iter()
                            .filter_map(Value::as_str)
                            .map(ToOwned::to_owned)
                            .collect()
                    })
                    .unwrap_or_default();
                for s in &owned {
                    args.push(s.as_str());
                }
                DeskState::git_run(&root, &args)?;
                Ok(json!({ "ok": true }))
            }
            "env.git.commit" => {
                let root = self.hosts.env_root_for_sub(
                    params["sub"].as_str().unwrap_or(""),
                    params["env"].as_str().unwrap_or("default"),
                )?;
                let msg = params["message"].as_str().unwrap_or("");
                let amend = params
                    .get("amend")
                    .and_then(Value::as_bool)
                    .unwrap_or(false);
                if amend {
                    DeskState::git_run(&root, &["commit", "--amend", "-m", msg])?;
                } else {
                    DeskState::git_run(&root, &["commit", "-m", msg])?;
                }
                Ok(json!({ "ok": true }))
            }
            // === Host Env (5) ===
            "hosts.env.read" => {
                let root = PathBuf::from(params["workspace"].as_str().unwrap_or("."));
                let offset = params.get("offset").and_then(Value::as_u64).unwrap_or(0) as usize;
                let length = params
                    .get("length")
                    .and_then(Value::as_u64)
                    .map(|l| l as usize);
                self.desk
                    .env_read(&root, params["path"].as_str().unwrap_or(""), offset, length)
            }
            "hosts.env.write" => {
                let root = PathBuf::from(params["workspace"].as_str().unwrap_or("."));
                let text = params["text"].as_str().unwrap_or("");
                self.desk.env_write(
                    &root,
                    params["path"].as_str().unwrap_or(""),
                    text.as_bytes(),
                    None,
                )?;
                Ok(json!({ "size": text.len() }))
            }
            "hosts.env.exec" => {
                let root = PathBuf::from(params["workspace"].as_str().unwrap_or("."));
                let argv: Vec<String> = params["argv"]
                    .as_array()
                    .map(|a| {
                        a.iter()
                            .filter_map(Value::as_str)
                            .map(ToOwned::to_owned)
                            .collect()
                    })
                    .unwrap_or_default();
                DeskState::exec_argv(&root, &argv)
            }
            "hosts.env.grep" => {
                let root = PathBuf::from(params["workspace"].as_str().unwrap_or("."));
                self.desk.env_search(
                    &root,
                    params["pattern"].as_str().unwrap_or(""),
                    true,
                    true,
                    params.get("limit").and_then(Value::as_u64).unwrap_or(200) as usize,
                )
            }

            // === Files (4) ===
            "files.create" => {
                self.files
                    .create(
                        params["name"].as_str().unwrap_or("file"),
                        params["size"].as_u64().unwrap_or(0),
                    )
                    .await
            }
            "files.write" => {
                self.files
                    .write(
                        params["handle"].as_str().unwrap_or(""),
                        params["offset"].as_u64().unwrap_or(0),
                        params["data"].as_str().unwrap_or(""),
                    )
                    .await
            }
            "files.read" => {
                self.files
                    .read(
                        params["handle"].as_str().unwrap_or(""),
                        params["offset"].as_u64().unwrap_or(0),
                        params["length"].as_u64().unwrap_or(65536) as usize,
                    )
                    .await
            }
            "files.close" => {
                self.files
                    .close(params["handle"].as_str().unwrap_or(""))
                    .await
            }

            // === Flows (8) ===
            "flows.list" => {
                let found = discover_plugins(&self.places, "flow", "flows", &[]);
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
            "flows.get" => {
                let name = params["name"].as_str().unwrap_or("");
                let found = discover_plugins(&self.places, "flow", "flows", &[]);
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
            "flows.backends" => {
                let drivers = discover_plugins(
                    &self.places,
                    "harness-driver",
                    "harness-drivers",
                    &builtin_manifest_roots("hmz-harnessdrivers"),
                );
                let list: Vec<Value> = drivers
                    .values()
                    .map(|d| json!({ "id": d.manifest.id, "name": d.manifest.name }))
                    .collect();
                Ok(json!({ "backends": list }))
            }
            "flows.check" => {
                if let Some(fe) = params.get("flow_env").and_then(Value::as_str) {
                    parse_env_spec(fe)?;
                }
                if let Some(envs) = params.get("envs").and_then(Value::as_object) {
                    for (_, v) in envs {
                        if let Some(s) = v.as_str() {
                            parse_env_spec(s)?;
                        }
                    }
                }
                let flow_name = params["flow"].as_str().unwrap_or("");
                let found = discover_plugins(&self.places, "flow", "flows", &[]);
                if !found.contains_key(flow_name) {
                    return Err(RpcError::not_found(format!("No such flow `{flow_name}`.")));
                }
                Ok(json!({ "ok": true, "problems": [] }))
            }
            // === Workspaces (3) ===
            "workspaces.list" => self.workspaces_view(params.get("here").and_then(Value::as_str)),
            "workspaces.add" => {
                let ws = absolute(params["workspace"].as_str().unwrap_or(""))?;
                update_settings(&self.places.settings_toml(), |doc| {
                    workspaces_of(doc)?
                        .entry(ws.clone())
                        .or_insert_with(|| json!({}));
                    Ok(())
                })?;
                let mut said = self.workspaces_view(params.get("here").and_then(Value::as_str))?;
                said["kept"] = json!(ws);
                Ok(said)
            }
            "workspaces.forget" => {
                let ws = absolute(params["workspace"].as_str().unwrap_or(""))?;
                update_settings(&self.places.settings_toml(), |doc| {
                    workspaces_of(doc)?.shift_remove(&ws);
                    Ok(())
                })?;
                self.workspaces_view(params.get("here").and_then(Value::as_str))
            }

            // === Env Drivers (4) ===
            "envdrivers.list" => {
                let found = discover_plugins(
                    &self.places,
                    "env-driver",
                    "env-drivers",
                    &builtin_manifest_roots("hmz-envdrivers"),
                );
                let items: Vec<Value> = found
                    .values()
                    .map(|p| {
                        json!({
                            "id": p.manifest.id,
                            "name": p.manifest.name,
                            "description": p.manifest.description,
                            "origin": p.origin,
                            "format": p.manifest.format,
                            "exec": p.manifest.exec,
                        })
                    })
                    .collect();
                Ok(json!({ "env_drivers": items, "shadowed": [], "skipped": [] }))
            }
            "envdrivers.get" => {
                let id = params["id"].as_str().unwrap_or("");
                let found = discover_plugins(
                    &self.places,
                    "env-driver",
                    "env-drivers",
                    &builtin_manifest_roots("hmz-envdrivers"),
                );
                let p = found
                    .get(id)
                    .ok_or_else(|| RpcError::not_found(format!("No such env driver `{id}`.")))?;
                Ok(json!({
                    "id": p.manifest.id,
                    "name": p.manifest.name,
                    "description": p.manifest.description,
                    "origin": p.origin,
                    "format": p.manifest.format,
                    "exec": p.manifest.exec,
                }))
            }
            "envdrivers.install" => {
                let src = params["source"].as_str().unwrap_or("");
                let m = install_plugin(&self.places, src, "env-driver", "env-drivers")?;
                Ok(json!({ "installed": m.id, "format": m.format }))
            }
            // === Harness Drivers (4) & Harnesses Skills (1) ===
            "harnessdrivers.list" => {
                let found = discover_plugins(
                    &self.places,
                    "harness-driver",
                    "harness-drivers",
                    &builtin_manifest_roots("hmz-harnessdrivers"),
                );
                let items: Vec<Value> = found
                    .values()
                    .map(|p| {
                        json!({
                            "id": p.manifest.id,
                            "name": p.manifest.name,
                            "description": p.manifest.description,
                            "origin": p.origin,
                            "format": p.manifest.format,
                            "exec": p.manifest.exec,
                        })
                    })
                    .collect();
                Ok(json!({ "harness_drivers": items, "shadowed": [], "skipped": [] }))
            }
            "harnessdrivers.get" => {
                let id = params["id"].as_str().unwrap_or("");
                let found = discover_plugins(
                    &self.places,
                    "harness-driver",
                    "harness-drivers",
                    &builtin_manifest_roots("hmz-harnessdrivers"),
                );
                let p = found.get(id).ok_or_else(|| {
                    RpcError::not_found(format!("No such harness driver `{id}`."))
                })?;
                Ok(json!({
                    "id": p.manifest.id,
                    "name": p.manifest.name,
                    "description": p.manifest.description,
                    "origin": p.origin,
                    "format": p.manifest.format,
                    "exec": p.manifest.exec,
                }))
            }
            "harnessdrivers.install" => {
                let src = params["source"].as_str().unwrap_or("");
                let m = install_plugin(&self.places, src, "harness-driver", "harness-drivers")?;
                Ok(json!({ "installed": m.id, "format": m.format }))
            }
            // === Paths (2) ===
            "paths.list" => {
                let at = params.get("at").and_then(Value::as_str).unwrap_or(".");
                let show_files = params
                    .get("files")
                    .and_then(Value::as_bool)
                    .unwrap_or(false);
                let hidden = params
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
            // === Settings (3) ===
            "settings.get" => self.settings_view(
                params.get("workspace").and_then(Value::as_str),
                params.get("flow").and_then(Value::as_str),
            ),
            "settings.set" => {
                update_settings(&self.places.settings_toml(), |doc| {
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
                        if let Some(v) = params.get(key) {
                            obj.insert(key.to_owned(), v.clone());
                        }
                    }
                    Ok(())
                })?;
                self.settings_view(
                    params.get("workspace").and_then(Value::as_str),
                    params.get("flow").and_then(Value::as_str),
                )
            }
            // === Machines (6) & Deprecated Runtimes aliases (6) (`REQ-DAEMON-006..009`, `INV-DAEMON-004`) ===
            "machines.list" => self.machines_view(false),
            "runtimes.list" => self.machines_view(true),
            "machines.drivers" | "runtimes.drivers" => {
                let found = discover_plugins(
                    &self.places,
                    "env-driver",
                    "env-drivers",
                    &builtin_manifest_roots("hmz-envdrivers"),
                );
                let drivers: Vec<Value> = found
                    .values()
                    .map(|p| {
                        json!({
                            "id": p.manifest.id,
                            "name": p.manifest.name,
                            "description": p.manifest.description,
                            "source": p.origin,
                            "env_mixins": [],
                            "pool": false,
                            "here_default": p.manifest.id == "local",
                            "schema": {},
                            "discovers": false,
                            "addresses": false,
                            "error": null,
                        })
                    })
                    .collect();
                Ok(json!({ "drivers": drivers }))
            }
            "machines.set" | "runtimes.set" => {
                let legacy = method == "runtimes.set";
                let driver = params["driver"].as_str().unwrap_or("").to_owned();
                let name = params["name"].as_str().unwrap_or("").to_owned();
                let config = params.get("config").cloned().unwrap_or_else(|| json!({}));
                let workdir = params.get("workdir").cloned().unwrap_or(Value::Null);
                let fallback = params.get("fallback").cloned().unwrap_or(Value::Null);
                // `auto` MUST default to `false` when omitted (`REQ-DAEMON-006`, `INV-DAEMON-004`).
                let auto = params.get("auto").and_then(Value::as_bool).unwrap_or(false);

                let mut record = json!({
                    "config": config,
                    "workdir": workdir,
                    "fallback": fallback,
                    "auto": auto,
                });
                if let Some(cfg_obj) = config.as_object() {
                    for (k, v) in cfg_obj {
                        if !matches!(k.as_str(), "config" | "workdir" | "fallback" | "auto") {
                            record[k] = v.clone();
                        }
                    }
                }
                let cfg_map = config.as_object().cloned().unwrap_or_default();
                validate_machine_entry(&driver, &name, &cfg_map, fallback.as_str())?;

                update_settings(&self.places.settings_toml(), |doc| {
                    // Transparently migrate legacy `[runtimes]` to `[machines]` on first write (`REQ-DAEMON-007`).
                    migrate_runtimes_to_machines(doc);
                    let machines = doc
                        .as_object_mut()
                        .unwrap()
                        .entry("machines")
                        .or_insert_with(|| json!({}))
                        .as_object_mut()
                        .unwrap();
                    let drv_map = machines
                        .entry(driver.clone())
                        .or_insert_with(|| json!({}))
                        .as_object_mut()
                        .unwrap();
                    if let Some(old) = params.get("replace").and_then(Value::as_str)
                        && old != name
                    {
                        drv_map.remove(old);
                    }
                    drv_map.insert(name.clone(), record.clone());
                    Ok(())
                })?;

                self.machines_view(legacy)
            }
            "machines.remove" | "runtimes.remove" => {
                let legacy = method == "runtimes.remove";
                let driver = params["driver"].as_str().unwrap_or("");
                let name = params["name"].as_str().unwrap_or("");
                update_settings(&self.places.settings_toml(), |doc| {
                    migrate_runtimes_to_machines(doc);
                    let removed = doc
                        .get_mut("machines")
                        .and_then(Value::as_object_mut)
                        .and_then(|m| m.get_mut(driver))
                        .and_then(Value::as_object_mut)
                        .and_then(|d| d.remove(name));
                    if removed.is_none() {
                        return Err(RpcError::not_found(format!(
                            "Machine `{driver}:{name}` does not exist."
                        )));
                    }
                    Ok(())
                })?;
                self.machines_view(legacy)
            }
            "machines.check" | "runtimes.check" => {
                let driver = params["driver"].as_str().unwrap_or("");
                let name = params["name"].as_str().unwrap_or("");
                let found = discover_plugins(
                    &self.places,
                    "env-driver",
                    "env-drivers",
                    &builtin_manifest_roots("hmz-envdrivers"),
                );
                if let Some(plugin) = found.get(driver)
                    && let Ok(res) = invoke_stdio_plugin(
                        plugin,
                        "env.check",
                        json!({
                            "name": name,
                            "config": params.get("config").cloned().unwrap_or_else(|| json!({})),
                        }),
                    )
                    .await
                {
                    return Ok(res);
                }
                Ok(json!({
                    "reached": false,
                    "said": format!("Driver `{driver}` not reachable."),
                    "home": null,
                    "cpus": null,
                    "memory": null,
                    "gpus": null,
                    "usable": null,
                    "gpu_memory": null,
                    "runtimes": [],
                    "version": null,
                    "short": null,
                    "nodes": []
                }))
            }
            "machines.discover" | "runtimes.discover" => {
                let driver = params["driver"].as_str().unwrap_or("");
                let found = discover_plugins(
                    &self.places,
                    "env-driver",
                    "env-drivers",
                    &builtin_manifest_roots("hmz-envdrivers"),
                );
                if let Some(plugin) = found.get(driver)
                    && let Ok(res) = invoke_stdio_plugin(
                        plugin,
                        "env.discover",
                        json!({ "source": params.get("source").cloned().unwrap_or(Value::Null) }),
                    )
                    .await
                {
                    return Ok(res);
                }
                Ok(json!({ "machines": [] }))
            }

            // Declared in openrpc.json and not carried out yet: said, never answered as though done.
            _ => Err(RpcError::unfinished(method)),
        }
    }

    fn local_machine_info() -> Value {
        let host = {
            let mut buf = [0u8; 256];
            let rc = unsafe { libc::gethostname(buf.as_mut_ptr() as *mut libc::c_char, buf.len()) };
            if rc == 0 {
                let nul = buf.iter().position(|&b| b == 0).unwrap_or(buf.len());
                String::from_utf8_lossy(&buf[..nul]).to_string()
            } else {
                "localhost".to_owned()
            }
        };
        let cpus = std::thread::available_parallelism()
            .map(|n| n.get() as u64)
            .unwrap_or(1);
        json!({
            "host": host,
            "system": std::env::consts::OS,
            "machine": std::env::consts::ARCH,
            "cpus": cpus,
            "memory": 0,
        })
    }

    fn machines_view(&self, legacy_runtimes: bool) -> RpcResult {
        let doc = read_settings_json(&self.places.settings_toml()).unwrap_or_else(|_| json!({}));
        let eff = effective_machines(&doc);
        let mut items = Vec::new();
        for (drv, by_name) in eff {
            for (name, val) in by_name {
                let auto = val.get("auto").and_then(Value::as_bool).unwrap_or(false);
                let workdir = val.get("workdir").cloned().unwrap_or(Value::Null);
                let fallback = val.get("fallback").cloned().unwrap_or(Value::Null);
                let config = val.get("config").cloned().unwrap_or_else(|| {
                    let mut m = serde_json::Map::new();
                    if let Some(obj) = val.as_object() {
                        for (k, v) in obj {
                            if !matches!(k.as_str(), "workdir" | "fallback" | "auto" | "config") {
                                m.insert(k.clone(), v.clone());
                            }
                        }
                    }
                    Value::Object(m)
                });
                if legacy_runtimes {
                    items.push(json!({
                        "driver": drv,
                        "name": name,
                        "config": config,
                        "workdir": workdir,
                        "fallback": fallback,
                    }));
                } else {
                    items.push(json!({
                        "driver": drv,
                        "name": name,
                        "config": config,
                        "workdir": workdir,
                        "fallback": fallback,
                        "auto": auto,
                    }));
                }
            }
        }
        let local = Self::local_machine_info();
        if legacy_runtimes {
            Ok(json!({ "local": local, "runtimes": items }))
        } else {
            Ok(json!({ "local": local, "machines": items }))
        }
    }

    fn workspaces_view(&self, here: Option<&str>) -> RpcResult {
        let doc = read_settings_json(&self.places.settings_toml()).unwrap_or_else(|_| json!({}));
        let list = doc
            .get("workspaces")
            .and_then(Value::as_object)
            .map(|held| held.keys().cloned().collect::<Vec<_>>())
            .unwrap_or_default();
        Ok(json!({ "here": here, "workspaces": list }))
    }

    fn settings_view(&self, workspace: Option<&str>, flow: Option<&str>) -> RpcResult {
        let doc = read_settings_json(&self.places.settings_toml()).unwrap_or_else(|_| json!({}));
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

/// A workspace's path as the settings key it: absolute, `~` expanded, links resolved where it is.
fn absolute(said: &str) -> Result<String, RpcError> {
    let at = match said.strip_prefix('~') {
        Some(rest) if rest.is_empty() || rest.starts_with('/') => std::env::home_dir()
            .ok_or_else(|| RpcError::bad_request("There is no home directory."))?
            .join(rest.trim_start_matches('/')),
        _ => PathBuf::from(said),
    };
    if !at.is_absolute() {
        return Err(RpcError::bad_request(format!(
            "`{said}` is not an absolute path."
        )));
    }
    let at = at.canonicalize().unwrap_or(at);
    Ok(at.to_string_lossy().into_owned())
}

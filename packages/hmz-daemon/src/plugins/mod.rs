//! Format-1 pure-protocol plugin discovery (`hmz.toml`), installation, and NDJSON process supervision
//! (`REQ-DAEMON-016`, `INV-DAEMON-007`, `INV-ENVDRV-001`, `INV-HRNDRV-001`).

use std::collections::BTreeMap;
use std::env;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Stdio;

use regex::Regex;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::process::Command;

use crate::places::{Places, ensure_private_dir};
use crate::rpc::{RpcError, RpcResult};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ExecSpec {
    pub command: Vec<String>,
    #[serde(rename = "exec-command", default)]
    pub exec_command: Option<Vec<String>>,
    #[serde(default)]
    pub setup: Option<Vec<String>>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PluginManifest {
    pub format: String,
    #[serde(rename = "type")]
    pub kind: String,
    pub id: String,
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub description: String,
    #[serde(default)]
    pub url: Option<String>,
    pub exec: ExecSpec,
    #[serde(default)]
    pub driver: Value,
    #[serde(default)]
    pub entries: Value,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DiscoveredPlugin {
    pub manifest: PluginManifest,
    pub origin: String,
    pub root: PathBuf,
}

/// Strictly validate a `format = "1"` `hmz.toml` file WITHOUT spawning any executable (`INV-ENVDRV-001`, `INV-HRNDRV-001`).
pub fn load_manifest(dir: &Path, expected_kind: &str) -> Result<PluginManifest, RpcError> {
    let path = dir.join("hmz.toml");
    let raw = fs::read_to_string(&path).map_err(|_| {
        RpcError::bad_request(format!(
            "No readable `hmz.toml` found in `{}`.",
            dir.display()
        ))
    })?;
    let tv: toml::Value = raw
        .parse()
        .map_err(|e| RpcError::bad_request(format!("Invalid TOML in {}: {e}", path.display())))?;

    let fmt = tv.get("format").and_then(toml::Value::as_str).unwrap_or("");
    if fmt != "1" {
        return Err(RpcError::bad_request(format!(
            "Unsupported hmz.toml format `{fmt}` (format = \"1\" pure-protocol executable required)."
        )));
    }
    let kind = tv.get("type").and_then(toml::Value::as_str).unwrap_or("");
    if kind != expected_kind {
        return Err(RpcError::bad_request(format!(
            "Expected hmz.toml type `{expected_kind}`, got `{kind}`."
        )));
    }
    let id = tv.get("id").and_then(toml::Value::as_str).unwrap_or("");
    let id_re = if expected_kind == "flow" {
        Regex::new(r"^[a-z][a-z0-9_-]*$").unwrap()
    } else {
        Regex::new(r"^[a-z][a-z0-9-]*$").unwrap()
    };
    if !id_re.is_match(id) {
        return Err(RpcError::bad_request(format!(
            "Invalid plugin id `{id}` in {}.",
            path.display()
        )));
    }
    let Some(exec_tbl) = tv.get("exec").and_then(toml::Value::as_table) else {
        return Err(RpcError::bad_request(
            "Missing required `[exec]` table with `command` in format-1 hmz.toml.",
        ));
    };
    let Some(cmd_arr) = exec_tbl.get("command").and_then(toml::Value::as_array) else {
        return Err(RpcError::bad_request(
            "Missing required `[exec].command` array in format-1 hmz.toml.",
        ));
    };
    let command: Vec<String> = cmd_arr
        .iter()
        .filter_map(|v| v.as_str().map(ToOwned::to_owned))
        .filter(|s| !s.is_empty())
        .collect();
    if command.is_empty() {
        return Err(RpcError::bad_request(
            "`[exec].command` must contain at least one non-empty string.",
        ));
    }

    let exec_command = exec_tbl
        .get("exec-command")
        .and_then(toml::Value::as_array)
        .map(|arr| {
            arr.iter()
                .filter_map(|v| v.as_str().map(ToOwned::to_owned))
                .collect::<Vec<_>>()
        });
    let setup = exec_tbl
        .get("setup")
        .and_then(toml::Value::as_array)
        .map(|arr| {
            arr.iter()
                .filter_map(|v| v.as_str().map(ToOwned::to_owned))
                .collect::<Vec<_>>()
        });

    let name = tv
        .get("name")
        .and_then(toml::Value::as_str)
        .unwrap_or(id)
        .to_owned();
    let description = tv
        .get("description")
        .and_then(toml::Value::as_str)
        .unwrap_or("")
        .to_owned();
    let url = tv
        .get("url")
        .and_then(toml::Value::as_str)
        .map(ToOwned::to_owned);
    let driver = tv
        .get("driver")
        .cloned()
        .map(crate::store::settings::toml_to_json)
        .unwrap_or_else(|| json!({}));
    let entries = tv
        .get("entries")
        .cloned()
        .map(crate::store::settings::toml_to_json)
        .unwrap_or_else(|| json!({}));

    Ok(PluginManifest {
        format: fmt.to_owned(),
        kind: kind.to_owned(),
        id: id.to_owned(),
        name,
        description,
        url,
        exec: ExecSpec {
            command,
            exec_command,
            setup,
        },
        driver,
        entries,
    })
}

/// Discover plugins in precedence order (`user` > `flowverse` > `builtin`), reading manifests ONLY.
pub fn discover_plugins(
    places: &Places,
    expected_kind: &str,
    sub_dir_name: &str,
    builtin_roots: &[PathBuf],
) -> BTreeMap<String, DiscoveredPlugin> {
    let mut found: BTreeMap<String, DiscoveredPlugin> = BTreeMap::new();

    // 1. User-installed
    let user_dir = places.data.join(sub_dir_name);
    scan_dir_into(&user_dir, expected_kind, "user", &mut found);

    // 2. Installed flowverses
    let fv_root = places.flowverses_dir();
    if fv_root.is_dir() {
        for entry in fs::read_dir(&fv_root).into_iter().flatten().flatten() {
            let sub = entry.path().join(sub_dir_name);
            scan_dir_into(&sub, expected_kind, "flowverse", &mut found);
        }
    }

    // 3. Built-in manifests shipped alongside binary / workspace
    for broot in builtin_roots {
        scan_dir_into(broot, expected_kind, "builtin", &mut found);
    }

    found
}

fn scan_dir_into(
    dir: &Path,
    expected_kind: &str,
    origin: &str,
    out: &mut BTreeMap<String, DiscoveredPlugin>,
) {
    if !dir.is_dir() {
        return;
    }
    for entry in fs::read_dir(dir).into_iter().flatten().flatten() {
        let p = entry.path();
        if p.is_dir()
            && p.join("hmz.toml").is_file()
            && let Ok(manifest) = load_manifest(&p, expected_kind)
        {
            out.entry(manifest.id.clone()).or_insert(DiscoveredPlugin {
                manifest,
                origin: origin.to_owned(),
                root: p,
            });
        }
    }
}

/// Locate built-in manifest directories relative to executable or repository root.
pub fn builtin_manifest_roots(crate_dir: &str) -> Vec<PathBuf> {
    let mut roots = Vec::new();
    if let Ok(exe) = env::current_exe()
        && let Some(bin_dir) = exe.parent()
    {
        roots.push(bin_dir.join(crate_dir).join("manifests"));
        if let Some(target_dir) = bin_dir.parent()
            && let Some(repo_root) = target_dir.parent()
        {
            roots.push(repo_root.join("packages").join(crate_dir).join("manifests"));
        }
    }
    if let Ok(cwd) = env::current_dir() {
        roots.push(cwd.join("packages").join(crate_dir).join("manifests"));
    }
    roots
}

/// Install a `format = "1"` plugin directory by copying it (rejecting symlinks & format-0).
pub fn install_plugin(
    places: &Places,
    source: &str,
    expected_kind: &str,
    sub_dir_name: &str,
) -> Result<PluginManifest, RpcError> {
    let src = PathBuf::from(source);
    if !src.is_dir() {
        return Err(RpcError::bad_request(format!(
            "Plugin source `{source}` is not an accessible directory."
        )));
    }
    let manifest = load_manifest(&src, expected_kind)?;
    let dest = places.data.join(sub_dir_name).join(&manifest.id);
    if dest.canonicalize().ok() == src.canonicalize().ok() && dest.exists() {
        return Ok(manifest);
    }
    // Copied whole beside it first, so a source that is refused halfway leaves the one there.
    let staged = dest.with_file_name(format!(".{}.{}", manifest.id, uuid::Uuid::new_v4()));
    let placed = copy_dir_no_symlinks(&src, &staged).and_then(|()| {
        if dest.exists() {
            fs::remove_dir_all(&dest).map_err(|e| RpcError::internal(e.to_string()))?;
        }
        fs::rename(&staged, &dest).map_err(|e| RpcError::internal(e.to_string()))
    });
    if placed.is_err() {
        let _ = fs::remove_dir_all(&staged);
    }
    placed.map(|()| manifest)
}

fn copy_dir_no_symlinks(src: &Path, dst: &Path) -> Result<(), RpcError> {
    ensure_private_dir(dst).map_err(|e| RpcError::internal(e.to_string()))?;
    for entry in fs::read_dir(src).map_err(|e| RpcError::internal(e.to_string()))? {
        let entry = entry.map_err(|e| RpcError::internal(e.to_string()))?;
        let meta = entry
            .file_type()
            .map_err(|e| RpcError::internal(e.to_string()))?;
        if meta.is_symlink() {
            return Err(RpcError::bad_request(format!(
                "Refusing symbolic link `{}` during plugin install.",
                entry.path().display()
            )));
        }
        let target = dst.join(entry.file_name());
        if meta.is_dir() {
            copy_dir_no_symlinks(&entry.path(), &target)?;
        } else if meta.is_file() {
            fs::copy(entry.path(), target).map_err(|e| RpcError::internal(e.to_string()))?;
        }
    }
    Ok(())
}

/// Resolve `[exec].command` executable (checking relative to plugin root, sibling of `hmz-daemon`, then PATH).
pub fn resolve_command(plugin: &DiscoveredPlugin) -> (PathBuf, Vec<String>) {
    let prog = &plugin.manifest.exec.command[0];
    let args = plugin.manifest.exec.command[1..].to_vec();
    let rel = plugin.root.join(prog);
    if rel.is_file() {
        return (rel, args);
    }
    if let Ok(exe) = env::current_exe()
        && let Some(dir) = exe.parent()
    {
        let sibling = dir.join(prog);
        if sibling.is_file() {
            return (sibling, args);
        }
    }
    (PathBuf::from(prog), args)
}

/// Spawn a standalone `format = "1"` stdio JSON-RPC 2.0 plugin process and invoke one method cleanly.
pub async fn invoke_stdio_plugin(
    plugin: &DiscoveredPlugin,
    method: &str,
    params: Value,
) -> RpcResult {
    let (prog, args) = resolve_command(plugin);
    let mut child = Command::new(&prog)
        .args(&args)
        .current_dir(&plugin.root)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .kill_on_drop(true)
        .spawn()
        .map_err(|e| {
            RpcError::new(
                502,
                format!(
                    "Failed to spawn format-1 plugin `{}` ({}): {e}",
                    plugin.manifest.id,
                    prog.display()
                ),
            )
        })?;

    let mut stdin = child
        .stdin
        .take()
        .ok_or_else(|| RpcError::new(502, "Plugin stdin unavailable."))?;
    let stdout = child
        .stdout
        .take()
        .ok_or_else(|| RpcError::new(502, "Plugin stdout unavailable."))?;
    let mut reader = BufReader::new(stdout);

    let req = json!({
        "jsonrpc": "2.0",
        "id": 1,
        "method": method,
        "params": params,
    });
    stdin
        .write_all(req.to_string().as_bytes())
        .await
        .map_err(|e| RpcError::new(502, e.to_string()))?;
    stdin
        .write_all(b"\n")
        .await
        .map_err(|e| RpcError::new(502, e.to_string()))?;
    stdin
        .flush()
        .await
        .map_err(|e| RpcError::new(502, e.to_string()))?;
    drop(stdin);

    let mut line = String::new();
    loop {
        line.clear();
        let n = reader
            .read_line(&mut line)
            .await
            .map_err(|e| RpcError::new(502, e.to_string()))?;
        if n == 0 {
            let _ = child.kill().await;
            return Err(RpcError::new(
                502,
                format!(
                    "Plugin `{}` exited without answering `{method}`.",
                    plugin.manifest.id
                ),
            ));
        }
        let msg: Value = serde_json::from_str(&line).map_err(|e| {
            RpcError::new(
                502,
                format!("Plugin `{}` emitted invalid JSON: {e}", plugin.manifest.id),
            )
        })?;
        if msg.get("id").and_then(Value::as_u64) == Some(1) {
            let _ = child.kill().await;
            if let Some(err) = msg.get("error") {
                return Err(RpcError::new(
                    err.get("code").and_then(Value::as_i64).unwrap_or(502),
                    err.get("message")
                        .and_then(Value::as_str)
                        .unwrap_or("Plugin error"),
                ));
            }
            return Ok(msg.get("result").cloned().unwrap_or(json!({})));
        }
    }
}

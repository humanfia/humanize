//! Desk & GitDesk (`env.*` 24 methods and `hosts.env.*` 5 methods) over workspace/environment roots.

use std::collections::HashMap;
use std::fs;
use std::path::{Component, Path, PathBuf};
use std::process::Command;
use std::sync::Mutex;
use std::time::UNIX_EPOCH;

use base64::{Engine, engine::general_purpose::STANDARD as B64};
use regex::Regex;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

use crate::rpc::{RpcError, RpcResult};

#[derive(Default)]
pub struct DeskState {
    terminals: Mutex<HashMap<String, TermSession>>,
}

struct TermSession {
    env: String,
    cols: u16,
    rows: u16,
    cwd: PathBuf,
    output_buf: Vec<u8>,
}

impl DeskState {
    pub fn resolve_safe_path(root: &Path, rel: &str) -> Result<PathBuf, RpcError> {
        let candidate = if rel.is_empty() || rel == "." {
            root.to_path_buf()
        } else {
            let p = Path::new(rel);
            let mut joined = root.to_path_buf();
            for comp in p.components() {
                match comp {
                    Component::Normal(c) => joined.push(c),
                    Component::CurDir => {}
                    Component::ParentDir | Component::RootDir | Component::Prefix(_) => {
                        return Err(RpcError::bad_request(format!(
                            "Path `{rel}` escapes environment root."
                        )));
                    }
                }
            }
            joined
        };
        Ok(candidate)
    }

    pub fn entry_json(path: &Path, rel: &str) -> Result<Value, RpcError> {
        let meta = fs::symlink_metadata(path)
            .map_err(|_| RpcError::not_found(format!("No such path `{rel}`.")))?;
        let kind = if meta.file_type().is_symlink() {
            "symlink"
        } else if meta.is_dir() {
            "dir"
        } else {
            "file"
        };
        let mtime = meta
            .modified()
            .ok()
            .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
            .map(|d| d.as_secs_f64())
            .unwrap_or(0.0);
        let name = path
            .file_name()
            .map(|n| n.to_string_lossy().to_string())
            .unwrap_or_else(|| ".".to_owned());
        let mut obj = json!({
            "path": rel,
            "name": name,
            "kind": kind,
            "size": meta.len(),
            "mtime": mtime,
        });
        if kind == "symlink"
            && let Ok(t) = fs::read_link(path)
        {
            obj["target"] = json!(t.to_string_lossy());
        }
        Ok(obj)
    }

    pub fn env_list(&self, root: &Path, rel: &str) -> RpcResult {
        let target = Self::resolve_safe_path(root, rel)?;
        let rd = fs::read_dir(&target)
            .map_err(|_| RpcError::not_found(format!("Directory `{rel}` not found.")))?;
        let mut entries = Vec::new();
        for entry in rd.flatten() {
            let child = entry.path();
            let child_rel = child
                .strip_prefix(root)
                .map(|p| p.to_string_lossy().to_string())
                .unwrap_or_default();
            if let Ok(v) = Self::entry_json(&child, &child_rel) {
                entries.push(v);
            }
        }
        entries.sort_by(|a, b| a["name"].as_str().cmp(&b["name"].as_str()));
        Ok(json!({ "entries": entries }))
    }

    pub fn env_stat(&self, root: &Path, rel: &str) -> RpcResult {
        let target = Self::resolve_safe_path(root, rel)?;
        Self::entry_json(&target, rel)
    }

    pub fn env_read(
        &self,
        root: &Path,
        rel: &str,
        offset: usize,
        length: Option<usize>,
    ) -> RpcResult {
        let target = Self::resolve_safe_path(root, rel)?;
        let bytes = fs::read(&target)
            .map_err(|_| RpcError::not_found(format!("File `{rel}` not found.")))?;
        let etag = hex::encode(Sha256::digest(&bytes));
        let start = offset.min(bytes.len());
        let end = length
            .map(|l| start.saturating_add(l).min(bytes.len()))
            .unwrap_or(bytes.len());
        let slice = &bytes[start..end];
        Ok(json!({
            "data": B64.encode(slice),
            "text": String::from_utf8_lossy(slice),
            "size": bytes.len(),
            "eof": end >= bytes.len(),
            "etag": etag,
        }))
    }

    pub fn env_find(&self, root: &Path, limit: usize) -> RpcResult {
        let mut paths = Vec::new();
        for entry in walkdir::WalkDir::new(root)
            .max_depth(8)
            .into_iter()
            .flatten()
        {
            if entry.file_type().is_file()
                && let Ok(rel) = entry.path().strip_prefix(root)
            {
                let s = rel.to_string_lossy().to_string();
                if !s.starts_with(".git/") {
                    paths.push(s);
                    if paths.len() >= limit {
                        break;
                    }
                }
            }
        }
        Ok(json!({ "paths": paths, "truncated": paths.len() >= limit }))
    }

    pub fn env_search(
        &self,
        root: &Path,
        query: &str,
        is_regex: bool,
        case_sensitive: bool,
        limit: usize,
    ) -> RpcResult {
        let re = if is_regex {
            let pat = if case_sensitive {
                query.to_owned()
            } else {
                format!("(?i){query}")
            };
            Regex::new(&pat).map_err(|e| RpcError::bad_request(format!("Invalid regex: {e}")))?
        } else {
            let esc = regex::escape(query);
            let pat = if case_sensitive {
                esc
            } else {
                format!("(?i){esc}")
            };
            Regex::new(&pat).unwrap()
        };

        let mut matches = Vec::new();
        for entry in walkdir::WalkDir::new(root)
            .max_depth(8)
            .into_iter()
            .flatten()
        {
            if !entry.file_type().is_file() {
                continue;
            }
            let Ok(rel) = entry.path().strip_prefix(root) else {
                continue;
            };
            let rel_s = rel.to_string_lossy().to_string();
            if rel_s.starts_with(".git/") {
                continue;
            }
            let Ok(text) = fs::read_to_string(entry.path()) else {
                continue;
            };
            for (idx, line) in text.lines().enumerate() {
                if re.is_match(line) {
                    matches.push(json!({
                        "path": rel_s,
                        "line": idx + 1,
                        "text": line,
                    }));
                    if matches.len() >= limit {
                        return Ok(json!({ "matches": matches, "truncated": true }));
                    }
                }
            }
        }
        Ok(json!({ "matches": matches, "truncated": false }))
    }

    pub fn env_write(
        &self,
        root: &Path,
        rel: &str,
        data_b64: &str,
        if_match: Option<&str>,
    ) -> RpcResult {
        let target = Self::resolve_safe_path(root, rel)?;
        if let Some(expected) = if_match
            && target.is_file()
        {
            let existing = fs::read(&target).unwrap_or_default();
            let actual = hex::encode(Sha256::digest(&existing));
            if actual != expected {
                return Err(RpcError::conflict(
                    "File changed on disk (if_match mismatch).",
                ));
            }
        }
        let bytes = B64
            .decode(data_b64)
            .unwrap_or_else(|_| data_b64.as_bytes().to_vec());
        if let Some(parent) = target.parent() {
            fs::create_dir_all(parent).map_err(|e| RpcError::internal(e.to_string()))?;
        }
        fs::write(&target, &bytes).map_err(|e| RpcError::internal(e.to_string()))?;
        let etag = hex::encode(Sha256::digest(&bytes));
        Ok(json!({ "written": bytes.len(), "etag": etag }))
    }

    pub fn env_mkdir(&self, root: &Path, rel: &str) -> RpcResult {
        let target = Self::resolve_safe_path(root, rel)?;
        fs::create_dir_all(&target).map_err(|e| RpcError::internal(e.to_string()))?;
        Ok(json!({ "ok": true }))
    }

    pub fn env_rename(&self, root: &Path, rel: &str, to: &str) -> RpcResult {
        let src = Self::resolve_safe_path(root, rel)?;
        let dst = Self::resolve_safe_path(root, to)?;
        fs::rename(&src, &dst).map_err(|e| RpcError::internal(e.to_string()))?;
        Ok(json!({ "ok": true }))
    }

    pub fn env_remove(&self, root: &Path, rel: &str) -> RpcResult {
        let target = Self::resolve_safe_path(root, rel)?;
        if target.is_dir() {
            fs::remove_dir_all(&target).map_err(|e| RpcError::internal(e.to_string()))?;
        } else if target.exists() {
            fs::remove_file(&target).map_err(|e| RpcError::internal(e.to_string()))?;
        } else {
            return Err(RpcError::not_found(format!("No such path `{rel}`.")));
        }
        Ok(json!({ "ok": true }))
    }

    pub fn term_open(
        &self,
        env_id: &str,
        cwd: &Path,
        cols: u16,
        rows: u16,
        term_opt: Option<&str>,
    ) -> RpcResult {
        let id = term_opt
            .map(ToOwned::to_owned)
            .unwrap_or_else(|| format!("term-{}", &uuid::Uuid::new_v4().to_string()[..8]));
        let mut guard = self.terminals.lock().unwrap();
        guard.insert(
            id.clone(),
            TermSession {
                env: env_id.to_owned(),
                cols,
                rows,
                cwd: cwd.to_path_buf(),
                output_buf: Vec::new(),
            },
        );
        Ok(json!({ "term": id, "cols": cols, "rows": rows }))
    }

    pub fn term_input(&self, term: &str, data: &str) -> RpcResult {
        let mut guard = self.terminals.lock().unwrap();
        let sess = guard
            .get_mut(term)
            .ok_or_else(|| RpcError::not_found(format!("No such terminal `{term}`.")))?;
        let bytes = B64
            .decode(data)
            .unwrap_or_else(|_| data.as_bytes().to_vec());
        sess.output_buf.extend_from_slice(&bytes);
        Ok(json!({ "ok": true, "cwd": sess.cwd.to_string_lossy() }))
    }

    pub fn term_resize(&self, term: &str, cols: u16, rows: u16) -> RpcResult {
        let mut guard = self.terminals.lock().unwrap();
        let sess = guard
            .get_mut(term)
            .ok_or_else(|| RpcError::not_found(format!("No such terminal `{term}`.")))?;
        sess.cols = cols;
        sess.rows = rows;
        Ok(json!({ "ok": true }))
    }

    pub fn term_ack(&self, term: &str, bytes: usize) -> RpcResult {
        let mut guard = self.terminals.lock().unwrap();
        let sess = guard
            .get_mut(term)
            .ok_or_else(|| RpcError::not_found(format!("No such terminal `{term}`.")))?;
        let drain = bytes.min(sess.output_buf.len());
        sess.output_buf.drain(..drain);
        Ok(json!({ "ok": true }))
    }

    pub fn term_close(&self, term: &str) -> RpcResult {
        let mut guard = self.terminals.lock().unwrap();
        guard.remove(term);
        Ok(json!({ "ok": true }))
    }

    pub fn term_list(&self, env_id: &str) -> RpcResult {
        let guard = self.terminals.lock().unwrap();
        let terms: Vec<Value> = guard
            .iter()
            .filter(|(_, s)| s.env == env_id)
            .map(|(id, s)| json!({ "term": id, "cols": s.cols, "rows": s.rows }))
            .collect();
        Ok(json!({ "terms": terms }))
    }

    pub fn git_run(root: &Path, args: &[&str]) -> Result<String, RpcError> {
        let out = Command::new("git")
            .args(args)
            .current_dir(root)
            .output()
            .map_err(|e| RpcError::internal(format!("git failed: {e}")))?;
        if !out.status.success() {
            return Err(RpcError::bad_request(
                String::from_utf8_lossy(&out.stderr).trim(),
            ));
        }
        Ok(String::from_utf8_lossy(&out.stdout).to_string())
    }

    pub fn exec_argv(root: &Path, argv: &[String]) -> RpcResult {
        if argv.is_empty() {
            return Err(RpcError::bad_request("`argv` must not be empty."));
        }
        let out = Command::new(&argv[0])
            .args(&argv[1..])
            .current_dir(root)
            .output()
            .map_err(|e| RpcError::internal(format!("Command failed: {e}")))?;
        Ok(json!({
            "rc": out.status.code().unwrap_or(-1),
            "stdout": String::from_utf8_lossy(&out.stdout),
            "stderr": String::from_utf8_lossy(&out.stderr),
        }))
    }
}

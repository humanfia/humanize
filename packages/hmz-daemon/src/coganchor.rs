//! Native Rust Unix JSON-RPC 2.0 client to `coganchor controller` (`protocol/coganchor/openrpc.json`).

use std::env;
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::Duration;

use serde_json::{Value, json};
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::net::UnixStream;
use tokio::process::Command;

use crate::places::Places;
use crate::rpc::{RpcError, RpcResult};

pub const CONTROLLER_PROTOCOL: &str = "2.5.0";

pub struct CogAnchorClient {
    places: Places,
    next_id: AtomicU64,
}

impl CogAnchorClient {
    pub fn new(places: Places) -> Self {
        Self {
            places,
            next_id: AtomicU64::new(1),
        }
    }

    /// Discover the standalone `coganchor` executable (settings override -> PATH -> workspace target/).
    pub fn find_binary(settings_doc: &Value) -> Option<PathBuf> {
        if let Some(cfg_path) = settings_doc.get("coganchor").and_then(Value::as_str) {
            let p = PathBuf::from(cfg_path);
            if p.is_file() {
                return Some(p);
            }
        }
        if let Some(path_var) = env::var_os("PATH") {
            for dir in env::split_paths(&path_var) {
                let candidate = dir.join("coganchor");
                if candidate.is_file() {
                    return Some(candidate);
                }
            }
        }
        if let Ok(exe) = env::current_exe()
            && let Some(dir) = exe.parent()
        {
            let sibling = dir.join("coganchor");
            if sibling.is_file() {
                return Some(sibling);
            }
        }
        None
    }

    pub fn socket_path(&self) -> PathBuf {
        self.places.coganchor_sock()
    }

    /// Ensure `coganchor controller` is listening on `coganchor.sock` and execute one JSON-RPC call.
    pub async fn call(&self, settings_doc: &Value, method: &str, params: Value) -> RpcResult {
        let sock = self.socket_path();
        if UnixStream::connect(&sock).await.is_err() {
            self.start_controller(settings_doc, &sock).await?;
        }
        let stream = UnixStream::connect(&sock).await.map_err(|e| {
            RpcError::new(
                503,
                format!(
                    "Could not connect to coganchor controller at {}: {e}",
                    sock.display()
                ),
            )
        })?;
        let (r, mut w) = stream.into_split();
        let mut reader = BufReader::new(r);

        // Handshake
        let hello_id = self.next_id.fetch_add(1, Ordering::Relaxed);
        let hello = json!({
            "jsonrpc": "2.0",
            "id": hello_id,
            "method": "session.hello",
            "params": {
                "protocol": CONTROLLER_PROTOCOL,
                "role": "daemon"
            }
        });
        w.write_all(hello.to_string().as_bytes())
            .await
            .map_err(|e| RpcError::new(502, e.to_string()))?;
        w.write_all(b"\n")
            .await
            .map_err(|e| RpcError::new(502, e.to_string()))?;
        w.flush()
            .await
            .map_err(|e| RpcError::new(502, e.to_string()))?;

        let mut line = String::new();
        reader
            .read_line(&mut line)
            .await
            .map_err(|e| RpcError::new(502, e.to_string()))?;

        let call_id = self.next_id.fetch_add(1, Ordering::Relaxed);
        let req = json!({
            "jsonrpc": "2.0",
            "id": call_id,
            "method": method,
            "params": params
        });
        w.write_all(req.to_string().as_bytes())
            .await
            .map_err(|e| RpcError::new(502, e.to_string()))?;
        w.write_all(b"\n")
            .await
            .map_err(|e| RpcError::new(502, e.to_string()))?;
        w.flush()
            .await
            .map_err(|e| RpcError::new(502, e.to_string()))?;

        loop {
            line.clear();
            let n = reader
                .read_line(&mut line)
                .await
                .map_err(|e| RpcError::new(502, e.to_string()))?;
            if n == 0 {
                return Err(RpcError::new(
                    502,
                    "coganchor controller closed connection unexpectedly.",
                ));
            }
            let msg: Value = serde_json::from_str(&line)
                .map_err(|e| RpcError::new(502, format!("Malformed coganchor reply: {e}")))?;
            if msg.get("id").and_then(Value::as_u64) == Some(call_id) {
                if let Some(err) = msg.get("error") {
                    return Err(RpcError::new(
                        err.get("code").and_then(Value::as_i64).unwrap_or(502),
                        err.get("message")
                            .and_then(Value::as_str)
                            .unwrap_or("coganchor error"),
                    ));
                }
                return Ok(msg.get("result").cloned().unwrap_or(json!({})));
            }
        }
    }

    async fn start_controller(&self, settings_doc: &Value, sock: &Path) -> Result<(), RpcError> {
        let bin = Self::find_binary(settings_doc).ok_or_else(|| {
            RpcError::new(
                503,
                "coganchor binary not found on PATH or beside hmz-daemon.",
            )
        })?;
        let mut child = Command::new(bin)
            .args(["controller", "--socket", &sock.to_string_lossy()])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()
            .map_err(|e| {
                RpcError::new(503, format!("Failed to start coganchor controller: {e}"))
            })?;
        tokio::spawn(async move {
            let _ = child.wait().await;
        });
        for _ in 0..40 {
            if UnixStream::connect(sock).await.is_ok() {
                return Ok(());
            }
            tokio::time::sleep(Duration::from_millis(50)).await;
        }
        Err(RpcError::new(
            503,
            "Timed out waiting for coganchor controller socket.",
        ))
    }
}

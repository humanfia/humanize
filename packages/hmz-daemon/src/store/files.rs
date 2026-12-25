//! Chunked file transfer handles (`files.create`, `files.write`, `files.read`, `files.close`).

use std::collections::HashMap;
use std::fs::{self, OpenOptions};
use std::io::{Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};

use base64::Engine;
use base64::engine::general_purpose::STANDARD as B64;
use serde_json::json;
use tokio::sync::Mutex;

use crate::places::ensure_private_dir;
use crate::rpc::{RpcError, RpcResult};

#[derive(Debug, Clone)]
pub struct FileHandle {
    pub path: PathBuf,
    pub dir: PathBuf,
    pub size: u64,
}

pub struct FileStore {
    root: PathBuf,
    handles: Mutex<HashMap<String, FileHandle>>,
}

impl FileStore {
    pub fn new(cache_dir: &Path) -> Self {
        Self {
            root: cache_dir.join("files"),
            handles: Mutex::new(HashMap::new()),
        }
    }

    pub async fn create(&self, name: &str, size: u64) -> RpcResult {
        let safe_name = Path::new(name)
            .file_name()
            .and_then(|s| s.to_str())
            .filter(|s| !s.is_empty() && *s != "." && *s != "..")
            .ok_or_else(|| RpcError::bad_request("Invalid file name."))?;
        let id = uuid::Uuid::new_v4().simple().to_string();
        let dir = self.root.join(format!("hmz.{id}"));
        ensure_private_dir(&dir).map_err(|e| RpcError::internal(e.to_string()))?;
        let path = dir.join(safe_name);
        OpenOptions::new()
            .create(true)
            .write(true)
            .truncate(true)
            .open(&path)
            .map_err(|e| RpcError::internal(e.to_string()))?;
        self.handles
            .lock()
            .await
            .insert(id.clone(), FileHandle { path, dir, size });
        Ok(json!({ "handle": id }))
    }

    pub async fn write(&self, handle: &str, offset: u64, data_b64: &str) -> RpcResult {
        let fh = self
            .handles
            .lock()
            .await
            .get(handle)
            .cloned()
            .ok_or_else(|| RpcError::not_found(format!("Unknown file handle `{handle}`.")))?;
        let bytes = B64
            .decode(data_b64)
            .map_err(|_| RpcError::invalid_params("Invalid base64 in `data`."))?;
        let mut f = OpenOptions::new()
            .write(true)
            .open(&fh.path)
            .map_err(|e| RpcError::internal(e.to_string()))?;
        f.seek(SeekFrom::Start(offset))
            .map_err(|e| RpcError::internal(e.to_string()))?;
        f.write_all(&bytes)
            .map_err(|e| RpcError::internal(e.to_string()))?;
        Ok(json!({ "written": bytes.len() }))
    }

    pub async fn read(&self, handle: &str, offset: u64, length: usize) -> RpcResult {
        let fh = self
            .handles
            .lock()
            .await
            .get(handle)
            .cloned()
            .ok_or_else(|| RpcError::not_found(format!("Unknown file handle `{handle}`.")))?;
        let mut f = OpenOptions::new()
            .read(true)
            .open(&fh.path)
            .map_err(|e| RpcError::internal(e.to_string()))?;
        f.seek(SeekFrom::Start(offset))
            .map_err(|e| RpcError::internal(e.to_string()))?;
        let mut buf = vec![0u8; length.min(16 * 1024 * 1024)];
        let n = f
            .read(&mut buf)
            .map_err(|e| RpcError::internal(e.to_string()))?;
        buf.truncate(n);
        Ok(json!({ "data": B64.encode(&buf), "eof": n < length }))
    }

    pub async fn close(&self, handle: &str) -> RpcResult {
        let Some(fh) = self.handles.lock().await.remove(handle) else {
            return Err(RpcError::not_found(format!(
                "Unknown file handle `{handle}`."
            )));
        };
        let _ = fs::remove_dir_all(&fh.dir);
        Ok(json!({ "closed": true }))
    }

    pub async fn take_path(&self, handle: &str) -> Option<PathBuf> {
        self.handles
            .lock()
            .await
            .get(handle)
            .map(|h| h.path.clone())
    }
}

//! XDG and machine directory resolution, atomic file writes, and file locking.

use std::env;
use std::fs::{self, File, OpenOptions};
use std::io::Write;
use std::os::unix::fs::{MetadataExt, PermissionsExt};
use std::os::unix::io::AsRawFd;
use std::path::{Path, PathBuf};

use anyhow::{Context, Result, bail};
use sha2::{Digest, Sha256};

#[derive(Debug, Clone)]
pub struct Places {
    pub config: PathBuf,
    pub data: PathBuf,
    pub state: PathBuf,
    pub cache: PathBuf,
    pub machine: PathBuf,
}

impl Places {
    pub fn resolve() -> Self {
        let home = env::var_os("HOME")
            .map(PathBuf::from)
            .unwrap_or_else(|| PathBuf::from("/tmp"));

        let xdg = |var: &str, default_sub: &str| -> PathBuf {
            if let Some(val) = env::var_os(var) {
                let p = PathBuf::from(val);
                if p.is_absolute() {
                    return p.join("hmz");
                }
            }
            home.join(default_sub).join("hmz")
        };

        let config = xdg("XDG_CONFIG_HOME", ".config");
        let data = xdg("XDG_DATA_HOME", ".local/share");
        let state = xdg("XDG_STATE_HOME", ".local/state");
        let cache = xdg("XDG_CACHE_HOME", ".cache");
        let machine = resolve_machine_dir();

        Self {
            config,
            data,
            state,
            cache,
            machine,
        }
    }

    pub fn ensure_dirs(&self) -> Result<()> {
        for dir in [
            &self.config,
            &self.data,
            &self.state,
            &self.cache,
            &self.machine,
        ] {
            ensure_private_dir(dir)?;
        }
        ensure_private_dir(&self.machine.join("hosts"))?;
        Ok(())
    }

    pub fn daemon_sock(&self) -> PathBuf {
        self.machine.join("daemon.sock")
    }

    pub fn ingress_sock(&self) -> PathBuf {
        self.machine.join("ingress.sock")
    }

    pub fn daemon_json(&self) -> PathBuf {
        self.machine.join("daemon.json")
    }

    pub fn daemon_lock(&self) -> PathBuf {
        self.machine.join("daemon.lock")
    }

    pub fn settings_toml(&self) -> PathBuf {
        self.config.join("settings.toml")
    }

    pub fn secrets_json(&self) -> PathBuf {
        self.data.join("secrets.json")
    }

    pub fn epics_dir(&self) -> PathBuf {
        self.data.join("epics")
    }

    pub fn chats_dir(&self) -> PathBuf {
        self.data.join("chats")
    }

    pub fn ai_dir(&self) -> PathBuf {
        self.data.join("ai")
    }

    pub fn envdrivers_dir(&self) -> PathBuf {
        self.data.join("envdrivers")
    }

    pub fn harnessdrivers_dir(&self) -> PathBuf {
        self.data.join("harnessdrivers")
    }

    pub fn flows_dir(&self) -> PathBuf {
        self.data.join("flows")
    }

    pub fn flowverses_dir(&self) -> PathBuf {
        self.data.join("flowverses")
    }

    pub fn prices_json(&self) -> PathBuf {
        self.machine.join("prices.json")
    }

    pub fn releases_json(&self) -> PathBuf {
        self.machine.join("releases.json")
    }

    pub fn coganchor_sock(&self) -> PathBuf {
        self.machine.join("coganchor.sock")
    }

    pub fn host_key(workspace: &str, slot: &str) -> String {
        let mut h = Sha256::new();
        h.update(workspace.as_bytes());
        h.update(b"\0");
        h.update(slot.as_bytes());
        hex::encode(&h.finalize()[..8])
    }

    pub fn host_record(&self, workspace: &str, slot: &str) -> PathBuf {
        self.machine
            .join("hosts")
            .join(format!("{}.json", Self::host_key(workspace, slot)))
    }
}

fn resolve_machine_dir() -> PathBuf {
    let uid = nix::unistd::geteuid().as_raw();
    if let Some(val) = env::var_os("XDG_RUNTIME_DIR") {
        let p = PathBuf::from(val);
        if p.is_absolute()
            && let Ok(meta) = fs::metadata(&p)
            && meta.is_dir()
            && meta.uid() == uid
        {
            return p.join("hmz");
        }
    }
    let tmp = env::var_os("TMPDIR")
        .or_else(|| env::var_os("TEMP"))
        .or_else(|| env::var_os("TMP"))
        .map(PathBuf::from)
        .filter(|p| p.is_absolute())
        .unwrap_or_else(|| PathBuf::from("/tmp"));
    tmp.join(format!("hmz-{uid}"))
}

pub fn ensure_private_dir(dir: &Path) -> Result<()> {
    fs::create_dir_all(dir).with_context(|| format!("create dir {}", dir.display()))?;
    let _ = fs::set_permissions(dir, fs::Permissions::from_mode(0o700));
    Ok(())
}

/// Write a file atomically (temp file beside target, mode `mode`, fsync, rename).
pub fn atomic_write(path: &Path, bytes: &[u8], mode: u32) -> Result<()> {
    let parent = path
        .parent()
        .ok_or_else(|| anyhow::anyhow!("path has no parent: {}", path.display()))?;
    fs::create_dir_all(parent)?;
    let name = path.file_name().and_then(|n| n.to_str()).unwrap_or("file");
    let tmp_name = format!(".{name}.{}.hmz-tmp", uuid::Uuid::new_v4().simple());
    let tmp_path = parent.join(tmp_name);
    let mut f = OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&tmp_path)
        .with_context(|| format!("create temp {}", tmp_path.display()))?;
    fs::set_permissions(&tmp_path, fs::Permissions::from_mode(mode))?;
    f.write_all(bytes)?;
    f.sync_all()?;
    drop(f);
    fs::rename(&tmp_path, path)
        .with_context(|| format!("rename {} -> {}", tmp_path.display(), path.display()))?;
    Ok(())
}

/// Exclusive advisory `flock(2)` guard.
pub struct FileLock {
    _file: File,
}

impl FileLock {
    pub fn try_exclusive(path: &Path) -> Result<Option<Self>> {
        if let Some(parent) = path.parent() {
            ensure_private_dir(parent)?;
        }
        let file = OpenOptions::new()
            .create(true)
            .read(true)
            .write(true)
            .truncate(false)
            .open(path)?;
        let _ = fs::set_permissions(path, fs::Permissions::from_mode(0o600));
        let rc = unsafe { libc::flock(file.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) };
        if rc == 0 {
            Ok(Some(Self { _file: file }))
        } else {
            let err = std::io::Error::last_os_error();
            if err.raw_os_error() == Some(libc::EWOULDBLOCK) {
                Ok(None)
            } else {
                bail!("flock {}: {err}", path.display());
            }
        }
    }

    pub fn exclusive(path: &Path) -> Result<Self> {
        if let Some(parent) = path.parent() {
            ensure_private_dir(parent)?;
        }
        let file = OpenOptions::new()
            .create(true)
            .read(true)
            .write(true)
            .truncate(false)
            .open(path)?;
        let _ = fs::set_permissions(path, fs::Permissions::from_mode(0o600));
        let rc = unsafe { libc::flock(file.as_raw_fd(), libc::LOCK_EX) };
        if rc != 0 {
            bail!(
                "flock {}: {}",
                path.display(),
                std::io::Error::last_os_error()
            );
        }
        Ok(Self { _file: file })
    }
}

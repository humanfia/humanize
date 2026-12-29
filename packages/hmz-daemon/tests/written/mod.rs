//! Epics written by hand, as `epic-record.schema.json` states them, for a daemon to read.
#![allow(dead_code)]

use std::fs;
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::time::Duration;

use base64::Engine;
use base64::engine::general_purpose::STANDARD;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

use crate::common::{DaemonGuard, IsolatedEnv, RpcClient, double};

/// A home, and the daemon in it once it is started.
pub struct Home {
    pub env: IsolatedEnv,
    pub daemon: Option<DaemonGuard>,
}

impl Home {
    pub fn new() -> Self {
        let env = IsolatedEnv::new();
        let driver = env.data.join("hmz/harnessdrivers/logger");
        copied(&double("logging"), &driver);
        Self { env, daemon: None }
    }

    pub fn started(mut self) -> Self {
        self.starts();
        self
    }

    pub fn starts(&mut self) {
        self.daemon = Some(self.env.spawn_foreground());
    }

    pub fn client(&self) -> RpcClient {
        let mut client = RpcClient::connect(&self.env.sock());
        client
            .reader
            .get_ref()
            .set_read_timeout(Some(Duration::from_secs(60)))
            .unwrap();
        assert!(client.hello().get("result").is_some());
        client
    }

    pub fn workspace(&self) -> String {
        let at = self.env.workspace.canonicalize().unwrap();
        at.to_string_lossy().into_owned()
    }

    /// The directory the epics of a workspace are kept in.
    pub fn kept(&self, workspace: &str) -> PathBuf {
        self.env.data.join("hmz/epics").join(flat(workspace))
    }

    pub fn settings(&self, text: &str) {
        let at = self.env.settings_toml();
        fs::create_dir_all(at.parent().unwrap()).unwrap();
        fs::write(at, text).unwrap();
    }

    /// Saves an account of a harness, whose variables hold what is secret.
    pub fn account(&self, harness: &str, name: &str, env: Value) {
        let at = self.env.data.join("hmz/providers").join(harness).join(name);
        fs::create_dir_all(&at).unwrap();
        let said = json!({"cli": harness, "name": name, "env": env});
        fs::write(at.join("provider.json"), said.to_string()).unwrap();
    }

    /// An epic of this home's workspace that ended, of the flow `ralph`.
    pub fn epic(&self, name: &str) -> Written {
        self.epic_of(name, json!({}))
    }

    /// The same, its `began` saying what is given too.
    pub fn epic_of(&self, name: &str, also: Value) -> Written {
        let epic = self.begun(name, also);
        epic.says(json!({
            "event": "usage", "at": "2026-01-02T00:00:09.000Z",
            "cost": 0.25, "output_tokens": 1200, "seconds": 61.0,
        }));
        epic.says(json!({"event": "ended", "at": "2026-01-02T00:00:09.000Z", "how": "done"}));
        epic
    }

    /// One that has not ended, and says nothing of what it spent.
    pub fn begun(&self, name: &str, also: Value) -> Written {
        let mut began = json!({
            "event": "began", "at": "2026-01-02T00:00:00.000Z", "kind": "flow", "flow": "ralph",
            "task": "fix it\nand well", "workspace": self.workspace(), "resumable": false,
            "agents": [{
                "agent": "builder", "name": "NeiKos496", "backend": "logger",
                "model": "one/model", "effort": "high", "provider": "work",
            }],
            "envs": ["box=local/x"], "spelling": 2,
        });
        began
            .as_object_mut()
            .unwrap()
            .extend(also.as_object().unwrap().clone());
        let workspace = began["workspace"].as_str().unwrap().to_owned();
        let at = self.kept(&workspace).join(name);
        fs::create_dir_all(&at).unwrap();
        let epic = Written { at };
        epic.says(began);
        epic
    }
}

/// One epic's directory.
pub struct Written {
    pub at: PathBuf,
}

impl Written {
    pub fn says(&self, line: Value) {
        self.says_in("epic.jsonl", line);
    }

    pub fn says_in(&self, record: &str, line: Value) {
        let mut said = fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(self.at.join(record))
            .unwrap();
        writeln!(said, "{line}").unwrap();
    }

    pub fn holds(&self, name: &str, bytes: impl AsRef<[u8]>) {
        let at = self.at.join(name);
        fs::create_dir_all(at.parent().unwrap()).unwrap();
        fs::write(at, bytes).unwrap();
    }

    /// A session of the epic's, with what its harness logged of it.
    pub fn session(&self, ident: &str, log: &str) {
        self.says(json!({
            "event": "opened", "at": "2026-01-02T00:00:01.000Z", "agent": "NeiKos496",
            "backend": "logger", "provider": "work", "session": ident,
            "name": format!("NeiKos496-logger@work-{ident}"), "where": "sessions/logger",
        }));
        self.holds(&format!("sessions/logger/projects/p/{ident}.jsonl"), log);
    }

    /// Registers a file of the epic's, its bytes kept, and answers its digest.
    pub fn artifact(&self, name: &str, bytes: &[u8]) -> String {
        let digest = hex::encode(Sha256::digest(bytes));
        self.holds(&format!("artifacts/{digest}"), bytes);
        self.says(json!({
            "event": "artifact", "at": "2026-01-02T00:00:02.000Z",
            "name": name, "size": bytes.len(), "digest": digest,
        }));
        digest
    }

    pub fn record(&self) -> Vec<Value> {
        lines(&self.at.join("epic.jsonl"))
    }
}

pub fn lines(at: &Path) -> Vec<Value> {
    let said = fs::read_to_string(at).unwrap();
    said.lines()
        .map(|one| serde_json::from_str(one).unwrap())
        .collect()
}

/// A workspace's name among the epics.
pub fn flat(workspace: &str) -> String {
    let plain = |one: char| {
        if one.is_ascii_alphanumeric() {
            one
        } else {
            '-'
        }
    };
    workspace.chars().map(plain).collect()
}

fn copied(from: &Path, to: &Path) {
    fs::create_dir_all(to).unwrap();
    for one in fs::read_dir(from).unwrap().flatten() {
        if one.file_type().unwrap().is_file() {
            fs::copy(one.path(), to.join(one.file_name())).unwrap();
        }
    }
}

/// Every byte of what a read handle carries, asked for in pieces of `piece`.
pub fn carried(client: &mut RpcClient, handle: &str, piece: usize) -> Vec<u8> {
    let mut held = Vec::new();
    loop {
        let asked = json!({"handle": handle, "offset": held.len(), "length": piece});
        let said = client.does("files.read", asked);
        held.extend(STANDARD.decode(said["data"].as_str().unwrap()).unwrap());
        if said["eof"] == true {
            return held;
        }
    }
}

/// Sends a file, whole, and answers its handle.
pub fn sent(client: &mut RpcClient, name: &str, bytes: &[u8]) -> String {
    let made = client.does("files.create", json!({"name": name, "size": bytes.len()}));
    let handle = made["handle"].as_str().unwrap().to_owned();
    for (at, some) in bytes.chunks(1 << 20).enumerate() {
        let asked = json!({"handle": handle, "offset": at << 20, "data": STANDARD.encode(some)});
        client.does("files.write", asked);
    }
    handle
}

/// The bundle of an epic: its manifest, and each file in it by its name.
pub fn bundled(client: &mut RpcClient, name: &str, artifacts: bool) -> (Value, Vec<u8>) {
    let said = client.does("runs.bundle", json!({"name": name, "artifacts": artifacts}));
    assert_eq!(said["filename"], format!("{name}.hmzepic"));
    let bytes = carried(client, said["handle"].as_str().unwrap(), 1 << 20);
    assert_eq!(said["size"], bytes.len());
    (said["manifest"].clone(), bytes)
}

/// What an archive holds, by name.
pub fn unpacked(bytes: &[u8]) -> Vec<(String, Vec<u8>)> {
    let mut archive = tar::Archive::new(flate2::read::GzDecoder::new(bytes));
    let read = |one: std::io::Result<tar::Entry<'_, _>>| {
        let mut one = one.unwrap();
        let name = one.path().unwrap().to_string_lossy().into_owned();
        let mut held = Vec::new();
        one.read_to_end(&mut held).unwrap();
        (name, held)
    };
    archive.entries().unwrap().map(read).collect()
}

/// One member of an archive made by hand.
pub enum Member<'a> {
    File(&'a str, &'a [u8]),
    Link(&'a str, &'a str),
    /// One whose header says it is so long, and which holds nothing.
    Says(&'a str, u64),
}

/// A gzipped tar of what is given, each name written as it is.
pub fn archive(members: &[Member<'_>]) -> Vec<u8> {
    let gzip = flate2::write::GzEncoder::new(Vec::new(), flate2::Compression::fast());
    let mut writing = tar::Builder::new(gzip);
    for one in members {
        let mut header = tar::Header::new_ustar();
        let (name, bytes) = match one {
            Member::File(name, bytes) => (name, *bytes),
            Member::Says(name, _) => (name, &b""[..]),
            Member::Link(name, to) => {
                header.set_entry_type(tar::EntryType::Symlink);
                header.set_link_name(to).unwrap();
                (name, &b""[..])
            }
        };
        header.set_size(match one {
            Member::Says(_, size) => *size,
            _ => bytes.len() as u64,
        });
        header.set_mode(0o644);
        // Past what the crate would refuse to write: that is what is being tried.
        header.as_old_mut().name[..name.len()].copy_from_slice(name.as_bytes());
        header.set_cksum();
        writing.append(&header, bytes).unwrap();
    }
    writing.into_inner().unwrap().finish().unwrap()
}

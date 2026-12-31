//! A machine held open: its files, its commands and its connections.

use std::collections::{BTreeMap, HashMap};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, Weak};

use base64::Engine;
use base64::engine::general_purpose::STANDARD;
use serde_json::{Value, json};

use super::running::{Of, Running};
use super::tunnel::Tunnel;
use super::{CHUNK, carried, failure};
use crate::seam::Failure;
use crate::seam::env::{Entry, EntryKind};
use crate::seam::reach::ControllerSession;
use crate::session::lock;

/// What one path is, a link not followed.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Stat {
    pub kind: EntryKind,
    pub mode: u32,
    pub size: u64,
    pub mtime_ns: i64,
    /// Where a link points.
    pub target: Option<String>,
}

impl Stat {
    fn of(said: &Value) -> Option<Self> {
        Some(Self {
            kind: match said["kind"].as_str()? {
                "file" => EntryKind::File,
                "dir" => EntryKind::Dir,
                "link" => EntryKind::Link,
                _ => EntryKind::Other,
            },
            mode: said["mode"].as_u64()?.try_into().ok()?,
            size: said["size"].as_u64()?,
            mtime_ns: said["mtime_ns"].as_i64()?,
            target: said["target"].as_str().map(str::to_owned),
        })
    }

    pub fn entry(self, name: String) -> Entry {
        Entry {
            name,
            kind: self.kind,
            size: self.size,
            mtime: self.mtime_ns as f64 / 1e9,
            target: self.target,
        }
    }
}

/// A command to run.
#[derive(Debug, Clone, Default)]
pub struct Start {
    pub argv: Vec<String>,
    /// Absolute, as the exports name it.
    pub cwd: String,
    /// On top of the environment there.
    pub env: BTreeMap<String, String>,
    /// Runs it on a terminal of its own, of this many rows and columns.
    pub tty: Option<(u16, u16)>,
    /// A `TargetFence`, drawn on the paths there ([`super::fence::Fence`]).
    pub fence: Option<Value>,
    /// What puts the fence up: `landlock`, `bwrap`, or anything else for either.
    pub sandbox: Option<String>,
}

impl Start {
    pub fn new<S: Into<String>>(argv: impl IntoIterator<Item = S>, cwd: &str) -> Self {
        Self {
            argv: argv.into_iter().map(Into::into).collect(),
            cwd: cwd.to_owned(),
            ..Self::default()
        }
    }
}

/// A machine held open, with the directories of it that are exported. Closed by being dropped,
/// with every command and connection of it.
pub struct Anchor {
    session: Arc<dyn ControllerSession>,
    id: String,
    /// Which machine it is, and the user there, whatever way led to it.
    pub machine: (String, u32),
    closed: AtomicBool,
    /// Who writes each path now: the machine keeps one unfinished write of a path.
    writing: Mutex<HashMap<String, Weak<tokio::sync::Mutex<()>>>>,
}

fn exported(exports: &[(&str, &str)]) -> Value {
    let one = |(named, real): &(&str, &str)| json!({ "virtual": named, "real": real });
    exports.iter().map(one).collect()
}

/// What a machine says of itself, and of a fence held there where one is given: the answer of
/// `targets.check`. Nothing of it is left open.
pub async fn check(
    session: &Arc<dyn ControllerSession>,
    target: &str,
    exports: &[(&str, &str)],
    token: Option<&str>,
    fence: Option<Value>,
) -> Result<Value, Failure> {
    let mut params = json!({ "target": target, "exports": exported(exports) });
    given(&mut params, "token", token.map(Value::from));
    given(&mut params, "fence", fence);
    session.call("targets.check", params).await
}

pub(super) fn given(params: &mut Value, name: &str, value: Option<Value>) {
    if let Some(value) = value {
        params[name] = value;
    }
}

impl Anchor {
    /// Opens a machine by its target's spelling, each export a name for a real directory of it.
    /// The token is what a `tcp://` target asks for.
    pub async fn open(
        session: &Arc<dyn ControllerSession>,
        target: &str,
        exports: &[(&str, &str)],
        token: Option<&str>,
    ) -> Result<Self, Failure> {
        const METHOD: &str = "anchors.open";
        let session = session.clone();
        let mut params = json!({ "target": target, "exports": exported(exports) });
        given(&mut params, "token", token.map(Value::from));
        carried(async move {
            let said = session.call(METHOD, params).await?;
            let machine = said["machine_id"].as_str().map(str::to_owned);
            let uid = said["uid"].as_u64().and_then(|one| one.try_into().ok());
            let (Some(id), Some(machine)) = (said["anchor"].as_str(), machine.zip(uid)) else {
                return Err(failure::unreadable(METHOD));
            };
            Ok(Self {
                id: id.to_owned(),
                session,
                machine,
                closed: AtomicBool::new(false),
                writing: Mutex::default(),
            })
        })
        .await
    }

    /// Its handle.
    pub fn id(&self) -> &str {
        &self.id
    }

    /// The call that closes it, where it was not made before.
    fn closes(&self) -> Option<impl Future<Output = ()> + Send + 'static> {
        let closed = self.closed.swap(true, Ordering::AcqRel);
        let (session, params) = (self.session.clone(), json!({ "anchor": self.id }));
        (!closed).then_some(async move {
            // One it cannot be said to has let go of it already.
            let _ = session.call("anchors.close", params).await;
        })
    }

    /// Lets go of the machine, and ends what still runs there of this, whether or not whoever
    /// asked still waits. Again, it does nothing.
    pub async fn close(&self) {
        if let Some(closes) = self.closes() {
            let _ = tokio::spawn(closes).await;
        }
    }

    async fn asks(&self, method: &str, mut params: Value) -> Result<Value, Failure> {
        if self.closed.load(Ordering::Acquire) {
            return Err(failure::lost(format!("The anchor {} was closed.", self.id)));
        }
        params["anchor"] = self.id.as_str().into();
        self.session.call(method, params).await
    }

    async fn does(&self, method: &str, params: Value) -> Result<(), Failure> {
        self.asks(method, params).await.map(|_| ())
    }

    pub async fn stat(&self, path: &str) -> Result<Stat, Failure> {
        const METHOD: &str = "fs.stat";
        let said = self.asks(METHOD, json!({ "path": path })).await?;
        Stat::of(&said).ok_or_else(|| failure::unreadable(METHOD))
    }

    /// What a directory holds, by name, in its own order.
    pub async fn list(&self, path: &str) -> Result<Vec<(String, Stat)>, Failure> {
        const METHOD: &str = "fs.listdir";
        let said = self.asks(METHOD, json!({ "path": path })).await?;
        let one = |one: &Value| Some((one["name"].as_str()?.to_owned(), Stat::of(one)?));
        let entries = said["entries"].as_array();
        let entries = entries.and_then(|all| all.iter().map(one).collect());
        entries.ok_or_else(|| failure::unreadable(METHOD))
    }

    /// Some of a file, at most [`CHUNK`] bytes, and whether they reach its end.
    pub async fn read_some(
        &self,
        path: &str,
        offset: u64,
        length: usize,
    ) -> Result<(Vec<u8>, bool), Failure> {
        const METHOD: &str = "fs.read";
        let length = length.min(CHUNK);
        let params = json!({ "path": path, "offset": offset, "length": length });
        let said = self.asks(METHOD, params).await?;
        let data = said["data"].as_str().map(|said| STANDARD.decode(said));
        match (data, said["eof"].as_bool()) {
            (Some(Ok(data)), Some(eof)) => Ok((data, eof)),
            _ => Err(failure::unreadable(METHOD)),
        }
    }

    /// The whole of a file.
    pub async fn read(&self, path: &str) -> Result<Vec<u8>, Failure> {
        let mut whole = Vec::new();
        loop {
            let (some, eof) = self.read_some(path, whole.len() as u64, CHUNK).await?;
            whole.extend_from_slice(&some);
            if eof || some.is_empty() {
                return Ok(whole);
            }
        }
    }

    fn writes(&self, path: &str) -> Arc<tokio::sync::Mutex<()>> {
        let mut writing = lock(&self.writing);
        writing.retain(|_, one| one.strong_count() > 0);
        if let Some(turn) = writing.get(path).and_then(Weak::upgrade) {
            return turn;
        }
        let turn = Arc::new(tokio::sync::Mutex::new(()));
        writing.insert(path.to_owned(), Arc::downgrade(&turn));
        turn
    }

    /// Writes a file whole: the path holds what it did or all of this, and nothing between. A
    /// link is followed, the directories above are made, and a file there keeps its mode where
    /// none is given.
    pub async fn write(&self, path: &str, data: &[u8], mode: Option<u32>) -> Result<(), Failure> {
        let turn = self.writes(path);
        let _writing = turn.lock().await;
        let mut at = 0;
        loop {
            let some = &data[at..data.len().min(at + CHUNK)];
            let last = at + some.len() == data.len();
            let mut params = json!({
                "path": path, "data": STANDARD.encode(some), "offset": at, "eof": last,
            });
            given(&mut params, "mode", mode.map(Value::from));
            self.does("fs.write", params).await?;
            at += some.len();
            if last {
                return Ok(());
            }
        }
    }

    /// Makes a directory; with `parents`, those above it too, and one already there is no
    /// failure.
    pub async fn mkdir(&self, path: &str, parents: bool) -> Result<(), Failure> {
        let params = json!({ "path": path, "parents": parents });
        self.does("fs.mkdir", params).await
    }

    /// Removes an empty directory.
    pub async fn rmdir(&self, path: &str) -> Result<(), Failure> {
        self.does("fs.rmdir", json!({ "path": path })).await
    }

    /// Removes a file or a link.
    pub async fn unlink(&self, path: &str) -> Result<(), Failure> {
        self.does("fs.unlink", json!({ "path": path })).await
    }

    /// Moves a path, over what is at the other only where `replace`.
    pub async fn rename(&self, from: &str, to: &str, replace: bool) -> Result<(), Failure> {
        let params = json!({ "src": from, "dst": to, "replace": replace });
        self.does("fs.rename", params).await
    }

    /// Makes a link at a path that reads `target`.
    pub async fn symlink(&self, path: &str, target: &str) -> Result<(), Failure> {
        let params = json!({ "path": path, "target": target });
        self.does("fs.symlink", params).await
    }

    pub async fn chmod(&self, path: &str, mode: u32) -> Result<(), Failure> {
        let params = json!({ "path": path, "mode": mode });
        self.does("fs.chmod", params).await
    }

    /// Runs a command, and answers once it runs. One the machine cannot start is refused with
    /// its `errno`.
    pub async fn start(&self, start: Start) -> Result<Running, Failure> {
        let mut params = json!({
            "argv": start.argv, "cwd": start.cwd, "env": start.env, "tty": start.tty.is_some(),
        });
        given(&mut params, "winsize", start.tty.map(|one| json!(one)));
        given(&mut params, "fence", start.fence);
        given(&mut params, "sandbox", start.sandbox.map(Value::from));
        self.starts("exec.start", params, |session, said| {
            Running::started(session, Of::Exec, false, &said)
        })
        .await
    }

    /// Connects to a TCP port from the machine.
    pub async fn tunnel(&self, host: &str, port: u16) -> Result<Tunnel, Failure> {
        let params = json!({ "host": host, "port": port });
        self.starts("tunnel.open", params, Tunnel::opened).await
    }

    async fn starts<T: Send + 'static>(
        &self,
        method: &'static str,
        mut params: Value,
        makes: impl FnOnce(Arc<dyn ControllerSession>, Value) -> Result<T, Failure> + Send + 'static,
    ) -> Result<T, Failure> {
        if self.closed.load(Ordering::Acquire) {
            return Err(failure::lost(format!("The anchor {} was closed.", self.id)));
        }
        params["anchor"] = self.id.as_str().into();
        let session = self.session.clone();
        carried(async move {
            let said = session.call(method, params).await?;
            makes(session, said)
        })
        .await
    }
}

impl Drop for Anchor {
    fn drop(&mut self) {
        let runtime = tokio::runtime::Handle::try_current();
        if let (Ok(runtime), Some(closes)) = (runtime, self.closes()) {
            runtime.spawn(closes);
        }
    }
}

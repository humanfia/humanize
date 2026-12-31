//! The real controller in a home of its own, and one written by a test.

use std::fs::{self, File, OpenOptions};
use std::os::fd::AsRawFd;
use std::os::unix::fs::{DirBuilderExt, PermissionsExt};
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::{Duration, Instant};

use hmz_daemon::coganchor::{CogAnchorClient, Kind};
use hmz_daemon::hosts::running;
use hmz_daemon::places::Places;
use hmz_daemon::seam::reach::ControllerSession;
use serde_json::{Value, json};
use tempfile::TempDir;
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader, Lines};
use tokio::net::unix::{OwnedReadHalf, OwnedWriteHalf};
use tokio::net::{UnixListener, UnixStream};

use crate::common::pythons;
use crate::processes;

/// How long anything here may take before it is a hang.
pub const PATIENCE: Duration = Duration::from_secs(60);

/// Directories of a test's own, and the client that looks in them.
pub struct Home {
    pub root: TempDir,
    pub places: Places,
}

impl Home {
    pub fn new() -> Self {
        Self::within(&std::env::temp_dir())
    }

    /// One in a directory of its own in this one.
    pub fn within(under: &Path) -> Self {
        let mut root = tempfile::Builder::new();
        let root = root.prefix("hmz-c").tempdir_in(under).unwrap();
        let at = |name: &str| root.path().join(name).join("hmz");
        let places = Places {
            config: at("config"),
            data: at("data"),
            state: at("state"),
            cache: at("cache"),
            machine: at("run"),
        };
        // The machine's directory is only ever made in one that is there.
        fs::DirBuilder::new()
            .mode(0o700)
            .create(root.path().join("run"))
            .unwrap();
        places.ensure_dirs().unwrap();
        fs::create_dir_all(&places.config).unwrap();
        Self { root, places }
    }

    /// One whose settings name the built program, run with this home for its own and none of
    /// the test's environment.
    pub fn real() -> Self {
        let home = Self::new();
        let program = home.isolated(home.root.path(), "coganchor", &built());
        home.sets(&format!("coganchor = {:?}\n", program));
        home
    }

    pub fn sets(&self, settings: &str) {
        fs::write(self.places.settings_toml(), settings).unwrap();
    }

    /// A script that runs a program, or whatever follows it, under a home of its own.
    fn isolated(&self, home: &Path, name: &str, program: &str) -> PathBuf {
        let at = |name: &str| home.join(name).display().to_string();
        let dirs = [
            ("HOME", home.display().to_string()),
            ("TMPDIR", home.display().to_string()),
            ("XDG_CONFIG_HOME", at("config")),
            ("XDG_DATA_HOME", at("data")),
            ("XDG_STATE_HOME", at("state")),
            ("XDG_CACHE_HOME", at("cache")),
            ("XDG_RUNTIME_DIR", at("run")),
        ];
        let dirs: Vec<_> = dirs
            .iter()
            .map(|(name, at)| format!("{name}='{at}'"))
            .collect();
        self.script(
            name,
            &format!(
                "exec env -i PATH=/usr/bin:/bin {} {program} \"$@\"",
                dirs.join(" ")
            ),
        )
    }

    pub fn script(&self, name: &str, does: &str) -> PathBuf {
        let at = self.root.path().join(name);
        pythons::script(&at, does);
        at
    }

    /// A machine reached by a command: this one, under another home. Its command, and that home.
    pub fn far(&self, name: &str) -> (PathBuf, PathBuf) {
        let home = self.root.path().join(format!("far-{name}"));
        fs::create_dir_all(home.join("run")).unwrap();
        fs::set_permissions(home.join("run"), fs::Permissions::from_mode(0o700)).unwrap();
        (self.isolated(&home, name, ""), home)
    }

    pub fn client(&self) -> CogAnchorClient {
        CogAnchorClient::of(self.places.clone(), Kind::Worker)
    }

    pub fn session(&self) -> Arc<dyn ControllerSession> {
        self.client().shared()
    }

    pub fn dir(&self, name: &str) -> String {
        let at = self.root.path().join(name);
        fs::create_dir_all(&at).unwrap();
        at.canonicalize().unwrap().to_str().unwrap().to_owned()
    }

    pub fn record(&self) -> PathBuf {
        self.places.machine.join("coganchor.json")
    }

    /// The controller running now.
    pub fn pid(&self) -> Option<i32> {
        running(&self.record()).then(|| pid(&self.record()))?
    }
}

/// The program built beside the daemon.
pub fn built() -> String {
    let beside = Path::new(env!("CARGO_BIN_EXE_hmz-daemon")).with_file_name("coganchor");
    assert!(
        beside.is_file(),
        "{} is not there: `cargo build -p coganchor` builds it",
        beside.display()
    );
    beside.to_str().unwrap().to_owned()
}

fn pid(record: &Path) -> Option<i32> {
    let said: Value = serde_json::from_slice(&fs::read(record).ok()?).ok()?;
    said["pid"].as_i64()?.try_into().ok().filter(|pid| *pid > 1)
}

/// Every record of a process that a controller started in this home, or was.
fn records(under: &Path, all: &mut Vec<PathBuf>) {
    for one in fs::read_dir(under).into_iter().flatten().flatten() {
        let (at, kind) = (one.path(), one.file_type().unwrap());
        if kind.is_dir() {
            records(&at, all);
        } else if at.extension().is_some_and(|kind| kind == "json") && running(&at) {
            all.push(at);
        }
    }
}

/// Ends what this home's controllers left running: each holds the lock of its record, so its
/// number is its own.
impl Drop for Home {
    fn drop(&mut self) {
        let until = Instant::now() + Duration::from_secs(10);
        loop {
            let mut left = Vec::new();
            records(self.root.path(), &mut left);
            if left.is_empty() || Instant::now() > until {
                break;
            }
            for pid in left.iter().filter_map(|one| pid(one)) {
                // SAFETY: a plain system call.
                unsafe { libc::kill(pid, libc::SIGTERM) };
            }
            std::thread::sleep(Duration::from_millis(50));
        }
        // One that had written no record yet would outlive its home, and make the directory every
        // Humanize without one shares.
        processes::ends_those_of(&self.root.path().to_string_lossy());
    }
}

/// A controller a test writes: it holds the record, and takes the connections of its client.
pub struct Scripted {
    pub home: Home,
    listener: UnixListener,
    _held: File,
}

impl Scripted {
    pub fn new() -> Self {
        let home = Home::new();
        let lock = home.places.machine.join("coganchor.json.lock");
        let mut opening = OpenOptions::new();
        let held = opening
            .write(true)
            .create(true)
            .truncate(true)
            .open(lock)
            .unwrap();
        // SAFETY: the descriptor is this file's.
        assert_eq!(unsafe { libc::flock(held.as_raw_fd(), libc::LOCK_EX) }, 0);
        Self {
            listener: UnixListener::bind(home.places.coganchor_sock()).unwrap(),
            home,
            _held: held,
        }
    }

    pub async fn takes(&self) -> Wire {
        let taken = tokio::time::timeout(PATIENCE, self.listener.accept());
        Wire::over(taken.await.unwrap().unwrap().0)
    }

    /// Takes a connection and answers its hello.
    pub async fn greets(&self) -> Wire {
        let mut wire = self.takes().await;
        let hello = wire.next().await.unwrap();
        assert_eq!(hello["method"], "session.hello");
        wire.answers(
            &hello,
            json!({ "version": "coganchor 1", "protocol": "2.7.0", "pid": 7 }),
        )
        .await;
        wire
    }
}

/// The controller's end of one connection.
pub struct Wire {
    lines: Lines<BufReader<OwnedReadHalf>>,
    to: OwnedWriteHalf,
}

impl Wire {
    fn over(stream: UnixStream) -> Self {
        let (from, to) = stream.into_split();
        Self {
            lines: BufReader::new(from).lines(),
            to,
        }
    }

    /// The next message, or None once the client has gone.
    pub async fn next(&mut self) -> Option<Value> {
        let line = tokio::time::timeout(PATIENCE, self.lines.next_line()).await;
        let line = line.expect("nothing was said in time").ok()??;
        Some(serde_json::from_str(&line).unwrap())
    }

    pub async fn says(&mut self, message: Value) {
        let _ = self.to.write_all(format!("{message}\n").as_bytes()).await;
    }

    pub async fn answers(&mut self, call: &Value, result: Value) {
        self.says(json!({ "jsonrpc": "2.0", "id": call["id"], "result": result }))
            .await;
    }

    pub async fn refuses(&mut self, call: &Value, error: Value) {
        self.says(json!({ "jsonrpc": "2.0", "id": call["id"], "error": error }))
            .await;
    }

    pub async fn tells(&mut self, method: &str, params: Value) {
        self.says(json!({ "jsonrpc": "2.0", "method": method, "params": params }))
            .await;
    }

    pub async fn asks(&mut self, id: i64, method: &str, params: Value) -> Value {
        self.says(json!({ "jsonrpc": "2.0", "id": id, "method": method, "params": params }))
            .await;
        self.next().await.unwrap()
    }
}

//! Shared black-box harness: an isolated home, the real binary, and an NDJSON client.
#![allow(dead_code)]

pub mod contract;
pub mod drivers;
pub mod flows;
pub mod partial;
pub mod played;
pub mod processes;
pub mod pythons;

use std::collections::VecDeque;
use std::io::{BufRead, BufReader, ErrorKind, Read, Write};
use std::os::unix::fs::{DirBuilderExt, MetadataExt};
use std::os::unix::net::UnixStream;
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, ExitStatus, Stdio};
use std::sync::OnceLock;
use std::time::{Duration, Instant};

use serde_json::{Value, json};
use tempfile::TempDir;

/// What git reads in a new home: Humanize's own flowverse, which a daemon fetches as it starts, is
/// nowhere.
const NO_GITHUB: &str = "[url \"file:///nowhere/\"]\n\tinsteadOf = https://github.com/\n";

/// The settings of a new home, which ask nobody for prices or releases.
const ASKS_NOBODY: &str = "prices = \"\"\nreleases = \"\"\n";

/// The daemon as it was built, whose drivers of Humanize's own are those of this repository.
pub fn built() -> &'static str {
    env!("CARGO_BIN_EXE_hmz-daemon")
}

/// The same daemon, with the programs built beside it, in a checkout that has no driver of
/// Humanize's own: what a test finds is what it installed, and no agent of theirs is asked anything.
pub fn daemon_bin() -> &'static str {
    static AT: OnceLock<String> = OnceLock::new();
    AT.get_or_init(|| {
        let checkout = Path::new(env!("CARGO_TARGET_TMPDIR")).join("checkout");
        let bin = checkout.join("target/debug");
        std::fs::create_dir_all(&bin).unwrap();
        pythons::keeps(&checkout);
        for name in ["hmz-daemon", "hmz-connector", "coganchor"] {
            let (from, at) = (Path::new(built()).with_file_name(name), bin.join(name));
            let is_one = |at: &Path| at.metadata().ok().map(|one| (one.dev(), one.ino()));
            if is_one(&from) == is_one(&at) {
                continue;
            }
            // By one rename, for the tests that run beside this one.
            let new = bin.join(format!(".{name}.{}", std::process::id()));
            match std::fs::hard_link(&from, &new) {
                Ok(()) => std::fs::rename(&new, &at).unwrap(),
                // It was not built.
                Err(_) => {
                    let _ = std::fs::remove_file(&at);
                }
            }
        }
        bin.join("hmz-daemon").to_str().unwrap().to_owned()
    })
}

pub struct IsolatedEnv {
    pub tmp: TempDir,
    pub config: PathBuf,
    pub data: PathBuf,
    pub state: PathBuf,
    cache: PathBuf,
    runtime: PathBuf,
    pub workspace: PathBuf,
}

impl IsolatedEnv {
    pub fn new() -> Self {
        Self::within(&std::env::temp_dir())
    }

    /// One whose places are all in a directory of its own in this one.
    pub fn within(under: &Path) -> Self {
        let tmp = TempDir::new_in(under).unwrap();
        let root = tmp.path();
        let config = root.join("config");
        let data = root.join("data");
        let state = root.join("state");
        let cache = root.join("cache");
        let runtime = root.join("runtime");
        let workspace = root.join("workspace");
        for d in [&config, &data, &state, &cache, &runtime, &workspace] {
            std::fs::create_dir_all(d).unwrap();
        }
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            std::fs::set_permissions(&runtime, std::fs::Permissions::from_mode(0o700)).unwrap();
        }
        // No test asks PyPI or OpenLLMPrices; see `learned` for one that writes settings of its own.
        std::fs::create_dir(config.join("hmz")).unwrap();
        let settings = config.join("hmz/settings.toml");
        std::fs::write(settings, ASKS_NOBODY).unwrap();
        std::fs::create_dir(config.join("git")).unwrap();
        std::fs::write(config.join("git/config"), NO_GITHUB).unwrap();
        Self {
            tmp,
            config,
            data,
            state,
            cache,
            runtime,
            workspace,
        }
    }

    pub fn cmd(&self) -> Command {
        let mut c = Command::new(daemon_bin());
        // SAFETY: one async-signal-safe call between the fork and the exec. A shell has what it
        // starts in the background ignore interrupts, which a daemon that inherits that goes on
        // doing.
        unsafe {
            c.pre_exec(|| {
                libc::signal(libc::SIGINT, libc::SIG_DFL);
                Ok(())
            });
        }
        c.env("XDG_CONFIG_HOME", &self.config)
            .env("XDG_DATA_HOME", &self.data)
            .env("XDG_STATE_HOME", &self.state)
            .env("XDG_CACHE_HOME", &self.cache)
            .env("XDG_RUNTIME_DIR", &self.runtime)
            .env("HOME", self.tmp.path())
            .env("TMPDIR", self.tmp.path())
            .env("SHELL", double("login-shell"));
        c
    }

    pub fn runtime(&self) -> &Path {
        &self.runtime
    }

    pub fn sock(&self) -> PathBuf {
        self.runtime.join("hmz").join("daemon.sock")
    }

    pub fn ingress_sock(&self) -> PathBuf {
        self.runtime.join("hmz").join("ingress.sock")
    }

    pub fn daemon_json(&self) -> PathBuf {
        self.runtime.join("hmz").join("daemon.json")
    }

    pub fn settings_toml(&self) -> PathBuf {
        self.config.join("hmz").join("settings.toml")
    }

    /// Has what the settings name no source of be learned already, in a machine directory as the
    /// daemon makes it.
    fn learned(&self) {
        let machine = self.runtime.join("hmz");
        let made = std::fs::DirBuilder::new().mode(0o700).create(&machine);
        assert!(made.is_ok() || machine.is_dir());
        let settings = std::fs::read_to_string(self.settings_toml()).unwrap_or_default();
        for (name, kept) in [("releases", r#"{"latest": "0.0.0"}"#), ("prices", "{}")] {
            let at = machine.join(format!("{name}.json"));
            if (settings == ASKS_NOBODY || !settings.contains(name)) && !at.exists() {
                std::fs::write(at, kept).unwrap();
            }
        }
    }

    /// Installs the env driver double under an id, in place of one of Humanize's own.
    pub fn env_driver(&self, id: &str) -> PathBuf {
        let at = self.data.join("hmz/envdrivers").join(id);
        std::fs::create_dir_all(&at).unwrap();
        std::fs::copy(
            double("envdriver").join("env_driver.py"),
            at.join("env_driver.py"),
        )
        .unwrap();
        let manifest = std::fs::read_to_string(double("envdriver").join("hmz.toml")).unwrap();
        let manifest = manifest.replace("id = \"double\"", &format!("id = \"{id}\""));
        std::fs::write(at.join("hmz.toml"), manifest).unwrap();
        at
    }

    /// Whether the daemon that `daemon.json` names, and no other, listens.
    pub fn is_up(&self) -> bool {
        let record = std::fs::read(self.daemon_json()).unwrap_or_default();
        let record: Value = serde_json::from_slice(&record).unwrap_or_default();
        record["pid"].is_u64() && record["pid"] == json!(listener(&self.sock()))
    }

    pub fn spawn_foreground(&self) -> DaemonGuard {
        self.spawns(self.cmd())
    }

    /// Starts the daemon as [`IsolatedEnv::cmd`] would, but for what a test sets on it.
    pub fn spawns(&self, command: Command) -> DaemonGuard {
        self.spawn_logging(command, Stdio::piped())
    }

    /// As [`Self::spawns`], with its log going where it is said.
    pub fn spawn_logging(&self, mut command: Command, log: Stdio) -> DaemonGuard {
        self.learned();
        let child = command
            .arg("run")
            .stdout(Stdio::piped())
            .stderr(log)
            .spawn()
            .unwrap();
        let mut daemon = DaemonGuard(child);
        // However long the machine takes, where the daemon has not ended: only one that hangs is
        // given up.
        let deadline = Instant::now() + Duration::from_secs(60);
        while !daemon.listens(&self.sock()) {
            let ended = daemon.0.try_wait().unwrap();
            if ended.is_some() || Instant::now() > deadline {
                daemon.kill();
                let mut why = String::new();
                let _ = daemon.0.stderr.take().unwrap().read_to_string(&mut why);
                let at = self.sock();
                panic!("hmz-daemon did not bind {}: {ended:?}, {why}", at.display());
            }
            std::thread::sleep(Duration::from_millis(25));
        }
        daemon
    }
}

impl Drop for IsolatedEnv {
    fn drop(&mut self) {
        // A runner outlives its daemon, for a next one that this home never has.
        let hosts = std::fs::read_dir(self.runtime.join("hmz/hosts"));
        for one in hosts.into_iter().flatten().flatten() {
            let said = std::fs::read(one.path()).unwrap_or_default();
            let said: Value = serde_json::from_slice(&said).unwrap_or_default();
            let (pid, recorded) = (said["pid"].as_i64(), said["started"].as_f64());
            if let (Some(pid), Some(recorded)) = (pid, recorded) {
                ends_recorded(pid as i32, recorded);
            }
        }
        // So do the anchors, which stay ten minutes for whoever asks next. One that is just starting
        // as its home goes has neither a runtime directory nor a temporary one any more: it makes
        // the `/tmp/hmz-<uid>` of the machine, which has every fence on it refused.
        processes::ends_those_of(&self.tmp.path().to_string_lossy());
    }
}

/// Ends the process that wrote its pid down at a time, in epoch seconds, and its group. One of that
/// pid that began later is another's, whom the pid was given to since.
fn ends_recorded(pid: i32, recorded: f64) {
    use hmz_daemon::trace::processes::{Machine, Table};
    let mut there = Machine::default();
    let is_of_then = there.one(pid).and_then(|one| there.about(&one));
    // A system says when one began to the second.
    if pid > 1 && is_of_then.is_some_and(|one| !one.ended && one.began <= recorded + 1.0) {
        let pid = nix::unistd::Pid::from_raw(pid);
        let _ = nix::sys::signal::killpg(pid, nix::sys::signal::Signal::SIGKILL);
    }
}

pub struct DaemonGuard(pub Child);

impl DaemonGuard {
    /// Whether this daemon, and no other, listens at a socket. One killed may leave a listener
    /// behind for a moment, where a connection is taken and answered by nobody.
    pub fn listens(&self, at: &Path) -> bool {
        listener(at) == Some(self.0.id())
    }

    /// Waits until it listens at a socket, however long the machine takes: only one that ended,
    /// or that hangs, is given up.
    pub fn comes_up(&mut self, at: &Path) {
        let deadline = Instant::now() + Duration::from_secs(60);
        while !self.listens(at) {
            let ended = self.0.try_wait().unwrap();
            let at = at.display();
            assert!(ended.is_none(), "hmz-daemon did not bind {at}: {ended:?}");
            assert!(Instant::now() < deadline, "hmz-daemon did not bind {at}");
            std::thread::sleep(Duration::from_millis(10));
        }
    }

    pub fn kill(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }

    /// Waits for it to end by itself, for a minute at most: then it is killed, and the test fails
    /// with what the daemon was doing.
    pub fn ends(&mut self) -> ExitStatus {
        let until = Instant::now() + Duration::from_secs(60);
        loop {
            if let Some(status) = self.0.try_wait().unwrap() {
                return status;
            }
            if Instant::now() > until {
                break;
            }
            std::thread::sleep(Duration::from_millis(10));
        }
        let doing = doing(self.0.id());
        self.kill();
        let mut said = String::new();
        if let Some(mut from) = self.0.stderr.take() {
            let _ = from.read_to_string(&mut said);
        }
        panic!("hmz-daemon did not end.\n{doing}\nIt said: {said}");
    }
}

/// What the system says a process does: where each of its threads is.
#[cfg(target_os = "macos")]
fn doing(pid: u32) -> String {
    let mut asks = Command::new("/usr/bin/sample");
    let asks = asks.args([&pid.to_string(), "1", "-file", "/dev/stdout"]);
    asks.output().map_or_else(
        |why| why.to_string(),
        |said| String::from_utf8_lossy(&said.stdout).into_owned(),
    )
}

/// What the system says a process does: the signals it heeds, and what each thread waits in.
#[cfg(target_os = "linux")]
fn doing(pid: u32) -> String {
    let at = PathBuf::from(format!("/proc/{pid}"));
    let status = std::fs::read_to_string(at.join("status")).unwrap_or_default();
    let status = status.lines().filter(|one| {
        ["State", "Sig", "ShdPnd"]
            .iter()
            .any(|name| one.starts_with(name))
    });
    let mut all: Vec<String> = status.map(ToOwned::to_owned).collect();
    let tasks = std::fs::read_dir(at.join("task"));
    for task in tasks.into_iter().flatten().flatten() {
        let read = |name: &str| std::fs::read_to_string(task.path().join(name));
        let (name, waits) = (read("comm"), read("wchan"));
        all.push(format!(
            "{}: {}",
            name.unwrap_or_default().trim(),
            waits.unwrap_or_default()
        ));
    }
    all.join("\n")
}

impl Drop for DaemonGuard {
    fn drop(&mut self) {
        self.kill();
    }
}

/// Which process listens at a socket, if any does.
pub fn listener(at: &Path) -> Option<u32> {
    use nix::sys::socket::{getsockopt, sockopt};
    let reached = UnixStream::connect(at).ok()?;
    #[cfg(target_os = "linux")]
    let pid = getsockopt(&reached, sockopt::PeerCredentials).ok()?.pid();
    #[cfg(target_os = "macos")]
    let pid = getsockopt(&reached, sockopt::LocalPeerPid).ok()?;
    pid.try_into().ok()
}

/// Where the doubles of this directory's neighbour `doubles` are.
pub fn double(name: &str) -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("tests/doubles")
        .join(name)
}

/// How long nothing is told before nothing is taken to come.
const QUIET: Duration = Duration::from_secs(5);
/// How long a call may take to be answered on a machine with much else to do.
const ANSWERED: Duration = Duration::from_secs(60);

/// Sets how long a read waits, at most. A Mac refuses that of a connection whose other end has closed,
/// where no read waits for anything.
pub fn limits(stream: &UnixStream, within: Option<Duration>) {
    if let Err(why) = stream.set_read_timeout(within) {
        let is_closed = cfg!(target_os = "macos") && why.kind() == ErrorKind::InvalidInput;
        assert!(is_closed, "{why}");
    }
}

pub struct RpcClient {
    pub reader: BufReader<UnixStream>,
    writer: UnixStream,
    /// How long a call may take to be answered.
    pub patience: Duration,
    next_id: u64,
    /// Every notification heard, in order, not taken by [`RpcClient::next`] yet.
    told: VecDeque<Value>,
}

impl RpcClient {
    pub fn connect(path: &Path) -> Self {
        let stream = UnixStream::connect(path).unwrap();
        limits(&stream, Some(QUIET));
        let writer = stream.try_clone().unwrap();
        Self {
            reader: BufReader::new(stream),
            writer,
            patience: ANSWERED,
            next_id: 1,
            told: VecDeque::new(),
        }
    }

    pub fn send_raw(&mut self, line: &str) {
        self.writer.write_all(line.as_bytes()).unwrap();
        self.writer.write_all(b"\n").unwrap();
        self.writer.flush().unwrap();
    }

    /// Sends a line on a connection the daemon may be closing already, which is no failure.
    pub fn send_unless_closed(&mut self, line: &str) {
        let sent = self.writer.write_all(format!("{line}\n").as_bytes());
        let gone = [ErrorKind::BrokenPipe, ErrorKind::ConnectionReset];
        if let Err(why) = sent {
            assert!(gone.contains(&why.kind()), "{why}");
        }
    }

    /// Whether the daemon closed this with nothing more written. Closing with something still
    /// unread resets it.
    pub fn is_closed_unanswered(&mut self) -> bool {
        let mut line = String::new();
        let closed = match self.reader.read_line(&mut line) {
            Ok(read) => read == 0,
            Err(why) => why.kind() == ErrorKind::ConnectionReset,
        };
        closed && line.is_empty()
    }

    pub fn read_json(&mut self) -> Value {
        serde_json::from_str(&self.read_text()).unwrap()
    }

    /// The next message as it is written, which there is to be one of: it is waited for as an answer
    /// is, unless the test has set a limit of its own.
    pub fn read_text(&mut self) -> String {
        let limit = self.waits();
        let mut line = String::new();
        let n = self.reader.read_line(&mut line).unwrap();
        limits(&self.writer, limit);
        assert!(n > 0, "unexpected EOF from daemon");
        line
    }

    /// Has what is read next be waited for as an answer is, unless the test has set a limit of its
    /// own, and gives the limit there was.
    fn waits(&mut self) -> Option<Duration> {
        let limit = self.writer.read_timeout().unwrap();
        if limit == Some(QUIET) {
            limits(&self.writer, Some(ANSWERED));
        }
        limit
    }

    pub fn call(&mut self, method: &str, params: Value) -> Value {
        let id = self.next_id;
        self.next_id += 1;
        let req = json!({
            "jsonrpc": "2.0",
            "id": id,
            "method": method,
            "params": params,
        });
        self.send_raw(&req.to_string());
        limits(&self.writer, Some(self.patience));
        loop {
            let msg = self.read_json();
            if msg.get("id").and_then(Value::as_u64) == Some(id) {
                limits(&self.writer, Some(QUIET));
                contract::answered(method, &msg);
                return msg;
            }
            if msg.get("method").is_some() {
                contract::told(&msg);
                self.told.push_back(msg);
            }
        }
    }

    /// The next notification, which there is to be one of: it is waited for as an answer is, and is
    /// None where none comes.
    pub fn next(&mut self) -> Option<Value> {
        let limit = self.waits();
        let said = self.next_soon();
        limits(&self.writer, limit);
        said
    }

    /// The next notification, or None where nothing is told for a while.
    pub fn next_soon(&mut self) -> Option<Value> {
        if let Some(told) = self.told.pop_front() {
            return Some(told);
        }
        let mut line = String::new();
        let read = self.reader.read_line(&mut line).unwrap_or(0);
        (read > 0).then(|| {
            let said = serde_json::from_str(&line).unwrap();
            contract::told(&said);
            said
        })
    }

    /// The result of a call that is not refused.
    pub fn does(&mut self, method: &str, params: Value) -> Value {
        let said = self.call(method, params);
        assert!(said.get("result").is_some(), "{method}: {said}");
        said["result"].clone()
    }

    /// Attaches, for one that may meet a host nobody is on any more as it goes: that one refuses
    /// it, and it is asked again as a client does, a few times and for no other refusal.
    pub fn attaches(&mut self, at: &Value) -> Value {
        for _ in 0..4 {
            let said = self.call("epic.attach", at.clone());
            let why = &said["error"];
            if (&why["code"], &why["message"]) != (&json!(409), &json!("this host has closed")) {
                assert!(said.get("result").is_some(), "epic.attach: {said}");
                return said["result"].clone();
            }
            std::thread::sleep(Duration::from_millis(500));
        }
        self.does("epic.attach", at.clone())
    }

    pub fn hello(&mut self) -> Value {
        self.call(
            "session.hello",
            json!({
                "protocol": "4.16.0",
                "client": { "name": "test", "kind": "cli" }
            }),
        )
    }
}

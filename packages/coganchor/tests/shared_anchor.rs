//! `coganchor attach node --cap work`: one anchor per machine and user, shared by every channel attached
//! to it, each channel with exports of its own; ending once idle; drained for another build.

use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::time::{Duration, Instant};

use serde_json::{Value, json};

#[path = "common/alone.rs"]
mod alone;
mod common;

const BIN: &str = env!("CARGO_BIN_EXE_coganchor");

/// A machine directory of a test's own: `hmz` under the `XDG_RUNTIME_DIR` it is given.
struct Machine {
    _dir: tempfile::TempDir,
    runtime: PathBuf,
}

impl Machine {
    fn new() -> Machine {
        let dir = tempfile::tempdir().unwrap();
        let runtime = std::fs::canonicalize(dir.path()).unwrap();
        Machine { _dir: dir, runtime }
    }

    fn hmz(&self) -> PathBuf {
        self.runtime.join("hmz")
    }

    fn record(&self) -> Value {
        serde_json::from_slice(&std::fs::read(self.hmz().join("work.json")).unwrap()).unwrap()
    }

    /// `attach node --cap work` run as `program`, a control channel to the shared anchor.
    fn attach(&self, program: &Path, idle: &str) -> Channel {
        let mut child = Command::new(program)
            .args(["attach", "node", "--cap", "work", "--idle", idle])
            .env("XDG_RUNTIME_DIR", &self.runtime)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit())
            .spawn()
            .unwrap();
        let stdin = child.stdin.take();
        let stdout = BufReader::new(child.stdout.take().unwrap());
        Channel {
            child,
            stdin,
            stdout,
            next: 1,
        }
    }
}

impl Drop for Machine {
    fn drop(&mut self) {
        // Whatever anchor a test leaves is stopped with it.
        if let Ok(raw) = std::fs::read(self.hmz().join("work.json"))
            && let Ok(said) = serde_json::from_slice::<Value>(&raw)
            && let Some(pid) = said["pid"].as_i64()
        {
            let _ = nix::sys::signal::kill(
                nix::unistd::Pid::from_raw(pid as i32),
                nix::sys::signal::Signal::SIGTERM,
            );
        }
    }
}

/// One control channel, through `attach node --cap work`.
struct Channel {
    child: Child,
    stdin: Option<ChildStdin>,
    stdout: BufReader<ChildStdout>,
    next: u64,
}

impl Channel {
    fn call(&mut self, method: &str, params: Value) -> Value {
        let id = self.next;
        self.next += 1;
        let line = json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params});
        let stdin = self.stdin.as_mut().unwrap();
        stdin.write_all(format!("{line}\n").as_bytes()).unwrap();
        stdin.flush().unwrap();
        loop {
            let mut said = String::new();
            assert!(self.stdout.read_line(&mut said).unwrap() > 0, "closed");
            let said: Value = serde_json::from_str(&said).unwrap();
            if said.get("id") == Some(&json!(id)) {
                return said;
            }
        }
    }

    fn ok(&mut self, method: &str, params: Value) -> Value {
        let said = self.call(method, params);
        assert!(said.get("error").is_none(), "{method}: {said}");
        said["result"].clone()
    }

    /// `node.hello` and `node.configure`, and the scope `s` serving `real` as
    /// `/w`.
    fn serving(&mut self, real: &Path) -> Value {
        let hello = self.ok(
            "node.hello",
            json!({"protocol": coganchor::node::control::PROTOCOL}),
        );
        self.ok("node.configure", json!({}));
        self.scope("s", real);
        hello
    }

    /// Opens the scope `scope` serving `real` as `/w`.
    fn scope(&mut self, scope: &str, real: &Path) -> Value {
        self.ok(
            "scope.open",
            json!({"scope": scope, "exports": [{"virtual": "/w", "real": real}]}),
        )
    }

    /// Runs `script` in `scope`, once its pid is written to `pid` in `real`, served as `/w`.
    fn runs(&mut self, scope: &str, real: &Path, script: &str) -> Value {
        let _ = std::fs::remove_file(real.join("pid"));
        let said = format!("echo $$ > pid.new; mv pid.new pid; {script}");
        self.ok(
            "exec.start",
            json!({"scope": scope, "argv": ["sh", "-c", said], "cwd": "/w", "env": {},
                "tty": false}),
        )
    }

    /// Ends the channel and waits for `attach` to go.
    fn close(mut self) {
        drop(self.stdin.take());
        let began = Instant::now();
        while self.child.try_wait().unwrap().is_none() {
            assert!(began.elapsed() < Duration::from_secs(20), "attach stayed");
            std::thread::sleep(Duration::from_millis(50));
        }
    }
}

fn alive(pid: i64) -> bool {
    nix::sys::signal::kill(nix::unistd::Pid::from_raw(pid as i32), None).is_ok()
}

fn gone_within(pid: i64, limit: Duration) -> bool {
    let began = Instant::now();
    while alive(pid) {
        if began.elapsed() > limit {
            return false;
        }
        std::thread::sleep(Duration::from_millis(50));
    }
    true
}

/// What `path` holds, once something wrote it.
fn written(path: &Path) -> String {
    let began = Instant::now();
    loop {
        if let Ok(said) = std::fs::read_to_string(path)
            && said.ends_with('\n')
        {
            return said;
        }
        assert!(began.elapsed() < Duration::from_secs(20), "{path:?}");
        std::thread::sleep(Duration::from_millis(50));
    }
}

/// The pid `Channel::runs` had written in `real`.
fn pid_in(real: &Path) -> i64 {
    written(&real.join("pid")).trim().parse().unwrap()
}

#[test]
fn channels_share_one_anchor_each_with_exports_of_its_own() {
    let machine = Machine::new();
    let (a_dir, b_dir) = (tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap());
    std::fs::write(a_dir.path().join("f"), b"a").unwrap();
    std::fs::write(b_dir.path().join("g"), b"bb").unwrap();

    let mut a = machine.attach(Path::new(BIN), "600");
    let a_hello = a.serving(a_dir.path());
    let mut b = machine.attach(Path::new(BIN), "600");
    let b_hello = b.serving(b_dir.path());
    assert_eq!(a_hello["pid"], b_hello["pid"], "one anchor");
    assert_eq!(a_hello["capability"], "work");
    let record = machine.record();
    assert_eq!(record["pid"], a_hello["pid"]);
    assert!(record["digest"].as_str().is_some_and(|d| d.len() == 16));
    assert_eq!(record["protocol"], coganchor::node::control::PROTOCOL);
    assert!(machine.hmz().join("work.sock").exists());

    assert_eq!(
        a.ok("fs.stat", json!({"scope": "s", "path": "/w/f"}))["size"],
        1
    );
    let missing = a.call("fs.stat", json!({"scope": "s", "path": "/w/g"}));
    assert_eq!(missing["error"]["code"], 409, "{missing}");
    assert_eq!(
        b.ok("fs.stat", json!({"scope": "s", "path": "/w/g"}))["size"],
        2
    );

    // Scopes of one channel are apart too: each sees its own exports, and closing one closes
    // nothing else.
    let opened = b.scope("t", a_dir.path());
    assert_eq!(opened["exports"][0]["bucket"], "e0", "{opened}");
    let again = b.call(
        "scope.open",
        json!({"scope": "t", "exports": [{"virtual": "/w", "real": a_dir.path()}]}),
    );
    assert_eq!(again["error"]["code"], 409, "{again}");
    assert_eq!(
        b.ok("fs.stat", json!({"scope": "t", "path": "/w/f"}))["size"],
        1
    );
    let exec = b.runs("t", a_dir.path(), "sleep 30");
    let theirs = pid_in(a_dir.path());
    b.runs(
        "s",
        b_dir.path(),
        "while [ ! -e go ]; do sleep 0.05; done; echo went > went; exec sleep 30",
    );
    let ours = pid_in(b_dir.path());
    b.ok("scope.close", json!({"scope": "t"}));
    assert!(gone_within(theirs, Duration::from_secs(20)));
    let closed = b.call("fs.stat", json!({"scope": "t", "path": "/w/f"}));
    assert_eq!(closed["error"]["code"], 404, "{closed}");
    let ended = b.call("exec.signal", json!({"exec": exec["exec"], "sig": 15}));
    assert_eq!(ended["error"]["code"], 404, "{ended}");
    assert_eq!(
        b.ok("fs.stat", json!({"scope": "s", "path": "/w/g"}))["size"],
        2
    );
    std::fs::write(b_dir.path().join("go"), b"").unwrap();
    written(&b_dir.path().join("went"));
    assert!(alive(ours));
    b.runs("s", b_dir.path(), "exit 0");
    pid_in(b_dir.path());

    // A channel ending ends its own work, not the anchor nor another channel.
    a.close();
    assert_eq!(
        b.ok("fs.stat", json!({"scope": "s", "path": "/w/g"}))["size"],
        2
    );
    let pid = b_hello["pid"].as_i64().unwrap();
    assert!(alive(pid));
    b.close();
    std::thread::sleep(Duration::from_millis(300));
    assert!(alive(pid), "an anchor outlives its channels until idle");
    let mut c = machine.attach(Path::new(BIN), "600");
    assert_eq!(c.serving(b_dir.path())["pid"], b_hello["pid"]);
    c.close();
}

#[test]
fn an_idle_anchor_ends() {
    let machine = Machine::new();
    let dir = tempfile::tempdir().unwrap();
    let mut a = machine.attach(Path::new(BIN), "1");
    let pid = a.serving(dir.path())["pid"].as_i64().unwrap();
    std::thread::sleep(Duration::from_millis(1500));
    assert!(alive(pid), "not idle while a channel is open");
    a.close();
    assert!(gone_within(pid, Duration::from_secs(20)), "still running");
    assert!(!machine.hmz().join("work.sock").exists());
}

#[test]
fn an_anchor_of_another_build_is_drained_and_replaced() {
    let machine = Machine::new();
    let dir = tempfile::tempdir().unwrap();
    // Another build: the same program elsewhere, which its digest tells apart.
    let shelf = tempfile::tempdir().unwrap();
    let other = shelf.path().join("coganchor");
    common::copy_executable(BIN, &other);

    let mut old = machine.attach(&other, "600");
    let old_hello = old.serving(dir.path());
    let old_record = machine.record();
    assert_eq!(old_record["pid"], old_hello["pid"]);
    let mut new = machine.attach(Path::new(BIN), "600");
    let new_hello = new.serving(dir.path());
    assert_ne!(old_hello["pid"], new_hello["pid"]);
    let new_record = machine.record();
    assert_eq!(new_record["pid"], new_hello["pid"]);
    assert_ne!(old_record["digest"], new_record["digest"]);

    // The drained one serves the channel it has to its end, and then goes.
    std::fs::write(dir.path().join("f"), b"x").unwrap();
    assert_eq!(
        old.ok("fs.stat", json!({"scope": "s", "path": "/w/f"}))["size"],
        1
    );
    let old_pid = old_hello["pid"].as_i64().unwrap();
    assert!(alive(old_pid));
    old.close();
    assert!(
        gone_within(old_pid, Duration::from_secs(20)),
        "drained one stayed"
    );
    assert_eq!(
        new.ok("fs.stat", json!({"scope": "s", "path": "/w/f"}))["size"],
        1
    );
    new.close();
}

/// `exec.output`: a command waits once what it wrote waits for the channel, and all of it comes.
#[test]
fn a_command_waits_for_a_channel_nobody_reads() {
    let machine = Machine::new();
    let dir = tempfile::tempdir().unwrap();
    let mut a = machine.attach(Path::new(BIN), "600");
    a.serving(dir.path());
    let much = 64 << 20;
    let exec = a.runs(
        "s",
        dir.path(),
        &format!(
            "while [ ! -e go ]; do sleep 0.05; done; head -c {much} /dev/zero; echo done > done"
        ),
    );
    std::fs::write(dir.path().join("go"), b"").unwrap();
    std::thread::sleep(Duration::from_secs(3));
    assert!(!dir.path().join("done").exists(), "all of it was taken");
    let mut read = 0;
    loop {
        let mut said = String::new();
        assert!(a.stdout.read_line(&mut said).unwrap() > 0, "closed");
        let said: Value = serde_json::from_str(&said).unwrap();
        assert_eq!(said["params"]["exec"], exec["exec"]);
        if said["method"] == "exec.exited" {
            assert_eq!(said["params"]["exit_code"], 0);
            break;
        }
        let data = said["params"]["data"].as_str().unwrap();
        let data = base64::Engine::decode(&base64::prelude::BASE64_STANDARD, data).unwrap();
        read += data.len();
    }
    assert_eq!(read, much);
    assert!(dir.path().join("done").exists());
    a.close();
}

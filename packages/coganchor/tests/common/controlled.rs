//! A real `coganchor controller`, driven over its Unix socket as the daemon drives it: JSON-RPC
//! 2.0, one message a line. And stand-ins for the tools it reaches other machines by
//! (`fixtures/far.py`), which run here what is sent there.
#![allow(dead_code)]

use std::collections::BTreeMap;
use std::ffi::{OsStr, OsString};
use std::io::{BufRead as _, BufReader, ErrorKind, Write as _};
use std::os::unix::fs::PermissionsExt as _;
use std::os::unix::net::UnixStream;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::OnceLock;
use std::time::{Duration, Instant};
use std::{env, fs, thread};

use base64::Engine as _;
use base64::engine::general_purpose::STANDARD;
use nix::sys::signal::{Signal, kill};
use nix::unistd::Pid;
use serde_json::{Value, json};

use crate::common::write_executable;

pub const BIN: &str = env!("CARGO_BIN_EXE_coganchor");

/// How long anything here may take before it is a hang: a debug build of `coganchor`, shipped to
/// a target, is packed first.
pub const PATIENCE: Duration = Duration::from_secs(300);

/// A directory of this user's alone, whatever the umask: a controller serves in no other.
fn private(under: &Path) -> tempfile::TempDir {
    tempfile::Builder::new()
        .permissions(fs::Permissions::from_mode(0o700))
        .tempdir_in(under)
        .unwrap()
}

/// What a controller is started in: a machine directory, a home and a temporary directory of one
/// test's own, and the variables given to it. The shared anchor and the shared cog that
/// its controllers bring up end with it.
pub struct Machine {
    kept: tempfile::TempDir,
    /// Where all of it is, no link in its path.
    pub dir: PathBuf,
    env: BTreeMap<OsString, OsString>,
}

impl Machine {
    pub fn new() -> Self {
        Self::within(&env::temp_dir())
    }

    /// One in no temporary directory: Landlock holds no fence that writes `/tmp`, as one that
    /// writes its workdir does, where a machine directory is in it.
    pub fn apart() -> Self {
        Self::within(Path::new(env!("CARGO_TARGET_TMPDIR")))
    }

    fn within(under: &Path) -> Self {
        let kept = private(under);
        let dir = fs::canonicalize(kept.path()).unwrap();
        let mut made = Self {
            kept,
            dir,
            env: BTreeMap::new(),
        };
        for (name, at) in [("XDG_RUNTIME_DIR", "r"), ("HOME", "home"), ("TMPDIR", "t")] {
            let at = made.directory(at);
            made.set(name, at);
        }
        made
    }

    /// A directory of this name here, made where it is missing.
    pub fn directory(&self, name: &str) -> PathBuf {
        let at = self.dir.join(name);
        fs::create_dir_all(&at).unwrap();
        at
    }

    /// Gives a variable to all that is started from here on.
    pub fn set(&mut self, name: &str, value: impl Into<OsString>) {
        self.env.insert(name.into(), value.into());
    }

    /// Where its shared anchor and cog listen.
    pub fn machine(&self) -> PathBuf {
        Path::new(&self.env[OsStr::new("XDG_RUNTIME_DIR")]).join("hmz")
    }

    /// The process that the record `name` of its machine directory says.
    pub fn node(&self, name: &str) -> Option<i32> {
        let said = fs::read(self.machine().join(name)).ok()?;
        let said: Value = serde_json::from_slice(&said).ok()?;
        said["pid"].as_i64().map(|pid| pid as i32)
    }

    /// All the variables a program here has, as a client gives a turn its own.
    pub fn environment(&self) -> BTreeMap<String, String> {
        let text = |one: OsString| one.into_string().unwrap();
        env::vars()
            .chain(
                self.env
                    .iter()
                    .map(|(name, value)| (text(name.clone()), text(value.clone()))),
            )
            .collect()
    }

    /// `program`, to be run with this environment and no directories of the user's.
    pub fn command(&self, program: impl AsRef<OsStr>) -> Command {
        let mut command = Command::new(program);
        for one in ["CACHE", "CONFIG", "DATA", "STATE"] {
            command.env_remove(format!("XDG_{one}_HOME"));
        }
        command.envs(&self.env);
        command
    }

    /// A controller, greeted.
    pub fn controlled(&self) -> Controlled {
        self.controlled_with(&[])
    }

    /// A controller whose `coganchor` is given `options` of the program's own, greeted.
    pub fn controlled_with(&self, options: &[&str]) -> Controlled {
        let place = private(&self.dir);
        let socket = place.path().join("c.sock");
        // A file, not a pipe: a controller goes on writing there once its starter has gone.
        let log = place.path().join("log");
        let started = self
            .command(BIN)
            .args(options)
            .args(["controller", "--socket"])
            .arg(&socket)
            .arg("--record")
            .arg(place.path().join("c.json"))
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(fs::File::create(&log).unwrap())
            .status()
            .unwrap();
        let log = fs::read_to_string(&log).unwrap();
        assert!(started.success(), "no controller: {log}");
        let writer = UnixStream::connect(&socket).unwrap();
        writer
            .set_read_timeout(Some(Duration::from_millis(100)))
            .unwrap();
        let mut made = Controlled {
            place,
            reader: BufReader::new(writer.try_clone().unwrap()),
            writer,
            partial: Vec::new(),
            next: 0,
            notes: Vec::new(),
            greeted: Value::Null,
            pid: 0,
        };
        let client = json!({"name": "tests", "kind": "cli"});
        made.greeted = made.call(
            "session.hello",
            json!({"protocol": coganchor::controller::PROTOCOL, "client": client}),
        );
        made.pid = made.greeted["pid"].as_i64().unwrap() as i32;
        made
    }
}

impl Drop for Machine {
    fn drop(&mut self) {
        for one in ["work.json", "harness.json", "flow.json"] {
            if let Some(pid) = self.node(one) {
                ends(pid);
            }
        }
    }
}

/// What a call fails with: its code, its message and its data.
#[derive(Debug)]
pub struct Refused(pub Value);

impl Refused {
    /// The OS error it carries, or 0.
    pub fn errno(&self) -> i32 {
        self.0["data"]["errno"].as_i64().unwrap_or(0) as i32
    }
}

/// A session with a controller, which ends with it.
pub struct Controlled {
    place: tempfile::TempDir,
    writer: UnixStream,
    reader: BufReader<UnixStream>,
    /// What came of a line that is not whole yet.
    partial: Vec<u8>,
    next: u64,
    /// Every notification so far, oldest first.
    notes: Vec<Value>,
    /// What `session.hello` answered.
    pub greeted: Value,
    pub pid: i32,
}

impl Controlled {
    /// The next message, by `until`.
    fn read(&mut self, until: Instant, what: &str) -> Value {
        loop {
            match self.reader.read_until(b'\n', &mut self.partial) {
                Ok(_) if self.partial.ends_with(b"\n") => {
                    let line = std::mem::take(&mut self.partial);
                    return serde_json::from_slice(&line).unwrap();
                }
                Ok(_) => panic!("the controller hung up before {what}"),
                Err(why) if why.kind() == ErrorKind::WouldBlock => {
                    assert!(Instant::now() < until, "no {what} in time");
                }
                Err(why) => panic!("{what}: {why}"),
            }
        }
    }

    /// Calls `method`; what it gives, or why it does not.
    pub fn tries(&mut self, method: &str, params: Value) -> Result<Value, Refused> {
        self.next += 1;
        let line = json!({"jsonrpc": "2.0", "id": self.next, "method": method, "params": params});
        self.writer
            .write_all(format!("{line}\n").as_bytes())
            .unwrap();
        let until = Instant::now() + PATIENCE;
        loop {
            let mut said = self.read(until, method);
            if said["id"] == self.next {
                return match said.get_mut("error") {
                    Some(why) => Err(Refused(why.take())),
                    None => Ok(said["result"].take()),
                };
            }
            assert!(said.get("method").is_some(), "{said}");
            self.notes.push(said);
        }
    }

    /// Calls `method`, which is to work.
    pub fn call(&mut self, method: &str, params: Value) -> Value {
        self.tries(method, params)
            .unwrap_or_else(|why| panic!("{method}: {}", why.0))
    }

    /// Calls `method`, which is to fail.
    pub fn refused(&mut self, method: &str, params: Value) -> Refused {
        match self.tries(method, params) {
            Err(why) => why,
            Ok(said) => panic!("{method} was not refused: {said}"),
        }
    }

    /// Waits for the notification `method` about what `started` began.
    pub fn until(&mut self, method: &str, started: &Value) -> Value {
        let until = Instant::now() + PATIENCE;
        let mut at = 0;
        loop {
            while at == self.notes.len() {
                let said = self.read(until, method);
                self.notes.push(said);
            }
            let one = &self.notes[at];
            if one["method"] == method && one["params"]["sub"] == started["sub"] {
                return one["params"].clone();
            }
            at += 1;
        }
    }

    /// Waits until the notifications `method` about what `started` began have carried what
    /// `enough` looks for, on standard output.
    pub fn until_said(
        &mut self,
        method: &str,
        started: &Value,
        enough: impl Fn(&[u8]) -> bool,
    ) -> Vec<u8> {
        let until = Instant::now() + PATIENCE;
        loop {
            let said = self.said(method, started, 1);
            if enough(&said) {
                return said;
            }
            let more = self.read(until, method);
            self.notes.push(more);
        }
    }

    /// What the notifications `method` about what `started` began have carried of `stream` so far.
    pub fn said(&self, method: &str, started: &Value, stream: u64) -> Vec<u8> {
        self.notes
            .iter()
            .filter(|one| one["method"] == method && one["params"]["sub"] == started["sub"])
            .filter(|one| one["params"]["stream"].as_u64().unwrap_or(1) == stream)
            .flat_map(|one| unpacked(&one["params"]["data"]))
            .collect()
    }

    /// Has a command of the anchor end: fed `feeding`, its exit, and what it wrote.
    pub fn ran(&mut self, asked: Value, feeding: &[u8]) -> Result<Ran, Refused> {
        let started = self.tries("exec.start", asked)?;
        self.call(
            "exec.stdin",
            json!({"exec": started["exec"], "data": packed(feeding), "eof": true}),
        );
        Ok(self.ended("exec", &started))
    }

    /// Has a turn end: fed `feeding`, its exit, and what it wrote.
    pub fn turn(&mut self, asked: Value, feeding: &[u8]) -> Result<Ran, Refused> {
        let started = self.tries("turns.start", asked)?;
        self.call(
            "turns.stdin",
            json!({"turn": started["turn"], "data": packed(feeding), "eof": true}),
        );
        Ok(self.ended("turns", &started))
    }

    /// Waits for the end of what `started` began, a command (`exec`) or a turn (`turns`).
    pub fn ended(&mut self, kind: &str, started: &Value) -> Ran {
        let exited = self.until(&format!("{kind}.exited"), started);
        let output = format!("{kind}.output");
        Ran {
            stdout: text(&self.said(&output, started, 1)),
            stderr: text(&self.said(&output, started, 2)),
            code: exited["exit_code"].as_i64(),
            signal: exited["signal"].as_i64(),
        }
    }

    /// Runs a program here (`procs.run`): its exit, and what it wrote.
    pub fn run(&mut self, asked: Value) -> Ran {
        let said = self.call("procs.run", asked);
        Ran {
            stdout: text(&unpacked(&said["stdout"])),
            stderr: text(&unpacked(&said["stderr"])),
            code: said["exit_code"].as_i64(),
            signal: said["signal"].as_i64(),
        }
    }

    /// Opens an anchor on `target`, exporting `real` as `virt`.
    pub fn anchor(&mut self, target: &str, virt: &str, real: &Path) -> Value {
        let exports = json!([{"virtual": virt, "real": real}]);
        self.call(
            "anchors.open",
            json!({"target": target, "exports": exports}),
        )["anchor"]
            .take()
    }
}

impl Drop for Controlled {
    fn drop(&mut self) {
        let _ = self.writer.shutdown(std::net::Shutdown::Both);
        if self.pid > 0 {
            ends(self.pid);
        }
    }
}

/// How a program ended, and what it wrote.
#[derive(Debug)]
pub struct Ran {
    pub stdout: String,
    pub stderr: String,
    pub code: Option<i64>,
    pub signal: Option<i64>,
}

impl Ran {
    /// What it wrote to standard output, having ended well.
    pub fn well(self) -> String {
        assert_eq!((self.code, self.signal), (Some(0), None), "{self:?}");
        self.stdout
    }
}

pub fn packed(data: &[u8]) -> String {
    STANDARD.encode(data)
}

pub fn unpacked(data: &Value) -> Vec<u8> {
    STANDARD.decode(data.as_str().unwrap()).unwrap()
}

fn text(said: &[u8]) -> String {
    String::from_utf8_lossy(said).into_owned()
}

/// Whether `pid` runs: one that has ended and nobody has waited for does not.
pub fn runs(pid: i32) -> bool {
    if let Ok(said) = fs::read_to_string(format!("/proc/{pid}/stat")) {
        let state = said.rsplit_once(") ").map(|(_, rest)| &rest[..1]);
        return state != Some("Z");
    }
    kill(Pid::from_raw(pid), None).is_ok()
}

/// Whether `held` comes to hold, soon enough.
pub fn comes(held: impl Fn() -> bool) -> bool {
    let until = Instant::now() + PATIENCE;
    while !held() {
        if Instant::now() > until {
            return false;
        }
        thread::sleep(Duration::from_millis(20));
    }
    true
}

/// A program of Python's that says it has started (`ready` in the directory it is given), waits for
/// `go` there, and then writes its environment and its directory as one JSON object.
pub const GATED: &str = r#"
import json, os, pathlib, sys, time
gate = pathlib.Path(sys.argv[1])
(gate / "ready").touch()
until = time.monotonic() + 60
while not (gate / "go").exists() and time.monotonic() < until:
    time.sleep(0.05)
print(json.dumps({"env": dict(os.environ), "cwd": os.getcwd()}))
"#;

/// What [`GATED`] is given: the first two only a loader reads, and neither loads anything.
pub const GIVEN: [(&str, &str); 3] = [
    ("LD_LIBRARY_PATH", "/nonexistent/lib"),
    ("LD_BIND_NOW", "1"),
    ("ONLY_FOR_THE_PROGRAM", "yes"),
];

/// Checks what [`GATED`] said it found: `work`, and [`GIVEN`].
pub fn found_its_own(said: &str, work: &Path) -> Value {
    let said: Value = serde_json::from_str(said).unwrap();
    assert_eq!(said["cwd"], json!(work));
    for (name, value) in GIVEN {
        assert_eq!(said["env"][name], value, "{name}");
    }
    said
}

/// Checks that the process called `name` beneath `ancestor`, with `word` on its command line
/// where several share the name, was started from `/` with no environment, looked at once
/// [`GATED`] has started at `gate` and before it is let go. `ended` is whether what runs it has ended: then it never will.
#[cfg(target_os = "linux")]
pub fn starts_from_the_root(
    ancestor: i32,
    (name, word): (&str, Option<&str>),
    gate: &Path,
    ended: impl Fn() -> bool,
) {
    let started = comes(|| gate.join("ready").exists() || ended());
    let found = beneath(ancestor).into_iter().find_map(|pid| {
        let proc = PathBuf::from(format!("/proc/{pid}"));
        let line = fs::read(proc.join("cmdline")).ok()?;
        let called = fs::read_to_string(proc.join("comm")).ok()?;
        let mut words = line.split(|byte| *byte == 0);
        let worded = word.is_none_or(|word| words.any(|one| one == word.as_bytes()));
        (called.trim() == name && worded).then(|| {
            let environ = fs::read(proc.join("environ")).unwrap();
            (environ, fs::read_link(proc.join("cwd")).unwrap())
        })
    });
    // Let go before anything here fails, or it would wait for a minute.
    fs::write(gate.join("go"), "").unwrap();
    assert!(started, "the program never started");
    let (environ, at) = found.unwrap_or_else(|| panic!("no {name} beneath {ancestor}"));
    // Names alone, never values, in what a failure says.
    let named: Vec<_> = environ
        .split(|byte| *byte == 0)
        .filter(|one| !one.is_empty())
        .map(|one| text(one.split(|byte| *byte == b'=').next().unwrap()))
        .collect();
    assert!(named.is_empty(), "{name} was started with {named:?}");
    assert_eq!(at, Path::new("/"));
}

/// Every process beneath `ancestor`, by the parents `/proc` says.
#[cfg(target_os = "linux")]
fn beneath(ancestor: i32) -> Vec<i32> {
    let of = |entry: fs::DirEntry| {
        let pid = entry.file_name().to_str()?.parse::<i32>().ok()?;
        let stat = fs::read_to_string(entry.path().join("stat")).ok()?;
        let parent = stat.rsplit_once(") ")?.1.split(' ').nth(1)?;
        Some((pid, parent.parse::<i32>().ok()?))
    };
    let each = fs::read_dir("/proc").unwrap().flatten();
    let parents: Vec<(i32, i32)> = each.filter_map(of).collect();
    let mut found = vec![ancestor];
    let mut at = 0;
    while at < found.len() {
        let of = found[at];
        let children = parents.iter().filter(|(_, parent)| *parent == of);
        found.extend(children.map(|(pid, _)| *pid));
        at += 1;
    }
    found.split_off(1)
}

/// Ends `pid`, a node or a controller, which is told, and killed where it stays.
fn ends(pid: i32) {
    for signal in [Signal::SIGTERM, Signal::SIGKILL] {
        let _ = kill(Pid::from_raw(pid), signal);
        let until = Instant::now() + Duration::from_secs(10);
        while Instant::now() < until {
            if !runs(pid) {
                return;
            }
            thread::sleep(Duration::from_millis(10));
        }
    }
}

/// The Python that tests' own small programs are run by, no link of the user's in its path.
pub fn python() -> &'static str {
    static HELD: OnceLock<String> = OnceLock::new();
    HELD.get_or_init(|| {
        let said = Command::new("python3")
            .args([
                "-I",
                "-c",
                "import os, sys; print(os.path.realpath(sys.executable))",
            ])
            .output()
            .expect("python3 runs here");
        text(&said.stdout).trim().to_owned()
    })
}

/// A program of Python's, as an argv; its own arguments go after it.
pub fn py(program: &str, args: &[&str]) -> Vec<String> {
    [python(), "-I", "-c", program]
        .iter()
        .chain(args)
        .map(|one| (*one).to_owned())
        .collect()
}

/// The far side of the stand-ins.
pub struct Far {
    log: PathBuf,
    /// The home that a command sent over `ssh` runs with.
    pub home: PathBuf,
    /// Where a container's and a job's `/tmp/hmz...` is.
    pub root: PathBuf,
}

impl Far {
    /// Puts the stand-ins on the front of `machine`'s `PATH`.
    pub fn new(machine: &mut Machine) -> Self {
        let body = include_str!("../fixtures/far.py");
        let bin = machine.directory("bin");
        for name in ["ssh", "docker", "container", "srun"] {
            write_executable(&bin.join(name), &format!("#!{} -I\n{body}", python()));
        }
        let made = Self {
            log: machine.dir.join("calls.jsonl"),
            home: machine.directory("far-home"),
            root: machine.directory("far-root"),
        };
        machine.directory("far-root/tmp");
        let mut path = bin.into_os_string();
        path.push(":");
        path.push(env::var_os("PATH").unwrap());
        machine.set("PATH", path);
        machine.set("FAKE_LOG", &made.log);
        machine.set("FAKE_HOME", &made.home);
        machine.set("FAKE_ROOT", &made.root);
        made
    }

    /// Every argv that `tool` was run with, oldest first.
    pub fn calls(&self, tool: &str) -> Vec<Vec<String>> {
        fs::read_to_string(&self.log)
            .unwrap_or_default()
            .lines()
            .map(|line| serde_json::from_str::<Value>(line).unwrap())
            .filter(|one| one["tool"] == tool)
            .map(|mut one| serde_json::from_value(one["argv"].take()).unwrap())
            .collect()
    }
}

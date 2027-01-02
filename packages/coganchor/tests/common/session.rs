//! A machine of a test's own -- a user's home, a runtime directory, a controller -- and a client
//! of that controller, which calls it as `protocol/coganchor/openrpc.json` states.
#![allow(dead_code)]

use std::collections::HashMap;
use std::io::{BufRead as _, BufReader, Write as _};
use std::os::unix::net::UnixStream;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

use base64::Engine as _;
use base64::engine::general_purpose::STANDARD;
use serde_json::{Value, json};

/// How long anything here is waited for.
const PATIENCE: Duration = Duration::from_secs(60);

/// A user and a machine, with a controller that ends as this is dropped, and every node with it.
pub struct Machine {
    /// Every path of it, resolved.
    pub root: PathBuf,
    /// The user's home, where the CLI of these tests keeps its own in `.cli`.
    pub user: PathBuf,
    pub runtime: PathBuf,
    pub socket: PathBuf,
    pid: i32,
    _dir: tempfile::TempDir,
}

impl Machine {
    pub fn new() -> Machine {
        Machine::holding(None)
    }

    /// One whose processes have no more than `files` open at once each.
    pub fn holding(files: Option<u64>) -> Machine {
        use std::os::unix::process::CommandExt as _;

        // A socket's path has to fit its address.
        let long = std::env::temp_dir().as_os_str().len() > 45;
        let within = if long {
            "/tmp".into()
        } else {
            std::env::temp_dir()
        };
        let dir = tempfile::tempdir_in(within).unwrap();
        let root = std::fs::canonicalize(dir.path()).unwrap();
        let [user, runtime, tmp] = ["user", "run", "tmp"].map(|name| {
            use std::os::unix::fs::DirBuilderExt as _;
            let at = root.join(name);
            std::fs::DirBuilder::new().mode(0o700).create(&at).unwrap();
            at
        });
        let ctl = root.join("ctl");
        std::fs::DirBuilder::new().create(&ctl).unwrap();
        std::fs::set_permissions(&ctl, std::os::unix::fs::PermissionsExt::from_mode(0o700))
            .unwrap();
        let socket = ctl.join("c.sock");
        let errors = root.join("ctl/err");
        let mut controller = Command::new(env!("CARGO_BIN_EXE_coganchor"));
        if let Some(files) = files {
            use nix::sys::resource::{Resource, setrlimit};
            // SAFETY: one system call between fork and exec.
            unsafe {
                controller.pre_exec(move || {
                    Ok(setrlimit(Resource::RLIMIT_NOFILE, files as _, files as _)?)
                });
            }
        }
        let child = controller
            .args(["controller", "--log-level=info", "--idle", "60", "--socket"])
            .arg(&socket)
            .arg("--record")
            .arg(ctl.join("c.json"))
            .env("XDG_RUNTIME_DIR", &runtime)
            .env("XDG_STATE_HOME", root.join("state"))
            .env("HOME", &user)
            .env("TMPDIR", &tmp)
            .current_dir(&root)
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(std::fs::File::create(&errors).unwrap())
            .spawn()
            .unwrap();
        let said = child.wait_with_output().unwrap();
        let said = String::from_utf8(said.stdout).unwrap();
        let pid = said.trim().strip_prefix("listening ").unwrap_or_else(|| {
            panic!(
                "no controller: {}",
                std::fs::read_to_string(&errors).unwrap()
            )
        });
        Machine {
            pid: pid.parse().unwrap(),
            root,
            user,
            runtime,
            socket,
            _dir: dir,
        }
    }

    /// A session of its controller's, past `session.hello`.
    pub fn client(&self) -> Client {
        let writer = UnixStream::connect(&self.socket).unwrap();
        writer.set_read_timeout(Some(PATIENCE)).unwrap();
        let mut client = Client {
            reader: BufReader::new(writer.try_clone().unwrap()),
            writer,
            next: 1,
            heard: Vec::new(),
        };
        let kind = json!({"name": "test", "kind": "daemon"});
        client.ok(
            "session.hello",
            json!({"protocol": coganchor::controller::PROTOCOL, "client": kind}),
        );
        client
    }

    /// Where virtual homes are made.
    pub fn homes(&self) -> PathBuf {
        self.runtime.join("hmz/homes")
    }

    /// The home the CLI of these tests has of the user's.
    pub fn cli(&self) -> PathBuf {
        self.user.join(".cli")
    }

    /// Writes `text` to a file of that home, and each directory on the way.
    pub fn has(&self, path: &str, text: &str) -> PathBuf {
        let at = self.cli().join(path);
        std::fs::create_dir_all(at.parent().unwrap()).unwrap();
        std::fs::write(&at, text).unwrap();
        at
    }

    /// What a program of this user's starts with.
    pub fn env(&self) -> Value {
        json!({"HOME": self.user, "PATH": "/usr/bin:/bin", "TMPDIR": self.root.join("tmp")})
    }

    /// A fence that reads everything but `deny`, and writes `write` alone.
    pub fn fence(&self, write: &[&Path], deny: &[&Path]) -> Value {
        json!({"policy": {"read": ["/"], "write": write, "deny": deny, "online": true}})
    }

    /// The pid a node's record says it runs as.
    pub fn node(&self, name: &str) -> Option<i32> {
        let raw = std::fs::read(self.runtime.join("hmz").join(name)).ok()?;
        let said: Value = serde_json::from_slice(&raw).ok()?;
        said["pid"].as_i64().map(|pid| pid as i32)
    }
}

impl Drop for Machine {
    fn drop(&mut self) {
        let nodes = ["work.json", "harness.json", "flow.json"].map(|name| self.node(name));
        for pid in std::iter::once(Some(self.pid)).chain(nodes).flatten() {
            let _ = nix::sys::signal::kill(
                nix::unistd::Pid::from_raw(pid),
                nix::sys::signal::Signal::SIGTERM,
            );
        }
    }
}

/// One session.
pub struct Client {
    reader: BufReader<UnixStream>,
    writer: UnixStream,
    next: u64,
    /// Every notification and every answer not yet taken, in the order heard.
    pub heard: Vec<Value>,
}

/// What a turn or a flow said until it ended.
#[derive(Debug, Default)]
pub struct Said {
    pub out: Vec<u8>,
    pub err: Vec<u8>,
    /// The params of its `exited`.
    pub exited: Value,
}

impl Said {
    pub fn text(&self) -> String {
        String::from_utf8_lossy(&self.out).into_owned()
    }

    pub fn code(&self) -> i64 {
        self.exited["exit_code"].as_i64().unwrap_or(-1)
    }
}

impl Client {
    /// Sends a call and returns its id.
    pub fn ask(&mut self, method: &str, params: Value) -> u64 {
        let id = self.next;
        self.next += 1;
        let line = json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params});
        self.writer
            .write_all(format!("{line}\n").as_bytes())
            .unwrap();
        id
    }

    /// Sends a notification.
    pub fn tell(&mut self, method: &str, params: Value) {
        let line = json!({"jsonrpc": "2.0", "method": method, "params": params});
        self.writer
            .write_all(format!("{line}\n").as_bytes())
            .unwrap();
    }

    /// Answers a call of the controller's.
    pub fn answers(&mut self, id: &Value, result: Value) {
        let line = json!({"jsonrpc": "2.0", "id": id, "result": result});
        self.writer
            .write_all(format!("{line}\n").as_bytes())
            .unwrap();
    }

    fn hear(&mut self) {
        let mut line = String::new();
        assert!(self.reader.read_line(&mut line).unwrap() > 0, "closed");
        self.heard.push(serde_json::from_str(&line).unwrap());
    }

    /// Hears for `long`, or until `done` says so of what was heard.
    pub fn hears(&mut self, long: Duration, done: impl Fn(&[Value]) -> bool) -> bool {
        let until = Instant::now() + long;
        while !done(&self.heard) {
            let left = until.saturating_duration_since(Instant::now());
            if left.is_zero() {
                return false;
            }
            if self.reader.buffer().contains(&b'\n') {
                self.hear();
                continue;
            }
            let mut ready = [nix::poll::PollFd::new(
                std::os::fd::AsFd::as_fd(&self.writer),
                nix::poll::PollFlags::POLLIN,
            )];
            let wait = nix::poll::PollTimeout::try_from(left.min(PATIENCE)).unwrap();
            if nix::poll::poll(&mut ready, wait).unwrap() > 0 {
                self.hear();
            }
        }
        true
    }

    /// The answer to the call `id`, which is not to be asked for again.
    pub fn answer(&mut self, id: u64) -> Value {
        let is = |one: &Value| one.get("method").is_none() && one["id"] == id;
        let mut at = self.heard.iter().position(is);
        while at.is_none() {
            // Only what is new: a turn may say a great deal before the answer.
            self.hear();
            let last = self.heard.len().checked_sub(1);
            at = last.filter(|last| is(&self.heard[*last]));
        }
        self.heard.remove(at.unwrap())
    }

    pub fn call(&mut self, method: &str, params: Value) -> Value {
        let id = self.ask(method, params);
        self.answer(id)
    }

    pub fn ok(&mut self, method: &str, params: Value) -> Value {
        let said = self.call(method, params);
        assert!(said.get("error").is_none(), "{method}: {said}");
        said["result"].clone()
    }

    /// The code and message `method` is refused with.
    pub fn refused(&mut self, method: &str, params: Value) -> (i64, String) {
        let said = self.call(method, params);
        let error = &said["error"];
        assert!(error.is_object(), "{method} was not refused: {said}");
        let message = error["message"].as_str().unwrap().to_owned();
        (error["code"].as_i64().unwrap(), message)
    }

    /// Everything the subscription `sub` says until it has exited.
    pub fn ended(&mut self, sub: &Value) -> Said {
        let exited = |one: &Value| {
            let method = one["method"].as_str().unwrap_or_default();
            one["params"]["sub"] == *sub && method.ends_with(".exited")
        };
        let mut said = Said::default();
        let there = |heard: &[Value]| heard.iter().any(exited);
        assert!(
            self.hears(PATIENCE, there),
            "{sub} never exited: {:?}",
            self.heard
        );
        let at = self.heard.iter().position(exited).unwrap();
        for one in self.heard.iter().filter(|one| one["params"]["sub"] == *sub) {
            if let Some(data) = one["params"]["data"].as_str() {
                let bytes = STANDARD.decode(data).unwrap();
                match one["params"]["stream"].as_i64() {
                    Some(2) => said.err.extend(bytes),
                    _ => said.out.extend(bytes),
                }
            }
        }
        said.exited = self.heard[at]["params"].clone();
        self.heard.retain(|one| one["params"]["sub"] != *sub);
        said
    }

    /// Starts a turn, and says its answer.
    pub fn turn(&mut self, machine: &Machine, script: &str, more: Value) -> Value {
        let said = turn(machine, script, more);
        self.ok("turns.start", said)
    }

    /// Runs a turn to its end.
    pub fn ran(&mut self, machine: &Machine, script: &str, more: Value) -> Said {
        let turn = self.turn(machine, script, more);
        self.ended(&turn["sub"])
    }

    /// Waits until the turn `sub` wrote `text` on its standard output.
    pub fn wrote(&mut self, sub: &Value, text: &str) {
        let there = |heard: &[Value]| output(heard, sub).contains(text);
        assert!(
            self.hears(PATIENCE, there),
            "{text:?} never came: {:?}",
            self.heard
        );
    }
}

/// What was heard on the standard output of `sub`.
pub fn output(heard: &[Value], sub: &Value) -> String {
    let of = heard.iter().filter(|one| one["params"]["sub"] == *sub);
    let bytes = of.filter_map(|one| STANDARD.decode(one["params"]["data"].as_str()?).ok());
    String::from_utf8_lossy(&bytes.collect::<Vec<_>>().concat()).into_owned()
}

/// The params of `turns.start` for a shell script in the user's environment, `more` over them.
pub fn turn(machine: &Machine, script: &str, more: Value) -> Value {
    let mut params = json!({
        "argv": ["/bin/sh", "-c", script],
        "cwd": machine.root,
        "env": machine.env(),
    });
    for (key, value) in more.as_object().unwrap() {
        params[key] = value.clone();
    }
    params
}

/// A virtual home of the CLI whose own is `~/.cli`, moved by `CLI`, with `more` keys.
pub fn home(more: Value) -> Value {
    let mut home = json!({
        "variable": "CLI", "default": ".cli", "rewrites": [], "outside": [], "lodges": "",
        "secures": "", "private": [], "made": [], "kept": [], "skills": [],
    });
    for (key, value) in more.as_object().unwrap() {
        home[key] = value.clone();
    }
    home
}

pub fn b64(text: &str) -> String {
    STANDARD.encode(text)
}

/// Every path under `at` and what it is: the bytes of a file, where a link leads, or nothing
/// for a directory.
pub fn tree(at: &Path) -> HashMap<PathBuf, String> {
    let mut found = HashMap::new();
    let mut pending = vec![at.to_path_buf()];
    while let Some(dir) = pending.pop() {
        for entry in std::fs::read_dir(&dir).into_iter().flatten() {
            let path = entry.unwrap().path();
            let what = std::fs::symlink_metadata(&path).unwrap();
            let said = if what.is_symlink() {
                format!("-> {}", std::fs::read_link(&path).unwrap().display())
            } else if what.is_dir() {
                pending.push(path.clone());
                "/".into()
            } else {
                std::fs::read_to_string(&path).unwrap()
            };
            found.insert(path.strip_prefix(at).unwrap().to_owned(), said);
        }
    }
    found
}

/// Waits until `done` says so.
pub fn waits(long: Duration, done: impl Fn() -> bool) -> bool {
    let until = Instant::now() + long;
    while !done() {
        if Instant::now() > until {
            return false;
        }
        std::thread::sleep(Duration::from_millis(20));
    }
    true
}

/// Whether the process `pid` runs: one that ended and nobody has reaped does not.
pub fn runs(pid: i32) -> bool {
    let said = Command::new("ps")
        .args(["-o", "stat=", "-p", &pid.to_string()])
        .output();
    let said = String::from_utf8(said.unwrap().stdout).unwrap();
    !said.trim().is_empty() && !said.trim().starts_with('Z')
}

/// The pid a program wrote to `at`, once it has.
pub fn pid_in(at: &Path) -> i32 {
    let read = || std::fs::read_to_string(at).ok()?.trim().parse::<i32>().ok();
    assert!(
        waits(PATIENCE, || read().is_some()),
        "no pid in {}",
        at.display()
    );
    read().unwrap()
}

/// Whether this machine holds a program to paths: where it does not, no fence is tested.
pub fn fences() -> bool {
    let said = Command::new(env!("CARGO_BIN_EXE_coganchor"))
        .args(["internal", "able"])
        .output();
    let said: Value = serde_json::from_slice(&said.unwrap().stdout).unwrap();
    if said["fs"] != true {
        eprintln!("skipped: nothing here holds a fence");
    }
    said["fs"] == true
}

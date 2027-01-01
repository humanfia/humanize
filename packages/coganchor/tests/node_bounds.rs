//! What one node that serves work, turns and flows keeps to whatever it is asked and whoever
//! reads it, asked of it over control channels of its own (`protocol/coganchor/control.openrpc.json`).

// What only the tests of Linux use.
#![cfg_attr(not(target_os = "linux"), allow(dead_code))]

use std::io::{BufRead as _, BufReader, Write as _};
use std::os::unix::net::UnixStream;
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

use base64::Engine as _;
use base64::engine::general_purpose::STANDARD;
use coganchor::net::lines::LONGEST;
use serde_json::{Value, json};

#[path = "common/alone.rs"]
mod alone;

/// How long anything here is waited for, at most.
const PATIENCE: Duration = Duration::from_secs(120);

/// A node with places of its own, which ends as this is dropped.
struct Node {
    root: PathBuf,
    socket: PathBuf,
    pid: i32,
    _dir: tempfile::TempDir,
}

impl Node {
    fn new() -> Node {
        Node::with(&[])
    }

    /// One whose environment has `more`.
    fn with(more: &[(&str, &str)]) -> Node {
        use std::os::unix::fs::DirBuilderExt as _;

        let dir = tempfile::tempdir().unwrap();
        let root = std::fs::canonicalize(dir.path()).unwrap();
        for place in ["run", "run/hmz", "state", "home", "tmp", "work"] {
            let mut made = std::fs::DirBuilder::new();
            made.mode(0o700).create(root.join(place)).unwrap();
        }
        let socket = root.join("run/hmz/node.sock");
        let started = Command::new(env!("CARGO_BIN_EXE_coganchor"))
            .args(["node", "--cap", "work,harness,flow", "--idle", "60"])
            .arg("--listen")
            .arg(format!("unix:{}", socket.display()))
            .arg("--record")
            .arg(root.join("run/hmz/node.json"))
            .env("XDG_RUNTIME_DIR", root.join("run"))
            .env("XDG_STATE_HOME", root.join("state"))
            .env("HOME", root.join("home"))
            .env("TMPDIR", root.join("tmp"))
            .envs(more.iter().copied())
            .stdin(Stdio::null())
            .output()
            .unwrap();
        let said = String::from_utf8(started.stdout).unwrap();
        let pid = said.trim().strip_prefix("listening ").map(str::parse);
        Node {
            root,
            socket,
            pid: pid.expect("no node").unwrap(),
            _dir: dir,
        }
    }

    /// A control channel to it for `capability`.
    fn channel(&self, capability: &str) -> Channel {
        let writer = UnixStream::connect(&self.socket).unwrap();
        writer.set_read_timeout(Some(PATIENCE)).unwrap();
        let mut channel = Channel {
            reader: BufReader::new(writer.try_clone().unwrap()),
            writer,
            next: 1,
            heard: Vec::new(),
        };
        channel.ok("node.hello", hello());
        channel.ok("node.configure", json!({"capabilities": [capability]}));
        channel
    }

    /// One for work, the scope `s` open on it, which serves `work` of the node's root as `/w`.
    fn working(&self) -> Channel {
        let mut channel = self.channel("work");
        let real = self.root.join("work");
        channel.ok(
            "scope.open",
            json!({"scope": "s", "exports": [{"virtual": "/w", "real": real}]}),
        );
        channel
    }

    /// The most memory it has had so far, in bytes.
    #[cfg(target_os = "linux")]
    fn most(&self) -> usize {
        let said = std::fs::read_to_string(format!("/proc/{}/status", self.pid)).unwrap();
        let most = said.lines().find_map(|line| line.strip_prefix("VmHWM:"));
        let most = most.and_then(|most| most.trim().strip_suffix(" kB"));
        most.unwrap().trim().parse::<usize>().unwrap() * 1024
    }

    /// How many of its threads have a name beginning with `name`.
    #[cfg(target_os = "linux")]
    fn threads(&self, name: &str) -> usize {
        let all = std::fs::read_dir(format!("/proc/{}/task", self.pid)).unwrap();
        all.filter_map(|one| std::fs::read_to_string(one.ok()?.path().join("comm")).ok())
            .filter(|comm| comm.starts_with(name))
            .count()
    }
}

impl Drop for Node {
    fn drop(&mut self) {
        let pid = nix::unistd::Pid::from_raw(self.pid);
        let _ = nix::sys::signal::kill(pid, nix::sys::signal::SIGTERM);
        // Its directories go after it.
        waits(Duration::from_secs(10), || {
            nix::sys::signal::kill(pid, None).is_err()
        });
    }
}

fn hello() -> Value {
    json!({"protocol": coganchor::node::control::PROTOCOL})
}

/// Waits until `done` says so, and says whether it did.
fn waits(long: Duration, mut done: impl FnMut() -> bool) -> bool {
    let until = Instant::now() + long;
    while !done() {
        if Instant::now() > until {
            return false;
        }
        std::thread::sleep(Duration::from_millis(20));
    }
    true
}

/// A control channel, which reads only as it is asked to.
struct Channel {
    reader: BufReader<UnixStream>,
    writer: UnixStream,
    next: u64,
    /// Everything read and not yet taken, in order.
    heard: Vec<Value>,
}

/// What a command, a turn or a flow wrote, and the params of its `exited`.
struct Said {
    out: Vec<u8>,
    exited: Value,
}

impl Channel {
    /// Sends a call, and says its id.
    fn ask(&mut self, method: &str, params: Value) -> u64 {
        let id = self.next;
        self.next += 1;
        self.says(&json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params}));
        id
    }

    fn says(&mut self, line: &Value) {
        let line = format!("{line}\n");
        self.writer.write_all(line.as_bytes()).unwrap();
    }

    fn hears(&mut self) -> Value {
        let mut line = String::new();
        let read = self.reader.read_line(&mut line).unwrap();
        assert!(read > 0, "the channel has ended");
        assert!(read <= LONGEST + 1, "a line of {read} bytes");
        serde_json::from_str(&line).unwrap()
    }

    fn answer(&mut self, id: u64) -> Value {
        loop {
            let said = self.hears();
            if said.get("method").is_none() && said["id"] == id {
                return said;
            }
            self.heard.push(said);
        }
    }

    fn call(&mut self, method: &str, params: Value) -> Value {
        let id = self.ask(method, params);
        self.answer(id)
    }

    fn ok(&mut self, method: &str, params: Value) -> Value {
        let said = self.call(method, params);
        assert!(said.get("error").is_none(), "{method}: {said}");
        said["result"].clone()
    }

    /// Starts a shell script as a command in the scope `s`, with `more` params, and says its name.
    fn runs(&mut self, script: &str, more: Value) -> String {
        let mut params = json!({
            "scope": "s", "argv": ["sh", "-c", script], "cwd": "/w", "env": {}, "tty": false,
        });
        for (key, value) in more.as_object().unwrap() {
            params[key] = value.clone();
        }
        let said = self.ok("exec.start", params);
        said["exec"].as_str().unwrap().to_owned()
    }

    /// Starts a shell script as the plain turn `turn`, with `more` options.
    fn turn(&mut self, turn: &str, script: &str, more: Value) {
        let mut options = more;
        options["plain"] = true.into();
        let env = json!({"PATH": "/usr/bin:/bin"});
        let argv = ["sh", "-c", script];
        self.ok(
            "turn.start",
            json!({"turn": turn, "options": options, "argv": argv, "env": env}),
        );
    }

    /// Starts a shell script as the flow `flow`, held to nothing.
    fn flow(&mut self, flow: &str, script: &str) {
        let env = json!({"PATH": "/usr/bin:/bin"});
        let argv = ["sh", "-c", script];
        self.ok(
            "flow.start",
            json!({"flow": flow, "argv": argv, "env": env, "fence": {}}),
        );
    }

    /// What the `kind` (`exec`, `turn` or `flow`) called `name` said until it ended.
    fn ended(&mut self, kind: &str, name: &str) -> Said {
        let (output, exited) = (format!("{kind}.output"), format!("{kind}.exited"));
        let mut out = Vec::new();
        let mut at = 0;
        loop {
            if at == self.heard.len() {
                let said = self.hears();
                self.heard.push(said);
            }
            if self.heard[at]["params"][kind] != name {
                at += 1;
                continue;
            }
            let said = self.heard.remove(at);
            if said["method"] == output.as_str() {
                let data = said["params"]["data"].as_str().unwrap();
                out.extend(STANDARD.decode(data).unwrap());
            } else if said["method"] == exited.as_str() {
                let exited = said["params"].clone();
                return Said { out, exited };
            }
        }
    }
}

/// How a command ended is told though its output is held open long after that, and longer than
/// the node keeps a thread that nothing is asked of; and until then what it started is signaled.
#[test]
fn a_command_keeps_its_exit_status_while_its_output_is_held_open() {
    let node = Node::new();
    let mut channel = node.working();
    let held = channel.runs("sleep 14 & exit 3", json!({}));
    let long = channel.runs("sleep 13; exit 7", json!({}));
    let signaled = channel.runs("sleep 60 & exit 5", json!({}));
    // Asked nothing else meanwhile.
    std::thread::sleep(Duration::from_millis(12_500));
    let began = Instant::now();
    channel.ok("exec.signal", json!({"exec": signaled, "sig": 15}));
    for (exec, code) in [(&signaled, 5), (&long, 7), (&held, 3)] {
        let exited = channel.ended("exec", exec).exited;
        assert_eq!(exited["exit_code"], code, "{exited}");
        assert!(exited.get("error").is_none(), "{exited}");
    }
    assert!(began.elapsed() < Duration::from_secs(30));
}

/// No descriptor of a command is there, even for a moment, that a turn or a flow begun just then
/// would be given too: each that the node has is closed on exec from the first.
#[cfg(target_os = "linux")]
#[test]
fn nothing_of_a_command_is_there_to_be_inherited() {
    use std::sync::atomic::{AtomicBool, Ordering};

    let node = Node::new();
    let mut channel = node.working();
    // Without a fence where this machine holds none.
    let able = Command::new(env!("CARGO_BIN_EXE_coganchor"))
        .args(["internal", "able"])
        .output();
    let able: Value = serde_json::from_slice(&able.unwrap().stdout).unwrap();
    let fence = match able["fs"] == true {
        true => json!({"rules": [["/", "read"]]}),
        false => Value::Null,
    };
    let fds = PathBuf::from(format!("/proc/{}/fdinfo", node.pid));
    let over = AtomicBool::new(false);
    let found = std::thread::scope(|scope| {
        let looks = [0, 1, 2].map(|_| {
            scope.spawn(|| {
                let mut found = Vec::new();
                while !over.load(Ordering::Relaxed) {
                    for fd in 3..64 {
                        let Ok(said) = std::fs::read_to_string(fds.join(fd.to_string())) else {
                            continue;
                        };
                        let flags = said.lines().find_map(|line| line.strip_prefix("flags:"));
                        let flags =
                            flags.and_then(|flags| i32::from_str_radix(flags.trim(), 8).ok());
                        if flags.is_some_and(|flags| flags & libc::O_CLOEXEC == 0) {
                            let what = fds.with_file_name("fd").join(fd.to_string());
                            found.push(std::fs::read_link(what).unwrap_or_default());
                        }
                    }
                }
                found
            })
        });
        for _ in 0..150 {
            for more in [json!({"tty": true}), json!({"fence": fence})] {
                let exec = channel.runs("exit 3", more);
                assert_eq!(channel.ended("exec", &exec).exited["exit_code"], 3);
            }
        }
        over.store(true, Ordering::Relaxed);
        looks.map(|one| one.join().unwrap()).concat()
    });
    assert!(found.is_empty(), "{found:?}");
}

/// A command's terminal is its own, of the size it was asked for, and is resized.
#[test]
fn a_command_on_a_terminal_has_it() {
    let node = Node::new();
    let mut channel = node.working();
    let script = "test -t 0 && test -t 1 && test -t 2 && tty >/dev/null && stty -echo && stty size; \
                  : >/dev/tty && read line && stty size && echo \"$line\"";
    let exec = channel.runs(script, json!({"tty": true, "winsize": [7, 9]}));
    while !channel
        .heard
        .iter()
        .any(|one| one["method"] == "exec.output")
    {
        let said = channel.hears();
        channel.heard.push(said);
    }
    channel.ok("exec.resize", json!({"exec": exec, "rows": 11, "cols": 13}));
    let typed = STANDARD.encode("typed\n");
    channel.ok("exec.stdin", json!({"exec": exec, "data": typed}));
    let said = channel.ended("exec", &exec);
    let out = String::from_utf8(said.out).unwrap().replace('\r', "");
    assert_eq!(said.exited["exit_code"], 0, "{out}");
    assert_eq!(out, "7 9\n11 13\ntyped\n");
}

/// How much more memory a node may take than it had, whatever is written by what it runs: a good
/// deal more than waits for a channel, and far less than these tests have written.
#[cfg(target_os = "linux")]
const ROOM: usize = 48 << 20;

/// A flow that writes faster than its channel is read waits for it: nothing it wrote is lost, nor
/// kept in the node, and another channel goes on.
#[cfg(target_os = "linux")]
#[test]
fn a_flow_that_floods_waits_for_its_channel() {
    const WRITTEN: usize = 192 << 20;

    let node = Node::new();
    let mut flooded = node.channel("flow");
    let before = node.most();
    let done = node.root.join("done");
    flooded.flow(
        "one",
        &format!(
            "head -c {WRITTEN} /dev/zero | tr '\\0' x; echo last >&2; : > '{}'; exit 3",
            done.display()
        ),
    );
    std::thread::sleep(Duration::from_secs(3));
    assert!(!done.exists(), "it did not wait");
    let mut other = node.channel("flow");
    other.flow("other", "echo said; exit 4");
    let said = other.ended("flow", "other");
    assert_eq!(
        (said.out.as_slice(), &said.exited["exit_code"]),
        (&b"said\n"[..], &json!(4))
    );

    let said = flooded.ended("flow", "one");
    assert_eq!(said.exited["exit_code"], 3, "{}", said.exited);
    // What came on the other stream is somewhere among it.
    let (flood, last): (Vec<u8>, Vec<u8>) = said.out.iter().partition(|one| **one == b'x');
    assert_eq!((flood.len(), last.as_slice()), (WRITTEN, &b"last\n"[..]));
    let more = node.most() - before;
    assert!(more < ROOM, "{more} bytes more");
}

/// The end of a flow is told though nobody reads its channel, and though what its worker left
/// behind goes on writing: all that the worker itself wrote, and no more than a little of that.
#[cfg(target_os = "linux")]
#[test]
fn a_flow_that_floods_still_ends() {
    let node = Node::new();
    let mut channel = node.channel("flow");
    let before = node.most();
    // In a session of its own, which is not the flow's to stop.
    channel.flow(
        "left",
        "printf first; setsid sh -c 'exec yes' & sleep .5; exit 3",
    );
    channel.flow("stopped", "exec yes");
    std::thread::sleep(Duration::from_secs(2));
    let stop = channel.ask("flow.stop", json!({"flow": "stopped"}));
    std::thread::sleep(Duration::from_secs(1));
    let began = Instant::now();
    let said = channel.ended("flow", "left");
    assert_eq!(said.exited["exit_code"], 3, "{}", said.exited);
    assert!(said.out.starts_with(b"first"));
    let said = channel.ended("flow", "stopped");
    assert_eq!(said.exited["signal"], 9, "{}", said.exited);
    assert_eq!(channel.answer(stop)["result"], json!({}));
    assert!(began.elapsed() < Duration::from_secs(20));
    let more = node.most() - before;
    assert!(more < ROOM, "{more} bytes more");
}

/// What a turn's program left behind writes once it has ended waits for the channel as what it
/// wrote itself did, and keeps the turn's end no longer than it does where the channel is read.
#[cfg(target_os = "linux")]
#[test]
fn what_a_turn_leaves_writing_waits_for_its_channel() {
    let node = Node::new();
    let mut channel = node.channel("harness");
    let before = node.most();
    let pid = node.root.join("pid");
    let script = format!(
        "printf first; setsid sh -c 'echo $$ > \"{0}.new\"; mv \"{0}.new\" \"{0}\"; exec yes' & \
         while ! test -e '{0}'; do sleep .05; done; exit 3",
        pid.display()
    );
    channel.turn("one", &script, json!({}));
    // For longer than it is read after its program's end.
    std::thread::sleep(Duration::from_secs(8));
    let more = node.most() - before;
    let said = channel.ended("turn", "one");
    let left = std::fs::read_to_string(&pid).unwrap();
    let left = nix::unistd::Pid::from_raw(left.trim().parse().unwrap());
    let _ = nix::sys::signal::kill(left, nix::sys::signal::SIGKILL);
    assert_eq!(said.exited["exit_code"], 3, "{}", said.exited);
    assert!(said.out.starts_with(b"first"));
    assert!(more < ROOM, "{more} bytes more");
}

/// What a turn's program wrote last is all told, and its end at once, though nobody reads its
/// channel as it ends, which is full of what another turn writes.
#[test]
fn what_a_turn_writes_last_is_told_however_full_its_channel_is() {
    const LAST: usize = 60_000;

    let node = Node::new();
    let mut channel = node.channel("harness");
    channel.turn("floods", "exec yes", json!({}));
    let done = node.root.join("done");
    for (turn, script) in [
        (
            "says",
            format!(
                "head -c {LAST} /dev/zero | tr '\\0' x; : > '{}'",
                done.display()
            ),
        ),
        ("is silent", "sleep 1".to_owned()),
    ] {
        channel.turn(turn, &script, json!({}));
    }
    assert!(waits(PATIENCE, || done.exists()));
    std::thread::sleep(Duration::from_secs(8));
    channel.ask("turn.stop", json!({"turn": "floods"}));
    let said = channel.ended("turn", "says");
    assert_eq!(
        (said.out.len(), &said.exited["exit_code"]),
        (LAST, &json!(0))
    );
    assert_eq!(channel.ended("turn", "is silent").exited["exit_code"], 0);
    assert_eq!(channel.ended("turn", "floods").exited["signal"], 9);
}

/// An answer longer than a line may be is an error instead, and the channel goes on.
#[test]
fn an_answer_too_long_for_a_line_is_refused() {
    let node = Node::new();
    let mut channel = node.working();
    // Each byte of a name is six in an answer.
    let many = LONGEST / (6 * 250) + 1;
    let first = node.root.join("work/first");
    std::fs::write(&first, "").unwrap();
    let names = node.root.join("work/names");
    std::fs::create_dir(&names).unwrap();
    for nth in 0..many {
        std::fs::File::create(names.join(format!("{}{nth:05}", "\u{1}".repeat(250)))).unwrap();
    }
    let said = channel.call("fs.listdir", json!({"scope": "s", "path": "/w/names"}));
    let error = &said["error"];
    assert_eq!(error["code"], 413, "{:.300}", said.to_string());
    assert_eq!(
        error["message"],
        "That is more than an answer here may carry."
    );
    channel.ok("fs.stat", json!({"scope": "s", "path": "/w/first"}));
}

/// A callback that is too long for a line once it is called for is refused to the program that
/// made it, whose connection closes; its turn goes on, as do others of the channel.
#[test]
fn a_callback_too_long_for_a_line_is_refused() {
    let node = Node::new();
    let mut channel = node.channel("harness");
    // Each byte of it is two in the call.
    let script = format!(
        "{{ echo '{{\"id\":1}}'; head -c {} /dev/zero | tr '\\0' '\"'; echo; }} | \
         coganchor internal tools; echo closed; echo '{{\"id\":2}}' | coganchor internal tools",
        LONGEST / 2
    );
    channel.turn("other", "read line; echo \"$line\"", json!({}));
    channel.turn("one", &script, json!({"callbacks": true}));
    let mut called = Vec::new();
    while !channel
        .heard
        .iter()
        .any(|one| one["method"] == "turn.exited")
    {
        let said = channel.hears();
        if said["method"] == "turn.callback" {
            let line = said["params"]["line"].as_str().unwrap().to_owned();
            let answer = json!({"line": format!("heard {line}")});
            channel.says(&json!({"jsonrpc": "2.0", "id": said["id"], "result": answer}));
            called.push(line);
        } else {
            channel.heard.push(said);
        }
    }
    assert_eq!(called, ["{\"id\":1}", "{\"id\":2}"]);
    let said = channel.ended("turn", "one");
    assert_eq!(said.exited["exit_code"], 0);
    assert_eq!(said.out, b"heard {\"id\":1}\nclosed\nheard {\"id\":2}\n");
    let typed = STANDARD.encode("still there\n");
    channel.ok("turn.stdin", json!({"turn": "other", "data": typed}));
    assert_eq!(channel.ended("turn", "other").out, b"still there\n");
}

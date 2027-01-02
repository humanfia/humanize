//! What a node of work, of turns or of flows keeps to whatever it is asked and whoever reads it, asked of it over control channels of its own (`protocol/coganchor/control.openrpc.json`).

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
    /// One of `capability`.
    fn new(capability: &str) -> Node {
        Node::with(capability, &[])
    }

    /// One whose environment has `more`.
    fn with(capability: &str, more: &[(&str, &str)]) -> Node {
        use std::os::unix::fs::DirBuilderExt as _;

        let dir = tempfile::tempdir().unwrap();
        let root = std::fs::canonicalize(dir.path()).unwrap();
        for place in ["run", "run/hmz", "state", "home", "tmp", "work"] {
            let mut made = std::fs::DirBuilder::new();
            made.mode(0o700).create(root.join(place)).unwrap();
        }
        let socket = root.join(format!("run/hmz/{capability}.sock"));
        let started = Command::new(env!("CARGO_BIN_EXE_coganchor"))
            .args(["node", "--cap", capability, "--idle", "60"])
            .arg("--listen")
            .arg(format!("unix:{}", socket.display()))
            .arg("--record")
            .arg(root.join(format!("run/hmz/{capability}.json")))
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

    /// A control channel to it.
    fn channel(&self) -> Channel {
        let writer = UnixStream::connect(&self.socket).unwrap();
        writer.set_read_timeout(Some(PATIENCE)).unwrap();
        let mut channel = Channel {
            reader: BufReader::new(writer.try_clone().unwrap()),
            writer,
            next: 1,
            heard: Vec::new(),
        };
        channel.ok("node.hello", hello());
        channel.ok("node.configure", json!({}));
        channel
    }

    /// One to a node of work, the scope `s` open on it, which serves `work` of the node's root as `/w`.
    fn working(&self) -> Channel {
        let mut channel = self.channel();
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
        let answers = |said: &Value| said.get("method").is_none() && said["id"] == id;
        if let Some(at) = self.heard.iter().position(answers) {
            return self.heard.remove(at);
        }
        loop {
            let said = self.hears();
            if answers(&said) {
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

    /// Waits until the turn `turn` wrote `text`.
    fn wrote(&mut self, turn: &str, text: &str) {
        let wrote = |heard: &[Value]| {
            let all = heard
                .iter()
                .filter(|one| one["method"] == "turn.output" && one["params"]["turn"] == turn)
                .flat_map(|one| {
                    STANDARD
                        .decode(one["params"]["data"].as_str().unwrap())
                        .unwrap()
                });
            String::from_utf8_lossy(&all.collect::<Vec<u8>>()).contains(text)
        };
        while !wrote(&self.heard) {
            let said = self.hears();
            self.heard.push(said);
        }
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
    let node = Node::new("work");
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

    let node = Node::new("work");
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
    /// The looks end however the commands do: a scope waits for its threads before it says why.
    struct Ends<'a>(&'a AtomicBool);
    impl Drop for Ends<'_> {
        fn drop(&mut self) {
            self.0.store(true, Ordering::Relaxed);
        }
    }
    let found = std::thread::scope(|scope| {
        let ends = Ends(&over);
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
        drop(ends);
        looks.map(|one| one.join().unwrap()).concat()
    });
    assert!(found.is_empty(), "{found:?}");
}

/// A command's terminal is its own, of the size it was asked for, and is resized.
#[test]
fn a_command_on_a_terminal_has_it() {
    let node = Node::new("work");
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

    let node = Node::new("flow");
    let mut flooded = node.channel();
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
    let mut other = node.channel();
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
    let node = Node::new("flow");
    let mut channel = node.channel();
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

/// What a flow's worker, or a turn's program, writes through another that hands it on is told to
/// the last, and before its end, though its channel is not read for a while as it ends.
#[cfg(target_os = "linux")]
#[test]
fn what_is_written_through_another_is_told_before_the_end() {
    const LINES: usize = 150_000;

    for kind in ["flow", "turn"] {
        let node = Node::new(if kind == "flow" { "flow" } else { "harness" });
        let mut channel = node.channel();
        // One that hands nothing on before the worker has ended, in a session of its own, as what
        // stays in a turn's ends with its program.
        let script = format!(
            "mkfifo '{0}'; LC_ALL=C setsid sort <'{0}' & exec >'{0}'; yes xxxxxxxxx | head -n {LINES}; \
             echo zzzzzzzz last; exit 3",
            node.root.join(format!("{kind}.pipe")).display(),
        );
        match kind {
            "flow" => channel.flow("one", &script),
            _ => channel.turn("one", &script, json!({})),
        }
        std::thread::sleep(Duration::from_secs(2));
        let said = channel.ended(kind, "one");
        assert_eq!(said.exited["exit_code"], 3, "{}", said.exited);
        let last = b"zzzzzzzz last\n";
        assert_eq!(said.out.len(), LINES * 10 + last.len(), "{kind}");
        assert!(said.out.ends_with(last), "{kind}");
    }
}

/// What a flow's worker wrote through another, and is there to be read, is told to the last and
/// before the flow's end, though its channel is not read for longer than that end is put off.
#[cfg(target_os = "linux")]
#[test]
fn what_waits_to_be_read_is_told_however_long_its_channel_is_full() {
    // Less than a pipe holds.
    const LINES: usize = 5_000;

    let node = Node::new("flow");
    let mut channel = node.channel();
    channel.flow("floods", "exec yes");
    std::thread::sleep(Duration::from_secs(1));
    let script = format!(
        "mkfifo '{0}'; LC_ALL=C sort <'{0}' & exec >'{0}'; yes xxxxxxxxx | head -n {LINES}; \
         echo zzzzzzzz last; exit 3",
        node.root.join("pipe").display(),
    );
    let env = json!({"PATH": "/usr/bin:/bin"});
    let argv = ["sh", "-c", &script];
    channel.ask(
        "flow.start",
        json!({"flow": "says", "argv": argv, "env": env, "fence": {}}),
    );
    std::thread::sleep(Duration::from_secs(8));
    channel.ask("flow.stop", json!({"flow": "floods"}));
    let said = channel.ended("flow", "says");
    assert_eq!(said.exited["exit_code"], 3, "{}", said.exited);
    let last = b"zzzzzzzz last\n";
    assert_eq!(said.out.len(), LINES * 10 + last.len());
    assert!(said.out.ends_with(last));
}

/// What a flow's worker left behind is read no more a few seconds after the worker ended, though
/// it goes on writing and nobody reads the channel; and the flow's end is told.
#[cfg(target_os = "linux")]
#[test]
fn a_flow_ends_soon_whoever_still_writes_and_nobody_reads() {
    let node = Node::new("flow");
    let mut channel = node.channel();
    let (ended, closed) = (node.root.join("ended"), node.root.join("closed"));
    // In a session of its own, which is not the flow's to stop.
    channel.flow(
        "one",
        &format!(
            "setsid sh -c 'yes 2>/dev/null; : >\"{}\"' & sleep 1; : >'{}'; exit 3",
            closed.display(),
            ended.display()
        ),
    );
    assert!(waits(PATIENCE, || ended.exists()));
    assert!(waits(Duration::from_secs(10), || closed.exists()));
    assert_eq!(channel.ended("flow", "one").exited["exit_code"], 3);
}

/// What a turn's program left behind writes once it has ended waits for the channel as what it
/// wrote itself did, and keeps the turn's end no longer than it does where the channel is read.
#[cfg(target_os = "linux")]
#[test]
fn what_a_turn_leaves_writing_waits_for_its_channel() {
    let node = Node::new("harness");
    let mut channel = node.channel();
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

    let node = Node::new("harness");
    let mut channel = node.channel();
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
    let node = Node::new("work");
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
    let node = Node::new("harness");
    let mut channel = node.channel();
    // Each byte of it is two in the call.
    let script = format!(
        "{{ echo '{{\"id\":1}}'; head -c {} /dev/zero | tr '\\0' '\"'; echo; }} | \
         coganchor internal tools; echo closed; echo '{{\"id\":2}}' | coganchor internal tools",
        LONGEST / 2
    );
    channel.turn("other", "read line; echo \"$line\"", json!({}));
    channel.turn("one", &script, json!({"callbacks": true}));
    let mut called = Vec::new();
    // The first may be called for before the start of its turn is answered.
    let mut before = std::mem::take(&mut channel.heard).into_iter();
    while !channel
        .heard
        .iter()
        .any(|one| one["method"] == "turn.exited")
    {
        let said = before.next().unwrap_or_else(|| channel.hears());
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

/// A node whose runtime has one thread, for whatever holds that one to hold up every channel.
fn narrow(capability: &str) -> Node {
    Node::with(capability, &[("TOKIO_WORKER_THREADS", "1")])
}

/// The answer to the call `id` of `channel`, no call of `other` having waited for much of the
/// time that took.
fn answered_beside(channel: Channel, id: u64, other: &mut Channel) -> Value {
    let mut channel = channel;
    let (told, tells) = std::sync::mpsc::channel();
    let began = Instant::now();
    let waits = std::thread::spawn(move || told.send(channel.answer(id)).unwrap());
    let mut longest = Duration::ZERO;
    let answer = loop {
        let asked = Instant::now();
        other.ok("node.hello", hello());
        longest = longest.max(asked.elapsed());
        if let Ok(answer) = tells.try_recv() {
            break answer;
        }
    };
    let took = began.elapsed();
    waits.join().unwrap();
    // Else it says nothing.
    assert!(took > Duration::from_millis(60), "{took:?}");
    assert!(longest < took / 3, "{longest:?} of {took:?}");
    answer
}

/// A channel that nobody reads, filled by what runs on it, holds up no other of its node: whatever
/// the node is of, another starts something, and hears all of it, meanwhile.
#[test]
fn a_channel_that_floods_holds_up_no_other_of_its_node() {
    let start = |channel: &mut Channel, kind: &str, name: &str, script: &str| match kind {
        "exec" => channel.runs(script, json!({})),
        "turn" => {
            channel.turn(name, script, json!({}));
            name.to_owned()
        }
        _ => {
            channel.flow(name, script);
            name.to_owned()
        }
    };
    for (capability, kind) in [("work", "exec"), ("harness", "turn"), ("flow", "flow")] {
        let node = Node::new(capability);
        let channel = || match capability {
            "work" => node.working(),
            _ => node.channel(),
        };
        let mut flooded = channel();
        start(&mut flooded, kind, "floods", "exec yes");
        std::thread::sleep(Duration::from_secs(2));
        let mut other = channel();
        let began = Instant::now();
        let name = start(&mut other, kind, "other", "echo said; exit 4");
        let said = other.ended(kind, &name);
        let took = began.elapsed();
        assert_eq!(
            (said.out.as_slice(), &said.exited["exit_code"]),
            (&b"said\n"[..], &json!(4)),
            "{capability}"
        );
        assert!(took < PATIENCE, "{capability}: {took:?}");
    }
}

/// Opening what a scope or a turn's state is served from, which takes as long as the file system
/// does, holds up no other channel.
#[cfg(target_os = "linux")]
#[test]
fn opening_exports_holds_up_no_other_channel() {
    let nodes = ["work", "harness"].map(narrow);
    // Long to reach, by how deep it is.
    let mut deep = nodes[0].root.join("work");
    while deep.as_os_str().len() < 3900 {
        deep.push("d");
    }
    std::fs::create_dir_all(&deep).unwrap();
    let real = deep.to_str().unwrap();
    let many = 400;
    let exports = (0..many).map(|nth| json!({"virtual": format!("/v{nth}"), "real": real}));
    let projects = (0..many).map(|nth| format!("p{nth}={real}"));
    for (node, method, params) in [
        (
            &nodes[0],
            "scope.open",
            json!({"scope": "s", "exports": exports.collect::<Vec<_>>()}),
        ),
        (
            &nodes[1],
            "state.offer",
            json!({
                "scope": "s",
                "options": {"native": true, "project": projects.collect::<Vec<_>>()},
            }),
        ),
    ] {
        let mut other = node.channel();
        let mut channel = node.channel();
        let id = channel.ask(method, params);
        let answer = answered_beside(channel, id, &mut other);
        assert!(answer.get("error").is_none(), "{method}: {answer}");
    }
}

/// Processes that take a while to look at, for the much there is in the environment of each.
struct Crowd(Vec<std::process::Child>);

impl Crowd {
    fn new() -> Crowd {
        let much = "x".repeat(120_000);
        let env: Vec<(String, &String)> =
            (0..12).map(|nth| (format!("MUCH{nth}"), &much)).collect();
        let one = || {
            Command::new("sleep")
                .arg("60")
                .envs(env.iter().cloned())
                .spawn()
        };
        Crowd((0..40).map(|_| one().unwrap()).collect())
    }
}

impl Drop for Crowd {
    fn drop(&mut self) {
        for one in &mut self.0 {
            let _ = one.kill();
            let _ = one.wait();
        }
    }
}

/// Looking for every process of a turn holds up neither its channel nor another.
#[cfg(target_os = "linux")]
#[test]
fn a_turn_signaled_or_stopped_whole_holds_up_no_other_call() {
    let node = narrow("harness");
    let crowd = Crowd::new();
    let mut other = node.channel();
    for (method, params) in [
        (
            "turn.signal",
            json!({"turn": "one", "sig": 15, "tree": true}),
        ),
        ("turn.stop", json!({"turn": "one"})),
    ] {
        let mut channel = node.channel();
        channel.turn("one", "exec sleep 60", json!({"callbacks": true}));
        channel.turn("beside", "read line; echo \"$line\"", json!({}));
        let id = channel.ask(method, params);
        // On the same channel too, and answered first.
        let beside = channel.ask("turn.hold", json!({"turn": "beside", "held": false}));
        let answer = channel.hears();
        assert_eq!(answer["id"], beside, "{method}: {answer}");
        let answer = answered_beside(channel, id, &mut other);
        assert_eq!(answer["result"], json!({}), "{method}");
    }
    drop(crowd);
}

/// What a turn is told comes to it in the order it was told, one that takes a while among it.
#[cfg(target_os = "linux")]
#[test]
fn what_a_turn_is_told_keeps_its_order() {
    let node = Node::new("harness");
    let crowd = Crowd::new();
    let mut channel = node.channel();
    // Says which signals came before each line did.
    let script = "exec python3 -u -c '
import os, signal, sys
came, comes = os.pipe()
os.set_blocking(came, False)
os.set_blocking(comes, False)
signal.set_wakeup_fd(comes)
signal.signal(12, lambda *_: None)
print(\"up\")
for line in sys.stdin:
    print(list(os.read(came, 99)), line.strip())
'";
    channel.turn("one", script, json!({"callbacks": true}));
    channel.wrote("one", "up\n");
    for round in 0..5 {
        let line = format!("{round}\n");
        let typed = STANDARD.encode(&line);
        let asked = [
            (
                "turn.signal",
                json!({"turn": "one", "sig": 12, "tree": true}),
            ),
            ("turn.stdin", json!({"turn": "one", "data": typed})),
        ]
        .map(|(method, params)| channel.ask(method, params));
        channel.wrote("one", &format!("] {line}"));
        for id in asked {
            assert_eq!(channel.answer(id)["result"], json!({}));
        }
    }
    channel.ok("turn.stdin", json!({"turn": "one", "eof": true}));
    let said = channel.ended("turn", "one");
    let rounds: String = (0..5).map(|round| format!("[12] {round}\n")).collect();
    assert_eq!(
        String::from_utf8(said.out).unwrap(),
        format!("up\n{rounds}")
    );
    drop(crowd);
}

/// How many processes of this machine were started with `marked` in their environment.
#[cfg(target_os = "linux")]
fn started_with(marked: &str) -> Vec<nix::unistd::Pid> {
    let all = std::fs::read_dir("/proc").unwrap().flatten();
    all.filter_map(|one| one.file_name().to_str()?.parse().ok())
        .filter(|pid: &i32| {
            let block = std::fs::read(format!("/proc/{pid}/environ")).unwrap_or_default();
            block
                .split(|byte| *byte == 0)
                .any(|one| one == marked.as_bytes())
        })
        .map(nix::unistd::Pid::from_raw)
        .collect()
}

/// A turn that goes on starting others, each in a session of its own, leaves none of them behind
/// as its channel ends, whatever the whole of it was sent just before.
#[cfg(target_os = "linux")]
#[test]
fn a_turn_signaled_whole_as_its_channel_ends_leaves_nothing() {
    let node = Node::new("harness");
    for round in 0..4 {
        let marked = format!("LEFT_BY_A_TURN=of-{}-{round}", node.pid);
        let script = format!(
            "export {marked}; exec python3 -u -c '
import subprocess, time
print(\"up\")
while True:
    subprocess.Popen([\"sleep\", \"300\"], start_new_session=True)
    time.sleep(.01)
'"
        );
        let mut channel = node.channel();
        channel.turn("one", &script, json!({"callbacks": true}));
        channel.wrote("one", "up\n");
        std::thread::sleep(Duration::from_millis(200));
        assert!(started_with(&marked).len() > 1);
        for _ in 0..3 {
            let params = json!({"turn": "one", "sig": libc::SIGCONT, "tree": true});
            channel.ask("turn.signal", params);
        }
        drop(channel);
        let gone = waits(Duration::from_secs(10), || started_with(&marked).is_empty());
        // No others come of these.
        let left = started_with(&marked);
        for pid in &left {
            let _ = nix::sys::signal::kill(*pid, nix::sys::signal::SIGKILL);
        }
        assert!(gone, "{} are left in round {round}", left.len());
    }
}

/// A tunnel whose far side reads nothing ends at once with its scope or its channel, and what
/// was sent to one that reads comes to it first.
#[cfg(target_os = "linux")]
#[test]
fn a_tunnel_nobody_reads_ends_with_its_scope() {
    use std::io::Read as _;

    let node = Node::new("work");
    let far = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let port = far.local_addr().unwrap().port();
    let lots = STANDARD.encode(vec![b'x'; 1 << 20]);
    let opens = |channel: &mut Channel| {
        let asked = json!({"scope": "s", "host": "127.0.0.1", "port": port});
        let tunnel = channel.ok("tunnel.open", asked)["tunnel"].clone();
        (tunnel, far.accept().unwrap().0)
    };
    for closes in ["the scope", "the channel"] {
        let mut channel = node.working();
        let (tunnel, _unread) = opens(&mut channel);
        for _ in 0..16 {
            channel.ok("tunnel.send", json!({"tunnel": tunnel, "data": lots}));
        }
        let (tunnel, mut read) = opens(&mut channel);
        channel.ok(
            "tunnel.send",
            json!({"tunnel": tunnel, "data": STANDARD.encode("all of it")}),
        );
        std::thread::sleep(Duration::from_millis(500));
        assert!(node.threads("exchange-tunnel") > 0);
        if closes == "the scope" {
            channel.ok("scope.close", json!({"scope": "s"}));
        } else {
            drop(channel);
        }
        let gone = || node.threads("exchange-tunnel") + node.threads("tunnel-") == 0;
        assert!(waits(Duration::from_secs(20), gone), "it outlived {closes}");
        let mut came = String::new();
        read.read_to_string(&mut came).unwrap();
        assert_eq!(came, "all of it");
    }
}

/// A tunnel that is given up with its scope, for its far side took nothing for too long, is reset,
/// so that what came is not taken for the whole; one whose far side only took its time has it all,
/// and then the end.
#[cfg(target_os = "linux")]
#[test]
fn a_tunnel_given_up_is_reset() {
    use std::io::{ErrorKind, Read as _};

    const SENT: usize = 6 << 20;

    let node = Node::new("work");
    let far = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let port = far.local_addr().unwrap().port();
    let mut channel = node.working();
    let [mut slow, mut stalled] = [(); 2].map(|()| {
        let asked = json!({"scope": "s", "host": "127.0.0.1", "port": port});
        let tunnel = channel.ok("tunnel.open", asked)["tunnel"].clone();
        let side = far.accept().unwrap().0;
        // What is sent to one that is only just open is sent otherwise.
        std::thread::sleep(Duration::from_millis(300));
        let lots = STANDARD.encode(vec![b'x'; SENT]);
        channel.ok(
            "tunnel.send",
            json!({"tunnel": tunnel, "data": lots, "eof": true}),
        );
        side
    });
    channel.ok("scope.close", json!({"scope": "s"}));
    std::thread::sleep(Duration::from_secs(2));
    let mut came = Vec::new();
    slow.read_to_end(&mut came).unwrap();
    assert_eq!(came.len(), SENT);
    let gone = || node.threads("exchange-tunnel") + node.threads("tunnel-") == 0;
    assert!(waits(Duration::from_secs(20), gone));
    came.clear();
    let end = stalled.read_to_end(&mut came).map_err(|why| why.kind());
    assert_eq!(end, Err(ErrorKind::ConnectionReset), "{}", came.len());
    assert!(came.len() < SENT);
}

/// A tunnel that is given up is closed though its far side goes on writing, and what that writes
/// is told no more.
#[cfg(target_os = "linux")]
#[test]
fn a_tunnel_given_up_is_closed_while_its_far_side_writes() {
    let node = Node::new("work");
    let far = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let port = far.local_addr().unwrap().port();
    let mut channel = node.working();
    let asked = json!({"scope": "s", "host": "127.0.0.1", "port": port});
    let tunnel = channel.ok("tunnel.open", asked)["tunnel"].clone();
    let mut side = far.accept().unwrap().0;
    // Reads nothing.
    let writes = std::thread::spawn(move || while side.write_all(&[b'x'; 1 << 16]).is_ok() {});
    let lots = STANDARD.encode(vec![b'x'; 6 << 20]);
    channel.ask("tunnel.send", json!({"tunnel": tunnel, "data": lots}));
    channel.ask("scope.close", json!({"scope": "s"}));
    let until = Instant::now() + Duration::from_secs(20);
    // Slower than it writes, so that there is always more to read.
    while channel.hears()["params"]["eof"] != true {
        assert!(Instant::now() < until, "it is still there");
        std::thread::sleep(Duration::from_millis(25));
    }
    writes.join().unwrap();
    let gone = || node.threads("exchange-tunnel") + node.threads("tunnel-") == 0;
    assert!(waits(Duration::from_secs(5), gone));
}

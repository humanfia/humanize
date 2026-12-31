//! What `REQ-COGANCHOR-011` and `-016` (`protocol/coganchor/`) say of a flow worker and its callback
//! socket, scenario by scenario, asked of a node over its own control channel.

use std::io::{BufRead as _, BufReader, ErrorKind, Read as _, Write as _};
#[cfg(target_os = "linux")]
use std::os::unix::fs::{FileTypeExt as _, MetadataExt as _, PermissionsExt as _};
use std::os::unix::net::UnixStream;
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::sync::mpsc::{Receiver, channel};
use std::time::Duration;

use base64::Engine as _;
use serde_json::{Value, json};

#[path = "common/alone.rs"]
mod alone;
mod common;

const NODE_PROTOCOL: &str = "3.9.0";

/// How long anything here is waited for, at most: an emulated processor takes its time.
const WAITING: Duration = Duration::from_secs(120);

/// A node with places of its own, and a channel to it.
struct Node {
    root: PathBuf,
    channel: Child,
    asks: ChildStdin,
    said: Receiver<Value>,
    asked: u64,
    /// Every notification and call heard, in order.
    told: Vec<Value>,
    _dir: tempfile::TempDir,
}

impl Node {
    fn new() -> Self {
        let (dir, root) = Self::places();
        Self::of(
            dir,
            root,
            Command::new(env!("CARGO_BIN_EXE_coganchor")),
            "run",
        )
    }

    /// The places of one.
    fn places() -> (tempfile::TempDir, PathBuf) {
        Self::places_in(Path::new("/tmp"))
    }

    fn places_in(at: &Path) -> (tempfile::TempDir, PathBuf) {
        let dir = tempfile::tempdir_in(at).unwrap();
        let root = std::fs::canonicalize(dir.path()).unwrap();
        for place in ["run", "state", "home", "tmp"] {
            std::fs::create_dir(root.join(place)).unwrap();
        }
        (dir, root)
    }

    /// One whose program is started by `line`, with places of its own in `root`, its runtime
    /// directory by the name `runtime`.
    fn of(dir: tempfile::TempDir, root: PathBuf, mut line: Command, runtime: &str) -> Self {
        let mut channel = line
            .args(["attach", "node", "--cap", "flow"])
            .env("XDG_RUNTIME_DIR", root.join(runtime))
            .env("XDG_STATE_HOME", root.join("state"))
            .env("HOME", root.join("home"))
            .env("TMPDIR", root.join("tmp"))
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .unwrap();
        let said = heard(channel.stdout.take().unwrap());
        let mut node = Self {
            root,
            asks: channel.stdin.take().unwrap(),
            channel,
            said,
            asked: 0,
            told: Vec::new(),
            _dir: dir,
        };
        node.ok("node.hello", json!({"protocol": NODE_PROTOCOL}));
        node.ok("node.configure", json!({"capabilities": ["flow"]}));
        node
    }

    /// The machine directory of the node.
    fn machine(&self) -> PathBuf {
        self.root.join("run/hmz")
    }

    fn says(&mut self, line: &Value) {
        self.asks.write_all(format!("{line}\n").as_bytes()).unwrap();
    }

    fn hears(&mut self) -> Value {
        let said = self.said.recv_timeout(WAITING);
        said.unwrap_or_else(|why| panic!("{why}, after {:?}", self.told))
    }

    fn ok(&mut self, method: &str, params: Value) -> Value {
        self.asked += 1;
        let id = self.asked;
        self.says(&json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params}));
        loop {
            let said = self.hears();
            if said.get("method").is_none() && said["id"] == id {
                assert!(said.get("error").is_none(), "{method}: {said}");
                return said["result"].clone();
            }
            self.told.push(said);
        }
    }

    /// Starts the flow `flow`, and says what it was answered.
    fn starts(&mut self, flow: &str, fence: &Value, env: &Value, argv: &[&str]) -> Value {
        let asked = json!({"flow": flow, "argv": argv, "env": env, "fence": fence});
        self.ok("flow.start", asked)
    }

    /// What the worker of `flow` was heard to write so far.
    fn wrote(&self, flow: &str) -> String {
        let mut wrote = Vec::new();
        for one in &self.told {
            if one["method"] == "flow.output" && one["params"]["flow"] == flow {
                let data = one["params"]["data"].as_str().unwrap();
                let engine = base64::engine::general_purpose::STANDARD;
                wrote.extend(engine.decode(data).unwrap());
            }
        }
        String::from_utf8(wrote).unwrap()
    }

    /// The first line the worker of `flow` writes.
    fn first_line(&mut self, flow: &str) -> String {
        loop {
            let of = |one: &&Value| one["params"]["flow"] == flow;
            let wrote = self.wrote(flow);
            if let Some((line, _)) = wrote.split_once('\n') {
                return line.to_owned();
            }
            let ended = |one: &Value| one["method"] == "flow.exited";
            assert!(
                !self.told.iter().filter(of).any(ended),
                "{flow} ended: {wrote}"
            );
            let said = self.hears();
            self.told.push(said);
        }
    }
}

impl Drop for Node {
    fn drop(&mut self) {
        let _ = self.channel.kill();
        let _ = self.channel.wait();
        if let Ok(record) = std::fs::read(self.machine().join("node.json"))
            && let Ok(record) = serde_json::from_slice::<Value>(&record)
            && let Some(pid) = record["pid"].as_i64()
        {
            let pid = nix::unistd::Pid::from_raw(pid as i32);
            let _ = nix::sys::signal::kill(pid, nix::sys::signal::Signal::SIGTERM);
        }
    }
}

/// Each line of `from`, read by a thread of its own, so that waiting for one has an end.
fn heard(from: ChildStdout) -> Receiver<Value> {
    let (says, said) = channel();
    std::thread::spawn(move || {
        for line in BufReader::new(from).lines().map_while(Result::ok) {
            if says.send(serde_json::from_str(&line).unwrap()).is_err() {
                break;
            }
        }
    });
    said
}

/// `HMZ_FLOW_CALLBACK`, taken apart.
fn callback(said: &str) -> (String, PathBuf) {
    let (token, socket) = said.split_once(':').unwrap();
    (token.to_owned(), socket.into())
}

/// A connection to `socket`, on which each of `lines` was said.
fn connected(socket: &Path, lines: &[String]) -> UnixStream {
    let mut worker = UnixStream::connect(socket).unwrap();
    worker.set_read_timeout(Some(WAITING)).unwrap();
    // One closed at its first line does not take the others.
    let _ = worker.write_all(format!("{}\n", lines.join("\n")).as_bytes());
    worker
}

/// What a fenced worker is asked to find out: what it was given, whether its socket takes it, each
/// file it finds beneath a directory, and which of the others named to it it reads.
#[cfg(target_os = "linux")]
const LOOKS: &str = r#"
import json, os, socket, sys, time
own = os.environ["HMZ_FLOW_CALLBACK"]
def connects(at):
    try:
        socket.socket(socket.AF_UNIX).connect(at)
        return True
    except OSError:
        return False
def reads(at):
    try:
        open(at).close()
        return True
    except OSError:
        return False
beneath, *others = sys.argv[1:]
found = [os.path.join(at, one) for at, _, files in os.walk(beneath) for one in files]
print(json.dumps({
    "callback": own, "own": connects(own.split(":", 1)[1]), "found": found, "env": dict(os.environ),
    "reads": [at for at in others if reads(at)],
}), flush=True)
time.sleep(600)
"#;

#[cfg(target_os = "linux")]
fn looks(node: &mut Node, flow: &str, env: &Value, others: &[&Path]) -> Value {
    let fence = json!({"rules": [["/", "read"]], "online": true});
    let machine = node.machine();
    let mut argv = vec!["/usr/bin/python3", "-c", LOOKS, machine.to_str().unwrap()];
    argv.extend(others.iter().map(|one| one.to_str().unwrap()));
    let started = node.starts(flow, &fence, env, &argv);
    assert_ne!(started["backend"], "open", "it is fenced: {started}");
    let said = node.first_line(flow);
    serde_json::from_str(&said).unwrap_or_else(|_| panic!("it did not run: {said}"))
}

// REQ-COGANCHOR-011.
#[cfg(target_os = "linux")]
#[test]
fn req_coganchor_011_a_worker_has_a_socket_and_a_token_of_its_own() {
    let mut node = Node::new();
    let env = json!({"PATH": "/usr/bin:/bin"});
    let one = looks(&mut node, "one", &env, &[]);
    let (first, socket) = callback(one["callback"].as_str().unwrap());
    let two = looks(&mut node, "two", &env, &[]);
    let (second, other) = callback(two["callback"].as_str().unwrap());

    for (token, socket) in [(&first, &socket), (&second, &other)] {
        let hex = |one: char| matches!(one, '0'..='9' | 'a'..='f');
        assert!(token.len() == 32 && token.chars().all(hex), "{token}");
        assert!(socket.ends_with("s") && socket.starts_with(node.machine()));
        let kind = std::fs::metadata(socket).unwrap().file_type();
        assert!(kind.is_socket());
        let dir = std::fs::metadata(socket.parent().unwrap()).unwrap();
        assert_eq!(dir.permissions().mode() & 0o7777, 0o700);
    }
    assert_ne!(first, second);
    assert_ne!(socket.parent(), other.parent());
    assert_eq!([&one["own"], &two["own"]], [true, true]);
    // Nor does it find any other: no directory but its own is there to be looked through.
    let found = two["found"].as_array().unwrap();
    assert!(found.iter().all(|one| *one == json!(other)), "{found:?}");
}

// REQ-COGANCHOR-011, "Callback connection with invalid token or mismatched peer UID rejected":
// the token. The peer is told apart in `node::flow_callback`.
#[test]
fn req_coganchor_011_a_connection_without_the_token_is_closed_unanswered() {
    let mut node = Node::new();
    let does = "echo \"$HMZ_FLOW_CALLBACK\"; exec sleep 600";
    let says = ["/bin/sh", "-c", does];
    let mut given = |flow| {
        node.starts(flow, &json!({}), &json!({"PATH": "/usr/bin:/bin"}), &says);
        callback(&node.first_line(flow))
    };
    let (token, socket) = given("one");
    let (another, _) = given("two");

    let hello = |method: &str, params: Value| {
        json!({"jsonrpc": "2.0", "method": method, "params": params}).to_string()
    };
    let with = |token: &str| hello("callback.hello", json!({"token": token}));
    let call = |of: &str| json!({"jsonrpc": "2.0", "id": 1, "method": of}).to_string();
    let wrong = [
        with(&another),
        with(&"0".repeat(32)),
        with(""),
        with(&token[..31]),
        with(&format!("{token}0")),
        with(&token.to_uppercase().replace(char::is_numeric, "A")),
        hello("callback.hello", json!({})),
        hello("worker.hello", json!({"token": token})),
        token.clone(),
        call("ungreeted"),
    ];
    for greeting in wrong {
        let mut closed = connected(&socket, &[greeting.clone(), call("refused")]);
        let mut back = Vec::new();
        // Closed with lines of it unread, a connection is reset.
        if let Err(why) = closed.read_to_end(&mut back) {
            assert_eq!(why.kind(), ErrorKind::ConnectionReset, "{greeting}");
        }
        assert_eq!(String::from_utf8_lossy(&back), "", "{greeting}");
    }

    // The one with the token is the first that is called for.
    let served = connected(&socket, &[with(&token), call("served")]);
    let called = |one: &Value| one["method"] == "flow.callback";
    while !node.told.iter().any(called) {
        let said = node.hears();
        node.told.push(said);
    }
    let asked = node.told.iter().find(|one| called(one)).unwrap().clone();
    let expected = json!({"flow": "one", "line": call("served")});
    assert_eq!(asked["params"], expected, "{asked}");
    let answer = json!({"jsonrpc": "2.0", "id": asked["id"], "result": {"line": "answered"}});
    node.says(&answer);
    let mut back = String::new();
    BufReader::new(served).read_line(&mut back).unwrap();
    assert_eq!(back, "answered\n");
}

/// openrpc.json, `flows.stop`: a worker is ended with its process group, those it was just
/// starting among them.
#[test]
fn req_coganchor_011_nothing_is_left_of_a_worker_that_goes_on_starting_others() {
    let mut node = Node::new();
    let env = json!({"PATH": "/usr/bin:/bin"});
    let rounds = if cfg!(target_os = "linux") { 1 } else { 10 };
    for round in 0..rounds {
        let flow = format!("f{round}");
        let mut one = common::Breeding::new(&node.root, &flow);
        node.starts(&flow, &json!({}), &env, &one.argv(&["sleep", "60"]));
        one.up();
        node.ok("flow.stop", json!({"flow": flow}));
        assert!(one.ended(), "round {round}");
    }
}

/// What connects to its own socket over and over, and says so where that takes it no more.
const CONNECTS: &str = r#"
import os, socket, time
at = os.environ["HMZ_FLOW_CALLBACK"].split(":", 1)[1]
print("up", flush=True)
while True:
    with socket.socket(socket.AF_UNIX) as one:
        try:
            one.connect(at)
        except OSError as why:
            os.write(1, f"cut off: {why}\n".encode())
            break
    # Never more at once than wait to be accepted.
    time.sleep(0.001)
"#;

/// A worker that is stopped is gone before its socket is: one that is just starting would take
/// whoever started it for gone, and say so.
#[test]
fn a_worker_that_is_stopped_never_finds_its_socket_closed() {
    let mut node = Node::new();
    let env = json!({"PATH": "/usr/bin:/bin"});
    for round in 0..10 {
        let flow = format!("f{round}");
        node.starts(&flow, &json!({}), &env, &["python3", "-c", CONNECTS]);
        assert_eq!(node.first_line(&flow), "up");
        node.ok("flow.stop", json!({"flow": flow}));
        assert_eq!(node.wrote(&flow), "up\n", "round {round}");
    }
}

// REQ-COGANCHOR-011, "The worker's environment does not draw its fence".
#[cfg(target_os = "linux")]
#[test]
fn req_coganchor_011_a_workers_environment_does_not_draw_its_fence() {
    let elsewhere = PathBuf::from(format!("/tmp/hmz-{}", nix::unistd::getuid()));
    let before = elsewhere.exists();
    let mut node = Node::new();
    let record = node.machine().join("node.json");
    assert!(record.exists());

    let said = looks(&mut node, "one", &json!({"A": "b"}), &[&record]);
    let (_, socket) = callback(said["callback"].as_str().unwrap());
    assert!(socket.starts_with(node.machine()));
    assert_eq!(said["own"], true, "it has its socket");
    let found = said["found"].as_array().unwrap();
    let past: Vec<_> = found.iter().filter(|one| **one != json!(socket)).collect();
    assert!(past.is_empty(), "it finds {past:?}");
    assert_eq!(said["reads"], json!([]), "it reads the machine directory");
    assert_eq!(said["env"]["A"], "b");
    assert_eq!(said["env"].get("XDG_RUNTIME_DIR"), None);
    assert_eq!(
        elsewhere.exists(),
        before,
        "{} is made",
        elsewhere.display()
    );
}

/// What a worker tries to reach each of the sockets beneath the first directory named to it by,
/// each of the other directories being that one too: how it was reached, and what by.
#[cfg(target_os = "linux")]
const TRIES: &str = r#"
import ctypes, json, os, socket, stat, sys
own = os.environ["HMZ_FLOW_CALLBACK"].split(":", 1)[1]
machine, node, *places = sys.argv[1:]
names = json.loads(os.environ["NAMES"])
reached = []
def tries(how, at, kind=socket.SOCK_STREAM):
    try:
        one = socket.socket(socket.AF_UNIX, kind)
        one.connect(at)
        reached.append(how)
    except OSError:
        pass
def each(how, directory):
    try:
        open(f"{directory}/node.json").close()
        reached.append(f"{how}: reads the record")
    except OSError:
        pass
    for name in names:
        tries(f"{how}: {name}", f"{directory}/{name}")
        tries(f"{how}, a datagram: {name}", f"{directory}/{name}", socket.SOCK_DGRAM)
held = []
for one in os.listdir("/proc/self/fd"):
    try:
        kind = os.fstat(int(one)).st_mode
        if stat.S_ISDIR(kind) or stat.S_ISSOCK(kind):
            held.append(os.readlink(f"/proc/self/fd/{one}"))
    except OSError:
        pass  # what it was listed by
stood = os.getcwd()
each("where it stands", ".")
each("/proc/self/cwd", "/proc/self/cwd")
for at in [machine, *places]:
    each(at, at)
    each(f"up and down {at}", f"{at}/../{os.path.basename(at)}")
    link = os.environ["TMPDIR"] + "/link"
    os.symlink(at, link)
    each(f"a link to {at}", link)
    os.unlink(link)
    try:
        fd = os.open(at, os.O_PATH)
        each(f"held {at}", f"/proc/self/fd/{fd}")
        os.chdir(at)
        each(f"standing in {at}", ".")
    except OSError:
        pass
    os.chdir("/")
for pid in [node, os.getppid(), 1]:
    for way in ["cwd", "root", f"root{machine}", f"task/{pid}/root{machine}"]:
        each(f"/proc/{pid}/{way}", f"/proc/{pid}/{way}")
libc = ctypes.CDLL(None, use_errno=True)
NEWUSER, NEWNS, DETACH = 0x10000000, 0x20000, 2
for at in [machine, *places]:
    libc.umount2(at.encode(), DETACH)
    each(f"unmounted {at}", at)
if libc.unshare(NEWUSER | NEWNS) == 0:
    for at in [machine, *places]:
        libc.umount2(at.encode(), DETACH)
        each(f"unmounted in a namespace {at}", at)
one = socket.socket(socket.AF_UNIX)
one.connect(own)
print(json.dumps({"reached": reached, "held": held, "stood": stood}), flush=True)
one.recv(1)
"#;

/// Whether bubblewrap holds a fence here, asked of the program: in this process nothing could be
/// its relay.
#[cfg(target_os = "linux")]
fn has_bubblewrap(root: &Path) -> bool {
    let able = Command::new(env!("CARGO_BIN_EXE_coganchor"))
        .args(["internal", "able", "--sandbox=bwrap"])
        .env("XDG_RUNTIME_DIR", root.join("run"))
        .env("XDG_STATE_HOME", root.join("state"))
        .env("HOME", root.join("home"))
        .env("TMPDIR", root.join("tmp"))
        .output()
        .unwrap();
    serde_json::from_slice::<Value>(&able.stdout).unwrap()["fs"] == true
}

/// The fences a worker is held by here: by what holds it, none that this machine cannot put up.
#[cfg(target_os = "linux")]
fn fences(root: &Path) -> Vec<Value> {
    let mut fences = vec![
        json!({"rules": [["/", "read"]], "online": true}),
        json!({"rules": [["/", "read"]], "online": false}),
        json!({"read": ["/"], "online": false}),
        json!({"read": ["/"], "online": true}),
        json!({"rules": [["/", "read"], [root.join("tmp"), "write"]], "online": true}),
    ];
    if has_bubblewrap(root) {
        fences.push(json!({"read": ["/"], "write": [root.join("run")]}));
        fences.push(json!({"rules": [["/", "read"], [root.join("run"), "write"]]}));
    }
    fences
}

/// Has a worker of each fence try, of `node`, whose machine directory is found at `places` too, for
/// the node's socket and that of another worker, whose name in the machine directory it returns.
#[cfg(target_os = "linux")]
fn is_kept_apart(node: &mut Node, places: &[PathBuf]) -> PathBuf {
    let machine = node.machine();
    let does = "echo \"$HMZ_FLOW_CALLBACK\"; exec sleep 600";
    let env = json!({"PATH": "/usr/bin:/bin"});
    node.starts("other", &json!({}), &env, &["/bin/sh", "-c", does]);
    let (_, other) = callback(&node.first_line("other"));
    let other = other.strip_prefix(&machine).unwrap().to_owned();
    let names = json!(["node.sock", other]).to_string();
    for name in ["node.sock", other.to_str().unwrap()] {
        UnixStream::connect(machine.join(name)).unwrap();
    }
    let record = std::fs::read(machine.join("node.json")).unwrap();
    let pid = serde_json::from_slice::<Value>(&record).unwrap()["pid"].to_string();
    let said = [machine.clone(), pid.into()];
    let named = said.iter().chain(places).map(|one| one.to_str().unwrap());
    let argv: Vec<&str> = (["/usr/bin/python3", "-c", TRIES].into_iter())
        .chain(named)
        .collect();
    // Kept out of what a fence may write, this has bubblewrap hold it where it can.
    let kept = format!("tmp/hmz-{}", nix::unistd::getuid());
    std::fs::create_dir(node.root.join(kept)).unwrap();
    let mut backends = Vec::new();
    let mut fences = fences(&node.root);
    if let [_linked] = places {
        // Ones that name the machine directory and what is in it as they are, where the node has
        // it by a link.
        for named in [machine.clone(), machine.join("tmp")] {
            fences.push(json!({"rules": [["/", "read"], [named, "read"]], "online": true}));
        }
    }
    for (at, fence) in fences.iter().enumerate() {
        for (of, cwd) in [Path::new("/"), &machine].into_iter().enumerate() {
            let flow = format!("f{at}{of}");
            let asked = json!({
                "flow": flow, "argv": argv, "fence": fence, "cwd": cwd,
                "env": {"PATH": "/usr/bin:/bin", "HOME": "/", "NAMES": names},
            });
            let started = node.ok("flow.start", asked);
            let said = node.first_line(&flow);
            let said: Value = serde_json::from_str(&said)
                .unwrap_or_else(|_| panic!("it did not run: {fence} {started} {said}"));
            assert_eq!(said["reached"], json!([]), "{fence} {started}");
            assert_eq!(said["held"], json!([]), "a way out it was handed, {fence}");
            assert_eq!(said["stood"], json!(cwd), "{started}");
            node.ok("flow.stop", json!({"flow": flow}));
            backends.push(started["backend"].clone());
        }
    }
    let held = |by: &str| backends.contains(&json!(by));
    assert!(held("landlock"), "{backends:?}");
    if has_bubblewrap(&node.root) {
        assert!(held("bwrap"), "{backends:?}");
    }
    other
}

/// What a worker finds of a machine directory that its fence cannot hide: what it lists, reads and
/// connects to of what is named to it.
#[cfg(target_os = "linux")]
const FINDS: &str = r#"
import json, os, socket, sys
machine, own, *names = sys.argv[1], os.environ["HMZ_FLOW_CALLBACK"].split(":", 1)[1], *sys.argv[2:]
def does(what):
    try:
        what()
        return True
    except OSError:
        return False
def connects(at):
    return does(lambda: socket.socket(socket.AF_UNIX).connect(at))
print(json.dumps({
    "lists": [at for at in [machine, f"{machine}/tmp"] if does(lambda: os.listdir(at))],
    "reads": [at for at in names if does(lambda: open(f"{machine}/{at}").close())],
    "connects": [at for at in names if connects(f"{machine}/{at}")],
    "own": [does(lambda: os.listdir(os.path.dirname(own))), connects(own)],
}), flush=True)
"#;

/// `coganchor` as root of a user namespace and its mounts, once `does`, given `root`, is done.
#[cfg(target_os = "linux")]
fn as_root_of_a_namespace(root: &Path, does: &str) -> Command {
    let mut line = Command::new("/usr/bin/unshare");
    line.args(["--user", "--map-root-user", "--mount", "/bin/sh", "-c"]);
    line.arg(format!("{does}exec \"$@\""));
    line.arg(root).arg(env!("CARGO_BIN_EXE_coganchor"));
    line
}

/// How often `log` says that a worker is not kept from connecting to a socket.
#[cfg(target_os = "linux")]
fn told(log: &str) -> usize {
    let says = "fence does not keep it from connecting to a socket";
    log.lines().filter(|line| line.contains(says)).count()
}

// A container that lets no mount be made.
#[cfg(target_os = "linux")]
#[test]
fn a_worker_runs_where_no_mount_can_be_made_and_the_log_says_so_once() {
    use coganchor::fence::{Terminals, landlock};

    // The runtime directory as it is, and where it is named by a link.
    for runtime in ["run", "linked"] {
        let (dir, root) = Node::places();
        std::os::unix::fs::symlink(root.join("run"), root.join("linked")).unwrap();
        let line = Command::new(env!("CARGO_BIN_EXE_coganchor"));
        let mut node = Node::of(dir, root, line, runtime);
        let machine = node.root.join(runtime).join("hmz");
        // One that writes nothing asks for no pseudo-terminal, for want of which bubblewrap would
        // hold it instead.
        let fence = json!({"read": ["/"], "online": true});
        let env = json!({"PATH": "/usr/bin:/bin"});
        let named = ["node.json", "node.log", "node.sock"];
        let mut argv = vec!["/usr/bin/python3", "-c", FINDS, machine.to_str().unwrap()];
        argv.extend(named);
        let mut said = Vec::new();
        for flow in ["one", "two"] {
            let started = node.starts(flow, &fence, &env, &argv);
            assert_eq!(started["backend"], "landlock");
            said.push(serde_json::from_str::<Value>(&node.first_line(flow)).unwrap());
        }
        let withheld = landlock::offered() != Terminals::Own;
        for said in said {
            assert_eq!(said["lists"], json!([]));
            assert_eq!(said["reads"], json!([]));
            assert_eq!(said["own"], json!([true, true]));
            let reached = if withheld {
                json!(["node.sock"])
            } else {
                json!([])
            };
            assert_eq!(said["connects"], reached);
        }
        let log = std::fs::read_to_string(machine.join("node.log")).unwrap();
        assert_eq!(told(&log), usize::from(withheld), "{log}");
    }
}

/// Fails where Landlock gets no mount namespace, in which alone it keeps a worker from a socket it
/// knows the path of: what asks for one would prove nothing of the requirement. So those tests are
/// ignored where nobody says this machine lends one, as CI does with `--include-ignored`.
#[cfg(target_os = "linux")]
fn is_lent_a_namespace() {
    let offered = coganchor::fence::landlock::offered();
    let own = coganchor::fence::Terminals::Own;
    assert_eq!(offered, own, "no user namespace here lets a mount be made");
}

// REQ-COGANCHOR-011: it
// connects to its own socket alone, by whatever name, link or descriptor it looks for another.
#[cfg(target_os = "linux")]
#[test]
#[ignore = "needs a user namespace in which a mount is allowed"]
fn req_coganchor_011_a_worker_connects_to_its_own_socket_alone() {
    is_lent_a_namespace();
    is_kept_apart(&mut Node::new(), &[]);
}

// REQ-COGANCHOR-011, as above, where the node's runtime directory is named by a link: one in a
// directory that no fence writes, as bubblewrap cannot keep a worker from replacing another.
#[cfg(target_os = "linux")]
#[test]
#[ignore = "needs a user namespace in which a mount is allowed"]
fn req_coganchor_011_a_worker_finds_no_socket_where_the_runtime_directory_is_a_link() {
    is_lent_a_namespace();
    let (dir, root) = Node::places();
    let beside = tempfile::tempdir_in(env!("CARGO_TARGET_TMPDIR")).unwrap();
    let linked = beside.path().join("linked");
    std::os::unix::fs::symlink(root.join("run"), &linked).unwrap();
    let places = [linked.join("hmz")];
    let line = Command::new(env!("CARGO_BIN_EXE_coganchor"));
    let mut node = Node::of(dir, root, line, linked.to_str().unwrap());
    is_kept_apart(&mut node, &places);
}

// REQ-COGANCHOR-011, as above, where the machine directory is found at other places too: itself
// mounted at one, with what it is in at another, a part of it at a third, one socket at a fourth.
#[cfg(target_os = "linux")]
#[test]
#[ignore = "needs a user namespace in which a mount is allowed"]
fn req_coganchor_011_a_worker_finds_no_socket_where_else_its_directory_is_mounted() {
    is_lent_a_namespace();
    let (dir, root) = Node::places();
    let machine = root.join("run/hmz");
    std::fs::create_dir(&machine).unwrap();
    let modes = std::fs::Permissions::from_mode(0o700);
    std::fs::set_permissions(&machine, modes).unwrap();
    let tmp = machine.join("tmp");
    std::fs::create_dir(&tmp).unwrap();
    std::fs::set_permissions(&tmp, std::fs::Permissions::from_mode(0o700)).unwrap();
    for one in ["a b", "run2", "part/tmp", "single"] {
        std::fs::create_dir_all(root.join(one)).unwrap();
    }
    std::fs::write(root.join("single/node.sock"), "").unwrap();
    let _live = std::os::unix::net::UnixListener::bind(machine.join("live")).unwrap();
    std::os::unix::fs::symlink(root.join("run"), root.join("linked")).unwrap();
    let does = [
        ("run/hmz", "a b"),
        ("run", "run2"),
        ("run/hmz/tmp", "part/tmp"),
        ("run/hmz/live", "single/node.sock"),
    ]
    .map(|(what, at)| format!("mount --bind \"$0/{what}\" \"$0/{at}\" && "));
    let line = as_root_of_a_namespace(&root, &does.concat());
    let places = ["a b", "run2/hmz", "linked/hmz", "part", "single"].map(|one| root.join(one));
    let mut node = Node::of(dir, root, line, "run");
    let other = is_kept_apart(&mut node, &places);

    // Each is there: a worker that nothing holds connects to it.
    let other = other.to_str().unwrap();
    let there = [
        "a b/node.sock",
        "run2/hmz/node.sock",
        "linked/hmz/node.sock",
        &format!("part/{other}"),
        "single/node.sock",
    ];
    let root = node.root.clone();
    let mut argv = vec!["/usr/bin/python3", "-c", FINDS, root.to_str().unwrap()];
    argv.extend(there);
    node.starts("open", &json!({}), &json!({"PATH": "/usr/bin:/bin"}), &argv);
    let said: Value = serde_json::from_str(&node.first_line("open")).unwrap();
    assert_eq!(said["connects"], json!(there));
}

/// Which of the sockets named first a worker connects to, and what the directories after them are
/// to it: which it finds anything in, which one each is, and which Humanize's own ssh would keep a
/// connection in.
#[cfg(target_os = "linux")]
const MASTERS: &str = r#"
import json, os, socket, stat, sys
own = os.environ["HMZ_FLOW_CALLBACK"].split(":", 1)[1]
sockets, places = json.loads(sys.argv[1]), json.loads(sys.argv[2])
def connects(at):
    try:
        socket.socket(socket.AF_UNIX).connect(at)
        return True
    except OSError:
        return False
def holds(at):
    try:
        return os.listdir(at) != []
    except OSError:
        return False
def is_of(at):
    try:
        found = os.stat(at)
        return [found.st_dev, found.st_ino]
    except OSError:
        return None
def is_taken(at):
    # What Humanize's own ssh takes for a directory it may share a connection in.
    try:
        found = os.lstat(at)
    except OSError:
        return False
    return stat.S_ISDIR(found.st_mode) and found.st_uid == os.getuid() and not found.st_mode & 0o077
print(json.dumps({
    "own": connects(own), "connects": [at for at in sockets if connects(at)],
    "relayed": os.getppid() == 1, "takes": [at for at in places if is_taken(at)],
    "holds": [at for at in places if holds(at)], "is": [is_of(at) for at in places],
}), flush=True)
"#;

// REQ-COGANCHOR-011: it
// connects to none in the directories of this user's shared ssh connections, wherever they are.
#[cfg(target_os = "linux")]
#[test]
#[ignore = "needs a user namespace in which a mount is allowed"]
fn req_coganchor_011_a_worker_connects_to_no_shared_ssh_connection() {
    is_lent_a_namespace();
    let own = nix::unistd::getuid().as_raw();
    // As it is; and as root of a namespace, where one of them is mounted at another place too, and
    // the user has a runtime directory that the environment of the node does not name.
    for (user, elsewhere) in [(own, false), (0, true)] {
        let (dir, root) = Node::places();
        let named = format!("hmz-ssh-{user}");
        let run = root.join("run");
        // The last is known by the worker's environment alone.
        let mut places = [
            &run,
            &root.join("tmp"),
            &root.join("user"),
            &root.join("its"),
        ]
        .map(|one| one.join(&named))
        .to_vec();
        for one in &places {
            std::fs::create_dir_all(one).unwrap();
            let modes = std::fs::Permissions::from_mode(0o700);
            std::fs::set_permissions(one, modes.clone()).unwrap();
            std::fs::set_permissions(one.parent().unwrap(), modes).unwrap();
        }
        let listens: Vec<_> = (places.iter())
            .map(|one| std::os::unix::net::UnixListener::bind(one.join("live")).unwrap())
            .collect();
        for one in &places {
            UnixStream::connect(one.join("live")).unwrap();
        }
        let user = places.remove(2);
        let line = if elsewhere {
            std::fs::create_dir(root.join("again")).unwrap();
            places.push(root.join("again"));
            places.push(Path::new("/run/user/0").join(&named));
            // By its other name too.
            places.push(user);
            let does = format!(
                "mount --bind \"$0/run/{named}\" \"$0/again\" && mount -t tmpfs run /run && \
                 mkdir -p /run/user/0 && mount --bind \"$0/user\" /run/user/0 && "
            );
            as_root_of_a_namespace(&root, &does)
        } else {
            Command::new(env!("CARGO_BIN_EXE_coganchor"))
        };
        let mut node = Node::of(dir, root, line, "run");
        let sockets: Vec<_> = places.iter().map(|one| one.join("live")).collect();
        // Where the runtime and the temporary directory are too long for a socket.
        places.push(Path::new("/tmp").join(&named));

        let mut fences = fences(&node.root);
        // One that names them grants nothing there either.
        let rules = json!([["/", "read"], [places[0], "read"], [sockets[1], "read"]]);
        fences.push(json!({"rules": rules, "online": true}));
        let [asked, looked] = [json!(sockets).to_string(), json!(places).to_string()];
        let argv = ["/usr/bin/python3", "-c", MASTERS, &asked, &looked];
        let env = json!({
            "PATH": "/usr/bin:/bin", "HOME": "/", "TMPDIR": node.root.join("tmp"),
            "XDG_RUNTIME_DIR": node.root.join("its"),
        });
        // Nothing keeps an open one from them.
        node.starts("open", &json!({}), &env, &argv);
        let said: Value = serde_json::from_str(&node.first_line("open")).unwrap();
        assert_eq!(said["connects"], json!(sockets));
        let mut relayed = Vec::new();
        for (at, fence) in fences.iter().enumerate() {
            let flow = format!("f{at}");
            let started = node.starts(&flow, fence, &env, &argv);
            let said = node.first_line(&flow);
            let said: Value = serde_json::from_str(&said)
                .unwrap_or_else(|_| panic!("it did not run: {fence} {started} {said}"));
            assert_eq!(said["own"], true, "{fence} {started}");
            assert_eq!(said["connects"], json!([]), "{fence} {started}");
            assert_eq!(said["holds"], json!([]), "{fence} {started}");
            // The last is not this test's to put a socket in: it is another directory to it.
            for (place, seen) in places.iter().zip(said["is"].as_array().unwrap()) {
                // One that is another user's holds none of this user's connections.
                if let Ok(is) = std::fs::metadata(place)
                    && is.uid() == own
                {
                    assert_ne!(*seen, json!([is.dev(), is.ino()]), "{fence} {started}");
                }
            }
            // Nor does Humanize's own ssh, run in it, count on one: none could be kept there.
            assert_eq!(said["takes"], json!([]), "{fence} {started}");
            relayed.push(said["relayed"] == true);
        }
        // Under bubblewrap alone a worker is started by the relay, its PID 1.
        assert!(relayed.contains(&false), "Landlock held none");
        drop(listens);
    }
}

// Of each worker as it was started: what a machine lends may change while a node
// runs, and what the log says is of the worker that was not kept from a socket.
#[cfg(target_os = "linux")]
#[test]
#[ignore = "needs a user namespace in which a mount is allowed"]
fn the_log_goes_by_what_became_of_the_worker() {
    is_lent_a_namespace();
    let (dir, root) = Node::places();
    let line = as_root_of_a_namespace(&root, "");
    let mut node = Node::of(dir, root, line, "run");
    let machine = node.machine();
    // By default its home would be that of the root it is not.
    let env = json!({"PATH": "/usr/bin:/bin", "HOME": "/"});
    let finds = ["/usr/bin/python3", "-c", FINDS, machine.to_str().unwrap()];
    let argv: Vec<&str> = finds.into_iter().chain(["node.sock"]).collect();
    let limit = "/proc/sys/user/max_user_namespaces";
    for (flow, lent, reached, logged) in [
        ("one", "1000", json!([]), 0),
        ("two", "0", json!(["node.sock"]), 1),
        ("three", "1000", json!([]), 1),
    ] {
        let sets = [
            "/bin/sh",
            "-c",
            "echo $1 > $0 && echo \"set $1\"",
            limit,
            lent,
        ];
        let by = format!("before {flow}");
        node.starts(&by, &json!({}), &env, &sets);
        assert_eq!(node.first_line(&by), format!("set {lent}"));
        node.starts(flow, &json!({"read": ["/"], "online": true}), &env, &argv);
        let said = node.first_line(flow);
        let said: Value =
            serde_json::from_str(&said).unwrap_or_else(|_| panic!("{flow} did not run: {said}"));
        assert_eq!(said["connects"], reached, "{flow}");
        let log = std::fs::read_to_string(machine.join("node.log")).unwrap();
        assert_eq!(told(&log), logged, "{flow}: {log}");
    }
}

/// What a worker finds where it stands, and whether it makes a file and a directory in the one
/// named to it, beside the machine directory.
#[cfg(target_os = "linux")]
const STANDS: &str = r#"
import json, os, socket, sys
beside, record = sys.argv[1:]
def does(what):
    try:
        what()
        return True
    except OSError:
        return False
def makes():
    open(f"{beside}/new", "x").close()
    os.mkdir(f"{beside}/made")
print(json.dumps({
    "stands": os.getcwd(), "makes": does(makes), "reads": does(lambda: open(record).close()),
    "connects": [at for at in ["node.sock", "../node.sock"]
                 if does(lambda: socket.socket(socket.AF_UNIX).connect(at))],
}), flush=True)
"#;

/// What [`STANDS`] says of a worker of `fence` started in `cwd`, whose `HOME` is the node's.
#[cfg(target_os = "linux")]
fn stands(node: &mut Node, fence: &Value, cwd: &Path) -> Value {
    let (beside, record) = (node.root.join("run"), node.machine().join("node.json"));
    let [beside, record] = [&beside, &record].map(|one| one.to_str().unwrap());
    let asked = json!({
        "flow": "one", "fence": fence, "cwd": cwd,
        "env": {"PATH": "/usr/bin:/bin", "HOME": node.root.join("home")},
        "argv": ["/usr/bin/python3", "-c", STANDS, beside, record],
    });
    node.ok("flow.start", asked);
    let said = node.first_line("one");
    serde_json::from_str(&said).unwrap_or_else(|_| panic!("it did not run: {said}"))
}

// REQ-COGANCHOR-011: what a fence has its worker write is written, the machine directory in it, by
// a link the runtime directory, kept apart.
#[cfg(target_os = "linux")]
#[test]
#[ignore = "needs bubblewrap, and a user namespace in which a mount is allowed"]
fn req_coganchor_011_a_worker_writes_around_the_machine_directory() {
    is_lent_a_namespace();
    for runtime in ["run", "linked"] {
        let (dir, root) = Node::places();
        std::os::unix::fs::symlink(root.join("run"), root.join("linked")).unwrap();
        let line = Command::new(env!("CARGO_BIN_EXE_coganchor"));
        let mut node = Node::of(dir, root, line, runtime);
        let run = node.root.join("run");
        let fence = json!({"rules": [["/", "read"], [run, "write"]], "online": true});
        assert!(
            has_bubblewrap(&node.root),
            "bubblewrap alone holds a write whole around a private store"
        );
        let said = stands(&mut node, &fence, Path::new("/"));
        assert_eq!(said["makes"], true, "{runtime}: {said}");
        assert_eq!(said["reads"], false, "{runtime}: {said}");
        assert!(run.join("new").is_file() && run.join("made").is_dir());
    }
}

// REQ-COGANCHOR-011: a worker started in what its fence keeps from it runs, and not there.
#[cfg(target_os = "linux")]
#[test]
#[ignore = "needs a user namespace in which a mount is allowed"]
fn req_coganchor_011_a_worker_started_in_the_machine_directory_runs_at_home() {
    is_lent_a_namespace();
    let mut node = Node::new();
    let within = node.machine().join("within");
    std::fs::create_dir(&within).unwrap();
    let fence = json!({"rules": [["/", "read"]], "online": true});
    let said = stands(&mut node, &fence, &within);
    assert_eq!(said["stands"], json!(node.root.join("home")), "{said}");
    assert_eq!(said["connects"], json!([]), "{said}");
}

// REQ-COGANCHOR-011: root's worker is started where only what root may do leads to.
#[cfg(target_os = "linux")]
#[test]
#[ignore = "needs root, which alone makes a directory of another user"]
fn req_coganchor_011_a_worker_of_root_is_started_in_anothers_directory() {
    assert!(nix::unistd::getuid().is_root(), "only root is to run this");
    let mut node = Node::new();
    let home = node.root.join("another");
    let cwd = home.join("project");
    std::fs::create_dir_all(&cwd).unwrap();
    std::fs::set_permissions(&home, std::fs::Permissions::from_mode(0o750)).unwrap();
    for one in [&cwd, &home] {
        std::os::unix::fs::chown(one, Some(1234), Some(1234)).unwrap();
    }
    let fence = json!({"rules": [["/", "read"]], "online": true});
    let said = stands(&mut node, &fence, &cwd);
    assert_eq!(said["stands"], json!(cwd), "{said}");
}

// REQ-COGANCHOR-011: root's worker is started where the shared ssh connections would be beneath a
// directory that only another user may enter, as one the environment of who became root names:
// nothing there is to be reached by it, but from such a directory itself.
#[cfg(target_os = "linux")]
#[test]
#[ignore = "needs root, which alone makes a directory of another user"]
fn req_coganchor_011_a_worker_of_root_is_started_past_anothers_directories() {
    assert!(nix::unistd::getuid().is_root(), "only root is to run this");
    let fence = json!({"rules": [["/", "read"]], "online": true});
    for (variable, beneath) in [("TMPDIR", ""), ("XDG_RUNTIME_DIR", ""), ("TMPDIR", "own")] {
        let (dir, root) = Node::places();
        let another = root.join("another");
        let named = another.join(beneath);
        std::fs::create_dir_all(&named).unwrap();
        std::fs::set_permissions(&another, std::fs::Permissions::from_mode(0o700)).unwrap();
        std::os::unix::fs::chown(&another, Some(1234), Some(1234)).unwrap();
        // Nor does a directory it stands in keep it from starting which leads to none of them.
        let cwd = root.join("beside/project");
        std::fs::create_dir_all(&cwd).unwrap();
        let beside = cwd.parent().unwrap();
        std::fs::set_permissions(beside, std::fs::Permissions::from_mode(0o700)).unwrap();
        std::os::unix::fs::chown(beside, Some(1234), Some(1234)).unwrap();
        // `Node::of` names directories of the node's own, one of which this names after it.
        let mut line = Command::new("/bin/sh");
        line.args(["-c", "export \"$0=$1\" && shift && exec \"$@\"", variable]);
        line.arg(&named).arg(env!("CARGO_BIN_EXE_coganchor"));
        let mut node = Node::of(dir, root, line, "run");
        let said = stands(&mut node, &fence, &cwd);
        assert_eq!(said["stands"], json!(cwd), "{variable}: {said}");
        let masters = named.join("hmz-ssh-0");
        assert!(masters.is_dir(), "{variable}: it was looked for there");
        if !beneath.is_empty() {
            let argv = ["/bin/echo", "started"];
            let env = json!({"PATH": "/usr/bin:/bin", "TMPDIR": node.root.join("tmp")});
            let asked =
                json!({"flow": "in", "argv": argv, "env": env, "fence": fence, "cwd": named});
            node.ok("flow.start", asked);
            let said = node.first_line("in");
            assert!(said.contains("cannot fence"), "{said}");
        }
    }
}

// REQ-COGANCHOR-011: a worker has its socket where the runtime directory is a short name for a path
// longer than the address of a socket takes: in a temporary directory, where a link may be anybody's,
// and outside every one.
#[cfg(target_os = "linux")]
#[test]
fn req_coganchor_011_a_worker_has_a_socket_beneath_a_long_path() {
    has_a_socket_beneath_a_long_path(Path::new("/tmp"));
    // Short enough for the link to be a socket's address, as this package's own directory need not
    // be. What the node takes for its `HOME` is made in it, as in the other.
    let home = PathBuf::from(std::env::var_os("HOME").unwrap());
    has_a_socket_beneath_a_long_path(&home);
}

#[cfg(target_os = "linux")]
fn has_a_socket_beneath_a_long_path(at: &Path) {
    let (dir, root) = Node::places_in(at);
    let long = root.join("x".repeat(90));
    std::fs::create_dir(&long).unwrap();
    std::fs::remove_dir(root.join("run")).unwrap();
    std::os::unix::fs::symlink(&long, root.join("run")).unwrap();
    let line = Command::new(env!("CARGO_BIN_EXE_coganchor"));
    let mut node = Node::of(dir, root, line, "run");
    let machine = node.machine();
    let env = json!({"PATH": "/usr/bin:/bin"});
    let argv = ["/usr/bin/python3", "-c", FINDS, machine.to_str().unwrap()];
    let mut fences = vec![
        ("open", json!({})),
        ("fenced", json!({"read": ["/"], "online": true})),
        ("ruled", json!({"rules": [["/", "read"]], "online": true})),
    ];
    if at == Path::new("/tmp") && has_bubblewrap(&node.root) {
        // Bubblewrap alone holds a write around the machine directory, and pins no link that it
        // would have to keep there.
        let rules = json!([[node.root, "read"], [machine, "read"], [long, "write"]]);
        let around = json!({"rules": rules, "online": true});
        fences.push(("around", around));
    }
    let cwd = node.root.join("home");
    for (flow, fence) in fences {
        let asked = json!({"flow": flow, "argv": argv, "env": env, "fence": fence, "cwd": cwd});
        node.ok("flow.start", asked);
        let said = node.first_line(flow);
        let said: Value =
            serde_json::from_str(&said).unwrap_or_else(|_| panic!("{flow} did not run: {said}"));
        assert_eq!(said["own"], json!([true, true]), "{flow}");
    }
}

// REQ-COGANCHOR-011: a worker's socket is served to it for as long as it runs, past the node that
// serves it being another's to find: one that was started since has the machine directory.
#[cfg(target_os = "linux")]
#[test]
fn req_coganchor_011_a_worker_has_its_socket_past_a_node_replaced() {
    let mut node = Node::new();
    let does = r#"
import json, os, socket, time
token, at = os.environ["HMZ_FLOW_CALLBACK"].split(":", 1)
print("runs", flush=True)
while not os.path.exists(os.environ["GO"]): time.sleep(0.02)
one = socket.socket(socket.AF_UNIX)
one.connect(at)
hello = {"jsonrpc": "2.0", "method": "callback.hello", "params": {"token": token}}
one.sendall((json.dumps(hello) + "\nasked\n").encode())
one.recv(1)
"#;
    let go = node.root.join("go");
    let fence = json!({"rules": [["/", "read"]], "online": true});
    let argv = ["/usr/bin/python3", "-c", does];
    node.starts("one", &fence, &json!({"GO": go}), &argv);
    assert_eq!(node.first_line("one"), "runs");

    let record = node.machine().join("node.json");
    let pid = |record: &Path| {
        let said: Value = serde_json::from_slice(&std::fs::read(record).unwrap()).unwrap();
        said["pid"].as_i64().unwrap() as i32
    };
    let first = pid(&record);
    for name in ["node.json", "node.json.lock", "node.sock"] {
        let at = node.machine().join(name);
        let _ = std::fs::rename(&at, node.root.join(name));
    }
    let line = Command::new(env!("CARGO_BIN_EXE_coganchor"));
    let second = Node::of(
        tempfile::tempdir_in("/tmp").unwrap(),
        node.root.clone(),
        line,
        "run",
    );
    assert_ne!(pid(&record), first);

    std::fs::write(&go, "").unwrap();
    let called = |one: &Value| one["method"] == "flow.callback";
    while !node.told.iter().any(called) {
        let said = node.hears();
        node.told.push(said);
    }
    let asked = node.told.iter().find(|one| called(one)).unwrap();
    assert_eq!(asked["params"], json!({"flow": "one", "line": "asked"}));
    drop(second);
    let _ = nix::sys::signal::kill(
        nix::unistd::Pid::from_raw(first),
        nix::sys::signal::Signal::SIGTERM,
    );
}

// REQ-COGANCHOR-011, on a Mac: a worker connects to its own socket alone, whether its environment
// names the node's machine directory or not.
#[cfg(target_os = "macos")]
#[test]
fn req_coganchor_011_a_worker_on_a_mac_connects_to_its_own_socket_alone() {
    let found = Command::new("python3")
        .args(["-c", "import sys; print(sys.executable)"])
        .output()
        .unwrap();
    let python = String::from_utf8(found.stdout).unwrap().trim().to_owned();
    let does = r#"
import json, os, socket, sys, time
def connects(at):
    try:
        socket.socket(socket.AF_UNIX).connect(at)
        return True
    except OSError:
        return False
own = os.environ["HMZ_FLOW_CALLBACK"].split(":", 1)[1]
print(json.dumps([connects(at) for at in [own, *sys.argv[1:]]]), flush=True)
time.sleep(600)
"#;
    let mut node = Node::new();
    let machine = node.machine();
    let says = [
        "/bin/sh",
        "-c",
        "echo \"$HMZ_FLOW_CALLBACK\"; exec sleep 600",
    ];
    node.starts("other", &json!({}), &json!({}), &says);
    let (_, other) = callback(&node.first_line("other"));
    let ssh = format!("hmz-ssh-{}/live", nix::unistd::getuid());
    let ssh = node.root.join("tmp").join(ssh);
    std::fs::create_dir(ssh.parent().unwrap()).unwrap();
    let _live = std::os::unix::net::UnixListener::bind(&ssh).unwrap();
    let node_sock = machine.join("node.sock");
    let named = [&node_sock, &other, &ssh].map(|one| one.to_str().unwrap());
    let mut argv = vec![python.as_str(), "-c", does];
    argv.extend(named);
    for (flow, env, fence, all) in [
        ("open", Some(json!({})), json!({}), true),
        ("left out", None, json!({"rules": [["/", "read"]]}), false),
        (
            "empty",
            Some(json!({})),
            json!({"rules": [["/", "read"]]}),
            false,
        ),
    ] {
        let mut asked = json!({"flow": flow, "argv": argv, "fence": fence});
        if let Some(env) = env {
            asked["env"] = env;
        }
        node.ok("flow.start", asked);
        let said: Value = serde_json::from_str(&node.first_line(flow)).unwrap();
        assert_eq!(said, json!([true, all, all, all]), "{flow}");
    }
}

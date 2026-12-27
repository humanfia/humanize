//! What `REQ-COGANCHOR-011` (`protocol/coganchor/`) says of a flow worker and its callback
//! socket, scenario by scenario, asked of a node over its own control channel.

use std::io::{BufRead as _, BufReader, ErrorKind, Read as _, Write as _};
use std::os::unix::fs::{FileTypeExt as _, PermissionsExt as _};
use std::os::unix::net::UnixStream;
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::sync::mpsc::{Receiver, channel};
use std::time::Duration;

use base64::Engine as _;
use serde_json::{Value, json};

const NODE_PROTOCOL: &str = "3.7.0";

/// How long anything here is waited for.
const WAITING: Duration = Duration::from_secs(30);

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
        let dir = tempfile::tempdir_in("/tmp").unwrap();
        let root = std::fs::canonicalize(dir.path()).unwrap();
        for place in ["run", "state", "home", "tmp"] {
            std::fs::create_dir(root.join(place)).unwrap();
        }
        let mut channel = Command::new(env!("CARGO_BIN_EXE_coganchor"))
            .args(["attach", "node", "--cap", "flow"])
            .env("XDG_RUNTIME_DIR", root.join("run"))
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

    /// The first line the worker of `flow` writes.
    fn first_line(&mut self, flow: &str) -> String {
        loop {
            let of = |one: &&Value| one["params"]["flow"] == flow;
            let mut wrote = Vec::new();
            for one in self.told.iter().filter(of) {
                if one["method"] == "flow.output" {
                    let data = one["params"]["data"].as_str().unwrap();
                    let engine = base64::engine::general_purpose::STANDARD;
                    wrote.extend(engine.decode(data).unwrap());
                }
            }
            let wrote = String::from_utf8(wrote).unwrap();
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

// REQ-COGANCHOR-011, "Flow worker starts inside fence with unique callback socket and token".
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

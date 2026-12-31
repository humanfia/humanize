//! Black-box acceptance and property-based tests for `protocol/coganchor/` machine identity
//! requirements (`REQ-COGANCHOR-005`, `REQ-COGANCHOR-006`, `REQ-COGANCHOR-007`) and invariant
//! (`INV-COGANCHOR-003`).

use std::collections::{HashMap, HashSet};
use std::io::{BufRead, BufReader, Write};
use std::os::unix::net::UnixStream;
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use coganchor::controller::PROTOCOL as CONTROLLER_PROTOCOL;
use coganchor::net::{Secret, psk, secret};
use rand::rngs::StdRng;
use rand::{RngExt, SeedableRng};
use serde_json::{Value, json};
use tokio::io::{AsyncBufReadExt, AsyncWriteExt};
use tokio::net::TcpListener;

#[path = "common/alone.rs"]
mod alone;

const BIN: &str = env!("CARGO_BIN_EXE_coganchor");
const NODE_PROTOCOL: &str = "3.9.0";

// ---------------------------------------------------------------------------
// Black-box helpers for `coganchor attach` and `coganchor controller`
// ---------------------------------------------------------------------------

struct Machine {
    _dir: tempfile::TempDir,
    runtime: PathBuf,
    state: PathBuf,
}

impl Machine {
    fn new() -> Self {
        let dir = tempfile::tempdir_in("/tmp").unwrap();
        let root = std::fs::canonicalize(dir.path()).unwrap();
        let runtime = root.join("run");
        let state = root.join("state");
        std::fs::create_dir_all(&runtime).unwrap();
        std::fs::create_dir_all(&state).unwrap();
        Self {
            _dir: dir,
            runtime,
            state,
        }
    }

    fn hmz(&self) -> PathBuf {
        self.runtime.join("hmz")
    }

    fn attach(&self, kind: &str) -> AttachChannel {
        let mut child = Command::new(BIN)
            .args(["attach", kind, "--idle", "60"])
            .env("XDG_RUNTIME_DIR", &self.runtime)
            .env("XDG_STATE_HOME", &self.state)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .unwrap();
        let stdin = child.stdin.take();
        let stdout = BufReader::new(child.stdout.take().unwrap());
        AttachChannel {
            child,
            stdin,
            stdout,
            next: 1,
        }
    }
}

impl Drop for Machine {
    fn drop(&mut self) {
        for name in ["anchor.json", "cog.json"] {
            if let Ok(raw) = std::fs::read(self.hmz().join(name))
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
}

struct AttachChannel {
    child: Child,
    stdin: Option<ChildStdin>,
    stdout: BufReader<ChildStdout>,
    next: u64,
}

impl AttachChannel {
    fn ok(&mut self, method: &str, params: Value) -> Value {
        let id = self.next;
        self.next += 1;
        let line = json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params});
        let stdin = self.stdin.as_mut().unwrap();
        stdin.write_all(format!("{line}\n").as_bytes()).unwrap();
        stdin.flush().unwrap();
        loop {
            let mut said = String::new();
            assert!(
                self.stdout.read_line(&mut said).unwrap() > 0,
                "channel closed"
            );
            let said: Value = serde_json::from_str(&said).unwrap();
            if said.get("id") == Some(&json!(id)) {
                assert!(said.get("error").is_none(), "{method}: {said}");
                return said["result"].clone();
            }
        }
    }
}

impl Drop for AttachChannel {
    fn drop(&mut self) {
        self.stdin.take();
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

struct StartedController {
    pid: i32,
    socket: PathBuf,
    machine: PathBuf,
}

impl StartedController {
    fn start(dir: &Path, runtime: &Path, state: &Path) -> Self {
        let socket = dir.join("c.sock");
        let record = dir.join("c.json");
        let errors = dir.join(format!("ctrl-{}.err", std::process::id()));
        let mut child = Command::new(BIN)
            .args(["controller", "--log-level=info", "--socket"])
            .arg(&socket)
            .arg("--record")
            .arg(&record)
            .args(["--idle", "60"])
            .env("XDG_RUNTIME_DIR", runtime)
            .env("XDG_STATE_HOME", state)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::from(std::fs::File::create(&errors).unwrap()))
            .spawn()
            .unwrap();
        drop(child.stdin.take());
        let mut line = String::new();
        BufReader::new(child.stdout.take().unwrap())
            .read_line(&mut line)
            .unwrap();
        assert!(
            line.starts_with("listening "),
            "controller failed to start: {line:?}; stderr={}",
            std::fs::read_to_string(&errors).unwrap_or_default()
        );
        let pid: i32 = line
            .trim()
            .strip_prefix("listening ")
            .unwrap()
            .parse()
            .unwrap();
        let _ = child.wait();
        let deadline = Instant::now() + Duration::from_secs(5);
        while !socket.exists() && Instant::now() < deadline {
            std::thread::sleep(Duration::from_millis(10));
        }
        Self {
            pid,
            socket,
            machine: runtime.join("hmz"),
        }
    }
}

impl Drop for StartedController {
    fn drop(&mut self) {
        let mut pids = vec![self.pid];
        for name in ["anchor.json", "cog.json"] {
            if let Ok(raw) = std::fs::read(self.machine.join(name))
                && let Ok(said) = serde_json::from_slice::<Value>(&raw)
                && let Some(pid) = said["pid"].as_i64()
            {
                pids.push(pid as i32);
            }
        }
        for pid in pids {
            let _ = nix::sys::signal::kill(
                nix::unistd::Pid::from_raw(pid),
                nix::sys::signal::Signal::SIGTERM,
            );
        }
    }
}

struct RpcClient {
    reader: BufReader<UnixStream>,
    writer: UnixStream,
    next: u64,
}

impl RpcClient {
    fn connect(socket: &Path) -> Self {
        let stream = UnixStream::connect(socket).unwrap();
        stream
            .set_read_timeout(Some(Duration::from_secs(60)))
            .unwrap();
        let writer = stream.try_clone().unwrap();
        Self {
            reader: BufReader::new(stream),
            writer,
            next: 1,
        }
    }

    fn hello(&mut self) -> Value {
        self.ok(
            "session.hello",
            json!({
                "protocol": CONTROLLER_PROTOCOL,
                "client": {"name": "machine-identity-test", "kind": "cli"}
            }),
        )
    }

    fn ok(&mut self, method: &str, params: Value) -> Value {
        let id = self.next;
        self.next += 1;
        let line = json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params});
        self.writer
            .write_all(format!("{line}\n").as_bytes())
            .unwrap();
        self.writer.flush().unwrap();
        loop {
            let mut said = String::new();
            assert!(
                self.reader.read_line(&mut said).unwrap() > 0,
                "controller socket closed while waiting for {method}"
            );
            let said: Value = serde_json::from_str(&said).unwrap();
            if said.get("id") == Some(&json!(id)) {
                assert!(said.get("error").is_none(), "{method}: {said}");
                return said["result"].clone();
            }
        }
    }
}

// ---------------------------------------------------------------------------
// Black-box TLS-PSK mock anchor node speaking `protocol/coganchor/control.openrpc.json`
// ---------------------------------------------------------------------------

type Reads = Box<dyn tokio::io::AsyncRead + Send + Unpin>;
type Writes = Box<dyn tokio::io::AsyncWrite + Send + Unpin>;

#[derive(Default)]
struct ChannelTracker {
    /// Active connections per `(machine_id, uid)` that have been configured (`node.configure`)
    /// or currently hold open scopes.
    configured_channels: HashMap<(String, u64), HashSet<u64>>,
    /// Open scopes per `(machine_id, uid)`: maps `scope -> channel_id`.
    open_scopes: HashMap<(String, u64), HashMap<String, u64>>,
    /// Distinct channels that ever served `scope.open` per `(machine_id, uid)`.
    channels_with_scopes: HashMap<(String, u64), HashSet<u64>>,
    next_channel: u64,
}

impl ChannelTracker {
    fn next_id(&mut self) -> u64 {
        self.next_channel += 1;
        self.next_channel
    }
}

struct MockAnchor {
    target: String,
    /// What it is reached with, where it listens for itself at a `tcp://` target.
    token: Option<String>,
    /// Where it listens.
    at: String,
    machine_id: String,
    uid: u64,
    _road: Option<tempfile::TempDir>,
    _task: tokio::task::JoinHandle<()>,
}

/// What stands for a command that reaches a machine: `coganchor` is said to be installed there,
/// and attaching carries this end's streams to what listens on the port it was made for.
const ROAD: &str = r#"#!/bin/sh
case "$2:$3" in
  attach:*) exec python3 -c '
import socket, sys, threading
one = socket.create_connection(("127.0.0.1", int(sys.argv[1])))
def inwards():
    while said := sys.stdin.buffer.raw.read(65536):
        one.sendall(said)
    one.shutdown(socket.SHUT_WR)
threading.Thread(target=inwards, daemon=True).start()
while said := one.recv(65536):
    sys.stdout.buffer.raw.write(said)
' PORT ;;
  -c:*uname*) exec "$@" ;;
  *) cat >/dev/null; echo /far/coganchor ;;
esac
"#;

/// The `exec://` target of the machine whose anchor listens at `at`, reached by a script in `dir`.
fn reached(dir: &Path, name: &str, at: &str) -> String {
    use std::os::unix::fs::PermissionsExt as _;
    let script = dir.join(name);
    let port = at.rsplit_once(':').unwrap().1;
    std::fs::write(&script, ROAD.replace("PORT", port)).unwrap();
    std::fs::set_permissions(&script, std::fs::Permissions::from_mode(0o755)).unwrap();
    format!("exec://{name}?argv={}", script.display())
}

impl MockAnchor {
    /// One down a road, as the anchors the controller starts are.
    async fn spawn(
        machine_id: impl Into<String>,
        uid: u64,
        tracker: Arc<Mutex<ChannelTracker>>,
    ) -> Self {
        let mut anchor = Self::made(machine_id, uid, tracker, None).await;
        let road = tempfile::tempdir_in("/tmp").unwrap();
        let name = format!("m{}", anchor.at.rsplit_once(':').unwrap().1);
        anchor.target = reached(road.path(), &name, &anchor.at);
        anchor._road = Some(road);
        anchor
    }

    /// One its owner started, which listens for itself.
    async fn listening(
        machine_id: impl Into<String>,
        uid: u64,
        tracker: Arc<Mutex<ChannelTracker>>,
    ) -> Self {
        Self::made(machine_id, uid, tracker, Some(Secret::generate())).await
    }

    /// What `anchors.open` is asked for one.
    fn asked(&self) -> Value {
        let mut asked = json!({"target": self.target, "exports": []});
        if let Some(token) = &self.token {
            asked["token"] = json!(token);
        }
        asked
    }

    async fn made(
        machine_id: impl Into<String>,
        uid: u64,
        tracker: Arc<Mutex<ChannelTracker>>,
        secret: Option<Secret>,
    ) -> Self {
        let machine_id = machine_id.into();
        let token = secret.as_ref().map(Secret::text);
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let port = listener.local_addr().unwrap().port();
        let at = format!("127.0.0.1:{port}");
        let target = format!("tcp://{at}");
        let mid = machine_id.clone();

        let task = tokio::spawn(async move {
            loop {
                let Ok((tcp, _)) = listener.accept().await else {
                    break;
                };
                let sec = secret.clone();
                let mid = mid.clone();
                let tracker = tracker.clone();
                tokio::spawn(async move {
                    let (read_half, mut write_half) = match sec {
                        None => {
                            let (read, write) = tokio::io::split(tcp);
                            (Box::new(read) as Reads, Box::new(write) as Writes)
                        }
                        Some(sec) => {
                            let found =
                                move |identity: &str| secret::find([("anchor", &sec)], identity);
                            let Ok((stream, _)) = psk::answer(tcp, found).await else {
                                return;
                            };
                            let (read, write) = tokio::io::split(stream);
                            (Box::new(read) as Reads, Box::new(write) as Writes)
                        }
                    };
                    let chan_id = tracker.lock().unwrap().next_id();
                    let key = (mid.clone(), uid);
                    let mut lines = tokio::io::BufReader::new(read_half).lines();
                    while let Ok(Some(line)) = lines.next_line().await {
                        let Ok(req) = serde_json::from_str::<Value>(&line) else {
                            break;
                        };
                        let Some(id) = req.get("id").cloned() else {
                            continue;
                        };
                        let method = req["method"].as_str().unwrap_or("");
                        let params = &req["params"];
                        let result = match method {
                            "node.hello" => json!({
                                "version": "0.0.0",
                                "protocol": NODE_PROTOCOL,
                                "hostname": format!("host-{mid}"),
                                "platform": "linux",
                                "pid": 10000 + chan_id,
                                "role": "anchor",
                                "exports": [],
                                "fence": {"fs": false, "net": false},
                                "machine_id": mid,
                                "uid": uid,
                            }),
                            "node.configure" => {
                                tracker
                                    .lock()
                                    .unwrap()
                                    .configured_channels
                                    .entry(key.clone())
                                    .or_default()
                                    .insert(chan_id);
                                json!({})
                            }
                            "scope.open" => {
                                let scope = params["scope"].as_str().unwrap_or("").to_owned();
                                {
                                    let mut guard = tracker.lock().unwrap();
                                    guard
                                        .open_scopes
                                        .entry(key.clone())
                                        .or_default()
                                        .insert(scope, chan_id);
                                    guard
                                        .channels_with_scopes
                                        .entry(key.clone())
                                        .or_default()
                                        .insert(chan_id);
                                }
                                json!({"exports": []})
                            }
                            "scope.close" => {
                                let scope = params["scope"].as_str().unwrap_or("");
                                if let Some(scopes) =
                                    tracker.lock().unwrap().open_scopes.get_mut(&key)
                                {
                                    scopes.remove(scope);
                                }
                                json!({})
                            }
                            _ => json!({}),
                        };
                        let resp = json!({
                            "jsonrpc": "2.0",
                            "id": id,
                            "result": result,
                        });
                        if write_half
                            .write_all(format!("{resp}\n").as_bytes())
                            .await
                            .is_err()
                        {
                            break;
                        }
                        let _ = write_half.flush().await;
                    }
                    let mut guard = tracker.lock().unwrap();
                    if let Some(chans) = guard.configured_channels.get_mut(&key) {
                        chans.remove(&chan_id);
                    }
                    if let Some(scopes) = guard.open_scopes.get_mut(&key) {
                        scopes.retain(|_, c| *c != chan_id);
                    }
                });
            }
        });

        Self {
            target,
            token,
            at,
            machine_id,
            uid,
            _road: None,
            _task: task,
        }
    }
}

// ---------------------------------------------------------------------------
// REQ-COGANCHOR-005: Node identity reporting in node.hello
// ---------------------------------------------------------------------------

#[test]
fn req_coganchor_005_node_hello_returns_stable_machine_id_and_uid() {
    let machine = Machine::new();
    let expected_uid = u64::from(nix::unistd::geteuid().as_raw());

    let mut ch1 = machine.attach("anchor");
    let hello1 = ch1.ok("node.hello", json!({"protocol": NODE_PROTOCOL}));
    let mid1 = hello1["machine_id"]
        .as_str()
        .expect("REQ-COGANCHOR-005: node.hello must return string machine_id");
    assert!(
        !mid1.is_empty(),
        "REQ-COGANCHOR-005: machine_id must be non-empty"
    );
    assert_eq!(
        hello1["uid"].as_u64(),
        Some(expected_uid),
        "REQ-COGANCHOR-005: uid must match effective OS uid: {hello1}"
    );

    // Second separate control channel on the same host and OS user must return identical identity.
    let mut ch2 = machine.attach("anchor");
    let hello2 = ch2.ok("node.hello", json!({"protocol": NODE_PROTOCOL}));
    assert_eq!(
        hello2["machine_id"].as_str(),
        Some(mid1),
        "REQ-COGANCHOR-005: repeated node.hello calls must return identical machine_id"
    );
    assert_eq!(
        hello2["uid"].as_u64(),
        Some(expected_uid),
        "REQ-COGANCHOR-005: repeated node.hello calls must return identical uid"
    );

    // Cog node on the same machine and OS user must also report identical machine_id and uid.
    let mut cog = machine.attach("cog");
    let cog_hello = cog.ok("node.hello", json!({"protocol": NODE_PROTOCOL}));
    assert_eq!(
        cog_hello["machine_id"].as_str(),
        Some(mid1),
        "REQ-COGANCHOR-005: cog node on same machine/user must report identical machine_id"
    );
    assert_eq!(
        cog_hello["uid"].as_u64(),
        Some(expected_uid),
        "REQ-COGANCHOR-005: cog node must report effective OS uid"
    );
}

// REQ-COGANCHOR-005: nodes started at once where no identity is kept, or a broken one, all tell
// the one that is kept from then on.
#[test]
fn req_coganchor_005_nodes_started_at_once_tell_one_machine_id() {
    for round in 0..40 {
        let dir = tempfile::tempdir_in("/tmp").unwrap();
        let (runtime, state) = (dir.path().join("run"), dir.path().join("state"));
        std::fs::create_dir_all(&runtime).unwrap();
        std::fs::create_dir_all(state.join("hmz")).unwrap();
        let kept = state.join("hmz/machine-id");
        if round % 2 == 1 {
            std::fs::write(&kept, "broken").unwrap();
        }
        let start = || {
            Command::new(BIN)
                .args(["anchor", "--control", "stdio"])
                .env("XDG_RUNTIME_DIR", &runtime)
                .env("XDG_STATE_HOME", &state)
                .env("HOME", dir.path())
                .stdin(Stdio::piped())
                .stdout(Stdio::piped())
                .stderr(Stdio::null())
                .spawn()
                .unwrap()
        };
        let tells = |mut child: Child| {
            let stdin = child.stdin.take();
            let stdout = BufReader::new(child.stdout.take().unwrap());
            let mut node = AttachChannel {
                child,
                stdin,
                stdout,
                next: 1,
            };
            let hello = node.ok("node.hello", json!({"protocol": NODE_PROTOCOL}));
            hello["machine_id"].as_str().unwrap().to_owned()
        };
        let children: Vec<Child> = (0..4).map(|_| start()).collect();
        let mut told: HashSet<String> = children.into_iter().map(tells).collect();
        told.insert(tells(start()));
        assert_eq!(told.len(), 1, "round {round}: {told:?}");
        let kept = std::fs::read_to_string(&kept).unwrap();
        assert!(told.iter().all(|one| one.starts_with(kept.trim())));
        let left = std::fs::read_dir(state.join("hmz")).unwrap().count();
        assert_eq!(left, 1, "round {round}: only machine-id is kept");
    }
}

// ---------------------------------------------------------------------------
// REQ-COGANCHOR-006: Machine identity propagation in controller RPCs
// ---------------------------------------------------------------------------

#[test]
fn req_coganchor_006_controller_propagates_machine_id_and_uid() {
    let machine = Machine::new();
    let ctrl_dir = tempfile::tempdir_in("/tmp").unwrap();
    let work = ctrl_dir.path().join("ws");
    std::fs::create_dir(&work).unwrap();

    // First learn the node's own node.hello identity directly.
    let mut direct = machine.attach("anchor");
    let node_hello = direct.ok("node.hello", json!({"protocol": NODE_PROTOCOL}));
    let expected_mid = node_hello["machine_id"]
        .as_str()
        .expect("node.hello must include machine_id")
        .to_owned();
    let expected_uid = node_hello["uid"]
        .as_u64()
        .expect("node.hello must include uid");
    drop(direct);

    let started = StartedController::start(ctrl_dir.path(), &machine.runtime, &machine.state);
    let mut client = RpcClient::connect(&started.socket);
    client.hello();

    let checked = client.ok("targets.check", json!({"target": "local"}));
    assert_eq!(
        checked["machine_id"].as_str(),
        Some(expected_mid.as_str()),
        "REQ-COGANCHOR-006: targets.check must propagate node.hello machine_id: {checked}"
    );
    assert_eq!(
        checked["uid"].as_u64(),
        Some(expected_uid),
        "REQ-COGANCHOR-006: targets.check must propagate node.hello uid: {checked}"
    );

    let opened = client.ok(
        "anchors.open",
        json!({
            "target": "local",
            "exports": [{"virtual": "/w", "real": work.to_str().unwrap()}]
        }),
    );
    assert!(
        opened["anchor"].as_str().is_some_and(|s| !s.is_empty()),
        "anchors.open must return anchor handle: {opened}"
    );
    assert_eq!(
        opened["machine_id"].as_str(),
        Some(expected_mid.as_str()),
        "REQ-COGANCHOR-006: anchors.open must propagate machine_id: {opened}"
    );
    assert_eq!(
        opened["uid"].as_u64(),
        Some(expected_uid),
        "REQ-COGANCHOR-006: anchors.open must propagate uid: {opened}"
    );
}

// ---------------------------------------------------------------------------
// REQ-COGANCHOR-007: Runtime control-channel deduplication by machine identity
// ---------------------------------------------------------------------------

#[tokio::test]
async fn req_coganchor_007_deduplicates_routes_by_machine_id_and_uid() {
    let machine = Machine::new();
    let ctrl_dir = tempfile::tempdir_in("/tmp").unwrap();
    let tracker = Arc::new(Mutex::new(ChannelTracker::default()));

    // Two distinct routes T1 and T2 resolving to the SAME (machine_id, uid),
    // and a third route T3 resolving to the SAME machine_id but a DIFFERENT uid.
    let n1 = MockAnchor::spawn("mid-shared-host", 1001, tracker.clone()).await;
    let n2 = MockAnchor::spawn("mid-shared-host", 1001, tracker.clone()).await;
    let n3 = MockAnchor::spawn("mid-shared-host", 1002, tracker.clone()).await;

    let started = StartedController::start(ctrl_dir.path(), &machine.runtime, &machine.state);
    let socket = started.socket.clone();

    let (a1, a2, a3) = (n1.asked(), n2.asked(), n3.asked());

    tokio::task::spawn_blocking(move || {
        let mut client = RpcClient::connect(&socket);
        client.hello();

        // Scenario 1: Distinct routes T1 and T2 to same (machine_id, uid) share one pooled channel.
        let o1 = client.ok("anchors.open", a1);
        let o2 = client.ok("anchors.open", a2);
        assert_eq!(o1["machine_id"].as_str(), Some("mid-shared-host"));
        assert_eq!(o1["uid"].as_u64(), Some(1001));
        assert_eq!(o2["machine_id"].as_str(), Some("mid-shared-host"));
        assert_eq!(o2["uid"].as_u64(), Some(1001));

        // Scenario 2: Distinct OS user U2 on same machine_id keeps a separate pooled channel.
        let o3 = client.ok("anchors.open", a3);
        assert_eq!(o3["machine_id"].as_str(), Some("mid-shared-host"));
        assert_eq!(o3["uid"].as_u64(), Some(1002));

        // Verify channel pooling invariants via externally observed mock node channels.
        {
            let guard = tracker.lock().unwrap();
            let k1 = ("mid-shared-host".to_owned(), 1001_u64);
            let k2 = ("mid-shared-host".to_owned(), 1002_u64);

            let scopes_k1 = guard.open_scopes.get(&k1).expect("scopes for u1001");
            assert_eq!(
                scopes_k1.len(),
                2,
                "both T1 and T2 scopes must be open on u1001"
            );
            let distinct_chans_k1: HashSet<u64> = scopes_k1.values().copied().collect();
            assert_eq!(
                distinct_chans_k1.len(),
                1,
                "REQ-COGANCHOR-007: T1 and T2 must share ONE pooled control channel"
            );

            let scopes_k2 = guard.open_scopes.get(&k2).expect("scopes for u1002");
            assert_eq!(scopes_k2.len(), 1, "T3 scope must be open on u1002");
            let chan_k1 = *distinct_chans_k1.iter().next().unwrap();
            let chan_k2 = *scopes_k2.values().next().unwrap();
            assert_ne!(
                chan_k1, chan_k2,
                "REQ-COGANCHOR-007: distinct OS users on same host must keep separate channels"
            );
        }

        client.ok("anchors.close", json!({"anchor": o1["anchor"]}));
        client.ok("anchors.close", json!({"anchor": o2["anchor"]}));
        client.ok("anchors.close", json!({"anchor": o3["anchor"]}));
    })
    .await
    .unwrap();
}

// REQ-COGANCHOR-007: an anchor its owner started serves what they exported, so each `tcp://`
// target has a channel of its own, whatever other route leads to that machine and user.
#[tokio::test]
async fn req_coganchor_007_a_listening_anchor_is_merged_with_no_other() {
    let machine = Machine::new();
    let ctrl_dir = tempfile::tempdir_in("/tmp").unwrap();
    let tracker = Arc::new(Mutex::new(ChannelTracker::default()));
    let started = StartedController::start(ctrl_dir.path(), &machine.runtime, &machine.state);
    let mut asked = Vec::new();
    let mut held = Vec::new();
    for listens in [true, false, true, false] {
        let one = if listens {
            MockAnchor::listening("mid-one", 1001, tracker.clone()).await
        } else {
            MockAnchor::spawn("mid-one", 1001, tracker.clone()).await
        };
        asked.push(one.asked());
        held.push(one);
    }
    let (socket, tracker) = (started.socket.clone(), tracker.clone());
    tokio::task::spawn_blocking(move || {
        let mut client = RpcClient::connect(&socket);
        client.hello();
        let key = ("mid-one".to_owned(), 1001);
        let mut seen = HashSet::new();
        let mut opened = |one: &Value| {
            assert_eq!(
                client.ok("anchors.open", one.clone())["machine_id"],
                "mid-one"
            );
            // The channel of the scope that is new.
            let guard = tracker.lock().unwrap();
            let new = guard.open_scopes[&key]
                .iter()
                .filter(|one| !seen.contains(one.0));
            let new: Vec<_> = new.map(|(scope, on)| (scope.clone(), *on)).collect();
            assert_eq!(new.len(), 1);
            seen.insert(new[0].0.clone());
            new[0].1
        };
        let on: Vec<u64> = asked.iter().map(&mut opened).collect();
        assert_eq!(on[1], on[3], "the two of no owner's share one");
        assert_eq!(HashSet::from([on[0], on[1], on[2]]).len(), 3, "{on:?}");
        // Each its own again, asked once more.
        assert_eq!(asked.iter().map(&mut opened).collect::<Vec<_>>(), on);
    })
    .await
    .unwrap();
}

/// An anchor started by hand, ended with this.
struct Listening(Child);

impl Drop for Listening {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

// REQ-COGANCHOR-007: of two anchors one user started on one machine, each serves what it was
// started to export.
#[test]
fn req_coganchor_007_two_anchors_that_listen_on_one_machine() {
    let machine = Machine::new();
    let ctrl_dir = tempfile::tempdir_in("/tmp").unwrap();
    let started = StartedController::start(ctrl_dir.path(), &machine.runtime, &machine.state);
    let served = ["/a", "/b"].map(|at| {
        let real = ctrl_dir.path().join(&at[1..]);
        std::fs::create_dir(&real).unwrap();
        std::fs::write(real.join("said"), at).unwrap();
        let mut child = Command::new(BIN)
            .args(["anchor", "--control", "tcp:127.0.0.1:0", "--export"])
            .arg(format!("{at}:{}", real.display()))
            .env("XDG_RUNTIME_DIR", &machine.runtime)
            .env("XDG_STATE_HOME", &machine.state)
            .stdin(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();
        let token = Secret::generate().text();
        let secret = json!({"secret": token});
        let mut stdin = child.stdin.take().unwrap();
        writeln!(stdin, "{secret}").unwrap();
        let mut said = String::new();
        let mut stderr = BufReader::new(child.stderr.take().unwrap());
        stderr.read_line(&mut said).unwrap();
        let port = said.trim().rsplit(' ').next().unwrap().to_owned();
        let target = format!("tcp://127.0.0.1:{port}");
        let asked = json!({"target": target, "token": token, "exports": []});
        (Listening(child), stderr, asked, at)
    });
    let mut client = RpcClient::connect(&started.socket);
    client.hello();
    let opened = [0, 1].map(|one| client.ok("anchors.open", served[one].2.clone()));
    assert_eq!(opened[0]["machine_id"], opened[1]["machine_id"]);
    assert_eq!(opened[0]["uid"], opened[1]["uid"]);
    for (opened, (_, _, _, at)) in opened.iter().zip(&served) {
        let path = format!("{at}/said");
        let stat = client.ok("fs.stat", json!({"anchor": opened["anchor"], "path": path}));
        assert!(stat.is_object(), "{stat}");
    }
}

/// Carries what connects to it, after `delay`, to the anchor at the address `to` names, for as
/// long as it names that one: naming another ends what it carries.
async fn road(to: tokio::sync::watch::Receiver<String>, delay: Duration) -> String {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let here = listener.local_addr().unwrap().to_string();
    tokio::spawn(async move {
        while let Ok((mut from, _)) = listener.accept().await {
            let mut to = to.clone();
            tokio::spawn(async move {
                let at = to.borrow_and_update().clone();
                tokio::time::sleep(delay).await;
                let mut anchor = tokio::net::TcpStream::connect(at).await.unwrap();
                tokio::select! {
                    _ = tokio::io::copy_bidirectional(&mut from, &mut anchor) => {}
                    _ = to.changed() => {}
                }
            });
        }
    });
    here
}

// REQ-COGANCHOR-007: two routes merged as one machine are two again once one of them leads
// elsewhere: neither is ever handed the channel of the machine the other leads to, nor is a call
// that waited while the other was opened.
#[tokio::test]
async fn req_coganchor_007_a_merged_route_that_leads_elsewhere_takes_no_other_with_it() {
    let machine = Machine::new();
    let ctrl_dir = tempfile::tempdir_in("/tmp").unwrap();
    let tracker = Arc::new(Mutex::new(ChannelTracker::default()));
    let first = MockAnchor::spawn("mid-first", 1001, tracker.clone()).await;
    let second = MockAnchor::spawn("mid-second", 1001, tracker).await;
    let started = StartedController::start(ctrl_dir.path(), &machine.runtime, &machine.state);
    let socket = started.socket.clone();

    let (steady, steadily) = tokio::sync::watch::channel(first.at.clone());
    let (moving, moved) = tokio::sync::watch::channel(first.at.clone());
    let delay = Duration::from_millis(500);
    let roads = [road(steadily, delay).await, road(moved, delay).await];
    let routes = ["steady", "moving"];
    let routes = [0, 1].map(|one| reached(ctrl_dir.path(), routes[one], &roads[one]));
    tokio::task::spawn_blocking(move || {
        let connected = || {
            let mut client = RpcClient::connect(&socket);
            client.hello();
            client
        };
        let opened = |client: &mut RpcClient, route: &str| {
            let said = client.ok("anchors.open", json!({"target": route, "exports": []}));
            client.ok("anchors.close", json!({"anchor": said["anchor"]}));
            said["machine_id"].as_str().unwrap().to_owned()
        };
        let mut client = connected();
        assert_eq!(opened(&mut client, &routes[0]), "mid-first");
        assert_eq!(opened(&mut client, &routes[1]), "mid-first");

        // Every channel ends, and the second route leads to another machine from here on.
        steady.send(first.at.clone()).unwrap();
        moving.send(second.at.clone()).unwrap();
        std::thread::sleep(Duration::from_millis(500));
        // The second of the calls down each road waits for what the first of all opens.
        let clients = [1, 0, 1, 0].map(|route| (connected(), route));
        let said = std::thread::scope(|scope| {
            let asking = clients.map(|(mut client, route)| {
                let one = scope.spawn({
                    let (opened, target) = (&opened, &routes[route]);
                    move || opened(&mut client, target)
                });
                std::thread::sleep(delay / 10);
                one
            });
            asking.map(|one| one.join().unwrap())
        });
        assert_eq!(said, ["mid-second", "mid-first", "mid-second", "mid-first"]);
        for _ in 0..2 {
            assert_eq!(opened(&mut client, &routes[1]), "mid-second");
            assert_eq!(opened(&mut client, &routes[0]), "mid-first");
        }
    })
    .await
    .unwrap();
}

// ---------------------------------------------------------------------------
// INV-COGANCHOR-003 (PBT >= 100 trials): Canonical channel pooling per (machine_id, uid)
// ---------------------------------------------------------------------------

#[tokio::test]
async fn inv_coganchor_003_pbt_canonical_channel_pooling() {
    let machine = Machine::new();
    let ctrl_dir = tempfile::tempdir_in("/tmp").unwrap();
    let tracker = Arc::new(Mutex::new(ChannelTracker::default()));

    // 8 distinct target routes mapping onto 4 distinct (machine_id, uid) pairs
    // (2 distinct routes per pair, with same machine_id across different uids).
    let identities = [
        ("pbt-host-alpha", 1000_u64),
        ("pbt-host-alpha", 1000_u64),
        ("pbt-host-alpha", 2000_u64),
        ("pbt-host-alpha", 2000_u64),
        ("pbt-host-beta", 1000_u64),
        ("pbt-host-beta", 1000_u64),
        ("pbt-host-beta", 3000_u64),
        ("pbt-host-beta", 3000_u64),
    ];

    let mut routes = Vec::new();
    for (mid, uid) in identities {
        let node = MockAnchor::spawn(mid, uid, tracker.clone()).await;
        routes.push(node);
    }

    let started = StartedController::start(ctrl_dir.path(), &machine.runtime, &machine.state);
    let socket = started.socket.clone();
    let route_specs: Vec<(Value, String, u64)> = routes
        .iter()
        .map(|n| (n.asked(), n.machine_id.clone(), n.uid))
        .collect();
    let tracker_check = tracker.clone();

    tokio::task::spawn_blocking(move || {
        let mut client = RpcClient::connect(&socket);
        client.hello();

        let mut rng = StdRng::seed_from_u64(0xC06A_0003);
        let mut active_handles: Vec<(String, String, u64)> = Vec::new();

        // >= 100 randomized trials (120 trials).
        const TRIALS: usize = 120;
        for trial in 0..TRIALS {
            let should_close = !active_handles.is_empty() && rng.random_ratio(1, 3);
            if should_close {
                let idx = rng.random_range(0..active_handles.len());
                let (handle, _, _) = active_handles.swap_remove(idx);
                client.ok("anchors.close", json!({"anchor": handle}));
            } else {
                let idx = rng.random_range(0..route_specs.len());
                let (ref asked, ref expected_mid, expected_uid) = route_specs[idx];
                let opened = client.ok("anchors.open", asked.clone());
                assert_eq!(
                    opened["machine_id"].as_str(),
                    Some(expected_mid.as_str()),
                    "INV-COGANCHOR-003 trial {trial}: machine_id mismatch"
                );
                assert_eq!(
                    opened["uid"].as_u64(),
                    Some(expected_uid),
                    "INV-COGANCHOR-003 trial {trial}: uid mismatch"
                );
                let handle = opened["anchor"].as_str().unwrap().to_owned();
                active_handles.push((handle, expected_mid.clone(), expected_uid));
            }

            // Assert INV-COGANCHOR-003 after every single trial:
            // At most ONE active pooled control channel per (machine_id, uid) pair.
            let guard = tracker_check.lock().unwrap();
            for (key, scopes) in &guard.open_scopes {
                let distinct: HashSet<u64> = scopes.values().copied().collect();
                assert!(
                    distinct.len() <= 1,
                    "INV-COGANCHOR-003 trial {trial}: key {key:?} has {} channels serving open scopes: {scopes:?}",
                    distinct.len()
                );
            }
            for (key, chans) in &guard.channels_with_scopes {
                assert!(
                    chans.len() <= 1,
                    "INV-COGANCHOR-003 trial {trial}: key {key:?} ever used {} distinct pooled channels: {chans:?}",
                    chans.len()
                );
            }
        }

        for (handle, _, _) in active_handles {
            client.ok("anchors.close", json!({"anchor": handle}));
        }
    })
    .await
    .unwrap();
}

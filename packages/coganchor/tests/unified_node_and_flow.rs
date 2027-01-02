//! Black-box acceptance and property-based tests for `protocol/coganchor/` Phase 2 & Phase 3:
//! - `node` and `attach node`, each node of one capability
//! - What a node of one capability serves, and is configured with
//! - Shared channels for controller RPCs
//! - One node per machine, user and kind of work (PBT)
//! - `REQ-COGANCHOR-011`: Fenced flow worker supervision with isolated callback socket
//! - Controller flow lifecycle and scope grant RPCs
//! - Bounded `flow.callback` relay over control channel (65536-byte cap, 413)
//! - Scope grants of a running flow
//! - A callback its worker hung up on is given up by `session.cancel`
//! - `INV-COGANCHOR-005`: Control channel bounded payload and zero direct daemon path

use std::collections::{HashMap, HashSet};
use std::io::{BufRead, BufReader, Write};
use std::os::unix::net::UnixStream;
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::sync::mpsc::Receiver;
use std::time::{Duration, Instant};

use coganchor::controller::PROTOCOL as CONTROLLER_PROTOCOL;
use coganchor::net::lines::{Incoming, Peer};
use coganchor::net::{Secret, psk};
use rand::rngs::StdRng;
use rand::{RngExt, SeedableRng};
use serde_json::{Value, json};
use tokio::sync::mpsc::{UnboundedReceiver, unbounded_channel};

#[path = "common/alone.rs"]
mod alone;

const BIN: &str = env!("CARGO_BIN_EXE_coganchor");
const NODE_PROTOCOL: &str = "4.0.0";
const FLOW_CALLBACK_MAX_BYTES: usize = 65536;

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

    fn attach_args(&self, args: &[&str]) -> AttachChannel {
        let mut child = Command::new(BIN)
            .args(args)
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
        for name in ["work.json", "harness.json", "flow.json"] {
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
    fn call(&mut self, method: &str, params: Value) -> Value {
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
                return said;
            }
        }
    }

    fn ok(&mut self, method: &str, params: Value) -> Value {
        let said = self.call(method, params);
        assert!(said.get("error").is_none(), "{method}: {said}");
        said["result"].clone()
    }
}

impl Drop for AttachChannel {
    fn drop(&mut self) {
        self.stdin.take();
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

/// The home of what is started with `runtime`: a directory beside it, made as it is asked for.
fn home(runtime: &Path) -> PathBuf {
    let home = runtime.with_file_name("home");
    std::fs::create_dir_all(&home).unwrap();
    home
}

/// Its temporary directory, the same way.
fn temporary(runtime: &Path) -> PathBuf {
    let temporary = runtime.with_file_name("tmp");
    std::fs::create_dir_all(&temporary).unwrap();
    temporary
}

struct StartedController {
    pid: i32,
    socket: PathBuf,
    machine: PathBuf,
}

impl StartedController {
    fn start(dir: &Path, runtime: &Path, state: &Path) -> Self {
        Self::start_with(dir, runtime, state, &[])
    }

    /// One with `env` beside, and over, the environment of the others.
    fn start_with(dir: &Path, runtime: &Path, state: &Path, env: &[(&str, &Path)]) -> Self {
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
            .env("HOME", home(runtime))
            .env("TMPDIR", temporary(runtime))
            .envs(env.iter().copied())
            .current_dir(dir)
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
            "controller failed: {line:?} {}",
            std::fs::read_to_string(&errors).unwrap()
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
        for name in ["work.json", "harness.json", "flow.json"] {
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
    /// Every notification heard, in order.
    told: Vec<Value>,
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
            told: Vec::new(),
        }
    }

    fn hear(&mut self) -> Value {
        let mut said = String::new();
        assert!(self.reader.read_line(&mut said).unwrap() > 0, "closed");
        serde_json::from_str(&said).unwrap()
    }

    /// What was told of a subscription so far, and until it tells `last`.
    fn told_until(&mut self, sub: &str, last: &str) -> Vec<Value> {
        let of = |one: &&Value| one["params"]["sub"] == sub;
        while !self.told.iter().filter(of).any(|one| one["method"] == last) {
            let said = self.hear();
            self.told.push(said);
        }
        self.told.iter().filter(of).cloned().collect()
    }

    fn hello(&mut self) -> Value {
        self.ok(
            "session.hello",
            json!({
                "protocol": CONTROLLER_PROTOCOL,
                "client": {"name": "unified-node-flow-test", "kind": "daemon"}
            }),
        )
    }

    fn call(&mut self, method: &str, params: Value) -> Value {
        let id = self.next;
        self.next += 1;
        let line = json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params});
        self.writer
            .write_all(format!("{line}\n").as_bytes())
            .unwrap();
        self.writer.flush().unwrap();
        loop {
            let said = self.hear();
            if said.get("id") == Some(&json!(id)) {
                return said;
            }
            self.told.push(said);
        }
    }

    fn ok(&mut self, method: &str, params: Value) -> Value {
        let said = self.call(method, params);
        assert!(said.get("error").is_none(), "{method}: {said}");
        said["result"].clone()
    }
}

// ---------------------------------------------------------------------------
// A node, and attach, for one capability
// ---------------------------------------------------------------------------

/// What the program says it speaks is what the contract states.
#[test]
fn the_protocols_spoken_are_those_of_the_contract() {
    let versions = [
        include_str!("../../../protocol/coganchor/openrpc.json"),
        include_str!("../../../protocol/coganchor/control.openrpc.json"),
    ]
    .map(|text| serde_json::from_str::<Value>(text).unwrap()["info"]["version"].clone());
    let spoken = [CONTROLLER_PROTOCOL, coganchor::node::control::PROTOCOL];
    assert_eq!(versions, spoken.map(Value::from));
    assert_eq!(NODE_PROTOCOL, spoken[1]);
}

#[test]
fn a_node_has_one_capability_and_any_other_cap_is_a_usage_error() {
    // None, one that there is not, several, and one said twice.
    let machine = Machine::new();
    let (socket, record) = (
        machine.runtime.join("x.sock"),
        machine.runtime.join("x.json"),
    );
    for cap in [
        "unknown",
        "",
        "work,harness",
        "work,work",
        "work,",
        "Work",
        " work",
    ] {
        let node = Command::new(BIN)
            .args(["node", "--cap", cap, "--listen"])
            .arg(format!("unix:{}", socket.display()))
            .arg("--record")
            .arg(&record)
            .env("XDG_RUNTIME_DIR", &machine.runtime)
            .output()
            .unwrap();
        assert_eq!(node.status.code(), Some(2), "node --cap {cap:?}");
        let attach = Command::new(BIN)
            .args(["attach", "node", "--cap", cap])
            .env("XDG_RUNTIME_DIR", &machine.runtime)
            .stdin(Stdio::null())
            .output()
            .unwrap();
        assert_eq!(attach.status.code(), Some(2), "attach node --cap {cap:?}");
    }
    assert!(!socket.exists() && !record.exists());

    // Each has a socket and a record by its name, and says what it is.
    for cap in ["work", "harness", "flow"] {
        let mut ch = machine.attach_args(&["attach", "node", "--cap", cap, "--idle", "60"]);
        let hello = ch.ok("node.hello", json!({"protocol": NODE_PROTOCOL}));
        assert_eq!(hello["capability"], cap);
        assert!(hello["machine_id"].as_str().is_some());
        for gone in ["role", "capabilities", "digest"] {
            assert!(hello.get(gone).is_none(), "{gone}: {hello}");
        }
        let record = std::fs::read(machine.hmz().join(format!("{cap}.json"))).unwrap();
        let record: Value = serde_json::from_slice(&record).unwrap();
        assert_eq!(record["pid"], hello["pid"]);
        assert!(record.get("capabilities").is_none(), "{record}");
        assert!(machine.hmz().join(format!("{cap}.sock")).exists());
    }
}

// A node that listens is that of its own capability alone: one asked for another is
// started beside it, and what it has goes on.
#[test]
fn a_capability_no_node_listens_for_gets_a_node_of_its_own() {
    let machine = Machine::new();
    let hello = || json!({"protocol": NODE_PROTOCOL});
    let mut work = machine.attach_args(&["attach", "node", "--cap", "work", "--idle", "60"]);
    let first = work.ok("node.hello", hello());
    assert_eq!(first["capability"], "work");
    let mut pids = HashSet::from([first["pid"].as_i64().unwrap()]);
    for cap in ["flow", "harness"] {
        let mut other = machine.attach_args(&["attach", "node", "--cap", cap, "--idle", "60"]);
        let said = other.ok("node.hello", hello());
        assert_eq!(said["capability"], cap);
        assert!(pids.insert(said["pid"].as_i64().unwrap()), "{said}");
    }
    work.ok("node.configure", json!({}));
    let mut again = machine.attach_args(&["attach", "node", "--cap", "work"]);
    assert_eq!(again.ok("node.hello", hello())["pid"], first["pid"]);
}

// ---------------------------------------------------------------------------
// What a node of one capability serves, and is configured with
// ---------------------------------------------------------------------------

#[test]
fn a_node_is_configured_with_no_capability_and_serves_its_own_alone() {
    let machine = Machine::new();
    let mut ch = machine.attach_args(&["attach", "node", "--cap", "work", "--idle", "60"]);
    ch.ok("node.hello", json!({"protocol": NODE_PROTOCOL}));

    // It was said as the node started, and a channel names none.
    for said in [
        json!({"capabilities": ["work"]}),
        json!({"capability": "work"}),
        json!({"role": "anchor"}),
    ] {
        let refused = ch.call("node.configure", said.clone());
        assert_eq!(refused["error"]["code"], -32602, "{said}: {refused}");
    }
    ch.ok("node.configure", json!({}));

    // Work RPC (scope.open) works on the channel.
    let work = tempfile::tempdir_in("/tmp").unwrap();
    ch.ok(
        "scope.open",
        json!({"scope": "s1", "exports": [{"virtual": "/w", "real": work.path().to_str().unwrap()}]}),
    );
    ch.ok("scope.close", json!({"scope": "s1"}));

    // Nothing of another capability does, though a node of it listens too.
    let mut cog = machine.attach_args(&["attach", "node", "--cap", "harness", "--idle", "60"]);
    cog.ok("node.hello", json!({"protocol": NODE_PROTOCOL}));
    for method in ["turn.start", "state.offer", "flow.start"] {
        let refused = ch.call(method, json!({}));
        assert_eq!(refused["error"]["code"], -32601, "{method}: {refused}");
        let why = format!("There is no method {method}.");
        assert_eq!(refused["error"]["message"], why);
    }
}

// ---------------------------------------------------------------------------
// Shared channels for controller RPCs (PBT)
// ---------------------------------------------------------------------------

/// The control channels the controller `pid` holds to this machine's nodes, by the capability of
/// each: a channel is a `coganchor attach node --cap <capability>` it started.
fn channels(pid: i32) -> Vec<String> {
    let said = Command::new("ps")
        .args(["-A", "-o", "ppid=,args="])
        .output()
        .unwrap();
    let said = String::from_utf8_lossy(&said.stdout).into_owned();
    let mut kinds: Vec<String> = said
        .lines()
        .filter_map(|line| {
            let mut words = line.split_whitespace();
            let _ = words.next().filter(|one| *one == pid.to_string())?;
            words.by_ref().find(|one| *one == "attach")?;
            words.by_ref().find(|one| *one == "--cap")?;
            words.next().map(str::to_owned)
        })
        .collect();
    kinds.sort();
    kinds
}

#[test]
fn shared_channel_routing_pbt() {
    let machine = Machine::new();
    let ctrl_dir = tempfile::tempdir_in("/tmp").unwrap();
    let work = ctrl_dir.path().join("ws");
    std::fs::create_dir(&work).unwrap();

    let started = StartedController::start(ctrl_dir.path(), &machine.runtime, &machine.state);
    let mut client = RpcClient::connect(&started.socket);
    client.hello();

    let mut rng = StdRng::seed_from_u64(0xC06A_0004);
    let mut open_anchors: Vec<String> = Vec::new();
    let mut seen: HashMap<&str, HashSet<i64>> = HashMap::new();
    let callbacks = client.ok("callbacks.open", json!({}))["callbacks"].clone();

    // >= 100 randomized trials (100 trials) exercising work, harness and flow operations.
    for trial in 0..100 {
        match if trial < 4 {
            trial
        } else {
            rng.random_range(0..12)
        } {
            0 | 1 => {
                let cog = json!({
                    "target": format!("local:{}", work.display()), "workspace": "/w", "native": true,
                    "shadow": ctrl_dir.path().join("mirror"),
                });
                let turn = client.ok("turns.start", json!({"cog": cog, "argv": ["true"]}));
                client.told_until(turn["sub"].as_str().unwrap(), "turns.exited");
            }
            2 | 3 => {
                let flow = json!({
                    "target": "local", "argv": ["/usr/bin/true"], "fence": {}, "callbacks": callbacks,
                });
                let flow = client.ok("flows.start", flow);
                client.told_until(flow["sub"].as_str().unwrap(), "flows.exited");
            }
            4..8 if !open_anchors.is_empty() => {
                let idx = rng.random_range(0..open_anchors.len());
                let anchor = open_anchors.swap_remove(idx);
                client.ok("anchors.close", json!({"anchor": anchor}));
            }
            _ => {
                let opened = client.ok(
                    "anchors.open",
                    json!({
                        "target": "local",
                        "exports": [{"virtual": "/w", "real": work.to_str().unwrap()}]
                    }),
                );
                open_anchors.push(opened["anchor"].as_str().unwrap().to_owned());
            }
        }

        for kind in ["work", "harness", "flow"] {
            if let Ok(raw) = std::fs::read(machine.hmz().join(format!("{kind}.json")))
                && let Ok(rec) = serde_json::from_slice::<Value>(&raw)
                && let Some(pid) = rec["pid"].as_i64()
            {
                seen.entry(kind).or_default().insert(pid);
            }
        }
        assert!(
            seen.values().all(|pids| pids.len() == 1),
            "more than one listener of a kind: {seen:?}"
        );
        let held = channels(started.pid);
        let alone = held.windows(2).all(|two| two[0] != two[1]);
        assert!(alone, "more than one channel of a kind: {held:?}");
    }
    // One for the work, one for the turns and one for the flows.
    assert_eq!(channels(started.pid), ["flow", "harness", "work"]);
    assert_eq!(seen.len(), 3, "{seen:?}");

    for anchor in open_anchors {
        client.ok("anchors.close", json!({"anchor": anchor}));
    }
}

// ---------------------------------------------------------------------------
// REQ-COGANCHOR-011 & INV-COGANCHOR-005: Flow node tests
// ---------------------------------------------------------------------------

#[test]
fn req_coganchor_011_and_inv_005_flow_worker_and_bounded_callback() {
    let machine = Machine::new();
    let ctrl_dir = tempfile::tempdir_in("/tmp").unwrap();
    let work = ctrl_dir.path().join("ws");
    std::fs::create_dir(&work).unwrap();

    let started = StartedController::start(ctrl_dir.path(), &machine.runtime, &machine.state);
    let mut client = RpcClient::connect(&started.socket);
    client.hello();

    let cb = client.ok("callbacks.open", json!({}));
    let cb_handle = cb["callbacks"].as_str().unwrap().to_owned();

    // Start a flow worker via flows.start (REQ-COGANCHOR-011).
    let flow = client.ok(
        "flows.start",
        json!({
            "target": "local",
            "argv": ["/bin/sh", "-c", "test -n \"$HMZ_FLOW_CALLBACK\" && sleep 5"],
            "fence": {"rules": [["/", "read"]], "online": false},
            "callbacks": cb_handle,
        }),
    );
    let flow_handle = flow["flow"].as_str().unwrap().to_owned();

    // Open an anchor and grant its scope.
    let anc = client.ok(
        "anchors.open",
        json!({
            "target": "local",
            "exports": [{"virtual": "/w", "real": work.to_str().unwrap()}]
        }),
    );
    let anc_handle = anc["anchor"].as_str().unwrap().to_owned();

    let grant = client.ok(
        "flows.grant_scope",
        json!({"flow": flow_handle, "anchor": anc_handle}),
    );
    assert!(grant["grant"].as_str().is_some());
    assert!(grant["edge"].as_str().is_some());
    assert!(grant["scope"].as_str().is_some());
    assert!(grant["authority"].as_str().is_some());

    // A handle nobody has is named.
    for (flow, anchor, named) in [
        ("f-none", &*anc_handle, "f-none"),
        (&*flow_handle, "a-none", "a-none"),
    ] {
        let missing = client.call("flows.grant_scope", json!({"flow": flow, "anchor": anchor}));
        assert_eq!(missing["error"]["code"], 404, "{missing}");
        let why = missing["error"]["message"].as_str().unwrap();
        assert!(why.contains(named), "{why}");
    }

    // Stopping flow revokes access; stopping unknown flow returns 404.
    client.ok("flows.stop", json!({"flow": flow_handle}));
    let stopped = json!({"flow": flow_handle, "anchor": anc_handle});
    let missing = client.call("flows.grant_scope", stopped);
    assert_eq!(missing["error"]["code"], 404, "{missing}");
    let missing = client.call("flows.stop", json!({"flow": "nonexistent-flow"}));
    assert_eq!(missing["error"]["code"].as_i64(), Some(404));

    // INV-COGANCHOR-005: constant check for 65536-byte limit.
    assert_eq!(FLOW_CALLBACK_MAX_BYTES, 65536);

    client.ok("anchors.close", json!({"anchor": anc_handle}));
    client.ok("callbacks.close", json!({"callbacks": cb_handle}));
}

// `flows.exited` is the last notification of a flow, and its only one of that,
// whether the flow was stopped or ended by itself.
#[test]
fn a_flow_exits_once_however_it_ends() {
    let machine = Machine::new();
    let ctrl_dir = tempfile::tempdir_in("/tmp").unwrap();
    let started = StartedController::start(ctrl_dir.path(), &machine.runtime, &machine.state);
    let mut client = RpcClient::connect(&started.socket);
    client.hello();
    let callbacks = client.ok("callbacks.open", json!({}))["callbacks"].clone();

    let mut cases = vec![
        ("echo up; exec sleep 600", true, json!({"signal": 9})),
        ("echo up; exit 3", false, json!({"exit_code": 3})),
    ];
    if cfg!(target_os = "linux") {
        // What left its process group holds its output open past its end.
        let left = "setsid sleep 20 & echo up; exec sleep 600";
        cases.push((left, true, json!({"signal": 9})));
    }
    for (does, stopped, how) in cases {
        let flow = client.ok(
            "flows.start",
            json!({
                "target": "local",
                "argv": ["/bin/sh", "-c", does],
                "fence": {"rules": [], "online": true},
                "callbacks": callbacks,
            }),
        );
        let sub = flow["sub"].as_str().unwrap().to_owned();
        client.told_until(&sub, "flows.output");
        if stopped {
            client.ok("flows.stop", json!({"flow": flow["flow"]}));
        }
        client.told_until(&sub, "flows.exited");
        let again = client.call("flows.stop", json!({"flow": flow["flow"]}));
        assert_eq!(again["error"]["code"], 404, "{does}: {again}");
        std::thread::sleep(Duration::from_millis(300));
        client.ok("fence.able", json!({}));

        let told = client.told_until(&sub, "flows.exited");
        let exited = |one: &&Value| one["method"] == "flows.exited";
        assert_eq!(told.iter().filter(exited).count(), 1, "{does}: {told:?}");
        let mut last = told.last().unwrap()["params"].clone();
        last.as_object_mut().unwrap().remove("sub");
        assert_eq!(last, how, "{does}");
    }
    client.ok("callbacks.close", json!({"callbacks": callbacks}));
}

/// What a worker has written to its standard output, once that ends with a line ending: at
/// `lines` lines, or as it ended.
fn written(client: &mut RpcClient, sub: &str, lines: usize) -> String {
    use base64::Engine as _;
    loop {
        let told = |method: &'static str| {
            move |one: &&Value| one["params"]["sub"] == sub && one["method"] == method
        };
        let mut said = Vec::new();
        for one in client.told.iter().filter(told("flows.output")) {
            if one["params"]["stream"] == 1 {
                let data = one["params"]["data"].as_str().unwrap();
                let engine = base64::engine::general_purpose::STANDARD;
                said.extend(engine.decode(data).unwrap());
            }
        }
        if said.iter().filter(|one| **one == b'\n').count() >= lines
            || client.told.iter().any(|one| told("flows.exited")(&one))
        {
            return String::from_utf8(said).unwrap();
        }
        let heard = client.hear();
        client.told.push(heard);
    }
}

/// The directories of flows and turns there are, and those of fences.
/// The directory of the user's own ssh connections is no flow's: a fence that is built from bwrap
/// makes it, to keep it from its program, and it stays.
#[cfg(target_os = "linux")]
fn left(runtime: &Path) -> Vec<PathBuf> {
    let masters = format!("hmz-ssh-{}", nix::unistd::getuid());
    [runtime.join("hmz/tmp"), temporary(runtime)]
        .iter()
        .filter_map(|under| std::fs::read_dir(under).ok())
        .flatten()
        .map(|one| one.unwrap().path())
        .filter(|one| !one.ends_with(&masters))
        .collect()
}

// REQ-COGANCHOR-011: a flow's socket stays for as long as its worker runs,
// also past the age at which what a killed process left behind is taken away.
#[test]
fn req_coganchor_011_a_flow_keeps_its_socket_however_long_it_runs() {
    let machine = Machine::new();
    let ctrl_dir = tempfile::tempdir_in("/tmp").unwrap();
    let started = StartedController::start(ctrl_dir.path(), &machine.runtime, &machine.state);
    let mut client = RpcClient::connect(&started.socket);
    client.hello();
    let callbacks = client.ok("callbacks.open", json!({}))["callbacks"].clone();
    let flow = client.ok(
        "flows.start",
        json!({
            "target": "local",
            "argv": ["/bin/sh", "-c", "echo \"$HMZ_FLOW_CALLBACK\"; exec sleep 600"],
            "fence": {"rules": [], "online": true},
            "callbacks": callbacks,
        }),
    );
    let sub = flow["sub"].as_str().unwrap().to_owned();
    let said = written(&mut client, &sub, 1);
    let (token, socket) = said.trim_end().split_once(':').unwrap();
    let socket = PathBuf::from(socket);

    // As it is an hour on.
    let dir = std::fs::File::open(socket.parent().unwrap()).unwrap();
    let before = std::time::SystemTime::now() - Duration::from_secs(3600);
    dir.set_modified(before).unwrap();
    drop(dir);
    // A turn with callbacks looks for what was left behind.
    let turn = client.ok(
        "turns.start",
        json!({"argv": ["/usr/bin/true"], "callbacks": callbacks}),
    );
    client.told_until(turn["sub"].as_str().unwrap(), "turns.exited");

    let mut worker = UnixStream::connect(&socket).expect("the flow's socket is still there");
    let timeout = Some(Duration::from_secs(15));
    worker.set_read_timeout(timeout).unwrap();
    let hello = json!({"jsonrpc": "2.0", "method": "callback.hello", "params": {"token": token}});
    worker
        .write_all(format!("{hello}\nasked\n").as_bytes())
        .unwrap();
    let asked = loop {
        let said = client.hear();
        if said["method"] == "flows.callback" {
            break said;
        }
    };
    assert_eq!(asked["params"]["line"], "asked", "{asked}");
    let answer = json!({"jsonrpc": "2.0", "id": asked["id"], "result": {"line": "answered"}});
    client
        .writer
        .write_all(format!("{answer}\n").as_bytes())
        .unwrap();
    let mut said = String::new();
    BufReader::new(worker).read_line(&mut said).unwrap();
    assert_eq!(said, "answered\n");

    client.ok("flows.stop", json!({"flow": flow["flow"]}));
    assert!(!socket.parent().unwrap().exists(), "it goes with the flow");
    client.ok("callbacks.close", json!({"callbacks": callbacks}));
}

// INV-COGANCHOR-005: a line of a flow's worker, and an answer to one, is whole up to the longest
// there may be, and one byte more is refused.
#[test]
fn inv_coganchor_005_a_flows_line_is_whole_up_to_its_bound() {
    let machine = Machine::new();
    let ctrl_dir = tempfile::tempdir_in("/tmp").unwrap();
    let started = StartedController::start(ctrl_dir.path(), &machine.runtime, &machine.state);
    let mut client = RpcClient::connect(&started.socket);
    client.hello();
    let callbacks = client.ok("callbacks.open", json!({}))["callbacks"].clone();
    let flow = client.ok(
        "flows.start",
        json!({
            "target": "local",
            "argv": ["/bin/sh", "-c", "echo \"$HMZ_FLOW_CALLBACK\"; exec sleep 600"],
            "fence": {"rules": [], "online": true},
            "callbacks": callbacks,
        }),
    );
    let said = written(&mut client, flow["sub"].as_str().unwrap(), 1);
    let (token, socket) = said.trim_end().split_once(':').unwrap();
    let mut worker = UnixStream::connect(socket).unwrap();
    let timeout = Some(Duration::from_secs(15));
    worker.set_read_timeout(timeout).unwrap();
    worker.set_write_timeout(timeout).unwrap();
    let hello = json!({"jsonrpc": "2.0", "method": "callback.hello", "params": {"token": token}});
    worker.write_all(format!("{hello}\n").as_bytes()).unwrap();
    let mut reads = BufReader::new(worker.try_clone().unwrap());

    let longest = "x".repeat(FLOW_CALLBACK_MAX_BYTES);
    worker.write_all(format!("{longest}\n").as_bytes()).unwrap();
    let asked = loop {
        let said = client.hear();
        if said["method"] == "flows.callback" {
            break said;
        }
    };
    assert!(asked["params"]["line"] == longest, "not the whole line");
    let answer = "y".repeat(FLOW_CALLBACK_MAX_BYTES);
    let said = json!({"jsonrpc": "2.0", "id": asked["id"], "result": {"line": answer}});
    client
        .writer
        .write_all(format!("{said}\n").as_bytes())
        .unwrap();
    let mut heard = String::new();
    reads.read_line(&mut heard).unwrap();
    assert!(heard.trim_end() == answer, "not the whole answer");

    worker
        .write_all(format!("{longest}x\n").as_bytes())
        .unwrap();
    let mut heard = String::new();
    reads.read_line(&mut heard).unwrap();
    let refused: Value = serde_json::from_str(&heard).unwrap();
    assert_eq!(refused["error"]["code"], 413, "{refused}");

    client.ok("flows.stop", json!({"flow": flow["flow"]}));
    client.ok("callbacks.close", json!({"callbacks": callbacks}));
}

// REQ-COGANCHOR-011: a worker runs in the fence it was given, however that is said, and in none
// only where nothing is asked to be held.
#[cfg(target_os = "linux")]
#[test]
fn req_coganchor_011_a_flow_is_held_to_its_whole_fence() {
    let machine = Machine::new();
    let ctrl_dir = tempfile::tempdir_in("/tmp").unwrap();
    let started = StartedController::start(ctrl_dir.path(), &machine.runtime, &machine.state);
    let mut client = RpcClient::connect(&started.socket);
    client.hello();
    let callbacks = client.ok("callbacks.open", json!({}))["callbacks"].clone();
    let home = home(&machine.runtime);
    let secret = home.join("secret");
    std::fs::write(&secret, "kept\n").unwrap();
    let start = |fence: &Value, argv: &[&str]| json!({"target": "local", "argv": argv, "fence": fence, "callbacks": callbacks});
    let does = "echo ran; exec cat \"$0\"";
    let argv = ["/bin/sh", "-c", does, secret.to_str().unwrap()];

    let open = [
        json!({}),
        json!({"rules": [], "online": true, "hosts": []}),
        json!({"write": ["/"]}),
    ];
    let shut = [
        json!({"read": ["/"], "deny": [home]}),
        json!({"read": ["/usr", "/bin", "/lib", "/lib64", "/etc"], "online": true}),
        json!({"rules": [["/", "read"], ["~", "none"]]}),
        json!({"rules": [["/", "read"], ["~", "none"]], "online": false}),
    ];
    for (fence, held) in
        (open.iter().map(|one| (one, false))).chain(shut.iter().map(|one| (one, true)))
    {
        let flow = client.ok("flows.start", start(fence, &argv));
        let sub = flow["sub"].as_str().unwrap();
        client.told_until(sub, "flows.exited");
        let said = written(&mut client, sub, 2);
        assert_eq!(flow["backend"] != "open", held, "{fence}: {flow}");
        assert_eq!(said, if held { "ran\n" } else { "ran\nkept\n" }, "{fence}");
        assert_eq!(left(&machine.runtime), Vec::<PathBuf>::new(), "{fence}");
    }

    // What is no fence is refused, rather than run in none, and leaves nothing behind.
    for fence in [
        json!({"raed": ["/usr"]}),
        json!({"rules": [], "deny": [home]}),
        json!({"rules": {"~": "none"}}),
        json!({"online": "no"}),
        json!({"hosts": "example.com"}),
    ] {
        let said = client.call("flows.start", start(&fence, &argv));
        assert_eq!(said["error"]["code"], -32602, "{fence}: {said}");
        assert_eq!(left(&machine.runtime), Vec::<PathBuf>::new(), "{fence}");
    }
    let said = client.call("flows.start", start(&json!({}), &["/no/such/program"]));
    assert_eq!(said["error"]["code"], 409, "{said}");
    assert_eq!(left(&machine.runtime), Vec::<PathBuf>::new());
    client.ok("callbacks.close", json!({"callbacks": callbacks}));
}

// REQ-COGANCHOR-011: what fenced a worker is told as this machine puts that fence up, and nothing
// is told to have fenced one whose fence could not be put up, which does not run.
#[cfg(target_os = "linux")]
#[test]
fn req_coganchor_011_what_fenced_a_flow_is_what_did() {
    let machine = Machine::new();
    let ctrl_dir = tempfile::tempdir_in("/tmp").unwrap();
    let started = StartedController::start(ctrl_dir.path(), &machine.runtime, &machine.state);
    let mut client = RpcClient::connect(&started.socket);
    client.hello();
    let callbacks = client.ok("callbacks.open", json!({}))["callbacks"].clone();
    let home = home(&machine.runtime);
    // The machine directory of this user's processes that have this node's temporary directory
    // and no runtime one: within what the fence writes, which Landlock does not hold.
    let within = temporary(&machine.runtime);
    std::fs::create_dir_all(within.join(format!("hmz-{}", nix::unistd::getuid()))).unwrap();
    let env = json!({"PATH": "/usr/bin:/bin", "HOME": home, "TMPDIR": home});
    // As the machine puts it up: 126 is a fence that could not be, whose program did not run.
    let puts_up = |fence: &Value| {
        let does =
            "exec \"$0\" internal fence --policy \"$1\" --fenced-fd=7 -- /usr/bin/true 7>\"$2\"";
        let said = home.join("said");
        let up = Command::new("/bin/sh")
            .args(["-c", does, BIN, &fence.to_string()])
            .arg(&said)
            .env("XDG_RUNTIME_DIR", &machine.runtime)
            .env("HOME", &home)
            .env("TMPDIR", &within)
            .status()
            .unwrap();
        let said = std::fs::read_to_string(&said).unwrap();
        let said = said.strip_suffix('\n').map(str::to_owned);
        assert_eq!(
            said.is_none(),
            up.code() == Some(126),
            "{fence}: {up} {said:?}"
        );
        (said, up.code().unwrap())
    };
    let cases = [
        json!({"read": ["/"], "online": true}),
        json!({"read": ["/"], "deny": [within]}),
        json!({"read": ["/"], "online": false}),
        json!({"read": ["/"], "write": [within]}),
    ];
    // One that holds nothing is put up by nothing.
    let open = (json!({}), (Some("open".to_owned()), 0));
    let put_up = cases.map(|fence| (fence.clone(), puts_up(&fence)));
    for (fence, (expected, code)) in std::iter::once(open).chain(put_up) {
        let expected = expected.as_deref();
        let flow = client.ok(
            "flows.start",
            json!({
                "target": "local", "argv": ["/usr/bin/true"], "fence": fence, "env": env,
                "callbacks": callbacks,
            }),
        );
        let told = client.told_until(flow["sub"].as_str().unwrap(), "flows.exited");
        let fenced: Vec<_> = told
            .iter()
            .filter(|one| one["method"] == "flows.fenced")
            .map(|one| one["params"]["backend"].as_str().unwrap())
            .collect();
        assert_eq!(fenced, Vec::from_iter(expected), "{fence}: {told:?}");
        assert_eq!(flow["backend"].as_str(), expected, "{fence}: {flow}");
        let exited = &told.last().unwrap()["params"]["exit_code"];
        assert_eq!(*exited, code, "{fence}: {told:?}");
    }
    client.ok("callbacks.close", json!({"callbacks": callbacks}));
}

/// Where Humanize keeps something, by the variable that names the place, and beneath which.
#[cfg(target_os = "linux")]
const STORES: [(&str, &str); 6] = [
    ("XDG_DATA_HOME", "hmz/secrets.json"),
    ("XDG_CONFIG_HOME", "hmz/settings.toml"),
    ("XDG_STATE_HOME", "hmz/history.jsonl"),
    ("HOME", ".local/share/hmz/secrets.json"),
    ("HOME", ".config/hmz/settings.toml"),
    ("HUMANIZE_HOME", "secrets.json"),
];

/// What a worker of `fence` can do of `files`, with `env` and in `cwd`: each it reads as `read`,
/// and each beside which, or in whose place, it writes as `wrote`.
#[cfg(target_os = "linux")]
fn reached(
    client: &mut RpcClient,
    callbacks: &Value,
    fence: &Value,
    (env, cwd): (&Value, &Path),
    files: &[PathBuf],
) -> HashSet<String> {
    let does = "for one; do x=$(cat \"$one\") && echo \"read $one\"; \
                mkdir -p \"${one%/*}\" && echo x > \"$one.new\" && echo \"wrote $one\"; \
                done; echo done";
    let argv = ["/bin/sh", "-c", does, "sh"].map(Value::from);
    let argv: Vec<_> = (argv.into_iter())
        .chain(files.iter().map(|one| json!(one)))
        .collect();
    let mut env = env.clone();
    env["PATH"] = json!("/usr/bin:/bin");
    let asked = json!({
        "target": "local", "argv": argv, "fence": fence, "callbacks": callbacks, "env": env,
        "cwd": cwd,
    });
    let flow = client.ok("flows.start", asked);
    let sub = flow["sub"].as_str().unwrap();
    client.told_until(sub, "flows.exited");
    let said = written(client, sub, usize::MAX);
    let said = said.strip_suffix("done\n");
    let said = said.unwrap_or_else(|| panic!("{fence} {env}: did not run to its end"));
    said.lines().map(str::to_owned).collect()
}

// REQ-COGANCHOR-011: a worker's fence keeps it out of Humanize's stores wherever its own
// environment names them, and wherever its node's does, there or not.
#[cfg(target_os = "linux")]
#[test]
fn req_coganchor_011_a_fence_keeps_the_stores_of_node_and_worker() {
    let machine = Machine::new();
    let root = machine.runtime.parent().unwrap().to_owned();
    let places = |whose: &str| {
        STORES.map(|(name, at)| {
            let place = root.join(whose).join(name.to_lowercase());
            let file = place.join(at);
            std::fs::create_dir_all(file.parent().unwrap()).unwrap();
            std::fs::write(&file, "kept").unwrap();
            (name, place, file)
        })
    };
    let (nodes, workers) = (places("node"), places("worker"));
    let ctrl_dir = tempfile::tempdir_in("/tmp").unwrap();
    let own = nodes.each_ref().map(|one| (one.0, one.1.as_path()));
    let started =
        StartedController::start_with(ctrl_dir.path(), &machine.runtime, &machine.state, &own);
    let mut client = RpcClient::connect(&started.socket);
    client.hello();
    let callbacks = client.ok("callbacks.open", json!({}))["callbacks"].clone();

    let work = root.join("work");
    std::fs::create_dir_all(work.join("rel/.local/share/hmz")).unwrap();
    std::fs::write(work.join("rel/.local/share/hmz/secrets.json"), "kept").unwrap();
    std::os::unix::fs::symlink(&nodes[0].1, root.join("also")).unwrap();
    let plain = work.join("plain");
    std::fs::write(&plain, "x").unwrap();

    // Each variable alone, one that leads to nothing yet, all of them at once, a home that is
    // relative or empty, and one place of the node's by another name.
    let mut cases: Vec<(Value, Vec<PathBuf>)> = (workers.iter())
        .map(|(name, place, file)| (json!({ *name: place }), vec![file.clone()]))
        .collect();
    let missing = root.join("missing");
    let absent = missing.join("hmz/secrets.json");
    cases.push((json!({"XDG_DATA_HOME": missing}), vec![absent.clone()]));
    let all: serde_json::Map<_, _> = (workers.iter())
        .map(|(name, place, _)| ((*name).to_owned(), json!(place)))
        .collect();
    let named = ["XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME"];
    let files = workers
        .iter()
        .filter(|one| named.contains(&one.0) || one.0 == "HUMANIZE_HOME");
    cases.push((all.into(), files.map(|one| one.2.clone()).collect()));
    let relative = work.join("rel/.local/share/hmz/secrets.json");
    cases.push((json!({"HOME": "rel"}), vec![relative]));
    cases.push((json!({"HOME": ""}), vec![]));
    let also = root.join("also");
    cases.push((
        json!({"XDG_DATA_HOME": also}),
        vec![also.join("hmz/secrets.json")],
    ));

    // The node's own home is not where its stores are but for what the other variables leave there.
    let of_node = nodes.iter().filter(|one| one.0 != "HOME");
    let of_node: Vec<_> = of_node.map(|one| one.2.clone()).collect();
    for fence in [
        json!({"read": ["/"], "online": true}),
        json!({"read": ["/"], "online": false}),
        json!({"read": ["/"], "write": [root]}),
    ] {
        for (env, out) in &cases {
            let files = [out.as_slice(), &of_node, std::slice::from_ref(&plain)].concat();
            let did = reached(&mut client, &callbacks, &fence, (env, &work), &files);
            let read = format!("read {}", plain.display());
            assert!(did.contains(&read), "{fence} {env}: {did:?}");
            let past: Vec<_> = (did.iter())
                .filter(|one| !one.ends_with(plain.to_str().unwrap()))
                .collect();
            assert_eq!(past, Vec::<&String>::new(), "{fence} {env}");
            assert!(!absent.exists() && !absent.with_extension("json.new").exists());
        }
    }
    client.ok("callbacks.close", json!({"callbacks": callbacks}));
}

// REQ-COGANCHOR-011: a home the node's environment names relatively is the one beneath the
// directory the node is in, wherever its worker is.
#[cfg(target_os = "linux")]
#[test]
fn req_coganchor_011_a_fence_keeps_the_stores_of_a_relative_home() {
    let machine = Machine::new();
    let ctrl_dir = tempfile::tempdir_in("/tmp").unwrap();
    let own = [("own", "HOME"), ("former", "HUMANIZE_HOME")];
    let unset = ["XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"];
    let env: Vec<_> = (own.iter().map(|(at, name)| (*name, Path::new(*at))))
        .chain(unset.map(|name| (name, Path::new(""))))
        .collect();
    let started =
        StartedController::start_with(ctrl_dir.path(), &machine.runtime, &machine.state, &env);
    let files = ["own/.local/share/hmz/secrets.json", "former/secrets.json"];
    let files = files.map(|one| ctrl_dir.path().join(one));
    let work = machine.runtime.with_file_name("work");
    let plain = work.join("plain");
    for file in files.iter().chain([&plain]) {
        std::fs::create_dir_all(file.parent().unwrap()).unwrap();
        std::fs::write(file, "kept").unwrap();
    }
    let mut client = RpcClient::connect(&started.socket);
    client.hello();
    let callbacks = client.ok("callbacks.open", json!({}))["callbacks"].clone();
    let fence = json!({"read": ["/"], "online": true});
    let files = [files.as_slice(), std::slice::from_ref(&plain)].concat();
    let env = json!({"HOME": work});
    let did = reached(&mut client, &callbacks, &fence, (&env, &work), &files);
    assert_eq!(did, HashSet::from([format!("read {}", plain.display())]));
    client.ok("callbacks.close", json!({"callbacks": callbacks}));
}

/// A proxy that opens every tunnel, by where it is, and what was asked of it.
#[cfg(target_os = "linux")]
fn upstream() -> (String, std::sync::mpsc::Receiver<String>) {
    let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let at = format!("http://{}", listener.local_addr().unwrap());
    let (tells, told) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        for one in listener.incoming() {
            let mut one = one.unwrap();
            let mut line = String::new();
            let mut reader = BufReader::new(one.try_clone().unwrap());
            reader.read_line(&mut line).unwrap();
            if tells.send(line.trim_end().to_owned()).is_err() {
                return;
            }
            while reader.read_line(&mut line).unwrap() > 2 {}
            one.write_all(b"HTTP/1.1 200 Opened\r\n\r\n").unwrap();
        }
    });
    (at, told)
}

// REQ-COGANCHOR-011: what a worker's fence lets out of a cut network goes on through the proxy the
// worker's environment names, as it would go without a fence: through none where it names none,
// whatever its node's does. A worker given no environment has its node's.
#[cfg(target_os = "linux")]
#[test]
fn req_coganchor_011_a_fence_goes_on_through_the_proxy_of_its_worker() {
    let does = "import os, socket, urllib.parse\n\
                at = urllib.parse.urlsplit(os.environ['https_proxy'])\n\
                one = socket.create_connection((at.hostname, at.port))\n\
                one.sendall(b'CONNECT api.example.invalid:443 HTTP/1.1\\r\\n\\r\\n')\n\
                print(one.makefile('rb').readline().decode().split()[1])\n";
    let (nodes, of_node) = upstream();
    let (workers, of_worker) = upstream();
    for node in ["", &nodes] {
        let machine = Machine::new();
        let ctrl_dir = tempfile::tempdir_in("/tmp").unwrap();
        // The lower case is what counts where both are there.
        let env = [("https_proxy", node), ("all_proxy", ""), ("no_proxy", "")];
        let env = env.map(|(name, value)| (name, Path::new(value)));
        let started =
            StartedController::start_with(ctrl_dir.path(), &machine.runtime, &machine.state, &env);
        let mut client = RpcClient::connect(&started.socket);
        client.hello();
        let callbacks = client.ok("callbacks.open", json!({}))["callbacks"].clone();
        let given = |more: Value| {
            let mut env = json!({"PATH": "/usr/bin:/bin"});
            let more = more.as_object().unwrap().clone();
            env.as_object_mut().unwrap().extend(more);
            env
        };
        for (env, node_asked, worker_asked) in [
            (given(json!({"HTTPS_PROXY": workers})), false, true),
            (given(json!({})), false, false),
            (Value::Null, !node.is_empty(), false),
        ] {
            let flow = client.ok(
                "flows.start",
                json!({
                    "target": "local", "argv": ["/usr/bin/python3", "-c", does], "env": env,
                    "fence": {"read": ["/"], "online": false, "hosts": ["api.example.invalid"]},
                    "callbacks": callbacks,
                }),
            );
            let sub = flow["sub"].as_str().unwrap();
            client.told_until(sub, "flows.exited");
            // No such host is there to be reached otherwise.
            let opened = node_asked || worker_asked;
            let said = written(&mut client, sub, usize::MAX);
            assert_eq!(
                said,
                if opened { "200\n" } else { "502\n" },
                "{node:?} {env}"
            );
            let asked = [&of_node, &of_worker].map(|one| one.try_iter().collect::<Vec<_>>());
            let expected = [node_asked, worker_asked].map(|asked| {
                let line = "CONNECT api.example.invalid:443 HTTP/1.1".to_owned();
                Vec::from_iter(asked.then_some(line))
            });
            assert_eq!(asked, expected, "{node:?} {env}");
        }
        client.ok("callbacks.close", json!({"callbacks": callbacks}));
    }
}

// REQ-COGANCHOR-011: the socket of a fenced worker is named to its fence,
// which excepts it alone from the machine directory it keeps the worker out of, and nothing
// the fence was given to write in outlives a flow that is stopped.
#[cfg(target_os = "linux")]
#[test]
fn req_coganchor_011_a_fenced_flow_has_its_socket_and_leaves_nothing() {
    let machine = Machine::new();
    let ctrl_dir = tempfile::tempdir_in("/tmp").unwrap();
    let started = StartedController::start(ctrl_dir.path(), &machine.runtime, &machine.state);
    let mut client = RpcClient::connect(&started.socket);
    client.hello();
    let callbacks = client.ok("callbacks.open", json!({}))["callbacks"].clone();
    let does = "echo \"${HMZ_FLOW_CALLBACK#*:}\"; echo x > \"$TMPDIR/x\"; echo \"$TMPDIR\"; \
                while :; do echo y > \"$TMPDIR/$$\"; done";
    let flow = client.ok(
        "flows.start",
        json!({
            "target": "local",
            "argv": ["/bin/sh", "-c", does],
            "fence": {"rules": [["/", "read"]], "online": true},
            "callbacks": callbacks,
        }),
    );
    let said = written(&mut client, flow["sub"].as_str().unwrap(), 2);
    let (socket, scratch) = said.trim_end().split_once('\n').unwrap();
    assert!(Path::new(socket).exists() && Path::new(scratch).join("x").exists());

    let line = std::fs::read(format!("/proc/{}/cmdline", flow["pid"])).unwrap();
    let line: Vec<_> = line.split(|one| *one == 0).collect();
    let named = line.iter().position(|one| *one == b"--callback");
    let named = named.map(|at| String::from_utf8_lossy(line[at + 1]).into_owned());
    assert_eq!(named.as_deref(), Some(socket));

    client.ok("flows.stop", json!({"flow": flow["flow"]}));
    assert_eq!(left(&machine.runtime), Vec::<PathBuf>::new());
    client.ok("callbacks.close", json!({"callbacks": callbacks}));
}

// A flow belongs to the session that asked for it, and ends with it also
// where that ended before the flow had started.
#[test]
fn a_flow_ends_with_a_session_that_closed_as_it_started() {
    let machine = Machine::new();
    let ctrl_dir = tempfile::tempdir_in("/tmp").unwrap();
    let started = StartedController::start(ctrl_dir.path(), &machine.runtime, &machine.state);
    let ran = ctrl_dir.path().join("ran");

    // Held, the node's lock keeps the node from starting, and what asks for it waiting.
    std::fs::create_dir_all(machine.hmz()).unwrap();
    let lock = std::fs::File::create(machine.hmz().join("flow.json.lock")).unwrap();
    let lock = nix::fcntl::Flock::lock(lock, nix::fcntl::FlockArg::LockExclusive).unwrap();

    let mut client = RpcClient::connect(&started.socket);
    client.hello();
    let callbacks = client.ok("callbacks.open", json!({}))["callbacks"].clone();
    let does = "echo $$ > \"$0.new\" && mv \"$0.new\" \"$0\"; exec sleep 600";
    let asked = json!({
        "jsonrpc": "2.0", "id": 99, "method": "flows.start",
        "params": {
            "target": "local",
            "argv": ["/bin/sh", "-c", does, ran.to_str().unwrap()],
            "fence": {},
            "callbacks": callbacks,
        },
    });
    let asked = format!("{asked}\n");
    client.writer.write_all(asked.as_bytes()).unwrap();
    std::thread::sleep(Duration::from_millis(500));
    assert!(!machine.hmz().join("flow.sock").exists(), "the node waits");
    drop(client);
    std::thread::sleep(Duration::from_millis(500));
    drop(lock);

    // Another session's flow, asked for once the first is over, says the node is up.
    let mut client = RpcClient::connect(&started.socket);
    client.hello();
    let callbacks = client.ok("callbacks.open", json!({}))["callbacks"].clone();
    let flow = client.ok(
        "flows.start",
        json!({
            "target": "local", "argv": ["/bin/sleep", "2"], "fence": {}, "callbacks": callbacks,
        }),
    );
    client.told_until(flow["sub"].as_str().unwrap(), "flows.exited");
    let runs = std::fs::read_to_string(&ran).is_ok_and(|pid| {
        let pid = nix::unistd::Pid::from_raw(pid.trim().parse().unwrap());
        nix::sys::signal::kill(pid, None).is_ok()
    });
    assert!(!runs, "the worker outlives its session");
    client.ok("callbacks.close", json!({"callbacks": callbacks}));
}

// Nor does a flow outlive the control channel that asked for it, where that
// ended with the flow still starting.
#[test]
fn a_flow_ends_with_a_channel_that_closed_as_it_started() {
    let machine = Machine::new();
    let ran = tempfile::tempdir_in("/tmp").unwrap();
    // The node goes on for as long as this one is open.
    let mut kept = machine.attach_args(&["attach", "node", "--cap", "flow"]);
    kept.ok("node.hello", json!({"protocol": NODE_PROTOCOL}));
    for round in 0..10 {
        let mut channel = machine.attach_args(&["attach", "node", "--cap", "flow"]);
        channel.ok("node.hello", json!({"protocol": NODE_PROTOCOL}));
        channel.ok("node.configure", json!({}));
        let does = "echo $$ > \"$0\"; exec sleep 600";
        let at = ran.path().join(round.to_string());
        let start = json!({
            "jsonrpc": "2.0", "id": 99, "method": "flow.start",
            "params": {
                "flow": format!("f{round}"), "fence": {},
                "argv": ["/bin/sh", "-c", does, at.to_str().unwrap()],
            },
        });
        let mut stdin = channel.stdin.take().unwrap();
        stdin.write_all(format!("{start}\n").as_bytes()).unwrap();
        drop(stdin);
        channel.child.wait().unwrap();
    }
    std::thread::sleep(Duration::from_secs(1));
    let left: Vec<_> = std::fs::read_dir(ran.path())
        .unwrap()
        .filter_map(|one| {
            std::fs::read_to_string(one.unwrap().path())
                .ok()?
                .trim()
                .parse()
                .ok()
        })
        .map(nix::unistd::Pid::from_raw)
        // What is ended here is what this test started, and is still there only where it failed.
        .filter(|pid| nix::sys::signal::kill(*pid, nix::sys::signal::Signal::SIGKILL).is_ok())
        .collect();
    assert!(
        left.is_empty(),
        "{} workers outlive their channel",
        left.len()
    );
    kept.ok("node.hello", json!({"protocol": NODE_PROTOCOL}));
}

// `exec.output`: a client that is slow to read is not one that does not: what a command writes
// meanwhile waits in the command, and none of it is lost, nor the session closed over it.
#[test]
fn a_command_that_writes_faster_than_its_client_reads_waits() {
    let machine = Machine::new();
    let ctrl_dir = tempfile::tempdir_in("/tmp").unwrap();
    let work = ctrl_dir.path().join("ws");
    std::fs::create_dir(&work).unwrap();
    let started = StartedController::start(ctrl_dir.path(), &machine.runtime, &machine.state);
    let mut client = RpcClient::connect(&started.socket);
    client.hello();
    let exports = json!([{"virtual": "/w", "real": work}]);
    let opened = client.ok(
        "anchors.open",
        json!({"target": "local", "exports": exports}),
    );
    // More than may wait for a client, once it is written as the lines of a session.
    let pieces = 96;
    let writes = format!(
        "i=0; while [ $i -lt {pieces} ]; do head -c 1048576 /dev/zero; i=$((i + 1)); \
         echo $i > at; sleep 0.02; done"
    );
    let ran = client.ok(
        "exec.start",
        json!({
            "anchor": opened["anchor"], "argv": ["/bin/sh", "-c", writes], "cwd": "/w",
            "env": {"PATH": "/usr/bin:/bin"}, "tty": false,
        }),
    );
    std::thread::sleep(Duration::from_secs(5));
    let at = std::fs::read_to_string(work.join("at")).unwrap();
    let at: usize = at.trim().parse().unwrap();
    assert!(at < pieces / 2, "it wrote {at} MiB that nobody read");
    let told = client.told_until(ran["sub"].as_str().unwrap(), "exec.exited");
    assert_eq!(told.last().unwrap()["params"]["exit_code"], 0);
    let said = told.iter().filter(|one| one["method"] == "exec.output");
    let wrote = said.map(|one| {
        let data = one["params"]["data"].as_str().unwrap();
        data.len() / 4 * 3 - data.bytes().rev().take_while(|one| *one == b'=').count()
    });
    assert_eq!(wrote.sum::<usize>(), pieces << 20);
}

/// Of what [`anchor_of_much`] runs: how many `exec.output` it says, and how many bytes the data of
/// each is, 27 MiB in all.
const MUCH: (usize, usize) = (320, 87380);

/// An anchor whose one command has written `pieces` of [`MUCH`]'s size before it hears anything the
/// controller says of it, as a distant one has, and as many again at each `more`. The port it
/// listens at, under `secret`; then `said` once the controller has all of that, and the `exec.*`
/// calls it is made, in order: `exec.hold` is answered once no `more` can come.
fn anchor_of_much(
    secret: Secret,
    pieces: usize,
    more: UnboundedReceiver<()>,
) -> (u16, Receiver<(String, Value)>) {
    let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    listener.set_nonblocking(true).unwrap();
    let port = listener.local_addr().unwrap().port();
    let (tell, told) = std::sync::mpsc::channel();
    let serves = async move {
        let mut more = Some(more);
        let (over, near) = tokio::sync::watch::channel(());
        let mut over = Some(over);
        let listener = tokio::net::TcpListener::from_std(listener).unwrap();
        let (stream, _) = listener.accept().await.unwrap();
        let (secured, _) = psk::answer(stream, move |_| Some((String::new(), secret.clone())))
            .await
            .unwrap();
        let (peer, mut incoming) = Peer::open(secured);
        while let Some(said) = incoming.recv().await {
            let Incoming::Call(call) = said else { continue };
            let method = call.method.clone();
            match method.as_str() {
                "node.hello" => call.answer(Ok(json!({"protocol": NODE_PROTOCOL}))),
                "scope.open" => call.answer(Ok(json!({"exports": []}))),
                "exec.start" => {
                    call.answer(Ok(json!({"exec": "much"})));
                    let output =
                        json!({"exec": "much", "stream": "stdout", "data": "A".repeat(MUCH.1)});
                    let (peer, tell) = (peer.clone(), tell.clone());
                    let (mut more, over) = (more.take().unwrap(), over.take());
                    tokio::spawn(async move {
                        loop {
                            for _ in 0..pieces {
                                peer.notify("exec.output", output.clone()).unwrap();
                            }
                            // Whatever this is answered, it is once all before it has been taken.
                            let _ = peer.call("nothing", json!({})).await;
                            let _ = tell.send(("said".to_owned(), Value::Null));
                            if more.recv().await.is_none() {
                                break;
                            }
                        }
                        drop(over);
                    });
                }
                "exec.hold" => {
                    let _ = tell.send((method, call.params.clone()));
                    let mut near = near.clone();
                    tokio::spawn(async move {
                        let _ = near.changed().await;
                        call.answer(Ok(json!({})));
                    });
                }
                _ => {
                    if method.starts_with("exec.") {
                        let _ = tell.send((method, call.params.clone()));
                    }
                    call.answer(Ok(json!({})));
                }
            }
        }
    };
    std::thread::spawn(move || {
        tokio::runtime::Builder::new_current_thread()
            .enable_all()
            .build()
            .unwrap()
            .block_on(serves)
    });
    (port, told)
}

// `exec.output`, `exec.signal`: a command whose client is behind waits until all that had come of
// it has been sent on. Were it let go of before, more would come at every turn, and what the client
// sends it would wait behind each.
#[test]
fn a_command_waits_until_what_it_wrote_has_been_sent_on() {
    let machine = Machine::new();
    let ctrl_dir = tempfile::tempdir_in("/tmp").unwrap();
    let started = StartedController::start(ctrl_dir.path(), &machine.runtime, &machine.state);
    let secret = Secret::generate();
    let token = secret.text();
    let (_, no_more) = unbounded_channel();
    let (port, told) = anchor_of_much(secret, MUCH.0, no_more);
    let mut client = RpcClient::connect(&started.socket);
    client.hello();
    let target = format!("tcp://127.0.0.1:{port}");
    let opened = client.ok(
        "anchors.open",
        json!({"target": target, "token": token, "exports": []}),
    );
    let ran = client.ok(
        "exec.start",
        json!({
            "anchor": opened["anchor"], "argv": ["cat", "/dev/zero"], "cwd": "/w", "env": {},
            "tty": false,
        }),
    );
    let next = || told.recv_timeout(Duration::from_secs(60)).unwrap();
    let held = |is: bool| ("exec.hold".to_owned(), json!({"exec": "much", "held": is}));
    // Held once, before the client reads any of it.
    let mut first = [next(), next()];
    first.sort_by(|one, other| one.0.cmp(&other.0));
    assert_eq!(first, [held(true), ("said".to_owned(), Value::Null)]);

    // The client reads half, and more waits than a client may be behind by.
    let read = |client: &RpcClient| {
        let output = |one: &&Value| one["method"] == "exec.output";
        client.told.iter().filter(output).count()
    };
    while read(&client) < MUCH.0 / 2 {
        let said = client.hear();
        client.told.push(said);
    }
    client.ok("exec.signal", json!({"exec": ran["exec"], "sig": 15}));
    let signalled = ("exec.signal".to_owned(), json!({"exec": "much", "sig": 15}));
    assert_eq!(next(), signalled);

    while read(&client) < MUCH.0 {
        let said = client.hear();
        client.told.push(said);
    }
    assert_eq!(next(), held(false));
}

// `exec.output`, `exec.signal`: a client that reads by fits is behind again and again before a
// distant anchor has answered that the command is to wait. What it sends the command does not wait
// behind all of that: only what the command is to do now is said.
#[test]
fn what_a_command_is_sent_waits_behind_one_hold_alone() {
    let machine = Machine::new();
    let ctrl_dir = tempfile::tempdir_in("/tmp").unwrap();
    let started = StartedController::start(ctrl_dir.path(), &machine.runtime, &machine.state);
    let secret = Secret::generate();
    let token = secret.text();
    // Each time more than a client may be behind by.
    let (pieces, times) = (128, 3);
    let (more, asked) = unbounded_channel();
    let (port, told) = anchor_of_much(secret, pieces, asked);
    let mut client = RpcClient::connect(&started.socket);
    client.hello();
    let target = format!("tcp://127.0.0.1:{port}");
    let opened = client.ok(
        "anchors.open",
        json!({"target": target, "token": token, "exports": []}),
    );
    let ran = client.ok(
        "exec.start",
        json!({
            "anchor": opened["anchor"], "argv": ["cat", "/dev/zero"], "cwd": "/w", "env": {},
            "tty": false,
        }),
    );
    let next = || told.recv_timeout(Duration::from_secs(60)).unwrap();
    let mut asked = Vec::new();
    for time in 1..=times {
        if time > 1 {
            more.send(()).unwrap();
        }
        // All of it waits for the client before that reads any.
        loop {
            match next() {
                (said, _) if said == "said" => break,
                call => asked.push(call),
            }
        }
        std::thread::sleep(Duration::from_millis(500));
        let output = |one: &&Value| one["method"] == "exec.output";
        while client.told.iter().filter(output).count() < time * pieces {
            let said = client.hear();
            client.told.push(said);
        }
    }
    client.ok("exec.signal", json!({"exec": ran["exec"], "sig": 15}));
    drop(more);
    let signalled = ("exec.signal".to_owned(), json!({"exec": "much", "sig": 15}));
    while asked.last() != Some(&signalled) {
        asked.push(next());
    }
    // The one it had yet to answer, and what has become of it since.
    let before = &asked[..asked.len() - 1];
    assert!(before.len() <= 2, "{before:?}");
}

/// A callback connection of a worker, greeted: `said` is what the worker wrote of
/// `HMZ_FLOW_CALLBACK`.
fn called_back(said: &str) -> UnixStream {
    let (token, socket) = said.trim_end().split_once(':').unwrap();
    let mut worker = UnixStream::connect(socket).unwrap();
    let timeout = Some(Duration::from_secs(15));
    worker.set_read_timeout(timeout).unwrap();
    let hello = json!({"jsonrpc": "2.0", "method": "callback.hello", "params": {"token": token}});
    worker.write_all(format!("{hello}\n").as_bytes()).unwrap();
    worker
}

/// Hears until the controller says `method`, and what it said.
fn heard(client: &mut RpcClient, method: &str) -> Value {
    loop {
        let said = client.hear();
        if said["method"] == method {
            return said;
        }
        client.told.push(said);
    }
}

// What a worker asked and hung up on is given up at once, and nothing else is:
// not what another connection asked, nor what was answered already.
#[test]
fn a_callback_is_given_up_with_its_connection() {
    let machine = Machine::new();
    let ctrl_dir = tempfile::tempdir_in("/tmp").unwrap();
    let started = StartedController::start(ctrl_dir.path(), &machine.runtime, &machine.state);
    let mut client = RpcClient::connect(&started.socket);
    client.hello();
    let callbacks = client.ok("callbacks.open", json!({}))["callbacks"].clone();
    let flow = client.ok(
        "flows.start",
        json!({
            "target": "local",
            "argv": ["/bin/sh", "-c", "echo \"$HMZ_FLOW_CALLBACK\"; exec sleep 600"],
            "fence": {"rules": [], "online": true},
            "callbacks": callbacks,
        }),
    );
    let said = written(&mut client, flow["sub"].as_str().unwrap(), 1);
    let answers = |client: &mut RpcClient, asked: &Value, how: Value| {
        let mut answer = json!({"jsonrpc": "2.0", "id": asked["id"]});
        answer
            .as_object_mut()
            .unwrap()
            .extend(how.as_object().unwrap().clone());
        let line = format!("{answer}\n");
        client.writer.write_all(line.as_bytes()).unwrap();
    };

    let (mut one, mut two) = (called_back(&said), called_back(&said));
    one.write_all(b"one\n").unwrap();
    let first = heard(&mut client, "flows.callback");
    assert_eq!(first["params"]["line"], "one", "{first}");
    two.write_all(b"two\n").unwrap();
    let second = heard(&mut client, "flows.callback");
    assert_eq!(second["params"]["line"], "two", "{second}");

    // The worker goes on running, and waits on its other connection.
    drop(one);
    let given_up = heard(&mut client, "session.cancel");
    assert_eq!(given_up["params"], json!({"id": first["id"]}), "{given_up}");
    assert!(given_up.get("id").is_none(), "a notification: {given_up}");
    let given_up = json!({"error": {"code": -32800, "message": "The call was given up."}});
    answers(&mut client, &first, given_up);
    answers(
        &mut client,
        &second,
        json!({"result": {"line": "answered"}}),
    );
    let mut two = BufReader::new(two);
    let mut answered = String::new();
    two.read_line(&mut answered).unwrap();
    assert_eq!(answered, "answered\n");
    drop(two);

    // Lines sent at once before the connection closed are each called for, and given up; what
    // is no whole line is not one.
    let mut three = called_back(&said);
    three.write_all(b"three\nfour\nfi").unwrap();
    drop(three);
    for line in ["three", "four"] {
        let asked = heard(&mut client, "flows.callback");
        assert_eq!(asked["params"]["line"], line, "{asked}");
        let given_up = heard(&mut client, "session.cancel");
        assert_eq!(given_up["params"], json!({"id": asked["id"]}), "{given_up}");
        answers(&mut client, &asked, json!({"result": {}}));
    }

    // However much was sent ahead of its closing.
    let mut five = called_back(&said);
    // Room for all of it to be sent before any is answered: a Mac's sockets hold 8 KiB unasked.
    nix::sys::socket::setsockopt(&five, nix::sys::socket::sockopt::SndBuf, &(1 << 20)).unwrap();
    let long = |of: &str| of.repeat(FLOW_CALLBACK_MAX_BYTES);
    let sent = ["a", "b", "c"].map(long);
    five.write_all(format!("{}\n", sent.join("\n")).as_bytes())
        .unwrap();
    drop(five);
    for line in sent {
        let asked = heard(&mut client, "flows.callback");
        assert!(asked["params"]["line"] == line, "{}", asked["id"]);
        let given_up = heard(&mut client, "session.cancel");
        assert_eq!(given_up["params"], json!({"id": asked["id"]}), "{given_up}");
        answers(&mut client, &asked, json!({"result": {}}));
    }

    std::thread::sleep(Duration::from_millis(500));
    client.told.clear();
    client.ok("fence.able", json!({}));
    let more: Vec<_> = client
        .told
        .iter()
        .filter(|one| one["method"] == "session.cancel" || one["method"] == "flows.callback")
        .collect();
    assert!(more.is_empty(), "{more:?}");
    client.ok("flows.stop", json!({"flow": flow["flow"]}));
    client.ok("callbacks.close", json!({"callbacks": callbacks}));
}

/// What asks one thing after another on one connection, and says so where that is closed on it.
const ASKS: &str = r#"
import json, os, socket
token, at = os.environ["HMZ_FLOW_CALLBACK"].split(":", 1)
one = socket.socket(socket.AF_UNIX)
one.connect(at)
hello = {"jsonrpc": "2.0", "method": "callback.hello", "params": {"token": token}}
one.sendall(json.dumps(hello).encode() + b"\n")
said = one.makefile("rb")
print("up", flush=True)
while True:
    try:
        one.sendall(b"more\n")
        answered = said.readline()
    except OSError:
        answered = b""
    if not answered:
        os.write(1, b"cut off\n")
        break
"#;

/// A worker that is stopped is answered for as long as it is there: its session may have it go by
/// itself meanwhile, and it takes no session for gone that only stops it.
#[test]
fn a_worker_that_is_stopped_is_answered_until_it_is_gone() {
    let machine = Machine::new();
    let ctrl_dir = tempfile::tempdir_in("/tmp").unwrap();
    let started = StartedController::start(ctrl_dir.path(), &machine.runtime, &machine.state);
    let mut client = RpcClient::connect(&started.socket);
    client.hello();
    let callbacks = client.ok("callbacks.open", json!({}))["callbacks"].clone();
    for round in 0..10 {
        let flow = client.ok(
            "flows.start",
            json!({
                "target": "local",
                "argv": ["python3", "-c", ASKS],
                "fence": {},
                "callbacks": callbacks,
            }),
        );
        let sub = flow["sub"].as_str().unwrap();
        // What it asks is answered at once, up to the answer that it was stopped.
        let (mut asked, stops) = (0, format!("stops {round}"));
        loop {
            let said = client.hear();
            if said["id"] == *stops && said.get("method").is_none() {
                assert!(said.get("error").is_none(), "{said}");
                break;
            }
            if said["method"] != "flows.callback" {
                client.told.push(said);
                continue;
            }
            let answer = json!({"jsonrpc": "2.0", "id": said["id"], "result": {"line": "yes"}});
            let mut lines = format!("{answer}\n");
            asked += 1;
            if asked == 20 {
                let params = json!({"flow": flow["flow"]});
                let stop = json!({
                    "jsonrpc": "2.0", "id": stops, "method": "flows.stop", "params": params,
                });
                lines += &format!("{stop}\n");
            }
            client.writer.write_all(lines.as_bytes()).unwrap();
        }
        assert_eq!(written(&mut client, sub, 2), "up\n", "round {round}");
    }
    client.ok("callbacks.close", json!({"callbacks": callbacks}));
}

/// Lets the process `pid` open files below the number `most`, and says what it was let before.
#[cfg(target_os = "linux")]
fn may_open(pid: i32, most: libc::rlim_t) -> libc::rlim_t {
    let mut limit = libc::rlimit {
        rlim_cur: 0,
        rlim_max: 0,
    };
    // SAFETY: both limits are this function's own.
    let read = unsafe { libc::prlimit(pid, libc::RLIMIT_NOFILE, std::ptr::null(), &raw mut limit) };
    assert_eq!(read, 0, "{}", std::io::Error::last_os_error());
    let before = std::mem::replace(&mut limit.rlim_cur, most);
    // SAFETY: as above.
    let set = unsafe {
        libc::prlimit(
            pid,
            libc::RLIMIT_NOFILE,
            &raw const limit,
            std::ptr::null_mut(),
        )
    };
    assert_eq!(set, 0, "{}", std::io::Error::last_os_error());
    before
}

// REQ-COGANCHOR-011: a flow's socket outlives a while in which the node could
// not take its connections.
#[cfg(target_os = "linux")]
#[test]
fn req_coganchor_011_a_flow_keeps_its_socket_past_a_connection_not_taken() {
    let machine = Machine::new();
    let ctrl_dir = tempfile::tempdir_in("/tmp").unwrap();
    let started = StartedController::start(ctrl_dir.path(), &machine.runtime, &machine.state);
    let mut client = RpcClient::connect(&started.socket);
    client.hello();
    let callbacks = client.ok("callbacks.open", json!({}))["callbacks"].clone();
    let flow = client.ok(
        "flows.start",
        json!({
            "target": "local",
            "argv": ["/bin/sh", "-c", "echo \"$HMZ_FLOW_CALLBACK\"; exec sleep 600"],
            "fence": {"rules": [], "online": true},
            "callbacks": callbacks,
        }),
    );
    let said = written(&mut client, flow["sub"].as_str().unwrap(), 1);
    let record = std::fs::read(machine.hmz().join("flow.json")).unwrap();
    let record: Value = serde_json::from_slice(&record).unwrap();
    let node = i32::try_from(record["pid"].as_i64().unwrap()).unwrap();

    let before = may_open(node, 3);
    let mut worker = called_back(&said);
    std::thread::sleep(Duration::from_millis(500));
    may_open(node, before);
    worker
        .write_all(b"asked\n")
        .expect("the socket is still there");
    let asked = heard(&mut client, "flows.callback");
    assert_eq!(asked["params"]["line"], "asked", "{asked}");
    let answer = json!({"jsonrpc": "2.0", "id": asked["id"], "result": {"line": "answered"}});
    let line = format!("{answer}\n");
    client.writer.write_all(line.as_bytes()).unwrap();
    let mut answered = String::new();
    BufReader::new(worker).read_line(&mut answered).unwrap();
    assert_eq!(answered, "answered\n");
    client.ok("flows.stop", json!({"flow": flow["flow"]}));
    client.ok("callbacks.close", json!({"callbacks": callbacks}));
}

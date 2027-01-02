//! Nodes of one capability each, as `protocol/coganchor/coganchor.1.scd` and
//! `control.openrpc.json` state them: what may be asked for on a command line, what each serves
//! and nothing else, that each is a process that lives and dies apart from the others, and that
//! what an older build left in the machine directory is left alone and kept from what is fenced.

use std::io::{BufRead as _, BufReader, Read as _, Write as _};
use std::os::unix::net::{UnixListener, UnixStream};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::time::{Duration, Instant};

use coganchor::client::Edge;
use coganchor::net::{Secret, psk};
use coganchor::node::control::PROTOCOL;
use coganchor::pb;
use serde_json::{Value, json};

#[path = "common/alone.rs"]
mod alone;
mod common;
#[path = "common/session.rs"]
mod session;

use session::{Client, Machine, b64, fences, runs, waits};

const BIN: &str = env!("CARGO_BIN_EXE_coganchor");

/// The capabilities a shared node is started with.
const SHARED: [&str; 3] = ["work", "harness", "flow"];

/// How long anything here is waited for, at most.
const SOON: Duration = Duration::from_secs(30);

/// `coganchor`, or another build of it, with the places of `machine`.
fn command(machine: &Machine, program: &Path) -> Command {
    let mut command = Command::new(program);
    command
        .env("XDG_RUNTIME_DIR", &machine.runtime)
        .env("XDG_STATE_HOME", machine.root.join("state"))
        .env("HOME", &machine.user)
        .env("TMPDIR", machine.root.join("tmp"));
    command
}

/// The machine directory of `machine`, there from now on.
fn directory(machine: &Machine) -> PathBuf {
    use std::os::unix::fs::DirBuilderExt as _;

    let at = machine.runtime.join("hmz");
    let mut made = std::fs::DirBuilder::new();
    made.recursive(true).mode(0o700).create(&at).unwrap();
    at
}

/// A control channel on a program's standard input and output.
struct Channel {
    child: Child,
    asks: Option<ChildStdin>,
    said: BufReader<ChildStdout>,
    next: u64,
    /// What was read while something else was waited for.
    heard: Vec<Value>,
}

impl Channel {
    /// The one `line` carries, greeted and configured, and what the node said of itself.
    fn greeted(line: Command) -> (Channel, Value) {
        let mut channel = Channel::of(line);
        let hello = channel.ok("node.hello", json!({"protocol": PROTOCOL}));
        channel.ok("node.configure", json!({}));
        (channel, hello)
    }

    fn of(mut line: Command) -> Channel {
        let mut child = line
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit())
            .spawn()
            .unwrap();
        Channel {
            asks: child.stdin.take(),
            said: BufReader::new(child.stdout.take().unwrap()),
            child,
            next: 1,
            heard: Vec::new(),
        }
    }

    /// One to the shared node of `capability`, by `program`.
    fn attached(machine: &Machine, program: &Path, capability: &str) -> (Channel, Value) {
        let mut line = command(machine, program);
        line.args(["attach", "node", "--cap", capability, "--idle", "600"]);
        Channel::greeted(line)
    }

    fn hears(&mut self) -> Value {
        let mut line = String::new();
        assert!(self.said.read_line(&mut line).unwrap() > 0, "it has ended");
        serde_json::from_str(&line).unwrap()
    }

    fn call(&mut self, method: &str, params: Value) -> Value {
        let id = self.next;
        self.next += 1;
        let line = json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params});
        let asks = self.asks.as_mut().unwrap();
        asks.write_all(format!("{line}\n").as_bytes()).unwrap();
        loop {
            let said = self.hears();
            if said.get("method").is_none() && said["id"] == id {
                return said;
            }
            self.heard.push(said);
        }
    }

    fn ok(&mut self, method: &str, params: Value) -> Value {
        let said = self.call(method, params);
        assert!(said.get("error").is_none(), "{method}: {said}");
        said["result"].clone()
    }

    /// Ends the channel, and waits for its program to go.
    fn close(mut self) {
        drop(self.asks.take());
        let _ = self.child.wait();
    }
}

impl Drop for Channel {
    fn drop(&mut self) {
        drop(self.asks.take());
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

fn signalled(pid: i32, signal: nix::sys::signal::Signal) {
    nix::sys::signal::kill(nix::unistd::Pid::from_raw(pid), signal).unwrap();
}

/// The methods of the contract beside those every node serves, in its order.
fn methods() -> Vec<String> {
    let contract = include_str!("../../../protocol/coganchor/control.openrpc.json");
    let contract: Value = serde_json::from_str(contract).unwrap();
    let all = contract["methods"].as_array().unwrap().iter();
    all.map(|one| one["name"].as_str().unwrap().to_owned())
        .filter(|name| !name.starts_with("node.") && !name.starts_with("link."))
        .collect()
}

/// What the methods of a capability are called, as `Capability` of the contract states.
fn of(capability: &str) -> &'static [&'static str] {
    match capability {
        "work" => &["scope.", "fs.", "exec.", "tunnel."],
        "harness" => &["turn.", "home.", "state."],
        "flow" => &["flow."],
        _ => &[],
    }
}

// --- the command line ---------------------------------------------------------------------------

/// What does not go together, or is not there, is a usage error, which starts nothing and makes
/// nothing; the modes there were before among it, for which there is no other name.
#[test]
fn what_no_node_is_started_by_is_a_usage_error() {
    let machine = Machine::new();
    let [socket, record] = ["x.sock", "x.json"].map(|name| machine.root.join(name));
    let (listen, record_at) = (
        format!("unix:{}", socket.display()),
        record.to_str().unwrap().to_owned(),
    );
    let shared = ["--listen", &listen, "--record", &record_at];
    let served = format!("--export=/w:{}", machine.root.display());
    let node = |words: &[&'static str], more: &[&str]| -> Vec<String> {
        let words = ["node"].iter().chain(words).chain(more);
        words.map(|word| (*word).to_owned()).collect()
    };
    let mut lines = vec![
        // No capability, or no channel, or two.
        node(&["--control", "stdio"], &[]),
        node(&[], &shared),
        node(&["--cap", "work"], &[]),
        node(&["--cap", "work", "--control", "stdio"], &shared),
        // A shared node has a record, and only one has.
        node(&["--cap", "work"], &shared[..2]),
        node(&["--cap", "work"], &shared[2..]),
        node(&["--cap", "work", "--control", "stdio"], &shared[2..]),
        node(&["--cap", "work", "--control", "stdio", "--idle", "9"], &[]),
        // What is no channel, no socket, no time.
        node(&["--cap", "work", "--control", "pipe"], &[]),
        node(&["--cap", "work", "--control", "tcp:"], &[]),
        node(&["--cap", "work", "--listen", "unix:x.sock"], &shared[2..]),
        node(&["--cap", "work", "--idle", "0"], &shared),
        // A relay is on its own standard streams alone, and is nobody's shared node.
        node(&["--cap", "relay", "--control", "tcp:0"], &[]),
        node(&["--cap", "relay", "--control", "stdio"], &[&served]),
        node(&["--cap", "relay"], &shared),
    ];
    for capability in ["harness", "flow"] {
        // Turns and flows are the shared nodes' alone, and have no exports.
        for control in ["stdio", "tcp:0"] {
            lines.push(node(&["--cap", capability, "--control", control], &[]));
        }
        let exporting = [&[served.as_str()][..], &shared].concat();
        lines.push(node(&["--cap", capability], &exporting));
    }
    let others: [&[&str]; 10] = [
        &["attach", "node"],
        &["attach", "node", "--cap", "relay"],
        &["attach", "node", "--cap", "work", "--idle", "0"],
        // The modes there were.
        &["cog"],
        &["cog", "--plain", "--", "true"],
        &[&["cog"][..], &shared].concat(),
        &["anchor", "--control", "stdio"],
        &[&["anchor"][..], &shared].concat(),
        &["attach", "cog"],
        &["attach", "anchor"],
    ];
    lines.extend(others.map(|words| words.iter().map(|word| (*word).to_owned()).collect()));

    for words in lines {
        let ran = command(&machine, Path::new(BIN))
            .args(&words)
            .stdin(Stdio::null())
            .output()
            .unwrap();
        assert_eq!(ran.status.code(), Some(2), "{words:?}");
        assert!(ran.stdout.is_empty() && !ran.stderr.is_empty(), "{words:?}");
    }
    assert!(!socket.exists() && !record.exists());
    let made = machine.runtime.join("hmz");
    let made = std::fs::read_dir(made).into_iter().flatten().flatten();
    let made: Vec<_> = made.map(|one| one.file_name()).collect();
    assert!(
        !made.iter().any(|one| {
            let one = one.to_string_lossy();
            one.ends_with(".json") || one.ends_with(".sock")
        }),
        "{made:?}"
    );
}

/// The help lists the modes there are for others.
#[test]
fn the_help_lists_node_controller_and_attach() {
    let said = Command::new(BIN).arg("--help").output().unwrap();
    assert_eq!(said.status.code(), Some(0));
    let said = String::from_utf8(said.stdout).unwrap();
    let listed: Vec<&str> = said
        .lines()
        .skip_while(|line| *line != "Commands:")
        .skip(1)
        .take_while(|line| !line.is_empty())
        .filter_map(|line| line.strip_prefix("  ")?.split(' ').next())
        .filter(|word| !word.is_empty())
        .collect();
    let mut sorted = listed.clone();
    sorted.sort_unstable();
    assert_eq!(sorted, ["attach", "controller", "node"], "{said}");
}

// --- what each serves ---------------------------------------------------------------------------

/// Every method of the contract is one capability's, and a node of any other knows none of it:
/// whatever node of it the same machine has, and whatever the channel said as it was configured.
#[test]
fn a_node_serves_the_methods_of_its_capability_alone() {
    let machine = Machine::new();
    let methods = methods();
    let mut channels: Vec<(&str, Channel)> = SHARED
        .iter()
        .map(|one| (*one, Channel::attached(&machine, Path::new(BIN), one)))
        .map(|(one, (channel, hello))| {
            assert_eq!(hello["capability"], one);
            (one, channel)
        })
        .collect();
    for capability in ["relay", "work"] {
        let mut line = command(&machine, Path::new(BIN));
        line.args(["node", "--cap", capability, "--control", "stdio"]);
        let (channel, hello) = Channel::greeted(line);
        assert_eq!(hello["capability"], capability);
        channels.push((capability, channel));
    }
    for method in &methods {
        let whose: Vec<&str> = SHARED
            .into_iter()
            .filter(|one| of(one).iter().any(|kind| method.starts_with(kind)))
            .collect();
        assert_eq!(whose.len(), 1, "{method} is {whose:?}'s");
        for (capability, channel) in &mut channels {
            // Nothing it needs is given, so one that is served is refused for that, or does
            // nothing.
            let said = channel.call(method, json!({}));
            if *capability == whose[0] {
                assert_ne!(said["error"]["code"], -32601, "{capability}: {said}");
            } else {
                assert_eq!(
                    said["error"]["code"], -32601,
                    "{capability} {method}: {said}"
                );
                let why = format!("There is no method {method}.");
                assert_eq!(said["error"]["message"], why, "{capability}");
            }
        }
    }
}

/// What `Node.Hello` answers to a request of `scope` on the edge `e` of `channel`'s node, which
/// holds `secret` for it.
fn greets(channel: &mut Channel, secret: &Secret, scope: &str) -> pb::HelloReply {
    let listens = json!({"edge": "e", "side": "server", "unix": true, "tcp": false});
    let at = channel.ok("link.listen", listens);
    let at = at["unix"].as_str().unwrap().to_owned();
    let runtime = tokio::runtime::Runtime::new().unwrap();
    let hello = runtime.block_on(async {
        let asked = async {
            let socket = tokio::net::UnixStream::connect(at).await.unwrap();
            let edge = Edge::connect(psk::dial(socket, secret).await.unwrap())
                .await
                .unwrap();
            let protocol = PROTOCOL.to_owned();
            let mut node = edge.scoped(scope).node();
            let said = node.hello(pb::HelloRequest { protocol }).await;
            said.unwrap().into_inner()
        };
        tokio::time::timeout(SOON, asked).await.unwrap()
    });
    channel.ok("link.close", json!({"edge": "e"}));
    hello
}

/// `HelloReply.capability` is the one the node was started with, on an edge as on the control
/// channel, and in a scope that serves nothing as in one that does.
#[test]
fn an_edge_says_the_capability_of_its_node_whatever_its_scope_serves() {
    let machine = Machine::new();
    let served = machine.root.join("served");
    std::fs::create_dir_all(&served).unwrap();
    let served = served.canonicalize().unwrap();
    let served = served.to_str().unwrap();
    let exports = json!([{"virtual": served, "real": served}]);
    let kept = json!({"native": true, "tell": served});
    // How a scope is opened on a node of each, and how many exports its edges then name.
    let cases = [
        ("work", "scope.open", json!({"exports": []}), 0),
        ("work", "scope.open", json!({}), 0),
        ("work", "scope.open", json!({"exports": exports}), 1),
        ("harness", "state.offer", json!({"options": {}}), 0),
        ("harness", "state.offer", json!({"options": kept}), 1),
    ];
    for (capability, method, mut params, exports) in cases {
        let secret = Secret::generate();
        let mut line = command(&machine, Path::new(BIN));
        line.args(["attach", "node", "--cap", capability, "--idle", "600"]);
        let mut channel = Channel::of(line);
        let hello = channel.ok("node.hello", json!({"protocol": PROTOCOL}));
        assert_eq!(hello["capability"], capability);
        let secrets = json!({"edge_secrets": {"e": secret.text()}});
        channel.ok("node.configure", secrets);
        params["scope"] = json!("s1");
        channel.ok(method, params.clone());
        let said = greets(&mut channel, &secret, "s1");
        assert_eq!(said.capability, capability, "{method} {params}");
        assert_eq!(said.exports.len(), exports, "{method} {params}");
        channel.close();
    }
}

/// A controller of another major version, or of a later minor one, is refused at hello.
#[test]
fn a_controller_of_another_version_is_refused() {
    let machine = Machine::new();
    for capability in SHARED {
        for protocol in ["3.9.0", "3.8.0", "3.0.0", "4.2.0", "5.0.0"] {
            let mut line = command(&machine, Path::new(BIN));
            line.args(["attach", "node", "--cap", capability]);
            let mut channel = Channel::of(line);
            let said = channel.call("node.hello", json!({"protocol": protocol}));
            assert_eq!(
                said["error"]["code"], 426,
                "{capability} {protocol}: {said}"
            );
            assert_eq!(said["error"]["data"], json!({"protocol": PROTOCOL}));
        }
    }
}

/// The anchor at a `tcp://` target is somebody's who has to start it again: where it is of an
/// older release, what refuses it says so, and as what.
#[test]
fn an_older_node_at_a_tcp_target_is_refused_with_what_to_start() {
    use coganchor::net::{Secret, psk};
    use tokio::io::{AsyncBufReadExt as _, AsyncWriteExt as _};

    let runtime = tokio::runtime::Runtime::new().unwrap();
    let listener = runtime
        .block_on(tokio::net::TcpListener::bind("127.0.0.1:0"))
        .unwrap();
    let port = listener.local_addr().unwrap().port();
    let token = Secret::generate().text();
    let secret = Secret::read(&token).unwrap();
    // As a node of 3.9.0 answers a hello of another major version.
    runtime.spawn(async move {
        while let Ok((stream, _)) = listener.accept().await {
            let secret = Secret::read(&secret.text()).unwrap();
            let found =
                move |identity: &str| coganchor::net::secret::find([("it", &secret)], identity);
            let Ok((stream, _)) = psk::answer(stream, found).await else {
                continue;
            };
            let (read, mut write) = tokio::io::split(stream);
            let mut lines = tokio::io::BufReader::new(read).lines();
            while let Ok(Some(line)) = lines.next_line().await {
                let asked: Value = serde_json::from_str(&line).unwrap();
                let spoken = asked["params"]["protocol"].as_str().unwrap_or_default();
                let said = json!({"jsonrpc": "2.0", "id": asked["id"], "error": {
                    "code": 426, "data": {"protocol": "3.9.0"}, "message": format!(
                        "the target speaks protocol 3.9.0, this Humanize speaks {spoken}"
                    ),
                }});
                let _ = write.write_all(format!("{said}\n").as_bytes()).await;
            }
        }
    });
    let machine = Machine::new();
    let mut client = machine.client();
    let target = format!("tcp://127.0.0.1:{port}");
    for (method, params) in [
        (
            "anchors.open",
            json!({"target": target, "token": token, "exports": []}),
        ),
        ("targets.check", json!({"target": target, "token": token})),
    ] {
        let (code, why) = client.refused(method, params);
        assert_eq!(code, 426, "{method}: {why}");
        for named in [
            "3.9.0",
            coganchor::node::control::SPOKEN,
            &target,
            "coganchor node --cap work --control tcp:",
        ] {
            assert!(why.contains(named), "{method}: {named}: {why}");
        }
    }
}

// --- lives of their own -------------------------------------------------------------------------

/// What one capability runs, started through a controller, which says each line it is given again.
struct Running {
    capability: &'static str,
    handle: Value,
    sub: Value,
    pid: i32,
}

/// Reads lines, and says each again.
const ECHOES: &str = "echo up; while read line; do echo \"again $line\"; done";

impl Running {
    fn new(client: &mut Client, machine: &Machine, capability: &'static str) -> Running {
        let env = machine.env();
        let argv = ["/bin/sh", "-c", ECHOES];
        let record = format!("{capability}.json");
        let (said, handle) = match capability {
            "work" => {
                let exports = json!([{"virtual": "/w", "real": machine.root}]);
                let opened = client.ok(
                    "anchors.open",
                    json!({"target": "local", "exports": exports}),
                );
                let said = client.ok(
                    "exec.start",
                    json!({
                        "anchor": opened["anchor"], "argv": argv, "cwd": "/w", "env": env,
                        "tty": false,
                    }),
                );
                let handle = said["exec"].clone();
                (said, handle)
            }
            "harness" => {
                let said = client.turn(machine, ECHOES, json!({}));
                let handle = said["turn"].clone();
                (said, handle)
            }
            // Its worker has no standard input: it asks for its lines instead.
            _ => {
                let callbacks = client.ok("callbacks.open", json!({}))["callbacks"].clone();
                let go = machine.root.join("flow.in");
                std::fs::write(&go, "").unwrap();
                let does = "echo up; tail -n +1 -f \"$0\" | while read line; do \
                            echo \"again $line\"; done";
                let said = client.ok(
                    "flows.start",
                    json!({
                        "target": "local", "argv": ["/bin/sh", "-c", does, go], "env": env,
                        "fence": {}, "callbacks": callbacks,
                    }),
                );
                let handle = said["flow"].clone();
                (said, handle)
            }
        };
        let sub = said["sub"].clone();
        client.wrote(&sub, "up\n");
        let pid = machine.node(&record).expect("its node has a record");
        Running {
            capability,
            handle,
            sub,
            pid,
        }
    }

    /// Whether it still does what it is told.
    fn echoes(&self, client: &mut Client, machine: &Machine, word: &str) {
        let data = b64(&format!("{word}\n"));
        match self.capability {
            "work" => {
                client.ok("exec.stdin", json!({"exec": self.handle, "data": data}));
            }
            "harness" => {
                client.ok("turns.stdin", json!({"turn": self.handle, "data": data}));
            }
            _ => {
                let at = machine.root.join("flow.in");
                let mut file = std::fs::File::options().append(true).open(at).unwrap();
                writeln!(file, "{word}").unwrap();
            }
        }
        client.wrote(&self.sub, &format!("again {word}\n"));
    }
}

/// A node that is killed takes what it ran with it, which is told as ended, and nothing of the
/// others: what they run goes on, in the same processes; and the next to need it has another.
#[test]
fn a_node_killed_ends_nothing_of_another_capability() {
    for victim in SHARED {
        let machine = Machine::new();
        let mut client = machine.client();
        let running = SHARED.map(|one| Running::new(&mut client, &machine, one));
        let mut pids: Vec<i32> = running.iter().map(|one| one.pid).collect();
        pids.sort_unstable();
        pids.dedup();
        assert_eq!(pids.len(), 3, "each is a process of its own");

        let (killed, others): (Vec<_>, Vec<_>) = running
            .into_iter()
            .partition(|one| one.capability == victim);
        signalled(killed[0].pid, nix::sys::signal::Signal::SIGKILL);
        assert!(waits(SOON, || !runs(killed[0].pid)));
        let ended = client.ended(&killed[0].sub);
        assert_eq!(ended.code(), 255, "{victim}: {}", ended.exited);

        for (nth, one) in others.iter().enumerate() {
            one.echoes(&mut client, &machine, &format!("past {victim} {nth}"));
            let now = machine.node(&format!("{}.json", one.capability));
            assert_eq!(now, Some(one.pid), "{victim}: {}", one.capability);
            assert!(runs(one.pid));
        }
        let again = Running::new(&mut client, &machine, victim);
        assert_ne!(again.pid, killed[0].pid);
        again.echoes(&mut client, &machine, "anew");
        for one in &others {
            one.echoes(&mut client, &machine, "still");
        }
    }
}

/// Of several started at once for one capability, one listens, and serves them all.
#[test]
fn started_at_once_they_share_one_node() {
    for capability in SHARED {
        let machine = Machine::new();
        let mut started: Vec<Channel> = (0..6)
            .map(|_| {
                let mut line = command(&machine, Path::new(BIN));
                line.args(["attach", "node", "--cap", capability, "--idle", "600"]);
                Channel::of(line)
            })
            .collect();
        let pids: Vec<Value> = started
            .iter_mut()
            .map(|one| one.ok("node.hello", json!({"protocol": PROTOCOL}))["pid"].clone())
            .collect();
        assert!(
            pids.iter().all(|pid| *pid == pids[0]),
            "{capability}: {pids:?}"
        );
        let recorded = machine.node(&format!("{capability}.json")).map(i64::from);
        assert_eq!(recorded, pids[0].as_i64());
    }
}

/// A node of another build gives its place to one of this, serves what it has to its end, and
/// goes; those of the other capabilities, of that build too, are none the wiser.
#[test]
fn a_node_of_another_build_is_drained_alone() {
    let shelf = tempfile::tempdir().unwrap();
    let other = shelf.path().join("coganchor");
    common::copy_executable(BIN, &other);
    for capability in SHARED {
        let machine = Machine::new();
        let hmz = machine.runtime.join("hmz");
        let mut old = SHARED.map(|one| (one, Channel::attached(&machine, &other, one)));
        let pid_of = |hello: &Value| hello["pid"].as_i64().unwrap() as i32;
        let (new, hello) = Channel::attached(&machine, Path::new(BIN), capability);
        for (one, (channel, was)) in &mut old {
            let now = machine.node(&format!("{one}.json")).unwrap();
            let replaced = *one == capability;
            assert_eq!(now != pid_of(was), replaced, "{capability}: {one}");
            assert_eq!(now == pid_of(&hello), replaced, "{capability}: {one}");
            // Each still serves the channel it has.
            channel.ok("node.hello", json!({"protocol": PROTOCOL}));
            assert!(runs(pid_of(was)), "{capability}: {one}");
        }
        for (one, (channel, was)) in old {
            channel.close();
            if one == capability {
                assert!(waits(SOON, || !runs(pid_of(&was))), "{one} stayed");
                assert!(hmz.join(format!("{one}.sock")).exists());
                assert!(runs(pid_of(&hello)));
            } else {
                // Idle for no such time yet.
                assert!(runs(pid_of(&was)), "{capability}: {one}");
            }
        }
        new.close();
    }
}

/// With no channel open for its idle time a node ends, and takes its socket with it, each by
/// itself.
#[test]
fn each_ends_once_idle() {
    let machine = Machine::new();
    let held = Channel::attached(&machine, Path::new(BIN), "flow");
    let pids = ["work", "harness"].map(|capability| {
        let mut line = command(&machine, Path::new(BIN));
        line.args(["attach", "node", "--cap", capability, "--idle", "1"]);
        let (channel, hello) = Channel::greeted(line);
        channel.close();
        (capability, hello["pid"].as_i64().unwrap() as i32)
    });
    for (capability, pid) in pids {
        assert!(waits(SOON, || !runs(pid)), "{capability} stayed");
        let socket = machine.runtime.join(format!("hmz/{capability}.sock"));
        assert!(!socket.exists(), "{capability}");
    }
    assert!(runs(held.1["pid"].as_i64().unwrap() as i32));
}

/// A connection that does not begin with a hello is closed: one that says something else at once,
/// a callback's greeting among it, and one that says nothing within 30 seconds.
#[test]
fn what_says_no_hello_is_closed_by_each() {
    let machine = Machine::new();
    let _held = SHARED.map(|one| Channel::attached(&machine, Path::new(BIN), one));
    let connected = |capability: &str| {
        let at = machine.runtime.join(format!("hmz/{capability}.sock"));
        let stream = UnixStream::connect(at).unwrap();
        stream
            .set_read_timeout(Some(Duration::from_secs(60)))
            .unwrap();
        stream
    };
    for capability in SHARED {
        for first in [
            json!({"jsonrpc": "2.0", "id": 1, "method": "node.configure", "params": {}}),
            json!({"jsonrpc": "2.0", "method": "callback.hello", "params": {"token": "0"}}),
            json!({"hello": "something else"}),
        ] {
            let mut stranger = connected(capability);
            stranger.write_all(format!("{first}\n").as_bytes()).unwrap();
            let mut said = String::new();
            let _ = stranger.read_to_string(&mut said);
            assert_eq!(said, "", "{capability}: {first}");
        }
    }
    let began = Instant::now();
    let silent = SHARED.map(|one| (one, connected(one)));
    for (capability, mut stranger) in silent {
        let mut said = String::new();
        stranger.read_to_string(&mut said).unwrap();
        assert_eq!(said, "", "{capability}");
        let took = began.elapsed();
        let about = Duration::from_secs(29)..Duration::from_secs(50);
        assert!(about.contains(&took), "{capability}: {took:?}");
    }
}

// --- an older build beside it -------------------------------------------------------------------

/// The names of the shared nodes of an older build.
const OLD: [&str; 3] = ["cog", "anchor", "node"];

/// What an older build has in the machine directory: a process each that every signal ends, its
/// record, its lock, its log and its socket.
struct Older {
    processes: Vec<Child>,
    _locks: Vec<nix::fcntl::Flock<std::fs::File>>,
    sockets: Vec<UnixListener>,
    files: Vec<(PathBuf, Vec<u8>, std::time::SystemTime)>,
}

impl Older {
    fn new(machine: &Machine) -> Older {
        let hmz = directory(machine);
        let mut older = Older {
            processes: Vec::new(),
            _locks: Vec::new(),
            sockets: Vec::new(),
            files: Vec::new(),
        };
        for name in OLD {
            let process = Command::new("sleep").arg("600").spawn().unwrap();
            let socket = hmz.join(format!("{name}.sock"));
            let record = json!({
                "pid": process.id(), "started": 1.0, "socket": socket, "version": "coganchor 0.0.0",
                "protocol": "3.9.0", "digest": "0123456789abcdef",
                "capabilities": ["work", "harness", "flow"],
            });
            let lock = hmz.join(format!("{name}.json.lock"));
            for (at, text) in [
                (hmz.join(format!("{name}.json")), record.to_string()),
                (hmz.join(format!("{name}.log")), "said before\n".to_owned()),
                (lock.clone(), String::new()),
            ] {
                std::fs::write(&at, &text).unwrap();
                let changed = std::fs::metadata(&at).unwrap().modified().unwrap();
                older.files.push((at, text.into_bytes(), changed));
            }
            let held = std::fs::File::open(lock).unwrap();
            let held = nix::fcntl::Flock::lock(held, nix::fcntl::FlockArg::LockExclusive);
            older._locks.push(held.unwrap());
            let listener = UnixListener::bind(socket).unwrap();
            listener.set_nonblocking(true).unwrap();
            older.sockets.push(listener);
            older.processes.push(process);
        }
        older
    }

    /// Whether nothing was done to any of it.
    fn is_left_alone(&mut self) {
        for (process, name) in self.processes.iter_mut().zip(OLD) {
            let ended = process.try_wait().unwrap();
            assert!(ended.is_none(), "{name} was signalled: {ended:?}");
        }
        for (listener, name) in self.sockets.iter().zip(OLD) {
            let asked = listener.accept().map(drop).map_err(|why| why.kind());
            let nobody = Err(std::io::ErrorKind::WouldBlock);
            assert_eq!(asked, nobody, "{name} was connected to");
        }
        for (at, text, changed) in &self.files {
            assert_eq!(&std::fs::read(at).unwrap(), text, "{}", at.display());
            let now = std::fs::metadata(at).unwrap().modified().unwrap();
            assert_eq!(now, *changed, "{}", at.display());
        }
    }
}

impl Drop for Older {
    fn drop(&mut self) {
        for process in &mut self.processes {
            let _ = process.kill();
            let _ = process.wait();
        }
    }
}

/// An older build's processes and files are neither asked, signalled, changed nor removed by what
/// starts, runs and ends beside them.
#[test]
fn what_an_older_build_left_is_left_alone() {
    let machine = Machine::new();
    let mut older = Older::new(&machine);
    let mut client = machine.client();
    let running = SHARED.map(|one| Running::new(&mut client, &machine, one));
    for one in &running {
        one.echoes(&mut client, &machine, "beside");
    }
    older.is_left_alone();
    for one in &running {
        signalled(one.pid, nix::sys::signal::Signal::SIGTERM);
    }
    for one in &running {
        assert!(waits(SOON, || !runs(one.pid)), "{}", one.capability);
    }
    older.is_left_alone();
}

/// Lists the directory named to it, and says which of the files after it it reads.
const LOOKS: &str = r#"
import json, os, sys
def reads(at):
    try:
        open(at).close()
        return True
    except OSError:
        return False
try:
    listed = sorted(os.listdir(sys.argv[1]))
except OSError:
    listed = []
print(json.dumps({"listed": listed, "reads": [at for at in sys.argv[2:] if reads(at)]}), flush=True)
"#;

/// A fence hides the machine directory and not a list of names in it: what an older build has
/// there is kept from a turn, from a command of one on its target and from a flow's worker,
/// whatever puts their fence up.
#[test]
fn what_an_older_build_left_is_kept_from_what_is_fenced() {
    if !fences() {
        return;
    }
    let machine = Machine::new();
    let older = Older::new(&machine);
    let hmz = machine.runtime.join("hmz");
    let mut client = machine.client();
    let found = Command::new("python3")
        .args(["-c", "import sys; print(sys.executable)"])
        .output()
        .unwrap();
    let python = String::from_utf8(found.stdout).unwrap().trim().to_owned();
    let mut argv = vec![
        python,
        "-c".to_owned(),
        LOOKS.to_owned(),
        hmz.to_str().unwrap().to_owned(),
    ];
    let files = older.files.iter().map(|(at, ..)| at.to_str().unwrap());
    argv.extend(files.map(str::to_owned));
    // Each is there to be found where nothing holds the program.
    let turn = client.ok("turns.start", json!({"argv": argv, "env": machine.env()}));
    let open: Value = serde_json::from_str(&client.ended(&turn["sub"]).text()).unwrap();
    assert_eq!(open["reads"].as_array().unwrap().len(), older.files.len());

    let works = machine.root.join("target");
    std::fs::create_dir_all(&works).unwrap();
    let native = json!({
        "target": format!("local:{}", works.display()), "workspace": works, "native": true,
    });
    let mut bare = machine.fence(&[], &[]);
    // What a target is asked to hold its own programs to.
    bare["policy"]["drawn"] = json!([["/", "read"]]);
    let mut ways = vec![("a turn", "landlock", json!({"fence": bare}))];
    ways.push((
        "a turn on a target",
        "",
        json!({"fence": bare, "cog": native}),
    ));
    if cfg!(target_os = "linux") {
        let able = Command::new(BIN)
            .args(["internal", "able", "--sandbox=bwrap"])
            .output()
            .unwrap();
        let able: Value = serde_json::from_slice(&able.stdout).unwrap();
        if able["fs"] == true {
            let mut held = bare.clone();
            held["sandbox"] = json!("bwrap");
            ways.push(("a turn in bubblewrap", "bwrap", json!({"fence": held})));
        } else {
            let required = std::env::var_os("HMZ_BUBBLEWRAP_REQUIRED").is_some();
            assert!(!required, "bubblewrap puts up no fence here: {able}");
        }
    }
    for (way, backend, more) in ways {
        let mut params = json!({"argv": argv, "env": machine.env(), "cwd": machine.root});
        for (key, value) in more.as_object().unwrap() {
            params[key] = value.clone();
        }
        let turn = client.ok("turns.start", params);
        if cfg!(target_os = "linux") && !backend.is_empty() {
            assert_eq!(turn["backend"], backend, "{way}: {turn}");
        }
        let ended = client.ended(&turn["sub"]);
        let said: Value = serde_json::from_str(&ended.text())
            .unwrap_or_else(|_| panic!("{way} did not run: {ended:?}"));
        assert_eq!(said["reads"], json!([]), "{way}");
        for (at, ..) in &older.files {
            let name = at.file_name().unwrap().to_str().unwrap();
            let listed = said["listed"].as_array().unwrap();
            assert!(!listed.iter().any(|one| one == name), "{way} finds {name}");
        }
    }
    let callbacks = client.ok("callbacks.open", json!({}))["callbacks"].clone();
    let rules = json!({"rules": [["/", "read"]], "online": true});
    let flow = client.ok(
        "flows.start",
        json!({
            "target": "local", "argv": argv, "env": machine.env(), "fence": rules,
            "callbacks": callbacks,
        }),
    );
    let ended = client.ended(&flow["sub"]);
    let said: Value = serde_json::from_str(&ended.text())
        .unwrap_or_else(|_| panic!("the worker did not run: {ended:?}"));
    assert_eq!(said["reads"], json!([]), "a flow's worker");
}

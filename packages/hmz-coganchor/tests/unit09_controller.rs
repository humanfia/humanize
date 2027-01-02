//! `coganchor controller`: started on a socket of its own, driven as a client drives it.

use std::io::{BufRead, BufReader, Write};
use std::os::unix::net::UnixStream;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::mpsc::{Receiver, Sender, channel};
use std::time::{Duration, Instant};

use base64::Engine as _;
use coganchor::controller::PROTOCOL;
use coganchor::net::lines::{Call, Incoming, Peer};
use coganchor::net::{Secret, psk};
use coganchor::node::control::PROTOCOL as NODE_PROTOCOL;
use serde_json::{Value, json};
use tokio::sync::mpsc::{UnboundedReceiver, unbounded_channel};

mod common;

const BIN: &str = env!("CARGO_BIN_EXE_coganchor");

/// What a client a minor version newer than the controller speaks, which it refuses.
fn newer(protocol: &str) -> String {
    let mut parts = protocol.split('.');
    let major = parts.next().unwrap();
    let minor: u32 = parts.next().unwrap().parse().unwrap();
    format!("{major}.{}.0", minor + 1)
}

fn b64(data: &[u8]) -> String {
    base64::engine::general_purpose::STANDARD.encode(data)
}

fn unb64(said: &Value) -> Vec<u8> {
    base64::engine::general_purpose::STANDARD
        .decode(said.as_str().unwrap())
        .unwrap()
}

/// A controller started for one test, stopped when the test ends, with the shared anchor and
/// cog of the test's own machine directory it started.
struct Started {
    pid: i32,
    socket: PathBuf,
    record: PathBuf,
    /// The machine directory the test gives it, where the shared anchor and cog listen.
    machine: PathBuf,
    /// Its standard error: its log, at `info`.
    log: PathBuf,
}

impl Started {
    /// Asserts that every edge the controller brought up came up on a Unix socket, which is
    /// what an edge between two nodes of this machine is: none fell back from one to TCP, on
    /// every address, which is not what these tests mean to exercise.
    fn edges_on_unix(&self) {
        let log = std::fs::read_to_string(&self.log).unwrap_or_default();
        let by = |said: &str| -> Vec<String> {
            log.lines()
                .filter_map(|line| line.split_once(said))
                .map(|(_, way)| way.trim().to_owned())
                .collect()
        };
        let up = by(" came up by ");
        assert!(!up.is_empty(), "no edge came up: {log}");
        assert!(
            up.iter()
                .chain(&by(" up again by "))
                .all(|way| way == "unix"),
            "{log}"
        );
        assert!(!log.contains(" not up by unix"), "{log}");
    }

    /// The pid the record `name` of the machine directory says.
    fn node(&self, name: &str) -> Option<i64> {
        std::fs::read(self.machine.join(name))
            .ok()
            .and_then(|raw| serde_json::from_slice::<Value>(&raw).ok())
            .and_then(|said| said["pid"].as_i64())
    }
}

impl Drop for Started {
    fn drop(&mut self) {
        let nodes = [self.node("anchor.json"), self.node("cog.json")];
        for pid in [Some(i64::from(self.pid))]
            .into_iter()
            .chain(nodes)
            .flatten()
        {
            let _ = nix::sys::signal::kill(
                nix::unistd::Pid::from_raw(pid as i32),
                nix::sys::signal::Signal::SIGTERM,
            );
        }
    }
}

/// The longest path a Unix socket is bound at, the macOS limit.
const LONGEST: usize = 103;

/// The longest socket an edge between two nodes of the machine directory in `dir` is bound at.
fn edge_socket(dir: &Path) -> PathBuf {
    dir.join("hmz").join("edge-0000000000000000.sock")
}

/// A directory of the test's own, which [`start`] makes its controller's machine directory in:
/// under the temporary directory, or under `/tmp` where that leaves no room for an edge's
/// socket in it.
fn short() -> tempfile::TempDir {
    let fits = |root: &Path| edge_socket(&root.join(".tmpXXXXXX")).as_os_str().len() <= LONGEST;
    let temporary = std::env::temp_dir();
    let root = if fits(&temporary) {
        temporary
    } else {
        PathBuf::from("/tmp")
    };
    tempfile::tempdir_in(root).unwrap()
}

/// Panics where an edge's socket in the machine directory in `runtime` would be too long a
/// path: an edge there would fall back to TCP, a transport these tests do not mean to exercise.
fn fits(runtime: &Path) {
    let edge = edge_socket(runtime);
    let length = edge.as_os_str().len();
    assert!(
        length <= LONGEST,
        "{}: {length} bytes, too long for an edge's socket; run with a shorter TMPDIR",
        edge.display()
    );
}

/// Starts a controller whose machine directory is in `dir`, which has to leave room for the
/// socket of an edge between two nodes there: one that would not fit falls back to TCP.
fn start(dir: &Path, idle: &str, stdin: &str) -> Result<Started, String> {
    fits(dir);
    start_in(dir, dir, idle, stdin)
}

/// As [`start`], with `runtime` as the `XDG_RUNTIME_DIR` its shared anchor and cog listen under.
fn start_in(dir: &Path, runtime: &Path, idle: &str, stdin: &str) -> Result<Started, String> {
    let socket = dir.join("run").join("c.sock");
    let record = dir.join("c.json");
    // To a file: the controller keeps its standard error, which a pipe would wait on.
    let errors = dir.join(format!("err.{}", std::process::id()));
    let mut child = Command::new(BIN)
        .args(["controller", "--log-level=info", "--socket"])
        .arg(&socket)
        .arg("--record")
        .arg(&record)
        .args(["--idle", idle])
        // The machine directory, where a shared anchor listens, is the test's own.
        .env("XDG_RUNTIME_DIR", runtime)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(std::fs::File::create(&errors).unwrap())
        .spawn()
        .unwrap();
    child
        .stdin
        .take()
        .unwrap()
        .write_all(stdin.as_bytes())
        .unwrap();
    let done = child.wait_with_output().unwrap();
    let said = String::from_utf8_lossy(&done.stdout).into_owned();
    match said.trim().strip_prefix("listening ") {
        Some(pid) if done.status.success() => Ok(Started {
            pid: pid.parse().unwrap(),
            socket,
            record,
            machine: runtime.join("hmz"),
            log: errors,
        }),
        _ => Err(std::fs::read_to_string(&errors).unwrap_or_default()),
    }
}

/// One client session.
struct Client {
    writer: UnixStream,
    reader: BufReader<UnixStream>,
    next: u64,
    /// Notifications read while waiting for an answer.
    heard: Vec<Value>,
}

impl Client {
    fn connect(socket: &Path) -> Client {
        let stream = UnixStream::connect(socket).unwrap();
        stream
            .set_read_timeout(Some(Duration::from_secs(30)))
            .unwrap();
        Client {
            reader: BufReader::new(stream.try_clone().unwrap()),
            writer: stream,
            next: 1,
            heard: Vec::new(),
        }
    }

    fn send_line(&mut self, line: &str) {
        self.writer.write_all(line.as_bytes()).unwrap();
        self.writer.write_all(b"\n").unwrap();
    }

    fn read(&mut self) -> Value {
        let mut line = String::new();
        assert!(self.reader.read_line(&mut line).unwrap() > 0, "closed");
        serde_json::from_str(&line).unwrap()
    }

    /// Calls `method`, returning its whole response.
    fn call(&mut self, method: &str, params: Value) -> Value {
        let id = self.next;
        self.next += 1;
        let line = json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params});
        self.send_line(&line.to_string());
        loop {
            let said = self.read();
            if said.get("id") == Some(&json!(id)) {
                return said;
            }
            assert!(said.get("method").is_some(), "{said}");
            self.heard.push(said);
        }
    }

    fn ok(&mut self, method: &str, params: Value) -> Value {
        let said = self.call(method, params);
        assert!(said.get("error").is_none(), "{method}: {said}");
        said["result"].clone()
    }

    /// Reads notifications until `method` for `sub`, returning those for `sub` before it.
    fn until(&mut self, method: &str, sub: &Value) -> (Vec<Value>, Value) {
        let mut before = Vec::new();
        let mut held = std::mem::take(&mut self.heard).into_iter();
        loop {
            let said = held.next().unwrap_or_else(|| self.read());
            if said["params"]["sub"] != *sub {
                continue;
            }
            if said["method"] == method {
                return (before, said["params"].clone());
            }
            before.push(said["params"].clone());
        }
    }

    fn hello(&mut self) -> Value {
        self.ok(
            "session.hello",
            json!({"protocol": "2.0.0", "client": {"name": "test", "kind": "cli"}}),
        )
    }
}

#[test]
fn sessions_say_hello_first_and_errors_carry_their_codes() {
    let dir = short();
    let started = start(dir.path(), "600", "").unwrap();
    let record: Value = serde_json::from_slice(&std::fs::read(&started.record).unwrap()).unwrap();
    let mut keys: Vec<&str> = record
        .as_object()
        .unwrap()
        .keys()
        .map(String::as_str)
        .collect();
    keys.sort_unstable();
    assert_eq!(keys, ["pid", "protocol", "socket", "started", "version"]);
    assert_eq!(record["pid"], started.pid);
    assert_eq!(record["protocol"], PROTOCOL);
    // Held: a second one says by whom.
    let again = start(dir.path(), "600", "").err().unwrap();
    assert!(
        again.contains(&format!("held by pid {}", started.pid)),
        "{again}"
    );

    let mut client = Client::connect(&started.socket);
    let early = client.call("procs.run", json!({"argv": ["true"]}));
    assert_eq!(early["error"]["code"], -32600);
    assert_eq!(
        early["error"]["message"],
        "A client says session.hello first."
    );
    let refused = client.call(
        "session.hello",
        json!({"protocol": newer(PROTOCOL), "client": {"name": "t", "kind": "cli"}}),
    );
    assert_eq!(refused["error"]["code"], 426);
    assert_eq!(
        refused["error"]["message"],
        format!("The controller speaks protocol {PROTOCOL}.")
    );
    assert_eq!(refused["error"]["data"]["protocol"], PROTOCOL);
    // A client of the protocol before callbacks, whose tunnel.listen is gone, is refused at
    // hello rather than at the call it would have made.
    let older = client.call(
        "session.hello",
        json!({"protocol": "1.0.0", "client": {"name": "t", "kind": "cli"}}),
    );
    assert_eq!(older["error"]["code"], 426);
    assert_eq!(
        older["error"]["message"],
        format!("The controller speaks protocol {PROTOCOL}.")
    );
    let hello = client.hello();
    assert_eq!(hello["protocol"], PROTOCOL);
    assert_eq!(hello["pid"], started.pid);
    assert!(hello["version"].as_str().unwrap().starts_with("coganchor "));
    let twice = client.call(
        "session.hello",
        json!({"protocol": "2.0.0", "client": {"name": "t", "kind": "cli"}}),
    );
    assert_eq!(twice["error"]["code"], -32600);

    client.send_line("not json");
    assert_eq!(client.read()["error"]["code"], -32700);
    client.send_line("[]");
    assert_eq!(client.read()["error"]["code"], -32600);
    // A notification is never answered.
    client.send_line(r#"{"jsonrpc":"2.0","method":"session.cancel","params":{"id":99}}"#);
    let unknown = client.call("nope.nope", json!({}));
    assert_eq!(unknown["error"]["code"], -32601);
    assert_eq!(unknown["error"]["message"], "There is no method nope.nope.");
    let extra = client.call("procs.run", json!({"argv": ["true"], "bogus": 1}));
    assert_eq!(extra["error"]["code"], -32602);
    assert_eq!(extra["error"]["message"], "procs.run takes no bogus.");
    let missing = client.call("turns.stdin", json!({"turn": "turn-0", "data": ""}));
    assert_eq!(missing["error"]["code"], 404);
    assert_eq!(missing["error"]["message"], "There is no turn turn-0.");
    let migrate = client.call(
        "sessions.migrate",
        json!({"turn": "turn-0", "to_harness": "local"}),
    );
    assert_eq!(migrate["error"]["code"], 404);
    assert_eq!(migrate["error"]["message"], "There is no turn turn-0.");
}

#[test]
fn programs_and_turns_run_here() {
    let dir = short();
    let started = start(
        dir.path(),
        "600",
        "{\"ice_servers\": [\"stun:stun.example:3478\"]}\n",
    )
    .unwrap();
    let mut client = Client::connect(&started.socket);
    client.hello();

    let ran = client.ok(
        "procs.run",
        json!({"argv": ["sh", "-c", "cat; printf err >&2; exit 3"], "input": b64(b"in")}),
    );
    assert_eq!(ran["exit_code"], 3);
    assert_eq!(unb64(&ran["stdout"]), b"in");
    assert_eq!(unb64(&ran["stderr"]), b"err");
    let slow = client.ok(
        "procs.run",
        json!({"argv": ["sleep", "30"], "timeout": 0.2}),
    );
    assert_eq!(slow["signal"], 9);
    let loud = client.call(
        "procs.run",
        json!({"argv": ["sh", "-c", "head -c 9000000 /dev/zero"]}),
    );
    assert_eq!(loud["error"]["code"], 413);
    let absent = client.call("procs.run", json!({"argv": ["/no/such/program"]}));
    assert_eq!(absent["error"]["code"], 409);
    assert_eq!(absent["error"]["data"]["errno"], libc::ENOENT);

    let able = client.ok("fence.able", json!({}));
    assert!(
        able["fs"].is_boolean() && able["net"].is_boolean(),
        "{able}"
    );

    let cwd = dir.path().to_str().unwrap();
    let turn = client.ok(
        "turns.start",
        json!({
            "argv": ["sh", "-c", "cat; echo done; echo \"$PWD $X\" >&2"],
            "cwd": cwd,
            "env": {"X": "y", "PATH": "/usr/bin:/bin"},
        }),
    );
    client.ok(
        "turns.stdin",
        json!({"turn": turn["turn"], "data": b64(b"abc")}),
    );
    client.ok(
        "turns.stdin",
        json!({"turn": turn["turn"], "data": "", "eof": true}),
    );
    let (output, exited) = client.until("turns.exited", &turn["sub"]);
    let mut out = Vec::new();
    let mut err = Vec::new();
    for one in &output {
        match one["stream"].as_u64() {
            Some(1) => out.extend(unb64(&one["data"])),
            _ => err.extend(unb64(&one["data"])),
        }
    }
    assert_eq!(out, b"abcdone\n");
    let real = std::fs::canonicalize(cwd).unwrap();
    let err = String::from_utf8(err).unwrap();
    assert!(
        err == format!("{cwd} y\n") || err == format!("{} y\n", real.display()),
        "{err}"
    );
    assert_eq!(exited["exit_code"], 0);
    // An ended turn is still the session's: what it is sent is answered.
    client.ok("turns.signal", json!({"turn": turn["turn"], "sig": 15}));

    let stopped = client.ok("turns.start", json!({"argv": ["sleep", "30"]}));
    client.ok("turns.signal", json!({"turn": stopped["turn"], "sig": 15}));
    let (_, exited) = client.until("turns.exited", &stopped["sub"]);
    assert_eq!(exited["signal"], 15);

    // On a terminal of its own, of the window asked for.
    let termed = client.ok(
        "turns.start",
        json!({"argv": ["sh", "-c", "stty size; read x; echo got $x"], "tty": true, "winsize": [33, 77]}),
    );
    client.ok(
        "turns.stdin",
        json!({"turn": termed["turn"], "data": b64(b"it\n")}),
    );
    let (output, exited) = client.until("turns.exited", &termed["sub"]);
    let out: Vec<u8> = output.iter().flat_map(|one| unb64(&one["data"])).collect();
    let out = String::from_utf8_lossy(&out);
    assert!(out.contains("33 77"), "{out}");
    assert!(out.contains("got it"), "{out}");
    assert_eq!(exited["exit_code"], 0);
}

#[test]
fn an_anchor_carries_files_and_commands() {
    let dir = short();
    let started = start(dir.path(), "600", "").unwrap();
    let work = std::fs::canonicalize(dir.path()).unwrap().join("ws");
    std::fs::create_dir(&work).unwrap();
    let ws = work.to_str().unwrap();
    let mut client = Client::connect(&started.socket);
    client.hello();

    let checked = client.ok("targets.check", json!({"target": "local"}));
    assert!(checked["hostname"].is_string(), "{checked}");
    assert!(checked["pid"].is_number(), "{checked}");
    // One anchor on a machine, shared, outliving the channel that asked.
    let again = client.ok("targets.check", json!({"target": "local"}));
    assert_eq!(again["pid"], checked["pid"]);

    let opened = client.ok(
        "anchors.open",
        json!({"target": "local", "exports": [{"virtual": "/w", "real": ws}]}),
    );
    let anchor = opened["anchor"].clone();
    // In pieces: nothing lands until the last.
    let first = client.ok(
        "fs.write",
        json!({"anchor": anchor, "path": "/w/f", "data": b64(b"hello "), "eof": false}),
    );
    assert_eq!(first["size"], 6);
    assert!(!work.join("f").exists());
    let behind = client.call(
        "fs.write",
        json!({"anchor": anchor, "path": "/w/f", "offset": 3, "data": b64(b"x")}),
    );
    assert_eq!(behind["error"]["code"], 409);
    assert_eq!(behind["error"]["message"], "Write at 6.");
    let wrote = client.ok(
        "fs.write",
        json!({"anchor": anchor, "path": "/w/f", "offset": 6, "data": b64(b"world"),
               "mtime_ns": 1_000_000_000_000_000_000_i64}),
    );
    assert_eq!(wrote["size"], 11);
    assert_eq!(std::fs::read(work.join("f")).unwrap(), b"hello world");
    let read = client.ok(
        "fs.read",
        json!({"anchor": anchor, "path": "/w/f", "offset": 6, "length": 3}),
    );
    assert_eq!(unb64(&read["data"]), b"wor");
    assert_eq!(read["eof"], false);
    assert_eq!(read["size"], 11);
    let stat = client.ok("fs.stat", json!({"anchor": anchor, "path": "/w/f"}));
    assert_eq!(stat["size"], 11);
    assert_eq!(stat["mtime_ns"], 1_000_000_000_000_000_000_i64);
    let gone = client.call("fs.stat", json!({"anchor": anchor, "path": "/w/nope"}));
    assert_eq!(gone["error"]["code"], 409);
    assert_eq!(gone["error"]["data"]["errno"], libc::ENOENT);

    let exec = client.ok(
        "exec.start",
        json!({"anchor": anchor, "argv": ["sh", "-c", "cat; echo hi"], "cwd": "/w", "env": {},
               "tty": false}),
    );
    client.ok(
        "exec.stdin",
        json!({"exec": exec["exec"], "data": b64(b"in "), "eof": true}),
    );
    let (output, exited) = client.until("exec.exited", &exec["sub"]);
    let out: Vec<u8> = output.iter().flat_map(|one| unb64(&one["data"])).collect();
    assert_eq!(out, b"in hi\n");
    assert_eq!(exited["exit_code"], 0);
    // An ended command is still the session's until its anchor closes.
    client.ok("exec.signal", json!({"exec": exec["exec"], "sig": 15}));

    client.ok("anchors.close", json!({"anchor": anchor}));
    let closed = client.call("fs.stat", json!({"anchor": anchor, "path": "/w/f"}));
    assert_eq!(closed["error"]["code"], 404);
    let ended = client.call("exec.signal", json!({"exec": exec["exec"], "sig": 15}));
    assert_eq!(ended["error"]["code"], 404);
}

/// `exec.output`: a client that is slow to read is not one that does not: what a command writes
/// meanwhile waits in the command, and none of it is lost, nor the session closed over it.
#[test]
fn a_command_that_writes_faster_than_its_client_reads_waits() {
    let dir = short();
    let started = start(dir.path(), "600", "").unwrap();
    let work = std::fs::canonicalize(dir.path()).unwrap().join("ws");
    std::fs::create_dir(&work).unwrap();
    let mut client = Client::connect(&started.socket);
    client.hello();
    let opened = client.ok(
        "anchors.open",
        json!({"target": "local", "exports": [{"virtual": "/w", "real": work}]}),
    );
    // More than may wait for a client, once it is written as the lines of a session.
    let much = 64 << 20;
    let writes = format!("head -c {much} /dev/zero; touch done");
    let ran = client.ok(
        "exec.start",
        json!({"anchor": opened["anchor"], "argv": ["/bin/sh", "-c", writes], "cwd": "/w",
               "env": {"PATH": "/usr/bin:/bin"}, "tty": false}),
    );
    std::thread::sleep(Duration::from_secs(5));
    assert!(!work.join("done").exists(), "all of it was taken");
    let (output, exited) = client.until("exec.exited", &ran["sub"]);
    assert_eq!(exited["exit_code"], 0);
    let wrote: usize = output.iter().map(|one| unb64(&one["data"]).len()).sum();
    assert_eq!(wrote, much);
}

/// How many `exec.output` what [`anchor_of_much`] runs says at a time, and how many bytes the data
/// of each is: more than a client may be behind by.
const MUCH: (usize, usize) = (128, 87380);

/// An anchor whose one command has written [`MUCH`] before it hears anything the controller says of
/// it, as a distant one has, and as much again at each `more`. The port it listens at, under
/// `secret`; then `said` each time the controller has all of that, and the `exec.*` calls it is
/// made, in order: `exec.hold` is answered once no `more` can come.
fn anchor_of_much(
    secret: Secret,
    mut more: UnboundedReceiver<()>,
) -> (u16, Receiver<(String, Value)>) {
    let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    listener.set_nonblocking(true).unwrap();
    let port = listener.local_addr().unwrap().port();
    let (tell, told) = channel();
    let serves = async move {
        let listener = tokio::net::TcpListener::from_std(listener).unwrap();
        let (stream, _) = listener.accept().await.unwrap();
        let (secured, _) = psk::answer(stream, move |_| Some((String::new(), secret.clone())))
            .await
            .unwrap();
        let (peer, mut incoming) = Peer::open(secured);
        let mut holds = Vec::new();
        let mut running = false;
        loop {
            let said = tokio::select! {
                said = incoming.recv() => said,
                again = more.recv(), if running => {
                    running = again.is_some();
                    if running {
                        writes(&peer, &tell);
                    } else {
                        holds.drain(..).for_each(|held: Call| held.answer(Ok(json!({}))));
                    }
                    continue;
                }
            };
            let call = match said {
                Some(Incoming::Call(call)) => call,
                Some(_) => continue,
                None => break,
            };
            if call.method.starts_with("exec.") && call.method != "exec.start" {
                let _ = tell.send((call.method.clone(), call.params.clone()));
            }
            match call.method.as_str() {
                "node.hello" => call.answer(Ok(json!({"protocol": NODE_PROTOCOL}))),
                "scope.open" => call.answer(Ok(json!({"exports": []}))),
                "exec.start" => {
                    call.answer(Ok(json!({"exec": "much"})));
                    writes(&peer, &tell);
                    running = true;
                }
                "exec.hold" if running => holds.push(call),
                _ => call.answer(Ok(json!({}))),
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

/// Has the command of [`anchor_of_much`] write once, and tells `said` once that has been taken.
fn writes(peer: &Peer, tell: &Sender<(String, Value)>) {
    let output = json!({"exec": "much", "stream": "stdout", "data": "A".repeat(MUCH.1)});
    for _ in 0..MUCH.0 {
        peer.notify("exec.output", output.clone()).unwrap();
    }
    let (peer, tell) = (peer.clone(), tell.clone());
    tokio::spawn(async move {
        // Whatever this is answered, it is once all before it has been taken.
        let _ = peer.call("nothing", json!({})).await;
        let _ = tell.send(("said".to_owned(), Value::Null));
    });
}

/// `exec.output`, `exec.signal`, `exec.hold`: a client that reads by fits is behind again and again
/// before a distant anchor has answered that the command is to wait. What it sends the command does
/// not wait behind all of that: only what the command is to do now is said, and that is to wait
/// while the client is behind, and while the client itself holds it.
#[test]
fn what_a_command_is_sent_waits_behind_one_hold_alone() {
    let dir = short();
    let started = start(dir.path(), "600", "").unwrap();
    let secret = Secret::generate();
    let token = secret.text();
    let (more, asked) = unbounded_channel();
    let (port, told) = anchor_of_much(secret, asked);
    let mut client = Client::connect(&started.socket);
    client.hello();
    let target = format!("tcp://127.0.0.1:{port}");
    let opened = client.ok(
        "anchors.open",
        json!({"target": target, "token": token, "exports": []}),
    );
    let ran = client.ok(
        "exec.start",
        json!({"anchor": opened["anchor"], "argv": ["cat", "/dev/zero"], "cwd": "/w", "env": {},
               "tty": false}),
    );
    let next = || told.recv_timeout(Duration::from_secs(60)).unwrap();
    let held = |is: bool| ("exec.hold".to_owned(), json!({"exec": "much", "held": is}));
    let mut asked = Vec::new();
    for time in 1..=3 {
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
        if time == 1 {
            client.ok("exec.hold", json!({"exec": ran["exec"], "held": true}));
        }
        let output = |one: &&Value| one["method"] == "exec.output";
        while client.heard.iter().filter(output).count() < time * MUCH.0 {
            let said = client.read();
            client.heard.push(said);
        }
    }
    client.ok("exec.signal", json!({"exec": ran["exec"], "sig": 15}));
    drop(more);
    let signalled = ("exec.signal".to_owned(), json!({"exec": "much", "sig": 15}));
    while asked.last() != Some(&signalled) {
        asked.push(next());
    }
    // The one it had yet to answer, as the client was behind, and what has become of it since: the
    // client has caught up, and holds the command itself.
    let before = &asked[..asked.len() - 1];
    assert!(before.len() <= 2, "{before:?}");
    assert!(before.iter().all(|one| *one == held(true)), "{before:?}");

    client.ok("exec.hold", json!({"exec": ran["exec"], "held": false}));
    let last = std::iter::repeat_with(next).find(|one| *one != held(true));
    assert_eq!(last, Some(held(false)));
}

/// `fs.write` lands a file with the mode asked for, else with that of the file it replaces; what
/// is written of it before the last piece is for nobody that mode keeps out.
#[test]
fn a_file_written_in_pieces_is_private_from_the_first() {
    use std::os::unix::fs::{MetadataExt as _, PermissionsExt as _};
    let dir = short();
    let started = start(dir.path(), "600", "").unwrap();
    let work = std::fs::canonicalize(dir.path()).unwrap().join("ws");
    std::fs::create_dir(&work).unwrap();
    std::fs::write(work.join("kept"), "before").unwrap();
    let private = std::fs::Permissions::from_mode(0o600);
    std::fs::set_permissions(work.join("kept"), private).unwrap();
    let mut client = Client::connect(&started.socket);
    client.hello();
    let opened = client.ok(
        "anchors.open",
        json!({"target": "local", "exports": [{"virtual": "/w", "real": work}]}),
    );
    for (name, mode) in [("new", json!(0o600)), ("kept", json!(null))] {
        let mut piece = json!({
            "anchor": opened["anchor"], "path": format!("/w/{name}"), "data": b64(b"told"),
            "eof": false,
        });
        if !mode.is_null() {
            piece["mode"] = mode;
        }
        client.ok("fs.write", piece);
        let beside: Vec<_> = std::fs::read_dir(&work)
            .unwrap()
            .map(|one| one.unwrap())
            .filter(|one| one.file_name() != "kept" && one.file_name() != "new")
            .collect();
        assert_eq!(beside.len(), 1);
        assert_eq!(beside[0].metadata().unwrap().mode() & 0o777, 0o600);
        client.ok(
            "fs.write",
            json!({"anchor": opened["anchor"], "path": format!("/w/{name}"), "offset": 4,
                   "data": b64(b" all")}),
        );
        assert_eq!(std::fs::read(work.join(name)).unwrap(), b"told all");
        let landed = std::fs::metadata(work.join(name)).unwrap();
        assert_eq!(landed.mode() & 0o777, 0o600);
    }
}

/// A cog's turn: the cog and an anchor started, the edge between them up, the program run.
fn cog_turn(native: bool) {
    let dir = short();
    let started = start(dir.path(), "600", "").unwrap();
    let ws = std::fs::canonicalize(dir.path()).unwrap().join("ws");
    std::fs::create_dir(&ws).unwrap();
    std::fs::write(ws.join("said.txt"), b"from the target\n").unwrap();
    // A command in the workspace can be a link to a program installed on the target. The link
    // has the program's own name: a multicall build such as uutils runs only under it.
    std::os::unix::fs::symlink("/bin/cat", ws.join("cat")).unwrap();
    let mut client = Client::connect(&started.socket);
    client.hello();
    // The mirror in a directory of the test's own: the workspace's path is nobody's here.
    let mirror = ws.with_file_name("mirror");
    let mut cog = json!({
        "target": format!("local:{}", ws.display()),
        "workspace": "/w",
        "shadow": mirror.display().to_string(),
    });
    if native {
        cog["native"] = Value::Bool(true);
    }
    let turn = client.ok(
        "turns.start",
        json!({
            "cog": cog,
            "argv": ["sh", "-c", "read x; ./cat said.txt; echo got $x; echo m > made.txt; exit 4"],
        }),
    );
    client.ok(
        "turns.stdin",
        json!({"turn": turn["turn"], "data": b64(b"in\n"), "eof": true}),
    );
    let (output, exited) = client.until("turns.exited", &turn["sub"]);
    let out: Vec<u8> = output
        .iter()
        .filter(|one| one["stream"] == 1)
        .flat_map(|one| unb64(&one["data"]))
        .collect();
    let err: Vec<u8> = output
        .iter()
        .filter(|one| one["stream"] == 2)
        .flat_map(|one| unb64(&one["data"]))
        .collect();
    assert_eq!(
        String::from_utf8_lossy(&out),
        "from the target\ngot in\n",
        "{}",
        String::from_utf8_lossy(&err)
    );
    assert_eq!(exited["exit_code"], 4, "{exited}");
    // Its work landed on the target.
    assert_eq!(std::fs::read(ws.join("made.txt")).unwrap(), b"m\n");
    started.edges_on_unix();
}

/// A supervised turn is refused a virtual home beside a fence, before anything is started for
/// it: the home would be built and written back on this machine outside the fence.
#[test]
fn a_supervised_turn_is_refused_a_home_beside_a_fence() {
    let dir = tempfile::tempdir().unwrap();
    let started = start(dir.path(), "600", "").unwrap();
    let ws = std::fs::canonicalize(dir.path()).unwrap().join("ws");
    std::fs::create_dir(&ws).unwrap();
    let workdir = ws.display().to_string();
    let home = json!({
        "variable": "X", "default": ".x", "rewrites": [], "outside": [], "lodges": "",
        "secures": "", "private": [], "made": [], "kept": [], "skills": [],
    });
    let mut client = Client::connect(&started.socket);
    client.hello();
    let refused = client.call(
        "turns.start",
        json!({
            "cog": {"target": format!("local:{workdir}"), "workspace": "/w", "home": home.to_string()},
            "fence": {"policy": drawn_in(&ws, "write")},
            "argv": ["true"],
        }),
    );
    assert_eq!(refused["error"]["code"], 400, "{refused}");
    assert!(
        refused["error"]["message"]
            .as_str()
            .is_some_and(|said| said.contains("--home and --fence")),
        "{refused}"
    );
}

#[test]
fn a_native_cog_turn_runs_the_targets_program_over_its_edge() {
    cog_turn(true);
}

#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn a_supervised_cog_turn_works_on_the_target_through_its_mirror() {
    cog_turn(false);
}

/// A turn of `/bin/sh -c script` whose mirror is the target's own directory `real`: its exit
/// code, and what it wrote to its standard error.
fn own_turn(client: &mut Client, real: &Path, script: &str) -> (Option<i64>, String) {
    let turn = client.ok(
        "turns.start",
        json!({
            "cog": {"target": format!("local:{}", real.display()), "workspace": real,
                    "shadow": real},
            "argv": ["/bin/sh", "-c", script],
        }),
    );
    client.ok(
        "turns.stdin",
        json!({"turn": turn["turn"], "data": b64(b""), "eof": true}),
    );
    let (output, exited) = client.until("turns.exited", &turn["sub"]);
    let err: Vec<u8> = output
        .iter()
        .filter(|one| one["stream"] == 2)
        .flat_map(|one| unb64(&one["data"]))
        .collect();
    let code = exited["exit_code"].as_i64();
    (code, String::from_utf8_lossy(&err).into_owned())
}

fn names(dir: &Path) -> Vec<String> {
    let mut found: Vec<String> = std::fs::read_dir(dir)
        .unwrap()
        .map(|one| one.unwrap().file_name().into_string().unwrap())
        .collect();
    found.sort();
    found
}

/// A mirror that is the target's own directory is refused, and nothing in it changed: a mirror's
/// files are made anew of what the target lists, over what they held.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn a_mirror_that_is_the_targets_own_directory_is_refused() {
    let dir = short();
    let started = start(dir.path(), "600", "").unwrap();
    let real = std::fs::canonicalize(dir.path()).unwrap().join("target");
    std::fs::create_dir(&real).unwrap();
    let mut client = Client::connect(&started.socket);
    client.hello();
    // Empty, there is nothing in it to lose, and it is a mirror's from then on.
    let (code, err) = own_turn(&mut client, &real, "for one in *; do :; done");
    assert_eq!(code, Some(0), "{err}");
    std::fs::create_dir(real.join("sub")).unwrap();
    for (name, held) in [("one", "the user's\n"), ("sub/two", "as well\n")] {
        std::fs::write(real.join(name), held).unwrap();
    }

    let (code, err) = own_turn(
        &mut client,
        &real,
        "read a < one; read b < sub/two; echo $a $b",
    );

    assert_eq!(std::fs::read(real.join("one")).unwrap(), b"the user's\n");
    assert_eq!(std::fs::read(real.join("sub/two")).unwrap(), b"as well\n");
    assert_eq!(names(&real), ["one", "sub"]);
    assert_ne!(code, Some(0), "{err}");
    let why = "cannot keep the local copy of the work at";
    let why = format!("hmz: {why} {}: ", real.display());
    assert!(err.contains(&why), "{err}");
}

/// Nor is what comes to be there only as the turn goes on.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn a_directory_of_a_mirror_that_is_the_targets_own_is_left_as_it_is() {
    let dir = short();
    let started = start(dir.path(), "600", "").unwrap();
    let real = std::fs::canonicalize(dir.path()).unwrap().join("target");
    std::fs::create_dir(&real).unwrap();
    let mut client = Client::connect(&started.socket);
    client.hello();
    let makes = "/bin/mkdir sub; /bin/cp /bin/sh sub/two; for one in *; do :; done; \
                 read a < sub/two; exit 0";

    own_turn(&mut client, &real, makes);

    let (is, was) = (
        std::fs::read(real.join("sub/two")),
        std::fs::read("/bin/sh"),
    );
    assert!(is.unwrap() == was.unwrap(), "it holds what was put there");
}

/// A supervised turn's own directory is first on its `PATH`, ahead of every `--path`, as
/// `--callbacks` says.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn a_supervised_turns_own_directory_comes_before_its_paths() {
    let dir = short();
    let started = start(dir.path(), "600", "").unwrap();
    let root = std::fs::canonicalize(dir.path()).unwrap();
    let (ws, first, second) = (root.join("ws"), root.join("first"), root.join("second"));
    for one in [&ws, &first, &second] {
        std::fs::create_dir(one).unwrap();
    }
    let mut client = Client::connect(&started.socket);
    client.hello();
    let handle = client.ok("callbacks.open", json!({}))["callbacks"].clone();
    let turn = client.ok(
        "turns.start",
        json!({
            "cog": {
                "target": format!("local:{}", ws.display()),
                "workspace": "/w",
                "shadow": ws.with_file_name("mirror").display().to_string(),
                "path": [first.display().to_string(), second.display().to_string()],
            },
            "argv": ["sh", "-c", "echo \"$PATH\"; echo \"${HMZ_CALLBACK#*:}\""],
            "env": {"PATH": "/usr/bin:/bin"},
            "callbacks": handle,
        }),
    );
    let (output, exited) = client.until("turns.exited", &turn["sub"]);
    let out: Vec<u8> = output
        .iter()
        .filter(|one| one["stream"] == 1)
        .flat_map(|one| unb64(&one["data"]))
        .collect();
    let out = String::from_utf8_lossy(&out).into_owned();
    assert_eq!(exited["exit_code"], 0, "{exited} {out}");
    let mut lines = out.lines();
    let path = lines.next().unwrap_or_default();
    let socket = Path::new(lines.next().unwrap_or_default());
    let own = socket.parent().unwrap().display().to_string();
    // Its own directory, then each `--path` in the order given, then the PATH it was given.
    assert_eq!(
        path,
        format!(
            "{own}:{}:{}:/usr/bin:/bin",
            first.display(),
            second.display()
        ),
        "{out}"
    );
    started.edges_on_unix();
}

#[test]
fn an_idle_controller_ends() {
    let dir = short();
    let started = start(dir.path(), "3", "").unwrap();
    {
        let mut client = Client::connect(&started.socket);
        client.hello();
        // Not while a session is open (connected within its idle time, however busy the machine).
        std::thread::sleep(Duration::from_millis(3500));
        assert!(started.socket.exists());
    }
    let began = Instant::now();
    let alive = || nix::sys::signal::kill(nix::unistd::Pid::from_raw(started.pid), None).is_ok();
    while alive() && began.elapsed() < Duration::from_secs(10) {
        std::thread::sleep(Duration::from_millis(50));
    }
    assert!(!alive());
    assert!(!started.socket.exists());
    // The record stays, its lock free.
    assert!(started.record.exists());
}

#[test]
fn ice_servers_come_on_a_line_or_not_at_all() {
    let dir = short();
    let wrong = start(dir.path(), "600", "{\"ice_servers\": 3}\n")
        .err()
        .unwrap();
    assert!(
        wrong.contains("the first line of standard input is not {\"ice_servers\": [...]}"),
        "{wrong}"
    );
    assert_eq!(
        coganchor::controller::ice_servers(&b"{\"ice_servers\":[\"stun:x:1\"]}\n"[..]).unwrap(),
        ["stun:x:1"]
    );
    assert!(
        coganchor::controller::ice_servers(&b""[..])
            .unwrap()
            .is_empty()
    );
}

#[test]
fn a_turns_state_is_migrated_by_cogs_over_an_edge_of_their_own() {
    let dir = short();
    let started = start(dir.path(), "600", "").unwrap();
    let root = std::fs::canonicalize(dir.path()).unwrap();
    let (ws, project, tell) = (root.join("ws"), root.join("project"), root.join("tell"));
    for one in [&ws, &project, &tell] {
        std::fs::create_dir(one).unwrap();
    }
    // What the turn's program kept on its harness machine.
    std::fs::create_dir(project.join("deep")).unwrap();
    std::fs::write(project.join("deep").join("kept"), b"project state").unwrap();
    std::fs::write(tell.join("told"), b"tell state").unwrap();
    let mut client = Client::connect(&started.socket);
    client.hello();
    let turn = client.ok(
        "turns.start",
        json!({
            "cog": {
                "target": format!("local:{}", ws.display()),
                "workspace": ws.display().to_string(),
                "native": true,
                "project": [format!("p={}", project.display())],
                "tell": tell.display().to_string(),
            },
            "argv": ["sh", "-c", "cat >/dev/null"],
        }),
    );
    let running = client.call(
        "sessions.migrate",
        json!({"turn": turn["turn"], "to_harness": "local"}),
    );
    assert_eq!(running["error"]["code"], 409, "{running}");
    client.ok(
        "turns.stdin",
        json!({"turn": turn["turn"], "data": "", "eof": true}),
    );
    let (_, exited) = client.until("turns.exited", &turn["sub"]);
    assert_eq!(exited["exit_code"], 0, "{exited}");
    let migrated = client.ok(
        "sessions.migrate",
        json!({"turn": turn["turn"], "to_harness": "local"}),
    );
    assert_eq!(migrated["files"], 2, "{migrated}");
    assert_eq!(
        std::fs::read(project.join("deep").join("kept")).unwrap(),
        b"project state"
    );
    assert_eq!(std::fs::read(tell.join("told")).unwrap(), b"tell state");
    started.edges_on_unix();
}

/// Reads what the controller sends until `turns.exited` for `sub`, answering each
/// `callbacks.call` meanwhile with `answer`; what the turn wrote to its standard output, how
/// it ended, and the calls.
fn answering(
    client: &mut Client,
    sub: &Value,
    answer: &dyn Fn(&Value) -> Value,
) -> (String, Value, Vec<Value>) {
    let mut out = Vec::new();
    let mut called = Vec::new();
    let mut held = std::mem::take(&mut client.heard).into_iter();
    loop {
        let said = held.next().unwrap_or_else(|| client.read());
        if said["method"] == "callbacks.call" {
            let result = answer(&said["params"]);
            let line = json!({"jsonrpc": "2.0", "id": said["id"], "result": result});
            client.send_line(&line.to_string());
            called.push(said["params"].clone());
            continue;
        }
        if said["params"]["sub"] != *sub {
            continue;
        }
        if said["method"] == "turns.output" && said["params"]["stream"] == 1 {
            out.extend(unb64(&said["params"]["data"]));
        }
        if said["method"] == "turns.exited" {
            let out = String::from_utf8_lossy(&out).into_owned();
            return (out, said["params"].clone(), called);
        }
    }
}

/// Answers a callback as a flow's would: a command line by what it was asked, tools by echoing
/// what they sent.
fn flow(asked: &Value) -> Value {
    let line = asked["line"].as_str().unwrap();
    if asked["kind"] == "cli" {
        let said: Value = serde_json::from_str(line).unwrap();
        let out = format!("{} {}\n", said["name"], said["argv"]);
        return json!({"line": json!({"code": 3, "out": out, "err": ""}).to_string()});
    }
    json!({"line": format!("echo {line}")})
}

#[test]
fn a_turns_callbacks_are_called_of_the_session_holding_their_handle() {
    let dir = short();
    let started = start(dir.path(), "600", "").unwrap();
    let mut flow_side = Client::connect(&started.socket);
    flow_side.hello();
    let handle = flow_side.ok("callbacks.open", json!({}))["callbacks"].clone();
    // Another session -- a process a flow spawned -- starts the turn with the flow's handle.
    let mut starter = Client::connect(&started.socket);
    starter.hello();
    let script = "tix go; echo \"tix=$?\"; echo '{\"id\":1}' | coganchor internal tools";
    let turn = starter.ok(
        "turns.start",
        json!({
            "argv": ["sh", "-c", script],
            "env": {"PATH": "/usr/bin:/bin"},
            "callbacks": handle,
            "clis": ["tix"],
        }),
    );
    // The calls come to the handle's session; the output to the one that started the turn.
    let mut called = Vec::new();
    while called.len() < 2 {
        let said = flow_side.read();
        assert_eq!(said["method"], "callbacks.call", "{said}");
        assert_eq!(said["params"]["callbacks"], handle);
        let line = json!({"jsonrpc": "2.0", "id": said["id"], "result": flow(&said["params"])});
        flow_side.send_line(&line.to_string());
        called.push(said["params"]["kind"].clone());
    }
    assert_eq!(called, [json!("cli"), json!("tools")]);
    let (out, exited, _) = answering(&mut starter, &turn["sub"], &flow);
    assert_eq!(out, "\"tix\" [\"go\"]\ntix=3\necho {\"id\":1}\n");
    assert_eq!(exited["exit_code"], 0, "{exited}");

    // A handle closed is refused to a turn.
    flow_side.ok("callbacks.close", json!({"callbacks": handle}));
    let gone = starter.call(
        "turns.start",
        json!({"argv": ["true"], "callbacks": handle}),
    );
    assert_eq!(gone["error"]["code"], 404, "{gone}");
    let alone = starter.call("turns.start", json!({"argv": ["true"], "clis": ["tix"]}));
    assert_eq!(alone["error"]["code"], -32602, "{alone}");
    let twice = flow_side.call("callbacks.close", json!({"callbacks": handle}));
    assert_eq!(twice["error"]["code"], 404, "{twice}");
}

/// A handle a client holds from one controller names no handle of another, such as one started
/// after the first ended: a turn started with it is refused, never called back of whoever holds
/// a handle of the same name.
#[test]
fn a_handle_of_one_controller_names_none_of_another() {
    let dirs = [tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap()];
    let started: Vec<Started> = dirs
        .iter()
        .map(|dir| start(dir.path(), "600", "").unwrap())
        .collect();
    let mut handles = Vec::new();
    let mut clients = Vec::new();
    for one in &started {
        let mut client = Client::connect(&one.socket);
        client.hello();
        handles.push(client.ok("callbacks.open", json!({}))["callbacks"].clone());
        clients.push(client);
    }
    assert_ne!(handles[0], handles[1]);
    let stale = clients[1].call(
        "turns.start",
        json!({"argv": ["true"], "callbacks": handles[0]}),
    );
    assert_eq!(stale["error"]["code"], 404, "{stale}");
}

#[test]
fn a_callback_whose_session_has_gone_closes_its_connection() {
    let dir = short();
    let started = start(dir.path(), "600", "").unwrap();
    let mut flow_side = Client::connect(&started.socket);
    flow_side.hello();
    let handle = flow_side.ok("callbacks.open", json!({}))["callbacks"].clone();
    let mut starter = Client::connect(&started.socket);
    starter.hello();
    let script = "sleep 1; echo '{\"id\":1}' | coganchor internal tools; echo \"tools=$?\"";
    let turn = starter.ok(
        "turns.start",
        json!({
            "argv": ["sh", "-c", script],
            "env": {"PATH": "/usr/bin:/bin"},
            "callbacks": handle,
        }),
    );
    drop(flow_side);
    let (out, exited, called) = answering(&mut starter, &turn["sub"], &flow);
    assert!(called.is_empty());
    assert_eq!(out, "tools=0\n", "{exited}");
}

/// A turn whose harness is another machine -- an `exec://` one, which runs its commands here as
/// they are -- calls back through the cog of that machine all the same.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn a_harness_elsewhere_calls_its_tools_back() {
    let dir = short();
    let started = start(dir.path(), "600", "").unwrap();
    let here = std::fs::canonicalize(dir.path()).unwrap();
    let ws = here.join("ws");
    std::fs::create_dir(&ws).unwrap();
    let mut client = Client::connect(&started.socket);
    client.hello();
    let handle = client.ok("callbacks.open", json!({}))["callbacks"].clone();
    let turn = client.ok(
        "turns.start",
        json!({
            "cog": {"target": format!("local:{}", ws.display()), "harness": "exec://elsewhere",
                    "workspace": "/w", "shadow": here.join("mirror").to_str().unwrap()},
            "argv": ["sh", "-c", "echo '{\"id\":5}' | coganchor internal tools"],
            "env": {"PATH": "/usr/bin:/bin"},
            "callbacks": handle,
        }),
    );
    let (out, exited, called) = answering(&mut client, &turn["sub"], &flow);
    assert_eq!(out, "echo {\"id\":5}\n", "{exited}");
    assert_eq!(called.len(), 1);
    assert_eq!(called[0]["kind"], "tools");
}

/// `turns.start` says a pid only where the cog forked the program on this machine: the one the
/// cog of another machine forked is that machine's, which nothing here may take for one of its
/// own. A plain turn, forked by this machine's cog, says its own.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn a_turn_whose_harness_is_another_machine_says_no_pid() {
    let dir = short();
    let started = start(dir.path(), "600", "").unwrap();
    let here = std::fs::canonicalize(dir.path()).unwrap();
    let ws = here.join("ws");
    std::fs::create_dir(&ws).unwrap();
    let mut client = Client::connect(&started.socket);
    client.hello();
    let far = client.ok(
        "turns.start",
        json!({
            "cog": {"target": format!("local:{}", ws.display()), "harness": "exec://elsewhere",
                    "workspace": "/w", "shadow": here.join("mirror").to_str().unwrap()},
            "argv": ["sh", "-c", "echo far"],
            "env": {"PATH": "/usr/bin:/bin"},
        }),
    );
    let (_, exited) = client.until("turns.exited", &far["sub"]);
    assert_eq!(exited["exit_code"], 0, "{exited}");
    assert!(far.get("pid").is_none(), "{far}");
    let plain = client.ok("turns.start", json!({"argv": ["true"]}));
    client.until("turns.exited", &plain["sub"]);
    assert!(plain["pid"].as_i64().is_some_and(|pid| pid > 0), "{plain}");
}

/// A turn of the target's own CLI calls back from the target, through a relay there.
#[test]
fn a_native_turn_calls_back_through_its_relay_on_the_target() {
    let dir = short();
    called_back_natively(dir.path(), dir.path(), None);
}

/// The same where the cog's socket has a path too long for an address, which does not disturb
/// a native turn: its callbacks never go through that socket, the relay's connections being
/// handed to the turn's callbacks in the cog. A relay's own socket too long for an address is
/// test_anchor_sockets.py's relay test; a turn's socket bound beneath its directory and reached
/// from inside it, cog_callbacks' `a_callback_reaches_a_cog_whose_socket_path_is_too_long...`.
#[test]
fn a_native_turn_calls_back_however_long_its_cogs_socket_path() {
    let dir = short();
    let runtime = common::deep(dir.path());
    called_back_natively(dir.path(), &runtime, None);
}

/// A native turn held to a fence calls back from the target as well: the socket its relay
/// allocated there is handed to the fence there (`ExecStart.callback_socket`, `--callback`),
/// checked as one allocated in the target's machine directory before the program runs, and
/// connected to through the fence.
#[test]
fn a_fenced_native_turn_calls_back_through_its_relay_on_the_target() {
    #[cfg(target_os = "linux")]
    if !coganchor::fence::landlock::able().fs {
        eprintln!("skipped: Landlock cannot hold paths here");
        return;
    }
    #[cfg(target_os = "macos")]
    assert!(
        coganchor::fence::seatbelt::available(),
        "sandbox-exec must run here"
    );
    let dir = short();
    // Its workdir read only: a fence that writes it writes the temporary directories too, and
    // the anchor's machine directory is in one, which Landlock would refuse to hold.
    let fence = json!({"policy": {"drawn": [["/", "read"], [".", "read"]], "online": true}});
    called_back_natively(dir.path(), dir.path(), Some(fence));
}

/// A native turn held to a fence is told what put that fence up on its target before anything
/// its program writes, once, and goes on to its own end.
#[test]
fn a_fenced_native_turn_is_told_its_targets_fence_before_its_output() {
    let dir = short();
    let started = start(dir.path(), "600", "").unwrap();
    let ws = std::fs::canonicalize(dir.path()).unwrap().join("ws");
    std::fs::create_dir(&ws).unwrap();
    let mut client = Client::connect(&started.socket);
    client.hello();
    // The target is this machine: whatever fences a command here puts the fence up there.
    if client.ok("fence.able", json!({}))["fs"] != true {
        eprintln!("skipped: nothing can fence a command here");
        return;
    }
    let turn = client.ok(
        "turns.start",
        json!({
            "cog": {"target": format!("local:{}", ws.display()), "workspace": "/w", "native": true},
            "fence": {"policy": {"drawn": [["/", "read"], [".", "write"]], "online": true}},
            "argv": ["sh", "-c", "echo hi; echo there; exit 3"],
        }),
    );
    let (heard, exited) = client.until("turns.exited", &turn["sub"]);
    let fenced: Vec<&Value> = heard
        .iter()
        .filter(|one| one.get("backend").is_some())
        .collect();
    assert_eq!(fenced.len(), 1, "{heard:?}");
    assert!(
        heard[0].get("backend").is_some(),
        "before any output: {heard:?}"
    );
    let backend = heard[0]["backend"].as_str().unwrap();
    assert!(
        ["landlock", "bwrap", "seatbelt"].contains(&backend),
        "{backend}"
    );
    assert_eq!(heard[0]["command"], false);
    let out: Vec<u8> = heard
        .iter()
        .filter(|one| one["stream"] == 1)
        .flat_map(|one| unb64(&one["data"]))
        .collect();
    assert_eq!(String::from_utf8_lossy(&out), "hi\nthere\n");
    assert_eq!(exited["exit_code"], 3, "{exited}");
    started.edges_on_unix();
}

/// On a terminal too, what fenced the CLI comes before anything of its output, the echo of
/// what it was sent at once included.
#[test]
fn a_fenced_native_turn_on_a_terminal_is_told_its_fence_before_any_echo() {
    let dir = short();
    let started = start(dir.path(), "600", "").unwrap();
    let ws = std::fs::canonicalize(dir.path()).unwrap().join("ws");
    std::fs::create_dir(&ws).unwrap();
    let mut client = Client::connect(&started.socket);
    client.hello();
    if client.ok("fence.able", json!({}))["fs"] != true {
        eprintln!("skipped: nothing can fence a command here");
        return;
    }
    let turn = client.ok(
        "turns.start",
        json!({
            "cog": {"target": format!("local:{}", ws.display()), "workspace": "/w", "native": true},
            "fence": {"policy": {"drawn": [["/", "read"], [".", "write"]], "online": true}},
            "argv": ["sh", "-c", "read line; echo got $line"],
            "tty": true,
        }),
    );
    // Sent at once, before the CLI can have started on the target.
    client.ok(
        "turns.stdin",
        json!({"turn": turn["turn"], "data": b64(b"early\n")}),
    );
    let (heard, exited) = client.until("turns.exited", &turn["sub"]);
    assert!(
        heard[0].get("backend").is_some(),
        "before any output: {heard:?}"
    );
    assert_eq!(
        heard
            .iter()
            .filter(|one| one.get("backend").is_some())
            .count(),
        1,
        "{heard:?}"
    );
    let out: Vec<u8> = heard
        .iter()
        .filter(|one| one.get("data").is_some())
        .flat_map(|one| unb64(&one["data"]))
        .collect();
    assert!(
        String::from_utf8_lossy(&out).contains("got early"),
        "{}",
        String::from_utf8_lossy(&out)
    );
    assert_eq!(exited["exit_code"], 0, "{exited}");
    started.edges_on_unix();
}

/// A fence reading everything and taking `access` to `workdir`, drawn as Humanize draws a
/// turn's: its grants for an agent walled in on this machine, and its rules for whatever runs
/// on the target.
fn drawn_in(workdir: &Path, access: &str) -> Value {
    let rules = [
        ("/".to_owned(), "read".to_owned()),
        (".".to_owned(), access.to_owned()),
    ];
    let workdir = workdir.display().to_string();
    let fence =
        coganchor::fence::Fence::of(&rules, true, &workdir, "/h", "", &[], &[], &[]).unwrap();
    serde_json::from_str(&fence.dumps()).unwrap()
}

/// A supervised turn held to a fence answers what walls its agent in here, and is told what
/// put up the fence each command it ran on the target was held to there: once for each backend,
/// however many commands it ran.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn a_fenced_supervised_turn_is_told_once_what_fenced_its_commands_on_the_target() {
    if !coganchor::fence::landlock::able().fs {
        eprintln!("skipped: Landlock cannot hold paths here");
        return;
    }
    let dir = short();
    let started = start(dir.path(), "600", "").unwrap();
    let ws = std::fs::canonicalize(dir.path()).unwrap().join("ws");
    std::fs::create_dir(&ws).unwrap();
    std::fs::write(ws.join("said.txt"), b"from the target\n").unwrap();
    // A command in the workspace, which runs on the target.
    std::os::unix::fs::symlink("/bin/cat", ws.join("cat")).unwrap();
    let mut client = Client::connect(&started.socket);
    client.hello();
    let turn = client.ok(
        "turns.start",
        json!({
            "cog": {
                "target": format!("local:{}", ws.display()),
                "workspace": "/w",
                "shadow": ws.with_file_name("mirror").display().to_string(),
            },
            // Its workdir read only: a fence that writes it writes the temporary directories
            // too, and the machine directory is in one, which Landlock would refuse to hold.
            "fence": {"policy": drawn_in(&ws, "read")},
            "argv": ["sh", "-c", "./cat said.txt; ./cat said.txt"],
        }),
    );
    client.ok(
        "turns.stdin",
        json!({"turn": turn["turn"], "data": "", "eof": true}),
    );
    let (heard, exited) = client.until("turns.exited", &turn["sub"]);
    let said = |stream: i64| {
        let data: Vec<u8> = heard
            .iter()
            .filter(|one| one["stream"] == stream)
            .flat_map(|one| unb64(&one["data"]))
            .collect();
        String::from_utf8_lossy(&data).into_owned()
    };
    assert_eq!(exited["exit_code"], 0, "{exited} {}", said(2));
    assert_eq!(said(1), "from the target\nfrom the target\n");
    assert_eq!(turn["backend"], "landlock", "{turn}");
    let fenced: Vec<&Value> = heard
        .iter()
        .filter(|one| one.get("backend").is_some())
        .collect();
    assert_eq!(fenced.len(), 1, "{heard:?}");
    assert_eq!(fenced[0]["command"], true, "{heard:?}");
    assert!(
        ["landlock", "bwrap"].contains(&fenced[0]["backend"].as_str().unwrap_or_default()),
        "{heard:?}"
    );
    started.edges_on_unix();
}

/// What walls a turn's agent in is said of the cog of another machine as of this one's, which
/// forked no process here: no pid, and its backend all the same.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn a_turn_whose_harness_is_another_machine_says_what_walls_its_agent_in() {
    if !coganchor::fence::landlock::able().fs {
        eprintln!("skipped: Landlock cannot hold paths here");
        return;
    }
    let dir = short();
    let started = start(dir.path(), "600", "").unwrap();
    let here = std::fs::canonicalize(dir.path()).unwrap();
    let ws = here.join("ws");
    std::fs::create_dir(&ws).unwrap();
    let mut client = Client::connect(&started.socket);
    client.hello();
    let far = client.ok(
        "turns.start",
        json!({
            "cog": {"target": format!("local:{}", ws.display()), "harness": "exec://elsewhere",
                    "workspace": "/w", "shadow": here.join("mirror").to_str().unwrap()},
            // Its workdir read only: a fence that writes it writes the temporary directories
            // too, and the machine directory is in one, which Landlock would refuse to hold.
            "fence": {"policy": drawn_in(&ws, "read")},
            "argv": ["sh", "-c", "echo far"],
            "env": {"PATH": "/usr/bin:/bin"},
        }),
    );
    let (heard, exited) = client.until("turns.exited", &far["sub"]);
    let err: Vec<u8> = heard
        .iter()
        .filter(|one| one["stream"] == 2)
        .flat_map(|one| unb64(&one["data"]))
        .collect();
    assert_eq!(
        exited["exit_code"],
        0,
        "{exited} {}",
        String::from_utf8_lossy(&err)
    );
    assert!(far.get("pid").is_none(), "{far}");
    assert_eq!(far["backend"], "landlock", "{far}");
}

/// Starts the shared anchor of the machine directory under `runtime`, as `attach anchor` would,
/// with `own` as its own `XDG_RUNTIME_DIR`, where it makes the sockets of its edges.
fn anchor_in(runtime: &Path, own: &Path) {
    use std::os::unix::fs::DirBuilderExt as _;
    let machine = runtime.join("hmz");
    std::fs::DirBuilder::new()
        .mode(0o700)
        .create(&machine)
        .unwrap();
    let done = Command::new(BIN)
        .arg("anchor")
        .arg("--listen")
        .arg(format!("unix:{}", machine.join("anchor.sock").display()))
        .arg("--record")
        .arg(machine.join("anchor.json"))
        .args(["--idle", "600"])
        .env("XDG_RUNTIME_DIR", own)
        .stdin(Stdio::null())
        .output()
        .unwrap();
    let said = String::from_utf8_lossy(&done.stdout);
    assert!(
        said.starts_with("listening "),
        "{said}{}",
        String::from_utf8_lossy(&done.stderr)
    );
}

/// A native turn's command lines, tools and hook, called back through its relay, with the shared
/// cog under `runtime`, and its program held to `fence` where one is given.
fn called_back_natively(dir: &Path, runtime: &Path, fence: Option<Value>) {
    // The turn's edge is the cog's to the shared anchor, which listens for it on a socket of its
    // machine directory: one under `runtime` could be too long for an address, and the edge
    // carried over TCP instead. So the anchor is started first, where the controller looks for
    // it, keeping its machine directory under as short a directory as a temporary one can be.
    let edges = tempfile::Builder::new()
        .prefix("")
        .rand_bytes(2)
        .tempdir()
        .unwrap();
    fits(edges.path());
    anchor_in(runtime, edges.path());
    let started = start_in(dir, runtime, "600", "").unwrap();
    let ws = std::fs::canonicalize(dir).unwrap().join("ws");
    std::fs::create_dir(&ws).unwrap();
    let mut client = Client::connect(&started.socket);
    client.hello();
    let handle = client.ok("callbacks.open", json!({}))["callbacks"].clone();
    // Its directory, and so the socket its relay binds there, in `tmp` of the anchor's machine
    // directory.
    let script = "tix go; echo \"tix=$?\"; echo '{\"id\":3}' | coganchor internal tools; \
                  echo '{\"hook_event_name\":\"PreToolUse\"}' | coganchor internal hook; \
                  case \"$HMZ_CALLBACK\" in *:*/tmp/*/s) echo relayed;; esac";
    let mut asked = json!({
        "cog": {"target": format!("local:{}", ws.display()), "workspace": "/w", "native": true},
        "argv": ["sh", "-c", script],
        "callbacks": handle,
        "clis": ["tix"],
    });
    if let Some(fence) = fence {
        asked["fence"] = fence;
    }
    let turn = client.ok("turns.start", asked);
    // A refusal the flow gives, written out as it was given: the hook reached the flow.
    let refused = r#"{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"not here"}}"#;
    let answer = |asked: &Value| {
        if asked["kind"] == "hook" {
            return json!({"line": refused});
        }
        flow(asked)
    };
    let (out, exited, called) = answering(&mut client, &turn["sub"], &answer);
    assert_eq!(
        out,
        format!("\"tix\" [\"go\"]\ntix=3\necho {{\"id\":3}}\n{refused}\nrelayed\n"),
        "{exited}"
    );
    assert_eq!(exited["exit_code"], 0, "{exited}");
    let kinds: Vec<&Value> = called.iter().map(|one| &one["kind"]).collect();
    assert_eq!(kinds, [&json!("cli"), &json!("tools"), &json!("hook")]);
    started.edges_on_unix();
}

/// The pids of the `coganchor attach <kind>` processes the controller `pid` runs.
fn attached(pid: i32, kind: &str) -> Vec<i32> {
    let listed = Command::new("ps")
        .args(["-A", "-o", "pid=,ppid=,command="])
        .output()
        .unwrap();
    String::from_utf8_lossy(&listed.stdout)
        .lines()
        .filter_map(|line| {
            let mut words = line.split_whitespace();
            let child: i32 = words.next()?.parse().ok()?;
            let parent: i32 = words.next()?.parse().ok()?;
            let command: Vec<&str> = words.collect();
            let attaching = command.windows(2).any(|two| two == ["attach", kind]);
            (parent == pid && attaching).then_some(child)
        })
        .collect()
}

/// Reads what the controller sends until every turn of `subs` has exited: what each wrote to
/// its standard output, and how it ended.
fn all_ended(client: &mut Client, subs: &[&Value]) -> Vec<(String, Value)> {
    let mut out: Vec<Vec<u8>> = vec![Vec::new(); subs.len()];
    let mut exited: Vec<Option<Value>> = vec![None; subs.len()];
    let mut held = std::mem::take(&mut client.heard).into_iter();
    while exited.iter().any(Option::is_none) {
        let said = held.next().unwrap_or_else(|| client.read());
        let Some(index) = subs.iter().position(|sub| said["params"]["sub"] == **sub) else {
            continue;
        };
        match said["method"].as_str() {
            Some("turns.output") if said["params"]["stream"] == 1 => {
                out[index].extend(unb64(&said["params"]["data"]));
            }
            Some("turns.exited") => exited[index] = Some(said["params"].clone()),
            _ => {}
        }
    }
    out.into_iter()
        .zip(exited)
        .map(|(out, exited)| (String::from_utf8_lossy(&out).into_owned(), exited.unwrap()))
        .collect()
}

/// Waits until `done`, failing with `what` past 30 seconds.
fn within(what: &str, done: impl Fn() -> bool) {
    let began = Instant::now();
    while !done() {
        assert!(began.elapsed() < Duration::from_secs(30), "{what}");
        std::thread::sleep(Duration::from_millis(100));
    }
}

#[test]
fn turns_share_one_channel_to_each_node_until_it_is_idle_or_lost() {
    let dir = short();
    let started = start(dir.path(), "2", "").unwrap();
    let root = std::fs::canonicalize(dir.path()).unwrap();
    let mut client = Client::connect(&started.socket);
    client.hello();
    let mut turns = Vec::new();
    for name in ["one", "two", "three"] {
        let ws = root.join(name);
        std::fs::create_dir(&ws).unwrap();
        std::fs::write(ws.join("said.txt"), name).unwrap();
        turns.push(client.ok(
            "turns.start",
            json!({
                "cog": {
                    "target": format!("local:{}", ws.display()),
                    "workspace": ws.display().to_string(),
                    "native": true,
                },
                "argv": ["sh", "-c", "cat >/dev/null; cat said.txt"],
            }),
        ));
    }
    // Three turns at once: one channel to the cog, one to the anchor.
    assert_eq!(attached(started.pid, "cog").len(), 1);
    assert_eq!(attached(started.pid, "anchor").len(), 1);

    // Ending one turn ends that turn alone; each is served from its own workspace.
    for (index, name) in ["one", "two"].iter().enumerate() {
        client.ok(
            "turns.stdin",
            json!({"turn": turns[index]["turn"], "eof": true}),
        );
        let ended = all_ended(&mut client, &[&turns[index]["sub"]]);
        assert_eq!(ended[0].0, *name);
        assert_eq!(ended[0].1["exit_code"], 0, "{}", ended[0].1);
    }
    started.edges_on_unix();

    // The channel to the cog lost: the turn on it ends with 255, and the next opens another.
    let lost = attached(started.pid, "cog");
    let _ = nix::sys::signal::kill(
        nix::unistd::Pid::from_raw(lost[0]),
        nix::sys::signal::Signal::SIGKILL,
    );
    let ended = all_ended(&mut client, &[&turns[2]["sub"]]);
    assert_eq!(ended[0].1["exit_code"], 255, "{}", ended[0].1);
    let next = client.ok(
        "turns.start",
        json!({"argv": ["sh", "-c", "echo again"], "env": {"PATH": "/usr/bin:/bin"}}),
    );
    let ended = all_ended(&mut client, &[&next["sub"]]);
    assert_eq!(ended[0].0, "again\n");
    assert_eq!(ended[0].1["exit_code"], 0);
    let now = attached(started.pid, "cog");
    assert_eq!(now.len(), 1);
    assert_ne!(now, lost);

    // Held by no turn for the controller's idle time, the channels end, though the session
    // stays open.
    within("the idle channels stayed", || {
        attached(started.pid, "cog").is_empty() && attached(started.pid, "anchor").is_empty()
    });
    assert!(
        client.ok("fence.able", json!({})).is_object(),
        "the session is open"
    );
    // The edge to the cog it lost was never brought up again by anything but its Unix socket.
    started.edges_on_unix();
}

//! `coganchor controller`: started on a socket of its own, driven as a client drives it.

use std::io::{BufRead, BufReader, Write};
use std::os::unix::net::UnixStream;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

use base64::Engine as _;
use serde_json::{Value, json};

const BIN: &str = env!("CARGO_BIN_EXE_coganchor");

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
}

impl Started {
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

fn start(dir: &Path, idle: &str, stdin: &str) -> Result<Started, String> {
    let socket = dir.join("run").join("c.sock");
    let record = dir.join("c.json");
    // To a file: the controller keeps its standard error, which a pipe would wait on.
    let errors = dir.join(format!("err.{}", std::process::id()));
    let mut child = Command::new(BIN)
        .args(["controller", "--socket"])
        .arg(&socket)
        .arg("--record")
        .arg(&record)
        .args(["--idle", idle])
        // The machine directory, where a shared anchor listens, is the test's own.
        .env("XDG_RUNTIME_DIR", dir)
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
            machine: dir.join("hmz"),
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
            json!({"protocol": "1.0.0", "client": {"name": "test", "kind": "cli"}}),
        )
    }
}

#[test]
fn sessions_say_hello_first_and_errors_carry_their_codes() {
    let dir = tempfile::tempdir().unwrap();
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
    assert_eq!(record["protocol"], "1.0.0");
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
        json!({"protocol": "1.1.0", "client": {"name": "t", "kind": "cli"}}),
    );
    assert_eq!(refused["error"]["code"], 426);
    assert_eq!(
        refused["error"]["message"],
        "The controller speaks protocol 1.0.0."
    );
    assert_eq!(refused["error"]["data"]["protocol"], "1.0.0");
    let hello = client.hello();
    assert_eq!(hello["protocol"], "1.0.0");
    assert_eq!(hello["pid"], started.pid);
    assert!(hello["version"].as_str().unwrap().starts_with("coganchor "));
    let twice = client.call(
        "session.hello",
        json!({"protocol": "1.0.0", "client": {"name": "t", "kind": "cli"}}),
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
    let dir = tempfile::tempdir().unwrap();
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
    let dir = tempfile::tempdir().unwrap();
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

/// A cog's turn: the cog and an anchor started, the edge between them up, the program run.
fn cog_turn(native: bool) {
    let dir = tempfile::tempdir().unwrap();
    let started = start(dir.path(), "600", "").unwrap();
    let ws = std::fs::canonicalize(dir.path()).unwrap().join("ws");
    std::fs::create_dir(&ws).unwrap();
    std::fs::write(ws.join("said.txt"), b"from the target\n").unwrap();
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
            "argv": ["sh", "-c", "read x; cat said.txt; echo got $x; echo m > made.txt; exit 4"],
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

#[test]
fn an_idle_controller_ends() {
    let dir = tempfile::tempdir().unwrap();
    let started = start(dir.path(), "1", "").unwrap();
    {
        let mut client = Client::connect(&started.socket);
        client.hello();
        // Not while a session is open.
        std::thread::sleep(Duration::from_millis(1500));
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
    let dir = tempfile::tempdir().unwrap();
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
    let dir = tempfile::tempdir().unwrap();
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
}

/// `command` run to its end with `input` on its standard input, or a failure once it has run
/// longer than `PATIENCE`: a program that never ends is a hang this test reports, not one it
/// waits out.
fn ran_within(mut command: Command, input: &[u8]) -> std::process::Output {
    const PATIENCE: Duration = Duration::from_secs(30);
    let mut child = command
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    child.stdin.take().unwrap().write_all(input).unwrap();
    let pid = child.id();
    let (done, waited) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        let _ = done.send(child.wait_with_output());
    });
    match waited.recv_timeout(PATIENCE) {
        Ok(output) => output.unwrap(),
        Err(_) => {
            let _ = nix::sys::signal::kill(
                nix::unistd::Pid::from_raw(pid as i32),
                nix::sys::signal::Signal::SIGKILL,
            );
            panic!("{command:?} did not end within {PATIENCE:?}");
        }
    }
}

/// A socket of this test's, served as the flow's are: each connection is read a line at a
/// time, each line answered by `answer`, until `lines` lines have been, and then closed. Not
/// to the end of what it is sent: the end a peer's `shutdown` of writing marks is not always
/// seen across the splice on macOS, and a flow's own servers answer each line as it comes.
fn serving(at: &Path, lines: usize, answer: fn(&str) -> String) {
    let listener = std::os::unix::net::UnixListener::bind(at).unwrap();
    std::thread::spawn(move || {
        for held in listener.incoming() {
            let Ok(held) = held else { return };
            std::thread::spawn(move || {
                let mut reading = BufReader::new(held.try_clone().unwrap());
                let mut writing = held;
                for _ in 0..lines {
                    let mut line = String::new();
                    if reading.read_line(&mut line).unwrap_or(0) == 0 {
                        return;
                    }
                    writing.write_all(answer(&line).as_bytes()).unwrap();
                }
            });
        }
    });
}

#[test]
fn an_anchor_carries_connections_to_its_sockets_back_to_this_machines() {
    let dir = tempfile::tempdir().unwrap();
    let started = start(dir.path(), "600", "").unwrap();
    let here = std::fs::canonicalize(dir.path()).unwrap();
    let mut client = Client::connect(&started.socket);
    client.hello();
    // What a flow serves its command lines and its tools on, each answered as they are.
    let cli_at = here.join("cli.sock");
    serving(&cli_at, 1, |asked| {
        let asked: Value = serde_json::from_str(asked).unwrap();
        let out = format!("{} {}\n", asked["name"], asked["argv"]);
        format!("{}\n", json!({"code": 3, "out": out, "err": "said\n"}))
    });
    let tools_at = here.join("tools.sock");
    serving(&tools_at, 2, str::to_owned);

    let anchor =
        client.ok("anchors.open", json!({"target": "local", "exports": []}))["anchor"].clone();
    let listened = client.ok(
        "tunnel.listen",
        json!({"anchor": anchor, "name": ".cli.sock", "local": cli_at.to_str().unwrap()}),
    );
    let (exe, at) = (
        listened["exe"].as_str().unwrap().to_owned(),
        listened["path"].as_str().unwrap().to_owned(),
    );
    let forwards = PathBuf::from(listened["dir"].as_str().unwrap());
    assert_eq!(PathBuf::from(&at), forwards.join(".cli.sock"));
    let mode = std::os::unix::fs::PermissionsExt::mode(
        &std::fs::metadata(&forwards).unwrap().permissions(),
    );
    assert_eq!(mode & 0o777, 0o700);
    let again = client.call(
        "tunnel.listen",
        json!({"anchor": anchor, "name": ".cli.sock", "local": cli_at.to_str().unwrap()}),
    );
    assert_eq!(again["error"]["code"], 409, "{again}");
    let stocked = client.ok(
        "tunnel.programs",
        json!({"anchor": anchor, "programs": [
            {"name": "tix", "argv": [exe, "internal", "cli", "--at", at, "--name", "tix", "--"]},
        ]}),
    );
    assert_eq!(stocked["dir"], listened["dir"]);
    let mut tix = Command::new(forwards.join("tix"));
    tix.args(["go", "--help"]);
    let ran = ran_within(tix, b"");
    assert_eq!(ran.status.code(), Some(3));
    assert_eq!(ran.stdout, b"\"tix\" [\"go\",\"--help\"]\n");
    assert_eq!(ran.stderr, b"said\n");

    let tools = client.ok(
        "tunnel.listen",
        json!({"anchor": anchor, "name": ".tools.sock", "local": tools_at.to_str().unwrap()}),
    );
    let mut relay = Command::new(&exe);
    relay
        .args(["internal", "tools", "--at"])
        .arg(tools["path"].as_str().unwrap());
    let relayed = ran_within(relay, b"{\"id\":1}\n{\"id\":2}\n");
    assert!(relayed.status.success());
    assert_eq!(relayed.stdout, b"{\"id\":1}\n{\"id\":2}\n");

    // A native turn finds the programs on its PATH.
    let ws = here.join("ws");
    std::fs::create_dir(&ws).unwrap();
    let turn = client.ok(
        "turns.start",
        json!({
            "cog": {"target": format!("local:{}", ws.display()), "workspace": "/w",
                    "native": true, "path": [forwards.to_str().unwrap()]},
            "argv": ["sh", "-c", "tix from the turn"],
        }),
    );
    let (output, exited) = client.until("turns.exited", &turn["sub"]);
    let out: Vec<u8> = output
        .iter()
        .filter(|one| one["stream"] == 1)
        .flat_map(|one| unb64(&one["data"]))
        .collect();
    assert_eq!(
        String::from_utf8_lossy(&out),
        "\"tix\" [\"from\",\"the\",\"turn\"]\n"
    );
    assert_eq!(exited["exit_code"], 3, "{exited}");

    // The directory goes with the anchor.
    client.ok("anchors.close", json!({"anchor": anchor}));
    let deadline = Instant::now() + Duration::from_secs(10);
    while forwards.exists() && Instant::now() < deadline {
        std::thread::sleep(Duration::from_millis(50));
    }
    assert!(!forwards.exists());
}

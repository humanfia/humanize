//! A turn's callbacks through the shared cog: a program under a turn started with
//! `--callbacks` reaches back over `cog.sock`, and every line it sends comes to the turn's own
//! control channel as `turn.callback`; a token no running turn has is refused.

use std::io::{BufRead, BufReader, Read as _, Write};
use std::os::unix::net::UnixStream;
use std::path::PathBuf;
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::time::{Duration, Instant};

use base64::Engine as _;
use serde_json::{Value, json};

const BIN: &str = env!("CARGO_BIN_EXE_coganchor");

/// How long a turn is given to say what a test waits for.
const PATIENCE: Duration = Duration::from_secs(30);

/// A machine directory of a test's own: `hmz` under the `XDG_RUNTIME_DIR` it is given.
struct Machine {
    _dir: tempfile::TempDir,
    runtime: PathBuf,
}

impl Machine {
    fn new() -> Machine {
        let dir = tempfile::tempdir().unwrap();
        let runtime = std::fs::canonicalize(dir.path()).unwrap();
        Machine { _dir: dir, runtime }
    }

    fn socket(&self) -> PathBuf {
        self.runtime.join("hmz").join("cog.sock")
    }

    /// A control channel to the shared cog, greeted and configured.
    fn attach(&self) -> Channel {
        let mut child = Command::new(BIN)
            .args(["attach", "cog", "--idle", "600"])
            .env("XDG_RUNTIME_DIR", &self.runtime)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit())
            .spawn()
            .unwrap();
        let stdin = child.stdin.take();
        let stdout = BufReader::new(child.stdout.take().unwrap());
        let mut channel = Channel {
            child,
            stdin,
            stdout,
            next: 1,
            heard: Vec::new(),
        };
        channel.ok(
            "node.hello",
            json!({"protocol": coganchor::node::control::PROTOCOL}),
        );
        channel.ok("node.configure", json!({"role": "cog"}));
        channel
    }
}

impl Drop for Machine {
    fn drop(&mut self) {
        let record = self.runtime.join("hmz").join("cog.json");
        if let Ok(raw) = std::fs::read(record)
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

/// One control channel, through `attach cog`.
struct Channel {
    child: Child,
    stdin: Option<ChildStdin>,
    stdout: BufReader<ChildStdout>,
    next: u64,
    /// What was read while waiting for something else: notifications, and the cog's calls.
    heard: Vec<Value>,
}

impl Channel {
    fn read(&mut self) -> Value {
        let mut said = String::new();
        assert!(self.stdout.read_line(&mut said).unwrap() > 0, "closed");
        serde_json::from_str(&said).unwrap()
    }

    fn send(&mut self, line: &Value) {
        let stdin = self.stdin.as_mut().unwrap();
        stdin.write_all(format!("{line}\n").as_bytes()).unwrap();
        stdin.flush().unwrap();
    }

    fn call(&mut self, method: &str, params: Value) -> Value {
        let id = self.next;
        self.next += 1;
        self.send(&json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params}));
        loop {
            let said = self.read();
            if said.get("method").is_none() && said.get("id") == Some(&json!(id)) {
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

    /// Starts the plain turn `turn` of `sh -c script`, taking callbacks, with `options`
    /// besides.
    fn plain(&mut self, turn: &str, script: &str, options: Value) {
        let mut options = options;
        options["plain"] = Value::Bool(true);
        options["callbacks"] = Value::Bool(true);
        self.ok(
            "turn.start",
            json!({
                "turn": turn,
                "options": options,
                "argv": ["sh", "-c", script],
                "env": {"PATH": "/usr/bin:/bin"},
            }),
        );
    }

    /// What the turn `turn` wrote to its standard output and how it ended, each of the cog's
    /// `turn.callback` calls meanwhile answered by `answer`, and the calls themselves.
    fn ended(
        &mut self,
        turn: &str,
        answer: &dyn Fn(&Value) -> Value,
    ) -> (String, Value, Vec<Value>) {
        let mut out = Vec::new();
        let mut called = Vec::new();
        let began = Instant::now();
        loop {
            while !self.heard.is_empty() {
                let said = self.heard.remove(0);
                if said["method"] == "turn.callback" {
                    let result = answer(&said["params"]);
                    self.send(&json!({"jsonrpc": "2.0", "id": said["id"], "result": result}));
                    called.push(said["params"].clone());
                    continue;
                }
                if said["params"]["turn"] != turn {
                    continue;
                }
                match said["method"].as_str() {
                    Some("turn.output") if said["params"]["stream"] == 1 => {
                        out.extend(
                            base64::engine::general_purpose::STANDARD
                                .decode(said["params"]["data"].as_str().unwrap())
                                .unwrap(),
                        );
                    }
                    Some("turn.exited") => {
                        let out = String::from_utf8_lossy(&out).into_owned();
                        return (out, said["params"].clone(), called);
                    }
                    _ => {}
                }
            }
            assert!(began.elapsed() < PATIENCE, "the turn {turn} did not end");
            let said = self.read();
            self.heard.push(said);
        }
    }

    fn close(mut self) {
        drop(self.stdin.take());
        let began = Instant::now();
        while self.child.try_wait().unwrap().is_none() {
            assert!(began.elapsed() < Duration::from_secs(20), "attach stayed");
            std::thread::sleep(Duration::from_millis(50));
        }
    }
}

/// Answers a callback as a flow's would: a command line by what it was asked, tools and hooks
/// by echoing what they sent, tagged `tag`; a preload's report by nothing.
fn flow(tag: &'static str) -> impl Fn(&Value) -> Value {
    move |asked: &Value| {
        let line = asked["line"].as_str().unwrap();
        match asked["kind"].as_str().unwrap() {
            "cli" => {
                let said: Value = serde_json::from_str(line).unwrap();
                let out = format!("{tag} {} {}\n", said["name"], said["argv"]);
                json!({"line": json!({"code": 3, "out": out, "err": ""}).to_string()})
            }
            "said" => json!({}),
            _ => json!({"line": format!("{tag} {line}")}),
        }
    }
}

/// A connection to the cog's socket saying `hello`, then `line`; what it was answered with
/// before the cog closed it.
fn reached(socket: &PathBuf, hello: &Value, line: &str) -> String {
    let mut held = UnixStream::connect(socket).unwrap();
    held.set_read_timeout(Some(Duration::from_secs(10)))
        .unwrap();
    held.write_all(format!("{hello}\n{line}\n").as_bytes())
        .unwrap();
    let mut said = String::new();
    let _ = held.read_to_string(&mut said);
    said
}

#[test]
fn a_turns_callbacks_come_back_to_its_channel() {
    let machine = Machine::new();
    let mut a = machine.attach();
    let script = "\
        tix go --help; echo \"tix=$?\"; \
        printf '%s\\n' '{\"id\":1}' '{\"id\":2}' | coganchor internal tools; \
        printf '{\\n \"hook_event_name\": \"PreToolUse\"\\n}\\n' | coganchor internal hook; \
        echo \"hook=$?\"; \
        case \"$PATH\" in \"$(dirname \"$(command -v coganchor)\")\":*) echo first;; esac";
    a.plain("one", script, json!({"cli": ["tix"]}));
    let (out, exited, called) = a.ended("one", &flow("a"));
    assert_eq!(exited["exit_code"], 0, "{exited}");
    assert_eq!(
        out,
        "a \"tix\" [\"go\",\"--help\"]\ntix=3\n\
         a {\"id\":1}\na {\"id\":2}\n\
         a {\"hook_event_name\":\"PreToolUse\"}\nhook=0\n\
         first\n"
    );
    let kinds: Vec<&str> = called
        .iter()
        .map(|one| one["kind"].as_str().unwrap())
        .collect();
    assert_eq!(kinds, ["cli", "tools", "tools", "hook"]);
    assert!(called.iter().all(|one| one["turn"] == "one"));
    a.close();
}

#[test]
fn the_callbacks_of_two_turns_go_to_their_own_channels() {
    let machine = Machine::new();
    let mut a = machine.attach();
    let mut b = machine.attach();
    // Both under way at once: each waits a moment so that the other has started.
    let script = "sleep 1; echo '{\"id\":7}' | coganchor internal tools";
    a.plain("same", script, json!({}));
    b.plain("same", script, json!({}));
    let (out_a, _, called_a) = a.ended("same", &flow("a"));
    let (out_b, _, called_b) = b.ended("same", &flow("b"));
    assert_eq!(out_a, "a {\"id\":7}\n");
    assert_eq!(out_b, "b {\"id\":7}\n");
    assert_eq!((called_a.len(), called_b.len()), (1, 1));
    a.close();
    b.close();
}

#[test]
fn a_token_no_running_turn_has_is_refused() {
    let machine = Machine::new();
    let mut a = machine.attach();
    let bogus = json!({
        "jsonrpc": "2.0",
        "method": "callback.hello",
        "params": {"token": "0".repeat(64), "kind": "tools"},
    });
    assert_eq!(reached(&machine.socket(), &bogus, "{\"id\":1}"), "");

    // A turn's own token, once it has ended, is no better.
    a.plain("short", "echo \"$HMZ_CALLBACK\"", json!({}));
    let (out, exited, _) = a.ended("short", &flow("a"));
    assert_eq!(exited["exit_code"], 0);
    let (token, socket) = out.trim().split_once(':').unwrap();
    assert_eq!(token.len(), 64);
    assert_eq!(PathBuf::from(socket), machine.socket());
    let stale = json!({
        "jsonrpc": "2.0",
        "method": "callback.hello",
        "params": {"token": token, "kind": "tools"},
    });
    assert_eq!(reached(&machine.socket(), &stale, "{\"id\":1}"), "");
    // Nothing was called for either.
    let (_, _, called) = {
        a.plain("after", "true", json!({}));
        a.ended("after", &flow("a"))
    };
    assert!(called.is_empty(), "{called:?}");
    a.close();
}

#[test]
fn a_turns_directory_goes_with_it() {
    let machine = Machine::new();
    let mut a = machine.attach();
    a.plain(
        "one",
        "dirname \"$(command -v tix)\"",
        json!({"cli": ["tix"]}),
    );
    let (out, exited, _) = a.ended("one", &flow("a"));
    assert_eq!(exited["exit_code"], 0, "{exited}");
    let dir = PathBuf::from(out.trim());
    let began = Instant::now();
    while dir.exists() {
        assert!(began.elapsed() < Duration::from_secs(10), "{dir:?} stayed");
        std::thread::sleep(Duration::from_millis(50));
    }
    a.close();
}

/// Node, where this machine has it: the preload is a Node program's.
fn node() -> Option<String> {
    let path = std::env::var_os("PATH")?;
    std::env::split_paths(&path)
        .map(|dir| dir.join("node"))
        .find(|node| node.is_file())
        .map(|node| node.to_string_lossy().into_owned())
}

#[test]
fn a_node_programs_preload_says_what_it_did() {
    let Some(node) = node() else {
        eprintln!("no node here: skipped");
        return;
    };
    let machine = Machine::new();
    let mut a = machine.attach();
    let script = format!(
        "{node} -e \"require('fs').readFileSync('/etc/hosts'); \
         require('child_process').execFileSync('true')\"; echo \"node=$?\""
    );
    a.plain("node", &script, json!({"preload": "NODE_OPTIONS"}));
    let (out, exited, called) = a.ended("node", &flow("a"));
    assert_eq!(out, "node=0\n", "{exited}");
    assert!(called.iter().all(|one| one["kind"] == "said"), "{called:?}");
    let said: Vec<Value> = called
        .iter()
        .map(|one| serde_json::from_str(one["line"].as_str().unwrap()).unwrap())
        .collect();
    assert!(
        said.iter()
            .any(|one| one["did"] == "read" && one["what"] == "/etc/hosts"),
        "{said:?}"
    );
    assert!(
        said.iter()
            .any(|one| one["did"] == "spawn" && one["what"] == "true"),
        "{said:?}"
    );
    a.close();
}

#[test]
fn a_controller_of_the_protocol_before_callbacks_is_refused_at_hello() {
    let machine = Machine::new();
    let mut child = Command::new(BIN)
        .args(["attach", "cog", "--idle", "600"])
        .env("XDG_RUNTIME_DIR", &machine.runtime)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::inherit())
        .spawn()
        .unwrap();
    let mut stdin = child.stdin.take().unwrap();
    let mut stdout = BufReader::new(child.stdout.take().unwrap());
    stdin
        .write_all(
            b"{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"node.hello\",\
              \"params\":{\"protocol\":\"1.3.0\"}}\n",
        )
        .unwrap();
    let mut said = String::new();
    stdout.read_line(&mut said).unwrap();
    let said: Value = serde_json::from_str(&said).unwrap();
    assert_eq!(said["error"]["code"], 426, "{said}");
    assert_eq!(
        said["error"]["data"]["protocol"],
        coganchor::node::control::PROTOCOL
    );
    drop(stdin);
    let _ = child.wait();
}

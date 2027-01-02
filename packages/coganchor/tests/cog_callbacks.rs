//! A turn's callbacks through the shared cog: a program under a turn started with
//! `--callbacks` reaches back over the socket of the turn's own directory, and every line it
//! sends comes to the turn's own control channel as `turn.callback`; another turn's token, or
//! the cog's own socket, is refused.

use std::io::{BufRead, BufReader, Write};
use std::path::PathBuf;
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::time::{Duration, Instant};

use base64::Engine as _;
use serde_json::{Value, json};

#[path = "common/alone.rs"]
mod alone;
mod common;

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

    /// One whose `XDG_RUNTIME_DIR` is a link.
    fn linked() -> Machine {
        let dir = tempfile::tempdir().unwrap();
        let root = std::fs::canonicalize(dir.path()).unwrap();
        std::fs::create_dir(root.join("run")).unwrap();
        std::os::unix::fs::symlink("run", root.join("linked")).unwrap();
        Machine {
            _dir: dir,
            runtime: root.join("linked"),
        }
    }

    /// One whose cog's socket has a path longer than a Unix socket address holds.
    fn deep() -> Machine {
        let dir = tempfile::tempdir().unwrap();
        let runtime = common::deep(dir.path());
        Machine { _dir: dir, runtime }
    }

    fn socket(&self) -> PathBuf {
        self.runtime.join("hmz").join("harness.sock")
    }

    /// A control channel to the shared cog, greeted and configured.
    fn attach(&self) -> Channel {
        let mut child = Command::new(BIN)
            .args(["attach", "node", "--cap", "harness", "--idle", "600"])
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
        channel.ok("node.configure", json!({}));
        channel
    }
}

impl Drop for Machine {
    fn drop(&mut self) {
        let record = self.runtime.join("hmz").join("harness.json");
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

/// One control channel, through `attach node --cap harness`.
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

#[test]
fn a_turns_callbacks_come_back_to_its_channel() {
    let machine = Machine::new();
    let mut a = machine.attach();
    let script = "\
        tix go --help; echo \"tix=$?\"; \
        printf '%s\\n' '{\"id\":1}' '{\"id\":2}' | coganchor internal tools; \
        printf '{\\n \"hook_event_name\": \"Notification\"\\n}\\n' | coganchor internal hook; \
        echo \"hook=$?\"; \
        case \"$PATH\" in \"$(dirname \"$(command -v coganchor)\")\":*) echo first;; esac";
    a.plain("one", script, json!({"cli": ["tix"]}));
    let (out, exited, called) = a.ended("one", &flow("a"));
    assert_eq!(exited["exit_code"], 0, "{exited}");
    assert_eq!(
        out,
        "a \"tix\" [\"go\",\"--help\"]\ntix=3\n\
         a {\"id\":1}\na {\"id\":2}\n\
         a {\"hook_event_name\":\"Notification\"}\nhook=0\n\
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

/// A `PreToolUse` call as a CLI's hook table makes one.
const PRE_TOOL_USE: &str = "{\"hook_event_name\":\"PreToolUse\",\"tool_name\":\"Bash\"}";

/// What `coganchor internal hook` writes for a `PreToolUse` call in the turn `turn` of
/// `channel`, whose callbacks are answered `answer`; it must exit 0.
fn gated(channel: &mut Channel, turn: &str, answer: Value) -> String {
    let script = format!("echo '{PRE_TOOL_USE}' | coganchor internal hook; echo \"hook=$?\"");
    channel.plain(turn, &script, json!({}));
    let (out, exited, called) = channel.ended(turn, &|_| answer.clone());
    assert_eq!(exited["exit_code"], 0, "{exited}");
    assert_eq!(called.len(), 1, "{called:?}");
    out.strip_suffix("hook=0\n")
        .unwrap_or_else(|| panic!("{out:?}"))
        .to_owned()
}

/// Asserts `out` is the one line a refusal of the tool is, as these CLIs read it: a reason and
/// nothing else.
fn assert_refused(out: &str) {
    assert!(out.ends_with('\n') && out.lines().count() == 1, "{out:?}");
    let refusal: Value = serde_json::from_str(out).unwrap_or_else(|_| panic!("{out:?}"));
    let reason = refusal["hookSpecificOutput"]["permissionDecisionReason"]
        .as_str()
        .unwrap_or_default();
    assert!(!reason.is_empty(), "{refusal}");
    assert_eq!(
        refusal,
        json!({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }})
    );
}

#[test]
fn a_pre_tool_use_call_whose_turn_cannot_be_reached_is_refused() {
    let dir = tempfile::tempdir().unwrap();
    let nowhere = format!("{}:{}", "0".repeat(64), dir.path().join("s").display());
    let mut hook = Command::new(BIN)
        .args(["internal", "hook"])
        .env("HMZ_CALLBACK", nowhere)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .unwrap();
    let mut stdin = hook.stdin.take().unwrap();
    stdin.write_all(PRE_TOOL_USE.as_bytes()).unwrap();
    drop(stdin);
    let ran = hook.wait_with_output().unwrap();
    assert_eq!(ran.status.code(), Some(0));
    assert_refused(&String::from_utf8(ran.stdout).unwrap());
}

#[test]
fn a_pre_tool_use_call_answered_no_line_is_refused_and_a_gates_answer_is_passed_as_it_is() {
    let machine = Machine::new();
    let mut a = machine.attach();
    // The flow's answer without a line: the cog closes the connection having written nothing.
    assert_refused(&gated(&mut a, "nothing", json!({})));
    // Each answer a gate gives, written as Python's `json.dumps` writes it.
    let answers = [
        "{}",
        r#"{"hookSpecificOutput":{"hookEventName":"PreToolUse","additionalContext":"run the tests"}}"#,
        r#"{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"never \"rm\"\ncaf\u00e9"}}"#,
        r#"{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"not that","additionalContext":"run the tests"}}"#,
    ];
    for (n, line) in answers.into_iter().enumerate() {
        let out = gated(&mut a, &format!("t{n}"), json!({"line": line}));
        assert_eq!(out, format!("{line}\n"));
    }
    a.close();
}

#[test]
fn a_pre_tool_use_call_answered_with_no_answer_is_refused() {
    let machine = Machine::new();
    let mut a = machine.attach();
    let lines = [
        "not JSON",
        "null",
        "[]",
        r#"{"decision":"approve"}"#,
        r#"{"hookSpecificOutput":[]}"#,
        r#"{"hookSpecificOutput":{"hookEventName":"Stop","additionalContext":"x"}}"#,
        r#"{"hookSpecificOutput":{"hookEventName":"PreToolUse"}}"#,
        r#"{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"allow","permissionDecisionReason":"x"}}"#,
        r#"{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":true,"permissionDecisionReason":"x"}}"#,
        r#"{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny"}}"#,
        r#"{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":5}}"#,
        r#"{"hookSpecificOutput":{"hookEventName":"PreToolUse","additionalContext":null}}"#,
        r#"{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"x","additionalContext":null}}"#,
        r#"{"hookSpecificOutput":{"hookEventName":"PreToolUse","additionalContext":"x","updatedInput":{}}}"#,
        r#"{"hookSpecificOutput":{"hookEventName":"PreToolUse","additionalContext":"x"},"continue":true}"#,
    ];
    for (n, line) in lines.into_iter().enumerate() {
        assert_refused(&gated(&mut a, &format!("t{n}"), json!({"line": line})));
    }
    a.close();
}

/// The machine directory that deep leaves the turn's own socket too long for an address as
/// well: bound beneath its directory, and reached from inside it.
#[test]
fn a_callback_reaches_a_cog_whose_socket_path_is_too_long_for_an_address() {
    let machine = Machine::deep();
    let mut a = machine.attach();
    assert_eq!(gated(&mut a, "deep", json!({"line": "{}"})), "{}\n");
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
fn callbacks_are_served_on_the_turns_own_socket_alone() {
    let machine = Machine::new();
    let mut a = machine.attach();
    // While the turn runs: its own token said to the cog's socket, and another token said to
    // the turn's socket, each closed unanswered; then its token said to its socket.
    let script = format!(
        "own=${{HMZ_CALLBACK#*:}}; token=${{HMZ_CALLBACK%%:*}}; \
         echo '{{\"id\":1}}' | HMZ_CALLBACK=\"$token:{cog}\" coganchor internal tools; \
         echo '{{\"id\":2}}' | HMZ_CALLBACK=\"{other}:$own\" coganchor internal tools; \
         echo '{{\"id\":3}}' | coganchor internal tools; \
         case \"$own\" in \"$(dirname \"$(command -v coganchor)\")\"/s) echo own;; esac",
        cog = machine.socket().display(),
        other = "0".repeat(64),
    );
    a.plain("one", &script, json!({}));
    let (out, exited, called) = a.ended("one", &flow("a"));
    assert_eq!(exited["exit_code"], 0, "{exited}");
    assert_eq!(out, "a {\"id\":3}\nown\n");
    let lines: Vec<&Value> = called.iter().map(|one| &one["line"]).collect();
    assert_eq!(lines, [&json!("{\"id\":3}")]);
    a.close();
}

#[test]
fn a_fenced_turn_reaches_its_callbacks_and_cannot_open_the_cogs_socket_path() {
    #[cfg(target_os = "linux")]
    if !coganchor::fence::landlock::able().fs {
        eprintln!("skipped: Landlock cannot hold paths here");
        return;
    }
    #[cfg(target_os = "macos")]
    if !coganchor::fence::seatbelt::available() {
        eprintln!("skipped: sandbox-exec cannot run here");
        return;
    }
    for machine in [Machine::new(), Machine::linked()] {
        fenced_turn_reaches_its_callbacks(&machine);
    }
}

/// The body of the test above, where the machine directory is `machine`'s.
fn fenced_turn_reaches_its_callbacks(machine: &Machine) {
    let mut a = machine.attach();
    // The machine directory carved out of what the turn reads, as Ai-chan's fence carves it.
    let hmz = machine.socket().parent().unwrap().to_owned();
    let fence = json!({"read": ["/"], "deny": [hmz], "online": true});
    let socket = machine.socket().display().to_string();
    // The shell opens the path itself: a `cat` may answer a socket from its type alone, as
    // uutils' does, without opening it.
    let quoted =
        String::from_utf8(coganchor::transport::road::shell_quote(socket.as_bytes())).unwrap();
    let script =
        format!("{{ true <{quoted}; }} 2>&1; echo '{{\"id\":1}}' | coganchor internal tools");
    a.plain("fenced", &script, json!({"fence": fence}));
    let (out, exited, called) = a.ended("fenced", &flow("a"));
    assert_eq!(exited["exit_code"], 0, "{exited}");
    let (probe, answered) = out.split_once('\n').unwrap();
    // Granted, the socket would be reached and refuse to be read as a file (ENXIO). Not
    // granted, Landlock refuses to open it, or bubblewrap leaves nothing there. A Mac refuses
    // to open a socket before it asks its sandbox (EOPNOTSUPP), so there the probe says
    // nothing: what Seatbelt keeps a fenced program from connecting to is unit05_seatbelt's.
    if cfg!(target_os = "linux") {
        // dash says "No such file" where other shells say "No such file or directory".
        let held_out = ["Permission denied", "No such file"];
        assert!(probe.contains(&socket), "{probe}");
        assert!(held_out.iter().any(|why| probe.contains(why)), "{probe}");
    }
    assert_eq!(answered, "a {\"id\":1}\n");
    assert_eq!(called.len(), 1, "{called:?}");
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
        .args(["attach", "node", "--cap", "harness", "--idle", "600"])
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

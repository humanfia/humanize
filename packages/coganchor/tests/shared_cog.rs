//! `coganchor attach cog`: one cog per machine and user, shared by every channel attached to
//! it, running the turns of every channel side by side, each with walls of its own; ending
//! once idle; drained for another build; a connection that is no control channel closed.

use std::io::{BufRead, BufReader, Write};
use std::os::unix::net::UnixStream;
use std::path::{Path, PathBuf};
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

    fn hmz(&self) -> PathBuf {
        self.runtime.join("hmz")
    }

    fn record(&self) -> Value {
        serde_json::from_slice(&std::fs::read(self.hmz().join("cog.json")).unwrap()).unwrap()
    }

    /// `attach cog` run as `program`, a control channel to the shared cog, greeted and
    /// configured.
    fn attach(&self, program: &Path, idle: &str) -> Channel {
        self.attached(Command::new(program), idle)
    }

    /// [`Machine::attach`], `coganchor` run by `command`.
    fn attached(&self, command: Command, idle: &str) -> Channel {
        self.greeted(command, idle, coganchor::node::control::PROTOCOL)
    }

    /// [`Machine::attached`], the controller one that says it speaks `protocol`.
    fn greeted(&self, mut command: Command, idle: &str, protocol: &str) -> Channel {
        let mut child = command
            .args(["attach", "cog", "--idle", idle])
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
            hello: Value::Null,
        };
        channel.hello = channel.ok("node.hello", json!({"protocol": protocol}));
        channel.ok("node.configure", json!({"role": "cog"}));
        channel
    }
}

impl Drop for Machine {
    fn drop(&mut self) {
        // Whatever cog a test leaves is stopped with it.
        if let Ok(raw) = std::fs::read(self.hmz().join("cog.json"))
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
    /// Notifications read while waiting for something else.
    heard: Vec<Value>,
    /// What `node.hello` answered.
    hello: Value,
}

impl Channel {
    fn read(&mut self) -> Value {
        let mut said = String::new();
        assert!(self.stdout.read_line(&mut said).unwrap() > 0, "closed");
        serde_json::from_str(&said).unwrap()
    }

    fn call(&mut self, method: &str, params: Value) -> Value {
        let id = self.send(method, params);
        self.answer(id)
    }

    /// Sends `method`, its answer read by [`Channel::answer`]: the id of the call.
    fn send(&mut self, method: &str, params: Value) -> u64 {
        let id = self.next;
        self.next += 1;
        let line = json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params});
        let stdin = self.stdin.as_mut().unwrap();
        stdin.write_all(format!("{line}\n").as_bytes()).unwrap();
        stdin.flush().unwrap();
        id
    }

    /// The whole answer to the call `id`, read already or now.
    fn answer(&mut self, id: u64) -> Value {
        if let Some(at) = self.heard.iter().position(|said| said["id"] == id) {
            return self.heard.remove(at);
        }
        loop {
            let said = self.read();
            if said.get("id") == Some(&json!(id)) {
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

    /// Starts the plain turn `turn` of `argv` under `options` besides `plain`.
    fn plain(&mut self, turn: &str, argv: &[&str], options: Value) -> Value {
        let mut options = options;
        options["plain"] = Value::Bool(true);
        self.ok(
            "turn.start",
            json!({
                "turn": turn,
                "options": options,
                "argv": argv,
                "env": {"PATH": "/usr/bin:/bin"},
            }),
        )
    }

    /// What the turn `turn` wrote to its standard output, and how it ended, with what it wrote
    /// to its standard error as `stderr` beside.
    fn ended(&mut self, turn: &str) -> (String, Value) {
        let mut out = Vec::new();
        let mut err = Vec::new();
        let mut at = 0;
        let began = Instant::now();
        loop {
            while at < self.heard.len() {
                let said = self.heard[at].clone();
                at += 1;
                if said["params"]["turn"] != turn {
                    continue;
                }
                match said["method"].as_str() {
                    Some("turn.output") => {
                        let data = base64::engine::general_purpose::STANDARD
                            .decode(said["params"]["data"].as_str().unwrap())
                            .unwrap();
                        if said["params"]["stream"] == 1 {
                            out.extend(data);
                        } else {
                            err.extend(data);
                        }
                    }
                    Some("turn.exited") => {
                        let mut exited = said["params"].clone();
                        exited["stderr"] = Value::from(String::from_utf8_lossy(&err));
                        return (String::from_utf8_lossy(&out).into_owned(), exited);
                    }
                    _ => {}
                }
            }
            assert!(began.elapsed() < PATIENCE, "the turn {turn} did not end");
            let said = self.read();
            self.heard.push(said);
        }
    }

    /// Ends the channel and waits for `attach` to go.
    fn close(mut self) {
        drop(self.stdin.take());
        let began = Instant::now();
        while self.child.try_wait().unwrap().is_none() {
            assert!(began.elapsed() < Duration::from_secs(20), "attach stayed");
            std::thread::sleep(Duration::from_millis(50));
        }
    }
}

fn alive(pid: i64) -> bool {
    nix::sys::signal::kill(nix::unistd::Pid::from_raw(pid as i32), None).is_ok()
}

fn gone_within(pid: i64, limit: Duration) -> bool {
    let began = Instant::now();
    while alive(pid) {
        if began.elapsed() > limit {
            return false;
        }
        std::thread::sleep(Duration::from_millis(50));
    }
    true
}

#[test]
fn channels_share_one_cog_whose_turns_run_side_by_side() {
    let machine = Machine::new();
    let mut a = machine.attach(Path::new(BIN), "600");
    let mut b = machine.attach(Path::new(BIN), "600");
    assert_eq!(a.hello["pid"], b.hello["pid"], "one cog");
    assert_eq!(a.hello["role"], "cog");
    let record = machine.record();
    assert_eq!(record["pid"], a.hello["pid"]);
    assert_eq!(record["digest"], a.hello["digest"]);
    assert_eq!(record["protocol"], coganchor::node::control::PROTOCOL);
    assert!(machine.hmz().join("cog.sock").exists());

    // Two turns of one channel and one of another, all running at once.
    let long = a.plain("long", &["sh", "-c", "echo up; sleep 60"], json!({}));
    let pid = long["pid"].as_i64().expect("a pid");
    assert!(alive(pid));
    let read = a.plain(
        "read",
        &["sh", "-c", "read x; echo got $x; exit 3"],
        json!({}),
    );
    assert!(read["pid"].as_i64().is_some());
    let other = b.plain("one", &["sh", "-c", "echo $PATH"], json!({}));
    assert!(other["pid"].as_i64().is_some());
    // A turn's name is its channel's own: one running is not started again.
    let again = a.call(
        "turn.start",
        json!({"turn": "long", "argv": ["true"], "options": {"plain": true}}),
    );
    assert_eq!(again["error"]["code"], 409, "{again}");
    let (out, exited) = b.ended("one");
    assert_eq!(out, "/usr/bin:/bin\n");
    assert_eq!(exited["exit_code"], 0);

    a.ok(
        "turn.stdin",
        json!({"turn": "read", "data": base64::engine::general_purpose::STANDARD.encode(b"it\n")}),
    );
    let (out, exited) = a.ended("read");
    assert_eq!(out, "got it\n");
    assert_eq!(exited["exit_code"], 3);

    // One killed while the other runs.
    let tail = b.plain("tail", &["sh", "-c", "sleep 1; echo still"], json!({}));
    assert!(tail["pid"].as_i64().is_some());
    a.ok("turn.signal", json!({"turn": "long", "sig": 9}));
    let (out, exited) = a.ended("long");
    assert_eq!(out, "up\n");
    assert_eq!(exited["signal"], 9, "{exited}");
    assert!(gone_within(pid, Duration::from_secs(5)));
    let (out, exited) = b.ended("tail");
    assert_eq!(out, "still\n");
    assert_eq!(exited["exit_code"], 0);
    // What an ended turn is sent is answered all the same.
    a.ok("turn.signal", json!({"turn": "long", "sig": 15}));

    // A program that cannot be started is refused with its errno, and is no turn.
    let missing = a.call(
        "turn.start",
        json!({"turn": "x", "argv": ["/no/such/program"], "options": {"plain": true}}),
    );
    assert_eq!(missing["error"]["code"], 409, "{missing}");
    assert_eq!(missing["error"]["data"]["errno"], libc::ENOENT);

    // A channel ending ends its turns, and neither the cog nor another channel's.
    let left = a.plain("left", &["sleep", "60"], json!({}));
    let left = left["pid"].as_i64().unwrap();
    let kept = b.plain("kept", &["sh", "-c", "sleep 2; echo kept"], json!({}));
    assert!(kept["pid"].as_i64().is_some());
    a.close();
    assert!(
        gone_within(left, Duration::from_secs(5)),
        "the turn outlived its channel"
    );
    let (out, _) = b.ended("kept");
    assert_eq!(out, "kept\n");
    let cog = b.hello["pid"].as_i64().unwrap();
    b.close();
    std::thread::sleep(Duration::from_millis(300));
    assert!(alive(cog), "a cog outlives its channels until idle");
    let c = machine.attach(Path::new(BIN), "600");
    assert_eq!(c.hello["pid"], cog);
    c.close();
}

#[test]
fn turns_on_a_terminal_and_with_a_directory_of_their_own() {
    let machine = Machine::new();
    let dir = tempfile::tempdir().unwrap();
    let real = std::fs::canonicalize(dir.path()).unwrap();
    let mut a = machine.attach(Path::new(BIN), "600");
    a.ok(
        "turn.start",
        json!({
            "turn": "t",
            "options": {"plain": true},
            "argv": ["sh", "-c", "stty size; pwd -P; echo $X"],
            "cwd": real,
            "env": {"X": "y", "PATH": "/usr/bin:/bin"},
            "tty": true,
            "winsize": [33, 77],
        }),
    );
    let (out, exited) = a.ended("t");
    assert!(out.contains("33 77"), "{out}");
    assert!(out.contains(&format!("{}\r\ny", real.display())), "{out}");
    assert_eq!(exited["exit_code"], 0);
    a.close();
}

#[test]
fn turns_held_to_different_fences_run_side_by_side() {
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
    let machine = Machine::new();
    let dir = tempfile::tempdir().unwrap();
    let root = std::fs::canonicalize(dir.path()).unwrap();
    let (x, y) = (root.join("x"), root.join("y"));
    std::fs::create_dir(&x).unwrap();
    std::fs::create_dir(&y).unwrap();
    let fence = |write: &Path| {
        json!({
            "read": ["/"], "write": [write], "online": true,
            "hosts": [], "tmp": "", "drawn": [], "listen": [],
        })
    };
    let mut a = machine.attach(Path::new(BIN), "600");
    let try_both = |name: &str| {
        format!(
            "sleep 1; touch {x}/{name} && echo x; touch {y}/{name} && echo y; true",
            x = x.display(),
            y = y.display()
        )
    };
    let in_x = try_both("a");
    let in_y = try_both("b");
    let unheld = try_both("c");
    a.plain("x", &["sh", "-c", &in_x], json!({"fence": fence(&x)}));
    a.plain("y", &["sh", "-c", &in_y], json!({"fence": fence(&y)}));
    let open = a.plain("none", &["sh", "-c", &unheld], json!({}));
    assert!(open.get("backend").is_none(), "{open}");
    let (out, exited) = a.ended("x");
    assert_eq!(out, "x\n", "{exited}");
    assert_eq!(a.ended("y").0, "y\n");
    assert_eq!(a.ended("none").0, "x\ny\n");
    assert!(x.join("a").exists() && !y.join("a").exists());
    assert!(y.join("b").exists() && !x.join("b").exists());
    a.close();
}

/// A fenced turn's mapped credentials, answered through a link leading out of its fence or into
/// procfs, are given it from nowhere but what its fence lets it read itself; the one it may read
/// is answered from a staged copy. Under Landlock, whose walls the supervisor puts up itself.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn a_fenced_turn_is_answered_nothing_from_beyond_its_fence() {
    if !common::landlock_runs(coganchor::fence::landlock::able().fs) {
        return;
    }
    answered_nothing_from_beyond_its_fence("landlock");
}

/// The same under bubblewrap, inside whose wall the supervision is a plain cog of its own.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn a_turn_bubblewrap_fences_is_answered_nothing_from_beyond_its_fence() {
    let able = Command::new(BIN)
        .args(["internal", "able", "--sandbox=bwrap"])
        .output()
        .unwrap();
    let able: Value = serde_json::from_slice(&able.stdout).unwrap();
    if able["fs"] != true {
        eprintln!("skipped: bubblewrap cannot hold paths here");
        return;
    }
    answered_nothing_from_beyond_its_fence("bwrap");
}

/// A turn bubblewrap is slow to fence -- PID 1 inside waits before it becomes the relay, as a
/// mount that hangs would hold it -- is stopped at once all the same, rather than once its fence
/// is up, and is said to be fenced by nothing: its fence never went up.
#[cfg(target_os = "linux")]
#[test]
fn a_turn_stopped_while_bubblewrap_puts_its_fence_up_ends_at_once_unfenced() {
    let dir = tempfile::tempdir().unwrap();
    let root = std::fs::canonicalize(dir.path()).unwrap();
    // PID 1 of the program's fence alone, the one bubblewrap is told to say what it started on,
    // sleeps before it becomes what it was to be: what follows the first `--`.
    let slow = r#"case " $* " in *" --info-fd "*) ;; *) exec "$REAL" "$@";; esac
n=$#
seen=
for one in "$@"; do
  set -- "$@" "$one"
  if [ -z "$seen" ] && [ "$one" = -- ]; then
    set -- "$@" /bin/sh -c 'sleep 60; exec "$@"' sh
    seen=1
  fi
done
shift "$n"
exec "$REAL" "$@"
"#;
    let Some(mut wrapper) = coganchor::fence::bubblewrap::program()
        .ok()
        .and_then(|real| common::bwrap_stood_in(&root, slow, &real, Path::new(BIN)))
    else {
        eprintln!("skipped: bubblewrap cannot hold paths here");
        return;
    };
    wrapper.arg(BIN);
    let machine = Machine::new();
    let mut a = machine.attached(wrapper, "600");
    let fence = json!({
        "read": ["/"], "write": [root], "online": true,
        "hosts": [], "tmp": "", "drawn": [], "listen": [],
    });
    let started = a.send(
        "turn.start",
        json!({
            "turn": "slow",
            "options": {"plain": true, "fence": fence, "sandbox": "bwrap"},
            "argv": ["sh", "-c", "echo ran"],
            // A home of its own: root's, which a root of a user namespace finds otherwise, is
            // not its to look into.
            "env": {"PATH": "/usr/bin:/bin", "HOME": root},
        }),
    );
    // Well into putting its fence up, which takes it a minute.
    std::thread::sleep(Duration::from_secs(1));
    let stopped = Instant::now();
    a.ok("turn.stop", json!({"turn": "slow"}));
    let (out, exited) = a.ended("slow");
    assert!(
        stopped.elapsed() < Duration::from_secs(10),
        "stopped only after {:?}",
        stopped.elapsed()
    );
    assert_eq!(out, "", "{exited}");
    assert_eq!(exited["signal"], 9, "{exited}");
    let answer = a.answer(started);
    assert!(answer["result"].get("backend").is_none(), "{answer}");
    a.close();
}

/// A supervised turn is said to be walled in by Landlock once its agent has stopped itself
/// behind its walls, and by nothing where the agent died before it could: its walls never went
/// up.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn a_supervised_turn_is_said_walled_in_only_once_its_walls_are_up() {
    use std::os::unix::fs::PermissionsExt as _;

    use coganchor::fence::policy::{LINUX_DEVICES, LINUX_SYSTEM};

    if !common::landlock_runs(coganchor::fence::landlock::able().fs) {
        return;
    }
    let machine = Machine::new();
    let dir = tempfile::tempdir().unwrap();
    let root = std::fs::canonicalize(dir.path()).unwrap();
    let account = root.join("account");
    std::fs::create_dir(&account).unwrap();
    std::fs::write(account.join("auth.json"), "own\n").unwrap();
    let mut write: Vec<String> = LINUX_DEVICES.iter().map(|one| (*one).into()).collect();
    write.push(account.display().to_string());
    let fence = json!({
        "read": LINUX_SYSTEM, "write": write, "online": true,
        "hosts": [], "tmp": "", "drawn": [[account, "write"]], "listen": [],
    });
    let named = root.join("own").display().to_string();
    let map = [format!("{named}={}", account.join("auth.json").display())];
    let options = json!({"fence": fence, "map": map, "sandbox": "landlock"});
    let mut a = machine.attach(Path::new(BIN), "600");
    let walled = a.plain("walled", &["cat", &named], options.clone());
    let (out, exited) = a.ended("walled");
    assert_eq!(out, "own\n", "{walled} {exited}");
    assert_eq!(walled["backend"], "landlock", "{walled}");
    // Started in a directory it may not enter, it dies before it walls itself in. A root
    // enters it all the same.
    if nix::unistd::geteuid().is_root() {
        eprintln!("skipped in part: root enters any directory");
        a.close();
        return;
    }
    let shut = root.join("shut");
    std::fs::create_dir(&shut).unwrap();
    std::fs::set_permissions(&shut, std::fs::Permissions::from_mode(0o000)).unwrap();
    let mut options = options;
    options["plain"] = Value::Bool(true);
    let unwalled = a.ok(
        "turn.start",
        json!({
            "turn": "unwalled",
            "options": options,
            "argv": ["cat", named],
            "cwd": shut,
            "env": {"PATH": "/usr/bin:/bin"},
        }),
    );
    let (out, exited) = a.ended("unwalled");
    assert_eq!(out, "", "{exited}");
    assert_ne!(exited["exit_code"], 0, "{exited}");
    assert!(unwalled.get("backend").is_none(), "{unwalled} {exited}");
    std::fs::set_permissions(&shut, std::fs::Permissions::from_mode(0o700)).unwrap();
    a.close();
}

/// A fenced turn's mapped credentials are answered from nowhere beyond its fence, the fence put
/// up by `sandbox`.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
fn answered_nothing_from_beyond_its_fence(sandbox: &str) {
    use coganchor::fence::policy::{LINUX_DEVICES, LINUX_SYSTEM};
    let machine = Machine::new();
    let dir = tempfile::tempdir().unwrap();
    let root = std::fs::canonicalize(dir.path()).unwrap();
    let (account, outside) = (root.join("account"), root.join("outside"));
    std::fs::create_dir(&account).unwrap();
    std::fs::create_dir(&outside).unwrap();
    std::fs::write(account.join("auth.json"), "own\n").unwrap();
    std::fs::write(outside.join("auth.json"), "outside\n").unwrap();
    std::os::unix::fs::symlink(&outside, account.join("away")).unwrap();
    std::os::unix::fs::symlink("/proc/self", account.join("process")).unwrap();
    let mut write: Vec<String> = LINUX_DEVICES.iter().map(|one| (*one).into()).collect();
    write.push(account.display().to_string());
    let fence = json!({
        "read": LINUX_SYSTEM, "write": write, "online": true,
        "hosts": [], "tmp": "", "drawn": [[account, "write"]], "listen": [],
    });
    let named = ["own", "away", "comm"].map(|name| root.join(name).display().to_string());
    let answered = ["auth.json", "away/auth.json", "process/comm"];
    let map: Vec<String> = named
        .iter()
        .zip(answered)
        .map(|(one, to)| format!("{one}={}", account.join(to).display()))
        .collect();
    let mut a = machine.attach(Path::new(BIN), "600");
    // The device of the devpts at `/dev/pts` first, which under Landlock tells whether the turn
    // runs in a devpts namespace of its own (`common::check_terminals`).
    let reading = format!(
        "stat -c %d /dev/pts; stat -c %i {}; cat {}",
        named[0],
        named.join(" ")
    );
    let started = a.plain(
        "fenced",
        &["sh", "-c", &reading],
        json!({"fence": fence, "map": map, "sandbox": sandbox}),
    );

    assert_eq!(started["backend"], sandbox, "{started}");
    let (out, exited) = a.ended("fenced");
    let (devpts, out) = out.split_once('\n').unwrap_or_default();
    if sandbox == "landlock" {
        common::check_terminals(devpts.parse().expect("the device of /dev/pts"));
    }
    let (inode, read) = out.split_once('\n').unwrap_or_default();
    assert_eq!(read, "own\ncat\n", "{exited}");
    let original = std::fs::metadata(account.join("auth.json")).unwrap();
    let original = std::os::unix::fs::MetadataExt::ino(&original);
    assert!(inode.parse::<u64>().is_ok(), "{out:?}");
    assert_ne!(
        inode,
        original.to_string(),
        "the permitted read was not answered from a staged copy"
    );
    assert_eq!(std::fs::read_dir(&outside).unwrap().count(), 1);
    a.close();
}

/// A turn walled in by nothing is answered nothing of the cog's own either: a mapped name
/// leading into procfs is the turn's own to read.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn an_unfenced_turn_is_answered_nothing_of_the_cogs_own() {
    let machine = Machine::new();
    let dir = tempfile::tempdir().unwrap();
    let root = std::fs::canonicalize(dir.path()).unwrap();
    std::os::unix::fs::symlink("/proc/self", root.join("process")).unwrap();
    let named = root.join("comm").display().to_string();
    let map = [format!("{named}={}", root.join("process/comm").display())];
    let mut a = machine.attach(Path::new(BIN), "600");
    a.plain("unfenced", &["cat", &named], json!({"map": map}));

    let (out, exited) = a.ended("unfenced");
    assert_eq!(out, "cat\n", "{exited}");
    a.close();
}

#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn supervised_turns_answer_paths_of_their_own_side_by_side() {
    let machine = Machine::new();
    let dir = tempfile::tempdir().unwrap();
    let root = std::fs::canonicalize(dir.path()).unwrap();
    let (one, two) = (root.join("one"), root.join("two"));
    std::fs::write(&one, b"first\n").unwrap();
    std::fs::write(&two, b"second\n").unwrap();
    let asked = root.join("asked");
    let mut a = machine.attach(Path::new(BIN), "600");
    let mut b = machine.attach(Path::new(BIN), "600");
    let reading = format!("cat {}; sleep 60", asked.display());
    let started = a.call(
        "turn.start",
        json!({
            "turn": "long",
            "options": {
                "plain": true,
                "redirect": [format!("{}={}", asked.display(), one.display())],
            },
            "argv": ["sh", "-c", reading],
            "env": {"PATH": "/usr/bin:/bin"},
        }),
    );
    if let Some(error) = started.get("error") {
        panic!("{error}");
    }
    let shortly = format!("sleep 1; cat {}", asked.display());
    b.plain(
        "short",
        &["sh", "-c", &shortly],
        json!({"redirect": [format!("{}={}", asked.display(), two.display())]}),
    );
    let (out, exited) = b.ended("short");
    assert_eq!(out, "second\n", "{exited}");
    assert_eq!(exited["exit_code"], 0);
    a.ok("turn.signal", json!({"turn": "long", "sig": 9}));
    let (out, exited) = a.ended("long");
    assert_eq!(out, "first\n");
    assert!(
        exited["exit_code"] == 137 || exited["signal"] == 9,
        "{exited}"
    );
    a.close();
    b.close();
}

/// A CLI whose sign-in renews itself, as such CLIs do: a request refused as expired is made again
/// with what is kept by then, renewed first by whoever holds the lock beside it where nobody has.
/// The service gives a new token for the current one alone, and one spent already, presented
/// again, is the end of the sign-in.
#[cfg(target_os = "linux")]
const RENEWS: &str = r#"
import fcntl, json, os, sys, time

kept, service, requests = sys.argv[1], sys.argv[2], int(sys.argv[3])


def asks(what, token):
    with open(service, "r+") as at:
        fcntl.flock(at, fcntl.LOCK_EX)
        said = json.load(at)
        if token != said["token"] and what == "renew":
            said["spent"] += 1
        elif what == "renew":
            said.update(token=said["token"] + 1, used=0)
        elif token == said["token"] and said["used"] < 6:
            said.update(used=said["used"] + 1, answered=said["answered"] + 1)
        else:
            return None
        at.seek(0)
        at.truncate()
        json.dump(said, at)
        return said["token"]


def signed():
    with open(kept) as at:
        return json.load(at)["refresh_token"]


for _ in range(requests):
    while asks("request", token := signed()) is None:
        while True:
            try:
                os.close(os.open(kept + ".lock", os.O_CREAT | os.O_EXCL))
                break
            except FileExistsError:
                time.sleep(0.002)
        if signed() == token:
            with open(kept + ".new", "w") as at:
                json.dump({"refresh_token": asks("renew", token)}, at)
            os.rename(kept + ".new", kept)
        os.unlink(kept + ".lock")
print("signed in")
"#;

/// Turns of several channels on one account share its sign-in: each renews it with the token there
/// is, never with one another of them has spent, and none reads one half written.
#[cfg(all(
    target_os = "linux",
    any(target_arch = "x86_64", target_arch = "aarch64")
))]
#[test]
fn a_sign_in_several_turns_renew_is_never_renewed_with_a_spent_token() {
    const EACH: usize = 40;
    let machine = Machine::new();
    let dir = tempfile::tempdir().unwrap();
    let root = std::fs::canonicalize(dir.path()).unwrap();
    let (account, service) = (root.join("account"), root.join("service.json"));
    std::fs::create_dir(&account).unwrap();
    std::fs::write(account.join("auth.json"), r#"{"refresh_token": 0}"#).unwrap();
    let begins = json!({"token": 0, "used": 0, "answered": 0, "spent": 0});
    std::fs::write(&service, begins.to_string()).unwrap();
    let named = root.join("own.json").display().to_string();
    let map = [format!("{named}={}", account.join("auth.json").display())];
    let (service, each) = (service.display().to_string(), EACH.to_string());
    let mut channels = [(); 2].map(|()| machine.attach(Path::new(BIN), "600"));
    let turns = ["one", "two", "three"];

    for channel in &mut channels {
        for turn in turns {
            let argv = ["python3", "-c", RENEWS, &named, &service, &each];
            channel.plain(turn, &argv, json!({"map": map}));
        }
    }
    for channel in &mut channels {
        for turn in turns {
            let (out, exited) = channel.ended(turn);
            assert_eq!(out, "signed in\n", "{exited}");
        }
    }

    let said: Value = serde_json::from_slice(&std::fs::read(&service).unwrap()).unwrap();
    assert_eq!(said["spent"], 0, "a spent token was presented: {said}");
    assert_eq!(said["answered"], 6 * EACH, "{said}");
    let left: Vec<_> = std::fs::read_dir(&account).unwrap().collect();
    assert_eq!(left.len(), 1, "{left:?}");
    for channel in channels {
        channel.close();
    }
}

#[test]
fn an_idle_cog_ends() {
    let machine = Machine::new();
    let a = machine.attach(Path::new(BIN), "1");
    let pid = a.hello["pid"].as_i64().unwrap();
    std::thread::sleep(Duration::from_millis(1500));
    assert!(alive(pid), "not idle while a channel is open");
    a.close();
    assert!(gone_within(pid, Duration::from_secs(20)), "still running");
    assert!(!machine.hmz().join("cog.sock").exists());
}

/// REQ-COGANCHOR-002.
#[test]
fn a_cog_of_another_build_is_drained_and_replaced() {
    let machine = Machine::new();
    let shelf = tempfile::tempdir().unwrap();
    let other = shelf.path().join("coganchor");
    common::copy_executable(BIN, &other);

    let mut old = machine.attach(&other, "600");
    let running = old.plain("t", &["sh", "-c", "sleep 2; echo done"], json!({}));
    assert!(running["pid"].as_i64().is_some());
    let mut new = machine.attach(Path::new(BIN), "600");
    assert_ne!(old.hello["pid"], new.hello["pid"]);
    assert_ne!(old.hello["digest"], new.hello["digest"]);
    assert_eq!(machine.record()["pid"], new.hello["pid"]);

    // The drained one runs the turn it has to its end, and then goes.
    let (out, _) = old.ended("t");
    assert_eq!(out, "done\n");
    let old_pid = old.hello["pid"].as_i64().unwrap();
    old.close();
    assert!(
        gone_within(old_pid, Duration::from_secs(20)),
        "drained one stayed"
    );
    new.plain("u", &["true"], json!({}));
    assert_eq!(new.ended("u").1["exit_code"], 0);
    new.close();
}

#[test]
fn a_connection_that_is_no_control_channel_is_closed() {
    let machine = Machine::new();
    let a = machine.attach(Path::new(BIN), "600");
    let mut stranger = UnixStream::connect(machine.hmz().join("cog.sock")).unwrap();
    stranger
        .set_read_timeout(Some(Duration::from_secs(10)))
        .unwrap();
    stranger
        .write_all(b"{\"hello\": \"something else\"}\n")
        .unwrap();
    let mut said = String::new();
    let read = BufReader::new(&stranger).read_line(&mut said).unwrap();
    assert_eq!(read, 0, "{said}");
    a.close();
}

/// `turn.stdin`: answered once the program's pipe took it, whatever else the channel is told of
/// the turn meanwhile; but at once to a controller of the minor version before, which hands a turn
/// one call after another and would wait with the next.
#[test]
fn input_is_answered_as_the_controller_waits_for_it() {
    let machine = Machine::new();
    let lots = base64::engine::general_purpose::STANDARD.encode(vec![b'x'; 1 << 20]);
    for (protocol, waits) in [
        (coganchor::node::control::PROTOCOL, true),
        ("3.7.0", false),
        ("3.0.0", false),
    ] {
        let mut channel = machine.greeted(Command::new(BIN), "600", protocol);
        channel.plain("t", &["/bin/sleep", "60"], json!({}));
        let typed = channel.send("turn.stdin", json!({"turn": "t", "data": lots}));
        for held in [true, false] {
            channel.ok("turn.hold", json!({"turn": "t", "held": held}));
        }
        let first = channel.heard.iter().any(|said| said["id"] == typed);
        assert_eq!(first, !waits, "{protocol}");
        channel.ok("turn.signal", json!({"turn": "t", "sig": 15}));
        assert_eq!(channel.answer(typed)["result"], json!({}));
        assert_eq!(channel.ended("t").1["signal"], 15);
        channel.close();
    }
}

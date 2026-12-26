//! Black-box tests of the command a package is set up by as it is installed: what it is told, when
//! it is ended, and what it may leave.

mod common;

use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use common::{DaemonGuard, IsolatedEnv, RpcClient};

fn put(at: &Path, text: &str) {
    std::fs::create_dir_all(at.parent().unwrap()).unwrap();
    std::fs::write(at, text).unwrap();
}

/// A package of format 1 that a shell sets up.
fn package(at: &Path, kind: &str, script: &str) {
    let script = Value::from(script);
    let text = format!(
        "format = \"1\"\ntype = \"{kind}\"\nid = \"one\"\nname = \"One\"\n\
         [exec]\ncommand = [\"x\"]\nsetup = [\"sh\", \"-c\", {script}]\n"
    );
    put(&at.join("hmz.toml"), &text);
}

fn until(what: &str, holds: impl Fn() -> bool) {
    let last = Instant::now() + Duration::from_secs(20);
    while !holds() {
        assert!(Instant::now() < last, "{what}");
        std::thread::sleep(Duration::from_millis(10));
    }
}

fn client(env: &IsolatedEnv) -> RpcClient {
    let mut client = RpcClient::connect(&env.sock());
    assert!(client.hello().get("result").is_some());
    client
}

/// A daemon that sets a driver up, which would take a minute with what it started.
struct Going {
    env: IsolatedEnv,
    client: RpcClient,
    /// The command, and what it started.
    pids: Vec<i32>,
}

impl Going {
    fn new(starts: impl FnOnce(&IsolatedEnv)) -> Self {
        let env = IsolatedEnv::new();
        let root = env.tmp.path().canonicalize().unwrap();
        let (from, said) = (root.join("from"), root.join("pids"));
        let script = format!(
            "sleep 60 & echo $$ $! > {0}.new; mv {0}.new {0}; wait",
            said.display()
        );
        package(&from, "env-driver", &script);
        starts(&env);
        let mut client = client(&env);
        let asked = json!({
            "jsonrpc": "2.0", "id": 99, "method": "envdrivers.install",
            "params": { "source": from },
        });
        client.send_raw(&asked.to_string());
        until("it was never set up", || said.exists());
        let said = std::fs::read_to_string(&said).unwrap();
        let pids = said.split_whitespace().map(|one| one.parse().unwrap());
        Self {
            pids: pids.collect(),
            env,
            client,
        }
    }

    fn left(&self) -> usize {
        let place = self.env.data.join("hmz/envdrivers");
        place.read_dir().map_or(0, Iterator::count)
    }

    /// Nothing it ran is running, and nothing of it is beside where it would have been.
    fn is_over(&self) {
        // SAFETY: a question of a process by its number.
        let runs = |pid: &i32| unsafe { libc::kill(*pid, 0) } == 0;
        until("it was left running", || !self.pids.iter().any(runs));
        until("a directory was left", || self.left() == 0);
    }
}

impl Drop for Going {
    fn drop(&mut self) {
        for pid in &self.pids {
            // SAFETY: a plain system call, on what this test started.
            unsafe { libc::kill(*pid, libc::SIGKILL) };
        }
    }
}

/// REQ-DAEMON-022: an install given up is answered so, once, and its command ends with it.
#[test]
fn req_daemon_022_a_setup_ends_with_a_call_given_up() {
    let mut daemon = None;
    let mut going = Going::new(|env| daemon = Some(env.spawn_foreground()));
    let cancel = json!({ "jsonrpc": "2.0", "method": "session.cancel", "params": { "id": 99 } });
    going.client.send_raw(&cancel.to_string());
    let said = going.client.read_json();
    assert_eq!(
        (&said["id"], &said["error"]["code"]),
        (&json!(99), &json!(-32800)),
        "{said}"
    );
    going.is_over();
    let said = going.client.does("envdrivers.list", json!({}));
    assert_eq!(said["skipped"], json!([]));
}

/// REQ-DAEMON-022 (Closing the connection), REQ-DAEMON-027: the command ends with the connection,
/// and the daemon, which nobody else is served by, leaves.
#[test]
fn req_daemon_022_a_setup_ends_with_its_connection() {
    let going = Going::new(|env| {
        let ran = env
            .cmd()
            .arg("daemon")
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status()
            .unwrap();
        assert!(ran.success());
        until("the daemon did not start", || env.is_up());
    });
    let Going { env, pids, client } = &going;
    let _ = (pids, env);
    client
        .reader
        .get_ref()
        .shutdown(std::net::Shutdown::Both)
        .unwrap();
    going.is_over();
    until("the daemon stayed", || !going.env.daemon_json().exists());
}

/// REQ-DAEMON-003, REQ-DAEMON-022: an install its lost connection gave up made no change, so that
/// asking for it again under the same key carries it out, and once.
#[test]
fn req_daemon_003_an_install_cut_off_is_asked_for_again() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let root = env.tmp.path().canonicalize().unwrap();
    let (from, ran) = (root.join("from"), root.join("ran"));
    let script = format!(
        "echo 1 >> {0}; [ $(wc -l < {0}) -gt 1 ] || sleep 60",
        ran.display()
    );
    package(&from, "env-driver", &script);
    let asked = json!({ "source": from, "idem": "the-same" });
    let mut cut = client(&env);
    let call = json!({
        "jsonrpc": "2.0", "id": 99, "method": "envdrivers.install", "params": asked,
    });
    cut.send_raw(&call.to_string());
    until("it was never set up", || ran.exists());
    cut.reader
        .get_ref()
        .shutdown(std::net::Shutdown::Both)
        .unwrap();
    let mut again = client(&env);
    let first = again.does("envdrivers.install", asked.clone());
    assert_eq!(first["said"], "installed one current");
    assert!(env.data.join("hmz/envdrivers/one/hmz.toml").is_file());
    assert_eq!(again.does("envdrivers.install", asked), first);
    assert_eq!(std::fs::read_to_string(&ran).unwrap(), "1\n1\n");
}

/// REQ-DAEMON-022: a daemon told to stop ends what it runs, and takes away what was half done,
/// before it goes.
#[test]
fn req_daemon_022_a_setup_ends_with_the_daemon() {
    for signal in [libc::SIGTERM, libc::SIGINT] {
        let mut daemon = None;
        let going = Going::new(|env| daemon = Some(env.spawn_foreground()));
        let mut daemon: DaemonGuard = daemon.unwrap();
        // SAFETY: a plain system call, on what this test started.
        unsafe { libc::kill(daemon.0.id() as i32, signal) };
        assert!(daemon.0.wait().unwrap().success());
        assert_eq!(going.left(), 0);
        going.is_over();
    }
}

/// What a command of a package's is told of the daemon's own environment: where things are, and
/// no secret.
#[test]
fn a_setup_is_told_where_things_are_and_no_secret() {
    let env = IsolatedEnv::new();
    let root = env.tmp.path().canonicalize().unwrap();
    package(
        &root.join("from"),
        "env-driver",
        "env | grep -v ^PWD= > seen",
    );
    let mut command = env.cmd();
    command.args(["run"]).stdout(Stdio::null());
    for name in [
        "HUMANIZE_TOKEN",
        "ANTHROPIC_API_KEY",
        "SSH_AUTH_SOCK",
        "GIT_SSH_COMMAND",
        "HMZ_PYTHON",
    ] {
        command.env(name, "a-secret");
    }
    let mut daemon = DaemonGuard(command.spawn().unwrap());
    daemon.comes_up(&env.sock());
    client(&env).does("envdrivers.install", json!({ "source": root.join("from") }));
    let seen = env.data.join("hmz/envdrivers/one/seen");
    let seen = std::fs::read_to_string(seen).unwrap();
    assert!(!seen.contains("a-secret"), "{seen}");
    let names: Vec<&str> = seen
        .lines()
        .filter_map(|one| Some(one.split_once('=')?.0))
        .collect();
    for name in ["PATH", "HOME", "TMPDIR", "XDG_DATA_HOME", "XDG_CACHE_HOME"] {
        assert!(names.contains(&name), "{name}: {seen}");
    }
}

/// REQ-DAEMON-042: what a setup leaves is moved to its place. Where it wrote where it was, the
/// install fails and names the file, and what was there before stays.
#[test]
fn req_daemon_042_a_setup_that_cannot_be_moved_is_no_install() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = client(&env);
    let root = env.tmp.path().canonicalize().unwrap();
    let verse = root.join("theirs");
    put(
        &verse.join("hmz.toml"),
        "format = \"0\"\ntype = \"flowverse\"\nname = \"Theirs\"\nflows = \".\"\n",
    );
    client.does("flowverses.add", json!({ "url": verse }));
    let data = env.data.join("hmz");
    let cases: [(PathBuf, &str, &str, Value, PathBuf); 3] = [
        (
            root.join("env"),
            "env-driver",
            "envdrivers.install",
            json!({ "source": root.join("env") }),
            data.join("envdrivers/one"),
        ),
        (
            root.join("harness"),
            "harness-driver",
            "harnessdrivers.install",
            json!({ "source": root.join("harness") }),
            data.join("harnessdrivers/one"),
        ),
        (
            verse.join("one"),
            "flow",
            "flowverses.install",
            json!({ "flow": "@theirs/one" }),
            data.join("flowverses/theirs/installed/one"),
        ),
    ];
    for (from, kind, method, asked, at) in cases {
        // What a build leaves beside its program names where it was built, and is not read there.
        package(
            &from,
            kind,
            "echo 1 > made; mkdir -p target/release; cd target/release; \
             echo \"$PWD/program: $PWD/main.rs\" > program.d; \
             echo \"CMAKE_HOME_DIRECTORY:INTERNAL=$PWD\" > CMakeCache.txt; \
             echo \"{\\\"url\\\": \\\"file://$PWD\\\"}\" > direct_url.json; \
             printf \"#!/bin/sh\\n# built in $PWD\\n\" > run; printf \"\\0$PWD\" > program",
        );
        client.does(method, asked.clone());
        assert!(at.join("target/release/program.d").is_file());
        for (file, writes) in [
            (
                ".venv/bin/pip",
                "mkdir -p .venv/bin; echo \"#!$PWD/.venv/bin/python\" > .venv/bin/pip",
            ),
            // As pip writes one whose path is too long for a `#!` line.
            (
                "bin/tool",
                "mkdir bin; printf \"#!/bin/sh\\n'''exec' \\\"$PWD/python\\\" \\\"\\$0\\\"\\n\" > bin/tool",
            ),
            (
                ".venv/pyvenv.cfg",
                "mkdir .venv; echo \"command = venv $PWD/.venv\" > .venv/pyvenv.cfg",
            ),
            (
                "lib/one.pth",
                "mkdir lib; echo \"$(pwd -P)/src\" > lib/one.pth",
            ),
        ] {
            package(&from, kind, writes);
            let said = client.call(method, asked.clone());
            assert_eq!(said["error"]["code"], 400, "{said}");
            let why = said["error"]["message"].as_str().unwrap();
            assert!(why.contains(&format!("in {file}")), "{why}");
            assert!(why.contains("must be able to be moved"), "{why}");
            assert_eq!(std::fs::read_to_string(at.join("made")).unwrap(), "1\n");
            assert_eq!(at.parent().unwrap().read_dir().unwrap().count(), 1);
        }
    }
}

/// REQ-DAEMON-018: a program a setup names is looked up as that of its worker is, so that the
/// worker Humanize brings is the one beside the interpreter `HMZ_PYTHON` names.
#[test]
fn req_daemon_018_a_setup_finds_the_program_its_worker_would() {
    use std::os::unix::fs::PermissionsExt;
    let env = IsolatedEnv::new();
    let root = env.tmp.path().canonicalize().unwrap();
    let from = root.join("from");
    package(&from, "env-driver", "");
    let manifest = std::fs::read_to_string(from.join("hmz.toml")).unwrap();
    let manifest = manifest.replace(r#"["sh", "-c", ""]"#, r#"["hmz-flowrt-worker"]"#);
    put(&from.join("hmz.toml"), &manifest);
    let answer = json!({
        "hmz.flows": "/x", "hmz.drivers": "/x", "hmz.harnessdrivers": "/x", "hmz.envdrivers": "/x",
        "version": "3.12.0", "implementation": "cpython", "platform": "linux-x86_64",
    });
    for (name, does) in [
        ("python3", format!("echo '{answer}'")),
        ("hmz-flowrt-worker", ": > ran".to_owned()),
    ] {
        let at = root.join("named").join(name);
        put(&at, &format!("#!/bin/sh\n{does}\n"));
        std::fs::set_permissions(&at, std::fs::Permissions::from_mode(0o755)).unwrap();
    }
    let mut command = env.cmd();
    command.env("HMZ_PYTHON", root.join("named/python3"));
    let _daemon = env.spawns(command);
    client(&env).does("envdrivers.install", json!({ "source": from }));
    assert!(env.data.join("hmz/envdrivers/one/ran").exists());
}

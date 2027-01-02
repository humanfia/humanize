//! Black-box tests of the command a package is set up by as it is installed: what it is told, when
//! it is ended, and what it may leave.

mod common;

use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use common::pythons::{as_this_one, installed, makes, python, ran, script};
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

/// An install given up is answered so, once, and its command ends with it.
#[test]
fn a_setup_ends_with_a_call_given_up() {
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

/// The command ends with the connection,
/// and the daemon, which nobody else is served by, leaves.
#[test]
fn a_setup_ends_with_its_connection() {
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

/// REQ-DAEMON-046: an install its lost connection gave up made no change, so that
/// asking for it again under the same key carries it out, and once.
#[test]
fn an_install_cut_off_is_asked_for_again() {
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
    // Once it has counted itself: the file is there before, and one ended by then would leave the
    // next to take itself for the first.
    let counted = || std::fs::read_to_string(&ran).is_ok_and(|said| said == "1\n");
    until("it was never set up", counted);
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

/// A daemon told to stop ends what it runs, and takes away what was half done,
/// before it goes.
#[test]
fn a_setup_ends_with_the_daemon() {
    for signal in [libc::SIGTERM, libc::SIGINT] {
        let mut daemon = None;
        let going = Going::new(|env| daemon = Some(env.spawn_foreground()));
        let mut daemon: DaemonGuard = daemon.unwrap();
        // SAFETY: a plain system call, on what this test started.
        unsafe { libc::kill(daemon.0.id() as i32, signal) };
        assert!(daemon.ends().success());
        assert_eq!(going.left(), 0);
        going.is_over();
    }
}

/// REQ-DAEMON-046 (What it is told): a setup has of the daemon's own environment where things are,
/// and no secret.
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

/// REQ-DAEMON-042, REQ-DAEMON-046: what a setup leaves is moved to its place. Where it wrote where it was, the
/// install fails and names the file, and what was there before stays.
#[test]
fn req_daemon_042_a_setup_that_cannot_be_moved_is_no_install() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = client(&env);
    let root = env.tmp.path().canonicalize().unwrap();
    let data = env.data.join("hmz");
    let cases: [(PathBuf, &str, &str, Value, PathBuf); 2] = [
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

/// What installing a driver whose setup is a command is answered, by a daemon started so.
fn sets_up(env: &IsolatedEnv, daemon: Command, runs: &str) -> Value {
    let root = env.tmp.path().canonicalize().unwrap();
    let from = root.join("from");
    package(&from, "env-driver", "");
    let manifest = std::fs::read_to_string(from.join("hmz.toml")).unwrap();
    let before = r#"["sh", "-c", ""]"#;
    assert!(manifest.contains(before));
    put(&from.join("hmz.toml"), &manifest.replace(before, runs));
    let _daemon = env.spawns(daemon);
    client(env).call("envdrivers.install", json!({ "source": from }))
}

/// A setup that names the worker Humanize brings has the one its flow would.
#[test]
fn a_setup_has_the_worker_its_flow_would() {
    let env = IsolatedEnv::new();
    let named = env.tmp.path().join("named");
    python(&named);
    let mut command = env.cmd();
    command.env("HMZ_PYTHON", named.join("python3"));
    // It has no flow to work for there, which the double fails for.
    let asked = sets_up(&env, command, r#"["hmz-flowrt-worker", "--package", "."]"#);
    assert!(asked["error"].is_object(), "{asked}");
    let with = "-Pm hmz.flows.worker --package .";
    assert_eq!(ran(&named).as_deref(), Some(with));
}

/// Where no Python is named as well: the one of an environment that the daemon makes.
#[test]
fn a_setup_has_an_environment_where_no_python_is_named() {
    let env = IsolatedEnv::new();
    let (on_path, made) = (env.tmp.path().join("other"), env.tmp.path().join("made"));
    makes(&on_path, &made);
    let mut command = env.cmd();
    command.env_remove("HMZ_PYTHON");
    command.env("PATH", format!("{}:/usr/bin:/bin", on_path.display()));
    command.env("SHELL", "/usr/bin/false");
    let asked = sets_up(&env, command, r#"["hmz-flowrt-worker", "--package", "."]"#);
    assert!(asked["error"].is_object(), "{asked}");
    let with = "-Pm hmz.flows.worker --package .";
    assert_eq!(ran(&made).as_deref(), Some(with), "{asked}");
}

/// A Python that flows do not run on makes none, and is refused by what it is.
#[test]
fn an_environment_is_not_made_on_a_python_too_old_for_it() {
    let env = IsolatedEnv::new();
    let on_path = env.tmp.path().join("other");
    // The one of this test, which says it is an earlier one.
    let earlier = "import sys; sys.version_info = (3, 9, 0); exec(sys.argv[1])";
    let runs = as_this_one(&format!("python3 -c '{earlier}' \"$2\""));
    let refuses = "[ \"$1\" = -c ] || { : > \"$0.made\"; exit 1; }";
    script(&on_path.join("python3"), &format!("{refuses}\n{runs}"));
    let mut command = env.cmd();
    command.env_remove("HMZ_PYTHON");
    command.env("PATH", format!("{}:/usr/bin:/bin", on_path.display()));
    command.env("SHELL", "/usr/bin/false");
    let asked = sets_up(&env, command, r#"["hmz-flowrt-worker", "--package", "."]"#);
    let why = asked["error"]["message"].as_str().unwrap_or_default();
    let needs = "is Python 3.9, and there is no uv: a flow needs uv, or a Python of 3.13 or later";
    assert!(why.contains(needs), "{asked}");
    assert!(!on_path.join("python3.made").exists());
}

/// Any other program a setup names is on `PATH`: the `python3` beside the daemon is Humanize's.
#[test]
fn a_setup_that_names_python_has_the_one_on_path() {
    let env = IsolatedEnv::new();
    let (bin, on_path) = (env.tmp.path().join("bin"), env.tmp.path().join("other"));
    script(&bin.join("python3"), "exit 1");
    script(&on_path.join("python3"), ": > ran");
    let mut command = installed(&bin, &env.cmd());
    command.env("PATH", format!("{}:/usr/bin:/bin", on_path.display()));
    command.env("SHELL", "/usr/bin/false");
    // What makes an environment asks each Python on `PATH` what it is, where the daemon was started.
    command.current_dir(env.tmp.path());
    let asked = sets_up(&env, command, r#"["python3"]"#);
    assert!(asked["result"].is_object(), "{asked}");
    assert!(env.data.join("hmz/envdrivers/one/ran").exists());
}

/// A flow named by a path is read where it is: the setup its hmz.toml names is run for no call.
#[test]
fn a_flow_named_by_a_path_is_never_set_up() {
    let env = IsolatedEnv::new();
    let root = env.tmp.path().canonicalize().unwrap();
    let (workspace, marked) = (root.join("work"), root.join("set-up"));
    package(
        &workspace.join("one"),
        "flow",
        &format!("touch {}", marked.display()),
    );
    let _daemon = env.spawn_foreground();
    let mut client = client(&env);
    let asked = |more: Value| {
        let mut all = json!({"workspace": workspace, "flow": "./one"});
        all.as_object_mut()
            .unwrap()
            .extend(more.as_object().unwrap().clone());
        all
    };
    for (method, more) in [
        ("flows.get", json!({})),
        ("flows.get", json!({"load": true})),
        ("flows.params", json!({"params": {}})),
        ("flows.setup", json!({})),
        ("flows.check", json!({"task": "t"})),
    ] {
        let said = client.call(method, asked(more));
        assert!(
            said.get("result").is_some() || said.get("error").is_some(),
            "{said}"
        );
        assert!(!marked.exists(), "{method}: {said}");
    }
}

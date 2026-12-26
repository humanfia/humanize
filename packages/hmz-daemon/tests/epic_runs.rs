//! Black-box tests of epics that run: a flow of the project, through the daemon and its runner to
//! what is told of it and kept.

mod common;

use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use common::flows::{hears, leaves, tasked, waits};
use common::{IsolatedEnv, RpcClient};

/// The lines of the record of an epic, by its name.
fn record(env: &IsolatedEnv, name: &str) -> Vec<Value> {
    let kept = std::fs::read_dir(env.data.join("hmz/epics")).unwrap();
    let mut kept = kept.map(|one| one.unwrap().path().join(name).join("epic.jsonl"));
    let at: PathBuf = kept.find(|one| one.is_file()).expect("it is recorded");
    let said = std::fs::read_to_string(at).unwrap();
    said.lines()
        .map(|one| serde_json::from_str(one).unwrap())
        .collect()
}

/// REQ-DAEMON-028: an epic ends as its flow does, or as it is stopped, which each client is told
/// and its record says.
#[test]
fn req_daemon_028_an_epic_ends_as_its_flow_does() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let workspace = env.workspace.to_string_lossy().into_owned();
    let sub = client.does("epic.attach", json!({"workspace": workspace}))["sub"].clone();
    for (task, how, kept, why) in [
        ("return", "done", "done", ""),
        ("raise", "crashed", "failed", "no such thing"),
        ("fail", "failed", "failed", "it could not"),
        ("wait", "stopped", "stopped", ""),
    ] {
        let number = client.does("epic.start", tasked(&env, &sub, task))["run"].clone();
        let epic = loop {
            let run = hears(&mut client, "run");
            // What is told of the run before may still come.
            if run["run"] == number
                && let Some(name) = run["epic"].as_str().filter(|one| !one.is_empty())
            {
                break name.to_owned();
            }
        };
        if task == "wait" {
            waits(&env);
            client.does("epic.stop", json!({"sub": sub}));
        }
        let ended = hears(&mut client, "ended");
        assert_eq!(ended["how"], how, "{task}: {ended}");
        let said = ended["why"].as_str().unwrap_or("");
        assert!(said.contains(why), "{task}: {ended}");
        let all = record(&env, &epic);
        let (began, last) = (&all[0], all.last().unwrap());
        assert_eq!(
            (&began["event"], &last["event"]),
            (&json!("began"), &json!("ended"))
        );
        assert_eq!(
            (&began["flow"], &began["task"]),
            (&json!("./tasked"), &json!(task))
        );
        assert_eq!(last["how"], kept, "{task}: {last}");
        assert!(
            all.iter().any(|one| one["event"] == "opened"),
            "{task}: {all:?}"
        );
    }
    leaves(&env, &mut client);
}

/// REQ-DAEMON-014: a flow is loaded once by the daemon that checks its start and once by the
/// runner, which runs it in the worker that said what it declares.
#[test]
fn req_daemon_014_an_epic_runs_where_its_flow_was_asked() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let workspace = env.workspace.to_string_lossy().into_owned();
    let sub = client.does("epic.attach", json!({"workspace": workspace}))["sub"].clone();
    let mut start = tasked(&env, &sub, "return");
    // One that is remembered is offered by its name.
    let offered = env.workspace.join(".hmz/flows/tasked");
    std::fs::create_dir_all(offered.parent().unwrap()).unwrap();
    std::fs::rename(env.workspace.join("tasked"), &offered).unwrap();
    start["flow"] = json!("@local/tasked");
    for remember in [false, true] {
        start["remember"] = json!(remember);
        client.does("epic.start", start.clone());
        assert_eq!(hears(&mut client, "ended")["how"], "done");
        let started = std::fs::read_to_string(offered.join("workers")).unwrap();
        assert_eq!(started.lines().count(), 2, "remember {remember}: {started}");
        std::fs::remove_file(offered.join("workers")).unwrap();
    }
    leaves(&env, &mut client);
}

/// The flow of a repository, which the daemon leaves to its runner to check. Its worker finds a
/// file by this name beside it.
fn fetched(env: &IsolatedEnv, mark: &str) -> String {
    tasked(env, &json!(null), "return");
    let at = env.workspace.join("tasked");
    std::fs::write(at.join(mark), "").unwrap();
    let who = ["-c", "user.name=x", "-c", "user.email=x@example"];
    for said in [
        &["init", "--quiet"][..],
        &["add", "."],
        &["commit", "--quiet", "-m", "x"],
    ] {
        let mut git = Command::new("git");
        git.arg("-C").arg(&at).args(who).args(said);
        git.env("GIT_CONFIG_GLOBAL", "/dev/null");
        assert!(git.status().unwrap().success());
    }
    format!("git+file://{}", at.display())
}

fn is_there(pid: i32) -> bool {
    // SAFETY: nothing is sent to it.
    unsafe { libc::kill(pid, 0) == 0 }
}

/// The worker started for the flow of a repository, once it is.
fn fetched_worker(env: &IsolatedEnv) -> i32 {
    let until = Instant::now() + Duration::from_secs(30);
    loop {
        let all = walkdir::WalkDir::new(env.tmp.path());
        let mut all = all.into_iter().filter_map(Result::ok);
        let kept = all.find(|one| one.file_name() == "workers");
        let said = kept.and_then(|one| std::fs::read_to_string(one.path()).ok());
        if let Some(pid) = said.and_then(|said| said.trim().parse().ok()) {
            return pid;
        }
        assert!(Instant::now() < until, "no worker was started");
        std::thread::sleep(Duration::from_millis(20));
    }
}

/// Waits until a runner has gone, which is to leave no worker, nor to kill it before its time.
fn goes_after(runner: i32, worker: i32) {
    let began = Instant::now();
    while is_there(runner) {
        assert!(began.elapsed().as_secs() < 45, "the runner did not go");
        std::thread::sleep(Duration::from_millis(20));
    }
    if is_there(worker) {
        // SAFETY: it is what this test had started.
        unsafe { libc::kill(worker, libc::SIGKILL) };
        panic!("the worker is left behind");
    }
    let took = began.elapsed().as_secs();
    assert!(took >= 15, "the worker was not given its time: {took} s");
}

/// REQ-DAEMON-014: a runner that closes ends the worker of a flow that goes no further as it is
/// loaded, and goes after it.
#[test]
fn req_daemon_014_a_runner_that_closes_leaves_no_worker_that_hangs() {
    let env = IsolatedEnv::new();
    let flow = fetched(&env, "hangs");
    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let at = json!({"workspace": env.workspace, "slot": "exec:a"});
    let runner = client.does("hosts.open", at.clone())["pid"].as_i64();
    let runner = i32::try_from(runner.unwrap()).unwrap();
    let sub = client.does("epic.attach", at)["sub"].clone();
    let start = json!({"sub": sub, "flow": flow, "agents": {"worker": "double/m"},
        "budget": {"duration": 60}});
    let start = json!({"jsonrpc": "2.0", "id": 99, "method": "epic.start", "params": start});
    client.send_raw(&start.to_string());
    let worker = fetched_worker(&env);
    // SAFETY: the runner is of this test's own daemon.
    unsafe { libc::kill(runner, libc::SIGTERM) };
    goes_after(runner, worker);
}

/// REQ-DAEMON-014: a runner whose start was refused goes by itself once nobody is there, after
/// the worker that was kept for it and does not go.
#[test]
fn req_daemon_014_a_runner_that_refused_a_start_leaves_no_worker() {
    let env = IsolatedEnv::new();
    let flow = fetched(&env, "lingers");
    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let at = json!({"workspace": env.workspace, "slot": "exec:a"});
    let runner = client.does("hosts.open", at.clone())["pid"].as_i64();
    let runner = i32::try_from(runner.unwrap()).unwrap();
    let sub = client.does("epic.attach", at)["sub"].clone();
    let start = json!({"sub": sub, "flow": flow, "agents": {"nobody": "double/m"},
        "budget": {"duration": 60}});
    let began = Instant::now();
    let said = client.call("epic.start", start);
    let why = said["error"]["message"].as_str().unwrap();
    assert!(why.contains("nobody"), "{said}");
    assert!(began.elapsed().as_secs() < 15, "the answer waits for it");
    let worker = fetched_worker(&env);
    drop(client);
    goes_after(runner, worker);
}

/// Puts a program at a place, which a shell runs.
fn program(at: &Path, text: &str) {
    use std::os::unix::fs::PermissionsExt;
    std::fs::create_dir_all(at.parent().unwrap()).unwrap();
    std::fs::write(at, format!("#!/bin/sh\n{text}\n")).unwrap();
    std::fs::set_permissions(at, std::fs::Permissions::from_mode(0o755)).unwrap();
}

/// Has the directory of a Python environment hold an interpreter that says it has both packages.
fn python(bin: &Path) {
    let answer = json!({
        "hmz.flows": "/x", "hmz.drivers": "/x", "hmz.harnessdrivers": "/x", "hmz.envdrivers": "/x",
        "version": "3.12.0", "implementation": "cpython", "platform": "linux-x86_64",
    });
    program(&bin.join("python3"), &format!("echo '{answer}'"));
}

/// Has a directory hold a `hmz-flowrt-worker` that writes there that it ran, and then does as the
/// worker double does.
fn worker(bin: &Path) {
    let ran = bin.join("ran");
    let text = format!(
        ": > '{}'\nPATH=/usr/local/bin:/usr/bin:/bin exec python3 flow_worker.py",
        ran.display()
    );
    program(&bin.join("hmz-flowrt-worker"), &text);
}

/// Starts an epic of a flow run by `hmz-flowrt-worker`, with `HMZ_PYTHON` naming the interpreter of
/// one directory and another directory first on `PATH`. Answers how it ended, or why it did not
/// start.
fn ends(env: &IsolatedEnv, named: &Path, on_path: &Path) -> Value {
    let mut command = env.cmd();
    let path = format!("{}:/usr/local/bin:/usr/bin:/bin", on_path.display());
    command.env("HMZ_PYTHON", named.join("python3"));
    // A shell that says nothing of the environment to take.
    command.env("PATH", path).env("SHELL", "/bin/false");
    let _daemon = env.spawns(command);
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let workspace = env.workspace.to_string_lossy().into_owned();
    let sub = client.does("epic.attach", json!({"workspace": workspace}))["sub"].clone();
    let asked = tasked(env, &sub, "return");
    let manifest = env.workspace.join("tasked/hmz.toml");
    let text = std::fs::read_to_string(&manifest).unwrap();
    let ours = text.replace(
        r#"["python3", "flow_worker.py"]"#,
        r#"["hmz-flowrt-worker", "--package", "."]"#,
    );
    assert_ne!(text, ours);
    std::fs::write(manifest, ours).unwrap();
    let said = client.call("epic.start", asked);
    let ended = if said.get("error").is_some() {
        said
    } else {
        hears(&mut client, "ended")
    };
    leaves(env, &mut client);
    ended
}

/// REQ-DAEMON-018: the worker Humanize brings, which a flow of format 1 names, is the one beside
/// the interpreter `HMZ_PYTHON` names: one that is nowhere on `PATH`, and before another one there.
#[test]
fn req_daemon_018_the_worker_beside_the_python_named() {
    for another in [false, true] {
        let env = IsolatedEnv::new();
        let (named, on_path) = (env.tmp.path().join("named"), env.tmp.path().join("other"));
        python(&named);
        worker(&named);
        if another {
            worker(&on_path);
        }
        let ended = ends(&env, &named, &on_path);
        assert_eq!(ended["how"], "done", "{ended}");
        assert!(named.join("ran").exists());
        assert!(!on_path.join("ran").exists());
    }
}

/// REQ-DAEMON-018: a file of that name in the flow's own directory is the flow's own worker.
#[test]
fn req_daemon_018_a_worker_of_the_flow_itself_is_its_own() {
    let env = IsolatedEnv::new();
    let named = env.tmp.path().join("named");
    python(&named);
    worker(&named);
    let own = env.workspace.join("tasked");
    worker(&own);
    let ended = ends(&env, &named, &env.tmp.path().join("other"));
    assert_eq!(ended["how"], "done", "{ended}");
    assert!(own.join("ran").exists() && !named.join("ran").exists());
}

/// REQ-DAEMON-018: with no usable interpreter a worker on `PATH` is used, and where there is none
/// the epic is refused, saying which interpreters were tried.
#[test]
fn req_daemon_018_a_worker_with_no_python_found() {
    let env = IsolatedEnv::new();
    let (named, on_path) = (env.tmp.path().join("named"), env.tmp.path().join("other"));
    worker(&on_path);
    let ended = ends(&env, &named, &on_path);
    assert_eq!(ended["how"], "done", "{ended}");
    assert!(on_path.join("ran").exists());

    let env = IsolatedEnv::new();
    let named = env.tmp.path().join("named");
    let ended = ends(&env, &named, &env.tmp.path().join("other"));
    let why = ended.to_string();
    let tried = named.join("python3").display().to_string();
    assert!(
        why.contains("hmz-flowrt-worker") && why.contains(&tried),
        "{why}"
    );
}

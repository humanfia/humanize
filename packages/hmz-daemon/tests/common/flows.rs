//! A flow of a test's own: what it does is its task, and its one agent the harness double.

use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use super::processes::runs;
use super::{IsolatedEnv, RpcClient, double};

const MANIFEST: &str = "format = \"1\"\ntype = \"flow\"\nid = \"tasked\"\nname = \"tasked\"\n\
                        [exec]\ncommand = [\"python3\", \"flow_worker.py\"]\n\
                        [entries.main]\nfunction = \"tasked:main\"\n";

/// Puts the flow in the workspace, and the harness double among the harness drivers. Answers
/// what `epic.start` is given for it, `task` being one of `doubles/flow`.
pub fn tasked(env: &IsolatedEnv, sub: &Value, task: &str) -> Value {
    let copies = |from: PathBuf, to: &Path| {
        std::fs::create_dir_all(to).unwrap();
        for one in std::fs::read_dir(from).unwrap().map(Result::unwrap) {
            if one.path().is_file() {
                std::fs::copy(one.path(), to.join(one.file_name())).unwrap();
            }
        }
    };
    copies(
        double("harness"),
        &env.data.join("hmz/harnessdrivers/double"),
    );
    let at = env.workspace.join("tasked");
    copies(double("flow"), &at);
    let spec = json!({
        "ref": "tasked:main", "name": "main", "description": "", "hidden": false,
        "resumable": false, "at": at, "params": {"type": "object"}, "envs": [], "pools": [],
        "agents": [{
            "name": "worker", "required": true, "multiple": false, "outworlder": false,
            "capabilities": [], "skills": [], "tools": [],
            "permission": {"preset": "workspace-write", "network": false, "granular": []},
        }],
    });
    std::fs::write(at.join("hmz.toml"), MANIFEST).unwrap();
    std::fs::write(at.join("spec.json"), spec.to_string()).unwrap();
    std::fs::write(at.join("params.json"), "{}").unwrap();
    json!({
        "sub": sub, "flow": "./tasked", "task": task, "agents": {"worker": "double/m"},
        "budget": {"duration": 60},
    })
}

/// Has the flow of [`tasked`] be one of the project's own, which is what is offered by a name:
/// `@local/tasked`. Answers where it is.
pub fn offered(env: &IsolatedEnv) -> PathBuf {
    let at = env.workspace.join(".hmz/flows/tasked");
    std::fs::create_dir_all(at.parent().unwrap()).unwrap();
    std::fs::rename(env.workspace.join("tasked"), &at).unwrap();
    at
}

/// The next message of a kind that a subscription is told.
pub fn hears(client: &mut RpcClient, kind: &str) -> Value {
    let until = Instant::now() + Duration::from_secs(30);
    while Instant::now() < until {
        let Some(said) = client.next() else { continue };
        let message = &said["params"]["message"];
        if message["type"] == kind {
            return message.clone();
        }
    }
    panic!("no {kind} was told");
}

/// Waits until the flow has done all it does of `wait`.
pub fn waits(env: &IsolatedEnv) {
    let until = Instant::now() + Duration::from_secs(30);
    while !env.workspace.join("tasked/waiting").exists() {
        assert!(Instant::now() < until, "the flow does not wait");
        std::thread::sleep(Duration::from_millis(20));
    }
}

/// Those of the workers started for the flow of [`tasked`] that run.
pub fn workers(env: &IsolatedEnv) -> Vec<i32> {
    let started = std::fs::read_to_string(env.workspace.join("tasked/workers"));
    let started = started.unwrap_or_default();
    let started = started.lines().map(|one| one.parse().unwrap());
    started.filter(|one| runs(*one)).collect()
}

/// The worker its epic runs in, which none of `others` is: one that was only asked what the flow
/// declares may start after it, and is gone soon.
pub fn worker(env: &IsolatedEnv, others: &[i32]) -> i32 {
    let until = Instant::now() + Duration::from_secs(30);
    loop {
        let mut its = workers(env);
        its.retain(|one| !others.contains(one));
        if let [its] = its[..] {
            return its;
        }
        assert!(Instant::now() < until, "{its:?} run");
        std::thread::sleep(Duration::from_millis(20));
    }
}

/// Ends the host of the workspace, and waits until its runner has gone: a daemon leaves it.
pub fn leaves(env: &IsolatedEnv, client: &mut RpcClient) {
    let workspace = env.workspace.to_string_lossy().into_owned();
    client.does("hosts.stop", json!({"workspace": workspace, "slot": ""}));
    let held = || {
        let all = std::fs::read_dir(env.runtime().join("hmz/hosts"));
        let mut all = all.into_iter().flatten().flatten();
        all.any(|one| one.path().extension().is_some_and(|kind| kind == "json"))
    };
    let until = Instant::now() + Duration::from_secs(30);
    while held() {
        assert!(Instant::now() < until, "its host did not go");
        std::thread::sleep(Duration::from_millis(50));
    }
}

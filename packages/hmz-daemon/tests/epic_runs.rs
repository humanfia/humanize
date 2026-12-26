//! Black-box tests of epics that run: a flow of the project, through the daemon and its runner to
//! what is told of it and kept.

mod common;

use std::path::PathBuf;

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
    client.does("epic.start", tasked(&env, &sub, "return"));
    assert_eq!(hears(&mut client, "ended")["how"], "done");
    let started = std::fs::read_to_string(env.workspace.join("tasked/workers")).unwrap();
    assert_eq!(started.lines().count(), 2, "{started}");
    leaves(&env, &mut client);
}

//! Black-box tests of Ai-chan's tools: what each asks the daemon, and what it answers her.

mod chatting;
mod common;

use serde_json::{Value, json};

use chatting::Home;
use chatting::aichan::{made, tool};
use common::played::{Played, hello, idle};

/// One of hers that may change things in the workspace.
fn doing(home: &Home) -> Value {
    json!({
        "scope": "workspace", "workspace": home.workspace(), "preset": "danger-full-access",
    })
}

/// REQ-DAEMON-001: a host attached to for one call is let go of once that is answered, or it would
/// never fold away.
#[test]
#[cfg_attr(target_os = "macos", ignore = "nothing holds her there")]
fn req_daemon_001_a_host_is_attached_to_for_one_call_alone() {
    let home = Home::new();
    let mut one = made(&home, doing(&home));
    let said = hello(&home.env, "exec:0a", json!({}));
    let runner = Played::dials(&home.env, "runner", said, idle(json!({}))).unwrap();
    for (words, does) in [
        ("say --slot exec:0a --text hi", "say"),
        ("stop --slot exec:0a", "stop"),
        ("stop --slot exec:0a --force", "force"),
    ] {
        tool(&mut one.chat, words);
        let asked: Vec<Value> = runner.every("ask");
        let does = json!(does);
        let does = asked.iter().filter(|one| one["said"]["do"] == does);
        assert_eq!(does.count(), 1, "{words}: {asked:?}");
        let detached = asked.iter().filter(|one| one["said"]["do"] == "detach");
        assert_eq!(
            detached.count(),
            runner.every("attach").len(),
            "{words}: {asked:?}"
        );
    }
    assert_eq!(runner.every("attach").len(), 3);
}

/// REQ-DAEMON-001: the methods listed for her to call are those some reach may, each with what it
/// takes.
#[test]
#[cfg_attr(target_os = "macos", ignore = "nothing holds her there")]
fn req_daemon_001_the_methods_listed_are_those_she_may_call() {
    let home = Home::new();
    let mut one = made(&home, json!({}));
    let document = home.client().does("rpc.discover", json!({}));
    let all = document["methods"].as_array().unwrap();
    for prefix in ["secrets.", "aichan.", "chat.", "nous.", "epic.a"] {
        let listed = tool(&mut one.chat, &format!("hmz-methods --prefix {prefix}"));
        let of = all.iter().filter(|one| {
            let name = one["name"].as_str().unwrap();
            name.starts_with(prefix) && one["x-hmz-reach"]["scope"] != "never"
        });
        let expected: Vec<Value> = of
            .map(|one| {
                let mut params = serde_json::Map::new();
                for param in one["params"].as_array().unwrap() {
                    let mut said = param["schema"].clone();
                    if param["required"] == true {
                        said["required"] = json!(true);
                    }
                    params.insert(param["name"].as_str().unwrap().to_owned(), said);
                }
                json!([one["name"], params])
            })
            .collect();
        let listed = listed.as_array().unwrap().iter();
        let listed: Vec<Value> = listed
            .map(|one| json!([one["method"], one["params"]]))
            .collect();
        assert_eq!(listed, expected, "{prefix}");
        assert_eq!(
            listed.is_empty(),
            ["secrets.", "aichan."].contains(&prefix),
            "{prefix}"
        );
    }
}

/// protocol/daemon/asyncapi.yaml: who connects is known by the user id the system says, whole: one
/// past 2**31 is no other user's.
#[cfg(target_os = "linux")]
#[test]
fn req_daemon_001_a_user_id_is_read_whole() {
    use std::process::Command;

    use chatting::eventually;

    let mut home = Home::new();
    home.daemon.take();
    let own = home.env.cmd();
    let mut command = Command::new("unshare");
    command
        .args(["--user", "--map-user=3000000000"])
        .arg(own.get_program());
    for (name, value) in own.get_envs() {
        command.env(name, value.unwrap());
    }
    home.daemon = Some(home.env.spawns(command));
    let mut one = made(&home, json!({}));
    let said = eventually("answered", || {
        let said = home.client().does("aichan.list", json!({}));
        Some(said).filter(|one| one["conversations"][0]["state"] == "waiting")
    });
    assert_eq!(said["conversations"][0]["id"], json!(1));
    let said = tool(&mut one.chat, "hmz-call --method workspaces.list");
    assert!(said.get("workspaces").is_some(), "{said}");
}

//! Black-box tests of Ai-chan's tools: what each asks the daemon, and what it answers her.

mod chatting;
mod common;

use std::collections::BTreeSet;
use std::process::Command;

use serde_json::{Value, json};

use chatting::aichan::{epic, link, made, tool};
use chatting::{Home, eventually};
use common::played::{Answers, Played, hello, idle};

/// One of hers that may change things in the workspace.
fn doing(home: &Home) -> Value {
    json!({
        "scope": "workspace", "workspace": home.workspace(), "preset": "danger-full-access",
    })
}

/// REQ-DAEMON-001: the environments of an epic are listed, read, written, run in and searched by
/// the host she names, in her workspace where she names none.
#[test]
fn req_daemon_001_an_env_is_reached_by_its_host_in_her_workspace() {
    let home = Home::new();
    let mut one = made(&home, doing(&home));
    let answers: Answers = Box::new(|played, method, params| {
        if method != "env" {
            return idle(json!({}))(played, method, params);
        }
        let does = params["said"]["do"].as_str().unwrap();
        let mut answer = match does.rsplit_once('.').unwrap().1 {
            "list" => json!({"envs": [{"name": "box", "kind": "ssh", "workdir": "/w", "can": []}]}),
            "read" => json!({"text": "hello", "size": 9, "eof": false}),
            "write" => json!({"size": 2}),
            "exec" => json!({"code": 0, "stdout": "out", "stderr": ""}),
            "grep" => json!({"matches": [{"path": "a", "line": 1, "text": "b"}], "more": false}),
            does => panic!("{does}"),
        };
        answer["ok"] = json!(true);
        Some(answer)
    });
    let said = hello(&home.env, "exec:0a", json!({}));
    let runner = Played::dials(&home.env, "runner", said, answers).unwrap();
    for (words, given, answer) in [
        ("env-list", json!({"do": "hosts.env.list"}), "envs"),
        (
            "env-read --env box --path a/b --offset 3 --length 5",
            json!({"do": "hosts.env.read", "env": "box", "path": "a/b", "offset": 3, "length": 5}),
            "text",
        ),
        (
            "env-write --env box --path a/b --text hi",
            json!({"do": "hosts.env.write", "env": "box", "path": "a/b", "text": "hi"}),
            "size",
        ),
        (
            "env-exec --env box --argv ls a --seconds 7",
            json!({"do": "hosts.env.exec", "env": "box", "argv": ["ls", "a"], "seconds": 7}),
            "stdout",
        ),
        (
            "env-grep --env box --pattern b --limit 4",
            json!({"do": "hosts.env.grep", "env": "box", "pattern": "b", "limit": 4}),
            "matches",
        ),
    ] {
        let said = tool(&mut one.chat, &format!("{words} --slot exec:0a"));
        assert!(said.get(answer).is_some(), "{words}: {said}");
        let asked = runner.every("env").pop().unwrap();
        assert_eq!(asked["said"], given, "{words}");
    }
    assert_eq!(runner.every("env").len(), 5);
    assert!(runner.was_asked("attach").is_none());
}

/// REQ-DAEMON-001: where she names no workspace, a call is of hers, and of every one at the scope
/// of the daemon, never of the directory her host runs in.
#[test]
fn req_daemon_001_a_call_that_names_no_workspace_is_of_her_scope() {
    let home = Home::new();
    let other = home.env.tmp.path().join("other");
    std::fs::create_dir(&other).unwrap();
    epic(&home, &home.workspace(), "ours");
    epic(&home, other.to_str().unwrap(), "theirs");
    let scoped = json!({"scope": "workspace", "workspace": home.workspace()});
    let elsewhere = format!("epics-list --workspace {}", other.display());
    for (given, words, listed) in [
        (json!({}), "epics-list", &["ours", "theirs"][..]),
        (json!({}), &*elsewhere, &["theirs"]),
        (scoped, "epics-list", &["ours"]),
    ] {
        let mut one = made(&home, given);
        let said = tool(&mut one.chat, words);
        let runs = said["runs"].as_array().unwrap().iter();
        let names: BTreeSet<&str> = runs.map(|one| one["name"].as_str().unwrap()).collect();
        assert_eq!(names, listed.iter().copied().collect(), "{said}");
    }
}

/// REQ-DAEMON-001: a side question names what its host holds, and of one that holds nothing it
/// fails and asks nothing.
#[test]
fn req_daemon_001_a_side_question_of_a_host_holding_nothing_fails() {
    let home = Home::new();
    let mut one = made(&home, doing(&home));
    let said = hello(&home.env, "exec:0a", json!({}));
    let runner = Played::dials(&home.env, "runner", said, idle(json!({}))).unwrap();
    let words = "tool hmz-ai ask-session --slot exec:0a --key a/1 --question why";
    let said = one.chat.answered(words);
    let why = "The host exec:0a holds no epic to ask a session of.";
    assert!(said.starts_with("1 ") && said.contains(why), "{said}");
    let asked = runner.asked.lock().unwrap().clone();
    assert!(asked.iter().all(|one| one.0 == "status"), "{asked:?}");
}

/// REQ-DAEMON-001: a host attached to for one call is let go of once that is answered, or it would
/// never fold away.
#[test]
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

/// REQ-DAEMON-001: the setting she is shown how to write is one the daemon takes.
#[test]
fn req_daemon_001_the_setting_she_is_shown_is_taken() {
    let home = Home::new();
    let mut one = made(&home, json!({"preset": "danger-full-access"}));
    let help = one.chat.answered("tool hmz-ai settings-set --help");
    let shown = help.split_once("e.g. ").unwrap().1;
    let shown = &shown[..=shown.find('}').unwrap()];
    let values: Value = serde_json::from_str(shown).unwrap();
    let settings = || home.client().does("settings.get", json!({}));
    let before = settings();
    tool(&mut one.chat, &format!("settings-set --values '{shown}'"));
    let after = settings();
    for (name, value) in values.as_object().unwrap() {
        assert_ne!(before[name], *value, "{before}");
        assert_eq!(after[name], *value, "{after}");
    }
}

/// REQ-DAEMON-001: her link is made and reached though the machine directory is so deep that its
/// path is longer than a socket's may be.
#[test]
fn req_daemon_001_her_link_is_reached_however_deep_it_is() {
    let mut home = Home::new();
    home.daemon.take();
    // The same directory by a short name, for what follows from here.
    let (short, deep) = (
        home.env.runtime().to_owned(),
        home.env.tmp.path().join("d".repeat(120)),
    );
    std::fs::rename(&short, &deep).unwrap();
    std::os::unix::fs::symlink(&deep, &short).unwrap();
    let mut command = home.env.cmd();
    command.env("XDG_RUNTIME_DIR", &deep);
    home.daemon = Some(home.env.spawns(command));
    let mut one = made(&home, json!({}));
    let named = one.chat.answered("told HUMANIZE_AICHAN_LINK");
    assert!(named.starts_with(deep.to_str().unwrap()), "{named}");
    assert!(link(&home, &one.chat.slot).exists());
    let said = tool(&mut one.chat, "hmz-call --method workspaces.list");
    assert!(said.get("workspaces").is_some(), "{said}");
}

/// protocol/daemon/asyncapi.yaml: who connects is known by the user id the system says, whole: one
/// past 2**31 is no other user's.
#[cfg(target_os = "linux")]
#[test]
fn req_daemon_001_a_user_id_is_read_whole() {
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

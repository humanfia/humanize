use std::path::Path;

use serde_json::{Value, json};

use super::{Held, Host};
use crate::rpc::RpcError;

fn writes(at: &Path, lines: &[Value]) {
    std::fs::create_dir_all(at.parent().unwrap()).unwrap();
    let said: String = lines.iter().map(|one| format!("{one}\n")).collect();
    std::fs::write(at, said).unwrap();
}

fn opened(at: &str, agent: &str, ident: &str, place: &str) -> Value {
    json!({
        "event": "opened", "at": at, "agent": agent, "backend": "claude", "session": ident,
        "name": format!("{agent}-{ident}"), "where": place,
    })
}

fn began(flow: &str) -> Value {
    json!({
        "event": "began", "at": "2026-01-01T00:00:00.000Z", "flow": flow, "kind": "flow",
        "task": "fix it", "workspace": "/w",
        "agents": [
            {"agent": "builder", "backend": "claude", "model": "opus", "effort": "",
             "provider": "work", "name": "coder"},
        ],
    })
}

/// An epic of two sessions of one agent, the second opened in a flow it called.
fn epic(held: &Held) -> std::path::PathBuf {
    let at = held.asides.places().epics_dir().join("-w/e9");
    writes(
        &at.join("epic.jsonl"),
        &[
            began("ralph"),
            opened("2", "coder", "one", "sessions/claude"),
            opened("4", "coder", "three", "/home/claude"),
            opened("5", "critic", "four", ""),
            opened("6", "critic", "five", "../out"),
            opened("7", "critic", "six", "resume.jsonl"),
            opened("8", "critic", "", "sessions/claude"),
            json!({
                "event": "opened", "at": "9", "agent": "critic", "backend": "claude",
                "session": "seven", "name": "/home/claude", "where": "",
            }),
            json!({"event": "ended", "at": "2026-01-01T00:01:30.500Z", "how": "done"}),
        ],
    );
    writes(
        &at.join("epic.a1.jsonl"),
        &[began("sub"), opened("3", "coder", "two", "")],
    );
    at
}

/// `btw.ask`: a session of an epic no host holds is carried on from where that epic kept it,
/// on the workspace's own host, and stays open over the epics starting there.
#[tokio::test(start_paused = true)]
async fn an_epic_that_was_is_asked_on_the_workspaces_host() {
    let held = Held::new([Host::new("", "e1", "").answers([Ok("one"), Ok("two"), Ok("")])]);
    let at = epic(&held);
    let ask = |to: &'static str| held.asides.ask("a", to, "e9", "q");
    assert_eq!(ask("coder/2").await.unwrap()["answer"], "one");
    let host = &held.hosts[0];
    let opens = |fork: bool, kept: &Path| {
        let mut said = json!({
            "runs": "claude@work/opus:auto", "recall": "two", "kept": kept, "cwd": "/w",
            "fork": true, "do": "aside",
        });
        if !fork {
            said = json!({"runs": "claude@work/opus:auto", "cwd": "/w", "do": "aside"});
        }
        said
    };
    let kept = at.join("sessions/coder-two");
    assert_eq!(host.asked()[0], opens(true, &kept));

    // The host closes every side conversation as an epic starts: this one is opened again.
    host.tells(json!({"type": "started", "seq": 9, "run": 2, "began": 0.0}))
        .await;
    assert_eq!(super::named(&held.asides, "e9"), ["a"]);
    assert_eq!(ask("coder/2").await.unwrap()["answer"], "two");
    assert_eq!(host.asked()[2], opens(true, &kept));

    host.tells(json!({"type": "started", "seq": 10, "run": 3, "began": 0.0}))
        .await;
    assert_eq!(ask("coder/2").await.unwrap()["answer"], "an answer");
    assert_eq!(host.asked()[7], opens(false, &kept));
    let told = host.prompts().pop().unwrap();
    for line in [
        "flow: ralph",
        "workspace: /w",
        "elapsed_seconds: 90.5",
        "finished: yes",
        "- coder (builder): idle, 0 turn(s), model=opus",
    ] {
        assert!(told.lines().any(|one| one == line), "{line} in {told}");
    }
}

/// `btw.ask`: 404 for an epic or a session there is none of, and 409 for one copied as history.
#[tokio::test(start_paused = true)]
async fn what_was_never_there_is_refused() {
    let held = Held::new([Host::new("", "e1", "")]);
    epic(&held);
    let epics = held.asides.places().epics_dir();
    let mut old = began("chat");
    old.as_object_mut().unwrap().remove("kind");
    writes(&epics.join("-w/old/epic.jsonl"), &[old]);
    let history = [began("ralph"), json!({"event": "migrated", "at": "1"})];
    writes(&epics.join("-w/history/epic.jsonl"), &history);
    std::fs::create_dir_all(epics.join("-w/empty")).unwrap();

    let none = |why: &str| Err(RpcError::not_found(why));
    for (to, epic, said) in [
        ("coder/1", "gone", none("There is no epic gone.")),
        ("coder/1", "empty", none("There is no epic empty.")),
        ("coder/1", "old", none("old opened no session coder/1.")),
        ("coder/1", "../e9", none("There is no epic ../e9.")),
        ("coder/4", "e9", none("e9 opened no session coder/4.")),
        ("nobody/1", "e9", none("e9 opened no session nobody/1.")),
        // Each line but the first says what no session is: kept outside the epic or as a
        // record of it, of no name, or of one that is a path.
        ("critic/2", "e9", none("e9 opened no session critic/2.")),
        (
            "critic/1",
            "e9",
            none("e9 says nothing of what critic ran as."),
        ),
        (
            "coder/1",
            "history",
            Err(RpcError::conflict(
                "history was copied as history from an earlier release.",
            )),
        ),
    ] {
        assert_eq!(
            held.asides.ask("a", to, epic, "q").await,
            said,
            "{to} of {epic}"
        );
    }
    assert_eq!(held.asides.listed("e9"), Vec::<Value>::new());
}

/// `btw.ask`: a chat's agent is the one last set, and a session it brought from elsewhere is
/// looked for in the chat itself.
#[tokio::test(start_paused = true)]
async fn a_chat_folded_away_is_asked_as_it_last_stood() {
    let held = Held::new([Host::new("", "e1", "")]);
    let at = held.asides.places().chats_dir().join("-w/c5");
    let agent = json!({"agent": "assistant", "backend": "codex", "model": "gpt", "effort": "high"});
    let mut first = began("");
    first["kind"] = json!("chat");
    // The epic that 0.2 kept it as, and that a copy of it was made of since, says no more of it.
    let was = held.asides.places().epics_dir().join("-w/c5/epic.jsonl");
    writes(&was, &[first.clone()]);
    writes(
        &at.join("chat.jsonl"),
        &[
            first,
            opened("2", "assistant", "one", "/elsewhere/claude"),
            json!({"event": "imported", "at": "3"}),
            json!({"event": "set", "at": "4", "agents": [agent]}),
            opened("5", "assistant", "two", "/home/claude"),
        ],
    );
    for (to, ident, kept) in [
        ("assistant/1", "one", at.join("sessions/claude")),
        ("assistant/2", "two", "/home/claude".into()),
    ] {
        held.asides.ask(to, to, "c5", "q").await.unwrap();
        let asked = held.hosts[0].asked();
        let opens = asked.iter().rfind(|one| one["runs"].is_string()).unwrap();
        assert_eq!(opens["runs"], "codex/gpt:high");
        assert_eq!(
            (&opens["recall"], &opens["kept"]),
            (&json!(ident), &json!(kept))
        );
    }
}

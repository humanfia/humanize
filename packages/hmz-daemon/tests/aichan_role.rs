//! Black-box tests of what the assistant of Ai-chan's conversations is told ahead of what is said,
//! and what it is offered. She runs on Linux alone, under bubblewrap.

#![cfg(target_os = "linux")]

mod chatting;
mod common;

use serde_json::{Value, json};

use chatting::{Chat, Home, eventually, refused};

/// A conversation of hers begun with a line, followed until she has answered it.
fn made(home: &Home, nous: &str, task: &str) -> Chat {
    let given = json!({"scope": "daemon", "nous": nous, "task": task});
    let said = home.client().does("aichan.create", given);
    let text = |name: &str| said[name].as_str().unwrap().to_owned();
    let mut chat = Chat::follows(home, &text("workspace"), &text("slot"));
    chat.between();
    chat
}

/// Whether a prompt is the briefing, and what it ends with.
fn briefed(prompt: &str) -> (bool, &str) {
    let said = prompt.rsplit_once("The user says:\n\n");
    let of = prompt.starts_with("You are Ai-chan, ");
    (of, said.map_or(prompt, |one| one.1))
}

/// REQ-DAEMON-016: she is briefed with the first words said to her, and not with a command of her
/// harness's own, which goes as it is.
#[test]
fn req_daemon_016_she_is_briefed_with_words_and_not_with_a_command() {
    let home = Home::new();
    let mut chat = made(&home, "talker/m:high", "/echo hi");
    chat.say("hello");
    chat.between();
    assert_eq!(chat.answered("echo more"), "more");
    let prompts = home.prompts();
    let all: Vec<_> = prompts.iter().map(|one| briefed(one)).collect();
    assert_eq!(
        all,
        [(false, "/echo hi"), (true, "hello"), (false, "echo more")]
    );
}

/// REQ-DAEMON-032: a conversation put in the place of one that cannot be carried on waits for what
/// is said, taking no turn before, and is briefed with that.
#[test]
fn req_daemon_032_a_conversation_put_in_the_place_of_another_is_briefed() {
    let home = Home::new();
    let chat = made(&home, "talker/m:high", "echo first");
    home.client().does("hosts.stop", chat.slot());
    eventually("folded", || {
        let said = home.client().does("aichan.list", json!({}));
        (said["conversations"][0]["state"] == "folded").then_some(())
    });
    home.told("sole");
    let mut again = Chat::follows(&home, &chat.workspace, &chat.slot);
    let lost = "This conversation could not be carried on (talker cannot fork a session), so this \
                is a new one.";
    assert_eq!(again.between(), lost);
    assert_eq!(home.prompts().len(), 1);
    again.say("hello");
    again.between();
    assert_eq!(again.answered("echo more"), "more");
    let prompts = home.prompts();
    let all: Vec<_> = prompts.iter().map(|one| briefed(one)).collect();
    assert_eq!(all[1..], [(true, "hello"), (false, "echo more")]);
}

/// REQ-DAEMON-016: she is offered her tools only as her harness takes them: as a program, over MCP,
/// or neither.
#[test]
fn req_daemon_016_she_is_offered_the_tools_her_harness_takes() {
    let home = Home::new();
    let all: [(&str, &[&str]); 4] = [
        ("programs", &["cli"]),
        ("mcps", &["mcp"]),
        ("both", &["cli", "mcp"]),
        ("neither", &[]),
    ];
    for (id, takes) in all {
        home.installs(id, |said| {
            said.replace("[\"cli\"]", &json!(takes).to_string())
        });
    }
    for (id, takes) in all {
        made(&home, &format!("{id}/m:high"), "hello");
        let at = home
            .env
            .data
            .join(format!("hmz/harnessdrivers/{id}/heard.jsonl"));
        let heard = chatting::lines(&at);
        let opened = heard.iter().find(|one| one["method"] == "session.open");
        let opened = &opened.unwrap()["params"];
        let many = |kind: &str| opened[kind].as_array().unwrap().len();
        let (programs, tools) = (many("clis"), many("tools"));
        let is_offered = [("cli", programs > 0), ("mcp", tools > 0)];
        let modes = is_offered.iter().filter(|one| one.1).map(|one| one.0);
        assert_eq!(modes.collect::<Vec<_>>(), takes, "{id}: {opened}");
    }
}

/// REQ-DAEMON-001: her conversation is given no other nous, by whatever its chat is called.
#[test]
fn req_daemon_001_her_conversation_is_given_no_other_nous() {
    let home = Home::new();
    let mut chat = made(&home, "talker/m:high", "hello");
    let status = home.client().does("hosts.status", chat.slot());
    let given = json!({"chat": status["chat"], "agent": "talker/n:high"});
    let said = home.client().call("chat.agent", given);
    let (code, _) = refused(&said);
    assert!(matches!(code, 404 | 409), "{said}");
    assert_eq!(chat.answered("echo more"), "more");
    let row = home.client().does("aichan.list", json!({}))["conversations"][0].clone();
    assert_eq!(row["nous"], json!("talker/m:high"));
    let last: Value = home.last("turn.start");
    assert_eq!(last["prompt"], json!("echo more"));
    let opened = home.heard().into_iter();
    let opened = opened.filter(|one| one["method"] == "session.open");
    assert_eq!(opened.count(), 1);
}

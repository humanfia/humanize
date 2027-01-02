//! Ai-chan's conversations, made and followed, and sessions over their scoped links.

use std::path::PathBuf;

use serde_json::{Value, json};

use super::{Chat, Home, eventually, refused};
use crate::common::RpcClient;

/// A conversation made, by what `aichan.create` answered, and its host followed.
pub struct Made {
    pub id: i64,
    pub chat: Chat,
}

pub fn made(home: &Home, more: Value) -> Made {
    let mut given = json!({"scope": "daemon", "nous": "talker/m:high", "task": "hello"});
    for (name, one) in more.as_object().unwrap() {
        given[name] = one.clone();
    }
    let said = home.client().does("aichan.create", given);
    let text = |name: &str| said[name].as_str().unwrap().to_owned();
    let mut chat = Chat::follows(home, &text("workspace"), &text("slot"));
    chat.between();
    // That her chat is hers is known of what is written down, once her host has said its name.
    let status = home.client().does("hosts.status", chat.slot());
    let named = ["chat", "epic"].map(|one| status[one].as_str().unwrap_or(""));
    let named = named.into_iter().find(|one| !one.is_empty()).unwrap();
    let all = home.env.data.join("hmz/ai");
    eventually("written down whose chat it is", || {
        let all = walkdir::WalkDir::new(&all).into_iter().flatten();
        let mut all = all.filter(|one| one.file_name() == "conversations.yaml");
        let said = std::fs::read_to_string(all.next()?.path()).ok()?;
        said.contains(named).then_some(())
    });
    let id = said["id"].as_i64().unwrap();
    Made { id, chat }
}

pub fn link(home: &Home, slot: &str) -> PathBuf {
    let name = slot.strip_prefix("ai:").unwrap();
    home.env.runtime().join(format!("hmz/ai-{name}.sock"))
}

pub fn hello(client: &mut RpcClient, kind: &str) -> Value {
    let client_of = json!({"name": "", "kind": kind});
    client.call(
        "session.hello",
        json!({"protocol": "5.0.0", "client": client_of}),
    )
}

/// A session over her scoped link, as her tools open one.
pub fn hers(home: &Home, slot: &str) -> RpcClient {
    let mut client = RpcClient::connect(&link(home, slot));
    assert!(hello(&mut client, "ai-chan").get("result").is_some());
    client
}

pub fn listed(home: &Home) -> Vec<Value> {
    let said = home.client().does("aichan.list", json!({}));
    said["conversations"].as_array().unwrap().clone()
}

/// What a call of hers is refused 403 with, which the contract states once for every method.
pub fn no(ai: &mut RpcClient, method: &str, params: Value) -> String {
    let asked = json!({"jsonrpc": "2.0", "id": 0, "method": method, "params": params});
    ai.send_raw(&asked.to_string());
    let mut said = ai.read_json();
    // What a host she is attached to tells comes between.
    while said.get("method").is_some() {
        said = ai.read_json();
    }
    let (code, why) = refused(&said);
    assert_eq!(code, 403, "{method}: {why}");
    why
}

/// Runs one of her tools as her program, and answers the JSON it printed.
pub fn tool(chat: &mut Chat, words: &str) -> Value {
    let said = chat.answered(&format!("tool hmz-ai {words}"));
    let read = said.strip_prefix("0 ").map(serde_json::from_str);
    read.and_then(Result::ok)
        .unwrap_or_else(|| panic!("{words}: {said}"))
}

/// Writes down an epic of a workspace as one that is over was kept.
pub fn epic(home: &Home, workspace: &str, name: &str) {
    let key = |one: char| {
        if one.is_ascii_alphanumeric() {
            one
        } else {
            '-'
        }
    };
    let key: String = workspace.chars().map(key).collect();
    let at = home.env.data.join("hmz/epics").join(key).join(name);
    std::fs::create_dir_all(&at).unwrap();
    let began = json!({
        "event": "began", "at": "2026-01-02T03:04:05Z", "flow": "goal", "task": "hello",
        "workspace": workspace, "agents": [],
    });
    std::fs::write(at.join("epic.jsonl"), format!("{began}\n")).unwrap();
}

/// Whether a program that the harness of a conversation has started now is held by bubblewrap, or is
/// not started as that alone is to hold it and is not there.
pub fn is_held_by_bubblewrap(chat: &mut Chat) -> bool {
    chat.say("starts");
    let said = chat.hears("result")["text"].clone();
    chat.between();
    let said = said.as_str().unwrap();
    said.contains("bwrap") && !said.contains("Landlock")
}

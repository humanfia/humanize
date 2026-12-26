//! Black-box tests of what of Ai-chan holds where she cannot run too: what is refused before
//! anything of a conversation is there. Every other test of hers is in a file or a module for Linux
//! alone, so that a new one there needs no mark of its own.

mod chatting;
mod common;

use serde_json::{Value, json};

use chatting::aichan::listed;
use chatting::{Home, refused};

/// REQ-DAEMON-001: a conversation is made only as it can be, and nothing is kept of one refused.
#[test]
fn req_daemon_001_a_conversation_said_wrongly_is_refused() {
    let home = Home::new();
    let of = home.workspace();
    let asks = |more: Value| {
        let mut given = json!({"scope": "daemon", "task": "hi"});
        for (name, one) in more.as_object().unwrap() {
            given[name] = one.clone();
        }
        refused(&home.client().call("aichan.create", given))
    };
    let nous = "talker/m";
    for (given, why) in [
        (
            json!({"scope": "room"}),
            "An Ai-chan's scope is daemon, workspace or epic.",
        ),
        (
            json!({"scope": "workspace"}),
            "A workspace scope names its workspace.",
        ),
        (
            json!({"scope": "epic"}),
            "A epic scope names its workspace.",
        ),
        (
            json!({"workspace": of}),
            "A daemon scope names no workspace and no epic.",
        ),
        (
            json!({"scope": "workspace", "workspace": of, "epic": "e"}),
            "A workspace scope names no epic.",
        ),
        (
            json!({"scope": "epic", "workspace": of}),
            "An epic scope names its epic.",
        ),
        (
            json!({"preset": "workspace-write"}),
            "An Ai-chan's preset is read-only or danger-full-access.",
        ),
        (
            json!({}),
            "Name Ai-chan's nous: the ai_chan setting names none.",
        ),
        (
            json!({"nous": "nothing"}),
            "nothing is not a nous or an agent spec.",
        ),
        (
            json!({"nous": nous, "task": " \n"}),
            "Tell Ai-chan something to start with.",
        ),
    ] {
        assert_eq!(asks(given), (400, why.to_owned()));
    }
    let gone = json!({"scope": "epic", "workspace": of, "epic": "none", "nous": nous});
    assert_eq!(asks(gone), (404, format!("There is no epic none in {of}.")));
    assert!(listed(&home).is_empty());
    let settings = std::fs::read_to_string(home.env.settings_toml()).unwrap();
    assert!(!settings.contains("ai_chan"));

    // Attached to by hand, a slot of no conversation is none.
    let slot = json!({"workspace": of, "slot": "ai:0a"});
    let said = home.client().call("epic.attach", slot);
    assert_eq!(
        refused(&said),
        (404, "There is no Ai-chan conversation ai:0a.".to_owned())
    );
}

/// REQ-DAEMON-024: a conversation and a chat that are to be remembered in a settings file that
/// cannot be read are refused, naming it, before anything of them is there; a chat that is not is
/// started.
#[test]
fn req_daemon_024_nothing_is_started_that_cannot_be_remembered() {
    let home = Home::new();
    let at = home.env.settings_toml();
    let broken = std::fs::read_to_string(&at).unwrap() + "details = [\n";
    std::fs::write(&at, &broken).unwrap();
    let why = format!(
        "Something went wrong here: {} cannot be read: correct or remove it",
        at.display()
    );
    let agent = "talker/m:high";
    let chat = json!({"workspace": home.workspace(), "agent": agent, "task": "echo one"});
    let mut remembered = chat.clone();
    remembered["remember"] = json!(true);
    let hers = json!({"scope": "daemon", "nous": agent, "task": "echo one"});
    let mut client = home.client();
    for (method, given) in [("aichan.create", hers), ("chat.start", remembered)] {
        assert_eq!(refused(&client.call(method, given)), (-32603, why.clone()));
    }
    assert_eq!(client.does("hosts.list", json!({}))["held"], json!([]));
    assert_eq!(listed(&home), Vec::<Value>::new());
    assert_eq!(client.does("chat.list", json!({}))["total"], json!(0));

    client.does("chat.start", chat);
    assert_eq!(std::fs::read_to_string(&at).unwrap(), broken);
}

/// REQ-DAEMON-001: no conversation is made where nothing can hold her harness.
#[cfg(target_os = "macos")]
#[test]
fn req_daemon_001_a_mac_cannot_hold_her() {
    let home = Home::new();
    let given = json!({"scope": "daemon", "nous": "talker/m", "task": "hi"});
    let refusal = refused(&home.client().call("aichan.create", given));
    let why = "Ai-chan runs on Linux, under bubblewrap, and not yet on macOS";
    assert_eq!(refusal, (409, why.to_owned()));
    assert!(listed(&home).is_empty());
}

/// Stands for those that are not there on a Mac, to say so where the tests are run.
#[cfg(target_os = "macos")]
#[test]
#[ignore = "bubblewrap, which her harness is held by, is Linux's alone"]
fn every_other_test_of_hers() {}

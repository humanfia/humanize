//! Black-box tests of hosts as they start and of the frontends attached to them, which each host
//! counts and lets go of.

mod chatting;
mod common;

use std::time::Duration;

use serde_json::{Value, json};

use chatting::{Home, eventually, refused};
use common::played::{Answers, Played, hello, idle};

/// REQ-DAEMON-025: `chat:` and `exec:` alone are each a host of its own, however often asked for.
#[test]
fn req_daemon_025_each_new_slot_is_its_own() {
    let home = Home::new();
    let mut client = home.client();
    for kind in ["chat:", "exec:"] {
        let opened = [(); 2].map(|()| {
            let new = json!({"workspace": home.workspace(), "slot": kind});
            client.does("hosts.open", new)
        });
        let slots = opened.each_ref().map(|one| one["slot"].as_str().unwrap());
        assert!(slots.iter().all(|one| one.starts_with(kind)), "{slots:?}");
        assert_ne!(slots[0], slots[1]);
        assert_ne!(opened[0]["pid"], opened[1]["pid"]);
    }
}

/// REQ-DAEMON-019: the host is asked to let go of the frontend of a session that closed, which it
/// would else go on counting.
#[test]
fn req_daemon_019_a_closed_sessions_frontend_is_let_go() {
    let home = Home::new();
    let said = hello(&home.env, "", json!({}));
    let runner = Played::dials(&home.env, "runner", said, idle(json!({}))).unwrap();
    let mut client = home.client();
    client.does("epic.attach", json!({"workspace": home.workspace()}));
    assert_eq!(runner.every("detach"), Vec::<Value>::new());
    drop(client);
    eventually("let go", || runner.was_asked("detach"));
    std::thread::sleep(Duration::from_millis(100));
    assert_eq!(runner.every("detach"), [json!({"client": "c1"})]);
}

/// REQ-DAEMON-019: a frontend that ended as it attached is refused, and the one its host made for
/// it is let go of.
#[test]
fn req_daemon_019_one_that_ended_as_it_attached_is_let_go() {
    let home = Home::new();
    let ends: Answers = Box::new(|played, method, params| {
        if method == "attach" {
            played.tells(&params["tag"], json!({"type": "gone", "why": "let go"}));
            return Some(json!({"client": "c1"}));
        }
        Some(json!({}))
    });
    let said = hello(&home.env, "", json!({}));
    let runner = Played::dials(&home.env, "runner", said, ends).unwrap();
    let at = json!({"workspace": home.workspace()});
    let why = refused(&home.client().call("epic.attach", at));
    assert_eq!(why, (409, "This frontend has gone.".to_owned()));
    eventually("let go", || runner.was_asked("detach"));
    std::thread::sleep(Duration::from_millis(100));
    assert_eq!(runner.every("detach"), [json!({"client": "c1"})]);
}

/// REQ-DAEMON-025: a frontend whose host closed before it answered may have been made, which its
/// client is told.
#[test]
fn req_daemon_025_an_attach_whose_answer_was_lost_says_so() {
    let home = Home::new();
    let goes: Answers = Box::new(|played, method, _| {
        if method == "attach" {
            played.hangs_up();
        }
        None
    });
    let said = hello(&home.env, "", json!({}));
    let _runner = Played::dials(&home.env, "runner", said, goes).unwrap();
    let at = json!({"workspace": home.workspace()});
    let said = home.client().call("epic.attach", at);
    assert_eq!(refused(&said), (409, "this host has closed".to_owned()));
    assert_eq!(said["error"]["data"], json!({"lost": true}));
}

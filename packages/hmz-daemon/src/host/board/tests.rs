use std::sync::Arc;

use serde_json::{Value, json};

use super::{Board, Whose};
use crate::host::lines::doubles::{Flows, Held};

fn no(why: &str) -> Value {
    json!({"ok": false, "why": why})
}

/// Every line as `key value about whose by`.
fn lines(said: &Value) -> Vec<String> {
    let items = said["items"].as_array().expect("a board").iter();
    let text = |one: &Value| {
        ["key", "value", "about", "whose", "by"]
            .map(|name| one[name].as_str().unwrap().to_owned())
            .join("|")
    };
    items.map(text).collect()
}

/// `epic.board`: the last epic's board is written as the user and removed where the value is
/// empty, every frontend being told how it then stands.
#[tokio::test(start_paused = true)]
async fn the_person_writes_and_removes_lines() {
    let board = Arc::new(Board::default());
    let held = Held::new(Flows {
        board: Some(board.clone()),
        ..Flows::default()
    });
    let (alice, bob) = (held.client("alice"), held.client("bob"));
    let flow = held.started(&alice).await;
    let put = |key, value, about, whose| board.put(key, value, about, whose, Whose::Flow);
    put("todo", "one", Some("what is next"), None).unwrap();
    put("doing", "none", None, Some(Whose::Flow)).unwrap();
    flow.told().await.changed();
    let stands = ["todo|one|what is next|both|flow", "doing|none||flow|flow"];
    assert_eq!(lines(&bob.last("board")), stands);

    let said = alice.asks("board", json!({"key": " todo ", "value": "two"}));
    assert_eq!(said.await, json!({"ok": true}));
    let stands = ["todo|two|what is next|both|user", "doing|none||flow|flow"];
    assert_eq!(lines(&bob.last("board")), stands);

    for (said, why) in [
        (
            json!({"key": "doing", "value": "x"}),
            "doing is flow's to change, not user's",
        ),
        (
            json!({"key": "doing"}),
            "doing is flow's to change, not user's",
        ),
        (json!({"key": "done"}), "done is not on the board"),
        (
            json!({"key": " ", "value": "x"}),
            "a line of the board is named",
        ),
    ] {
        assert_eq!(alice.asks("board", said).await, no(why));
    }
    assert_eq!(lines(&bob.last("board")), stands);

    let said = alice.asks("board", json!({"key": "todo", "value": ""}));
    assert_eq!(said.await, json!({"ok": true}));
    assert_eq!(lines(&bob.last("board")), ["doing|none||flow|flow"]);
}

/// `epic.board` where no epic has run, and where the last has no board.
#[tokio::test(start_paused = true)]
async fn a_run_with_no_board_takes_no_line() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let line = json!({"key": "k", "value": "v"});
    let refused = no("this run has no board");
    assert_eq!(alice.asks("board", line.clone()).await, refused);
    held.started(&alice).await;
    assert_eq!(alice.asks("board", line).await, refused);
    assert_eq!(alice.last("board"), json!({"type": "board", "items": null}));
}

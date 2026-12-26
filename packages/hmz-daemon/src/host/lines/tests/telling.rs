//! What a session of a run says of itself and of the lines it was given.

use serde_json::{Map, Value, json};

use super::{landing, said};
use crate::host::lines::doubles::{Flows, Held, settles};
use crate::seam::agent::{AgentSession, Opened, Said};

/// REQ-DAEMON-030: words written into a turn that its agent never took are told, as they were said,
/// to whoever said them once the turn is over.
#[tokio::test(start_paused = true)]
async fn words_an_agent_never_took_are_told_as_its_turn_ends() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    let seat = run.opens("A").await;
    run.begins(&seat).await;
    for (text, takes) in [("look here", true), ("and there", false)] {
        said(&alice, text, "A").await;
        landing(&seat).1.send(Ok(())).unwrap();
        settles().await;
        if takes {
            run.says(&seat, "took", text).await;
        }
    }
    assert!(alice.of("unheld").is_empty());
    run.says(&seat, "ends", "").await;
    let unheld = alice.of("unheld");
    assert_eq!(unheld.len(), 1);
    assert_eq!(
        (&unheld[0]["run"], &unheld[0]["agent"], &unheld[0]["texts"]),
        (&json!(1), &json!("A"), &json!(["and there"]))
    );
    assert_eq!(alice.last("waiting")["given"], json!([]));
    // Said to have been lost, and not given to the next turn too.
    assert!(run.begins(&seat).await.is_empty());
}

/// REQ-DAEMON-030, "Taking a line back": one on its way into a turn is taken back no more than one
/// the agent has.
#[tokio::test(start_paused = true)]
async fn a_line_on_its_way_into_a_turn_is_not_taken_back() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    let seat = run.opens("A").await;
    run.begins(&seat).await;
    said(&alice, "look here", "A").await;
    let id = alice.last("waiting")["given"][0]["id"].clone();
    let why = "that line has already been claimed by a turn";
    let no = json!({"ok": false, "why": why});
    assert_eq!(alice.asks("unsay", json!({ "id": id })).await, no);
    landing(&seat).1.send(Ok(())).unwrap();
    settles().await;
    assert_eq!(alice.asks("unsay", json!({ "id": id })).await, no);
    run.says(&seat, "took", "look here").await;
    assert_eq!(alice.asks("unsay", json!({ "id": id })).await, no);
    assert!(alice.of("unsaid").is_empty());
}

/// REQ-DAEMON-019: a session that opens, and each thing it says, are told with all that is known of
/// them, each session numbered for its agent.
#[tokio::test(start_paused = true)]
async fn a_session_and_what_it_says_are_told_whole() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    run.opens("A").await;
    let about = Opened {
        counts: vec!["input".into(), "output".into()],
        forks: true,
        kept: "/kept/here".into(),
        harness: "local".into(),
        ..Opened::default()
    };
    let seat = run.opened("A", about).await;
    let last = |kind: &str| -> Value {
        let mut told = alice.last(kind);
        let whole = told.as_object_mut().unwrap();
        assert!(whole.shift_remove("seq").unwrap().is_u64());
        json!(whole)
    };
    let mut opened = last("opened");
    for when in ["mono", "wall"] {
        let at = opened.as_object_mut().unwrap().shift_remove(when);
        assert!(at.unwrap().is_f64(), "{when}");
    }
    assert_eq!(
        opened,
        json!({
            "type": "opened", "run": 1, "role": "builder", "key": "A/2", "agent": "A",
            "cli": "fake", "model": "model", "counts": ["input", "output"], "forks": true,
            "person": false, "kept": "/kept/here", "harness": "local",
            "env": {
                "role": "", "kind": "local", "target": "", "workdir": "/work", "anchored": false,
            },
        })
    );
    let object = |said: Value| -> Map<String, Value> { said.as_object().unwrap().clone() };
    let result = Said {
        kind: "result".into(),
        text: "done".into(),
        whose: "sub-1".into(),
        tokens: object(json!({"model": 9})),
        spent: object(json!({"output": 9})),
        cost: Some(0.25),
        money: "$0.25".into(),
    };
    let as_said: std::sync::Arc<dyn AgentSession> = seat.clone();
    run.told().await.said(&as_said, &result);
    let mut event = last("event");
    for when in ["mono", "at"] {
        let at = event.as_object_mut().unwrap().shift_remove(when);
        assert!(at.unwrap().is_f64(), "{when}");
    }
    assert_eq!(
        event,
        json!({
            "type": "event", "run": 1, "key": "A/2", "session": "A/2", "agent": "A",
            "cli": "fake", "model": "model", "ident": "A-ident", "kind": "result",
            "text": "done", "whose": "sub-1", "tokens": {"model": 9}, "spent": {"output": 9},
            "cost": 0.25, "money": "$0.25",
        })
    );
}

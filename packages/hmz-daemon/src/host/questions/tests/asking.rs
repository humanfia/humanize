use serde_json::{Value, json};
use tokio::time::Instant;

use super::{asked, asks, shaped, text};
use crate::host::lines::doubles::{Flows, Held, settles};
use crate::seam::Failure;
use crate::session::lock;

/// REQ-DAEMON-031: a question is put to everybody, waits until it is answered, and is answered
/// once, by whoever is first.
#[tokio::test(start_paused = true)]
async fn a_question_is_put_to_everybody_and_answered_once() {
    let held = Held::new(Flows::default());
    let (alice, bob) = (held.client("alice"), held.client("bob"));
    let run = held.started(&alice).await;
    let answer = asks(&run, text("which?"), None).await;
    let question = asked(&bob).await;
    let said = bob.last("asked");
    let expected = json!({
        "role": "outworlder", "text": "which?", "options": [], "schema": null, "context": [],
        "face": null, "session": "",
    });
    for (name, value) in expected.as_object().unwrap() {
        assert_eq!(&said[name], value, "{name}");
        assert_eq!(&bob.last("pending")["pending"][0][name], value, "{name}");
    }
    let given = |id: &str, text: &str| json!({"question": id, "text": text});
    let unknown = alice.asks("answer", given("q99", "x")).await;
    assert_eq!(
        unknown,
        json!({"ok": false, "why": "no question q99 is waiting"})
    );
    assert_eq!(
        bob.asks("answer", given(&question, "red")).await,
        json!({"ok": true})
    );
    assert_eq!(answer.await.unwrap().unwrap(), json!("red"));
    assert_eq!(alice.last("answered")["by"], "bob");
    assert_eq!(alice.last("pending")["pending"], json!([]));
    let late = alice.asks("answer", given(&question, "blue")).await;
    assert_eq!(late["why"], "already answered by bob");

    // What a shaped one asks for and shows is said with it, and in the status as little as ever.
    let _answer = asks(&run, shaped(), None).await;
    let said = &alice.last("pending")["pending"][0];
    assert_eq!(said["schema"], shaped().schema.unwrap());
    assert_eq!(said["context"], json!(shaped().context));
    assert_eq!(said["session"], "outworlder/1");
    let status = Value::Object(held.host.status());
    let keys: Vec<_> = status["pending"][0].as_object().unwrap().keys().collect();
    assert_eq!(keys, ["question", "role", "text", "mode"]);
}

/// REQ-DAEMON-030: what to say next is answered by the oldest line waiting for whoever asks,
/// and a line said to an agent is its next turn's and no answer.
#[tokio::test(start_paused = true)]
async fn what_to_say_next_is_answered_by_the_oldest_line() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    let seat = run.opens("A").await;
    for (said, to) in [("for A", "A/1"), ("carry on", ""), ("and on", "")] {
        alice.asks("say", json!({"text": said, "to": to})).await;
    }
    let answer = asks(&run, text("what next?"), None).await;
    assert_eq!(answer.await.unwrap().unwrap(), json!("carry on"));
    assert_eq!(alice.last("asked")["mode"], "listen");
    let to = json!({"text": "two", "to": "outworlder:outworlder"});
    let answer = asks(&run, text("and then?"), None).await;
    assert_eq!(answer.await.unwrap().unwrap(), json!("and on"));
    let answer = asks(&run, text("and then?"), None).await;
    assert!(!answer.is_finished());
    alice.asks("say", to).await;
    assert_eq!(answer.await.unwrap().unwrap(), json!("two"));
    assert_eq!(run.begins(&seat).await, ["for A"]);

    // Of an Ai-chan host every line is said to her, whomever it names.
    let held = Held::on("ai:1", Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    run.opens("A").await;
    alice
        .asks("say", json!({"text": "go on", "to": "A/1"}))
        .await;
    let answer = asks(&run, text("what next?"), None).await;
    assert_eq!(answer.await.unwrap().unwrap(), json!("go on"));
}

/// REQ-DAEMON-030, "The turn ends as a line is handed over": a line still being written as its
/// turn ends is ahead of a later one, so what to say next waits for it, and not for ever.
#[tokio::test(start_paused = true)]
async fn what_to_say_next_waits_for_a_line_that_may_come_back() {
    let unsent = || Failure::new("SessionError", "no turn").with("refusal", json!("no-turn"));
    for (slot, to, went, first) in [
        ("", "", Some(Err(unsent())), "one"),
        ("", "", Some(Ok(())), "two"),
        ("", "", None, "two"),
        ("", "A", Some(Err(unsent())), "two"),
        ("ai:1", "A", Some(Err(unsent())), "one"),
    ] {
        let held = Held::on(slot, Flows::default());
        let alice = held.client("alice");
        let run = held.started(&alice).await;
        let seat = run.opens("A").await;
        run.begins(&seat).await;
        for (said, to) in [("one", to), ("two", "")] {
            alice.asks("say", json!({"text": said, "to": to})).await;
        }
        settles().await;
        run.says(&seat, "ends", "").await;
        let ended = Instant::now();
        let answer = asks(&run, text("what next?"), None).await;
        let apart = slot.is_empty() && to == "A";
        assert_eq!(answer.is_finished(), apart, "{slot:?} {to:?} {went:?}");
        let waits = if went.is_none() { 5 } else { 0 };
        if let Some(went) = went {
            let (_, lands) = lock(&seat.landing).pop_front().unwrap();
            lands.send(went).unwrap();
        }
        assert_eq!(
            answer.await.unwrap().unwrap(),
            json!(first),
            "{slot:?} {to:?}"
        );
        assert_eq!(ended.elapsed().as_secs(), waits);
    }
}

/// REQ-DAEMON-030: a question asked while a turn is open is that conversation's: an answer
/// answers it, and a line goes to the turn and does not.
#[tokio::test(start_paused = true)]
async fn a_line_to_a_conversation_working_is_no_answer() {
    let held = Held::new(Flows::default());
    let (alice, bob) = (held.client("alice"), held.client("bob"));
    let run = held.started(&alice).await;
    let seat = run.opens("A").await;
    run.begins(&seat).await;
    let host = held.host.clone();
    let answer = tokio::spawn(async move {
        let colors = ["red", "blue"].map(String::from);
        let shaped = Default::default();
        host.waits(1, "outworlder", "which?", &colors, None, shaped)
            .await
    });
    settles().await;
    let question = asked(&alice).await;
    let said = alice.last("asked");
    assert_eq!(
        (&said["mode"], &said["key"]),
        (&json!("ask"), &json!("A/1"))
    );
    assert_eq!(said["options"], json!(["red", "blue"]));
    alice
        .asks("say", json!({"text": "blue", "to": "A/1"}))
        .await;
    settles().await;
    assert!(!answer.is_finished());

    // Whoever claimed the role and went holds it no longer.
    alice.asks("claim", json!({"role": "outworlder"})).await;
    held.host.detach(&alice.id);
    assert_eq!(bob.last("claims")["claims"], json!({}));
    let given = json!({"question": question, "text": "2"});
    assert_eq!(bob.asks("answer", given).await, json!({"ok": true}));
    assert_eq!(answer.await.unwrap().as_deref(), Some("blue"));
}

/// REQ-DAEMON-031: away is said of one role or of every one a frontend may speak for, and is
/// taken back by none that waits meanwhile.
#[tokio::test(start_paused = true)]
async fn away_is_said_of_every_role_or_of_one() {
    let held = Held::new(Flows::default());
    let (alice, bob) = (held.client("alice"), held.client("bob"));
    let run = held.started(&alice).await;
    let outside = &run.outworlder;
    let ok = json!({"ok": true});
    let afk = |on: Value, role: Option<&str>| {
        let mut said = json!({ "on": on });
        if let Some(role) = role {
            said["role"] = json!(role);
        }
        said
    };
    let refused = alice.asks("afk", afk(json!("yes"), None)).await;
    assert_eq!(refused, json!({"ok": false, "why": "afk is on or off"}));
    assert_eq!(alice.asks("afk", afk(json!(true), None)).await, ok);
    assert!(outside.away_for("anyone"));
    assert_eq!(
        alice.last("away"),
        json!({"type": "away", "all": true, "of": {}})
    );
    assert_eq!(
        alice.asks("afk", afk(json!(false), Some("reviewer"))).await,
        ok
    );
    assert!(!outside.away_for("reviewer") && outside.away_for("anyone"));
    bob.asks("claim", json!({"role": "reviewer"})).await;
    assert_eq!(alice.asks("afk", afk(json!(false), None)).await, ok);
    assert!(!outside.away_for("reviewer") && !outside.away_for("anyone"));
    assert_eq!(bob.asks("afk", afk(json!(true), None)).await, ok);
    assert!(outside.away_for("reviewer"));

    // Gone and back before the run could look, it was away all the same.
    alice.asks("afk", afk(json!(false), None)).await;
    let answer = asks(&run, text("still there?"), None).await;
    alice.asks("afk", afk(json!(true), None)).await;
    alice.asks("afk", afk(json!(false), None)).await;
    assert_eq!(answer.await.unwrap().unwrap_err().kind, "OutworlderAway");
    assert_eq!(alice.last("withdrawn")["why"], "away");
}

/// REQ-DAEMON-031: what a run shows is told whole, while anybody is there to see it.
#[tokio::test(start_paused = true)]
async fn what_a_run_shows_is_told_whole() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    let image = json!({"kind": "image", "mime": "image/png", "data": "A".repeat(300 * 1024)});
    let shows = |context: Vec<Value>| run.outworlder.show(context, "outworlder/1", "outworlder");
    shows(vec![image.clone()]);
    let shown = alice.last("shown");
    assert_eq!(
        (&shown["role"], &shown["session"]),
        (&json!("outworlder"), &json!("outworlder/1"))
    );
    assert_eq!(shown["context"], json!([image]));
    alice.asks("afk", json!({"on": true})).await;
    shows(vec![image]);
    alice.asks("afk", json!({"on": false})).await;
    shows(Vec::new());
    settles().await;
    assert_eq!(alice.of("shown").len(), 2);
    assert_eq!(alice.last("shown")["context"], json!([]));
}

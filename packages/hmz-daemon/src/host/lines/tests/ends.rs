use serde_json::{Value, json};

use super::{landing, said, texts, unsent};
use crate::host::lines::doubles::{Flows, Held, settles};
use crate::seam::Failure;

/// REQ-DAEMON-030: a line says something, to a run that is going, and one that never went is
/// said to have been dropped as the run ends.
#[tokio::test(start_paused = true)]
async fn a_line_that_never_went_is_said_when_the_run_ends() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let no = |why: &str| json!({"ok": false, "why": why});
    let empty = alice.asks("say", json!({"text": ""})).await;
    assert_eq!(empty, no("a line says something"));
    let idle = alice.asks("say", json!({"text": "hi"})).await;
    assert_eq!(idle, no("no flow is running to say it to"));
    let unnamed = json!({"ok": false, "why": "a line id is required", "code": 400});
    assert_eq!(alice.asks("unsay", json!({"id": ""})).await, unnamed);
    let run = held.started(&alice).await;
    said(&alice, "also tests", "A").await;
    run.ends();
    settles().await;
    let dropped = alice.last("dropped");
    assert_eq!(
        (&dropped["run"], &dropped["because"]),
        (&json!(1), &json!("ended"))
    );
    assert_eq!(texts(&dropped["queued"]), ["also tests"]);
}

/// REQ-DAEMON-030: a word still being put into a turn as it ends is settled before the next
/// turn. One that surely never went is the next turn's; one refused after its turn ended may
/// have gone all the same, and is not given again.
#[tokio::test(start_paused = true)]
async fn a_word_put_as_its_turn_ends_is_settled_first() {
    let refused = |kind: &str| Failure::new(kind, "turn is over");
    for (why, next, told) in [
        (unsent(), true, &[][..]),
        (refused("UnsupportedOperation"), true, &["refused"]),
        (refused("SessionError"), false, &["unheld", "refused"]),
    ] {
        let held = Held::new(Flows::default());
        let alice = held.client("alice");
        let run = held.started(&alice).await;
        let seat = run.opens("A").await;
        run.begins(&seat).await;
        said(&alice, "late word", "").await;
        run.says(&seat, "ends", "").await;
        let lands = async {
            settles().await;
            landing(&seat).1.send(Err(why)).unwrap();
        };
        let (words, ()) = tokio::join!(run.begins(&seat), lands);
        settles().await;
        assert_eq!(words, if next { &["late word"][..] } else { &[] });
        let kinds = ["unheld", "refused"].map(|kind| (kind, alice.of(kind).len()));
        let kinds: Vec<&str> = kinds
            .iter()
            .filter(|one| one.1 == 1)
            .map(|one| one.0)
            .collect();
        assert_eq!(kinds, told);
        let waits: &Value = &alice.last("waiting")["queued"];
        assert_eq!(waits, &json!([]));
    }
}

use std::time::Duration;

use serde_json::{Value, json};
use tokio::time::Instant;

use super::{landing, said, texts, unsent};
use crate::host::lines::doubles::{Flows, Held, settles};
use crate::seam::Failure;
use crate::session::lock;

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
    // With no code of its own it is the 409 that `epic.unsay` states, which states no 400.
    let unnamed = alice.asks("unsay", json!({"id": ""})).await;
    assert_eq!(unnamed, no("a line id is required"));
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

/// REQ-DAEMON-030, "The turn ends as a line is handed over": a line in the prompt of a turn that
/// ends, or whose session is closed, before any agent had it is first in the queue again, ahead of
/// those said since; and it is said to be an agent's once one has it.
#[tokio::test(start_paused = true)]
async fn a_line_in_a_prompt_nobody_was_given_waits_for_the_next_turn() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    let (seat, next) = (run.opens("A").await, run.opens("A").await);
    said(&alice, "one", "A").await;
    let waits = |of: &str| texts(&alice.last("waiting")[of]);
    for closes in [false, true] {
        assert_eq!(run.folds(&seat).await, ["one"]);
        said(&alice, "two", "A").await;
        settles().await;
        assert!(lock(&seat.landing).is_empty(), "it goes with no turn yet");
        assert_eq!(
            (waits("queued")[0].as_str(), waits("given")),
            ("two", vec!["one".into()])
        );
        let claimed = json!({"ok": false, "why": "that line has already been claimed by a turn"});
        assert_eq!(alice.asks("unsay", json!({"id": "l1"})).await, claimed);
        if closes {
            run.closes(&seat).await;
        } else {
            run.says(&seat, "ends", "").await;
        }
        settles().await;
        assert_eq!(waits("queued")[..2], ["one", "two"]);
        assert!(waits("given").is_empty());
    }
    assert!(alice.of("said").is_empty());
    assert_eq!(run.folds(&next).await, ["one"]);
    run.gives(&next).await;
    run.gives(&next).await;
    settles().await;
    assert_eq!(landing(&next).0, "two");
    let came = alice.of("said");
    assert_eq!(came.len(), 1);
    assert_eq!(
        (&came[0]["text"], &came[0]["key"]),
        (&json!("one"), &json!("A/2"))
    );
    run.says(&next, "ends", "").await;
    assert_eq!(alice.of("said").len(), 1);
}

/// REQ-DAEMON-030: a line given back so goes into a turn going that may have it.
#[tokio::test(start_paused = true)]
async fn a_line_nobody_was_given_goes_into_a_turn_going() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    let (seat, other) = (run.opens("A").await, run.opens("B").await);
    said(&alice, "one", "").await;
    assert_eq!(run.folds(&seat).await, ["one"]);
    assert!(run.begins(&other).await.is_empty());
    run.says(&seat, "ends", "").await;
    settles().await;
    assert_eq!(landing(&other).0, "one");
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

/// REQ-DAEMON-030, "The turn ends as a line is handed over": the next turn may be another
/// conversation's, and a line said to any that is still being written as its turn ends is
/// ahead of a later one there too.
#[tokio::test(start_paused = true)]
async fn a_word_put_as_its_turn_ends_is_ahead_in_whichever_turn_is_next() {
    for (other, to) in [("A", ""), ("B", ""), ("A", "A")] {
        let held = Held::new(Flows::default());
        let alice = held.client("alice");
        let run = held.started(&alice).await;
        let seat = run.opens("A").await;
        let next = run.opens(other).await;
        run.begins(&seat).await;
        said(&alice, "one", to).await;
        said(&alice, "two", to).await;
        run.says(&seat, "ends", "").await;
        let lands = async {
            settles().await;
            landing(&seat).1.send(Err(unsent())).unwrap();
        };
        let (words, ()) = tokio::join!(run.begins(&next), lands);
        assert_eq!(words, ["one"], "{other} {to:?}");
        settles().await;
        assert_eq!(landing(&next).0, "two", "{other} {to:?}");
    }
}

/// REQ-DAEMON-030: nor is a later line put into a turn that is going meanwhile, and whichever
/// is first once the write has returned is put there then.
#[tokio::test(start_paused = true)]
async fn a_word_put_as_its_turn_ends_is_ahead_in_a_turn_going_meanwhile() {
    for (went, first) in [(Err(unsent()), "one"), (Ok(()), "two")] {
        let held = Held::new(Flows::default());
        let alice = held.client("alice");
        let run = held.started(&alice).await;
        let (seat, other) = (run.opens("A").await, run.opens("B").await);
        run.begins(&seat).await;
        run.begins(&other).await;
        said(&alice, "one", "").await;
        run.says(&seat, "ends", "").await;
        said(&alice, "two", "").await;
        assert!(lock(&other.landing).is_empty());
        said(&alice, "for B/1", "B/1").await;
        assert!(lock(&other.landing).is_empty());
        landing(&seat).1.send(went).unwrap();
        settles().await;
        assert_eq!(landing(&other).0, first);
    }
}

/// REQ-DAEMON-030: a line given back is the turn's that waits to begin for it, and not that of
/// one going meanwhile.
#[tokio::test(start_paused = true)]
async fn a_line_given_back_is_the_turns_that_waits_for_it() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    let (seat, other) = (run.opens("A").await, run.opens("B").await);
    run.begins(&seat).await;
    run.begins(&other).await;
    said(&alice, "one", "").await;
    run.says(&seat, "ends", "").await;
    said(&alice, "two", "").await;
    said(&alice, "for B", "B").await;
    let lands = async {
        settles().await;
        landing(&seat).1.send(Err(unsent())).unwrap();
        settles().await;
        assert!(lock(&other.landing).is_empty() || landing(&other).0 == "for B");
    };
    let (words, ()) = tokio::join!(run.begins(&seat), lands);
    assert_eq!(words, ["one"]);
    settles().await;
    assert_eq!(landing(&seat).0, "two");
}

/// REQ-DAEMON-030: a write that does not return holds nothing back for ever, and a line given
/// back later still is put into the next turn of its agent.
#[tokio::test(start_paused = true)]
async fn a_write_that_does_not_return_holds_later_lines_back_a_while() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    let (seat, next) = (run.opens("A").await, run.opens("B").await);
    run.begins(&seat).await;
    for text in ["one", "two", "three", "four"] {
        said(&alice, text, "").await;
    }
    run.says(&seat, "ends", "").await;
    let ended = Instant::now();
    assert_eq!(run.begins(&next).await, ["two"]);
    assert_eq!(ended.elapsed().as_secs(), 5);
    let again = Instant::now();
    assert_eq!(run.begins(&seat).await, ["four"]);
    assert!(again.elapsed() < Duration::from_secs(1));
    settles().await;
    assert_eq!(landing(&next).0, "three");
    landing(&seat).1.send(Err(unsent())).unwrap();
    settles().await;
    assert_eq!(landing(&seat).0, "one");
}

/// REQ-DAEMON-030: a line that comes back and is still being written as another turn ends holds
/// later ones back as long again.
#[tokio::test(start_paused = true)]
async fn a_word_put_into_a_second_turn_holds_later_lines_back_anew() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    let (seat, other) = (run.opens("A").await, run.opens("B").await);
    let next = run.opens("C").await;
    run.begins(&seat).await;
    run.begins(&other).await;
    said(&alice, "one", "").await;
    said(&alice, "two", "").await;
    run.says(&seat, "ends", "").await;
    landing(&seat).1.send(Err(unsent())).unwrap();
    settles().await;
    tokio::time::sleep(Duration::from_millis(4500)).await;
    run.says(&other, "ends", "").await;
    let ended = Instant::now();
    let lands = async {
        tokio::time::sleep(Duration::from_secs(2)).await;
        let (word, lands) = landing(&other);
        assert_eq!(word, "one");
        lands.send(Err(unsent())).unwrap();
    };
    let (words, ()) = tokio::join!(run.begins(&next), lands);
    assert_eq!(words, ["one"]);
    assert_eq!(ended.elapsed().as_secs(), 2);
}

/// REQ-DAEMON-030: a word still being written into a turn that has ended holds back a later line
/// though the conversation has begun another turn since, and not for longer than any other.
#[tokio::test(start_paused = true)]
async fn a_word_of_a_turn_before_the_one_going_is_waited_for_no_longer() {
    for lands_at in [Some(2), None] {
        let held = Held::new(Flows::default());
        let alice = held.client("alice");
        let run = held.started(&alice).await;
        let seat = run.opens("A").await;
        let (one, two) = (run.opens("B").await, run.opens("B").await);
        run.begins(&seat).await;
        said(&alice, "line 1", "").await;
        run.begins(&one).await;
        said(&alice, "line 2", "").await;
        said(&alice, "line 3", "B").await;
        run.says(&one, "ends", "").await;
        run.says(&seat, "ends", "").await;
        let ended = Instant::now();
        said(&alice, "line 4", "").await;
        landing(&seat).1.send(Err(unsent())).unwrap();
        settles().await;
        // Ahead of the word still being written into its last turn.
        assert_eq!(run.begins(&one).await, ["line 1"]);
        let lands = async {
            if let Some(after) = lands_at {
                tokio::time::sleep(Duration::from_secs(after)).await;
                landing(&one).1.send(Err(unsent())).unwrap();
            }
        };
        let (words, ()) = tokio::join!(run.begins(&two), lands);
        let came = if lands_at.is_some() {
            "line 3"
        } else {
            "line 2"
        };
        assert_eq!(words, [came]);
        assert_eq!(ended.elapsed().as_secs(), lands_at.unwrap_or(5));
    }
}

/// REQ-DAEMON-030: once a write that does not return holds nothing back any more, the next line
/// is the turn's that waited for it, and not that of one going meanwhile.
#[tokio::test(start_paused = true)]
async fn a_line_held_back_a_while_is_the_turns_that_waited_for_it() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    let seat = run.opens("A").await;
    let (other, next) = (run.opens("B").await, run.opens("C").await);
    run.begins(&seat).await;
    run.begins(&other).await;
    said(&alice, "one", "").await;
    said(&alice, "two", "").await;
    run.says(&seat, "ends", "").await;
    let said_meanwhile = async {
        tokio::time::sleep(Duration::from_secs(1)).await;
        said(&alice, "for B/1", "B/1").await;
        said(&alice, "three", "").await;
    };
    let (words, ()) = tokio::join!(run.begins(&next), said_meanwhile);
    assert_eq!(words, ["two"]);
    settles().await;
    assert_eq!(landing(&other).0, "for B/1");
}

/// REQ-DAEMON-030: a turn that no longer waits to begin keeps no line from another.
#[tokio::test(start_paused = true)]
async fn a_turn_given_up_as_it_waits_leaves_its_line() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    let seat = run.opens("A").await;
    let (other, next) = (run.opens("B").await, run.opens("C").await);
    run.begins(&seat).await;
    run.begins(&other).await;
    said(&alice, "one", "").await;
    run.says(&seat, "ends", "").await;
    let waits = tokio::time::timeout(Duration::from_secs(1), run.begins(&next));
    assert!(waits.await.is_err());
    landing(&seat).1.send(Err(unsent())).unwrap();
    settles().await;
    assert_eq!(landing(&other).0, "one");
}

/// REQ-DAEMON-030: a turn that waits for a word of its agent's own keeps no line said since from
/// a turn that may have it now.
#[tokio::test(start_paused = true)]
async fn a_line_said_as_a_turn_waits_goes_at_once_where_nothing_holds_it() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    let (going, seat) = (run.opens("A").await, run.opens("B").await);
    run.begins(&going).await;
    run.begins(&seat).await;
    said(&alice, "for B", "B").await;
    run.says(&seat, "ends", "").await;
    let said_meanwhile = async {
        settles().await;
        said(&alice, "to anybody", "").await;
        settles().await;
        assert_eq!(landing(&going).0, "to anybody");
        landing(&seat).1.send(Err(unsent())).unwrap();
    };
    let (words, ()) = tokio::join!(run.begins(&seat), said_meanwhile);
    assert_eq!(words, ["for B"]);
}

/// REQ-DAEMON-030: a line said as a turn waits is that turn's where what it waits for held it
/// back from the one going too.
#[tokio::test(start_paused = true)]
async fn a_line_held_back_from_both_is_the_turns_that_waited() {
    for lands in [true, false] {
        let held = Held::new(Flows::default());
        let alice = held.client("alice");
        let run = held.started(&alice).await;
        let seat = run.opens("A").await;
        let (other, next) = (run.opens("B").await, run.opens("C").await);
        run.begins(&seat).await;
        run.begins(&other).await;
        said(&alice, "one", "").await;
        run.says(&seat, "ends", "").await;
        let said_meanwhile = async {
            tokio::time::sleep(Duration::from_secs(1)).await;
            said(&alice, "two", "").await;
            if lands {
                landing(&seat).1.send(Ok(())).unwrap();
            }
        };
        let (words, ()) = tokio::join!(run.begins(&next), said_meanwhile);
        assert_eq!(words, ["two"], "lands: {lands}");
        settles().await;
        assert!(lock(&other.landing).is_empty());
    }
}

/// REQ-DAEMON-030: nor does it keep one said before, where another turn's agent is ready for it.
#[tokio::test(start_paused = true)]
async fn a_line_said_before_a_turn_waits_goes_as_soon_as_a_turn_may_have_it() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    let (going, seat) = (run.opens("A").await, run.opens("B").await);
    run.begins(&going).await;
    run.begins(&seat).await;
    said(&alice, "for A", "A").await;
    landing(&going).1.send(Ok(())).unwrap();
    said(&alice, "for B", "B").await;
    said(&alice, "to anybody", "").await;
    run.says(&seat, "ends", "").await;
    let taken_meanwhile = async {
        settles().await;
        assert!(lock(&going.landing).is_empty());
        run.says(&going, "took", "for A").await;
        settles().await;
        assert_eq!(landing(&going).0, "to anybody");
        landing(&seat).1.send(Err(unsent())).unwrap();
    };
    let (words, ()) = tokio::join!(run.begins(&seat), taken_meanwhile);
    assert_eq!(words, ["for B"]);
}

/// REQ-DAEMON-030: a word that comes to hold a turn back as that waits already is waited for as
/// what it waited for first: given back, it is that turn's.
#[tokio::test(start_paused = true)]
async fn a_word_held_as_a_turn_waits_is_waited_for_too() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    let (first, seat) = (run.opens("A").await, run.opens("B").await);
    let going = run.opens("C").await;
    for one in [&first, &seat, &going] {
        run.begins(one).await;
    }
    said(&alice, "to anybody", "").await;
    said(&alice, "for B", "B").await;
    run.says(&seat, "ends", "").await;
    let ends_meanwhile = async {
        settles().await;
        run.says(&first, "ends", "").await;
        landing(&first).1.send(Err(unsent())).unwrap();
        settles().await;
        assert!(lock(&going.landing).is_empty());
    };
    let (words, ()) = tokio::join!(run.begins(&seat), ends_meanwhile);
    assert_eq!(words, ["to anybody"]);
}

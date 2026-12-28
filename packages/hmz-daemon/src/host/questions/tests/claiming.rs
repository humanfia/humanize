//! Who a role is, and how long a question of it waits.

use std::time::Duration;

use serde_json::json;

use super::{asks, text};
use crate::host::FOLD;
use crate::host::lines::doubles::{Flows, Held, settles};

/// REQ-DAEMON-031, "A role somebody else has claimed": a claim goes over only where `take` says so,
/// of which everybody is told, and no role is neither claimed nor released.
#[tokio::test(start_paused = true)]
async fn a_role_is_taken_over_only_where_that_is_said() {
    let held = Held::new(Flows::default());
    let (alice, bob) = (held.client("alice"), held.client("bob"));
    let (ok, no) = (
        json!({"ok": true}),
        |why: &str| json!({"ok": false, "why": why}),
    );
    let role = json!({"role": "outworlder"});
    assert_eq!(alice.asks("claim", role.clone()).await, ok);
    for take in [json!(null), json!(false), json!("yes")] {
        let mut asked = role.clone();
        asked["take"] = take;
        let refused = bob.asks("claim", asked).await;
        assert_eq!(refused, no("outworlder is alice's"));
    }
    assert_eq!(
        bob.last("claims")["claims"],
        json!({"outworlder": alice.id})
    );
    let takes = json!({"role": "outworlder", "take": true});
    assert_eq!(bob.asks("claim", takes).await, ok);
    for one in [&alice, &bob] {
        assert_eq!(one.last("claims")["claims"], json!({"outworlder": bob.id}));
    }
    let refused = alice.asks("release", role.clone()).await;
    assert_eq!(refused, no("outworlder is not yours to release"));
    for none in [
        json!({}),
        json!({"role": ""}),
        json!({"role": "", "take": true}),
    ] {
        let refused = alice.asks("claim", none.clone()).await;
        assert_eq!(refused, no("a role to claim is named"));
        let refused = bob.asks("release", none).await;
        assert_eq!(refused, no("that is not yours to release"));
    }
    assert_eq!(bob.last("claims")["claims"], json!({"outworlder": bob.id}));
    assert_eq!(bob.asks("release", role).await, ok);
    assert_eq!(alice.last("claims")["claims"], json!({}));
}

/// REQ-DAEMON-031: a question still waiting as its run ends by itself is withdrawn, and waits no
/// longer.
#[tokio::test(start_paused = true)]
async fn a_question_is_withdrawn_as_its_run_ends_by_itself() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    let answer = asks(&run, text("which?"), None).await;
    let question = alice.last("asked")["question"].clone();
    run.ends();
    settles().await;
    let withdrawn = alice.of("withdrawn");
    assert_eq!(withdrawn.len(), 1);
    assert_eq!(
        (&withdrawn[0]["question"], &withdrawn[0]["why"]),
        (&question, &json!("over"))
    );
    assert_eq!(alice.last("ended")["how"], "done");
    assert_eq!(alice.last("pending")["pending"], json!([]));
    assert_eq!(held.host.status()["pending"], json!([]));
    assert_eq!(answer.await.unwrap().unwrap_err().kind, "OutworlderAway");
}

/// REQ-DAEMON-031: a text sent as a value is itself, and never the number of an option.
#[tokio::test(start_paused = true)]
async fn a_text_sent_as_a_value_numbers_no_option() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    held.started(&alice).await;
    for (given, answered) in [("value", "2"), ("text", "blue")] {
        let host = held.host.clone();
        let answer = tokio::spawn(async move {
            let colors = ["red", "blue"].map(String::from);
            let shaped = Default::default();
            host.waits(1, "outworlder", "which?", &colors, None, shaped)
                .await
        });
        settles().await;
        let mut said = json!({"question": alice.last("asked")["question"]});
        said[given] = json!("2");
        assert_eq!(alice.asks("answer", said).await, json!({"ok": true}));
        assert_eq!(answer.await.unwrap().as_deref(), Some(answered));
    }
}

/// REQ-DAEMON-032: a flow that waits on the host of a workspace for what to do next is not ended
/// for want of anybody attached.
#[tokio::test(start_paused = true)]
async fn a_flow_that_listens_never_folds() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    let answer = asks(&run, text("what next?"), None).await;
    held.host.detach(&alice.id);
    tokio::time::sleep(FOLD * 3 + Duration::from_secs(1)).await;
    assert!(!answer.is_finished());
    assert_eq!(held.host.status()["state"], "running");
    let bob = held.client("bob");
    bob.asks("say", json!({"text": "go on"})).await;
    assert_eq!(answer.await.unwrap().unwrap(), json!("go on"));
}

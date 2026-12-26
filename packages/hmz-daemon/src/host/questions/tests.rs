use std::sync::{Arc, Mutex};

use async_trait::async_trait;
use futures_util::FutureExt;
use proptest::prelude::*;
use serde_json::{Value, json};

use super::Outside;
use crate::host::lines::doubles::{Client, Flow, Flows, Held, paused, settles};
use crate::seam::Failure;
use crate::seam::run::{Ask, Checks, Face, Outworlder};
use crate::session::lock;

mod asking;
mod claiming;
mod secret;

type Asked = tokio::task::JoinHandle<Result<Value, Failure>>;

/// Puts a question as the engine does, and waits until it is asked.
async fn asks(run: &Arc<Flow>, ask: Ask, checks: Option<Arc<dyn Checks>>) -> Asked {
    let outside = run.outworlder.clone();
    let asked = tokio::spawn(async move {
        match checks {
            Some(checks) => outside.checked(ask, "outworlder", checks).await,
            None => outside.run(ask, "outworlder").await,
        }
    });
    settles().await;
    asked
}

fn verdict() -> Value {
    json!({
        "type": "object",
        "properties": {
            "verdict": {"enum": ["approve", "reject"]},
            "notes": {"type": "string", "default": ""},
            "token": {"type": "string", "hmz:widget": "secret"},
        },
        "required": ["verdict"],
    })
}

fn shaped() -> Ask {
    Ask {
        prompt: "review this".into(),
        schema: Some(verdict()),
        context: vec![json!({"kind": "diff", "patch": "-x\n+y\n"})],
        session: "outworlder/1".into(),
        ..Ask::default()
    }
}

fn text(prompt: &str) -> Ask {
    Ask {
        prompt: prompt.into(),
        ..Ask::default()
    }
}

/// Refuses what the test says it does, and remembers what it was shown.
#[derive(Default)]
struct Checking {
    refuses: Option<Value>,
    fails: Option<&'static str>,
    /// Whether the call it is asked in has ended.
    over: bool,
    shown: Mutex<Vec<Value>>,
    /// Held while the check is not to answer yet.
    slow: tokio::sync::Mutex<()>,
}

#[async_trait]
impl Checks for Checking {
    async fn check(&self, value: &Value) -> Result<Vec<Value>, Failure> {
        lock(&self.shown).push(value.clone());
        let _slow = self.slow.lock().await;
        if self.over {
            return Err(Failure::new("FlowCancelled", "f:main has ended"));
        }
        if let Some(why) = self.fails {
            return Err(Failure::new("InternalError", why));
        }
        let wrong = json!({"path": ["n"], "message": "it is not positive"});
        let refused = self.refuses.as_ref() == Some(value);
        Ok(if refused { vec![wrong] } else { Vec::new() })
    }
}

async fn asked(client: &Client) -> String {
    client.last("asked")["question"]
        .as_str()
        .unwrap()
        .to_owned()
}

/// REQ-DAEMON-031, "An answer that does not fit": every way is said, and the question stays.
#[tokio::test(start_paused = true)]
async fn an_answer_that_does_not_fit_is_refused_with_every_way_it_does_not() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    let answer = asks(&run, shaped(), None).await;
    let question = asked(&alice).await;
    let said = alice.last("asked");
    assert_eq!(
        (&said["mode"], &said["options"]),
        (&json!("ask"), &json!([]))
    );
    assert_eq!(said["schema"], verdict());

    let given = json!({"question": question, "value": {"verdict": "meh", "notes": 3}});
    let refused = alice.asks("answer", given).await;
    assert_eq!(
        (&refused["ok"], &refused["code"]),
        (&json!(false), &json!(400))
    );
    let errors = refused["data"]["errors"].as_array().unwrap();
    let paths: Vec<_> = errors.iter().map(|one| one["path"].clone()).collect();
    assert_eq!(paths, [json!(["verdict"]), json!(["notes"])]);
    let first = errors[0]["message"].as_str().unwrap();
    assert_eq!(refused["why"], format!("the answer does not fit: {first}"));

    let refused = alice.asks("answer", json!({"question": question, "text": "{not"}));
    assert_eq!(
        refused.await,
        json!({
            "ok": false, "why": "the answer does not fit: the answer is not JSON", "code": 400,
            "data": {"errors": [{"path": [], "message": "the answer is not JSON"}]},
        })
    );
    assert!(!answer.is_finished());
    assert!(alice.of("answered").is_empty());

    // REQ-DAEMON-031, "A secret field": the flow gets the value, and nobody else does.
    let value = json!({"verdict": "approve", "token": "s3cret"});
    let given = json!({"question": question, "value": value});
    assert_eq!(alice.asks("answer", given).await, json!({"ok": true}));
    assert_eq!(answer.await.unwrap().unwrap(), value);
    let answered = alice.last("answered")["text"].as_str().unwrap().to_owned();
    let answered: Value = serde_json::from_str(&answered).unwrap();
    assert_eq!(answered, json!({"verdict": "approve", "token": "***"}));
    assert!(!format!("{:?}", lock(&alice.heard)).contains("s3cret"));
}

/// REQ-FLOW-028, "Answer that does not fit": the flow's own model decides, not the schema alone.
#[tokio::test(start_paused = true)]
async fn an_answer_is_taken_once_the_flow_finds_nothing_wrong_with_it() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    let schema = json!({"type": "object", "properties": {"n": {"type": "integer"}}});
    let ask = Ask {
        schema: Some(schema),
        ..text("how many?")
    };
    let checks = Arc::new(Checking {
        refuses: Some(json!({"n": -1})),
        ..Checking::default()
    });
    let answer = asks(&run, ask, Some(checks.clone())).await;
    let question = asked(&alice).await;

    let refused = alice.asks("answer", json!({"question": question, "value": {"n": -1}}));
    assert_eq!(
        refused.await,
        json!({
            "ok": false, "why": "the answer does not fit: it is not positive", "code": 400,
            "data": {"errors": [{"path": ["n"], "message": "it is not positive"}]},
        })
    );
    assert!(!answer.is_finished());
    // What the schema alone would refuse is the model's to take.
    let given = json!({"question": question, "text": "{\"n\": \"2\"}"});
    assert_eq!(alice.asks("answer", given).await, json!({"ok": true}));
    assert_eq!(answer.await.unwrap().unwrap(), json!({"n": "2"}));
    assert_eq!(*lock(&checks.shown), [json!({"n": -1}), json!({"n": "2"})]);
}

/// REQ-FLOW-028: a check that fails takes nothing.
#[tokio::test(start_paused = true)]
async fn a_check_that_fails_refuses_what_it_could_not_read() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    let checks = Arc::new(Checking {
        fails: Some("cannot read 3"),
        ..Checking::default()
    });
    let answer = asks(&run, shaped(), Some(checks)).await;
    let question = asked(&alice).await;
    let refused = alice
        .asks("answer", json!({"question": question, "value": 3}))
        .await;
    assert_eq!(refused["why"], "the answer does not fit: cannot read 3");
    assert_eq!(refused["data"]["errors"][0]["path"], json!([]));
    assert!(!answer.is_finished());
}

/// REQ-DAEMON-031: an answer that comes as the call that asked ends is too late, rather than one
/// that does not fit.
#[tokio::test(start_paused = true)]
async fn an_answer_is_too_late_once_the_call_that_asked_has_ended() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    let checks = Arc::new(Checking {
        over: true,
        ..Checking::default()
    });
    let _answer = asks(&run, shaped(), Some(checks)).await;
    let question = asked(&alice).await;
    let given = json!({"question": question, "value": {"verdict": "approve"}});
    let refused = alice.asks("answer", given).await;
    let why = format!("no question {question} is waiting");
    assert_eq!(refused, json!({"ok": false, "why": why}));
}

/// REQ-DAEMON-031: of two answers checked at once the first to fit wins, and the question may be
/// withdrawn while one is checked.
#[tokio::test(start_paused = true)]
async fn an_answer_is_too_late_once_another_was_taken_while_it_was_checked() {
    let held = Held::new(Flows::default());
    let (alice, bob) = (held.client("alice"), held.client("bob"));
    let run = held.started(&alice).await;
    let checks = Arc::new(Checking::default());
    let answer = asks(&run, shaped(), Some(checks.clone())).await;
    let question = asked(&alice).await;
    let slow = checks.slow.lock().await;
    let given = json!({"question": question, "value": {"verdict": "approve"}});
    let (first, second, ()) = tokio::join!(
        alice.asks("answer", given.clone()),
        bob.asks("answer", given.clone()),
        async {
            settles().await;
            drop(slow);
        }
    );
    assert_eq!(first, json!({"ok": true}));
    assert_eq!(second["why"], "already answered by alice");
    answer.await.unwrap().unwrap();

    let answer = asks(&run, shaped(), Some(checks.clone())).await;
    let question = asked(&alice).await;
    let slow = checks.slow.lock().await;
    let given = json!({"question": question, "value": {"verdict": "approve"}});
    // A flow still at it holds up nobody whose question is no more.
    let (late, _) = tokio::join!(alice.asks("answer", given.clone()), async {
        settles().await;
        bob.asks("afk", json!({"on": true})).await
    });
    assert_eq!(late["why"], format!("no question {question} is waiting"));
    assert_eq!(answer.await.unwrap().unwrap_err().kind, "OutworlderAway");

    bob.asks("afk", json!({"on": false})).await;
    let answer = asks(&run, shaped(), Some(checks.clone())).await;
    let given = json!({"question": asked(&alice).await, "value": {"verdict": "approve"}});
    let refused = alice.asks("answer", given.clone()).await;
    let why = "the answer does not fit: the flow did not say in time whether it does";
    assert_eq!(refused["why"], why);
    drop(slow);
    assert_eq!(alice.asks("answer", given).await, json!({"ok": true}));
    answer.await.unwrap().unwrap();
}

/// REQ-DAEMON-031: an answer is text or a value, and a question of text takes text.
#[tokio::test(start_paused = true)]
async fn an_answer_is_text_or_a_value() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    let answer = asks(&run, text("which?"), None).await;
    let question = asked(&alice).await;
    let given = |more: Value| {
        let mut said = json!({ "question": question });
        said.as_object_mut()
            .unwrap()
            .extend(more.as_object().unwrap().clone());
        said
    };
    let nothing = "an answer says something";
    for (said, why) in [
        (
            json!({"text": "1", "value": "red"}),
            "an answer is text or a value, not both",
        ),
        (
            json!({"value": 2}),
            "the answer does not fit: text is expected",
        ),
        (
            json!({"value": {}}),
            "the answer does not fit: text is expected",
        ),
        (json!({"value": ""}), nothing),
        (json!({"value": null}), nothing),
        (json!({"text": "", "value": null}), nothing),
        (json!({}), nothing),
    ] {
        let refused = alice.asks("answer", given(said.clone())).await;
        assert_eq!(refused["why"], why, "{said}");
        // What does not fit says where, as an answer to a shaped question does.
        if why.starts_with("the answer") {
            assert_eq!(refused["code"], 400, "{said}");
            let errors = json!([{"path": [], "message": "text is expected"}]);
            assert_eq!(refused["data"], json!({ "errors": errors }), "{said}");
        }
    }
    let said = given(json!({"text": "red", "value": null}));
    assert_eq!(alice.asks("answer", said).await, json!({"ok": true}));
    assert_eq!(answer.await.unwrap().unwrap(), json!("red"));
}

/// REQ-DAEMON-031, "A role somebody else has claimed", and "The person is away".
#[tokio::test(start_paused = true)]
async fn a_role_claimed_is_answered_by_its_claimant_and_nobody_answers_one_away() {
    let held = Held::new(Flows::default());
    let (alice, bob) = (held.client("alice"), held.client("bob"));
    let run = held.started(&alice).await;
    let answer = asks(&run, text("which?"), None).await;
    let question = asked(&alice).await;
    alice.asks("claim", json!({"role": "outworlder"})).await;
    let given = json!({"question": question, "text": "red"});
    let refused = bob.asks("answer", given.clone()).await;
    assert_eq!(
        refused,
        json!({"ok": false, "why": "outworlder is alice's"})
    );
    let refused = bob
        .asks("afk", json!({"on": true, "role": "outworlder"}))
        .await;
    assert_eq!(refused["why"], "outworlder is alice's");
    alice
        .asks("afk", json!({"on": true, "role": "outworlder"}))
        .await;
    assert_eq!(alice.last("withdrawn")["why"], "away");
    assert_eq!(answer.await.unwrap().unwrap_err().kind, "OutworlderAway");
    let refused = alice.asks("answer", given).await;
    assert_eq!(refused["why"], format!("no question {question} is waiting"));
    // Nobody there, it is not even asked.
    let answer = asks(&run, text("and now?"), None).await;
    assert!(answer.await.unwrap().is_err());
    assert_eq!(alice.of("asked").len(), 1);
}

/// REQ-DAEMON-030: lines that waited for a role are each taken by a question of it, once a
/// claim that kept them from it is given up.
#[tokio::test(start_paused = true)]
async fn every_question_a_claim_kept_a_line_from_is_answered_once_it_is_released() {
    let held = Held::new(Flows::default());
    let (alice, bob) = (held.client("alice"), held.client("bob"));
    let run = held.started(&alice).await;
    for role in ["outworlder", "critic"] {
        bob.asks("claim", json!({ "role": role })).await;
    }
    alice.asks("say", json!({"text": "one"})).await;
    alice.asks("say", json!({"text": "two"})).await;
    let mut answers = Vec::new();
    for role in ["outworlder", "critic"] {
        let outside = run.outworlder.clone();
        let ask = text("what next?");
        answers.push(tokio::spawn(async move { outside.run(ask, role).await }));
        settles().await;
    }
    assert!(alice.of("answered").is_empty());
    held.host.detach(&bob.id);
    settles().await;
    let mut heard = Vec::new();
    for one in answers {
        heard.push(one.await.unwrap().unwrap());
    }
    assert_eq!(heard, [json!("one"), json!("two")]);
    assert_eq!(alice.last("waiting")["queued"], json!([]));
}

/// The contract's `epic.face`: a face is read by its hash, and the question names it.
#[tokio::test(start_paused = true)]
async fn a_face_is_named_by_its_question_and_read_by_its_hash() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    let face = Face {
        html: "<p>pick</p>".into(),
        title: "Pick".into(),
        hash: "ab".repeat(32),
    };
    run.outworlder.mount(face.clone());
    let ask = Ask {
        face: face.hash.clone(),
        ..shaped()
    };
    let _answer = asks(&run, ask, None).await;
    let named = json!({"hash": face.hash, "title": "Pick"});
    assert_eq!(alice.last("asked")["face"], named);
    let read = alice.asks("face", json!({"hash": face.hash})).await;
    assert_eq!(
        read,
        json!({"ok": true, "html": "<p>pick</p>", "title": "Pick"})
    );
    let other = "cd".repeat(32);
    let read = alice.asks("face", json!({ "hash": other })).await;
    let why = format!("no face {other}");
    assert_eq!(read, json!({"ok": false, "why": why, "code": 404}));
}

/// REQ-FLOW-017: a run is told to stop before what it asks is let go of, which it would else hear
/// of as nobody being there, and fail by it.
#[tokio::test(start_paused = true)]
async fn a_run_is_told_to_stop_before_its_question_is_let_go_of() {
    for how in ["stop", "force", "close"] {
        let held = Held::new(Flows::default());
        let alice = held.client("alice");
        let run = held.started(&alice).await;
        let outside = run.outworlder.clone();
        let mut asked = Box::pin(async move { outside.run(text("which?"), "outworlder").await });
        assert!(asked.as_mut().now_or_never().is_none());
        let waits = Arc::new(Mutex::new(None));
        let seen = waits.clone();
        *lock(&run.at_stop) = Some(Box::new(move || {
            let waited = asked.as_mut().now_or_never().is_none();
            lock(&seen).get_or_insert(waited);
        }));
        if how == "close" {
            held.host.close().await;
        } else {
            alice.asks(how, json!({})).await;
        }
        assert_eq!(*lock(&waits), Some(true), "{how}");
    }
}

/// A question goes with the run that asked it, which an answer then cannot reach.
#[tokio::test(start_paused = true)]
async fn a_question_is_withdrawn_as_its_run_stops() {
    let held = Held::new(Flows::default());
    let alice = held.client("alice");
    let run = held.started(&alice).await;
    let answer = asks(&run, text("which?"), None).await;
    alice.asks("stop", json!({})).await;
    assert_eq!(alice.last("withdrawn")["why"], "over");
    assert!(answer.await.unwrap().is_err());
    assert_eq!(alice.last("pending")["pending"], json!([]));
    let outside = Outside {
        host: Arc::downgrade(&held.host),
        run: 1,
    };
    assert!(outside.run(text("still?"), "outworlder").await.is_err());
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(128))]

    /// REQ-DAEMON-031: whoever answers whatever in whichever order, the first answer that fits
    /// is the flow's, and every later one is refused as answered by whoever gave it.
    #[test]
    fn the_first_answer_that_fits_is_the_only_one_taken(
        given in prop::collection::vec((0..3usize, prop::bool::ANY), 1..12),
    ) {
        paused(async {
            let held = Held::new(Flows::default());
            let clients = ["alice", "bob", "carol"].map(|name| held.client(name));
            let run = held.started(&clients[0]).await;
            let answer = asks(&run, shaped(), None).await;
            let question = asked(&clients[0]).await;
            let mut won: Option<(usize, Value)> = None;
            for (at, (who, fits)) in given.into_iter().enumerate() {
                let value = match fits {
                    true => json!({"verdict": "approve", "notes": format!("{at}")}),
                    false => json!({"notes": format!("{at}")}),
                };
                let said = json!({"question": question, "value": value});
                let said = clients[who].asks("answer", said).await;
                match (&won, fits) {
                    (Some((by, _)), _) => {
                        let by = ["alice", "bob", "carol"][*by];
                        prop_assert_eq!(&said["why"], &format!("already answered by {by}"));
                        prop_assert!(said.get("code").is_none());
                    }
                    (None, true) => {
                        prop_assert_eq!(said, json!({"ok": true}));
                        won = Some((who, value));
                    }
                    (None, false) => prop_assert_eq!(&said["code"], &json!(400)),
                }
            }
            prop_assert_eq!(clients[1].of("answered").len(), usize::from(won.is_some()));
            if let Some((_, value)) = won {
                prop_assert_eq!(answer.await.unwrap().unwrap(), value);
            }
            Ok(())
        })?;
    }
}

//! What a run keeps where the records of this machine are: what it was admitted with, and what
//! whoever picks it up reads of it.

use std::path::{Path, PathBuf};
use std::sync::Arc;

use crate::wire::flow::ErrorKind;
use crate::wire::harness::Strictness;
use proptest::prelude::*;
use serde_json::{Value, json};

use super::bench::{Bench, Said, Wire, agent, env, spec};
use super::resume::changes;
use crate::epic::{HEADER, Making, PICKING, events, journal, picks_up, replayable};
use crate::flow::journal::{Journal, Past, RESUME};
use crate::flow::scan;
use crate::seam::Failure;
use crate::seam::fake::{FakeAgent, Takes};
use crate::seam::money::{Budget, Cap, Counting, Limit, Usage};
use crate::seam::run::Outcome;
use crate::session::lock;

/// An epic whose record is made as the daemon makes them, and where it is.
async fn ran<Fut>(
    bench: &Bench,
    flow: impl FnOnce(Wire) -> Fut,
) -> (Result<Outcome, Failure>, PathBuf)
where
    Fut: Future<Output = Said>,
{
    let running = bench.loads().await.unwrap();
    let ran = bench.drives(running.clone(), Wire::default(), flow).await;
    (ran, running.at().unwrap_or_default())
}

pub fn said(at: &Path, event: &str) -> Value {
    let all = events(&journal(at));
    let found = all.into_iter().rfind(|one| one["event"] == *event);
    Value::Object(found.expect("it is said"))
}

fn nested(deep: usize) -> String {
    "[".repeat(deep) + &"]".repeat(deep)
}

/// REQ-FLOW-022, REQ-FLOW-023, REQ-FLOW-032: what a run saved is what the next one, held to every
/// check there is of a pick-up, goes on from; and one alone does.
#[tokio::test(flavor = "multi_thread")]
async fn a_run_is_picked_up_from_the_records_of_this_machine() {
    let mut bench = Bench::with(
        json!({
            "resumable": true,
            "agents": [agent("worker", json!(null))],
            "envs": [env("one", &["TemporaryClonedDirEnvMixin"], json!({}))],
        }),
        FakeAgent::new("Fake1", [Takes::Answers("ok".into(), Usage::default())]),
    );
    bench.records = Some(Arc::new(Making(bench.places())));
    let top = bench.launch.spec.clone();
    let part = |parent: &Value| {
        let part = spec(json!({"ref": "local/part:SUB", "name": "part", "resumable": true}));
        json!({
            "parent": parent["call"], "flow": part, "task": "part", "digest": "d",
            "agents": {}, "envs": {}, "pools": {}, "default_env": parent["default_env"]["env"],
        })
    };
    let set = async |wire: &Wire, of: &Value, value: &str| {
        let set = json!({"call": of["call"], "key": "n", "value": value});
        wire.call("state.set", set).await
    };
    let (ended, first) = ran(&bench, |wire: Wire| async move {
        let call = wire.begins(&top).await?;
        let place = &call["envs"]["one"]["env"];
        let clone = json!({"env": place, "how": {"kind": "temp_clone", "id": "copy"}});
        wire.call("env.derive", clone).await?;
        let worker = &call["agents"]["worker"]["agent"];
        let session = wire.opens(worker).await?;
        wire.turns(&call, (worker, &session), json!(null)).await?;
        let sub = wire.call("call.begin", part(&call)).await?;
        set(&wire, &sub, &nested(255)).await?;
        // Kept, it could not be read again, nor anything beside it.
        let why = set(&wire, &sub, &nested(256)).await.unwrap_err();
        assert_eq!(why.kind(), "FlowRuntimeError");
        assert_eq!(
            why.message,
            "local/part:SUB: the value of \"n\" is nested deeper than 255"
        );
        wire.ends(&sub, true).await?;
        set(&wire, &call, "NaN").await?;
        Err(ErrorKind::Raised.fault("it broke"))
    })
    .await;
    assert_eq!(ended.unwrap_err().kind, "Raised");
    let how = said(&first, "ended");
    // What is no exception of `hmz.flows` has no class to say.
    assert_eq!((&how["how"], how.get("error")), (&json!("failed"), None));
    assert!(picks_up(&bench.places(), &first));

    bench.launch.resume = Some(first.clone());
    let top = bench.launch.spec.clone();
    let (ended, next) = ran(&bench, |wire: Wire| async move {
        let call = wire.begins(&top).await?;
        assert_eq!(call["state"], json!({"n": "NaN"}));
        let sub = wire.call("call.begin", part(&call)).await?;
        assert_eq!(sub["state"], json!({"n": nested(255)}));
        Err(ErrorKind::CostExceeded.fault("it is spent"))
    })
    .await;
    assert_eq!(ended.unwrap_err().kind, "CostExceeded");
    let how = said(&next, "ended");
    assert_eq!(
        (&how["how"], &how["error"]),
        (&json!("stopped"), &json!("CostExceeded"))
    );
    assert_eq!(
        said(&next, "began")["picked_up"],
        json!(first.file_name().unwrap().to_str())
    );
    assert!(picks_up(&bench.places(), &next));

    // Nor is an epic made where those beside the one to pick up cannot be held still.
    bench.launch.resume = Some(next.clone());
    let held_by = next.parent().unwrap().join(PICKING);
    std::fs::remove_file(&held_by).unwrap();
    std::fs::create_dir(&held_by).unwrap();
    let (unheld, none) = ran(&bench, |_| async { panic!("never run") }).await;
    let (why, name) = (unheld.unwrap_err(), next.file_name().unwrap());
    let says = format!("{} cannot be resumed: ", name.display());
    assert!(why.message.starts_with(&says), "{why}");
    assert_eq!((why.code, none), (Some(409), PathBuf::new()));
    std::fs::remove_dir(&held_by).unwrap();
    bench.launch.resume = Some(first.clone());

    let (again, none) = ran(&bench, |_| async { panic!("never run") }).await;
    assert_eq!(again.unwrap_err().code, Some(409));
    assert_eq!(none, PathBuf::new());

    // One refused before its flow was called holds all that it was to go on from, and so does one
    // that was to pick that up.
    let serves = std::mem::take(&mut *lock(&bench.envs.capabilities));
    let mut last = next;
    for _ in 0..2 {
        bench.launch.resume = Some(last.clone());
        let (refused, held) = ran(&bench, |_| async { panic!("never run") }).await;
        assert_eq!(refused.unwrap_err().kind, "CapabilityMissing");
        let how = said(&held, "ended");
        assert_eq!(
            (&how["how"], &how["error"]),
            (&json!("failed"), &json!("CapabilityMissing"))
        );
        assert!(!picks_up(&bench.places(), &last) && picks_up(&bench.places(), &held));
        last = held;
    }
    *lock(&bench.envs.capabilities) = serves;
    bench.launch.resume = Some(last);
    let top = bench.launch.spec.clone();
    let (ended, _) = ran(&bench, |wire: Wire| async move {
        Ok(json!({"value": wire.begins(&top).await?["state"]}))
    })
    .await;
    assert_eq!(ended.unwrap(), Outcome::Done(json!({"n": "NaN"})));
}

/// REQ-DAEMON-014: the record of an epic says what it was asked for, and the run what is left.
#[tokio::test(flavor = "multi_thread")]
async fn a_record_says_what_the_epic_was_admitted_with() {
    let flow = json!({"agents": [agent("worker", json!(null))]});
    let mut bench = Bench::with(flow, FakeAgent::new("Fake1", []));
    bench.records = Some(Arc::new(Making(bench.places())));
    let of = |most: f64| Budget {
        duration: Some(Limit {
            most,
            graceful: true,
        }),
        ..Budget::default()
    };
    bench.launch.budget = of(60.0);
    let admitted = &mut bench.launch.admitted;
    admitted.cap = Cap::new(of(90.0), Strictness::Off);
    admitted.budgets = [of(90.0).to_json(), of(60.0).to_json()];
    admitted.ai = true;
    admitted.concrete = vec![("worker".into(), vec!["codex@work/m:high".into()])];
    let spec = bench.launch.spec.clone();
    let running = bench.loads().await.unwrap();
    assert_eq!(running.budget(), Some(of(60.0).to_json()));
    let flow = |wire: Wire| async move {
        let status = wire.begins(&spec).await?;
        wire.ends(&status, true).await?;
        Ok(json!({"value": null}))
    };
    let ran = bench.drives(running.clone(), Wire::default(), flow).await;
    ran.unwrap();
    let began = said(&running.at().unwrap(), "began");
    assert_eq!(began["budget"]["duration"], 90.0);
    assert_eq!(began["ai"], true);
    assert_eq!(
        began["agents"],
        json!([{
            "agent": "worker", "name": "Fake1", "backend": "codex", "model": "m",
            "effort": "high", "provider": "work",
        }])
    );
}

/// A cost that is accounted holds a strict cap where the machine lets it, and no other.
#[tokio::test(flavor = "multi_thread")]
async fn a_strict_cap_is_held_by_an_accounted_cost_where_that_is_enough() {
    let spent = Usage {
        cost: 0.5,
        output_tokens: 1,
        counting: Counting::Accounted,
        ..Usage::default()
    };
    for accounted in [true, false] {
        let flow = json!({"agents": [agent("worker", json!(null))]});
        let takes = [Takes::Answers("ok".into(), spent)];
        let mut bench = Bench::with(flow, FakeAgent::new("Fake1", takes));
        bench.launch.strictly_capped = true;
        bench.launch.budget.cost = Some(Limit {
            most: 2.5,
            graceful: true,
        });
        let level = if accounted {
            Strictness::Accounted
        } else {
            Strictness::Exact
        };
        bench.launch.admitted.cap.level = level;
        let spec = bench.launch.spec.clone();
        let ran = bench.runs(|wire: Wire| async move {
            let call = wire.begins(&spec).await?;
            let worker = &call["agents"]["worker"]["agent"];
            let session = wire.opens(worker).await?;
            let turn = wire.turns(&call, (worker, &session), json!(null)).await;
            assert_eq!(turn.is_ok(), accounted, "{turn:?}");
            Ok(json!({"value": null}))
        });
        let ran = ran.await;
        assert_eq!(ran.is_ok(), accounted, "{ran:?}");
        assert_eq!(lock(&bench.driven)[0].strictness, Some(level));
    }
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(192))]

    /// INV-FLOW-007 pbt: a journal is read alike by the engine and by whatever asks whether it
    /// can be picked up, but for a value nested deeper than a call may keep.
    #[test]
    fn a_journal_is_read_alike_by_all_who_read_it(
        all in changes(),
    ) {
        let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
        runtime.block_on(async {
            let at = tempfile::tempdir().unwrap();
            let journal = Journal::open(at.path(), None).unwrap();
            journal.call(1, 0, "d", 0, "local/top:FLOW");
            for (key, value) in &all {
                match value {
                    Some(value) => journal.set(1, key, value).unwrap(),
                    None => journal.delete(1, key).unwrap(),
                }
            }
            journal.close();
            let held = std::fs::read(at.path().join(RESUME)).unwrap();
            assert!(held.starts_with(HEADER));
            let past = Past::read(&held).unwrap();
            let read = replayable(&held);
            let deepest = all.iter().filter_map(|one| one.1.as_deref());
            let deepest = deepest.map(scan::depth).max().unwrap_or(0);
            if deepest > crate::epic::DEEPEST {
                read.unwrap_err();
            } else if deepest < crate::epic::DEEPEST {
                let read = read.unwrap();
                let state: Vec<_> = read.call(1).unwrap().state.iter().collect();
                assert_eq!(past.call(1).unwrap().state(), state);
            }
        });
    }
}

//! The worker a flow was asked in, kept for the epic that starts.

use std::sync::Arc;

use serde_json::{Map, Value, json};

use super::bench::{Bench, Wire, spec};
use super::declares::{declaring, gone};
use super::ending::until;
use crate::flow::Ready;
use crate::seam::flow::Declares;
use crate::seam::run::Outcome;

fn answers() -> Wire {
    let said = || serde_json::to_value(spec(json!({"description": "It is."}))).unwrap();
    Wire::default().answers("flow.describe", move |_| Ok(said()))
}

/// Has the flow say what it declares, as an epic of it starts.
async fn asked(bench: &Bench) -> Arc<Ready> {
    let declaring = declaring(bench);
    let ((said, params), ready) = declaring
        .stays(&bench.launch.flow, Map::new())
        .await
        .unwrap();
    assert_eq!(
        (said.description.as_str(), params.is_ok()),
        ("It is.", true)
    );
    ready.expect("the worker stays")
}

/// REQ-DAEMON-014: the epic runs in the worker that answered, and is told what it printed.
#[tokio::test(flavor = "multi_thread")]
async fn an_epic_runs_in_the_worker_its_flow_was_asked_in() {
    let mut bench = Bench::new(json!({}));
    let (flow, spec) = (bench.launch.flow.at.clone(), bench.launch.spec.clone());
    let works = tokio::spawn(async move {
        let runs = |wire: Wire| async move {
            wire.begins(&spec).await?;
            Ok(json!({"value": "it"}))
        };
        answers().works(flow, runs).await;
    });
    bench.launch.admitted.ready = Some(asked(&bench).await);
    let worker = bench.worker();
    let running = bench.loads().await.unwrap();
    let ran = running.run(bench.told.clone()).await.unwrap();
    assert_eq!(ran, Outcome::Done(json!("it")));
    works.await.unwrap();
    assert_eq!(bench.worker(), worker, "no other is started");
    assert!(!bench.is_up());
    let printed = bench
        .told
        .all()
        .into_iter()
        .filter(|one| one.0 == "printed");
    assert_eq!(printed.map(|one| one.1).collect::<Vec<_>>(), ["worker up"]);
}

/// Let go of by whoever refuses the start, it ends.
#[tokio::test(flavor = "multi_thread")]
async fn a_worker_no_epic_takes_is_ended() {
    let bench = Bench::new(json!({}));
    let flow = bench.launch.flow.at.clone();
    let serves = tokio::spawn(async move { answers().serves(&flow).await });
    let ready = asked(&bench).await;
    assert!(bench.is_up());
    drop(ready);
    gone(&bench).await;
    serves.await.unwrap();
}

/// One that went meanwhile, and one that is not where the flow is to run, are not run in.
#[tokio::test(flavor = "multi_thread")]
async fn an_epic_whose_worker_cannot_be_kept_starts_another() {
    for lost in [true, false] {
        let mut bench = Bench::new(json!({}));
        let (flow, spec) = (bench.launch.flow.at.clone(), bench.launch.spec.clone());
        let first = {
            let flow = flow.clone();
            tokio::spawn(async move { answers().serves(&flow).await })
        };
        let ready = asked(&bench).await;
        let worker = bench.worker();
        if lost {
            // SAFETY: a plain system call; the process is one this test started.
            unsafe { libc::kill(worker, libc::SIGKILL) };
            until("it is lost", || ready.talk().is_none()).await;
            first.abort();
        } else {
            bench.launch.flow_env = Some("base".into());
        }
        bench.launch.admitted.ready = Some(ready);
        let ran = bench.runs(|wire: Wire| async move {
            wire.begins(&spec).await?;
            Ok(json!({"value": Value::Null}))
        });
        assert_eq!(ran.await.unwrap(), Outcome::Done(Value::Null));
        assert_ne!(bench.worker(), worker);
        assert!(!super::bench::runs(worker), "the first is ended");
    }
}

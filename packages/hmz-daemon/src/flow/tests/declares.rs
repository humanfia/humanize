//! What a flow declares, asked of a worker started for the question.

use std::sync::Arc;
use std::time::Duration;

use hmz_wire::flow::ErrorKind;
use serde_json::{Map, Value, json};
use tokio::runtime::Handle;

use super::bench::{Bench, STANDS, Wire, spec};
use crate::flow::mixins::declared;
use crate::flow::{Declaring, Workers};
use crate::seam::flow::Declares;
use crate::seam::reach::SystemClock;
use crate::session::lock;

pub fn declaring(bench: &Bench) -> Declaring {
    Declaring {
        places: bench.places(),
        flows: bench.installed.clone(),
        workspace: bench.launch.workspace.clone(),
        clock: Arc::new(SystemClock),
        workers: bench.workers.clone(),
    }
}

pub async fn gone(bench: &Bench) {
    let gone = async {
        while bench.is_up() {
            tokio::time::sleep(Duration::from_millis(5)).await;
        }
    };
    let gone = tokio::time::timeout(Duration::from_secs(20), gone).await;
    assert!(gone.is_ok(), "the worker of a question is still there");
}

/// REQ-FLOW-013, REQ-FLOW-027.
#[tokio::test(flavor = "multi_thread")]
async fn a_worker_started_for_a_question_answers_it_and_goes() {
    let bench = Bench::new(json!({}));
    let other = bench.home.path().join("other");
    lock(&bench.installed.0).insert("local/other:SUB".into(), other.clone());
    let declaring = declaring(&bench);
    let flow = &bench.launch.flow;
    let wire = Wire::default().answers("flow.describe", |said| {
        assert_eq!(said["entry"], "FLOW");
        Ok(serde_json::to_value(spec(json!({"description": "It is."}))).unwrap())
    });
    let asks = async {
        // While it loads, it may ask what it refers to, and nothing of a run.
        wire.takes("flow.describe").await;
    };
    let (said, (), ()) = tokio::join!(declaring.describe(flow), wire.serves(&flow.at), asks);
    assert_eq!(said.unwrap().description, "It is.");
    gone(&bench).await;

    let wire = Wire::default().answers("flow.params", |said| match &said["params"]["size"] {
        Value::Number(_) => Ok(json!({"params": {"size": 3, "name": "it"}})),
        _ => Err(ErrorKind::ParamsError.fault("local/top:FLOW: size: not a number")),
    });
    let given = |size: Value| Map::from_iter([("size".to_owned(), size)]);
    let params = declaring.params(flow, given(json!(3)));
    let (said, ()) = tokio::join!(params, wire.serves(&flow.at));
    assert_eq!(
        Value::Object(said.unwrap()),
        json!({"size": 3, "name": "it"})
    );
    gone(&bench).await;
    let params = declaring.params(flow, given(json!("x")));
    let (said, ()) = tokio::join!(params, wire.serves(&flow.at));
    let why = said.unwrap_err();
    assert_eq!(
        (why.kind.as_str(), why.message.as_str()),
        ("ParamsError", "local/top:FLOW: size: not a number")
    );
    gone(&bench).await;

    let wire = Wire::default().answers("flow.describe", |_| Ok(json!({"no": "spec"})));
    let (said, ()) = tokio::join!(declaring.describe(flow), wire.serves(&flow.at));
    assert_eq!(said.unwrap_err().kind, "FlowRuntimeError");
}

/// REQ-DAEMON-014: a question that is never answered, and one nobody waits for.
#[tokio::test(flavor = "multi_thread")]
async fn a_worker_that_does_not_answer_is_ended() {
    let bench = Bench::new(json!({}));
    let clock = bench.clock.clone();
    let flow = bench.launch.flow.clone();
    let asking = || {
        let declaring = Declaring {
            clock: clock.clone(),
            ..declaring(&bench)
        };
        let flow = flow.clone();
        let _ = std::fs::remove_file(flow.at.join("pid"));
        tokio::spawn(async move { declaring.describe(&flow).await })
    };
    let hangs = || {
        // It takes the question, and says nothing more.
        let wire = Wire::default();
        let at = flow.at.clone();
        let served = wire.clone();
        tokio::spawn(async move { served.serves(&at).await });
        wire
    };
    let up = || async {
        while !flow.at.join("pid").exists() {
            tokio::time::sleep(Duration::from_millis(5)).await;
        }
    };
    let asked = asking();
    hangs().takes("flow.describe").await;
    bench.runs_out(300).await;
    let why = tokio::time::timeout(Duration::from_secs(20), asked).await;
    let why = why.unwrap().unwrap().unwrap_err();
    assert_eq!(
        (why.code, why.message.as_str()),
        (
            Some(502),
            "top: it did not answer flow.describe within 5 min"
        )
    );
    // It hears that it is to stop, and goes.
    gone(&bench).await;

    let asked = asking();
    up().await;
    asked.abort();
    bench.runs_out(20).await;
    // It is ended though nobody asks any more.
    gone(&bench).await;

    // As the daemon stops, one still there 20 s after it was told to stop is killed, not before.
    let (workers, given) = (Arc::<Workers>::default(), flow.clone());
    let declaring = Declaring {
        clock: clock.clone(),
        workers: workers.clone(),
        ..declaring(&bench)
    };
    let _ = std::fs::remove_file(flow.at.join("pid"));
    let asked = tokio::spawn(async move {
        let why = declaring.describe(&given).await.unwrap_err();
        (declaring, why)
    });
    up().await;
    let ends = tokio::spawn(async move { workers.end().await });
    let (declaring, why) = asked.await.unwrap();
    assert_eq!(why.message, "The daemon is stopping.");
    bench.is_waited(20).await;
    bench.passes(19).await;
    tokio::time::sleep(Duration::from_millis(100)).await;
    assert!(bench.is_up() && !ends.is_finished());
    bench.passes(2).await;
    let ends = tokio::time::timeout(Duration::from_secs(20), ends).await;
    ends.expect("none is left").unwrap();
    assert!(!bench.is_up());
    let _ = std::fs::remove_file(flow.at.join("pid"));
    declaring.describe(&flow).await.unwrap_err();
    assert!(!flow.at.join("pid").exists(), "none is started any more");
}

#[tokio::test(flavor = "multi_thread")]
async fn a_worker_that_runs_no_flow_is_served_what_flows_refer_to_alone() {
    let bench = Bench::new(json!({}));
    let other = bench.home.path().join("other");
    lock(&bench.installed.0).insert("local/other:SUB".into(), other.clone());
    for (id, driver) in [
        ("echo", "agent-mixins = [\"fork-in-place\"]"),
        ("bare", "environment = false"),
    ] {
        let at = bench.places().data.join("harnessdrivers").join(id);
        std::fs::create_dir_all(&at).unwrap();
        let manifest = format!(
            "format = \"1\"\ntype = \"harness-driver\"\nid = \"{id}\"\nname = \"{id}\"\n\
             [exec]\ncommand = [\"true\"]\n[driver]\n{driver}\n"
        );
        std::fs::write(at.join("hmz.toml"), manifest).unwrap();
    }
    let declaring = declaring(&bench);
    let flow = &bench.launch.flow;
    let wire = Wire::default();
    let asks = async {
        wire.takes("flow.describe").await;
        let from = flow.at.to_str().unwrap();
        let resolve = json!({"ref": "local/other:SUB", "from": from});
        let found = wire.call("flow.resolve", resolve).await.unwrap();
        assert_eq!(found, json!({"at": other.to_str(), "entry": "SUB"}));
        let harness = json!({"type": "harness", "id": "no-such-harness"});
        let why = wire.call("driver.get", harness).await.unwrap_err();
        assert_eq!(why.kind(), "NotFound");
        for (id, serves) in [
            (
                "echo",
                json!([["ForkInPlaceAgentMixin"], ["cli", "mcp"], true]),
            ),
            ("bare", json!([[], ["mcp"], false])),
        ] {
            let harness = json!({"type": "harness", "id": id});
            let said = wire.call("driver.get", harness).await.unwrap();
            let said = ["agent_mixins", "reflective", "environment"].map(|name| &said[name]);
            assert_eq!(json!(said), serves, "{id}");
        }
        let why = wire
            .call("call.check", json!({"call": "c0"}))
            .await
            .unwrap_err();
        assert_eq!(why.kind(), "MethodNotFound");
        std::fs::write(flow.at.join("gone"), "4").unwrap();
    };
    let (said, (), ()) = tokio::join!(declaring.describe(flow), wire.serves(&flow.at), asks);
    let why = said.unwrap_err();
    assert_eq!(why.kind, "FlowRuntimeError");
    assert!(why.message.contains("with status 4"), "{why}");
}

/// Whoever asks what a flow declares after a check of the same starts no worker of its own, however
/// often and long after; and starts one where anything it was read from is not as it was.
#[tokio::test(flavor = "multi_thread")]
async fn what_a_check_was_told_is_told_for_as_long_as_nothing_has_changed() {
    let mut bench = Bench::new(json!({}));
    let home = bench.home.path().canonicalize().unwrap();
    let (at, other) = (home.join("stands"), home.join("other"));
    std::fs::create_dir_all(&other).unwrap();
    std::fs::create_dir_all(&at).unwrap();
    // What this worker writes is beside its flow, which is thereby left as it is.
    let stands = format!("cd '{}'\n{STANDS}", at.display());
    bench.launch.flow.exec = Some(["/bin/sh", "-c", &stands].map(str::to_owned).into());
    lock(&bench.installed.0).insert("local/other:SUB".into(), other.clone());
    let clock = bench.clock.clone();
    let declaring = Declaring {
        clock: clock.clone(),
        ..declaring(&bench)
    };
    let flow = &bench.launch.flow;
    let given = |size: u64| Map::from_iter([("size".to_owned(), json!(size))]);
    // Whether a worker was started, which loads another flow on its way.
    let count = std::cell::Cell::new(0);
    let asks = async |again: bool, size: u64| {
        count.set(count.get() + 1);
        let now = count.get().to_string();
        let says = now.clone();
        let from = flow.at.to_str().unwrap();
        let refers = json!({"ref": "local/other:SUB", "from": from});
        let wire = Wire::default();
        let by = wire.clone();
        let wire = wire
            .answers("flow.describe", move |_| {
                let found = by.call("flow.resolve", refers.clone());
                let found = tokio::task::block_in_place(|| Handle::current().block_on(found));
                found.unwrap();
                Ok(serde_json::to_value(spec(json!({"description": says}))).unwrap())
            })
            .answers("flow.params", |said| {
                match said["params"]["size"].as_u64() {
                    Some(9) => Err(ErrorKind::ParamsError.fault("size: too much")),
                    _ => Ok(json!({"params": said["params"]})),
                }
            });
        let at = at.clone();
        let works = tokio::spawn(async move { wire.serves(&at).await });
        let told = match again {
            true => declaring.told(flow, &given(size)).await,
            false => None,
        };
        let (spec, params) = match told {
            Some(told) => told,
            None => declaring.both(flow, given(size)).await.unwrap(),
        };
        assert_eq!(params.is_ok(), size != 9);
        let started = spec.description == now;
        if started {
            let gone = tokio::time::timeout(Duration::from_secs(20), works).await;
            gone.expect("it is told to stop").unwrap();
        } else {
            works.abort();
        }
        started
    };

    assert!(asks(false, 1).await);
    assert!(!asks(true, 1).await, "the check just before is told");
    clock.passes(Duration::from_secs(86_400));
    assert!(!asks(true, 1).await, "and every one after it");
    assert!(asks(true, 2).await, "of other params");
    assert!(asks(false, 9).await);
    assert!(asks(true, 9).await, "one refused");
    let changes = [flow.at.join("new.py"), other.join("new.py")];
    for (one, said) in changes.iter().flat_map(|one| [(one, "a"), (one, "b")]) {
        assert!(asks(false, 3).await);
        std::fs::write(one, said).unwrap();
        assert!(asks(true, 3).await, "{} says {said}", one.display());
    }
    // Of more than are kept, the one longest untold is let go of.
    assert!(asks(false, 1).await);
    for size in 10..17 {
        assert!(asks(false, size).await);
    }
    assert!(!asks(true, 1).await);
    assert!(asks(false, 17).await);
    assert!(!asks(true, 1).await);
    assert!(asks(true, 10).await);
    // Another workspace may have another flow by the same name beside it.
    assert!(asks(false, 5).await);
    let elsewhere = Declaring {
        workspace: other.clone(),
        clock,
        ..self::declaring(&bench)
    };
    assert!(
        elsewhere
            .workers
            .checked
            .told(&elsewhere, flow, &given(5))
            .await
            .is_none(),
        "in another workspace"
    );
}

/// Whoever may have a directory made of one may have one made in it.
#[test]
fn each_mixin_that_makes_a_directory_brings_those_in_it() {
    for one in [
        "ScratchDirEnvMixin",
        "TemporaryClonedDirEnvMixin",
        "GitWorktreeEnvMixin",
    ] {
        let all = declared(&[one.to_owned()]);
        assert!(
            all.contains("SubdirEnvMixin") && all.contains(one),
            "{all:?}"
        );
    }
    assert!(!declared(&["ShellEnvMixin".to_owned()]).contains("SubdirEnvMixin"));
}

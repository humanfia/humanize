//! The worker a flow was asked in, kept for the epic that starts.

use std::panic::AssertUnwindSafe;
use std::pin::pin;
use std::sync::Arc;
use std::time::Duration;

use crate::wire::flow::ErrorKind;
use futures_util::FutureExt as _;
use serde_json::{Map, Value, json};

use super::bench::{Bench, Wire, env, spec};
use super::declares::{declaring, gone};
use super::ending::{none_is_left, until};
use crate::flow::{Declaring, Printed, Ready};
use crate::seam::Failure;
use crate::seam::flow::Declares;
use crate::seam::record::Ending;
use crate::seam::run::Outcome;
use crate::session::lock;

fn answers() -> Wire {
    let said = || serde_json::to_value(spec(json!({"description": "It is."}))).unwrap();
    Wire::default().answers("flow.describe", move |_| Ok(said()))
}

/// Has the flow say what it declares, as an epic of it starts.
async fn asked(bench: &Bench) -> Arc<Ready> {
    asked_as_it_prints(bench, &Arc::default()).await
}

async fn asked_as_it_prints(bench: &Bench, printed: &Arc<Printed>) -> Arc<Ready> {
    let declaring = Declaring {
        clock: bench.clock.clone(),
        ..declaring(bench)
    };
    let ((said, params), ready) = declaring
        .stays(&bench.launch.flow, Map::new(), (printed, true))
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

/// What it printed by the time it answered is there to be told of before the epic starts, and is
/// not told of again as that runs.
#[tokio::test(flavor = "multi_thread")]
async fn what_it_printed_as_it_answered_is_told_once() {
    let mut bench = Bench::new(json!({}));
    let (flow, spec) = (bench.launch.flow.at.clone(), bench.launch.spec.clone());
    let works = tokio::spawn(async move {
        let runs = |wire: Wire| async move {
            wire.begins(&spec).await?;
            Ok(json!({"value": "it"}))
        };
        answers().works(flow, runs).await;
    });
    let printed = Arc::default();
    bench.launch.admitted.ready = Some(asked_as_it_prints(&bench, &printed).await);
    assert_eq!(printed.takes(), ["worker up"]);
    let running = bench.loads().await.unwrap();
    running.run(bench.told.clone()).await.unwrap();
    works.await.unwrap();
    assert!(bench.told.all().iter().all(|one| one.0 != "printed"));
}

/// REQ-DAEMON-014: a worker that prints without pause holds the start of its epic up for a second
/// at the most, and not at all once the workers of this process are over.
#[tokio::test(flavor = "multi_thread")]
async fn a_worker_that_prints_without_pause_does_not_hold_the_start_up() {
    for is_over in [false, true] {
        let mut bench = Bench::new(json!({}));
        let exec = bench.launch.flow.exec.as_mut().unwrap();
        exec[2] = format!(
            "yes \"$(printf %1000s on)\" & trap \"kill $! 2>/dev/null\" EXIT\n{}",
            exec[2]
        );
        let flow = bench.launch.flow.at.clone();
        let serves = tokio::spawn(async move { answers().serves(&flow).await });
        let printed = Arc::<Printed>::default();
        let mut asks = pin!(asked_as_it_prints(&bench, &printed));
        let early = tokio::select! {
            ready = &mut asks => Some(ready),
            () = bench.is_waited(1) => None,
        };
        // It does print by now, which on a busy machine it may not have when it answered.
        let prints = async {
            while !printed.takes().iter().any(|one| one.ends_with("on")) {
                tokio::time::sleep(Duration::from_millis(10)).await;
            }
        };
        let prints = tokio::time::timeout(Duration::from_secs(20), prints);
        prints.await.expect("it prints");
        if is_over {
            bench.workers.end().await;
        } else {
            bench.passes(2).await;
        }
        let ready = match early {
            Some(ready) => ready,
            None => tokio::time::timeout(Duration::from_secs(20), asks)
                .await
                .expect("it is answered"),
        };
        assert_eq!(ready.stands(), !is_over);
        drop(ready);
        gone(&bench).await;
        serves.await.unwrap();
    }
}

/// Let go of by whoever refuses the start, it ends.
#[tokio::test(flavor = "multi_thread")]
async fn a_worker_no_epic_takes_is_ended() {
    let bench = Bench::new(json!({}));
    let flow = bench.launch.flow.at.clone();
    let serves = tokio::spawn(async move { answers().serves(&flow).await });
    let ready = asked(&bench).await;
    assert!(bench.is_up() && bench.workers.gone().is_none());
    drop(ready);
    gone(&bench).await;
    serves.await.unwrap();
    until("it is not counted", || bench.workers.gone().is_some()).await;
}

/// Kept or running, it is told to stop as this process goes, and killed 20 s after.
#[tokio::test(flavor = "multi_thread")]
async fn a_worker_that_is_kept_ends_with_its_process() {
    let mut bench = Bench::new(json!({}));
    let ready = asks_one_that_stays(&mut bench).await;
    let workers = bench.workers.clone();
    let ends = tokio::spawn(async move { workers.end().await });
    bench.is_waited(20).await;
    bench.passes(19).await;
    tokio::time::sleep(Duration::from_millis(100)).await;
    assert!(bench.is_up() && !ends.is_finished());
    bench.passes(2).await;
    let ends = tokio::time::timeout(Duration::from_secs(20), ends).await;
    ends.expect("none is left").unwrap();
    assert!(!bench.is_up() && ready.taken().await.is_none());
}

/// Has the flow asked in a worker that does not go once it is told to.
async fn asks_one_that_stays(bench: &mut Bench) -> Arc<Ready> {
    let flow = &mut bench.launch.flow;
    let exec = flow.exec.as_mut().unwrap();
    exec[2] = format!("{}\n", exec[2]).replace("test ! -e gone", "true");
    let at = flow.at.clone();
    tokio::spawn(async move { answers().serves(&at).await });
    asked(bench).await
}

/// An epic stopped before its flow runs does not wait for the worker it never used.
#[tokio::test(flavor = "multi_thread")]
async fn an_epic_that_is_stopped_waits_for_no_worker_it_never_used() {
    let mut bench = Bench::new(json!({"envs": [env("one", &[], json!({}))]}));
    let ready = asks_one_that_stays(&mut bench).await;
    bench.launch.admitted.ready = Some(ready);
    let running = bench.loads().await.unwrap();
    running.stop();
    let ran = running.run(bench.told.clone());
    let ran = tokio::time::timeout(Duration::from_secs(10), ran).await;
    assert_eq!(ran.expect("it ends").unwrap(), Outcome::Stopped);
    assert!(bench.is_up() && bench.workers.gone().is_none());
    bench.is_waited(20).await;
    bench.passes(21).await;
    gone(&bench).await;
}

/// What a run panics with, which whoever drives it is to be told as a panic.
async fn panicked(ran: impl Future<Output = Result<Outcome, Failure>>) -> String {
    let ran = AssertUnwindSafe(ran).catch_unwind().await;
    *ran.unwrap_err().downcast::<String>().unwrap()
}

/// REQ-DAEMON-014: nor does the worker of one that panics before it took it stay, and what had
/// come up for it is closed.
#[tokio::test(flavor = "multi_thread")]
async fn an_epic_that_panics_keeps_no_worker() {
    let mut bench = Bench::new(json!({
        "envs": [env("one", &[], json!({})), env("panics", &[], json!({}))],
    }));
    let flow = bench.launch.flow.at.clone();
    let serves = tokio::spawn(async move { answers().serves(&flow).await });
    bench.launch.admitted.ready = Some(asked(&bench).await);
    // Held on to, as a host holds the run it shows.
    let running = bench.loads().await.unwrap();
    let why = panicked(running.clone().run(bench.told.clone())).await;
    assert!(why.contains("its driver is broken"), "{why}");
    let mut closed = bench.envs.log();
    closed.retain(|one| one.starts_with("closed"));
    assert_eq!(closed, ["closed one-0", "closed work"]);
    gone(&bench).await;
    serves.await.unwrap();
    until("it is not counted", || bench.workers.gone().is_some()).await;
}

/// REQ-DAEMON-014, REQ-DAEMON-028: an epic that panics once its worker runs, before its flow does
/// or after, ends as one that crashed: its worker is ended, what it made is closed and its record
/// says so.
#[tokio::test(flavor = "multi_thread")]
async fn an_epic_that_panics_ends_its_worker_and_its_record() {
    for at in ["began", "changed"] {
        let bench = Bench::new(json!({
            "envs": [env("one", &["TemporaryClonedDirEnvMixin"], json!({}))],
        }));
        let (spec, told) = (bench.launch.spec.clone(), bench.told.clone());
        *lock(&told.panics) = Some("began").filter(|one| *one == at);
        let ran = bench.runs(|wire: Wire| async move {
            let call = wire.begins(&spec).await?;
            let one = &call["envs"]["one"]["env"];
            let clone = json!({"env": one, "how": {"kind": "temp_clone", "id": "copy"}});
            wire.call("env.derive", clone).await?;
            wire.ends(&call, true).await?;
            *lock(&told.panics) = Some(at);
            Ok(json!({"value": null}))
        });
        let why = panicked(ran).await;
        assert!(why.contains("is not to be heard"), "{why}");
        assert!(!bench.is_up() && bench.workers.gone().is_some(), "{at}");
        let failed = Ending::Failed(String::new());
        assert_eq!(bench.record().ended(), Some(failed), "{at}");
        let mut log = bench.envs.log();
        log.retain(|one| one.starts_with("closed"));
        let made = (at == "changed").then_some("closed .temp_clone-copy");
        let all = made.into_iter().chain(["closed one-0", "closed work"]);
        assert_eq!(log, all.collect::<Vec<_>>());
        none_is_left(&bench);
    }
}

/// All it printed as its flow was loaded is told, in order, and what it prints after.
#[tokio::test(flavor = "multi_thread")]
async fn all_that_is_printed_as_a_flow_is_loaded_is_told() {
    let mut bench = Bench::new(json!({}));
    let exec = bench.launch.flow.exec.as_mut().unwrap();
    exec[2] = format!("seq 1500\n{}", exec[2]).replace("exit \"$(cat", "echo last; exit \"$(cat");
    let (flow, spec) = (bench.launch.flow.at.clone(), bench.launch.spec.clone());
    let works = tokio::spawn(async move {
        let runs = |wire: Wire| async move {
            wire.begins(&spec).await?;
            Ok(json!({"value": null}))
        };
        answers().works(flow, runs).await;
    });
    bench.launch.admitted.ready = Some(asked(&bench).await);
    let running = bench.loads().await.unwrap();
    running.run(bench.told.clone()).await.unwrap();
    works.await.unwrap();
    let printed = bench.told.all().into_iter();
    let printed = printed.filter(|one| one.0 == "printed").map(|one| one.1);
    let mut all: Vec<String> = (1..=1500).map(|one| one.to_string()).collect();
    all.extend(["worker up", "last"].map(str::to_owned));
    assert_eq!(printed.collect::<Vec<_>>(), all);
}

/// REQ-DAEMON-014: what another worker prints as it loads a flow again was told already, and is not
/// told again; what the flow prints from its call on is, though it be the same.
#[tokio::test(flavor = "multi_thread")]
async fn what_another_worker_prints_as_it_loads_the_flow_is_not_told_again() {
    let mut bench = Bench::new(json!({}));
    let exec = bench.launch.flow.exec.as_mut().unwrap();
    let says = "do if test -e say; then rm say; echo worker up; echo said; touch heard; fi;";
    exec[2] = format!("echo by another\n{}", exec[2]).replace("; do ", &format!("; {says} "));
    bench.launch.admitted.printed = Some(["by the first", "worker up"].map(str::to_owned).into());
    let (flow, spec) = (bench.launch.flow.at.clone(), bench.launch.spec.clone());
    let ran = bench.runs(|wire: Wire| async move {
        wire.begins(&spec).await?;
        std::fs::write(flow.join("say"), "").unwrap();
        until("it printed", || flow.join("heard").exists()).await;
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    let printed = bench.told.all().into_iter();
    let printed = printed.filter(|one| one.0 == "printed").map(|one| one.1);
    assert_eq!(printed.collect::<Vec<_>>(), ["worker up", "said"]);
}

/// REQ-DAEMON-014: what such a worker prints otherwise is told where it will not load the flow: it
/// may be all that says why.
#[tokio::test(flavor = "multi_thread")]
async fn what_another_worker_prints_that_will_not_load_the_flow_is_told() {
    let says = "echo worker up; echo needs CUDA 12; echo worker up";
    let cut = "printf 'worker up\\nneeds CUDA 12'; exit 3";
    let whole = ["needs CUDA 12", "worker up"].as_slice();
    for (goes, heard) in [
        (Some(format!("{says}; exit 3")), whole),
        // It went in the middle of a line.
        (Some(cut.to_owned()), &whole[..1]),
        (None, whole),
    ] {
        let mut bench = Bench::new(json!({}));
        let exec = bench.launch.flow.exec.as_mut().unwrap();
        exec[2] = match &goes {
            Some(goes) => goes.clone(),
            None => exec[2].replace("echo \"worker up\"", says),
        };
        bench.launch.admitted.printed = Some(["worker up".to_owned()].into());
        let running = bench.loads().await.unwrap();
        let (why, said) = if goes.is_some() {
            let why = running.run(bench.told.clone()).await.unwrap_err();
            (why, "with status 3")
        } else {
            let wire = Wire::default().answers("flow.params", |_| {
                Err(ErrorKind::FlowDefinitionError.fault("it will not load"))
            });
            let ran = bench.drives(running, wire, |_| async { unreachable!() });
            (ran.await.unwrap_err(), "will not load")
        };
        assert!(why.message.contains(said), "{why}");
        let printed = bench.told.all().into_iter();
        let printed = printed.filter(|one| one.0 == "printed").map(|one| one.1);
        assert_eq!(printed.collect::<Vec<_>>(), heard, "{goes:?}");
    }
}

/// REQ-DAEMON-014: so is what the first worker its flow is asked in printed as it went.
#[tokio::test(flavor = "multi_thread")]
async fn what_a_worker_printed_as_it_went_in_the_middle_of_a_line_is_there_to_be_told() {
    let mut bench = Bench::new(json!({}));
    let exec = bench.launch.flow.exec.as_mut().unwrap();
    "printf 'one\\nneeds CUDA 12'; exit 3".clone_into(&mut exec[2]);
    let printed = Arc::default();
    let declaring = declaring(&bench);
    let asked = declaring.stays(&bench.launch.flow, Map::new(), (&printed, true));
    assert!(asked.await.is_err());
    assert_eq!(printed.takes(), ["one", "needs CUDA 12"]);
}

/// A program its flow left behind, which has the output of the worker open, keeps nothing of the
/// epic.
#[tokio::test(flavor = "multi_thread")]
async fn a_program_left_behind_keeps_no_epic() {
    let mut bench = Bench::new(json!({}));
    let exec = bench.launch.flow.exec.as_mut().unwrap();
    exec[2] = format!("sleep 600 & echo $! > child\n{}", exec[2]);
    let (flow, spec) = (bench.launch.flow.at.clone(), bench.launch.spec.clone());
    let works = tokio::spawn(async move {
        let runs = |wire: Wire| async move {
            wire.begins(&spec).await?;
            Ok(json!({"value": null}))
        };
        answers().works(flow, runs).await;
    });
    bench.launch.admitted.ready = Some(asked(&bench).await);
    let running = bench.loads().await.unwrap();
    assert!(Arc::strong_count(&bench.person) > 1, "it holds the epic's");
    running.run(bench.told.clone()).await.unwrap();
    works.await.unwrap();
    let let_go = || Arc::strong_count(&bench.person) == 1;
    let kept = tokio::time::timeout(Duration::from_secs(10), async {
        while !let_go() {
            tokio::time::sleep(Duration::from_millis(5)).await;
        }
    });
    let kept = kept.await;
    let child = std::fs::read_to_string(bench.launch.flow.at.join("child")).unwrap();
    // SAFETY: a plain system call; the process is one this test started.
    unsafe { libc::kill(child.trim().parse().unwrap(), libc::SIGKILL) };
    assert!(kept.is_ok(), "the epic is kept");
}

/// One that went meanwhile, however late, and one that is not where the flow is to run, are not
/// run in.
#[tokio::test(flavor = "multi_thread")]
async fn an_epic_whose_worker_cannot_be_kept_starts_another() {
    for case in ["lost", "lost once it is loaded", "elsewhere"] {
        let mut bench = Bench::new(json!({}));
        let (flow, spec) = (bench.launch.flow.at.clone(), bench.launch.spec.clone());
        let first = {
            let flow = flow.clone();
            tokio::spawn(async move { answers().serves(&flow).await })
        };
        bench.launch.admitted.ready = Some(asked(&bench).await);
        let worker = bench.worker();
        let mut running = None;
        match case {
            "elsewhere" => bench.launch.flow_env = Some("base".into()),
            "lost" => {}
            _ => running = Some(bench.loads().await.unwrap()),
        }
        if case != "elsewhere" {
            // SAFETY: a plain system call; the process is one this test started.
            unsafe { libc::kill(worker, libc::SIGKILL) };
            until("it is lost", || bench.workers.gone().is_some()).await;
            first.abort();
        }
        let running = match running {
            Some(running) => running,
            None => bench.loads().await.unwrap(),
        };
        let ran = bench.drives(running, Wire::default(), |wire: Wire| async move {
            wire.begins(&spec).await?;
            Ok(json!({"value": Value::Null}))
        });
        assert_eq!(ran.await.unwrap(), Outcome::Done(Value::Null), "{case}");
        assert_ne!(bench.worker(), worker, "{case}");
        until("the first is ended", || !super::bench::runs(worker)).await;
    }
}

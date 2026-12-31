//! How a run starts and ends where it does not go as it should: refused, stopped, or its worker
//! lost.

use std::sync::Arc;
use std::time::Duration;

use crate::wire::flow::ErrorKind;
use serde_json::{Value, json};

use super::bench::{Bench, Wire, agent, env};
use super::keeping::said;
use crate::epic::{Making, events, journal};
use crate::flow::calls::away;
use crate::flow::worker::command;
use crate::seam::Failure;
use crate::seam::fake::{FakeAgent, Takes};
use crate::seam::record::{Ending, Record};
use crate::seam::run::Outcome;
use crate::session::lock;

fn is_none_left(bench: &Bench) -> bool {
    let mut left = std::fs::read_dir(bench.home.path().join("m")).unwrap();
    left.next().is_none()
}

pub fn none_is_left(bench: &Bench) {
    assert!(is_none_left(bench), "no socket is left");
}

/// Records are read, and compared, as text: an agent's keys come as they always have.
#[tokio::test(flavor = "multi_thread")]
async fn an_agent_is_recorded_with_its_name_last() {
    let flow = json!({"agents": [agent("worker", json!(null))]});
    let mut bench = Bench::with(flow, FakeAgent::new("Fake1", []));
    bench.records = Some(Arc::new(Making(bench.places())));
    let running = bench.loads().await.unwrap();
    let ran = bench.drives(running.clone(), Wire::default(), |_| async {
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    let began = said(&running.at().unwrap(), "began");
    let agent = began["agents"][0].as_object().unwrap();
    let keys: Vec<&str> = agent.keys().map(String::as_str).collect();
    assert_eq!(
        keys,
        ["agent", "backend", "model", "effort", "provider", "name"]
    );
}

/// REQ-DAEMON-014: a worker that cannot be started, or ends before its first call.
#[tokio::test(flavor = "multi_thread")]
async fn a_worker_that_never_takes_a_call_aborts_the_start() {
    let mut bench = Bench::new(json!({"envs": [env("one", &[], json!({}))]}));
    for (exec, says) in [
        (vec!["no-such-program"], "cannot be started"),
        (
            vec!["/bin/sh", "-c", "echo why; echo unsaid >&2; exit 7"],
            "with status 7",
        ),
        (vec!["/bin/sh", "-c", "kill -9 $$"], "by signal 9"),
    ] {
        bench.launch.flow.exec = Some(exec.into_iter().map(str::to_owned).collect());
        let running = bench.loads().await.unwrap();
        let why = running.run(bench.told.clone()).await.unwrap_err();
        assert_eq!(
            (why.code, why.kind.as_str()),
            (Some(502), "FlowRuntimeError")
        );
        assert!(why.message.contains(says), "{why}");
    }
    assert!(lock(&bench.kept.made).is_empty(), "nothing is written down");
    let printed = bench
        .told
        .all()
        .into_iter()
        .filter(|one| one.0 == "printed");
    // What it writes to its standard error is for the log.
    assert_eq!(printed.map(|one| one.1).collect::<Vec<_>>(), ["why"]);
    let log = bench.envs.log();
    let count = |what: &str| log.iter().filter(|one| one.starts_with(what)).count();
    assert_eq!(count("opened"), count("closed"));
    none_is_left(&bench);
}

/// A flow whose worker is not started is named without what signs in to where it is.
#[tokio::test(flavor = "multi_thread")]
async fn a_worker_that_is_not_started_shows_no_sign_in() {
    let mut bench = Bench::new(json!({}));
    bench.launch.flow.named = "git+https://me:TOKEN@h.test/top".to_owned();
    bench.launch.flow.exec = Some(vec!["no-such-program".to_owned()]);
    let running = bench.loads().await.unwrap();
    let why = running.run(bench.told.clone()).await.unwrap_err().message;
    let says = "The worker of git+https://***@h.test/top cannot be started: ";
    assert!(why.starts_with(says), "{why}");
    bench.launch.flow.exec = None;
    let why = command(&bench.launch.flow).unwrap_err().message;
    let says = "git+https://***@h.test/top: its hmz.toml names no [exec].command";
    assert_eq!(why, says);
}

/// REQ-FLOW-015.
#[tokio::test(flavor = "multi_thread")]
async fn a_worker_of_another_protocol_starts_no_epic() {
    let bench = Bench::new(json!({}));
    let wire = Wire::default().speaks("2");
    let ran = bench.runs_with(wire, |_| async { panic!("never run") });
    let why = ran.await.unwrap_err();
    assert_eq!(
        (why.code, why.kind.as_str()),
        (Some(502), "ProtocolMismatch")
    );
    assert!(lock(&bench.kept.made).is_empty());
    none_is_left(&bench);
}

#[tokio::test(flavor = "multi_thread")]
async fn params_its_model_refuses_and_a_record_not_to_be_had_refuse_the_epic() {
    let mut bench = Bench::new(json!({}));
    let wire = Wire::default().answers("flow.params", |_| {
        Err(ErrorKind::ParamsError.fault("local/top:FLOW: size: Field required"))
    });
    let ran = bench.runs_with(wire, |_| async { panic!("never run") });
    let why = ran.await.unwrap_err();
    assert_eq!((why.code, why.kind.as_str()), (Some(400), "ParamsError"));
    assert!(lock(&bench.kept.made).is_empty());

    bench.launch.task = "refused".to_owned();
    let ran = bench.runs(|_| async { panic!("never run") });
    assert_eq!(ran.await.unwrap_err().code, Some(409));
    none_is_left(&bench);
}

/// What does not meet what the flow declares is refused before anything runs, and let go of.
#[tokio::test(flavor = "multi_thread")]
async fn what_does_not_meet_the_declaration_never_starts() {
    let spec = json!({
        "agents": [agent("worker", json!({"capabilities": ["SteeringAgentMixin"]}))],
        "envs": [env("big", &["ShellEnvMixin"], json!({"amounts": {"cpu_count": 64}}))],
    });
    let refused = async |bench: &Bench| {
        let why = match bench.loads().await {
            Ok(running) => running.run(bench.told.clone()).await.unwrap_err(),
            Err(why) => why,
        };
        assert!(why.code.is_some());
        assert!(lock(&bench.kept.made).is_empty());
        assert!(
            !bench.launch.flow.at.join("cb").exists(),
            "no worker is started"
        );
        let log = bench.envs.log();
        let count = |what: &str| log.iter().filter(|one| one.starts_with(what)).count();
        assert_eq!(count("opened"), count("closed"), "{log:?}");
        (why.kind, why.message)
    };
    let bench = Bench::new(spec.clone());
    let (kind, why) = refused(&bench).await;
    assert_eq!(kind, "CapabilityMissing");
    assert_eq!(
        why,
        "local/top:FLOW: 'worker' needs SteeringAgentMixin, which fake does not support"
    );

    let steers = || FakeAgent::serving("Fake1", &["steering"], []);
    let bench = Bench::with(spec.clone(), steers());
    let (kind, why) = refused(&bench).await;
    assert_eq!(kind, "ResourceUnmet");
    assert_eq!(
        why,
        "local/top:FLOW: 'big' needs 64 CPUs, and the environment given has 0"
    );

    let mut bench = Bench::with(spec.clone(), steers());
    bench.launch.agents.clear();
    let (kind, why) = refused(&bench).await;
    assert_eq!(kind, "MissingRole");
    assert_eq!(why, "local/top:FLOW: no agent was given for 'worker'");

    let mut bench = Bench::with(spec.clone(), steers());
    bench.launch.envs.push(("other".into(), "here".into()));
    let (kind, why) = refused(&bench).await;
    assert_eq!(kind, "RequirementError");
    assert_eq!(why, "local/top:FLOW declares no environment role 'other'");

    let mut bench = Bench::with(spec, steers());
    bench.launch.envs[0].1 = "nowhere".into();
    assert_eq!(refused(&bench).await.0, "EnvConnectionError");
}

/// REQ-FLOW-013, REQ-FLOW-030: a worker that dies.
#[tokio::test(flavor = "multi_thread")]
async fn a_worker_that_dies_fails_the_epic_and_leaves_nothing_it_made() {
    let bench = Bench::with(
        json!({
            "agents": [agent("worker", json!(null))],
            "envs": [env("one", &["TemporaryClonedDirEnvMixin"], json!({}))],
        }),
        FakeAgent::new("Fake1", [Takes::Waits]),
    );
    let spec = bench.launch.spec.clone();
    let agents = bench.agent.clone();
    let at = bench.launch.flow.at.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let env = &call["envs"]["one"]["env"];
        let clone = json!({"env": env, "how": {"kind": "temp_clone", "id": "copy"}});
        let clone = wire.call("env.derive", clone).await;
        clone.unwrap();
        let agent = &call["agents"]["worker"]["agent"];
        let session = wire.call("session.open", json!({"agent": agent})).await?;
        let turn = json!({
            "agent": agent, "session": session["session"], "prompt": "wait", "env": env,
            "default_env": call["default_env"]["env"],
        });
        let dies = async {
            while agents.asked().is_empty() {
                tokio::time::sleep(Duration::from_millis(5)).await;
            }
            std::fs::write(at.join("gone"), "9").unwrap();
        };
        let (turn, ()) = tokio::join!(wire.call("agent.run", turn), dies);
        assert!(turn.is_err());
        Ok(json!({"value": null}))
    });
    let why = ran.await.unwrap_err();
    assert_eq!((why.code, why.kind.as_str()), (None, "FlowRuntimeError"));
    assert_eq!(
        why.message,
        "The worker of the flow ended with status 9 before the flow was over."
    );
    let failed = Ending::Failed("FlowRuntimeError".into());
    assert_eq!(bench.record().ended(), Some(failed));
    assert_eq!(bench.agent.sessions().1, ["Fake1-1"]);
    assert!(
        bench
            .envs
            .log()
            .contains(&"destroyed temp_clone copy-run-1".to_owned())
    );
    none_is_left(&bench);
}

/// REQ-FLOW-017: an epic stopped.
#[tokio::test(flavor = "multi_thread")]
async fn a_stop_cancels_the_flow_and_ends_its_run() {
    let bench = Bench::new(json!({}));
    let running = bench.loads().await.unwrap();
    let stops = running.clone();
    let wire = Wire::default();
    let seen = wire.clone();
    let ran = bench.drives(running, wire, |wire: Wire| async move {
        stops.stop();
        assert_eq!(wire.takes("rpc.cancel").await["id"], "d2");
        std::future::pending().await
    });
    assert_eq!(ran.await.unwrap(), Outcome::Stopped);
    assert_eq!(seen.taken("rpc.cancel").len(), 1);
    assert_eq!(bench.record().ended(), Some(Ending::Stopped));
}

#[tokio::test(flavor = "multi_thread")]
async fn one_stopped_before_it_runs_writes_nothing_down() {
    let bench = Bench::new(json!({"envs": [env("one", &[], json!({}))]}));
    let running = bench.loads().await.unwrap();
    running.stop();
    assert_eq!(
        running.run(bench.told.clone()).await.unwrap(),
        Outcome::Stopped
    );
    assert!(lock(&bench.kept.made).is_empty());
    // Nothing was brought up for it, so that a start is answered before any of that.
    assert!(bench.envs.log().is_empty());
}

/// REQ-DAEMON-014, REQ-DAEMON-028: an epic stopped while its worker is slow to say hello is there
/// as one that was stopped, and no worker is left.
#[tokio::test(flavor = "multi_thread")]
async fn one_stopped_while_its_worker_starts_is_recorded_as_stopped() {
    for how in ["stop", "force"] {
        let mut bench = Bench::new(json!({"envs": [env("one", &[], json!({}))]}));
        bench.records = Some(Arc::new(Making(bench.places())));
        bench.launch.admitted.params = json!({"size": 3}).as_object().unwrap().clone();
        let running = bench.loads().await.unwrap();
        let ran = tokio::spawn(running.clone().run(bench.told.clone()));
        let at = &bench.launch.flow.at;
        until("the worker is up", || at.join("cb").exists()).await;
        assert!(running.at().is_none());
        match how {
            "stop" => running.stop(),
            _ => running.force(),
        }
        until("it is recorded", || running.at().is_some()).await;
        let kept = running.at().unwrap();
        assert_eq!(said(&kept, "began")["params"], json!({"size": 3}));
        let is_over = || {
            events(&journal(&kept))
                .iter()
                .any(|one| one["event"] == "ended")
        };
        assert!(!is_over(), "its worker is still there");
        bench.runs_out(20).await;
        let ran = tokio::time::timeout(Duration::from_secs(20), ran).await;
        assert_eq!(ran.unwrap().unwrap().unwrap(), Outcome::Stopped);
        assert_eq!(said(&kept, "ended")["how"], "stopped");
        assert!(bench.told.all().iter().any(|one| one.0 == "began"));
        let pid = std::fs::read_to_string(at.join("pid")).unwrap();
        let pid = nix::unistd::Pid::from_raw(pid.trim().parse().unwrap());
        let there = nix::sys::signal::kill(pid, None);
        // Waited for too: one that has only ended is there still.
        assert_eq!(there, Err(nix::errno::Errno::ESRCH), "its worker is gone");
        let log = bench.envs.log();
        let count = |what: &str| log.iter().filter(|one| one.starts_with(what)).count();
        assert_eq!(count("opened"), count("closed"));
        none_is_left(&bench);
    }
}

/// REQ-DAEMON-014: a worker still there 20 s after it was told to stop is killed.
#[tokio::test(flavor = "multi_thread")]
async fn a_worker_that_does_not_go_is_killed() {
    let bench = Bench::new(json!({}));
    let running = bench.loads().await.unwrap();
    let ran = tokio::spawn(running.clone().run(bench.told.clone()));
    // It takes its first call, and nothing after.
    let at = bench.launch.flow.at.join("cb");
    while !at.exists() {
        tokio::time::sleep(Duration::from_millis(5)).await;
    }
    let said = std::fs::read_to_string(&at).unwrap();
    let (token, socket) = said.split_once(':').unwrap();
    let wire = Wire::reaches(token, socket);
    let mut line = wire.connects(None).await;
    let take = json!({"protocol": "1", "wait": 1});
    line.asks("1", "worker.take", take).await.unwrap();
    running.force();
    bench.is_waited(20).await;
    for _ in 0..19 {
        bench.passes(1).await;
    }
    assert!(!ran.is_finished());
    bench.passes(2).await;
    let ran = tokio::time::timeout(Duration::from_secs(20), ran).await;
    assert_eq!(ran.unwrap().unwrap().unwrap(), Outcome::Stopped);
    none_is_left(&bench);
}

/// REQ-DAEMON-014: an epic whose environments are still coming up is stopped at once, however it
/// is ended, and what came up is closed.
#[tokio::test(flavor = "multi_thread")]
async fn a_bring_up_that_hangs_is_cut_short_and_leaves_nothing_open() {
    let count = |bench: &Bench, what: &str| {
        let log = bench.envs.log();
        log.iter().filter(|one| one.starts_with(what)).count()
    };
    for how in ["stop", "force", "drop"] {
        let bench = Bench::new(json!({
            "envs": [env("other", &[], json!({})), env("slow", &[], json!({}))],
        }));
        let _hangs = bench.envs.makes_wait();
        let running = bench.loads().await.unwrap();
        assert_eq!(count(&bench, "opened"), 0, "loading brings nothing up");
        let ran = tokio::spawn(running.clone().run(bench.told.clone()));
        until("one is up", || count(&bench, "opened other") == 1).await;
        match how {
            "stop" => running.stop(),
            "force" => running.force(),
            _ => ran.abort(),
        }
        let ran = tokio::time::timeout(Duration::from_secs(20), ran).await;
        match ran.unwrap() {
            Ok(ran) => assert_eq!(ran.unwrap(), Outcome::Stopped),
            Err(why) => assert!(how == "drop" && why.is_cancelled()),
        }
        until("all are closed", || count(&bench, "closed") == 2).await;
        assert_eq!(count(&bench, "opened"), 2, "{how}");
        assert_eq!(count(&bench, "opened slow"), 0);
        assert!(lock(&bench.kept.made).is_empty());
        assert!(!bench.launch.flow.at.join("cb").exists());
    }
}

/// One environment that cannot be had refuses the epic without waiting for another, and what came
/// up is closed.
#[tokio::test(flavor = "multi_thread")]
async fn a_bring_up_that_fails_closes_what_came_up() {
    let mut bench = Bench::new(json!({
        "agents": [agent("worker", json!(null))],
        "envs": [
            env("other", &[], json!({})), env("slow", &[], json!({})), env("lost", &[], json!({})),
        ],
    }));
    bench.launch.envs[2].1 = "nowhere".into();
    let _hangs = bench.envs.makes_wait();
    let running = bench.loads().await.unwrap();
    let ran = tokio::time::timeout(Duration::from_secs(20), running.run(bench.told.clone()));
    let why = ran.await.unwrap().unwrap_err();
    assert_eq!(
        (why.kind.as_str(), why.code),
        ("EnvConnectionError", Some(400))
    );
    let log = bench.envs.log();
    assert_eq!(
        log,
        [
            "opened work",
            "opened other-0",
            "closed other-0",
            "closed work"
        ]
    );
    assert!(lock(&bench.kept.made).is_empty());
    assert!(bench.agent.is_closed());
}

/// However a run ends, the agents it was given are closed: one that ran, and one refused as it was
/// loaded.
#[tokio::test(flavor = "multi_thread")]
async fn the_agents_a_run_was_given_are_closed() {
    let more = json!({"capabilities": ["SteeringAgentMixin"]});
    for (more, loads) in [(json!(null), true), (more, false)] {
        let bench = Bench::new(json!({"agents": [agent("worker", more)]}));
        let ran = bench.runs(|_| async { Ok(json!({"value": null})) }).await;
        assert_eq!(ran.is_ok(), loads, "{ran:?}");
        assert!(bench.agent.is_closed());
    }
}

/// REQ-DAEMON-014: one that does not close holds the end of a run up for thirty seconds at most.
#[tokio::test(flavor = "multi_thread")]
async fn an_environment_that_does_not_close_is_not_waited_for_without_end() {
    let bench = Bench::new(json!({
        "envs": [env("stuck", &[], json!({})), env("slow", &[], json!({}))],
    }));
    let _hangs = bench.envs.makes_wait();
    let running = bench.loads().await.unwrap();
    let ran = tokio::spawn(running.clone().run(bench.told.clone()));
    let up = || bench.envs.log().contains(&"opened stuck-0".to_owned());
    until("it is up", up).await;
    running.stop();
    bench.is_waited(30).await;
    bench.passes(29).await;
    assert!(!ran.is_finished());
    bench.passes(2).await;
    let ran = tokio::time::timeout(Duration::from_secs(20), ran).await;
    assert_eq!(ran.unwrap().unwrap().unwrap(), Outcome::Stopped);
    assert!(bench.envs.log().contains(&"closed work".to_owned()));
}

/// Waits, in the time of the machine, until something holds.
pub async fn until(what: &str, holds: impl Fn() -> bool) {
    let waits = async {
        while !holds() {
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
    };
    let waited = tokio::time::timeout(Duration::from_secs(20), waits).await;
    assert!(waited.is_ok(), "{what}");
}

/// REQ-DAEMON-014: whoever ran the epic went, before its worker took a call or as its flow ran,
/// and the worker goes by nothing it is told.
#[tokio::test(flavor = "multi_thread")]
async fn no_worker_is_left_of_a_run_that_was_dropped() {
    let bench = Bench::new(json!({}));
    let running = bench.loads().await.unwrap();
    let ran = tokio::spawn(running.run(bench.told.clone()));
    until("it started", || bench.launch.flow.at.join("cb").exists()).await;
    ran.abort();
    assert!(ran.await.unwrap_err().is_cancelled());
    bench.is_waited(20).await;
    bench.passes(19).await;
    assert!(bench.is_up());
    bench.passes(2).await;
    until("the worker is gone", || !bench.is_up()).await;
    until("no socket is left", || is_none_left(&bench)).await;
    // Written down once the worker, and its socket with it, is gone.
    let ended = || {
        lock(&bench.kept.made)
            .iter()
            .all(|one| one.ended().is_some())
    };
    until("its end is written down", ended).await;
    let ended: Vec<_> = lock(&bench.kept.made)
        .iter()
        .map(|one| one.ended())
        .collect();
    assert_eq!(ended, [Some(Ending::Stopped)]);

    let bench = Bench::with(
        json!({
            "agents": [agent("worker", json!(null))],
            "envs": [env("one", &["TemporaryClonedDirEnvMixin"], json!({}))],
        }),
        FakeAgent::new("Fake1", [Takes::Waits]),
    );
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let env = &call["envs"]["one"]["env"];
        let clone = json!({"env": env, "how": {"kind": "temp_clone", "id": "copy"}});
        wire.call("env.derive", clone).await?;
        let agent = &call["agents"]["worker"]["agent"];
        let session = wire.call("session.open", json!({"agent": agent})).await?;
        let turn = json!({
            "agent": agent, "session": session["session"], "prompt": "wait", "env": env,
            "default_env": call["default_env"]["env"],
        });
        wire.call("agent.run", turn).await
    });
    tokio::select! {
        _ = ran => panic!("it goes on until it is dropped"),
        () = until("a turn is under way", || !bench.agent.asked().is_empty()) => {}
    }
    let record = bench.record();
    let gone = "destroyed temp_clone copy-run-1".to_owned();
    until("what it made is let go of", || {
        bench.envs.log().contains(&gone)
    })
    .await;
    bench.is_waited(20).await;
    bench.passes(19).await;
    assert!(bench.is_up());
    bench.passes(2).await;
    until("its record is ended", || record.ended().is_some()).await;
    assert_eq!(record.ended(), Some(Ending::Stopped));
    assert!(!bench.is_up());
    assert_eq!(bench.agent.sessions().1, ["Fake1-1"]);
    until("no socket is left", || is_none_left(&bench)).await;
    let closed = |log: Vec<String>| log.iter().filter(|one| one.starts_with("closed")).count();
    until("its environments are closed", || {
        closed(bench.envs.log()) == 3
    })
    .await;
}

/// What a flow raised is told as it was, a refusal before the flow was called as one.
#[tokio::test(flavor = "multi_thread")]
async fn a_failure_is_told_by_what_it_is() {
    let refused = |kind: &str| Failure {
        code: Some(400),
        ..Failure::new(kind, "why")
    };
    let failed = |kind: &str| Ending::Failed(kind.to_owned());
    for (kind, called, why, ended) in [
        (
            ErrorKind::CapabilityMissing,
            false,
            refused("CapabilityMissing"),
            failed("CapabilityMissing"),
        ),
        (
            ErrorKind::CapabilityMissing,
            true,
            Failure::new("CapabilityMissing", "why"),
            failed("CapabilityMissing"),
        ),
        (
            ErrorKind::ParamsError,
            false,
            refused("ParamsError"),
            failed("ParamsError"),
        ),
        (
            ErrorKind::CostUnknown,
            true,
            refused("CostUnknown"),
            failed("CostUnknown"),
        ),
        (
            ErrorKind::CostExceeded,
            true,
            Failure::new("CostExceeded", "why"),
            Ending::Exceeded("CostExceeded".into()),
        ),
        (
            ErrorKind::InternalError,
            true,
            Failure::new("InternalError", "why"),
            failed(""),
        ),
    ] {
        let bench = Bench::new(json!({}));
        let spec = bench.launch.spec.clone();
        let ran = bench.runs(|wire: Wire| async move {
            if called {
                let call = wire.begins(&spec).await?;
                wire.ends(&call, false).await?;
            }
            Err(kind.fault("why"))
        });
        assert_eq!(ran.await.unwrap_err(), why);
        assert_eq!(bench.record().ended(), Some(ended));
    }
    // What a budget says of itself goes with it.
    let bench = Bench::new(json!({}));
    let mut why = crate::wire::flow::ErrorData::new(ErrorKind::DurationExceeded);
    why.own = Some(true);
    let ran = bench.runs(|_| async move { Err(why.fault("late")) });
    assert_eq!(ran.await.unwrap_err().fields["own"], Value::Bool(true));
}

/// A panic of the engine is one to whoever drives the run, which is not to take it for a failure
/// that has yet to be told of.
#[tokio::test(flavor = "multi_thread")]
async fn a_panic_of_the_engine_ends_the_run_as_a_panic() {
    let mut bench = Bench::new(json!({"envs": [env("one", &[], json!({}))]}));
    bench.launch.envs[0].1 = "panics".to_owned();
    let running = bench.loads().await.unwrap();
    let ran = tokio::spawn(running.run(bench.told.clone())).await;
    assert!(ran.unwrap_err().is_panic());
}

/// What a panic says may be anything of the user's, and what a flow fails with may be reported.
#[tokio::test]
async fn a_panic_on_the_way_says_nothing_of_what_it_was_over() {
    let why = away(|| -> () { panic!("over {}", "a secret") }).await;
    let why = why.unwrap_err();
    assert_eq!(why.kind, "InternalError");
    assert!(!why.message.contains("a secret"), "{why}");
}

/// A panic while the record is made has been reported by its hook, and the failure it ends the
/// epic with says so.
#[tokio::test(flavor = "multi_thread")]
async fn a_panic_over_the_record_is_told_of_once() {
    let mut bench = Bench::new(json!({}));
    bench.launch.task = "panics".to_owned();
    let ran = bench.runs(|_: Wire| async { panic!("its flow is never run") });
    let why = ran.await.unwrap_err();
    assert!(why.told, "{why}");
    assert!(!why.message.contains("over the record"), "{why}");
}

/// REQ-DAEMON-037: an epic whose journal cannot be made has a record all the same, which is told
/// of: what is done at the end of one that has a record is done of it too.
#[tokio::test(flavor = "multi_thread")]
async fn an_epic_whose_journal_cannot_be_made_is_told_of() {
    let mut bench = Bench::new(json!({"resumable": true}));
    bench.launch.task = "unjournaled".to_owned();
    let ran = bench.runs(|_: Wire| async { panic!("its flow is never run") });
    let why = ran.await.unwrap_err();
    assert!(why.message.contains("The journal of the epic"), "{why}");
    assert!(matches!(bench.record().ended(), Some(Ending::Failed(_))));
    let at = bench.record().path().to_string_lossy().into_owned();
    let began = ("began".to_owned(), at);
    assert!(bench.told.all().contains(&began));
}

//! What a flow hangs on its agents, called back in its worker.

use std::time::Duration;

use hmz_wire::flow::{Hook, Moment, Verdict};
use serde_json::{Map, json};

use super::agents::{EVERYTHING, kind};
use super::bench::{Bench, Wire, agent};
use crate::seam::agent::AgentDriver;
use crate::seam::fake::{FakeAgent, Takes};
use crate::session::lock;

/// REQ-FLOW-025: hung on every session of an agent, those open already too.
#[tokio::test(flavor = "multi_thread")]
async fn a_hook_is_fired_in_the_worker_and_fails_the_turn_it_fails_in() {
    let bench = Bench::with(
        json!({"agents": [agent("worker", json!({"capabilities": ["AskUserHookAgentMixin"]}))]}),
        FakeAgent::serving(
            "Fake1",
            &EVERYTHING,
            [
                Takes::Answers("a".into(), Default::default()),
                Takes::Fires(Moment::SessionEnd {}),
            ],
        ),
    );
    let spec = bench.launch.spec.clone();
    let wire = Wire::default().answers("hook.fire", |said| match &said["moment"]["hook"] {
        one if one == "pre_tool_use" => {
            assert_eq!(said["moment"]["tool"], "Bash");
            Ok(json!({"hook": "pre_tool_use", "block": true, "reason": "no"}))
        }
        one if one == "stop" => Ok(json!({"hook": "session_end"})),
        _ => Err(hmz_wire::flow::ErrorKind::ValueError.fault("the hook's own")),
    });
    let openings = bench.openings.clone();
    let ran = bench.runs_with(wire, |wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let worker = &call["agents"]["worker"]["agent"];
        let hang = |kind: &str, hung: bool| {
            let said = json!({"agent": worker, "hook": kind, "hung": hung});
            wire.call("agent.hook", said)
        };
        for ungranted in ["subagent_start", "subagent_stop", "permission_request"] {
            let why = kind(hang(ungranted, true)).await;
            assert_eq!(why, "CapabilityNotGranted", "{ungranted}");
        }
        let session = wire.opens(worker).await?;
        wire.turns(&call, (worker, &session), json!(null)).await?;
        hang("pre_tool_use", true).await?;
        hang("session_end", true).await?;
        hang("stop", true).await?;
        let hooks = lock(&openings)[0].hooks.clone();
        let me = {
            // Any session does: what is told of is the flow's own.
            let opened = lock(&openings)[0].clone();
            FakeAgent::new("Other", []).open(opened).await.unwrap()
        };
        let uses = || Moment::PreToolUse {
            tool: "Bash".into(),
            input: Map::new(),
        };
        let hook = hooks.get(Hook::PreToolUse).unwrap();
        let said = hook.fire(me.clone(), uses()).await.unwrap();
        assert_eq!(
            said,
            Verdict::PreToolUse {
                block: true,
                reason: "no".into()
            }
        );
        assert_eq!(wire.taken("hook.fire")[0]["session"], session);

        // One that fails stops the turn it is in, which fails with it.
        let turned = wire.turns(&call, (worker, &session), json!(null)).await;
        let why = turned.unwrap_err();
        assert_eq!(
            (why.kind(), why.message.as_str()),
            ("ValueError", "the hook's own")
        );

        hang("pre_tool_use", false).await?;
        assert!(hooks.get(Hook::PreToolUse).is_none());
        let later = wire.opens(worker).await?;
        wire.turns(&call, (worker, &later), json!(null)).await?;
        let kinds = lock(&openings)[1].hooks.kinds();
        assert!(kinds.contains(&Hook::Stop) && !kinds.contains(&Hook::PreToolUse));
        // An answer for another moment is none.
        let stop = hooks.get(Hook::Stop).unwrap();
        let said = stop
            .fire(
                me,
                Moment::Stop {
                    said: String::new(),
                    again: 0,
                },
            )
            .await;
        let why = said.unwrap_err();
        assert_eq!(why.kind, "FlowRuntimeError");
        assert_eq!(why.message, "a stop hook answered for another");
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// REQ-FLOW-025: what a hook failed with in a turn that was given up fails no other.
#[tokio::test(flavor = "multi_thread")]
async fn a_hook_that_failed_fails_no_turn_after_its_own() {
    let bench = Bench::with(
        json!({"agents": [agent("worker", json!(null))]}),
        FakeAgent::new("Fake1", [Takes::Waits]),
    );
    let spec = bench.launch.spec.clone();
    let wire = Wire::default().answers("hook.fire", |_| {
        Err(hmz_wire::flow::ErrorKind::ValueError.fault("the hook's own"))
    });
    let (openings, agents) = (bench.openings.clone(), bench.agent.clone());
    let ran = bench.runs_with(wire, |wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let worker = &call["agents"]["worker"]["agent"];
        let hang = json!({"agent": worker, "hook": "stop", "hung": true});
        wire.call("agent.hook", hang).await?;
        let session = wire.opens(worker).await?;
        let turn = json!({
            "agent": worker, "session": session, "prompt": "p",
            "default_env": call["default_env"]["env"],
        });
        let (turned, ()) = tokio::join!(wire.calls("turn", "agent.run", turn), async {
            while agents.asked().is_empty() {
                tokio::time::sleep(Duration::from_millis(5)).await;
            }
            wire.cancels("turn").await;
            let opened = lock(&openings)[0].clone();
            let hook = opened.hooks.get(Hook::Stop).unwrap();
            let me = FakeAgent::new("Other", []).open(opened).await.unwrap();
            let stop = Moment::Stop {
                said: String::new(),
                again: 0,
            };
            let failed = hook.fire(me, stop).await.unwrap_err();
            assert_eq!(failed.message, "the hook's own");
        });
        turned.unwrap_err();
        let mut next = wire.turns(&call, (worker, &session), json!(null)).await;
        while next.as_ref().is_err_and(|one| one.kind() == "SessionError") {
            tokio::time::sleep(Duration::from_millis(5)).await;
            next = wire.turns(&call, (worker, &session), json!(null)).await;
        }
        next?;
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// REQ-FLOW-025: nor the one under way, where the moment was of a turn before it.
#[tokio::test(flavor = "multi_thread")]
async fn a_hook_that_fails_late_stops_no_turn_under_way() {
    let steers = json!({"capabilities": ["SteeringAgentMixin"]});
    let bench = Bench::with(
        json!({"agents": [agent("worker", steers)]}),
        FakeAgent::serving(
            "Fake1",
            &EVERYTHING,
            [Takes::Answers("a".into(), Default::default()), Takes::Waits],
        ),
    );
    let spec = bench.launch.spec.clone();
    let wire = Wire::default().answers("hook.fire", |_| {
        Err(hmz_wire::flow::ErrorKind::ValueError.fault("the hook's own"))
    });
    let (openings, agents) = (bench.openings.clone(), bench.agent.clone());
    let ran = bench.runs_with(wire, |wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let worker = &call["agents"]["worker"]["agent"];
        let hang = json!({"agent": worker, "hook": "notification", "hung": true});
        wire.call("agent.hook", hang).await?;
        let session = wire.opens(worker).await?;
        wire.turns(&call, (worker, &session), json!(null)).await?;
        let (turned, ()) =
            tokio::join!(wire.turns(&call, (worker, &session), json!(null)), async {
                while agents.asked().len() < 2 {
                    tokio::time::sleep(Duration::from_millis(5)).await;
                }
                let opened = lock(&openings)[0].clone();
                let hook = opened.hooks.get(Hook::Notification).unwrap();
                let me = FakeAgent::new("Other", []).open(opened).await.unwrap();
                let late = Moment::Notification {
                    message: "of the first turn".into(),
                };
                let failed = hook.fire(me, late).await;
                assert_eq!(failed.unwrap_err().message, "the hook's own");
                let on = json!({
                    "agent": worker, "session": session, "prompt": "on", "queued": true,
                });
                wire.call("agent.steer", on).await.unwrap();
            });
        assert_eq!(turned?["text"], "on");
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// REQ-FLOW-025: how long a moment is held by a hook that does not return.
#[tokio::test(flavor = "multi_thread")]
async fn a_hook_that_does_not_return_is_given_up_after_fifteen_minutes() {
    let bench = Bench::with(
        json!({"agents": [agent("worker", json!(null))]}),
        FakeAgent::new("Fake1", []),
    );
    let spec = bench.launch.spec.clone();
    let (openings, clock) = (bench.openings.clone(), bench.clock.clone());
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let worker = &call["agents"]["worker"]["agent"];
        for hook in ["notification", "stop"] {
            let hang = json!({"agent": worker, "hook": hook, "hung": true});
            wire.call("agent.hook", hang).await?;
        }
        let session = wire.opens(worker).await?;
        wire.turns(&call, (worker, &session), json!(null)).await?;
        let opened = lock(&openings)[0].clone();
        let hooks = opened.hooks.clone();
        let me = FakeAgent::new("Other", []).open(opened).await.unwrap();
        let fires = |moment: Moment| {
            let hook = hooks.get(moment.hook()).unwrap();
            let me = me.clone();
            tokio::spawn(async move { hook.fire(me, moment).await })
        };
        let notes = fires(Moment::Notification {
            message: "m".into(),
        });
        let stops = fires(Moment::Stop {
            said: String::new(),
            again: 0,
        });
        while wire.taken("hook.fire").len() < 2 {
            tokio::time::sleep(Duration::from_millis(5)).await;
        }
        clock.passes(Duration::from_secs(899));
        tokio::time::sleep(Duration::from_millis(50)).await;
        assert!(!notes.is_finished());
        clock.passes(Duration::from_secs(2));
        assert_eq!(notes.await.unwrap().unwrap(), Verdict::Notification {});
        wire.takes("rpc.cancel").await;
        assert_eq!(wire.taken("rpc.cancel").len(), 1);
        assert!(!stops.is_finished());
        stops.abort();
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

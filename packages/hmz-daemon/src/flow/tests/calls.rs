//! The tree of calls: what one may be handed, how deep it goes, what it may spend, and what its
//! end lets go of.

use std::time::Duration;

use serde_json::{Value, json};

use super::bench::{Bench, Wire, agent, env, spec};
use crate::seam::fake::{FakeAgent, Takes};
use crate::seam::money::{Budget, Counting, Limit, Usage};
use crate::seam::record::Ending;
use crate::seam::run::Outcome;

/// What `call.begin` is said for a flow called with little.
fn begins(parent: &Value, flow: Value, more: Value) -> Value {
    let mut whole = json!({
        "parent": parent["call"], "flow": spec(flow), "task": "part", "digest": "d",
        "agents": {}, "envs": {}, "pools": {}, "default_env": parent["default_env"]["env"],
    });
    if let Value::Object(more) = more {
        for (key, value) in more {
            whole[key] = value;
        }
    }
    whole
}

/// REQ-FLOW-020, REQ-FLOW-021.
#[tokio::test(flavor = "multi_thread")]
async fn a_subflow_is_a_call_of_its_own_until_it_ends() {
    let bench = Bench::new(json!({}));
    let spec = bench.launch.spec.clone();
    let running = bench.loads().await.unwrap();
    let live = running.clone();
    let ran = bench.drives(running, Wire::default(), |wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let sub = json!({"ref": "local/part:SUB", "name": "part"});
        let sub = wire
            .call("call.begin", begins(&top, sub, json!({})))
            .await?;
        let at = json!({"call": sub["call"], "done": 2.0, "total": 8.0});
        wire.call("call.progress", at).await?;
        wire.call("call.progress", json!({"call": sub["call"], "done": 4.0}))
            .await?;
        let calls = live.calls();
        assert_eq!(calls.len(), 2);
        assert_eq!((calls[0].name.as_str(), calls[0].depth), ("top", 1));
        assert_eq!((calls[0].parent.as_ref(), calls[0].done), (None, None));
        assert_eq!((calls[1].name.as_str(), calls[1].depth), ("part", 2));
        assert_eq!(calls[1].canonical, "local/part:SUB");
        assert_eq!(calls[1].parent.as_deref(), top["call"].as_str());
        assert_eq!((calls[1].done, calls[1].total), (Some(4.0), Some(8.0)));
        wire.ends(&sub, false).await?;
        assert_eq!(live.calls().len(), 1);
        let why = wire.ends(&sub, true).await.unwrap_err();
        assert_eq!(why.kind(), "Conflict");
        // Nothing more is called in a call that is over.
        let last = begins(&sub, json!({"ref": "local/last:X"}), json!({}));
        let why = wire.call("call.begin", last).await.unwrap_err();
        assert_eq!(why.kind(), "FlowCancelled");
        assert_eq!(why.message, "local/last:X: local/part:SUB has ended");
        wire.ends(&top, true).await?;
        Ok(json!({"value": 1}))
    });
    ran.await.unwrap();
    let called = bench.record().calls();
    assert_eq!(called.len(), 1);
    assert_eq!(called[0].ended(), Some(Ending::Failed(String::new())));
}

#[tokio::test(flavor = "multi_thread")]
async fn flows_called_too_deep_are_refused() {
    let bench = Bench::new(json!({}));
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let mut at = wire.begins(&spec).await?;
        for _ in 1..64 {
            at = wire
                .call("call.begin", begins(&at, json!({}), json!({})))
                .await?;
        }
        let why = wire
            .call("call.begin", begins(&at, json!({}), json!({})))
            .await;
        let why = why.unwrap_err();
        assert_eq!(why.kind(), "FlowDepthExceeded");
        assert_eq!(
            why.message,
            "local/top:FLOW: flows are called 65 deep, and 64 is the most"
        );
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// What a caller was granted is the most a callee may be handed.
#[tokio::test(flavor = "multi_thread")]
async fn a_callee_is_handed_no_more_than_its_caller_holds() {
    let bench = Bench::with(
        json!({
            "agents": [agent("worker", json!(null))],
            "envs": [env("here", &["ShellEnvMixin"], json!({"local": true}))],
        }),
        FakeAgent::serving("Fake1", &["steering"], []),
    );
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let (worker, here) = (
            &top["agents"]["worker"]["agent"],
            &top["envs"]["here"]["env"],
        );
        let refused = async |flow: Value, more: Value| {
            let why = wire
                .call("call.begin", begins(&top, flow, more))
                .await
                .unwrap_err();
            (why.kind().to_owned(), why.message)
        };
        let is = |kind: &str, why: &str| (kind.to_owned(), format!("local/top:FLOW: {why}"));
        let steers =
            json!({"agents": [agent("a", json!({"capabilities": ["SteeringAgentMixin"]}))]});
        let given = json!({"agents": {"a": worker}});
        let (kind, why) = refused(steers, given.clone()).await;
        assert_eq!(kind, "CapabilityMissing", "{why}");
        let full = json!({"preset": "danger-full-access", "network": true, "granular": []});
        let wider = json!({"agents": [agent("a", json!({"permission": full}))]});
        assert_eq!(refused(wider, given.clone()).await.0, "PermissionTooNarrow");
        let other = json!({"agents": [agent("a", json!({"harness": "codex"}))]});
        assert_eq!(refused(other, given.clone()).await.0, "HarnessMismatch");
        let one = json!({"agents": [agent("a", json!(null))]});
        assert_eq!(
            refused(one.clone(), json!({})).await,
            is("MissingRole", "no agent was given for 'a'")
        );
        assert_eq!(
            refused(one.clone(), json!({"agents": {"a": here}})).await.0,
            "RequirementError"
        );
        let many = json!({"agents": [
            agent("a", json!({"multiple": true})),
            agent("extra", json!({"required": false})),
        ]});
        assert_eq!(
            refused(many.clone(), given.clone()).await,
            is(
                "RequirementError",
                "'a' expects a sequence of agents, not <agent worker: fake/model>"
            )
        );
        let files = json!({"envs": [env("e", &["FilesEnvMixin"], json!({}))]});
        assert_eq!(
            refused(files, json!({"envs": {"e": here}})).await,
            is(
                "CapabilityMissing",
                "'e' needs FilesEnvMixin, which the environment given was not granted"
            )
        );

        // Each of several is one of its own.
        let both = json!({"agents": {"a": [worker, worker]}});
        let sub = wire.call("call.begin", begins(&top, many, both)).await?;
        let handed = sub["agents"]["a"].as_array().unwrap();
        assert_eq!(
            (&handed[0]["role"], &handed[1]["role"]),
            (&json!("a[0]"), &json!("a[1]"))
        );
        assert_ne!(handed[0]["agent"], handed[1]["agent"]);
        // A role left out that need not be filled is not there.
        assert!(sub["agents"].get("extra").is_none());
        // What one call was handed is no other's to use once it is over.
        wire.ends(&sub, true).await?;
        let session = json!({"agent": handed[0]["agent"]});
        let why = wire.call("session.open", session).await.unwrap_err();
        assert_eq!(why.kind(), "FlowCancelled");
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// REQ-FLOW-030: a subflow that goes on after its caller.
#[tokio::test(flavor = "multi_thread")]
async fn what_a_call_made_goes_once_every_call_under_it_is_over() {
    let bench = Bench::new(json!({
        "envs": [env("one", &["TemporaryClonedDirEnvMixin", "ShellEnvMixin"], json!({}))],
    }));
    let spec = bench.launch.spec.clone();
    let envs = bench.envs.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let how = json!({"kind": "temp_clone", "id": "copy"});
        let clone = json!({"env": top["envs"]["one"]["env"], "how": how});
        let clone = wire.call("env.derive", clone).await?;
        assert!(
            clone["chain"]
                .as_str()
                .unwrap()
                .ends_with("#temp_clone(copy)")
        );
        let sub = json!({"envs": [env("e", &["ShellEnvMixin"], json!({}))]});
        let given = json!({"envs": {"e": clone["env"]}});
        let sub = wire.call("call.begin", begins(&top, sub, given)).await?;
        let works = "touch begun; while test ! -e go; do sleep 0.02; done";
        let works = json!({"env": sub["envs"]["e"]["env"], "argv": ["/bin/sh", "-c", works]});
        let at = std::path::PathBuf::from(clone["workdir"].as_str().unwrap());
        let gone = "destroyed temp_clone copy".to_owned();
        let (worked, ()) = tokio::join!(wire.call("env.exec", works), async {
            while !at.join("begun").exists() {
                tokio::time::sleep(Duration::from_millis(5)).await;
            }
            wire.ends(&top, true).await.unwrap();
            assert!(!envs.log().contains(&gone));
            std::fs::write(at.join("go"), "").unwrap();
        });
        assert_eq!(worked?["returncode"], 0);
        let late = json!({"env": top["envs"]["one"]["env"], "argv": ["true"]});
        let why = wire.call("env.exec", late).await.unwrap_err();
        assert_eq!(why.kind(), "FlowCancelled");
        wire.ends(&sub, true).await?;
        assert!(envs.log().contains(&gone));
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// REQ-FLOW-030, REQ-FLOW-017: a slow release, and the end of a call given up.
#[tokio::test(flavor = "multi_thread")]
async fn the_end_of_a_call_waits_for_what_it_made_thirty_seconds_at_most() {
    let bench = Bench::new(json!({
        "envs": [env("one", &["ScratchDirEnvMixin"], json!({}))],
    }));
    let spec = bench.launch.spec.clone();
    let (envs, clock) = (bench.envs.clone(), bench.clock.clone());
    let ran = bench.runs(|wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let sub = json!({"envs": [env("one", &["ScratchDirEnvMixin"], json!({}))]});
        let given = json!({"envs": {"one": top["envs"]["one"]["env"]}});
        let sub = wire.call("call.begin", begins(&top, sub, given)).await?;
        let scratch = async |call: &Value, id: &str| {
            let how = json!({"kind": "scratch", "id": id});
            let made = json!({"env": call["envs"]["one"]["env"], "how": how});
            wire.call("env.derive", made).await.unwrap();
        };
        scratch(&sub, "slow").await;
        scratch(&top, "slower").await;
        let holds = envs.holds();
        let (ended, ()) = tokio::join!(wire.ends(&sub, true), async {
            tokio::time::sleep(Duration::from_millis(100)).await;
            clock.passes(Duration::from_secs(31));
        });
        ended?;
        assert!(!envs.log().contains(&"destroyed scratch slow".to_owned()));
        // Given up, it is answered, and what it lets go of goes all the same.
        let end = json!({"call": top["call"], "ok": true});
        let (ended, ()) = tokio::join!(wire.calls("ends", "call.end", end), async {
            tokio::time::sleep(Duration::from_millis(100)).await;
            wire.cancels("ends").await;
        });
        assert_eq!(ended.unwrap_err().kind(), "Cancelled");
        holds.cancel();
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    let log = bench.envs.log();
    for one in ["slow", "slower"] {
        assert!(log.contains(&format!("destroyed scratch {one}")), "{log:?}");
    }
}

fn limit<T>(most: T, graceful: bool) -> Option<Limit<T>> {
    Some(Limit { most, graceful })
}

/// REQ-FLOW-029.
#[tokio::test(flavor = "multi_thread")]
async fn a_deadline_passed_is_told_once_to_the_call_it_is_of() {
    let bench = Bench::new(json!({}));
    let spec = bench.launch.spec.clone();
    let clock = bench.clock.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let hard = json!({"duration": false, "cost": true, "output_tokens": true});
        let within = json!({"budget": {"duration": 60.0, "graceful": hard}});
        let sub = wire
            .call("call.begin", begins(&top, json!({}), within.clone()))
            .await?;
        // One around it whose own ends no later is the one told.
        let later = json!({"budget": {"duration": 90.0}});
        wire.call("call.begin", begins(&sub, json!({}), later))
            .await?;
        let status = wire
            .call("call.status", json!({"call": sub["call"]}))
            .await?;
        assert_eq!(status["budget"]["duration"], 60.0);
        assert_eq!(status["budget"]["graceful"]["duration"], false);
        tokio::time::sleep(Duration::from_millis(100)).await;
        clock.passes(Duration::from_secs(61));
        let said = wire.takes("call.expire").await;
        assert_eq!(said["call"], sub["call"]);
        assert_eq!(
            said["message"],
            "local/top:FLOW: its budget's duration is spent"
        );
        let check = wire.call("call.check", json!({"call": sub["call"]})).await;
        assert_eq!(check.unwrap_err().kind(), "DurationExceeded");
        wire.call("call.check", json!({"call": top["call"]}))
            .await?;
        clock.passes(Duration::from_secs(100));
        tokio::time::sleep(Duration::from_millis(50)).await;
        assert_eq!(wire.taken("call.expire").len(), 1);
        wire.ends(&sub, false).await?;
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    // The end of one that ran out of time says no fault of its own.
    assert_eq!(bench.record().calls()[0].ended(), Some(Ending::Stopped));
}

/// REQ-FLOW-029: a graceful deadline lets the turn under way end.
#[tokio::test(flavor = "multi_thread")]
async fn a_graceful_deadline_waits_for_the_turn_under_way() {
    let mut bench = Bench::with(
        json!({"agents": [agent("worker", json!({"capabilities": ["SteeringAgentMixin"]}))]}),
        FakeAgent::serving("Fake1", &["steering"], [Takes::Waits]),
    );
    bench.launch.budget = Budget {
        duration: limit(60.0, true),
        ..Budget::default()
    };
    let spec = bench.launch.spec.clone();
    let (agents, clock) = (bench.agent.clone(), bench.clock.clone());
    let ran = bench.runs(|wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let agent = &top["agents"]["worker"]["agent"];
        let session = wire.call("session.open", json!({"agent": agent})).await?;
        let session = &session["session"];
        let turn = json!({
            "agent": agent, "session": session, "prompt": "p",
            "default_env": top["default_env"]["env"],
        });
        let (answered, ()) = tokio::join!(wire.call("agent.run", turn.clone()), async {
            while agents.asked().is_empty() {
                tokio::time::sleep(Duration::from_millis(5)).await;
            }
            clock.passes(Duration::from_secs(61));
            tokio::time::sleep(Duration::from_millis(100)).await;
            assert!(wire.taken("call.expire").is_empty());
            let word = json!({
                "agent": agent, "session": session, "prompt": "enough", "queued": false,
            });
            wire.call("agent.steer", word).await.unwrap();
        });
        assert_eq!(answered?["text"], "enough");
        let said = wire.takes("call.expire").await;
        assert_eq!(said["call"], "c0");
        assert_eq!(
            said["message"],
            "local/top:FLOW: its budget's duration is spent"
        );
        let why = wire.call("agent.run", turn).await.unwrap_err();
        assert_eq!(why.kind(), "DurationExceeded");
        Err(why)
    });
    let why = ran.await.unwrap_err();
    assert_eq!((why.kind.as_str(), why.code), ("DurationExceeded", None));
    assert!(bench.agent.requests()[0].limits.deadline_graceful);
}

/// Every budget over a turn holds it, the least of what each leaves.
#[tokio::test(flavor = "multi_thread")]
async fn a_turn_is_held_to_every_budget_over_it() {
    let spends = |cost, output_tokens| {
        let spent = Usage {
            cost,
            output_tokens,
            ..Usage::default()
        };
        Takes::Answers("ok".into(), spent)
    };
    let mut bench = Bench::with(
        json!({"agents": [agent("worker", json!(null))]}),
        FakeAgent::new("Fake1", [spends(0.75, 10), spends(0.5, 5)]),
    );
    bench.launch.budget = Budget {
        cost: limit(1.0, false),
        output_tokens: limit(1000, true),
        ..Budget::default()
    };
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let worker = &top["agents"]["worker"]["agent"];
        let sub = json!({"agents": [agent("a", json!(null))]});
        let given = json!({"agents": {"a": worker}, "budget": {"output_tokens": 100}});
        let sub = wire.call("call.begin", begins(&top, sub, given)).await?;
        let turn = async |call: &Value, agent: &Value, budget: Value| {
            let session = wire.call("session.open", json!({"agent": agent})).await?;
            let mut turn = json!({
                "agent": agent, "session": session["session"], "prompt": "p",
                "default_env": call["default_env"]["env"],
            });
            if !budget.is_null() {
                turn["budget"] = budget;
            }
            wire.call("agent.run", turn).await
        };
        turn(&sub, &sub["agents"]["a"]["agent"], json!(null)).await?;
        turn(&top, worker, json!({"cost": 0.125})).await?;
        let status = wire
            .call("call.status", json!({"call": sub["call"]}))
            .await?;
        assert_eq!(status["usage"]["output_tokens"], 10);
        assert_eq!(status["budget"]["output_tokens"], 100);
        assert_eq!(status["usage"]["cost"], 0.75);
        let why = turn(&top, worker, json!(null)).await.unwrap_err();
        assert_eq!(why.kind(), "CostExceeded");
        assert_eq!(why.message, "local/top:FLOW: its budget's cost is spent");
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    let asked = bench.agent.requests();
    assert_eq!(asked.len(), 2);
    assert_eq!(asked[0].limits.cost, Some(1.0));
    assert_eq!(asked[0].limits.output_tokens, Some(100));
    assert!(!asked[0].limits.cost_graceful && asked[0].limits.output_tokens_graceful);
    assert_eq!(asked[1].limits.cost, Some(0.125));
    assert_eq!(asked[1].limits.output_tokens, Some(990));
}

/// A turn is held to what is known of its own spending, and to nothing a turn before it spent
/// under no limit.
#[tokio::test(flavor = "multi_thread")]
async fn a_cost_is_not_uncounted_for_what_no_limit_was_over() {
    let spent = |counting| Usage {
        cost: 0.5,
        output_tokens: 1,
        counting,
        ..Usage::default()
    };
    let turns = [Counting::Unknown, Counting::Exact, Counting::Unknown];
    let turns = turns.map(|one| Takes::Answers("ok".into(), spent(one)));
    let flow = json!({"agents": [agent("worker", json!(null))]});
    let mut bench = Bench::with(flow, FakeAgent::new("Fake1", turns));
    bench.launch.strictly_capped = true;
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let agent = &top["agents"]["worker"]["agent"];
        let session = wire.opens(agent).await?;
        let capped = json!({"budget": {"cost": 1.0}});
        for (more, fails) in [(json!({}), false), (capped.clone(), false), (capped, true)] {
            let answered = wire.turns(&top, (agent, &session), more).await;
            assert_eq!(answered.is_err(), fails, "{answered:?}");
        }
        Ok(json!({"value": null}))
    });
    assert_eq!(ran.await.unwrap(), Outcome::Done(Value::Null));
}

/// A finite cost no spend could be counted against refuses the epic, whatever the flow made of
/// it.
#[tokio::test(flavor = "multi_thread")]
async fn a_cost_that_cannot_be_counted_ends_a_strictly_capped_epic() {
    let unknown = Usage {
        cost: 0.0,
        output_tokens: 1,
        counting: Counting::Unknown,
        ..Usage::default()
    };
    let turns = || [Takes::Answers("ok".into(), unknown)];
    let flow = json!({"agents": [agent("worker", json!(null))]});
    for strict in [true, false] {
        let mut bench = Bench::with(flow.clone(), FakeAgent::new("Fake1", turns()));
        bench.launch.strictly_capped = strict;
        bench.launch.budget.cost = limit(2.5, true);
        let spec = bench.launch.spec.clone();
        let ran = bench.runs(|wire: Wire| async move {
            let top = wire.begins(&spec).await?;
            let agent = &top["agents"]["worker"]["agent"];
            let session = wire.call("session.open", json!({"agent": agent})).await?;
            let turn = json!({
                "agent": agent, "session": session["session"], "prompt": "p",
                "default_env": top["default_env"]["env"],
            });
            let answered = wire.call("agent.run", turn).await;
            assert_eq!(answered.is_err(), strict);
            Ok(json!({"value": null}))
        });
        let ran = ran.await;
        if strict {
            let why = ran.unwrap_err();
            assert_eq!((why.kind.as_str(), why.code), ("CostUnknown", Some(400)));
            assert_eq!(
                why.message,
                "worker: what its turn spent cannot be counted, so cost=2.5 cannot hold it"
            );
        } else {
            assert_eq!(ran.unwrap(), Outcome::Done(Value::Null));
        }
        let usage = bench.record().lines().pop().unwrap().1;
        assert!(usage.get("cost").is_none(), "{usage:?}");
    }
}

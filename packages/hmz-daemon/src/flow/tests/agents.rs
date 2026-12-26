//! Agents and their sessions: opened, forked, carried on, narrowed, and called back from.

use std::time::Duration;

use hmz_wire::flow::{Hook, Moment, Verdict};
use serde_json::{Map, Value, json};

use super::bench::{Bench, Wire, agent, env};
use crate::seam::Failure;
use crate::seam::agent::AgentDriver;
use crate::seam::fake::{FakeAgent, Takes};
use crate::session::lock;

const EVERYTHING: [&str; 7] = [
    "fork",
    "steering",
    "goal-command",
    "memory",
    "permission-request-hook",
    "ask-user-hook",
    "subagent-stop-hook",
];

async fn kind(said: impl Future<Output = super::bench::Said>) -> String {
    said.await.unwrap_err().kind().to_owned()
}

/// A session is one of its agent's, takes one turn at a time, and forks where it is.
#[tokio::test(flavor = "multi_thread")]
async fn sessions_are_opened_forked_and_closed() {
    let forks = json!({"capabilities": ["ForkInPlaceAgentMixin"]});
    let bench = Bench::with(
        json!({"agents": [agent("one", forks), agent("two", json!(null))]}),
        FakeAgent::serving("Fake1", &EVERYTHING, []),
    );
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let (one, two) = (
            &call["agents"]["one"]["agent"],
            &call["agents"]["two"]["agent"],
        );
        let first = wire.opens(one).await?;
        let fork = |of: &Value| json!({"agent": one, "fork_of": of});
        // Nothing to branch from yet.
        assert_eq!(
            kind(wire.call("session.open", fork(&first))).await,
            "SessionError"
        );
        let ungranted = json!({"agent": two, "fork_of": first});
        assert_eq!(
            kind(wire.call("session.open", ungranted)).await,
            "CapabilityNotGranted"
        );
        assert_eq!(
            kind(wire.turns(&call, (two, &first), json!(null))).await,
            "SessionError"
        );
        wire.turns(&call, (one, &first), json!(null)).await?;
        let forked = wire.call("session.open", fork(&first)).await?["session"].clone();
        let stale = wire.call("session.open", fork(&first)).await?["session"].clone();
        wire.turns(&call, (one, &forked), json!(null)).await?;
        wire.turns(&call, (one, &first), json!(null)).await?;
        let why = wire
            .turns(&call, (one, &stale), json!(null))
            .await
            .unwrap_err();
        assert_eq!(why.kind(), "SessionError");
        assert!(why.message.contains("has taken a turn since"), "{why:?}");
        let status = wire.call("session.status", json!({"session": forked}));
        assert_eq!(status.await?["usage"]["output_tokens"], 0);
        for _ in 0..2 {
            wire.call("session.close", json!({"session": first}))
                .await?;
        }
        assert_eq!(
            kind(wire.turns(&call, (one, &first), json!(null))).await,
            "SessionError"
        );
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    let openings = lock(&bench.openings);
    assert_eq!(openings.len(), 2);
    let of = openings[1]
        .fork_of
        .as_ref()
        .and_then(|one| one.id())
        .unwrap();
    assert_eq!(of, "Fake1-1");
    let mut closed = bench.agent.sessions().1;
    closed.sort();
    assert_eq!(closed, ["Fake1-1", "Fake1-2"]);
}

/// What a session was opened with: what its role was granted, and what the flow brings.
#[tokio::test(flavor = "multi_thread")]
async fn a_session_is_opened_with_what_its_role_is_granted() {
    let tools = json!([
        {"name": "look", "about": "Looks.", "mode": "mcp", "takes": {"type": "object"}},
        {"name": "ship", "about": "Ships.", "mode": "cli"},
    ]);
    let role = json!({
        "tools": tools, "skills": ["own", "own"], "capabilities": ["MemoryAgentMixin"],
    });
    let bench = Bench::with(
        json!({"agents": [agent("worker", role)]}),
        FakeAgent::serving("Fake1", &EVERYTHING, []),
    );
    let skill = bench.launch.flow.at.join("skills/own");
    std::fs::create_dir_all(&skill).unwrap();
    std::fs::write(skill.join("SKILL.md"), "---\nname: own\n---\n").unwrap();
    let mut spec = bench.launch.spec.clone();
    spec.at = bench.launch.flow.at.to_string_lossy().into_owned();
    let wire = Wire::default()
        .answers("tool.call", |said| {
            assert_eq!(said["arguments"], json!({"at": 1}));
            Ok(json!({"text": "seen", "failed": false}))
        })
        .answers("cli.run", |said| {
            assert_eq!(said["argv"], json!(["now"]));
            Ok(json!({"code": 4, "out": "o", "err": "e"}))
        });
    let openings = bench.openings.clone();
    let ran = bench.runs_with(wire, |wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let worker = &call["agents"]["worker"]["agent"];
        assert_eq!(call["agents"]["worker"]["skills"], json!(["own", "own"]));
        let read_only = json!({"preset": "read-only", "network": false, "granular": []});
        let derived = |permission: Value, skills: Value| {
            let said = json!({"agent": worker, "permission": permission, "skills": skills});
            wire.call("agent.derive", said)
        };
        let less = derived(read_only, json!([])).await?;
        assert_eq!(less["permission"]["preset"], "read-only");
        let full = json!({"preset": "danger-full-access", "network": true, "granular": []});
        assert_eq!(
            kind(derived(full, json!(null))).await,
            "CapabilityNotGranted"
        );
        assert_eq!(
            kind(derived(json!(null), json!(["other"]))).await,
            "CapabilityNotGranted"
        );
        let session = wire.opens(worker).await?;
        wire.turns(&call, (worker, &session), json!(null)).await?;
        let narrow = wire.opens(&less["agent"]).await?;
        // A session of an agent is one of every agent derived from it.
        wire.turns(&call, (worker, &narrow), json!(null)).await?;

        let opened = lock(&openings).clone();
        assert_eq!(opened[0].skills.len(), 1);
        assert_eq!(opened[0].skills[0].name, "own");
        assert_eq!(opened[0].skills[0].at, skill);
        assert!(opened[1].skills.is_empty());
        assert!(
            opened[0]
                .memory
                .as_ref()
                .unwrap()
                .ends_with("sessions/.memory/worker")
        );
        assert!(!opened[1].permission.network && opened[0].permission.network);
        let [look, ship] = &opened[0].tools[..] else {
            panic!("two tools")
        };
        assert_eq!((look.cli, ship.cli), (false, true));
        assert_eq!(look.parameters, json!({"type": "object"}));
        let seen = look.call.call(Map::from_iter([("at".into(), json!(1))]));
        let seen = seen.await.unwrap();
        assert_eq!((seen.out.as_str(), seen.status), ("seen", 0));
        let shipped = ship
            .call
            .call(Map::from_iter([("argv".into(), json!(["now"]))]));
        let shipped = shipped.await.unwrap();
        assert_eq!((shipped.out.as_str(), shipped.status), ("o", 4));
        assert_eq!(wire.taken("tool.call")[0]["session"], session);
        assert_eq!(wire.taken("cli.run")[0]["tool"], "ship");
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// REQ-FLOW-025: hung on every session of an agent, those open already too.
#[tokio::test(flavor = "multi_thread")]
async fn a_hook_is_fired_in_the_worker_and_fails_the_turn_it_fails_in() {
    let bench = Bench::with(
        json!({"agents": [agent("worker", json!({"capabilities": ["AskUserHookAgentMixin"]}))]}),
        FakeAgent::serving(
            "Fake1",
            &EVERYTHING,
            [Takes::Answers("a".into(), Default::default()), Takes::Waits],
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
    let (openings, agents) = (bench.openings.clone(), bench.agent.clone());
    let ran = bench.runs_with(wire, |wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let worker = &call["agents"]["worker"]["agent"];
        let hang = |kind: &str, hung: bool| {
            let said = json!({"agent": worker, "hook": kind, "hung": hung});
            wire.call("agent.hook", said)
        };
        assert_eq!(
            kind(hang("subagent_stop", true)).await,
            "CapabilityNotGranted"
        );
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
        let ends = hooks.get(Hook::SessionEnd).unwrap();
        let (turned, ()) =
            tokio::join!(wire.turns(&call, (worker, &session), json!(null)), async {
                while agents.asked().len() < 2 {
                    tokio::time::sleep(Duration::from_millis(5)).await;
                }
                let said = ends.fire(me.clone(), Moment::SessionEnd {}).await.unwrap();
                assert_eq!(said, Verdict::SessionEnd {});
            });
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
        assert_eq!(
            said.unwrap(),
            Verdict::Stop {
                block: false,
                reason: String::new()
            }
        );
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// A turn as it is asked for: its env, its harness's, its effort, its commands.
#[tokio::test(flavor = "multi_thread")]
async fn a_turn_works_where_and_how_it_is_asked_to() {
    let bench = Bench::with(
        json!({
            "agents": [agent("worker", json!({"capabilities": ["SteeringAgentMixin"]}))],
            "envs": [env("one", &["ShellEnvMixin"], json!({})), env("two", &["ShellEnvMixin"], json!({}))],
        }),
        FakeAgent::serving("Fake1", &EVERYTHING, []),
    );
    let spec = bench.launch.spec.clone();
    let openings = bench.openings.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let worker = &call["agents"]["worker"]["agent"];
        let at = |role: &str| &call["envs"][role]["env"];
        let session = wire.opens(worker).await?;
        let set = json!({"env": at("two"), "name": "A", "value": "b"});
        wire.call("env.setenv", set).await?;
        let how = json!({
            "env": at("one"), "harness_env": at("two"), "effort": "high",
            "output_schema": {"type": "object"},
        });
        wire.turns(&call, (worker, &session), how).await?;
        let placed = lock(&openings)[0].placement.wire.clone();
        assert!(placed.workdir.contains("/there/one-"), "{placed:?}");
        assert_eq!(placed.env.as_deref(), Some("one"));
        let harness = placed.harness.unwrap();
        assert!(harness.on.unwrap().workdir.contains("/there/two-"));
        let variables = serde_json::to_value(harness.env_vars).unwrap();
        assert_eq!(variables, json!({"A": "b"}));
        // Carried into another workdir of the same machine, it needs the grant.
        let moved = wire.turns(&call, (worker, &session), json!({"env": at("two")}));
        let why = moved.await.unwrap_err();
        assert_eq!(why.kind(), "CapabilityNotGranted");
        assert!(why.message.contains("ForkAgentMixin"), "{}", why.message);
        let goal = json!({"env": at("one"), "prompt": " /goal win"});
        assert_eq!(
            kind(wire.turns(&call, (worker, &session), goal)).await,
            "CapabilityNotGranted"
        );
        let goals = json!({"env": at("one"), "prompt": "/goals are"});
        wire.turns(&call, (worker, &session), goals).await?;
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    let asked = bench.agent.requests();
    assert_eq!(asked[0].effort.as_deref(), Some("high"));
    assert_eq!(asked[0].output_schema, Some(json!({"type": "object"})));
    assert_eq!(asked[1].prompt, "/goals are");
}

/// REQ-FLOW-033, and a steer that reaches the turn under way.
#[tokio::test(flavor = "multi_thread")]
async fn a_steer_reaches_the_turn_under_way_and_none_that_ended() {
    let bench = Bench::with(
        json!({"agents": [
            agent("worker", json!({"capabilities": ["SteeringAgentMixin"]})),
            agent("deaf", json!(null)),
        ]}),
        FakeAgent::serving("Fake1", &EVERYTHING, [Takes::Waits]),
    );
    let spec = bench.launch.spec.clone();
    let agents = bench.agent.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let worker = &call["agents"]["worker"]["agent"];
        let session = wire.opens(worker).await?;
        let steer = |agent: &Value, session: &Value| {
            let said = json!({
                "agent": agent, "session": session, "prompt": "left", "queued": true,
            });
            wire.call("agent.steer", said)
        };
        let deaf = &call["agents"]["deaf"]["agent"];
        let other = wire.opens(deaf).await?;
        assert_eq!(kind(steer(deaf, &other)).await, "CapabilityNotGranted");
        let why = steer(worker, &session).await.unwrap_err();
        assert_eq!(why.message, "worker: no turn is in flight to steer");
        let (turned, ()) =
            tokio::join!(wire.turns(&call, (worker, &session), json!(null)), async {
                while agents.asked().is_empty() {
                    tokio::time::sleep(Duration::from_millis(5)).await;
                }
                let again = wire.turns(&call, (worker, &session), json!(null));
                assert_eq!(kind(again).await, "SessionError");
                steer(worker, &session).await.unwrap();
            });
        assert_eq!(turned?["text"], "left");
        assert_eq!(kind(steer(worker, &session)).await, "SessionError");
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// REQ-FLOW-017: a turn given up is interrupted, and its session goes on.
#[tokio::test(flavor = "multi_thread")]
async fn a_turn_given_up_is_interrupted() {
    let bench = Bench::with(
        json!({"agents": [agent("worker", json!(null))]}),
        FakeAgent::new(
            "Fake1",
            [
                Takes::Waits,
                Takes::Fails(Failure::new("HarnessError", "no more")),
                Takes::Values(json!({"a": 1})),
            ],
        ),
    );
    let spec = bench.launch.spec.clone();
    let agents = bench.agent.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let worker = &call["agents"]["worker"]["agent"];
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
        });
        assert_eq!(turned.unwrap_err().kind(), "Cancelled");
        let mut why = wire.turns(&call, (worker, &session), json!(null)).await;
        // The one given up may still be ending.
        while why.as_ref().is_err_and(|one| one.kind() == "SessionError") {
            tokio::time::sleep(Duration::from_millis(5)).await;
            why = wire.turns(&call, (worker, &session), json!(null)).await;
        }
        assert_eq!(why.unwrap_err().kind(), "HarnessError");
        let valued = wire.turns(&call, (worker, &session), json!(null)).await?;
        assert_eq!(valued["text"], r#"{"a":1}"#);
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
            hook.fire(me, stop).await.unwrap();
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

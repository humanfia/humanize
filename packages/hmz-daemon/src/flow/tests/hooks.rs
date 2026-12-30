//! What a flow hangs on its agents, called back in its worker.

use std::time::Duration;

use crate::wire::flow::{Hook, Moment, Verdict};
use serde_json::{Map, json};

use super::agents::{EVERYTHING, kind};
use super::bench::{Bench, Wire, agent};
use super::ending::until;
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
        _ => Err(crate::wire::flow::ErrorKind::ValueError.fault("the hook's own")),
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
        Err(crate::wire::flow::ErrorKind::ValueError.fault("the hook's own"))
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
        Err(crate::wire::flow::ErrorKind::ValueError.fault("the hook's own"))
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

/// Every moment, and what a hook of it answers late.
fn moments() -> [(Moment, serde_json::Value); 10] {
    let tool = || ("Bash".to_owned(), Map::new());
    let ((tool, input), (asks, asked)) = (tool(), tool());
    let subagent = "helper".to_owned();
    let on = String::from("on");
    [
        (Moment::SessionStart {}, json!({"context": on})),
        (
            Moment::UserPromptSubmit { prompt: on.clone() },
            json!({"block": true, "reason": on, "context": ""}),
        ),
        (
            Moment::PreToolUse { tool, input },
            json!({"block": true, "reason": on}),
        ),
        (
            Moment::PermissionRequest {
                tool: asks,
                input: asked,
            },
            json!({"allow": false, "reason": on}),
        ),
        (
            Moment::Notification {
                message: on.clone(),
            },
            json!({}),
        ),
        (
            Moment::Stop {
                said: String::new(),
                again: 0,
            },
            json!({"block": true, "reason": on}),
        ),
        (Moment::SessionEnd {}, json!({})),
        (
            Moment::SubagentStart {
                subagent: subagent.clone(),
                task: on.clone(),
            },
            json!({"context": on}),
        ),
        (
            Moment::SubagentStop {
                subagent,
                said: String::new(),
            },
            json!({"block": true, "reason": on}),
        ),
        (
            Moment::AskUser {
                question: on.clone(),
                options: Vec::new(),
            },
            json!({"answer": on}),
        ),
    ]
}

/// The moments from inside a harness's own turn.
const WITHIN: [&str; 5] = [
    "pre_tool_use",
    "permission_request",
    "notification",
    "subagent_start",
    "subagent_stop",
];

/// REQ-FLOW-025: a moment from inside a harness's own turn is held for fifteen minutes by a hook
/// that does not return, and any other for as long as it takes, whose answer then counts.
/// REQ-FLOW-024: and meanwhile whatever the worker may ask of the daemon from a member that is no
/// coroutine is answered.
#[tokio::test(flavor = "multi_thread")]
async fn a_hook_that_does_not_return_is_given_up_after_fifteen_minutes() {
    let mixins = [
        "PermissionRequest",
        "SubagentStart",
        "SubagentStop",
        "AskUser",
    ];
    let mixins = mixins.map(|one| format!("{one}HookAgentMixin"));
    let serves = [&EVERYTHING[..], &["subagent-start-hook"]].concat();
    let bench = Bench::with(
        json!({"agents": [
            agent("worker", json!({"capabilities": mixins})),
            agent("user", json!({"outworlder": true})),
        ]}),
        FakeAgent::serving("Fake1", &serves, []),
    );
    let spec = bench.launch.spec.clone();
    let (openings, clock) = (bench.openings.clone(), bench.clock.clone());
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let worker = &call["agents"]["worker"]["agent"];
        for (moment, _) in moments() {
            let hang = json!({"agent": worker, "hook": moment.hook(), "hung": true});
            wire.call("agent.hook", hang).await?;
        }
        let session = wire.opens(worker).await?;
        let opened = loop {
            // It is opened with its first turn, or before.
            if let Some(one) = lock(&openings).first() {
                break one.clone();
            }
            let turn = wire.turns(&call, (worker, &session), json!(null));
            let _ = tokio::time::timeout(Duration::from_millis(200), turn).await;
        };
        let before = wire.taken("hook.fire").len();
        let hooks = opened.hooks.clone();
        let me = FakeAgent::new("Other", []).open(opened).await.unwrap();
        let mut fired = Vec::new();
        for (moment, late) in moments() {
            let kind = json!(moment.hook()).as_str().unwrap().to_owned();
            let (hook, me) = (hooks.get(moment.hook()).unwrap(), me.clone());
            let held = tokio::spawn(async move { hook.fire(me, moment).await });
            fired.push((kind, held, late));
        }
        while wire.taken("hook.fire").len() < before + 10 {
            tokio::time::sleep(Duration::from_millis(5)).await;
        }

        at_once(&wire, &call, &session).await;

        let lasting = Duration::from_secs(900);
        until("all five are waited for", || clock.waiting(lasting) == 5).await;
        clock.passes(Duration::from_secs(899));
        tokio::time::sleep(Duration::from_millis(50)).await;
        for (kind, held, _) in &fired {
            assert!(!held.is_finished(), "{kind}");
        }
        clock.passes(Duration::from_secs(2));
        let (within, others): (Vec<_>, Vec<_>) =
            fired.into_iter().partition(|one| WITHIN.contains(&&*one.0));
        assert_eq!((within.len(), others.len()), (5, 5));
        for (kind, held, _) in within {
            let said = json!(held.await.unwrap().unwrap());
            assert_eq!(said["hook"], json!(kind));
            assert_ne!(said["block"], true, "{said}");
            assert_ne!(said["reason"], "on", "{said}");
            assert_ne!(said["context"], "on", "{said}");
        }
        while wire.taken("rpc.cancel").len() < 5 {
            tokio::time::sleep(Duration::from_millis(5)).await;
        }

        clock.passes(Duration::from_secs(2400));
        tokio::time::sleep(Duration::from_millis(50)).await;
        assert_eq!(wire.taken("rpc.cancel").len(), 5);
        for (kind, held, late) in others {
            assert!(!held.is_finished(), "{kind}");
            let said = super::bench::over(json!({"hook": kind}), late);
            let is = |one: &serde_json::Value| one["moment"]["hook"] == json!(kind);
            wire.settles(is, Ok(said.clone())).await;
            assert_eq!(json!(held.await.unwrap().unwrap()), said);
        }
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// Makes every call the contract says is made from a member that is no coroutine, each answered
/// one way or the other, though calls to the worker wait for their answers.
async fn at_once(wire: &Wire, call: &serde_json::Value, session: &serde_json::Value) {
    let contract = include_str!("../../../../../protocol/flow/openrpc.json");
    let contract: serde_json::Value = serde_json::from_str(contract).unwrap();
    let methods = contract["methods"].as_array().unwrap().iter();
    let methods: Vec<_> = methods.filter(|one| one["x-sync"] == true).collect();
    assert!(methods.len() > 15);
    let (id, worker) = (&call["call"], &call["agents"]["worker"]["agent"]);
    let sha256 = "5feceb66ffc86f38d952786c6d696c79c2dbc239dd4e91b46729d73a27fb57e9";
    for method in methods {
        let name = method["name"].as_str().unwrap();
        let said = match name {
            "blob.create" => json!({"size": 1, "sha256": sha256}),
            "blob.write" => json!({"blob": "b", "offset": 0, "data": "MA=="}),
            "blob.read" => json!({"blob": "b", "offset": 0, "length": 1}),
            "blob.close" => json!({"blob": "b"}),
            "flow.resolve" => json!({"ref": "nowhere", "from": null}),
            "driver.get" => json!({"type": "harness", "id": "nobody"}),
            "call.status" => json!({"call": id}),
            "call.progress" => json!({"call": id, "done": 1}),
            "state.set" => json!({"call": id, "key": "k", "value": "1"}),
            "state.delete" => json!({"call": id, "key": "k"}),
            "artifact.add" => json!({"call": id, "name": "a", "data": "MA=="}),
            "agent.derive" => json!({"agent": worker, "permission": null, "skills": null}),
            "agent.hook" => json!({"agent": worker, "hook": "stop", "hung": true}),
            "session.status" => json!({"session": session}),
            "session.keep" => json!({"call": id, "session": session}),
            "env.status" => json!({"env": call["default_env"]["env"]}),
            "env.amount" => json!({"env": call["default_env"]["env"], "of": "gpu_count"}),
            "outworlder.status" => json!({"outworlder": call["agents"]["user"]["outworlder"]}),
            other => panic!("{other} is not called here"),
        };
        let answered = tokio::time::timeout(Duration::from_secs(10), wire.call(name, said)).await;
        let answered = answered.unwrap_or_else(|_| panic!("{name} waits for a hook"));
        // None is refused for how it is asked.
        assert!(!answered.is_err_and(|why| why.code == -32602), "{name}");
    }
}

/// REQ-FLOW-019, REQ-FLOW-025: what a hook raised is told apart by the turn it fails.
#[tokio::test(flavor = "multi_thread")]
async fn a_turn_fails_with_the_very_exception_of_its_hook() {
    let bench = Bench::with(
        json!({"agents": [agent("worker", json!(null))]}),
        FakeAgent::new("Fake1", [Takes::Fires(Moment::SessionEnd {})]),
    );
    let spec = bench.launch.spec.clone();
    let wire = Wire::default().answers("hook.fire", |_| {
        let mut why = crate::wire::flow::ErrorKind::Raised.fault("my own");
        why.data = Some(json!({"kind": "Raised", "raised": "7", "type": "demo.Stuck"}));
        Err(why)
    });
    let ran = bench.runs_with(wire, |wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let worker = &call["agents"]["worker"]["agent"];
        let hang = json!({"agent": worker, "hook": "session_end", "hung": true});
        wire.call("agent.hook", hang).await?;
        let session = wire.opens(worker).await?;
        let turned = wire.turns(&call, (worker, &session), json!(null)).await;
        let why = turned.unwrap_err();
        assert_eq!((why.kind(), &*why.message), ("Raised", "my own"));
        assert_eq!(why.data.unwrap()["raised"], "7");
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// REQ-FLOW-030: what a flow hung on the end of a session is over before its call has ended.
#[tokio::test(flavor = "multi_thread")]
async fn a_call_has_ended_once_what_hears_its_sessions_end_answered() {
    let bench = Bench::with(
        json!({"agents": [agent("worker", json!(null))]}),
        FakeAgent::new("Fake1", []),
    );
    bench.agent.tells_its_end();
    let spec = bench.launch.spec.clone();
    let heard = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false));
    let hears = heard.clone();
    let wire = Wire::default().answers("hook.fire", move |said| {
        assert_eq!(said["moment"]["hook"], "session_end");
        std::thread::sleep(Duration::from_millis(500));
        hears.store(true, std::sync::atomic::Ordering::SeqCst);
        Ok(json!({"hook": "session_end"}))
    });
    let ran = bench.runs_with(wire, |wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let worker = &call["agents"]["worker"]["agent"];
        let hang = json!({"agent": worker, "hook": "session_end", "hung": true});
        wire.call("agent.hook", hang).await?;
        let session = wire.opens(worker).await?;
        wire.turns(&call, (worker, &session), json!(null)).await?;
        wire.ends(&call, true).await?;
        assert!(heard.load(std::sync::atomic::Ordering::SeqCst));
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

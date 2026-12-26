//! Agents and their sessions: opened, forked, carried on, narrowed, and called back from.

use std::sync::atomic::Ordering;
use std::time::Duration;

use serde_json::{Map, Value, json};
use tokio_util::sync::CancellationToken;

use super::bench::{Bench, Wire, agent, env};
use crate::seam::Failure;
use crate::seam::fake::{FakeAgent, Takes};
use crate::session::lock;

pub const EVERYTHING: [&str; 7] = [
    "fork",
    "steering",
    "goal-command",
    "memory",
    "permission-request-hook",
    "ask-user-hook",
    "subagent-stop-hook",
];

pub async fn kind(said: impl Future<Output = super::bench::Said>) -> String {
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

/// The skills an install fetched are read from the flow, by what named them, and are none of its
/// own.
#[tokio::test]
async fn what_an_install_fetched_is_fetched_no_more() {
    let root = tempfile::tempdir().unwrap();
    let (flow, cache) = (root.path().join("flow"), root.path().join("cache"));
    for name in ["own", "theirs"] {
        let at = flow.join("skills").join(name);
        std::fs::create_dir_all(&at).unwrap();
        std::fs::write(at.join("SKILL.md"), "---\n---\n").unwrap();
    }
    // Nothing is ever there to be fetched.
    let url = "file:///nowhere/skills";
    let record = json!({"skills": {url: ["theirs"]}}).to_string();
    std::fs::write(flow.join(".installed.json"), record).unwrap();
    let brought = async |skills: &[&str]| {
        let role = serde_json::from_value(agent("worker", json!({"skills": skills}))).unwrap();
        crate::flow::skills::brought("top", &flow, &role, &cache, &|_| ()).await
    };
    let found = brought(&["own", url]).await.unwrap();
    let theirs = &found[url];
    assert_eq!(theirs.len(), 1);
    assert_eq!(theirs[0].name, "theirs");
    assert_eq!(theirs[0].at, flow.join("skills/theirs"));
    assert!(!cache.exists());
    let refused = brought(&["theirs"]).await.unwrap_err();
    assert_eq!(refused.kind, "FlowDefinitionError");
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

/// The memory a role asks for is its own, and a role that asks for none has none. It is there for
/// whatever picks the epic up, as is what was kept of a conversation, and goes with one that nothing
/// can.
#[tokio::test(flavor = "multi_thread")]
async fn a_memory_is_of_the_role_that_asks_for_it() {
    for resumable in [true, false] {
        let remembers = || json!({"capabilities": ["MemoryAgentMixin"]});
        let bench = Bench::with(
            json!({"resumable": resumable, "agents": [
                agent("first", remembers()),
                agent("second", remembers()),
                agent("plain", json!(null)),
            ]}),
            FakeAgent::serving("Fake1", &EVERYTHING, []),
        );
        let spec = bench.launch.spec.clone();
        let openings = bench.openings.clone();
        let ran = bench.runs(|wire: Wire| async move {
            let call = wire.begins(&spec).await?;
            for role in ["first", "second", "plain"] {
                let own = &call["agents"][role]["agent"];
                let session = wire.opens(own).await?;
                wire.turns(&call, (own, &session), json!(null)).await?;
            }
            let first = lock(&openings)[0].memory.clone().unwrap();
            let sessions = first.ancestors().nth(2).unwrap();
            std::fs::create_dir_all(sessions.join("claude/.kept/a")).unwrap();
            std::fs::create_dir_all(sessions.join("claude/projects")).unwrap();
            Ok(json!({"value": null}))
        });
        ran.await.unwrap();
        let openings = lock(&bench.openings);
        let memory: Vec<_> = openings.iter().map(|one| one.memory.clone()).collect();
        let [Some(first), Some(second), None] = &memory[..] else {
            panic!("{memory:?}")
        };
        assert!(first.ends_with(".memory/first") && second.ends_with(".memory/second"));
        assert_eq!(first.parent(), second.parent());
        assert_eq!(first.parent().unwrap().exists(), resumable);
        let claude = first.ancestors().nth(2).unwrap().join("claude");
        assert_eq!(claude.join(".kept").exists(), resumable);
        assert!(claude.join("projects").exists());
    }
}

/// REQ-FLOW-006: a turn as it is asked for: its env, its harness's, its effort, its commands.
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
        let drop = json!({"env": at("two"), "name": "DROPPED", "value": null});
        wire.call("env.setenv", drop).await?;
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
        assert_eq!(variables, json!({"A": "b", "DROPPED": null}));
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
        // Its harness stays where its first turn had it, whether a later one says so or not.
        let there = json!({"env": at("one"), "harness_env": at("two")});
        wire.turns(&call, (worker, &session), there).await?;
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    assert_eq!(lock(&bench.openings).len(), 1);
    let placed = bench.agent.relocated().into_iter();
    let placed = placed.map(|one| one.wire.harness.map(|harness| harness.on.is_some()));
    assert_eq!(placed.collect::<Vec<_>>(), [None, Some(true)]);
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

/// REQ-FLOW-017: a turn given up while the efforts of its model are asked for has begun nothing,
/// and its session, which took no other meanwhile, takes the next.
#[tokio::test(flavor = "multi_thread")]
async fn a_turn_given_up_while_its_effort_is_asked_about_starts_no_harness() {
    let bench = Bench::with(
        json!({"agents": [agent("worker", json!(null))]}),
        FakeAgent::new("Fake1", []),
    );
    let spec = bench.launch.spec.clone();
    let (agents, opened) = (bench.agent.clone(), bench.opened.clone());
    let openings = bench.openings.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let worker = &call["agents"]["worker"]["agent"];
        let session = wire.opens(worker).await?;
        let never = CancellationToken::new();
        *lock(&opened.weighs) = Some(never.clone());
        let turn = json!({
            "agent": worker, "session": session, "prompt": "given up", "effort": "high",
            "default_env": call["default_env"]["env"],
        });
        let (turned, ()) = tokio::join!(wire.calls("turn", "agent.run", turn), async {
            while opened.weighed.load(Ordering::Relaxed) == 0 {
                tokio::time::sleep(Duration::from_millis(5)).await;
            }
            let over = wire.turns(&call, (worker, &session), json!(null));
            let why = over.await.unwrap_err();
            assert_eq!(why.message, "worker: a turn of this session is under way");
            wire.cancels("turn").await;
        });
        assert_eq!(turned.unwrap_err().kind(), "Cancelled");
        assert!(lock(&openings).is_empty());
        assert!(agents.asked().is_empty());

        let high = json!({"effort": "high", "prompt": "retry"});
        wire.turns(&call, (worker, &session), high).await?;
        let asked = agents.requests();
        assert_eq!((asked.len(), asked[0].prompt.as_str()), (1, "retry"));
        // One that asks for none of its own has nothing asked about it.
        for turn in [
            json!(null),
            json!({"effort": ""}),
            json!({"effort": "auto"}),
        ] {
            wire.turns(&call, (worker, &session), turn).await?;
        }
        assert_eq!(opened.weighed.load(Ordering::Relaxed), 2);
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

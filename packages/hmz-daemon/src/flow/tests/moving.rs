//! Sessions carried from where they worked to elsewhere.

use serde_json::{Value, json};

use super::agents::{EVERYTHING, kind};
use super::bench::{Bench, Wire, agent, env};
use crate::seam::fake::FakeAgent;
use crate::session::lock;

fn bench(role: Value) -> Bench {
    let shell = |name: &str| env(name, &["ShellEnvMixin"], json!({}));
    let envs = [shell("one"), shell("two"), shell("three")];
    Bench::with(
        json!({"agents": [agent("worker", role)], "envs": envs}),
        FakeAgent::serving("Fake1", &EVERYTHING, []),
    )
}

/// ForkAgentMixin lets a session, and the first turn of a fork, work in another directory of its
/// machine. Forking in place does not.
#[tokio::test(flavor = "multi_thread")]
async fn a_session_works_in_another_workdir_where_its_role_may_carry_it() {
    for (mixin, moves) in [("ForkAgentMixin", true), ("ForkInPlaceAgentMixin", false)] {
        let bench = bench(json!({"capabilities": [mixin]}));
        let spec = bench.launch.spec.clone();
        let ran = bench.runs(|wire: Wire| async move {
            let call = wire.begins(&spec).await?;
            let worker = &call["agents"]["worker"]["agent"];
            let at = |role: &str| json!({"env": call["envs"][role]["env"]});
            let first = wire.opens(worker).await?;
            wire.turns(&call, (worker, &first), at("one")).await?;
            for from in ["one", "two"] {
                let fork = json!({"agent": worker, "fork_of": first});
                let forked = wire.call("session.open", fork).await?["session"].clone();
                let turned = wire.turns(&call, (worker, &forked), at(from)).await;
                assert_eq!(turned.is_ok(), moves || from == "one", "{turned:?}");
                if let Err(why) = turned {
                    assert_eq!(why.kind(), "CapabilityNotGranted");
                    assert!(why.message.contains("ForkAgentMixin"), "{}", why.message);
                }
            }
            let moved = wire.turns(&call, (worker, &first), at("three")).await;
            assert_eq!(moved.is_ok(), moves, "{moved:?}");
            Ok(json!({"value": null}))
        });
        ran.await.unwrap();
        let openings = lock(&bench.openings);
        assert_eq!(openings.len(), if moves { 3 } else { 2 });
        let there = |of: usize| openings[of].placement.wire.workdir.contains("/there/two-");
        assert!(!moves || there(2));
    }
}

/// The CLI of a session goes on where its first turn had it run.
#[tokio::test(flavor = "multi_thread")]
async fn a_harness_runs_where_the_first_turn_of_its_session_had_it() {
    let bench = bench(json!({"capabilities": ["ForkInPlaceAgentMixin"]}));
    lock(&bench.envs.targets).extend([("two", "ssh://crate"), ("three", "ssh://box")]);
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let worker = &call["agents"]["worker"]["agent"];
        let on = |role: &str| json!({"harness_env": call["envs"][role]["env"]});
        let first = wire.opens(worker).await?;
        wire.turns(&call, (worker, &first), on("two")).await?;
        let fork = json!({"agent": worker, "fork_of": first});
        let forked = wire.call("session.open", fork).await?["session"].clone();

        for session in [&first, &forked] {
            let elsewhere = wire.turns(&call, (worker, session), on("three"));
            assert_eq!(kind(elsewhere).await, "UnsupportedOperation");
        }

        wire.turns(&call, (worker, &forked), on("two")).await?;
        wire.turns(&call, (worker, &first), on("two")).await?;
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    assert_eq!(bench.agent.requests().len(), 3);
}

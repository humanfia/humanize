//! Roles that ask something of the agents they are given, each of several as much as the first.

use std::sync::Arc;

use crate::wire::flow::AgentRole;
use serde_json::{Value, json};

use super::bench::{Bench, Wire, agent};
use super::calls::begins;
use crate::flow::roles::agents_serve;
use crate::run::doubles::Book;
use crate::seam::agent::AgentDriver;
use crate::seam::fake::FakeAgent;
use crate::seam::reach::Nous;
use crate::session::lock;

fn role(more: Value) -> AgentRole {
    serde_json::from_value(agent("worker", more)).unwrap()
}

fn tool(mode: &str) -> Value {
    json!([{"name": "tool", "about": "", "mode": mode}])
}

/// INV-FLOW-005: any one of several agents that cannot do what its role asks refuses them all.
#[test]
fn every_agent_of_a_role_of_several_is_held_to_it() {
    let good = || FakeAgent::serving("Fake1", &["steering"], []);
    for (more, bad, kind) in [
        (
            json!({"harness": "fake"}),
            FakeAgent::of("other", &["cli", "mcp"]),
            "HarnessMismatch",
        ),
        (
            json!({"capabilities": ["SteeringAgentMixin"]}),
            FakeAgent::of("fake", &["cli", "mcp"]),
            "CapabilityMissing",
        ),
        (
            json!({"tools": tool("cli")}),
            FakeAgent::of("fake", &["mcp"]),
            "CapabilityMissing",
        ),
    ] {
        let mut more = more;
        more["multiple"] = json!(true);
        let role = role(more);
        let all = |all: [&Arc<FakeAgent>; 2]| {
            let all = all.map(|one| -> Arc<dyn AgentDriver> { one.clone() });
            agents_serve("local/top:FLOW", &role, &all)
        };
        all([&good(), &good()]).unwrap();
        for one in [[&good(), &bad], [&bad, &good()]] {
            assert_eq!(all(one).unwrap_err().kind, kind);
        }
    }
}

/// The same of the agents a flow hands to one it calls, which may hold less than the role asks.
#[tokio::test(flavor = "multi_thread")]
async fn every_agent_handed_to_a_role_of_several_is_held_to_it() {
    let steers = json!({"capabilities": ["SteeringAgentMixin"]});
    let mut narrow = steers.clone();
    narrow["permission"] = json!({"preset": "read-only", "network": true, "granular": []});
    let bench = Bench::with(
        json!({"agents": [
            agent("whole", steers), agent("plain", json!(null)), agent("narrow", narrow),
        ]}),
        FakeAgent::serving("Fake1", &["steering"], []),
    );
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let of = |name: &str| top["agents"][name]["agent"].clone();
        let role = json!({"multiple": true, "capabilities": ["SteeringAgentMixin"]});
        let calls = async |all: [&str; 2]| {
            let given = json!({"agents": {"a": all.map(of)}});
            let flow = json!({"agents": [agent("a", role.clone())]});
            wire.call("call.begin", begins(&top, flow, given)).await
        };
        calls(["whole", "whole"]).await?;
        for (bad, kind) in [
            ("plain", "CapabilityMissing"),
            ("narrow", "PermissionTooNarrow"),
        ] {
            for all in [["whole", bad], [bad, "whole"]] {
                let why = calls(all).await.unwrap_err();
                assert_eq!(why.kind(), kind, "{all:?}");
            }
        }
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// The agents of a run are opened with the harness's own memory of other work left out, are priced
/// by the list the run was admitted by, and go by the nous book it was.
#[tokio::test(flavor = "multi_thread")]
async fn the_agents_of_a_run_are_driven_as_it_was_admitted() {
    let mut bench = Bench::new(json!({"agents": [agent("worker", json!(null))]}));
    let book: Arc<dyn Nous> = Arc::new(Book::default());
    bench.launch.admitted.nous = Some(book.clone());
    let ran = bench.runs(|_| async { Ok(json!({"value": null})) });
    ran.await.unwrap();
    let driven = lock(&bench.driven);
    assert!(!driven[0].memory);
    let prices = driven[0].prices.as_ref().unwrap();
    assert!(Arc::ptr_eq(prices, &bench.launch.admitted.prices));
    let nous = driven[0].nous.as_ref().expect("a run holds one reading");
    assert!(Arc::ptr_eq(nous, &book));
}

/// A session is written down by its agent's own name, in the record of the call that opened it.
#[tokio::test(flavor = "multi_thread")]
async fn a_session_is_recorded_in_the_call_that_opened_it() {
    let bench = Bench::new(json!({"agents": [agent("worker", json!(null))]}));
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let flow = json!({"agents": [agent("a", json!(null))]});
        let given = json!({"agents": {"a": top["agents"]["worker"]["agent"]}});
        let sub = wire.call("call.begin", begins(&top, flow, given)).await?;
        let own = &sub["agents"]["a"]["agent"];
        let session = wire.opens(own).await?;
        wire.turns(&sub, (own, &session), json!(null)).await?;
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    let record = bench.record();
    assert!(record.sessions().is_empty());
    let opened = record.calls()[0].sessions();
    assert_eq!((opened.len(), opened[0].agent.as_str()), (1, "Fake1"));
}

/// The record says where an environment is that was opened elsewhere than it was asked for.
#[tokio::test(flavor = "multi_thread")]
async fn the_record_says_which_environments_were_used() {
    let role = super::bench::env("one", &["ShellEnvMixin"], json!({}));
    let mut bench = Bench::new(json!({"envs": [role]}));
    bench.launch.envs[0].1 = "moves".into();
    bench
        .runs(|_| async { Ok(json!({"value": null})) })
        .await
        .unwrap();
    let begins = lock(&bench.kept.begins);
    assert_eq!(begins[0].envs, ["one=moves"]);
    let used = begins[0].used.as_ref().unwrap();
    let there = bench.home.path().join("there/moves-0");
    assert_eq!(used[..], [format!("one=local@{}", there.display())]);
}

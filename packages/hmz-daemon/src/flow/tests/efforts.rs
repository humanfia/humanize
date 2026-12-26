//! The effort of one turn: refused, where it cannot be, before anything of the turn is begun.

use std::time::Duration;

use hmz_wire::fault::Fault;
use serde_json::{Value, json};
use tokio_util::sync::CancellationToken;

use super::agents::{EVERYTHING, kind};
use super::bench::{Bench, Wire, agent, over};
use crate::seam::fake::FakeAgent;
use crate::session::lock;

/// An environment nobody was handed.
const NOWHERE: &str = "e9999";

fn bench(role: Value) -> Bench {
    let forks = json!({"capabilities": ["ForkAgentMixin"]});
    Bench::with(
        json!({"agents": [agent("coder", over(forks, role))]}),
        FakeAgent::serving("Fake1", &EVERYTHING, []),
    )
}

fn why(said: Result<Value, Fault>) -> (String, String) {
    let why = said.unwrap_err();
    (why.kind().to_owned(), why.message)
}

/// A word its harness has none of is refused before all else of the turn, an environment that is
/// none among it, and opens nothing.
#[tokio::test(flavor = "multi_thread")]
async fn an_effort_of_no_harness_opens_nothing() {
    let bench = bench(json!({}));
    let spec = bench.launch.spec.clone();
    let openings = bench.openings.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let coder = &call["agents"]["coder"]["agent"];
        let session = wire.opens(coder).await?;
        for more in [json!({"env": NOWHERE}), json!({"prompt": "/goal win"})] {
            let bad = over(json!({"effort": "bogus"}), more);
            let said = "coder: fake cannot be asked to think at 'bogus'; expected one of high, low";
            assert_eq!(
                why(wire.turns(&call, (coder, &session), bad).await),
                ("ValueError".to_owned(), said.to_owned())
            );
        }
        // What the role was not granted is refused before any route is asked.
        let goal = json!({"effort": "unmet", "prompt": "/goal win"});
        let goal = wire.turns(&call, (coder, &session), goal);
        assert_eq!(kind(goal).await, "CapabilityNotGranted");
        assert!(lock(&openings).is_empty());
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    assert!(bench.agent.rungs().is_empty());
}

/// One no route takes is no turn: nothing is opened, moved or forked for it, and a fork of its
/// session still goes on from where that is.
#[tokio::test(flavor = "multi_thread")]
async fn an_effort_no_route_takes_is_no_turn() {
    let bench = bench(json!({}));
    let spec = bench.launch.spec.clone();
    let (openings, agent) = (bench.openings.clone(), bench.agent.clone());
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let coder = &call["agents"]["coder"]["agent"];
        let parent = wire.opens(coder).await?;
        for bad in [
            json!({"effort": "unmet", "env": NOWHERE}),
            json!({"effort": "unmet", "harness_env": NOWHERE}),
            json!({"effort": "unmet"}),
        ] {
            let said = why(wire.turns(&call, (coder, &parent), bad).await);
            assert_eq!(said.0, "HarnessMissing", "{said:?}");
            assert!(said.1.contains("effort 'unmet'"), "{said:?}");
        }
        assert!(lock(&openings).is_empty());
        assert!(agent.rungs().iter().all(|one| one.session.is_none()));

        wire.turns(&call, (coder, &parent), json!({"effort": "low"}))
            .await?;
        let fork = json!({"agent": coder, "fork_of": parent});
        let child = wire.call("session.open", fork).await?["session"].clone();
        for of in [&child, &parent] {
            let bad = wire.turns(&call, (coder, of), json!({"effort": "unmet"}));
            assert_eq!(kind(bad).await, "HarnessMissing");
        }
        assert_eq!(lock(&openings).len(), 1);
        wire.turns(&call, (coder, &child), json!({"effort": "low"}))
            .await?;
        wire.turns(&call, (coder, &child), json!({"effort": "low"}))
            .await?;
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    assert_eq!(lock(&bench.openings).len(), 2);
    // Each is asked of the conversation it goes on from, which for a fork is its parent's.
    let asked = bench.agent.rungs().into_iter().skip(3).map(|one| {
        let session = one.session.and_then(|one| one.id());
        (one.effort, session, one.forking)
    });
    let of = |effort: &str, session: Option<&str>, forking| {
        (effort.to_owned(), session.map(str::to_owned), forking)
    };
    let parent = Some("Fake1-1");
    let whole = [
        of("low", None, false),
        of("unmet", parent, true),
        of("unmet", parent, false),
        of("low", parent, true),
        of("low", Some("Fake1-2"), false),
    ];
    assert_eq!(asked.collect::<Vec<_>>(), whole);
}

/// It is asked under what the agent that opened the session was granted, with how its tools are
/// offered; and a turn at no effort of its own is asked nothing.
#[tokio::test(flavor = "multi_thread")]
async fn an_effort_is_asked_under_the_grant_of_its_session() {
    let bench = bench(json!({
        "tools": [{"name": "ship", "about": "Ships.", "mode": "cli"}],
    }));
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let coder = &call["agents"]["coder"]["agent"];
        let session = wire.opens(coder).await?;
        let less = json!({"preset": "read-only", "network": false, "granular": []});
        let less = json!({"agent": coder, "permission": less, "skills": null});
        let less = wire.call("agent.derive", less).await?["agent"].clone();
        for how in [json!({}), json!({"effort": ""}), json!({"effort": "auto"})] {
            wire.turns(&call, (&less, &session), how).await?;
        }
        let high = json!({"effort": "high", "prompt": "go"});
        wire.turns(&call, (&less, &session), high.clone()).await?;
        let own = wire.opens(&less).await?;
        wire.turns(&call, (&less, &own), high).await?;
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    let asked = bench.agent.rungs().into_iter().map(|one| {
        assert_eq!((&*one.effort, &*one.prompt), ("high", "go"));
        assert_eq!(Vec::from_iter(one.modes), ["cli"]);
        (
            one.permission.preset.as_str().to_owned(),
            one.permission.network,
        )
    });
    let granted = [
        ("workspace-write".to_owned(), true),
        ("read-only".to_owned(), false),
    ];
    assert_eq!(asked.collect::<Vec<_>>(), granted);
}

/// While it is being asked, the session is that turn's alone; given up then, the turn has opened
/// nothing, and the session takes the next.
#[tokio::test(flavor = "multi_thread")]
async fn a_session_is_held_while_an_effort_is_asked() {
    let bench = bench(json!({}));
    let spec = bench.launch.spec.clone();
    let (openings, opened) = (bench.openings.clone(), bench.opened.clone());
    // Never answered: only giving the turn up ends it.
    *lock(&opened.weighs) = Some(CancellationToken::new());
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let coder = &call["agents"]["coder"]["agent"];
        let session = wire.opens(coder).await?;
        let turn = json!({
            "agent": coder, "session": session, "prompt": "p", "effort": "low",
            "default_env": call["default_env"]["env"],
        });
        let (held, beside) = tokio::join!(wire.calls("held", "agent.run", turn), async {
            while lock(&opened.weighs).is_some() {
                tokio::time::sleep(Duration::from_millis(5)).await;
            }
            let beside = wire.turns(&call, (coder, &session), json!(null)).await;
            wire.cancels("held").await;
            beside
        });
        assert_eq!(kind(async { beside }).await, "SessionError");
        assert_eq!(kind(async { held }).await, "Cancelled");
        assert!(lock(&openings).is_empty());

        let mut next = wire.turns(&call, (coder, &session), json!(null)).await;
        // The one given up may still be ending.
        while next.as_ref().is_err_and(|one| one.kind() == "SessionError") {
            tokio::time::sleep(Duration::from_millis(5)).await;
            next = wire.turns(&call, (coder, &session), json!(null)).await;
        }
        next?;
        assert_eq!(lock(&openings).len(), 1);
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

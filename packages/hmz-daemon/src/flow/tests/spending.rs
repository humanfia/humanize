//! What turns spend, held to every budget over them.

use std::time::Duration;

use crate::wire::harness::Strictness;
use serde_json::{Value, json};
use tokio_util::sync::CancellationToken;

use super::bench::{Bench, Wire, agent};
use super::calls::{begins, limit};
use crate::seam::fake::{FakeAgent, Takes};
use crate::seam::money::{Budget, Counting, Usage};
use crate::seam::run::Outcome;
use crate::session::lock;

/// REQ-DAEMON-044: every budget over a turn holds it. Its driver is told the least of what each
/// leaves, and one that is not graceful stops it whatever its driver was told.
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
        // Its own graceful limit is the least, and the hard one of the run holds it all the same.
        let cut = turn(&top, worker, json!({"cost": 0.125})).await;
        assert_eq!(cut.unwrap_err().kind(), "CostExceeded");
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

/// A finite cost no spend could be counted against, as well as the epic was admitted to count it,
/// refuses the epic, whatever the flow made of it.
#[tokio::test(flavor = "multi_thread")]
async fn a_cost_that_cannot_be_counted_ends_a_strictly_capped_epic() {
    let turns = |counting: Counting| {
        let spent = Usage {
            cost: 0.0,
            output_tokens: 1,
            counting,
            ..Usage::default()
        };
        [Takes::Answers("ok".into(), spent)]
    };
    let flow = json!({"agents": [agent("worker", json!(null))]});
    for (level, counting, strict) in [
        (Some(Strictness::Exact), Counting::Unknown, true),
        (Some(Strictness::Exact), Counting::Accounted, true),
        (Some(Strictness::Accounted), Counting::Unknown, true),
        (Some(Strictness::Accounted), Counting::Accounted, false),
        (None, Counting::Unknown, false),
    ] {
        let mut bench = Bench::with(flow.clone(), FakeAgent::new("Fake1", turns(counting)));
        bench.launch.strictly_capped = level.is_some();
        bench.launch.admitted.cap.level = level.unwrap_or(Strictness::Exact);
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

/// What cannot be counted stops every turn under the same cost, and one that was let through before
/// it was spent never reaches its agent.
#[tokio::test(flavor = "multi_thread")]
async fn a_turn_let_through_is_not_sent_once_what_was_spent_cannot_be_counted() {
    let unknown = Usage {
        output_tokens: 1,
        counting: Counting::Unknown,
        ..Usage::default()
    };
    let flow = json!({"agents": [agent("worker", json!(null))]});
    let turns = [Takes::Waits, Takes::Answers("ok".into(), unknown)];
    let mut bench = Bench::with(flow, FakeAgent::new("Fake1", turns));
    bench.launch.strictly_capped = true;
    bench.launch.budget.cost = limit(2.5, true);
    let spec = bench.launch.spec.clone();
    let (asked, openings, opened) = (
        bench.agent.clone(),
        bench.openings.clone(),
        bench.opened.clone(),
    );
    let ran = bench.runs(|wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let agent = &top["agents"]["worker"]["agent"];
        let sessions = [
            wire.opens(agent).await?,
            wire.opens(agent).await?,
            wire.opens(agent).await?,
        ];
        let turn = |of: usize| wire.turns(&top, (agent, &sessions[of]), json!({}));
        let opens = CancellationToken::new();
        let late = async {
            while asked.requests().is_empty() {
                tokio::time::sleep(Duration::from_millis(5)).await;
            }
            *lock(&opened.waits) = Some(opens.clone());
            turn(1).await
        };
        let spends = async {
            while lock(&openings).len() < 2 {
                tokio::time::sleep(Duration::from_millis(5)).await;
            }
            let said = turn(2).await;
            opens.cancel();
            said
        };
        let (under_way, late, spends) = tokio::join!(turn(0), late, spends);
        let cost = "cannot be counted, so cost=2.5";
        for (said, why) in [
            (
                under_way,
                "worker: stopped, since what was spent under a cost limit over it cannot be counted"
                    .to_owned(),
            ),
            (
                late,
                format!("local/top:FLOW: what has been spent {cost} can hold no further turn"),
            ),
            (
                spends,
                format!("worker: what its turn spent {cost} cannot hold it"),
            ),
        ] {
            let said = said.unwrap_err();
            assert_eq!((said.kind(), said.message.as_str()), ("CostUnknown", &*why));
        }
        Ok(json!({"value": null}))
    });
    assert_eq!(ran.await.unwrap_err().kind, "CostUnknown");
    assert_eq!(bench.agent.requests().len(), 2);
}

/// No limit is said as none, which no harness has to take a number for.
#[tokio::test(flavor = "multi_thread")]
async fn a_cost_without_end_is_no_limit_of_a_turn() {
    let mut bench = Bench::new(json!({"agents": [agent("worker", json!(null))]}));
    bench.launch.budget.cost = limit(f64::INFINITY, false);
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let agent = &top["agents"]["worker"]["agent"];
        let session = wire.opens(agent).await?;
        for own in [json!({}), json!({"budget": {"cost": "Infinity"}})] {
            wire.turns(&top, (agent, &session), own).await?;
        }
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    let asked = bench.agent.requests();
    assert_eq!(asked.len(), 2);
    assert!(asked.iter().all(|one| one.limits.cost.is_none()));
}

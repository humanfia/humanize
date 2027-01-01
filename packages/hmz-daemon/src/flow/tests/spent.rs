//! What a called flow, a turn and a whole run spent, as each is told and written down.

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, mpsc};
use std::time::{Duration, Instant};

use futures_util::future::join_all;
use serde_json::{Map, Value, json};

use super::bench::{Bench, Wire, agent};
use super::calls::{begins, limit};
use super::ending::until;
use super::steps::{Moment, Said, Stepped, Steps, Then};
use crate::seam::Failure;
use crate::seam::fake::{FakeAgent, Takes};
use crate::seam::money::{Counting, Usage};
use crate::seam::record::Ending;
use crate::session::lock;

fn usage(cost: f64, output_tokens: u64) -> Usage {
    Usage {
        cost,
        output_tokens,
        ..Usage::default()
    }
}

/// A flow of one agent, whose turns come to these.
fn takes(all: impl IntoIterator<Item = Takes>) -> Bench {
    let steers = json!({"capabilities": ["SteeringAgentMixin"]});
    let flow = json!({
        "resumable": true,
        "agents": [agent("worker", steers), agent("user", json!({"outworlder": true}))],
    });
    Bench::with(flow, FakeAgent::serving("Fake1", &["steering"], all))
}

/// What every `spending` and `usage` line says of dollars, as `cost` or as `accounted_cost`.
fn told(bench: &Bench) -> Vec<[Option<f64>; 2]> {
    let of = |said: &Map<String, Value>| {
        ["cost", "accounted_cost"].map(|name| said.get(name).and_then(Value::as_f64))
    };
    let lines = bench.record().lines();
    let lines = lines
        .iter()
        .filter(|one| ["spending", "usage"].contains(&&*one.0));
    lines.map(|one| of(&one.1)).collect()
}

/// `epic-record.schema.json`, `ended`: a called flow that ran out of what it might spend was
/// stopped, and so was one that ended by that; one that went on, or never ran out, failed.
#[tokio::test(flavor = "multi_thread")]
async fn a_called_flow_that_ran_out_is_recorded_as_stopped() {
    let mut takes: Vec<Takes> = (0..4)
        .map(|_| Takes::Spends(vec![usage(0.5, 10)]))
        .collect();
    let cut = Failure::new("CostExceeded", "the turn ran past its cost");
    takes.push(Takes::Fails(cut));
    let bench = self::takes(takes);
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let worker = &top["agents"]["worker"]["agent"];
        let flow = || json!({"agents": [agent("a", json!(null))]});
        let calls = async |of: &Value, by: &Value, budget: Value| {
            let mut given = json!({"agents": {"a": by}});
            if !budget.is_null() {
                given["budget"] = budget;
            }
            wire.call("call.begin", begins(of, flow(), given)).await
        };
        let turn = async |of: &Value, more: Value| {
            let own = &of["agents"]["a"]["agent"];
            let session = wire.opens(own).await?;
            wire.turns(of, (own, &session), more).await
        };
        let kind = |said: super::bench::Said| said.unwrap_err().kind().to_owned();

        let dollars = calls(&top, worker, json!({"cost": 0.5})).await?;
        turn(&dollars, json!(null)).await?;
        assert_eq!(kind(turn(&dollars, json!(null)).await), "CostExceeded");
        wire.ends(&dollars, false).await?;

        // It ran out within a flow that has no budget of its own, which ends by it too.
        let outer = calls(&top, worker, json!(null)).await?;
        let own = &outer["agents"]["a"]["agent"];
        let inner = calls(&outer, own, json!({"output_tokens": 10})).await?;
        turn(&inner, json!(null)).await?;
        let checked = wire.call("call.check", json!({"call": inner["call"]}));
        assert_eq!(kind(checked.await), "OutputTokensExceeded");
        wire.ends(&inner, false).await?;
        wire.ends(&outer, false).await?;

        // One that made do with that, and went on until something else ended it.
        let copes = calls(&top, worker, json!({"cost": 0.5})).await?;
        turn(&copes, json!(null)).await?;
        turn(&copes, json!(null)).await.unwrap_err();
        let own = &copes["agents"]["a"]["agent"];
        let last = calls(&copes, own, json!(null)).await?;
        wire.ends(&last, true).await?;
        wire.ends(&copes, false).await?;

        let caught = calls(&top, worker, json!({"cost": 0.5})).await?;
        turn(&caught, json!(null)).await?;
        turn(&caught, json!(null)).await.unwrap_err();
        wire.ends(&caught, true).await?;

        // Cut short by its driver, at a budget of that turn alone.
        let cut = calls(&top, worker, json!(null)).await?;
        let own = json!({"budget": {"cost": 0.1}});
        assert_eq!(kind(turn(&cut, own).await), "CostExceeded");
        wire.ends(&cut, false).await?;

        let broke = calls(&top, worker, json!({"cost": 0.5})).await?;
        wire.ends(&broke, false).await?;
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    let failed = || Ending::Failed(String::new());
    let called = bench.record().calls();
    let ended: Vec<_> = called.iter().map(|one| one.ended().unwrap()).collect();
    assert_eq!(
        ended,
        [
            Ending::Stopped,
            Ending::Stopped,
            failed(),
            Ending::Done,
            Ending::Stopped,
            failed(),
        ]
    );
    assert_eq!(called[1].calls()[0].ended(), Some(Ending::Stopped));
}

/// What a worker says a called flow ended by is what its record does, whatever was
/// spent under it, and says nothing of the flow around it.
#[tokio::test(flavor = "multi_thread")]
async fn a_called_flow_is_recorded_by_what_its_worker_says_it_ended_by() {
    let bench = takes((0..4).map(|_| Takes::Spends(vec![usage(0.5, 10)])));
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let worker = &top["agents"]["worker"]["agent"];
        for is_spent in [false, true] {
            for cause in ["spent", "cancelled", "raised"] {
                let flow = || json!({"agents": [agent("a", json!(null))]});
                let given = json!({"agents": {"a": worker}});
                let outer = wire.call("call.begin", begins(&top, flow(), given)).await?;
                let own = &outer["agents"]["a"]["agent"];
                let most = if is_spent { json!(0) } else { json!(100) };
                let given = json!({"agents": {"a": own}, "budget": {"output_tokens": most}});
                let inner = wire
                    .call("call.begin", begins(&outer, flow(), given))
                    .await?;
                let checked = wire
                    .call("call.check", json!({"call": inner["call"]}))
                    .await;
                assert_eq!(checked.is_err(), is_spent);
                let ends = json!({"call": inner["call"], "ok": false, "cause": cause});
                wire.call("call.end", ends).await?;
                let ends = json!({"call": outer["call"], "ok": false, "cause": "raised"});
                wire.call("call.end", ends).await?;
            }
        }
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    let failed = || Ending::Failed(String::new());
    for (at, outer) in bench.record().calls().iter().enumerate() {
        assert_eq!(outer.ended(), Some(failed()), "{at}");
        let ended = if at % 3 == 2 {
            failed()
        } else {
            Ending::Stopped
        };
        assert_eq!(outer.calls()[0].ended(), Some(ended), "{at}");
    }
}

/// A budget reached is spent for good, though the harness then says less was, and its flow is told
/// that it has no more than it spent; of one never reached, there is left what the corrected sum
/// leaves.
#[tokio::test(flavor = "multi_thread")]
async fn a_cost_once_reached_stays_spent() {
    for (spends, left) in [([1.0, -0.6], None), ([0.5, -0.25], Some(0.75))] {
        let turn = spends.map(|one| usage(one, 0)).to_vec();
        let mut bench = takes([Takes::Spends(turn)]);
        bench.launch.budget.cost = limit(1.0, true);
        let spec = bench.launch.spec.clone();
        let ran = bench.runs(|wire: Wire| async move {
            let top = wire.begins(&spec).await?;
            let worker = &top["agents"]["worker"]["agent"];
            let session = wire.opens(worker).await?;
            wire.turns(&top, (worker, &session), json!(null)).await?;
            let status = wire.call("call.status", json!({"call": top["call"]}));
            let status = status.await?;
            let spent = &status["usage"]["cost"];
            let most = json!(1.0);
            let most = if left.is_some() { &most } else { spent };
            assert_eq!(&status["budget"]["cost"], most, "{status}");
            assert_eq!(spent.as_f64(), Some(spends[0] + spends[1]));
            let next = wire.turns(&top, (worker, &session), json!(null)).await;
            match left {
                Some(_) => drop(next?),
                None => assert_eq!(next.unwrap_err().kind(), "CostExceeded"),
            }
            Ok(json!({"value": null}))
        });
        ran.await.unwrap();
        let asked = bench.agent.requests();
        assert_eq!(asked.get(1).and_then(|one| one.limits.cost), left);
        assert_eq!(asked.len(), 1 + usize::from(left.is_some()));
    }
}

/// Where more than one limit of a budget is spent, the flow is told of the time first, and then of
/// the cost: those are what its user set, and what more of them it is to ask for.
#[tokio::test(flavor = "multi_thread")]
async fn of_several_limits_spent_the_flow_is_told_of_one() {
    for (passes, kind) in [(61, "DurationExceeded"), (1, "CostExceeded")] {
        let mut bench = takes([Takes::Spends(vec![usage(1.0, 10)])]);
        bench.launch.budget.cost = limit(1.0, true);
        bench.launch.budget.output_tokens = limit(10, true);
        bench.launch.budget.duration = limit(60.0, true);
        let (spec, clock) = (bench.launch.spec.clone(), bench.clock.clone());
        let ran = bench.runs(|wire: Wire| async move {
            let top = wire.begins(&spec).await?;
            let worker = &top["agents"]["worker"]["agent"];
            let session = wire.opens(worker).await?;
            wire.turns(&top, (worker, &session), json!(null)).await?;
            clock.passes(Duration::from_secs(passes));
            let next = wire.turns(&top, (worker, &session), json!(null)).await;
            assert_eq!(next.unwrap_err().kind(), kind);
            Ok(json!({"value": null}))
        });
        ran.await.unwrap();
    }
}

/// A run that could not say what a turn spent takes no further one, and keeps no progress whose
/// cost nobody would know.
#[tokio::test(flavor = "multi_thread")]
async fn a_run_that_cannot_write_down_what_it_spent_goes_no_further() {
    for before in [true, false] {
        let bench = takes([Takes::Waits]);
        let spec = bench.launch.spec.clone();
        let agents = bench.agent.clone();
        let kept = bench.kept.clone();
        let ran = bench.runs(|wire: Wire| async move {
            let top = wire.begins(&spec).await?;
            let record = lock(&kept.made)[0].clone();
            let worker = &top["agents"]["worker"]["agent"];
            let session = wire.opens(worker).await?;
            let set = json!({"call": top["call"], "key": "n", "value": "1"});
            wire.call("state.set", set.clone()).await?;
            if before {
                record.fills();
            } else {
                let turn = wire.turns(&top, (worker, &session), json!(null));
                let (turned, ()) = tokio::join!(turn, async {
                    until("the turn is taken", || !agents.asked().is_empty()).await;
                    record.fills();
                    let steer = json!({
                        "agent": worker, "session": session, "prompt": "go", "queued": false,
                    });
                    wire.call("agent.steer", steer).await.unwrap();
                });
                turned?;
            }
            let next = wire.turns(&top, (worker, &session), json!(null)).await;
            let why = next.unwrap_err();
            assert_eq!(why.kind(), "FlowRuntimeError");
            assert_eq!(
                why.message,
                "local/top:FLOW: what the run spent could not be written down, so it takes no \
                 further turn"
            );
            let why = wire.call("state.set", set).await.unwrap_err();
            assert_eq!(why.message, "what the run spent could not be written down");
            Ok(json!({"value": null}))
        });
        ran.await.unwrap();
        assert_eq!(bench.agent.requests().len(), usize::from(!before));
    }
}

/// A flow of one agent, whose turns and record say their moments.
fn stepped() -> (Bench, Arc<Steps>) {
    let steps = Steps::new(|_| 0.5);
    let mut bench = takes([]);
    bench.agents = Some(Arc::new(Stepped(steps.clone())));
    bench.records = Some(Arc::new(Said(bench.kept.clone(), steps.clone())));
    (bench, steps)
}

/// Whether anything else gets its turn while this thread waits for the disk.
fn others_go_on() -> bool {
    let (says, hears) = mpsc::channel();
    tokio::spawn(async move { says.send(()) });
    hears.recv_timeout(Duration::from_secs(10)).is_ok()
}

/// However long the disk takes for what was spent, as a turn begins, as it ends and as the run
/// does, everything else goes on meanwhile, on a machine of one processor too.
#[tokio::test(flavor = "multi_thread", worker_threads = 1)]
async fn nothing_else_waits_while_what_was_spent_is_written_down() {
    let (bench, steps) = stepped();
    let kept: Arc<Mutex<Vec<(String, bool)>>> = Arc::default();
    let keeps = kept.clone();
    steps.at(move |moment, event| {
        if moment == Moment::Keeping {
            lock(&keeps).push((event.to_owned(), others_go_on()));
        }
        Then::GoesOn
    });
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let worker = &top["agents"]["worker"]["agent"];
        let session = wire.opens(worker).await?;
        wire.turns(&top, (worker, &session), json!(null)).await?;
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    let all = ["spending", "spending", "usage"].map(|event| (event.to_owned(), true));
    assert_eq!(*lock(&kept), all);
}

/// Nor does anything wait where one turn ends while what another spent is being written down,
/// which it has to wait for itself.
#[tokio::test(flavor = "multi_thread", worker_threads = 1)]
async fn nothing_else_waits_while_turns_that_end_at_once_are_written_down() {
    let (bench, steps) = stepped();
    let went_on = Arc::new(AtomicBool::new(false));
    let (says, answered) = (went_on.clone(), AtomicBool::new(false));
    let of = Arc::downgrade(&steps);
    steps.at(move |moment, prompt| {
        match (moment, prompt) {
            (Moment::UnderWay, _) => return Then::Holds,
            (Moment::Answered, "second") => answered.store(true, Ordering::SeqCst),
            (Moment::Counted, "first") => {
                of.upgrade().unwrap().lets_go("second");
                let began = Instant::now();
                while !answered.load(Ordering::SeqCst) && began.elapsed().as_secs() < 10 {
                    std::thread::sleep(Duration::from_millis(1));
                }
                // By then the second waits to be written down, or else this finds less.
                std::thread::sleep(Duration::from_millis(100));
                let is_answered = answered.load(Ordering::SeqCst);
                says.store(is_answered && others_go_on(), Ordering::SeqCst);
            }
            _ => {}
        }
        Then::GoesOn
    });
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let worker = &top["agents"]["worker"]["agent"];
        let (one, two) = (wire.opens(worker).await?, wire.opens(worker).await?);
        let turn = |session, prompt| {
            let (wire, top) = (&wire, &top);
            async move {
                let prompt = json!({"prompt": prompt});
                wire.turns(top, (worker, session), prompt).await
            }
        };
        let (first, second, ()) = tokio::join!(turn(&one, "first"), turn(&two, "second"), async {
            until("both are taken", || steps.asked().len() == 2).await;
            steps.lets_go("first");
        });
        first?;
        second?;
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    assert!(went_on.load(Ordering::SeqCst));
    // In the order they ended, dollars only once none is under way.
    let known = [None, None, Some(1.0), Some(1.0)];
    assert_eq!(told(&bench), known.map(|one| [one, None]));
}

/// Of turns that begin at once none is taken where the first cannot be written down, those that
/// wait for that meanwhile no more than any later one.
#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn a_turn_that_waits_while_another_cannot_be_written_down_goes_no_further() {
    let (bench, steps) = stepped();
    let kept = bench.kept.clone();
    steps.at(move |moment, _| {
        if moment == Moment::Keeping {
            // By then the other waits for this one, or else this finds less.
            std::thread::sleep(Duration::from_millis(200));
            lock(&kept.made)[0].fills();
        }
        Then::GoesOn
    });
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let worker = &top["agents"]["worker"]["agent"];
        let (one, two) = (wire.opens(worker).await?, wire.opens(worker).await?);
        let turns = [&one, &two].map(|session| wire.turns(&top, (worker, session), json!(null)));
        for turned in join_all(turns).await {
            assert_eq!(turned.unwrap_err().kind(), "FlowRuntimeError");
        }
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    assert_eq!(steps.asked(), [""; 0], "no agent is asked for anything");
}

/// While any turn is under way, a question to a person asked meanwhile or not, the record says no
/// cost: whoever reads it once the run is gone knows that it does not know. Once the run is over
/// it is told no more.
#[tokio::test(flavor = "multi_thread")]
async fn no_cost_is_written_while_a_turn_is_under_way() {
    let bench = takes([
        Takes::Spends(vec![usage(0.5, 1)]),
        Takes::Waits,
        Takes::Waits,
    ]);
    lock(&bench.person.answers).extend([json!("yes"), json!("spare")]);
    let spec = bench.launch.spec.clone();
    let engine = bench.engine();
    let loading = engine.loads(bench.launch.clone(), bench.person.clone());
    let running = loading.await.unwrap();
    let agents = bench.agent.clone();
    let ran = bench.drives(running.clone(), Wire::default(), |wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let worker = &top["agents"]["worker"]["agent"];
        let (one, two) = (wire.opens(worker).await?, wire.opens(worker).await?);
        wire.turns(&top, (worker, &one), json!(null)).await?;
        let steer = |session: &Value| {
            let steer = json!({
                "agent": worker, "session": session, "prompt": "go", "queued": false,
            });
            wire.call("agent.steer", steer)
        };
        let first = async {
            let turned = wire.turns(&top, (worker, &one), json!(null)).await;
            // The other is under way still.
            steer(&two).await.unwrap();
            turned
        };
        let (first, second, ()) = tokio::join!(
            first,
            wire.turns(&top, (worker, &two), json!(null)),
            async {
                until("both are taken", || agents.asked().len() == 3).await;
                let user = &top["agents"]["user"]["outworlder"];
                let open = wire.call("outworlder.open", json!({"outworlder": user}));
                let ask = json!({
                    "outworlder": user, "session": open.await.unwrap()["session"],
                    "prompt": "go on?", "context": [],
                });
                wire.call("outworlder.run", ask).await.unwrap();
                steer(&one).await.unwrap();
            }
        );
        first?;
        second?;
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    // A turn begun, one ended with none left; one begun beside which a second is no news, one
    // ended with a second left, and the last ended; and what all of it came to.
    let known = [None, Some(0.5), None, None, Some(0.5), Some(0.5)];
    assert_eq!(told(&bench), known.map(|one| [one, None]));

    running.epic.turn_begins();
    running.epic.turn_ends();
    assert_eq!(told(&bench).len(), known.len());
}

/// What is said of dollars is all that was spent, or that this is not known: a turn nobody could
/// price is not made up for by one that was, and what is accounted is never said as exact.
#[tokio::test(flavor = "multi_thread")]
async fn a_cost_is_written_only_as_well_as_it_is_known() {
    let counted = |cost: f64, counting| Usage {
        counting,
        ..usage(cost, 1)
    };
    let (exact, accounted) = (Counting::Exact, Counting::Accounted);
    for (turns, told_as) in [
        ([(0.5, exact), (0.25, exact)], [Some(0.75), None]),
        ([(0.5, Counting::Unknown), (0.25, exact)], [None, None]),
        ([(0.5, accounted), (0.25, exact)], [None, Some(0.75)]),
        ([(-1.0, exact), (0.25, exact)], [None, None]),
        ([(f64::INFINITY, exact), (0.0, exact)], [None, None]),
        ([(f64::MAX, exact), (f64::MAX, exact)], [None, None]),
    ] {
        let bench = takes(turns.map(|one| Takes::Spends(vec![counted(one.0, one.1)])));
        let spec = bench.launch.spec.clone();
        let ran = bench.runs(|wire: Wire| async move {
            let top = wire.begins(&spec).await?;
            let worker = &top["agents"]["worker"]["agent"];
            // The first in a flow called for it: every call around a turn counts it.
            let flow = json!({"agents": [agent("a", json!(null))]});
            let given = json!({"agents": {"a": worker}});
            let sub = wire.call("call.begin", begins(&top, flow, given)).await?;
            let own = &sub["agents"]["a"]["agent"];
            for (of, by) in [(&sub, own), (&top, worker)] {
                let session = wire.opens(by).await?;
                // One after what is no number of dollars is refused, which changes nothing here.
                let _ = wire.turns(of, (by, &session), json!(null)).await;
            }
            for (of, least) in [(&sub, turns[0].1), (&top, turns[0].1.min(turns[1].1))] {
                let said = json!({"call": of["call"]});
                let usage = &wire.call("call.status", said).await?["usage"];
                let finite = usage["cost"].is_number();
                let known = json!([finite && least == exact, finite && least >= accounted]);
                // What of it was priced is added up all the same.
                if finite && turns[0].0 > 0.0 {
                    let all = if of["call"] == sub["call"] {
                        turns[0].0
                    } else {
                        turns[0].0 + turns[1].0
                    };
                    assert_eq!(usage["cost"], json!(all), "{turns:?}");
                    let written = usage["output_tokens"].as_u64().unwrap();
                    assert_eq!(written, if of["call"] == sub["call"] { 1 } else { 2 });
                }
                let said = json!([usage["cost_complete"], usage["cost_accounted"]]);
                assert_eq!(said, known, "{turns:?}: {usage}");
            }
            Ok(json!({"value": null}))
        });
        ran.await.unwrap();
        assert_eq!(told(&bench).pop(), Some(told_as), "{turns:?}");
        // The rest of it is written down whether or not its dollars are known.
        let lines = bench.record().lines();
        let usage = &lines.last().unwrap().1;
        let written = usage["output_tokens"].as_u64();
        // The second turn is refused after what is no number of dollars.
        let every = if turns[0].0.is_finite() { 2 } else { 1 };
        assert_eq!(written, Some(every), "{usage:?}");
        assert!(usage["seconds"].is_number(), "{usage:?}");
    }
}

/// A sum that is no finite number of dollars holds no limit: the next turn is refused as one of a
/// spent cost, and where a cost is strictly held the turn under way ends the run.
#[tokio::test(flavor = "multi_thread")]
async fn dollars_that_are_no_number_stop_the_turns() {
    let sums = [
        vec![usage(f64::NAN, 0)],
        vec![usage(f64::MAX, 0), usage(f64::MAX, 0)],
    ];
    for spends in sums {
        // Nor does a limit it cannot be told against hold it, however that one is held.
        for (strict, cost) in [
            (false, None),
            (false, limit(1.5, false)),
            (true, limit(f64::MAX, true)),
        ] {
            // One that adds up to more than that is cut by the first of them.
            if !strict && cost.is_some() && spends.len() > 1 {
                continue;
            }
            let mut bench = takes([Takes::Spends(spends.clone())]);
            bench.launch.strictly_capped = strict;
            bench.launch.budget.cost = cost;
            let spec = bench.launch.spec.clone();
            let ran = bench.runs(|wire: Wire| async move {
                let top = wire.begins(&spec).await?;
                let worker = &top["agents"]["worker"]["agent"];
                let session = wire.opens(worker).await?;
                let first = wire.turns(&top, (worker, &session), json!(null)).await;
                assert_eq!(first.is_err(), strict, "{first:?}");
                let next = wire.turns(&top, (worker, &session), json!(null)).await;
                let next = next.unwrap_err();
                let why = "what has been spent cannot be counted";
                assert!(next.message.contains(why), "{}", next.message);
                let kind = if strict {
                    "CostUnknown"
                } else {
                    "CostExceeded"
                };
                assert_eq!(next.kind(), kind);
                Ok(json!({"value": null}))
            });
            let ran = ran.await;
            assert_eq!(ran.is_err(), strict, "{ran:?}");
            assert_eq!(bench.agent.requests().len(), 1);
        }
    }
}

/// A flow can go on after a turn out of a budget of its own, and not after one out of the flow's:
/// which of them it was is said.
#[tokio::test(flavor = "multi_thread")]
async fn a_turn_out_of_its_own_budget_is_told_from_one_out_of_the_flows() {
    for (kind, name) in [
        ("CostExceeded", "cost"),
        ("OutputTokensExceeded", "output_tokens"),
    ] {
        let cut = Takes::Fails(Failure::new(kind, "it ran past it"));
        let mut bench = takes([cut, Takes::Spends(vec![usage(5.0, 5)])]);
        if name == "cost" {
            bench.launch.budget.cost = limit(5.0, true);
        } else {
            bench.launch.budget.output_tokens = limit(5, true);
        }
        let spec = bench.launch.spec.clone();
        let ran = bench.runs(|wire: Wire| async move {
            let top = wire.begins(&spec).await?;
            let worker = &top["agents"]["worker"]["agent"];
            let session = wire.opens(worker).await?;
            let own = json!({"budget": {name: 1}});
            let turn = async |more: Value| wire.turns(&top, (worker, &session), more).await;
            let whose = |said: super::bench::Said| {
                let why = said.unwrap_err();
                assert_eq!(why.kind(), kind);
                why.data.unwrap().get("own").cloned()
            };
            assert_eq!(whose(turn(own.clone()).await), Some(json!(true)));
            turn(json!(null)).await?;
            assert_eq!(whose(turn(own).await), None);
            Ok(json!({"value": null}))
        });
        ran.await.unwrap();
    }
}

/// What of a cost is API-equivalent is counted up the calls of a flow as the cost is, and told of
/// each beside it.
#[tokio::test(flavor = "multi_thread")]
async fn what_is_accounted_is_kept_apart_up_the_calls() {
    let accounted = Usage {
        counting: Counting::Accounted,
        api_equivalent: 0.25,
        ..usage(1.0, 5)
    };
    let bench = takes((0..3).map(|_| Takes::Spends(vec![accounted])));
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let worker = &top["agents"]["worker"]["agent"];
        let flow = json!({"agents": [agent("a", json!(null))]});
        let given = json!({"agents": {"a": worker}});
        let sub = wire.call("call.begin", begins(&top, flow, given)).await?;
        let own = &sub["agents"]["a"]["agent"];
        for (of, by) in [(&top, worker), (&sub, own), (&sub, own)] {
            let session = wire.opens(by).await?;
            wire.turns(of, (by, &session), json!(null)).await?;
        }
        for (of, turns) in [(&top, 3.0), (&sub, 2.0)] {
            let status = wire.call("call.status", json!({"call": of["call"]}));
            let usage = &status.await?["usage"];
            let said = ["cost", "api_equivalent"].map(|name| usage[name].as_f64());
            assert_eq!(said, [Some(turns), Some(turns * 0.25)], "{usage}");
            let known = ["cost_complete", "cost_accounted"].map(|name| &usage[name]);
            assert_eq!(known, [&json!(false), &json!(true)]);
        }
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// A limit is graceful to a flow only where every budget around it that sets it is; how one that
/// sets none would be held counts for nothing.
#[tokio::test(flavor = "multi_thread")]
async fn a_flow_is_told_which_limits_over_it_are_graceful() {
    let mut bench = takes([]);
    bench.launch.budget.cost = limit(5.0, false);
    bench.launch.budget.output_tokens = limit(50, true);
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let grace = |duration: bool, cost: bool, output_tokens: bool| {
            json!({"duration": duration, "cost": cost, "output_tokens": output_tokens})
        };
        let all = grace(true, true, true);
        let none = grace(false, false, false);
        for (budget, graceful) in [
            (json!({}), grace(true, false, true)),
            (json!({"cost": 1, "graceful": all}), grace(true, false, true)),
            (
                json!({"duration": 9, "graceful": none}),
                grace(false, false, true),
            ),
            (
                json!({"output_tokens": 9, "graceful": none}),
                grace(true, false, false),
            ),
        ] {
            let sub = begins(&top, json!({}), json!({"budget": budget}));
            let sub = wire.call("call.begin", sub).await?;
            let status = wire.call("call.status", json!({"call": sub["call"]}));
            assert_eq!(status.await?["budget"]["graceful"], graceful, "{budget}");
            wire.ends(&sub, true).await?;
        }
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

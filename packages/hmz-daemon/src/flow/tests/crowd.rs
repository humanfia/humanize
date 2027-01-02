//! Many calls at once, three deep, whose budget runs out among them: what comes of the flow is
//! `tests/tables/crowd.json`.

use std::collections::{BTreeSet, HashMap, HashSet};
use std::path::Path;
use std::sync::Arc;
use std::time::{Duration, Instant};

use futures_util::future::join_all;
use serde_json::{Value, json};

use super::bench::{Bench, runs};
use super::ending::none_is_left;
use super::moments::Cut;
use super::real::{ended, limited, packs, printed};
use super::steps::{Moment, Stepped, Steps, Then};
use crate::epic::{events, journal};
use crate::seam::flow::Declares;
use crate::seam::money::{Budget, Limit};
use crate::seam::run::{Outcome, Running};

const GOLDEN: &str = include_str!("../../../tests/tables/crowd.json");
/// How many turns are under way before the first is let go.
const WIDE: usize = 100;

fn parts(prompt: &str) -> [u32; 3] {
    let all: Vec<u32> = prompt.split('.').map(|one| one.parse().unwrap()).collect();
    all.try_into().unwrap()
}

/// What the turn of a prompt spends.
fn costs(prompt: &str) -> f64 {
    let [mid, leaf, turn] = parts(prompt);
    f64::from(1 + (7 * mid + 3 * leaf + turn) % 5) / 100.0
}

/// When among those that wait the turn of a prompt is let go.
fn order(prompt: &str) -> (u32, u32) {
    let [mid, leaf, turn] = parts(prompt);
    (turn, 37 * (2 * mid + leaf) % 100)
}

async fn until(what: &str, holds: impl Fn() -> bool) {
    let began = Instant::now();
    while !holds() {
        assert!(began.elapsed().as_secs() < 30, "{what}");
        tokio::time::sleep(Duration::from_millis(1)).await;
    }
}

/// Lets the turns go one by one, each once all that came of the one before it has, until none
/// waits or so many went. Answers them in order.
async fn lets_go(bench: &Bench, steps: &Steps, most: usize) -> Vec<String> {
    until("every first turn is under way", || {
        steps.asked().len() == WIDE
    })
    .await;
    let (mut gone, mut went) = (Vec::new(), HashSet::new());
    while gone.len() < most {
        let left = steps.asked().into_iter().filter(|one| !went.contains(one));
        let Some(next) = left.min_by_key(|one| order(one)) else {
            break;
        };
        steps.lets_go(&next);
        let (leaf, turn) = next.rsplit_once('.').unwrap();
        let after = format!("{leaf}.{}", turn.parse::<u32>().unwrap() + 1);
        let over = format!("over {leaf}");
        until("it leads to something", || {
            steps.asked().contains(&after) || printed(bench).contains(&over)
        })
        .await;
        went.insert(next.clone());
        gone.push(next);
    }
    gone
}

/// What a run ended with, its flow's refs begun as the table begins them: `demo`, where a run
/// begins them with the directory the flow is in.
fn as_kept(bench: &Bench, value: &Value) -> Value {
    let at = bench.launch.flow.at.canonicalize().unwrap();
    let text = value.to_string();
    let text = text.replace(&format!("{}:", at.display()), "demo:");
    serde_json::from_str(&text).unwrap()
}

/// A run of the flow with a budget, and one for each call it makes, every turn held.
async fn crowded(golden: &Value, budget: &Value, each: &Value) -> (Bench, Arc<Steps>) {
    let mut bench = Bench::new(json!({}));
    let entries = ["crowd", "mid", "leaf"];
    let flow = golden["flow"].as_str().unwrap();
    // Said as it is loaded, for what kills the worker, and no part of what Python ran.
    let flow = format!("{flow}\nimport os\nopen('pid', 'w').write(str(os.getpid()))\n");
    let declaring = packs(&mut bench, &flow, &entries, "crowd");
    bench.launch.spec = declaring.describe(&bench.launch.flow).await.unwrap();
    let graceful = budget["graceful"] == true;
    bench.launch.budget = Budget {
        cost: budget["cost"].as_f64().map(|most| Limit { most, graceful }),
        output_tokens: budget["output_tokens"]
            .as_u64()
            .map(|most| Limit { most, graceful }),
        ..Budget::default()
    };
    bench.launch.params.insert("each".to_owned(), each.clone());
    bench.launch.agents = vec![("coder".into(), vec!["fake/model".into()])];
    let steps = Steps::new(costs);
    steps.at(|moment, _| match moment {
        Moment::UnderWay => Then::Holds,
        _ => Then::GoesOn,
    });
    bench.agents = Some(Arc::new(Stepped(steps.clone())));
    (bench, steps)
}

/// What the record of a run says it spent.
pub fn usage(running: &dyn Running) -> Value {
    let all = events(&journal(&running.at().unwrap()));
    let mut said = all.into_iter().filter(|one| one["event"] == "usage");
    let mut usage = said.next().expect("it says what it spent");
    assert!(said.next().is_none(), "it says that once");
    usage.retain(|name, _| name != "event" && name != "at");
    Value::Object(usage)
}

/// How many calls an epic has records of, and each way they ended.
fn subs(epic: &Path) -> Value {
    let (mut count, mut ways) = (0, BTreeSet::new());
    let mut left = vec![epic.to_owned()];
    while let Some(at) = left.pop() {
        for one in std::fs::read_dir(at).unwrap() {
            let one = one.unwrap().path();
            if one.is_dir() {
                left.push(one);
                continue;
            }
            let is_a_call = one.extension().is_some_and(|kind| kind == "jsonl")
                && one.file_name().is_some_and(|name| name != "epic.jsonl");
            if is_a_call {
                let last = events(&one).pop().unwrap();
                let how = last.get("how").cloned().unwrap_or_default();
                ways.insert((last["event"].to_string(), how.to_string()));
                count += 1;
            }
        }
    }
    let read = |said: &String| serde_json::from_str::<Value>(said).unwrap();
    let ways: Vec<_> = ways
        .iter()
        .map(|one| [read(&one.0), read(&one.1)])
        .collect();
    json!([count, ways])
}

/// Every turn is counted once, in each call around it, whichever
/// runs the budget out, and each call is told what the table has.
#[tokio::test(flavor = "multi_thread")]
async fn a_budget_that_runs_out_among_many_calls_is_counted_as_the_table_has_it() {
    let golden: Value = serde_json::from_str(GOLDEN).unwrap();
    let golden = &golden;
    let cases = golden["cases"].as_object().unwrap().iter();
    let cases = cases.filter(|one| one.1["budget"]["graceful"] == true);
    // At once: each waits for its own worker most of the time.
    let cases = cases.map(|(name, case)| {
        limited(async move {
            let (bench, steps) = crowded(golden, &case["budget"], &case["each"]).await;
            let running = bench.loads().await.unwrap();
            let ran = tokio::spawn(running.clone().run(bench.told.clone()));
            let gone = lets_go(&bench, &steps, usize::MAX).await;
            assert_eq!(json!(gone), case["turns"], "{name}");
            let Outcome::Done(value) = ran.await.unwrap().unwrap() else {
                panic!("{name}: it returned")
            };
            assert_eq!(as_kept(&bench, &value), case["value"], "{name}");
            assert_eq!(usage(&*running), case["usage"], "{name}");
            assert_eq!(subs(&running.at().unwrap()), case["subs"], "{name}");
            assert!(steps.is_closed(), "{name}");
        })
    });
    join_all(cases).await;
}

/// What a crowd comes to where the last of the turns let go reached a hard limit: that one, and
/// every other that was held, is stopped.
fn stopped(gone: &[String], why: &Value) -> (Value, Value) {
    let (mut leaves, mut mids) = (HashMap::new(), HashMap::new());
    let (mut cost, mut tokens) = (0.0, 0);
    for one in gone {
        let [mid, leaf, _] = parts(one);
        leaves.insert((mid, leaf), costs(one));
        let of: &mut (f64, u32) = mids.entry(mid).or_default();
        (of.0, of.1) = (of.0 + costs(one), of.1 + 1);
        (cost, tokens) = (cost + costs(one), tokens + 1);
    }
    let last = gone.last().unwrap();
    let leaf = |mid: u32, leaf: u32| {
        let turn = format!("{mid}.{leaf}.0");
        match leaves.get(&(mid, leaf)) {
            None => json!([why, [0.0, 0]]),
            Some(cost) if turn == *last => json!([why, [cost, 1]]),
            Some(cost) => json!([format!("did {turn}"), why, [cost, 1]]),
        }
    };
    let mid = |one: u32| {
        let spent = mids.get(&one).copied().unwrap_or_default();
        json!([[leaf(one, 0), leaf(one, 1)], [spent.0, spent.1]])
    };
    let all: Vec<Value> = (0..50).map(mid).collect();
    let usage = json!({"cost": cost, "output_tokens": tokens, "seconds": 0.0});
    (json!([all, [cost, tokens]]), usage)
}

/// The turn that brings what all of them spent to a hard limit of a call around
/// them is the last one: each other under way is stopped there. Python let each go on to what was
/// left as it began, and spent two and a half times as much.
#[tokio::test(flavor = "multi_thread")]
async fn a_hard_limit_reached_by_many_turns_together_stops_them_all() {
    let golden: Value = serde_json::from_str(GOLDEN).unwrap();
    for (name, kind, what) in [
        ("hard cost", "CostExceeded", "cost is"),
        ("tokens", "OutputTokensExceeded", "output tokens are"),
    ] {
        let case = &golden["cases"][name];
        let most = &case["budget"];
        let (mut cost, mut turns) = (0.0, Vec::new());
        for one in case["turns"].as_array().unwrap() {
            let one = one.as_str().unwrap().to_owned();
            cost += costs(&one);
            turns.push(one);
            let wrote = turns.len() as u64;
            let is_over = most["cost"].as_f64().is_some_and(|most| cost >= most)
                || most["output_tokens"]
                    .as_u64()
                    .is_some_and(|most| wrote >= most);
            if is_over {
                break;
            }
        }
        assert!(turns.len() < WIDE, "{name}: some are still held");
        limited(async {
            let (bench, steps) = crowded(&golden, most, &case["each"]).await;
            let running = bench.loads().await.unwrap();
            let ran = tokio::spawn(running.clone().run(bench.told.clone()));
            assert_eq!(lets_go(&bench, &steps, turns.len()).await, turns, "{name}");
            let Outcome::Done(value) = ran.await.unwrap().unwrap() else {
                panic!("{name}: it returned")
            };
            let why = format!("demo:leaf: its budget's {what} spent");
            let (said, spent) = stopped(&turns, &json!([kind, false, why]));
            assert_eq!(as_kept(&bench, &value), said, "{name}");
            assert_eq!(usage(&*running), spent, "{name}");
            assert_eq!(subs(&running.at().unwrap()), case["subs"], "{name}");
            assert!(steps.is_closed(), "{name}");
        })
        .await;
    }
}

/// Turns that a limit stopped together each say what they spent only as they stop,
/// one after another. All of it is counted, in the call of each and those around it, and the epic
/// says what it spent once the last of them has.
#[tokio::test(flavor = "multi_thread")]
async fn what_turns_say_they_spent_as_they_are_stopped_together_is_counted() {
    let golden: Value = serde_json::from_str(GOLDEN).unwrap();
    limited(async {
        let most = json!({"output_tokens": 70, "graceful": false});
        let (bench, steps) = crowded(&golden, &most, &json!(null)).await;
        steps.owes();
        let running = bench.loads().await.unwrap();
        let ran = tokio::spawn(running.clone().run(bench.told.clone()));
        let gone = lets_go(&bench, &steps, 69).await;
        // Every first turn that is held, and the second one of each leaf whose first went.
        let last = steps.asked().into_iter().filter(|one| !gone.contains(one));
        let mut held: Vec<String> = last.collect();
        held.sort_by_key(|one| order(one));
        steps.lets_go(&held.remove(0));
        until("each other is stopped", || steps.cut().len() == held.len()).await;
        // The other way round than they were stopped in.
        for (nth, one) in steps.cut().iter().rev().enumerate() {
            let counted = || running.usage().output_tokens == 70 + nth as u64;
            until("what the one before it spent is counted", counted).await;
            let said = events(&journal(&running.at().unwrap()));
            assert!(said.iter().all(|one| one["event"] != "usage"), "{nth}");
            assert!(!ran.is_finished(), "{nth}");
            steps.lets_go(one);
        }
        let Outcome::Done(value) = ran.await.unwrap().unwrap() else {
            panic!("it returned")
        };
        let spent = steps.spent();
        assert_eq!(spent.output_tokens, 70 + held.len() as u64);
        let is_all = |said: &Value, tokens: &Value| {
            let cost = said.as_f64().unwrap();
            assert!((cost - spent.cost).abs() < 1e-9, "{said}");
            assert_eq!(*tokens, spent.output_tokens);
        };
        let usage = usage(&*running);
        is_all(&usage["cost"], &usage["output_tokens"]);
        is_all(&value[1][0], &value[1][1]);
        let mids = value[0].as_array().unwrap().iter();
        let leaves = mids.flat_map(|mid| mid[0].as_array().unwrap());
        let leaves = leaves.map(|leaf| leaf.as_array().unwrap().last().unwrap());
        let of_leaves: u64 = leaves.map(|spent| spent[1].as_u64().unwrap()).sum();
        assert_eq!(of_leaves, spent.output_tokens);
        assert_eq!(subs(&running.at().unwrap())[0], 150);
        assert!(steps.is_closed());
    })
    .await;
}

/// What was spent by the time a crowd of turns is cut off is in its record, and
/// all it opened is closed.
#[tokio::test(flavor = "multi_thread")]
async fn a_crowd_cut_off_halfway_says_all_it_spent() {
    let golden: Value = serde_json::from_str(GOLDEN).unwrap();
    for cut in Cut::ALL {
        limited(async {
            let (bench, steps) = crowded(&golden, &json!({}), &json!(null)).await;
            let running = bench.loads().await.unwrap();
            let ran = tokio::spawn(running.clone().run(bench.told.clone()));
            let gone = lets_go(&bench, &steps, 30).await;
            cut.does(&*running, &bench.launch.flow.at);
            cut.came_to(&ran.await.unwrap());
            let spent = steps.spent();
            assert_eq!(spent.output_tokens, gone.len() as u64);
            let usage = usage(&*running);
            assert_eq!(usage["output_tokens"], spent.output_tokens, "{cut:?}");
            let cost = usage["cost"].as_f64().unwrap();
            assert!((cost - spent.cost).abs() < 1e-9, "{cut:?}: {usage}");
            assert_eq!(ended(&running.at().unwrap()), cut.recorded());
            assert!(steps.is_closed() && !runs(bench.worker()), "{cut:?}");
            none_is_left(&bench);
        })
        .await;
    }
}

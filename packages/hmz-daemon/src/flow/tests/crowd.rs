//! Many calls at once, three deep, whose budget runs out among them: what Python made of the same
//! flow is `tests/oracle/golden/crowd.json`, which `tests/oracle/crowd.py` writes.

use std::collections::{BTreeSet, HashSet};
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

const GOLDEN: &str = include_str!("../../../tests/oracle/golden/crowd.json");
/// How many turns are under way before the first is let go.
const WIDE: usize = 100;

fn parts(prompt: &str) -> [u32; 3] {
    let all: Vec<u32> = prompt.split('.').map(|one| one.parse().unwrap()).collect();
    all.try_into().unwrap()
}

/// What the turn of a prompt spends, as `crowd.py` says it too.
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

/// REQ-DAEMON-044, REQ-FLOW-015: every turn is counted once, in each call around it, whichever
/// runs the budget out, and each call is told the same as by Python.
#[tokio::test(flavor = "multi_thread")]
async fn a_budget_that_runs_out_among_many_calls_is_counted_as_python_does() {
    let golden: Value = serde_json::from_str(GOLDEN).unwrap();
    let golden = &golden;
    let cases = golden["cases"].as_object().unwrap();
    // At once: each waits for its own worker most of the time.
    let cases = cases.iter().map(|(name, case)| {
        limited(async move {
            let (bench, steps) = crowded(golden, &case["budget"], &case["each"]).await;
            let running = bench.loads().await.unwrap();
            let ran = tokio::spawn(running.clone().run(bench.told.clone()));
            let gone = lets_go(&bench, &steps, usize::MAX).await;
            assert_eq!(json!(gone), case["turns"], "{name}");
            let Outcome::Done(value) = ran.await.unwrap().unwrap() else {
                panic!("{name}: it returned")
            };
            assert_eq!(value, case["value"], "{name}");
            assert_eq!(usage(&*running), case["usage"], "{name}");
            assert_eq!(subs(&running.at().unwrap()), case["subs"], "{name}");
            assert!(steps.is_closed(), "{name}");
        })
    });
    join_all(cases).await;
}

/// REQ-DAEMON-044: what was spent by the time a crowd of turns is cut off is in its record, and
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

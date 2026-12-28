//! Turns under any budgets, alone and at once, whatever each spends and in whichever order that is
//! told.

use std::sync::{Arc, Mutex};
use std::time::Instant;

use proptest::prelude::*;
use serde_json::json;
use tokio::sync::Notify;

use super::bench::{Bench, Wire, agent};
use super::calls::{begins, limit};
use super::real::limited;
use super::steps::{Moment, Stepped, Steps, Then};
use crate::flow::cutting::{Bound, Turns};
use crate::flow::tree::{Call, Live, Writes};
use crate::seam::money::{Budget, Counting, Limit, Usage};
use crate::session::lock;

fn call(number: u64, parent: Option<&Arc<Call>>, own: Budget) -> Arc<Call> {
    Arc::new(Call {
        number,
        parent: parent.cloned(),
        flow: None,
        depth: 0,
        own: Some(own),
        since: Instant::now(),
        began: 0.0,
        deadline: None,
        flow_env: None,
        journaled: 0,
        resumed: false,
        writes: Mutex::new(Writes::Around),
        live: Mutex::new(Live::new()),
        moved: Notify::new(),
    })
}

/// Dollars are counted in eighths, which add up exactly.
fn dollars(eighths: i64) -> f64 {
    eighths as f64 / 8.0
}

fn budgets() -> impl Strategy<Value = Budget> {
    let cost = proptest::option::of((1_i64..24, any::<bool>()));
    let tokens = proptest::option::of((1_u64..24, any::<bool>()));
    (cost, tokens).prop_map(|(cost, tokens)| Budget {
        cost: cost.and_then(|(most, graceful)| limit(dollars(most), graceful)),
        output_tokens: tokens.map(|(most, graceful)| Limit { most, graceful }),
        ..Budget::default()
    })
}

/// What was spent somewhere, told by hand: in eighths of a dollar, the most of them there ever
/// were, and tokens.
#[derive(Debug, Clone, Copy, Default)]
struct Sum(i64, i64, i64);

impl Sum {
    fn adds(&mut self, eighths: i64, tokens: i64) {
        self.0 += eighths;
        self.1 = self.1.max(self.0);
        self.2 += tokens;
    }
}

/// Which limit that is not graceful stops a turn: of the calls around it first, then its own.
fn stops(around: &[(Budget, Sum)], own: (Budget, Sum)) -> Option<&'static str> {
    let is_spent = |(budget, sum): &(Budget, Sum)| {
        let cost = budget.cost.filter(|one| !one.graceful);
        let tokens = budget.output_tokens.filter(|one| !one.graceful);
        let cost = cost.is_some_and(|one| dollars(sum.1) >= one.most);
        let tokens = tokens.is_some_and(|one| sum.2 >= one.most as i64);
        [(cost, "CostExceeded"), (tokens, "OutputTokensExceeded")]
    };
    let of = |all: &[(Budget, Sum)]| {
        let all: Vec<_> = all.iter().map(is_spent).collect();
        let kind = |at: usize| all.iter().find(|one| one[at].0).map(|one| one[at].1);
        kind(0).or(kind(1))
    };
    of(around).or(of(&[own]))
}

/// REQ-DAEMON-044: a limit that is not graceful cuts a turn off as it is reached, whether of a
/// call around it or of the turn itself, though a graceful one of its call was spent before.
#[tokio::test(flavor = "multi_thread")]
async fn a_hard_limit_holds_around_a_tighter_graceful_one() {
    let cases = [
        // The turn goes on past the one dollar of its call, and not past the five of the epic.
        (json!(null), 5.0, true),
        (json!(null), 4.0, false),
        (
            json!({"cost": 2.0, "graceful": {"duration": true, "cost": false, "output_tokens": true}}),
            2.0,
            true,
        ),
        // A hard limit of its own is of that alone, and the other holds as its call has it.
        (
            json!({"duration": 600.0, "graceful": {"duration": false, "cost": false, "output_tokens": false}}),
            4.0,
            false,
        ),
    ];
    for (own, spends, is_cut) in cases {
        let flow = json!({"agents": [agent("worker", json!(null))]});
        let mut bench = Bench::new(flow.clone());
        bench.launch.budget.cost = limit(5.0, false);
        let steps = Steps::new(|prompt| prompt.parse().unwrap());
        steps.at(move |moment, _| match moment {
            // It has spent that, and works on until it is stopped.
            Moment::Answered if is_cut => Then::Holds,
            _ => Then::GoesOn,
        });
        bench.agents = Some(Arc::new(Stepped(steps.clone())));
        let spec = bench.launch.spec.clone();
        let ran = bench.runs(|wire: Wire| async move {
            let top = wire.begins(&spec).await?;
            let worker = &top["agents"]["worker"]["agent"];
            let given = json!({"agents": {"worker": worker}, "budget": {"cost": 1.0}});
            let sub = wire.call("call.begin", begins(&top, flow, given)).await?;
            let agent = &sub["agents"]["worker"]["agent"];
            let session = wire.opens(agent).await?;
            let mut more = json!({"prompt": spends.to_string()});
            if !own.is_null() {
                more["budget"] = own;
            }
            let answered = wire.turns(&sub, (agent, &session), more).await;
            if is_cut {
                assert_eq!(answered.unwrap_err().kind(), "CostExceeded");
            } else {
                answered?;
            }
            Ok(json!({"value": null}))
        });
        limited(async { ran.await.unwrap() }).await;
        assert_eq!(steps.spent().cost, spends);
    }
}

/// REQ-DAEMON-044: a turn is never sent where another reached a hard limit since it was looked at.
#[test]
fn a_turn_that_begins_as_a_limit_is_reached_is_stopped_first() {
    let own = Budget {
        cost: limit(1.0, false),
        ..Budget::default()
    };
    let top = call(0, None, own);
    let mut going = Turns::default();
    let begins = || {
        let limits = top.limits(None, Instant::now(), Counting::Unknown);
        let limits = limits.unwrap().limits;
        Bound::new(&top, None, "a", limits, Counting::Unknown)
    };
    let (first, late) = (begins(), begins());
    going.holds(&first, Counting::Unknown);
    let more = Usage {
        cost: 1.0,
        ..Usage::default()
    };
    assert!(going.spends(&first, more, Counting::Unknown).is_none());
    assert!(first.failure().is_none(), "its own driver stops it");
    assert!(late.failure().is_none());
    going.holds(&late, Counting::Unknown);
    assert_eq!(late.failure().unwrap().kind, "CostExceeded");
}

struct Turn {
    /// The calls around it, by their places.
    around: Vec<usize>,
    own: Budget,
    bound: Arc<Bound>,
    limits: crate::seam::agent::Limits,
    spent: Sum,
    under_way: bool,
    stopped: Option<&'static str>,
}

impl Turn {
    /// Whether its driver has stopped it, for what it was given to spend.
    fn is_done_for(&self) -> bool {
        let limits = &self.limits;
        let cost = limits.cost.filter(|_| !limits.cost_graceful);
        let tokens = limits
            .output_tokens
            .filter(|_| !limits.output_tokens_graceful);
        cost.is_some_and(|most| dollars(self.spent.1) >= most)
            || tokens.is_some_and(|most| self.spent.2 >= most as i64)
    }
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(512))]

    /// REQ-DAEMON-044, pbt: no turn goes on past the booking, of any turn, that spent a hard limit
    /// over it, whatever a graceful one has left, none is stopped before, and each call has spent what was booked under it, once.
    #[test]
    fn none_goes_on_past_the_booking_that_reached_a_limit(
        calls in proptest::collection::vec((any::<prop::sample::Index>(), budgets()), 1..6),
        turns in proptest::collection::vec((any::<prop::sample::Index>(), budgets()), 1..10),
        at_once in 0_usize..10,
        steps in proptest::collection::vec(
            (any::<prop::sample::Index>(), -2_i64..6, 0_i64..4, 0_u8..8), 0..60,
        ),
    ) {
        let mut tree: Vec<(Arc<Call>, Option<usize>)> = Vec::new();
        for (parent, budget) in calls {
            let parent = (!tree.is_empty()).then(|| parent.index(tree.len()));
            let above = parent.map(|one| &tree[one].0);
            let made = call(tree.len() as u64, above, budget);
            tree.push((made, parent));
        }
        let mut sums = vec![Sum::default(); tree.len()];
        let mut going = Turns::default();
        let mut begun: Vec<Option<Turn>> = turns.iter().map(|_| None).collect();
        let first = (0..at_once.min(turns.len())).map(|one| (one, None));
        let after = steps.into_iter().map(|(which, cost, tokens, ends)| {
            (which.index(turns.len()), Some((cost, tokens, ends == 0)))
        });
        for (which, does) in first.chain(after) {
            if begun[which].is_none() {
                let (of, own) = &turns[which];
                let of = of.index(tree.len());
                let limits = tree[of].0.limits(Some(own), Instant::now(), Counting::Unknown);
                // One that has nothing left is never begun.
                let Ok(held) = limits else { continue };
                let bound = Bound::new(&tree[of].0, Some(own), "a", held.limits, Counting::Unknown);
                going.holds(&bound, Counting::Unknown);
                prop_assert!(bound.failure().is_none());
                let around = std::iter::successors(Some(of), |one| tree[*one].1).collect();
                begun[which] = Some(Turn {
                    around, own: *own, bound, limits: held.limits, spent: Sum::default(),
                    under_way: true, stopped: None,
                });
            }
            let Some((eighths, tokens, ends)) = does else { continue };
            let turn = begun[which].as_mut().unwrap();
            let more = Usage {
                cost: dollars(eighths),
                output_tokens: tokens as u64,
                ..Usage::default()
            };
            prop_assert!(going.spends(&turn.bound, more, Counting::Unknown).is_none());
            turn.spent.adds(eighths, tokens);
            for one in &turn.around {
                sums[*one].adds(eighths, tokens);
            }
            for one in begun.iter_mut().flatten().filter(|one| one.under_way) {
                let around = one.around.iter().map(|at| (tree[*at].0.own.unwrap(), sums[*at]));
                let around: Vec<_> = around.collect();
                let why = stops(&around, (one.own, one.spent)).filter(|_| !one.is_done_for());
                one.stopped = one.stopped.or(why);
            }
            // What comes once a turn is over still counts, and stops the others.
            if ends {
                let turn = begun[which].as_mut().unwrap();
                turn.under_way = false;
                going.drops(&turn.bound);
            }
            for one in begun.iter().flatten() {
                let why = one.bound.failure().map(|why| why.kind);
                prop_assert_eq!(why.as_deref(), one.stopped);
            }
            for (one, sum) in tree.iter().zip(&sums) {
                let spent = one.0.usage();
                prop_assert_eq!((spent.cost, spent.output_tokens), (dollars(sum.0), sum.2 as u64));
            }
        }
    }
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(128))]

    /// REQ-DAEMON-044, pbt: turns that book at the very same time are stopped alike, and each
    /// booking of theirs is counted once.
    #[test]
    fn turns_that_book_at_once_are_stopped_together(
        most in 1_i64..40,
        all in proptest::collection::vec(proptest::collection::vec(0_i64..6, 1..12), 2..7),
    ) {
        let own = Budget { cost: limit(dollars(most), false), ..Budget::default() };
        let top = call(0, None, own);
        let going = Mutex::new(Turns::default());
        let turns: Vec<_> = all.iter().enumerate().map(|(at, _)| {
            let sub = call(at as u64 + 1, Some(&top), Budget::default());
            // What its driver was given is no limit here: only the others' spending is.
            let bound = Bound::new(&sub, None, "a", Default::default(), Counting::Unknown);
            lock(&going).holds(&bound, Counting::Unknown);
            bound
        }).collect();
        std::thread::scope(|scope| {
            for (turn, books) in turns.iter().zip(&all) {
                let (going, top) = (&going, &top);
                scope.spawn(move || for one in books {
                    let more = Usage { cost: dollars(*one), ..Usage::default() };
                    let _ = lock(going).spends(turn, more, Counting::Unknown);
                    let is_spent = top.usage().cost >= dollars(most);
                    // Read first, another may have booked since: stopped with that one too.
                    assert!(!is_spent || { drop(lock(going)); turn.failure().is_some() });
                });
            }
        });
        let whole: i64 = all.iter().flatten().sum();
        prop_assert_eq!(top.usage().cost, dollars(whole));
        for turn in &turns {
            prop_assert_eq!(turn.failure().is_some(), whole >= most);
        }
    }
}

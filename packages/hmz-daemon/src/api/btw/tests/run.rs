use proptest::prelude::*;
use serde_json::{Value, json};

use crate::api::btw::following::Following;
use crate::api::btw::prompts::{Counted, Progress, Snapshot, Spent};

fn event(run: u64, agent: &str, kind: &str, mono: f64) -> Value {
    json!({
        "type": "event", "seq": 1, "run": run, "agent": agent, "kind": kind, "text": "",
        "tokens": {}, "spent": {}, "cost": null, "mono": mono,
    })
}

fn result(agent: &str, mono: f64, tokens: Value, spent: Value, cost: Value) -> Value {
    let mut said = event(1, agent, "result", mono);
    (said["tokens"], said["spent"], said["cost"]) = (tokens, spent, cost);
    said
}

fn started(run: u64) -> Value {
    json!({"type": "started", "seq": 1, "run": run, "began": 100.0})
}

fn opened(run: u64, agent: &str, counts: &[&str]) -> Value {
    json!({
        "type": "opened", "seq": 1, "run": run, "agent": agent, "key": format!("{agent}/1"),
        "model": "opus", "role": "builder", "counts": counts, "person": false,
    })
}

fn follows(messages: &[Value]) -> Following {
    let mut following = Following::default();
    for one in messages {
        following.told(one);
    }
    following
}

/// `btw.ask`: who worked, who handed on, what was spent and how far the run is.
#[test]
fn a_run_is_told_as_its_records_say_it() {
    let mut begins = event(1, "A", "begins", 110.0);
    begins["text"] = json!("do it\n\nand this too");
    let mut thinks = event(1, "A", "reasoning", 111.0);
    thinks["text"] = json!("a secret");
    let kinds = json!({"input": 90, "output": 30});
    let following = follows(&[
        started(1),
        opened(1, "A", &["input", "output"]),
        opened(1, "B", &["input", "output", "cache_read"]),
        begins,
        thinks,
        result("A", 160.0, json!({"opus": 120}), kinds.clone(), json!(0.5)),
        event(1, "A", "ends", 161.0),
        event(1, "B", "begins", 162.0),
        result(
            "B",
            163.0,
            json!({"opus": 90, "mini": 30}),
            kinds,
            json!(0.2),
        ),
        // Of the run unwinding behind this one.
        event(0, "Z", "begins", 164.0),
        json!({"type": "printed", "seq": 1, "text": "round  2\n"}),
        json!({"type": "run", "state": "running", "flow": "ralph", "task": "t"}),
        json!({"type": "calls", "calls": [{"name": "ralph"}, {"name": "sub"}]}),
        json!({"type": "waiting", "queued": [{}, {}], "given": [{}]}),
        json!({"type": "pending", "pending": [{"mode": "listen"}]}),
    ]);
    let said = following.snapshot("/w", 200.0);
    let seen: Vec<_> = said
        .observations
        .iter()
        .map(|one| (&*one.kind, &*one.text))
        .collect();
    let observed = [
        ("begins", "do it"),
        ("result", ""),
        ("ends", "turn ended"),
        ("begins", ""),
        ("result", ""),
        ("flow", "round 2"),
    ];
    assert_eq!(seen, observed);
    let agent = |agent: &str, working| Progress {
        agent: agent.into(),
        model: "opus".into(),
        turns: 1,
        working,
        role: "builder".into(),
    };
    let counted = |kind: &str, tokens, whole| Counted {
        kind: kind.into(),
        tokens,
        whole,
    };
    let expected = Snapshot {
        flow: "ralph ▸ sub".into(),
        task: "t".into(),
        workspace: "/w".into(),
        elapsed: 100.0,
        finished: false,
        agents: vec![agent("A", false), agent("B", true)],
        handovers: vec![("A".into(), "B".into(), 1)],
        observations: said.observations.clone(),
        waiting: 3,
        // A turn on two models says what neither of them cost.
        spent: vec![
            Spent {
                model: "opus".into(),
                tokens: 210,
                rate: 0.525,
                dollars: None,
            },
            Spent {
                model: "mini".into(),
                tokens: 30,
                rate: 0.075,
                dollars: None,
            },
        ],
        // One of the two harnesses counts no cached read.
        kinds: vec![
            counted("input", 180.0, true),
            counted("output", 60.0, true),
            counted("cache_read", 0.0, false),
        ],
        waiting_for_input: true,
    };
    assert_eq!(said, expected);
    assert!(following.knows("A/1") && !following.knows("A/2"));
}

/// Of one model alone, what each turn cost adds up, its rate is of the last five minutes, and
/// tokens of no kind leave every kind a floor. A run that ended stands as it did then.
#[test]
fn what_a_run_spent_is_never_overstated() {
    let mut following = follows(&[
        started(1),
        result(
            "A",
            110.0,
            json!({"opus": 100}),
            json!({"output": 100}),
            json!(0.25),
        ),
        result(
            "A",
            460.0,
            json!({"opus": 60}),
            json!({"output": 30}),
            json!(0.5),
        ),
    ]);
    let spent = following.snapshot("/w", 500.0).spent;
    let opus = Spent {
        model: "opus".into(),
        tokens: 160,
        rate: 0.1,
        dollars: Some(0.75),
    };
    assert_eq!(spent, [opus]);
    let kinds = following.snapshot("/w", 500.0).kinds;
    let floor = Counted {
        kind: "output".into(),
        tokens: 130.0,
        whole: false,
    };
    assert_eq!(kinds, [floor]);
    following.told(&json!({"type": "ended", "seq": 1, "run": 1, "mono": 600.0}));
    assert_eq!(following.snapshot("/w", 9000.0).elapsed, 500.0);
}

/// A run whose start was too long ago to be told is followed from what is told of it, and a
/// session still open is known by the snapshot that says so.
#[test]
fn a_run_whose_start_was_let_go_of_is_followed() {
    let mut following = follows(&[
        event(3, "A", "begins", 50.0),
        json!({"type": "sessions", "run": 3, "open": ["A/7"], "working": ["A/7"]}),
        json!({"type": "live", "seq": 1}),
    ]);
    assert!(following.knows("A/7"));
    assert_eq!(following.snapshot("/w", 60.0).elapsed, 10.0);
    following.told(&started(4));
    assert_eq!(following.snapshot("/w", 110.0).observations, []);
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(256))]

    /// Whatever turns two agents take, as many are counted as begun, an agent works while one
    /// of its is open, and the kinds of what was spent come to the tokens spent.
    #[test]
    fn turns_and_tokens_add_up(moves in prop::collection::vec((0..2usize, 0..3u8, 0..500u32), 0..60)) {
        let mut following = follows(&[started(1), opened(1, "A", &[]), opened(1, "B", &[])]);
        let (mut turns, mut open, mut tokens) = ([0u64; 2], [0u64; 2], 0u64);
        for (who, does, count) in moves {
            let agent = ["A", "B"][who];
            match does {
                0 => {
                    following.told(&event(1, agent, "begins", 101.0));
                    turns[who] += 1;
                    open[who] += 1;
                }
                1 => {
                    following.told(&event(1, agent, "ends", 101.0));
                    open[who] = open[who].saturating_sub(1);
                }
                _ => {
                    let spent = json!({"input": count / 2, "output": count - count / 2});
                    let said = json!({agent: count});
                    following.told(&result(agent, 101.0, said, spent, Value::Null));
                    tokens += u64::from(count);
                }
            }
        }
        let said = following.snapshot("/w", 102.0);
        for (at, one) in said.agents.iter().enumerate() {
            prop_assert_eq!((one.turns, one.working), (turns[at], open[at] > 0));
        }
        prop_assert_eq!(said.spent.iter().map(|one| one.tokens).sum::<u64>(), tokens);
        let kinds: f64 = said.kinds.iter().map(|one| one.tokens).sum();
        prop_assert!((kinds - tokens as f64).abs() < 1e-6);
        prop_assert!(said.kinds.iter().all(|one| one.whole));
    }
}

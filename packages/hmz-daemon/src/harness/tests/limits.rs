//! Turns held to what they may spend.

use std::time::Instant;

use super::*;
use crate::seam::agent::{Opened, Said, Watch};
use crate::seam::reach::Clock as _;

fn hard() -> Limits {
    Limits {
        cost_graceful: false,
        output_tokens_graceful: false,
        deadline_graceful: false,
        ..Limits::default()
    }
}

fn within(limits: Limits, prompt: &str) -> TurnRequest {
    TurnRequest {
        limits,
        ..asks(prompt)
    }
}

fn wrote(tokens: u64) -> serde_json::Value {
    json!({"charge": {"m": {"output": tokens}}})
}

/// REQ-DAEMON-044: a turn is cut off at the limit it reaches, and one within them is not.
#[tokio::test]
async fn req_daemon_044_a_turn_is_cut_off_at_its_limit() {
    let bench = Bench::new();
    let session = bench.session().await;
    let script = does(json!([wrote(2), {"say": "two"}, wrote(3), {"wait": 1}]));
    let cost = Limits {
        cost: Some(3.0),
        ..hard()
    };
    let tokens = Limits {
        output_tokens: Some(3),
        ..hard()
    };
    let said = [
        (cost, "CostExceeded", "the turn spent $3.0000 of $3.0000"),
        (
            tokens,
            "OutputTokensExceeded",
            "the turn wrote 3 of 3 output tokens",
        ),
    ];
    for (limits, kind, message) in said {
        let answer = session.turn(within(limits, &script), bench.spent.clone());
        assert_eq!(why(answer.await), (kind.to_owned(), message.to_owned()));
        let cut = "turn cut off: its budget is spent";
        assert_eq!(bench.said("notice").pop().as_deref(), Some(cut));
        assert_eq!(bench.said("result").pop().as_deref(), Some("two"));
    }
    assert_eq!(bench.spent().cost, 6.0);
    assert_eq!(session.usage().output_tokens, 6);
    let enough = Limits {
        cost: Some(3.5),
        ..hard()
    };
    let script = does(json!([wrote(3), {"say": "all"}]));
    let answer = session.turn(within(enough, &script), bench.spent.clone());
    assert_eq!(answer.await, text("all"));
}

/// REQ-DAEMON-044: a graceful limit lets the turn end, and nothing is sent for the next.
#[tokio::test]
async fn req_daemon_044_a_graceful_limit_lets_a_turn_end() {
    let bench = Bench::new();
    let session = bench.session().await;
    let limits = Limits {
        cost: Some(1.0),
        ..Limits::default()
    };
    let script = does(json!([wrote(3), {"say": "all"}]));
    let answer = session.turn(within(limits, &script), bench.spent.clone());
    assert_eq!(answer.await, text("all"));

    let now = bench.clock.now();
    let before = [
        (
            Some(0.0),
            None,
            None,
            "CostExceeded",
            "the turn has no money left to spend",
        ),
        (
            None,
            Some(0),
            None,
            "OutputTokensExceeded",
            "the turn has no output tokens left to write",
        ),
        (
            None,
            None,
            Some(now),
            "DurationExceeded",
            "the turn's deadline has passed",
        ),
    ];
    for (cost, output_tokens, deadline, kind, message) in before {
        let limits = Limits {
            cost,
            output_tokens,
            deadline,
            ..Limits::default()
        };
        let answer = session.turn(within(limits, "echo a"), bench.spent.clone());
        assert_eq!(why(answer.await), (kind.to_owned(), message.to_owned()));
    }
    assert_eq!(bench.prompts("double").len(), 1);
}

/// REQ-DAEMON-044: a turn past its deadline is cut off, and its hooks are not asked.
#[tokio::test]
async fn req_daemon_044_a_turn_is_cut_off_at_its_deadline() {
    let bench = Bench::new().still();
    let stopped = bench.hangs(HookKind::Stop, |_| {
        Ok(Verdict::Stop {
            block: true,
            reason: "on".into(),
        })
    });
    let session = bench.session().await;
    let deadline: Instant = bench.clock.now() + Duration::from_secs(60);
    let limits = Limits {
        deadline: Some(deadline),
        ..hard()
    };
    let asked = within(limits, &does(json!([{"say": "at it"}, {"wait": 1}])));
    let taken = bench.takes(&session, asked, "text").await;
    bench.clock.passes(Duration::from_secs(59));
    tokio::time::sleep(Duration::from_millis(30)).await;
    assert!(!taken.is_finished());
    bench.clock.passes(Duration::from_secs(1));
    let (kind, message) = why(taken.await.unwrap());
    assert_eq!(kind, "DurationExceeded");
    assert_eq!(message, "the turn ran past its deadline");
    assert!(lock(&stopped.asked).is_empty());
    assert_eq!(bench.spent().duration, 60.0);
}

/// REQ-DAEMON-044: a turn past its limit is not walked on, nor steered on.
#[tokio::test]
async fn req_daemon_044_nothing_follows_a_limit() {
    let here = "double/m:high";
    let mut roots = HashMap::new();
    roots.insert(here, vec![take(here), take(here)]);
    let book = Book {
        roots,
        ..Book::default()
    };
    let bench = Bench::new().walked(book);
    let session = bench.session().await;
    let limits = Limits {
        cost: Some(1.0),
        ..hard()
    };
    let script = does(json!([wrote(3), failing("throttled")]));
    let answer = session.turn(within(limits, &script), bench.spent.clone());
    assert_eq!(why(answer.await).0, "CostExceeded");
    assert_eq!(bench.prompts("double").len(), 1);
}

/// REQ-HRNDRV-012, REQ-DAEMON-044: each attempt is charged at the model that served it, and a
/// report that comes late is still its own turn's.
#[tokio::test]
async fn req_hrndrv_012_every_attempt_is_charged() {
    let here = "double/m:high";
    let mut roots = HashMap::new();
    roots.insert(here, vec![take(here), take("other/n")]);
    let bench = Bench::new().walked(Book {
        roots,
        ..Book::default()
    });
    bench.installs("other", |said| said);
    let session = bench.session().await;
    let there = json!([{"charge": {"n": {"output": 5}}}, {"say": "there"}]);
    let here = json!([wrote(3), failing("refused")]);
    let script = does(json!({"double": here, "other": there}));
    assert_eq!(bench.turn(&session, &script).await, text("there"));
    let spent = bench.spent();
    assert_eq!((spent.cost, spent.output_tokens), (13.0, 8));
    assert_eq!(spent.counting, Counting::Exact);

    let late = Arc::new(Spent::default());
    let script = does(json!([{"late": {"m": {"output": 4}}}, wrote(1), {"say": "on"}]));
    let limits = Limits {
        cost: Some(1.5),
        ..hard()
    };
    let answer = session.turn(within(limits, &script), late.clone()).await;
    assert_eq!(answer, text("on"));
    assert_eq!(lock(&late.0).cost, 1.0);
    assert_eq!(bench.spent().cost, 14.0);
    assert_eq!(session.usage().cost, 15.0);
}

/// REQ-HRNDRV-013: a harness is told whether a limit on money must hold its turn.
#[tokio::test]
async fn req_hrndrv_013_a_strict_cap_is_told() {
    use crate::wire::harness::Strictness;
    let bench = Bench::new();
    let limits = |cost| Limits {
        cost,
        ..Limits::default()
    };
    for (strictness, cost, capped) in [
        (Strictness::Off, Some(9.0), false),
        (Strictness::Accounted, Some(9.0), true),
        (Strictness::Exact, Some(9.0), true),
        (Strictness::Exact, None, false),
        (Strictness::Exact, Some(f64::INFINITY), false),
    ] {
        let how = How {
            strictness: Some(strictness),
            ..How::default()
        };
        let agent = bench.harnesses().open("double/m", how).await.unwrap();
        let session = agent.open(bench.opening()).await.unwrap();
        let answer = session.turn(within(limits(cost), "echo a"), bench.spent.clone());
        let answer = answer.await;
        if capped && strictness == Strictness::Exact {
            // What the double spends is accounted at best.
            assert_eq!(why(answer).0, "HarnessUnrecoverable");
        } else {
            assert_eq!(answer, text("a"));
        }
        let told = bench.asked("double", "turn.start").pop().unwrap();
        assert_eq!(told["strictly_capped"], capped, "{cost:?}");
    }
}

/// Its driver, told to stop and not what for, says that it was interrupted: what it was cut off for
/// is told instead.
#[tokio::test]
async fn a_turn_cut_off_here_is_told_of_with_what_it_was_for() {
    let bench = Bench::new();
    let session = bench.session().await;
    let says = [
        "cutting the turn off: interrupted",
        "turn cut off: interrupted",
    ];
    let holds = json!([{"say": "at it"}, wrote(3), {"wait": 1, "notices": says}]);
    let told = |why: &str| {
        [
            format!("cutting the turn off: {why}"),
            format!("turn cut off: {why}"),
        ]
    };

    let taken = bench
        .takes(&session, asks(&does(holds.clone())), "text")
        .await;
    session.steer("echo turned", false).await.unwrap();
    assert_eq!(taken.await.unwrap(), text("turned"));
    assert_eq!(bench.said("notice"), told("steered"));

    let limits = Limits {
        output_tokens: Some(3),
        ..hard()
    };
    let spent = session.turn(within(limits, &does(holds.clone())), bench.spent.clone());
    spent.await.unwrap_err();
    assert_eq!(bench.said("notice")[2..], told("its budget is spent"));
    // What took it there was told already, and is told of it.
    let last = lock(&bench.heard.spent).last().cloned();
    assert_eq!(last, Some(json!({"output": 3.0})));

    // Interrupted halfway, its agent may have spent more than it said.
    let halfway = json!({"charge": {"models": {"m": {"output": 3}}, "counting": "unknown"}});
    let holds = json!([{"say": "at it"}, halfway, {"wait": 1, "notices": says}]);
    let taken = bench.takes(&session, asks(&does(holds)), "text").await;
    session.interrupt();
    taken.await.unwrap().unwrap_err();
    assert_eq!(bench.said("notice")[4..], told("interrupted"));
    let last = lock(&bench.heard.spent).last().cloned();
    assert_eq!(last, Some(json!({})));
}

/// REQ-DAEMON-044, REQ-HRNDRV-014: a turn interrupted once its agent had said all it spent tells
/// it with its result, and one whose agent may have spent more tells nothing of it.
#[tokio::test]
async fn an_interrupted_turn_tells_what_it_spent_where_that_is_known() {
    let bench = Bench::new();
    let session = bench.session().await;
    for (counting, known) in [("exact", true), ("accounted", true), ("unknown", false)] {
        let charge = json!({"models": {"m": {"input": 2, "output": 3}}, "counting": counting});
        let steps = json!([{"charge": charge}, {"say": "at it"}, {"wait": 1}]);
        let taken = bench.takes(&session, asks(&does(steps)), "text").await;
        session.interrupt();
        taken.await.unwrap().unwrap_err();
        let told = lock(&bench.heard.spent).last().cloned();
        let spent = json!({"input": 2.0, "output": 3.0});
        let expected = if known { spent } else { json!({}) };
        assert_eq!(told, Some(expected), "{counting}");
    }
}

/// A machine held from the second round on, until past any deadline.
struct Held(Arc<Heard>, Arc<FakeClock>, Mutex<usize>);

#[async_trait]
impl Watch for Held {
    fn opened(&self, session: &Arc<dyn AgentSession>, about: &Opened) {
        self.0.opened(session, about);
    }
    fn said(&self, session: &Arc<dyn AgentSession>, said: &Said) {
        self.0.said(session, said);
    }
    fn wrote(&self, session: &Arc<dyn AgentSession>, line: &str) {
        self.0.wrote(session, line);
    }
    fn closed(&self, session: &Arc<dyn AgentSession>) {
        self.0.closed(session);
    }
    async fn may_begin(&self, session: &Arc<dyn AgentSession>, takes: bool) -> Vec<String> {
        let before = std::mem::replace(&mut *lock(&self.2), 1);
        if before > 0 {
            self.1.passes(Duration::from_secs(3600));
            std::future::pending::<()>().await;
        }
        self.0.may_begin(session, takes).await
    }
    fn given(&self, session: &Arc<dyn AgentSession>) {
        self.0.given(session);
    }
}

/// REQ-DAEMON-044: a round cut off before its agent was asked anything spent nothing, whatever the
/// one before it did.
#[tokio::test]
async fn a_round_no_agent_was_asked_for_spent_nothing() {
    let bench = Bench::new().still();
    let on = |_| {
        Ok(Verdict::Stop {
            block: true,
            reason: "on".into(),
        })
    };
    bench.hangs(HookKind::Stop, on);
    let watch = Held(bench.heard.clone(), bench.clock.clone(), Mutex::default());
    let opening = Opening {
        watch: Arc::new(watch),
        ..bench.opening()
    };
    let session = bench.agent("double/m:high").await.open(opening).await;
    let session = session.unwrap();
    let limits = Limits {
        deadline: Some(bench.clock.now() + Duration::from_secs(60)),
        ..hard()
    };
    let script = does(json!([wrote(3), {"say": "one"}]));
    let answer = session.turn(within(limits, &script), bench.spent.clone());
    assert_eq!(why(answer.await).0, "DurationExceeded");
    assert_eq!(bench.said("result"), ["one", ""]);
    let told = lock(&bench.heard.spent).clone();
    assert_eq!(told, [json!({"output": 3.0}), json!({})]);
}

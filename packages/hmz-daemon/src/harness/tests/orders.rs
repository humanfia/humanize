//! What holds of a turn in whatever order its driver, its hooks and people come in.

use proptest::prelude::*;
use proptest::test_runner::{TestCaseError, TestRunner};

use super::*;

/// What a person does while a turn waits for a word.
#[derive(Debug, Clone, Copy)]
enum Does {
    Interrupts,
    Leaves,
    Queues,
    Cuts,
}

/// Runs a property over one session, so that a hundred cases start one process.
fn holds<T: std::fmt::Debug>(
    of: &impl Strategy<Value = T>,
    each: impl AsyncFn(&Bench, &Arc<dyn AgentSession>, T) -> Result<(), TestCaseError>,
) {
    let runtime = tokio::runtime::Runtime::new().unwrap();
    let bench = Bench::new();
    let session = runtime.block_on(bench.session());
    let mut runner = TestRunner::new(ProptestConfig {
        cases: 150,
        failure_persistence: None,
        ..ProptestConfig::default()
    });
    let ran = runner.run(of, |one| runtime.block_on(each(&bench, &session, one)));
    ran.unwrap();
    runtime.block_on(async { bench.harnesses().close().await });
}

/// INV-HRNDRV-003: whoever follows a turn hears what its agent said in the order it was said,
/// all of it between the turn's beginning and its result.
#[test]
fn inv_hrndrv_003_what_is_said_is_told_in_order() {
    let kind = prop_oneof![
        Just("text"),
        Just("tool"),
        Just("reasoning"),
        Just("notice")
    ];
    let said = proptest::collection::vec((kind, "[a-z ]{0,8}", any::<bool>()), 0..12);
    holds(&said, async |bench, session, said| {
        let before = bench.heard.all().len();
        let mut steps = Vec::new();
        for (kind, text, charged) in &said {
            steps.push(json!({"event": kind, "text": text}));
            if *charged {
                steps.push(json!({"charge": {"m": {"output": 1}}}));
            }
        }
        let answer = bench.turn(session, &does(json!([steps]))).await;
        prop_assert!(answer.is_ok(), "{answer:?}");
        let heard = bench.heard.all().split_off(before);
        let whole = said.into_iter().map(|one| (one.0.to_owned(), one.1));
        let whole: Vec<_> = whole.collect();
        prop_assert_eq!(&heard[0].0, "begins");
        prop_assert_eq!(&heard[1..heard.len() - 2], &whole[..]);
        prop_assert_eq!(&heard[heard.len() - 2].0, "result");
        prop_assert_eq!(&heard[heard.len() - 1].0, "ends");
        Ok(())
    });
}

/// INV-HRNDRV-004, REQ-HRNDRV-014: each turn comes to one answer, whatever is done to it
/// meanwhile and in whatever order, and the session takes the next.
#[test]
fn inv_hrndrv_004_a_turn_is_answered_once() {
    let one = prop_oneof![
        Just(Does::Interrupts),
        Just(Does::Leaves),
        Just(Does::Queues),
        Just(Does::Cuts),
    ];
    let done = proptest::collection::vec((one, 0..3u8), 1..5);
    holds(&done, async |bench, session, done| {
        let before = bench.heard.all().len();
        let waits = asks(&does(json!([{"say": "at it"}, {"wait": 1}])));
        let taken = bench.takes(session, waits, "text").await;
        for (one, yields) in &done {
            for _ in 0..*yields {
                tokio::task::yield_now().await;
            }
            match one {
                Does::Interrupts => session.interrupt(),
                Does::Leaves => taken.abort(),
                Does::Queues => drop(session.steer("echo q", true).await),
                Does::Cuts => drop(session.steer("echo c", false).await),
            }
        }
        let stopped = done
            .iter()
            .any(|one| matches!(one.0, Does::Interrupts | Does::Leaves));
        let answered = tokio::time::timeout(Duration::from_secs(20), taken).await;
        let answered = answered
            .unwrap_or_else(|_| panic!("never answered, and no turn after it is: {done:?}"));
        if !stopped {
            let answer = answered.unwrap();
            prop_assert!(answer.is_ok(), "{answer:?}");
        }
        prop_assert_eq!(bench.turn(session, "echo next").await, text("next"));
        let heard = bench.heard.all().split_off(before);
        let mut open = false;
        for (kind, _) in heard {
            if kind == "begins" {
                prop_assert!(!open);
                open = true;
            } else {
                prop_assert!(open, "{kind} came between turns");
                open = kind != "ends";
            }
        }
        prop_assert!(!open);
        Ok(())
    });
}

//! Turns given up while their driver is still at them, and the moments that come meanwhile.

use super::*;

/// Steps of a turn that says something, then waits for the verdict of a hook.
fn held(after: serde_json::Value) -> String {
    let gate = json!({"hook": {"hook": "pre_tool_use", "tool": "sh", "input": {}}});
    let mut steps = vec![json!({"say": "at it"}), gate];
    steps.extend(after.as_array().unwrap().iter().cloned());
    does(json!(steps))
}

fn lets(_: Moment) -> Result<Verdict, Failure> {
    Ok(Verdict::PreToolUse {
        block: false,
        reason: String::new(),
    })
}

/// REQ-HRNDRV-014, REQ-HRNDRV-015: while a turn nobody waits for is being stopped, a word and an
/// interruption are the next turn's.
#[tokio::test]
async fn req_hrndrv_015_a_turn_given_up_takes_no_word_meant_for_the_next() {
    let bench = Bench::new();
    let gate = bench.holds(HookKind::PreToolUse, lets);
    let session = bench.session().await;
    let mut rounds = 0;
    for stopped in [false, true] {
        let given_up = bench.takes(&session, asks(&held(json!([]))), "text").await;
        gate.asked_of(rounds / 2 + 1).await;
        given_up.abort();
        assert!(given_up.await.unwrap_err().is_cancelled());
        for now in [true, false] {
            let refused = session.steer("too late", now).await.unwrap_err();
            assert_eq!(refused.fields["refusal"], "no-turn");
        }

        let mut next = Box::pin(session.turn(asks("echo next"), bench.spent.clone()));
        let asked = tokio::time::timeout(Duration::ZERO, &mut next).await;
        assert!(asked.is_err());
        session.steer("and this", true).await.unwrap();
        session.steer("and that", false).await.unwrap();
        let between = session.interject("into it").await.unwrap_err();
        assert_eq!(between.fields["refusal"], "between-turns");
        if stopped {
            session.interrupt();
            let refused = session.steer("too late", true).await.unwrap_err();
            assert_eq!(refused.fields["refusal"], "no-turn");
        }
        gate.opens();
        if stopped {
            let failed = why(next.await);
            assert_eq!(failed.1, "the turn was interrupted");
        } else {
            let whole = "next\n\nand this\n\nand that";
            assert_eq!(next.await, text(whole));
        }
        rounds += 2;
    }
    assert_eq!(bench.prompts("double").len(), 3);
    assert_eq!(bench.turn(&session, "echo on").await, text("on"));
}

/// REQ-DAEMON-044, REQ-HRNDRV-015: a turn past its limit has no other round to put a word in.
#[tokio::test]
async fn req_daemon_044_a_turn_out_of_money_takes_no_word() {
    let bench = Bench::new();
    let gate = bench.holds(HookKind::PreToolUse, lets);
    let session = bench.session().await;
    let script = json!([
        {"charge": {"m": {"output": 5}}},
        {"say": "dear"},
        {"hook": {"hook": "pre_tool_use", "tool": "sh", "input": {}}},
    ]);
    let asked = TurnRequest {
        limits: Limits {
            cost: Some(1.0),
            cost_graceful: false,
            ..Limits::default()
        },
        ..asks(&does(script))
    };
    let taken = bench.takes(&session, asked, "text").await;
    for now in [true, false] {
        let refused = session.steer("go on", now).await.unwrap_err();
        assert_eq!(refused.fields["refusal"], "no-turn");
    }
    gate.opens();
    assert_eq!(why(taken.await.unwrap()).0, "CostExceeded");
}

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

/// REQ-HRNDRV-016: a moment that comes while its turn is being cut off is put to the hook hung on
/// it all the same, and a tool no hook refused by then is refused for that.
#[tokio::test]
async fn req_hrndrv_016_a_turn_being_cut_off_still_has_its_hooks() {
    let bench = Bench::new();
    let had = r#"["subagent-stop-hook", "steering"]"#;
    bench.serving("sends", had);
    let gate = bench.holds(HookKind::PreToolUse, |moment| {
        let Moment::PreToolUse { tool, .. } = moment else {
            panic!("{moment:?}")
        };
        Ok(Verdict::PreToolUse {
            block: tool == "rm",
            reason: "never that".into(),
        })
    });
    let noticed = bench.hangs(HookKind::Notification, |_| Ok(Verdict::Notification {}));
    let stopped = bench.hangs(HookKind::SubagentStop, |_| {
        Ok(Verdict::SubagentStop {
            block: true,
            reason: "look again".into(),
        })
    });
    let agent = bench.agent("sends/m").await;
    let session = agent.open(bench.opening()).await.unwrap();
    let after = json!([
        {"hook": {"hook": "pre_tool_use", "tool": "rm", "input": {}}},
        {"hook": {"hook": "permission_request", "tool": "sh", "input": {}}},
        {"hook": {"hook": "notification", "message": "still here"}},
        {"hook": {"hook": "subagent_stop", "subagent": "a-1", "said": "done"}},
    ]);
    let taken = bench.takes(&session, asks(&held(after)), "text").await;
    gate.asked_of(1).await;
    session.interrupt();
    gate.opens();
    gate.asked_of(2).await;
    gate.opens();
    assert_eq!(why(taken.await.unwrap()).1, "the turn was interrupted");

    let said = bench.said("text");
    let said: Vec<serde_json::Value> = said[1..]
        .iter()
        .map(|one| serde_json::from_str(one).unwrap())
        .collect();
    let refused = |why: &str| json!({"hook": "pre_tool_use", "block": true, "reason": why});
    let verdicts = [
        refused("the turn was cut off"),
        refused("never that"),
        json!({"hook": "permission_request", "allow": true, "reason": ""}),
        json!({"hook": "notification"}),
        json!({"hook": "subagent_stop", "block": true, "reason": "look again"}),
    ];
    assert_eq!(said, verdicts);
    assert_eq!(lock(&noticed.asked).len(), 1);
    assert_eq!(lock(&stopped.asked).len(), 1);
}

/// REQ-HRNDRV-016: a moment that comes once its turn is over has its hook too, whose failure is no
/// other turn's.
#[tokio::test]
async fn req_hrndrv_016_a_moment_after_its_turn_is_answered() {
    let bench = Bench::new();
    let tool = bench.hangs(HookKind::PreToolUse, lets);
    let session = bench.session().await;
    let after = |moment| does(json!([{"say": "over"}, {"after": moment}]));
    let sh = json!({"hook": "pre_tool_use", "tool": "sh", "input": {}});
    assert_eq!(bench.turn(&session, &after(sh)).await, text("over"));
    tool.asked_of(1).await;
    let answered = bench.verdict("double", "pre_tool_use").await;
    assert_eq!(answered["result"]["block"], false);

    let gate = bench.holds(HookKind::Notification, |_| {
        Err(Failure::new("ValueError", "it broke"))
    });
    let note = json!({"hook": "notification", "message": "a subagent stopped"});
    assert_eq!(bench.turn(&session, &after(note)).await, text("over"));
    gate.asked_of(1).await;
    let waits = does(json!([{"say": "next"}, {"wait": 1}]));
    let taken = bench.takes(&session, asks(&waits), "text").await;
    gate.opens();
    let answered = bench.verdict("double", "it broke").await;
    assert_eq!(answered["error"]["data"]["kind"], "InternalError");
    session.steer("on", true).await.unwrap();
    assert_eq!(taken.await.unwrap(), text("next"));
}

/// REQ-HRNDRV-016: the end of its session is the last a hook is asked of: a moment that comes after
/// goes on as it would have, but for a tool, which does not run.
#[tokio::test]
async fn req_hrndrv_016_no_hook_is_asked_past_the_end_of_its_session() {
    let bench = Bench::new();
    let ended = bench.hangs(HookKind::SessionEnd, |_| Ok(Verdict::SessionEnd {}));
    let tool = bench.hangs(HookKind::PreToolUse, lets);
    let noticed = bench.hangs(HookKind::Notification, |_| Ok(Verdict::Notification {}));
    let session = bench.session().await;
    let closing = does(json!([
        {"closing": {"hook": "pre_tool_use", "tool": "sh", "input": {}}},
        {"closing": {"hook": "notification", "message": "bye"}},
        {"say": "over"},
    ]));
    assert_eq!(bench.turn(&session, &closing).await, text("over"));
    session.close().await;
    assert_eq!(lock(&ended.asked).len(), 1);
    let refused = bench.verdict("double", "pre_tool_use").await;
    let refused = &refused["result"];
    assert_eq!(refused["block"], true);
    assert_eq!(refused["reason"], "the turn was cut off");
    let noted = bench.verdict("double", "notification").await;
    assert_eq!(noted["result"], json!({"hook": "notification"}));
    assert!(lock(&tool.asked).is_empty());
    assert!(lock(&noticed.asked).is_empty());
}

/// What a hook around a turn failed with is what the turn fails with, also where it was interrupted
/// meanwhile.
#[tokio::test]
async fn a_turn_fails_with_what_its_hook_did() {
    let bench = Bench::new();
    let started = bench.holds(HookKind::SessionStart, |_| {
        Err(Failure::new("ValueError", "it broke"))
    });
    let session = bench.session().await;
    let mut turn = Box::pin(session.turn(asks("echo a"), bench.spent.clone()));
    tokio::select! {
        _ = &mut turn => panic!("it did not wait"),
        () = started.asked_of(1) => {}
    }
    session.interrupt();
    started.opens();
    assert_eq!(why(turn.await), ("ValueError".into(), "it broke".into()));
    assert!(bench.prompts("double").is_empty());
}

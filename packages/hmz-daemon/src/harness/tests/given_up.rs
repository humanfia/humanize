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

/// While a turn nobody waits for is being stopped, a word and an
/// interruption are the next turn's.
#[tokio::test]
async fn a_turn_given_up_takes_no_word_meant_for_the_next() {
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

/// A turn past its limit has no other round to put a word in.
#[tokio::test]
async fn a_turn_out_of_money_takes_no_word() {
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

/// REQ-HRNDRV-016: a tool whose hook failed is refused as its turn is cut off, and what the hook
/// failed with is whoever asked for the turn told, not the agent.
#[tokio::test]
async fn req_hrndrv_016_a_tool_is_not_refused_in_the_words_of_a_failure() {
    let bench = Bench::new();
    bench.serving("asks", r#"["permission-request-hook"]"#);
    let fails = |_| {
        Err(Failure::new(
            "ValueError",
            "no way to https://user:token@inside/",
        ))
    };
    bench.hangs(HookKind::PreToolUse, fails);
    bench.hangs(HookKind::PermissionRequest, fails);
    let agent = bench.agent("asks/m").await;
    let session = agent.open(bench.opening()).await.unwrap();
    for gate in ["pre_tool_use", "permission_request"] {
        let moment = json!({"hook": gate, "tool": "sh", "input": {}});
        let failed = bench.turn(&session, &does(json!([{"hook": moment}]))).await;
        assert_eq!(why(failed).0, "ValueError", "{gate}");
    }
    let all = bench.messages("asks").into_iter();
    let answers = all.filter(|one| one.get("method").is_none());
    let faults: Vec<_> = answers
        .filter_map(|one| one.get("error").cloned())
        .collect();
    assert_eq!(faults.len(), 2);
    for fault in faults {
        assert_eq!(fault["message"], "the turn was cut off");
        assert_eq!(fault["data"]["kind"], "InternalError");
    }
    assert_eq!(bench.said("notice"), ["turn cut off: interrupted"; 2]);
}

/// A hook that fails as its session starts keeps no other from its moment.
#[tokio::test]
async fn a_hook_that_fails_keeps_the_next_from_nothing() {
    let bench = Bench::new();
    bench.hangs(HookKind::SessionStart, |_| {
        Err(Failure::new("ValueError", "it broke"))
    });
    let submitted = bench.hangs(HookKind::UserPromptSubmit, |_| {
        Err(Failure::new("ValueError", "it broke too"))
    });
    let session = bench.session().await;
    let failed = bench.turn(&session, "echo a").await;
    assert_eq!(why(failed), ("ValueError".into(), "it broke".into()));
    assert_eq!(lock(&submitted.asked).len(), 1);
    assert!(bench.prompts("double").is_empty());
}

/// The end of its session is the last a hook is asked of, also of those that bracket a turn.
#[tokio::test]
async fn a_turn_held_past_the_end_of_its_session_asks_no_hook() {
    let bench = Bench::new();
    let started = bench.holds(HookKind::SessionStart, |_| {
        Ok(Verdict::SessionStart {
            context: String::new(),
        })
    });
    let submitted = bench.hangs(HookKind::UserPromptSubmit, |_| {
        Err(Failure::new("ValueError", "it was asked"))
    });
    let session = bench.session().await;
    let turn = tokio::spawn({
        let (session, sink) = (session.clone(), bench.spent.clone());
        async move { session.turn(asks("echo a"), sink).await }
    });
    started.asked_of(1).await;
    let closing = tokio::spawn({
        let session = session.clone();
        async move { session.close().await }
    });
    let closed = || !bench.asked("double", "session.close").is_empty();
    waited("session being closed", closed).await;
    started.opens();
    assert_eq!(why(turn.await.unwrap()).1, "the turn was interrupted");
    closing.await.unwrap();
    assert!(lock(&submitted.asked).is_empty());
}

/// A turn that was answered fails no more, which whoever a hook of it fails for is told.
#[test]
fn a_turn_answered_takes_no_failure() {
    let flight = turn::Flight::default();
    let broke = |why: &str| Failure::new("ValueError", why);
    assert!(flight.fails(broke("first")));
    assert!(flight.fails(broke("second")));
    assert_eq!(flight.answers().unwrap().message, "first");
    assert!(!flight.fails(broke("late")));
}

/// A session given up as it is opened is closed, whether or not it came to be.
#[tokio::test]
async fn a_session_given_up_as_it_opens_is_closed() {
    let bench = Bench::new();
    let session = bench.session().await;
    assert!(bench.turn(&session, "die").await.is_err());
    let held = bench.package("double").join("held");
    std::fs::write(&held, "").unwrap();
    let turn = tokio::spawn({
        let (session, sink) = (session.clone(), bench.spent.clone());
        async move { session.turn(asks("echo a"), sink).await }
    });
    let ids = |method: &str| {
        let asked = bench.asked("double", method);
        let ids = asked.iter().map(|one| one["session_id"].clone());
        ids.collect::<Vec<_>>()
    };
    waited("session being opened", || ids("session.open").len() == 2).await;
    session.interrupt();
    assert_eq!(why(turn.await.unwrap()).1, "the turn was interrupted");
    let closed = || ids("session.close") == ids("session.open")[1..];
    waited("session closed", closed).await;
    std::fs::remove_file(&held).unwrap();
    assert_eq!(bench.turn(&session, "echo b").await, text("b"));
    assert_eq!(ids("session.open").len(), 3);
}

/// Nor is one left open that is given up once it is, while its driver is still
/// asked what it is, as one whose package was changed is again.
#[tokio::test]
async fn a_session_given_up_once_it_is_open_is_closed() {
    let bench = Bench::new();
    let agent = bench.agent("double/m").await;
    let package = bench.package("double");
    std::fs::write(package.join("held"), "").unwrap();
    let opening = bench.opening();
    let opened = tokio::spawn(async move { agent.open(opening).await.map(drop) });
    let opens = || !bench.asked("double", "session.open").is_empty();
    waited("the session being opened", opens).await;
    std::fs::write(package.join("dumb"), "").unwrap();
    let manifest = std::fs::read(package.join("hmz.toml")).unwrap();
    std::fs::write(package.join("hmz.toml"), manifest).unwrap();
    let before = bench.asked("double", "driver.info").len();
    std::fs::remove_file(package.join("held")).unwrap();
    let asked = || bench.asked("double", "driver.info").len() > before;
    waited("driver being asked again", asked).await;
    let ids = |method: &str| {
        let asked = bench.asked("double", method);
        let ids = asked.iter().map(|one| one["session_id"].clone());
        ids.collect::<Vec<_>>()
    };
    assert_eq!(ids("session.open").len(), 1);
    assert!(ids("session.close").is_empty() && !opened.is_finished());
    opened.abort();
    assert!(opened.await.unwrap_err().is_cancelled());
    let closed = || ids("session.close") == ids("session.open");
    waited("session closed", closed).await;
    std::fs::remove_file(package.join("dumb")).unwrap();
}

/// Has a turn go on for ever, and cuts it off: until its driver is no longer waited for.
async fn stuck(
    bench: &Bench,
    session: &Arc<dyn AgentSession>,
) -> tokio::task::JoinHandle<Result<Answer, Failure>> {
    let ended = bench.package("double").join("ended");
    let _ = std::fs::remove_file(&ended);
    let before = bench.asked("double", "rpc.cancel").len();
    let stuck = does(json!([{"say": "at it"}, {"stuck": 1}]));
    let taken = bench.takes(session, asks(&stuck), "text").await;
    session.interrupt();
    let cancelled = || bench.asked("double", "rpc.cancel").len() > before;
    waited("turn being cut off", cancelled).await;
    passes(61).await;
    waited("end of its input", || ended.exists()).await;
    taken
}

/// Has that many seconds be over for whoever waits.
async fn passes(seconds: u64) {
    tokio::time::pause();
    tokio::time::advance(Duration::from_secs(seconds)).await;
    tokio::time::resume();
}

fn is_there(bench: &Bench) -> bool {
    let pid = std::fs::read_to_string(bench.package("double").join("pid")).unwrap();
    // SAFETY: a plain system call, which signals nothing.
    unsafe { libc::kill(pid.parse().unwrap(), 0) == 0 }
}

/// A driver whose turn does not stop has its input ended, and is left the time its
/// host takes to end what it runs before it is killed.
#[tokio::test]
async fn a_driver_that_will_not_stop_ends_what_it_runs() {
    let bench = Bench::new();
    let lingers = bench.package("double").join("lingers");
    std::fs::write(&lingers, "").unwrap();
    let session = bench.session().await;
    let taken = stuck(&bench, &session).await;
    // A host kills what it runs 12 seconds after its input ended.
    passes(15).await;
    tokio::time::sleep(Duration::from_millis(100)).await;
    assert!(is_there(&bench) && !taken.is_finished());
    std::fs::remove_file(&lingers).unwrap();
    assert_eq!(why(taken.await.unwrap()).1, "the turn was interrupted");
    assert_eq!(bench.spent().counting, Counting::Unknown);
    assert_eq!(bench.turn(&session, "echo on").await, text("on"));

    std::fs::write(&lingers, "").unwrap();
    let taken = stuck(&bench, &session).await;
    passes(21).await;
    assert_eq!(why(taken.await.unwrap()).1, "the turn was interrupted");
    assert!(!is_there(&bench));
}

/// No process of a package is started beside one of it that is being ended: its sessions, which go
/// on in the new one, are still had in the old.
#[tokio::test]
async fn a_driver_being_ended_is_waited_for() {
    let bench = Bench::new();
    let lingers = bench.package("double").join("lingers");
    std::fs::write(&lingers, "").unwrap();
    let agent = bench.agent("double/m").await;
    let session = agent.open(bench.opening()).await.unwrap();
    let other = agent.open(bench.opening()).await.unwrap();
    assert_eq!(bench.turn(&other, "echo a").await, text("a"));
    let taken = stuck(&bench, &session).await;
    let mut goes_on = Box::pin(other.turn(asks("echo b"), bench.spent.clone()));
    let early = tokio::time::timeout(Duration::from_millis(500), &mut goes_on).await;
    assert!(early.is_err(), "{early:?}");
    assert_eq!(bench.asked("double", "driver.hello").len(), 1);
    std::fs::remove_file(&lingers).unwrap();
    assert_eq!(goes_on.await, text("b"));
    assert_eq!(bench.asked("double", "driver.hello").len(), 2);
    assert_eq!(why(taken.await.unwrap()).1, "the turn was interrupted");
}

/// Nor is a conversation gone on with beside the process it was had in, where that is being ended
/// after another was started of its package, which was changed.
#[tokio::test]
async fn a_conversation_waits_for_the_end_of_the_process_it_was_had_in() {
    let bench = Bench::new();
    let package = bench.package("double");
    let lingers = package.join("lingers");
    std::fs::write(&lingers, "").unwrap();
    let agent = bench.agent("double/m").await;
    let session = agent.open(bench.opening()).await.unwrap();
    let other = agent.open(bench.opening()).await.unwrap();
    let forked = agent.open(bench.opening()).await.unwrap();
    for one in [&other, &forked] {
        assert_eq!(bench.turn(one, "echo a").await, text("a"));
    }
    let fork = Opening {
        fork_of: Some(forked),
        ..bench.opening()
    };
    let manifest = std::fs::read(package.join("hmz.toml")).unwrap();
    std::fs::write(package.join("hmz.toml"), manifest).unwrap();
    let beside = agent.open(bench.opening()).await.unwrap();
    assert_eq!(bench.asked("double", "driver.hello").len(), 2);

    let taken = stuck(&bench, &session).await;
    let mut goes_on = Box::pin(other.turn(asks("echo b"), bench.spent.clone()));
    let mut forks = Box::pin(agent.open(fork));
    let half = Duration::from_millis(500);
    let early = tokio::time::timeout(half, &mut goes_on).await;
    assert!(early.is_err(), "{early:?}");
    assert!(tokio::time::timeout(half, &mut forks).await.is_err());
    assert_eq!(bench.turn(&beside, "echo c").await, text("c"));
    assert_eq!(bench.asked("double", "session.open").len(), 4);
    std::fs::remove_file(&lingers).unwrap();
    assert!(forks.await.is_ok());
    assert_eq!(goes_on.await, text("b"));
    assert_eq!(why(taken.await.unwrap()).1, "the turn was interrupted");
}

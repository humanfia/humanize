//! What brackets a turn, what goes into one, and what stops it.

use crate::wire::harness::ErrorKind;

use super::*;
use crate::seam::agent::{Opened, Said, ToolAnswer, ToolCall, Watch};
use crate::trace::own;

/// A tool that says what it was asked, and fails where it is asked to.
pub(super) struct Says;

#[async_trait]
impl ToolCall for Says {
    async fn call(
        &self,
        asked: serde_json::Map<String, serde_json::Value>,
    ) -> Result<ToolAnswer, Failure> {
        if let Some(why) = asked.get("fail") {
            return Err(Failure::new("ValueError", why.as_str().unwrap()));
        }
        Ok(ToolAnswer {
            out: serde_json::to_string(&asked).unwrap(),
            err: "noted".into(),
            status: 0,
        })
    }
}

/// REQ-HRNDRV-032: a process a turn's CLI runs in is a program of the run until the turn is
/// answered, however it ends; one told for a turn there is not, or that has ended, is none.
#[tokio::test]
async fn req_hrndrv_032_the_process_of_a_turn_is_the_runs_until_it_is_answered() {
    let sleeping = || {
        let started = std::process::Command::new("sleep").arg("60").spawn();
        started.unwrap()
    };
    let counted = |pid: u32| {
        let turns = own::roots().turns;
        turns.iter().filter(|one| one.pid as u32 == pid).count()
    };
    let bench = Bench::new();
    let holds = bench.holds(HookKind::PreToolUse, |_| {
        Ok(Verdict::PreToolUse {
            block: false,
            reason: String::new(),
        })
    });
    let session = bench.session().await;
    let (mut its, mut other, mut ended) = (sleeping(), sleeping(), sleeping());
    ended.kill().unwrap();
    ended.wait().unwrap();
    let ends = [
        json!({"answer": "done"}),
        json!({"fail": "HarnessError", "why": "no"}),
    ];
    for (before, end) in ends.into_iter().enumerate() {
        let told = json!([
            {"hosted": other.id(), "of": "another"},
            {"hosted": ended.id()},
            {"hosted": its.id()},
            {"hosted": its.id()},
            {"say": "told"},
            {"hook": {"hook": "pre_tool_use", "tool": "sh", "input": {}}},
            &end,
        ]);
        let told = does(told);
        let went = tokio::join!(bench.turn(&session, &told), async {
            holds.asked_of(before + 1).await;
            assert_eq!(counted(its.id()), 1);
            assert_eq!(counted(other.id()) + counted(ended.id()), 0);
            holds.opens();
        });
        assert_eq!(went.0.is_ok(), end.get("answer").is_some());
        assert_eq!(counted(its.id()), 0);
    }
    for one in [&mut its, &mut other] {
        one.kill().unwrap();
        one.wait().unwrap();
    }
}

pub(super) fn stop(reason: &str) -> Verdict {
    Verdict::Stop {
        block: true,
        reason: reason.into(),
    }
}

/// The hooks a turn is bracketed by, in order, each with its word on it.
#[tokio::test]
async fn a_turn_is_bracketed_by_its_hooks() {
    let bench = Bench::new();
    let started = bench.hangs(HookKind::SessionStart, |_| {
        Ok(Verdict::SessionStart {
            context: "before".into(),
        })
    });
    let submitted = bench.hangs(HookKind::UserPromptSubmit, |_| {
        Ok(Verdict::UserPromptSubmit {
            block: false,
            reason: String::new(),
            context: "after".into(),
        })
    });
    let stopped = bench.hangs(HookKind::Stop, |moment| {
        let Moment::Stop { again, .. } = moment else {
            panic!("{moment:?}")
        };
        Ok(if again < 2 {
            stop(&format!("more {again}"))
        } else {
            stop("")
        })
    });
    let ended = bench.hangs(HookKind::SessionEnd, |_| Ok(Verdict::SessionEnd {}));
    let agent = bench.agent("double/m").await;
    let session = agent.open(bench.opening()).await.unwrap();
    assert!(lock(&started.asked).is_empty());
    let go = TurnRequest {
        effort: Some("low".into()),
        ..asks("go")
    };
    let landed = session.turn(go, bench.spent.clone()).await;
    assert_eq!(landed, text("more 1"));
    assert_eq!(
        bench.prompts("double"),
        ["before\n\ngo\n\nafter", "more 0", "more 1"]
    );
    let said: Vec<_> = ["before\n\ngo\n\nafter", "more 0", "more 1"]
        .into_iter()
        .enumerate()
        .map(|(again, said)| Moment::Stop {
            said: said.into(),
            again: again as _,
        })
        .collect();
    assert_eq!(*lock(&stopped.asked), said);
    let first = Moment::UserPromptSubmit {
        prompt: "go".into(),
    };
    assert_eq!(*lock(&submitted.asked), [first]);
    let onward = bench.asked("double", "turn.start");
    let onward: Vec<_> = onward.iter().map(|one| one["onward"].clone()).collect();
    assert_eq!(onward, [false, true, true]);
    // What a hook adds goes at the effort of its turn.
    let efforts = bench.asked("double", "turn.start").into_iter();
    let efforts: Vec<_> = efforts.map(|one| one["effort"].clone()).collect();
    assert_eq!(efforts, ["low", "low", "low"]);
    assert_eq!(bench.count("begins"), 3);
    assert_eq!(bench.count("ends"), 3);

    bench.hooks.set(HookKind::Stop, None);
    assert_eq!(bench.turn(&session, "on").await, text("on\n\nafter"));
    assert_eq!(lock(&started.asked).len(), 1);
    session.close().await;
    session.close().await;
    assert_eq!(lock(&ended.asked).len(), 1);
    assert_eq!(bench.heard.all().last().unwrap().0, "closed");
}

/// What the agent said is recorded as it said it; its hook and whoever asked for the turn are told
/// it without the space around it.
#[tokio::test]
async fn an_answer_is_recorded_as_it_was_said() {
    let bench = Bench::new();
    let stops = bench.hangs(HookKind::Stop, |_| Ok(stop("")));
    let session = bench.session().await;
    let said = "\n  done \n\n  as asked \n\n";
    let answered = bench.turn(&session, &does(json!([{"say": said}]))).await;
    assert_eq!(answered, text("done \n\n  as asked"));
    assert_eq!(bench.said("result"), [said]);
    let asked = lock(&stops.asked);
    let [Moment::Stop { said: told, .. }] = &asked[..] else {
        panic!("{asked:?}")
    };
    assert_eq!(told, "done \n\n  as asked");
}

/// A round its Stop hook adds is thought about as hard as the turn was asked to be, and the turn
/// after it as hard as the agent is.
#[tokio::test]
async fn a_round_a_hook_adds_is_at_the_effort_of_its_turn() {
    let bench = Bench::new();
    bench.hangs(HookKind::Stop, |moment| {
        let Moment::Stop { again, .. } = moment else {
            panic!("{moment:?}")
        };
        Ok(stop(if again == 0 { "now the tests" } else { "" }))
    });
    // One given an effort of its own is held to that instead.
    let agent = bench.agent("double/m").await;
    let session = agent.open(bench.opening()).await.unwrap();
    let hard = TurnRequest {
        effort: Some("max".into()),
        ..asks("fix it")
    };
    let answered = session.turn(hard, bench.spent.clone()).await;
    assert_eq!(answered, text("now the tests"));
    assert_eq!(bench.turn(&session, "on").await, text("now the tests"));
    let asked = bench.asked("double", "turn.start").into_iter();
    let efforts: Vec<_> = asked.map(|one| one.get("effort").cloned()).collect();
    let max = Some(json!("max"));
    assert_eq!(efforts, [max.clone(), max, None, None]);
}

/// A session that took no turn has none to bracket.
#[tokio::test]
async fn a_session_never_begun_ends_without_a_word() {
    let bench = Bench::new();
    let ended = bench.hangs(HookKind::SessionEnd, |_| Ok(Verdict::SessionEnd {}));
    bench.session().await.close().await;
    assert!(lock(&ended.asked).is_empty());
    assert_eq!(bench.asked("double", "session.close").len(), 1);
}

/// A prompt a hook refuses is given to nobody.
#[tokio::test]
async fn a_hook_refuses_a_prompt() {
    let bench = Bench::new();
    let session = bench.session().await;
    for (reason, said) in [("not now", "not now"), ("", "a hook refused the prompt")] {
        bench.hangs(HookKind::UserPromptSubmit, move |_| {
            Ok(Verdict::UserPromptSubmit {
                block: true,
                reason: reason.into(),
                context: "x".into(),
            })
        });
        let refused = why(bench.turn(&session, "go").await);
        assert_eq!(refused, ("SessionError".into(), said.into()));
    }
    assert!(bench.prompts("double").is_empty());
    assert_eq!(bench.count("begins"), 0);
}

/// REQ-HRNDRV-016: a moment of the harness is put to the hook hung on it, and one that fails is
/// what the turn fails with.
#[tokio::test]
async fn req_hrndrv_016_a_moment_waits_for_its_verdict() {
    let bench = Bench::new();
    bench.hangs(HookKind::PreToolUse, |_| {
        Ok(Verdict::PreToolUse {
            block: true,
            reason: String::new(),
        })
    });
    bench.hangs(HookKind::PermissionRequest, |_| {
        Err(Failure::new("ValueError", "never asked"))
    });
    let session = bench.session().await;
    let call = |hook: &str| json!({"hook": {"hook": hook, "tool": "sh", "input": {}}});
    let asked = does(json!([call("pre_tool_use"), call("permission_request")]));
    let Ok(Answer::Text(said)) = bench.turn(&session, &asked).await else {
        panic!("it failed");
    };
    let said: Vec<serde_json::Value> = said
        .lines()
        .map(|one| serde_json::from_str(one).unwrap())
        .collect();
    let refused = json!({
        "hook": "pre_tool_use", "block": true, "reason": "refused by a hook",
    });
    // The double serves no hook for permissions, which are given.
    let given = json!({"hook": "permission_request", "allow": true, "reason": ""});
    assert_eq!(said, [refused, given]);
    let hung = &bench.asked("double", "turn.start")[0]["hooks"];
    assert_eq!(*hung, json!(["pre_tool_use"]));

    bench.hangs(HookKind::PreToolUse, |_| {
        Err(Failure::new("ValueError", "it broke"))
    });
    let asked = does(json!([call("pre_tool_use"), {"wait": 1}]));
    let failed = why(bench.turn(&session, &asked).await);
    assert_eq!(failed, ("ValueError".into(), "it broke".into()));
}

/// A tool answers over MCP or as a program, and one that fails is the agent's to read.
#[tokio::test]
async fn a_tool_is_called() {
    let bench = Bench::new();
    let agent = bench.agent("double/m").await;
    let tool = |name: &str, cli| Tool {
        name: name.into(),
        description: "Looks.".into(),
        parameters: json!({"type": "object"}),
        cli,
        call: Arc::new(Says),
    };
    let opening = Opening {
        tools: vec![tool("look", false), tool("see", true)],
        ..bench.opening()
    };
    let session = agent.open(opening).await.unwrap();
    let opened = &bench.asked("double", "session.open")[0];
    let look = json!([{"name": "look", "about": "Looks.", "takes": {"type": "object"}}]);
    assert_eq!(
        (&opened["tools"], &opened["clis"]),
        (&look, &json!(["see"]))
    );
    let mcp =
        |name: &str, given| json!({"tool": {"mode": "mcp", "tool": name, "arguments": given}});
    let steps = json!([
        mcp("look", json!({"a": 1})),
        mcp("look", json!({"fail": "as asked"})),
        mcp("look", json!({"fail": " "})),
        mcp("see", json!({})),
        {"tool": {"mode": "cli", "tool": "see", "argv": ["-x"]}},
        {"tool": {"mode": "cli", "tool": "look", "argv": []}},
    ]);
    let said = bench.turn(&session, &does(steps)).await;
    let said = said.unwrap().text();
    let said: Vec<serde_json::Value> = said
        .lines()
        .map(|one| serde_json::from_str(one).unwrap())
        .collect();
    let whole = [
        json!({"text": "{\"a\":1}", "failed": false}),
        json!({"text": "ValueError: as asked", "failed": true}),
        json!({"text": "ValueError", "failed": true}),
        json!({"text": "there is no tool called 'see'", "failed": true}),
        json!({"code": 0, "out": "{\"argv\":[\"-x\"]}", "err": "noted"}),
        json!({"code": 127, "out": "", "err": "look: command not found\n"}),
    ];
    assert_eq!(said, whole);
}

/// REQ-HRNDRV-015: a word goes into the turn, or cuts off what it is doing and goes on from it.
#[tokio::test]
async fn req_hrndrv_015_a_turn_is_steered() {
    let bench = Bench::new();
    let session = bench.session().await;
    let refused = session.steer("early", false).await.unwrap_err();
    assert_eq!(refused.fields["refusal"], "no-turn");

    let waits = does(json!([{"say": "at it"}, {"wait": 1}]));
    let taken = bench.takes(&session, asks(&waits), "text").await;
    session.steer("a word", true).await.unwrap();
    assert_eq!(taken.await.unwrap(), text("at it"));
    assert_eq!(bench.said("took"), ["a word"]);
    assert_eq!(bench.count("begins"), 1);

    let taken = bench.takes(&session, asks(&waits), "text").await;
    session.steer("echo turned", false).await.unwrap();
    assert_eq!(taken.await.unwrap(), text("turned"));
    assert_eq!(bench.prompts("double").last().unwrap(), "echo turned");
    assert_eq!(bench.said("notice"), ["turn cut off: steered"]);
    // What it said before is what that round came to.
    assert_eq!(bench.said("result"), ["at it", "at it", "turned"]);
}

/// REQ-HRNDRV-015: a word the CLI takes none of just then is what the turn goes on with, or stays
/// with whoever said it.
#[tokio::test]
async fn req_hrndrv_015_a_word_that_does_not_go_in_is_not_lost() {
    let bench = Bench::new();
    let stopped = bench.hangs(HookKind::Stop, |_| Ok(stop("")));
    let session = bench.session().await;
    let deaf = does(json!([{"say": "busy"}, {"deaf": 1}]));
    let taken = bench.takes(&session, asks(&deaf), "text").await;
    let kept = session.interject("a word").await.unwrap_err();
    assert_eq!(kept.fields["refusal"], "between-turns");
    session.steer("echo later", true).await.unwrap();
    session.steer("echo now", false).await.unwrap();
    // Both go on in one round, in the order they were said.
    assert_eq!(taken.await.unwrap(), text("later\n\necho now"));
    // No hook is asked of a round that was steered on.
    assert_eq!(lock(&stopped.asked).len(), 1);
}

/// A word said once the agent has answered, while its stop is still asked about, has the turn go
/// on: it is neither lost nor left for whichever turn is next.
#[tokio::test]
async fn req_hrndrv_015_a_word_said_as_a_turn_stops_is_answered_in_it() {
    let bench = Bench::new();
    let stops = bench.holds(HookKind::Stop, |_| Ok(stop("")));
    let session = bench.session().await;
    for (asked, queued) in [(1, true), (3, false)] {
        let taken = bench.takes(&session, asks("echo one"), "text").await;
        stops.asked_of(asked).await;
        session.steer("echo two", queued).await.unwrap();
        for _ in 0..2 {
            stops.opens();
        }
        assert_eq!(taken.await.unwrap(), text("two"));
        let refused = session.steer("echo late", queued).await.unwrap_err();
        assert_eq!(refused.fields["refusal"], "no-turn");
    }
    let each = ["echo one", "echo two"];
    assert_eq!(bench.prompts("double"), [each, each].concat());
}

/// REQ-HRNDRV-021: a harness that serves no steering is asked for none.
#[tokio::test]
async fn req_hrndrv_021_what_a_harness_cannot_do_is_refused() {
    let bench = Bench::new();
    bench.serving("plain", "[]");
    let agent = bench.agent("plain/m").await;
    let session = agent.open(bench.opening()).await.unwrap();
    let waits = does(json!([{"say": "at it"}, {"wait": 1}]));
    let taken = bench.takes(&session, asks(&waits), "text").await;
    for refused in [session.steer("a", true).await, session.interject("a").await] {
        let refused = refused.unwrap_err();
        assert_eq!(refused.kind, "UnsupportedOperation");
        assert_eq!(refused.message, "plain cannot be steered");
    }
    assert!(bench.asked("plain", "turn.steer").is_empty());
    session.interrupt();
    assert!(taken.await.unwrap().is_err());

    let fork = Opening {
        fork_of: Some(session),
        ..bench.opening()
    };
    let refused = agent.open(fork).await.err().unwrap();
    assert_eq!(refused.message, "plain cannot fork a session");
    let remembers = Opening {
        memory: Some("/memory".into()),
        ..bench.opening()
    };
    let refused = agent.open(remembers).await.err().unwrap();
    let said = "plain does not support scoped memory (MemoryAgentMixin)";
    assert_eq!(refused.message, said);
    assert_eq!(refused.kind, "UnsupportedOperation");
}

/// REQ-HRNDRV-014: an interrupted turn fails, and the session takes the next.
#[tokio::test]
async fn req_hrndrv_014_a_turn_is_interrupted() {
    let bench = Bench::new();
    let stopped = bench.hangs(HookKind::Stop, |_| Ok(stop("go on")));
    let session = bench.session().await;
    session.interrupt();
    let waits = does(json!([{"say": "half"}, {"wait": 1}]));
    let taken = bench.takes(&session, asks(&waits), "text").await;
    session.interrupt();
    let failed = why(taken.await.unwrap());
    let kind = ErrorKind::Cancelled.as_str().to_owned();
    assert_eq!(failed, (kind, "the turn was interrupted".into()));
    assert_eq!(bench.said("result"), ["half"]);
    assert!(lock(&stopped.asked).is_empty());
    bench.hooks.set(HookKind::Stop, None);
    assert_eq!(bench.turn(&session, "echo on").await, text("on"));
    let opened = bench.asked("double", "session.open");
    assert_eq!(opened.len(), 1);

    // Its hook is waited for no longer than whoever asked for the turn is.
    bench.hangs(HookKind::Stop, |_| Ok(stop("")));
    let taken = bench.takes(&session, asks(&waits), "text").await;
    session.close().await;
    assert!(taken.await.unwrap().is_err());
    let failed = why(bench.turn(&session, "late").await);
    assert_eq!(failed.1, "the session is closed");
    let all = bench.heard.all();
    assert_eq!(all.last().unwrap().0, "closed");
}

/// REQ-HRNDRV-060: what a program of its CLI calls back is of a turn from its start on, and that is
/// over for it as soon as it is given up, before the driver says that it has stopped.
#[tokio::test]
async fn req_hrndrv_060_a_turn_that_is_given_up_is_over_for_what_it_calls_back() {
    let bench = Bench::new();
    let session = bench.session().await;
    let stuck = does(json!([{"say": "at it"}, {"stuck": 1}]));
    let taken = bench.takes(&session, asks(&stuck), "text").await;
    let harnesses = bench.harnesses();
    let (plugin, ..) = harnesses
        .finds("double", Wanted::Known)
        .await
        .unwrap()
        .unwrap();
    let driving = harnesses.driving(&plugin).await.unwrap();
    let asked = &bench.asked("double", "turn.start")[0];
    let text = |name: &str| asked[name].as_str().unwrap().to_owned();
    let route = driving.route(&text("session_id")).unwrap();
    let turning = route.turning(&text("session_id")).unwrap();
    assert_eq!(turning.turn_id, text("turn_id"));
    assert!(!turning.over.is_cancelled());
    assert!(route.turning("another").is_none());

    session.interrupt();
    waited("the turn being over", || turning.over.is_cancelled()).await;
    assert!(!taken.is_finished());
    // It is in flight until its driver answers, or is given up itself.
    assert!(route.turning(&text("session_id")).is_some());
    taken.abort();
}

/// Who holds back what a turn is told besides its prompt until it is let go.
#[derive(Default)]
struct Holds {
    asked: tokio::sync::Notify,
    goes: tokio::sync::Notify,
    took: std::sync::atomic::AtomicBool,
}

#[async_trait]
impl Watch for Holds {
    fn opened(&self, _: &Arc<dyn AgentSession>, _: &Opened) {}
    fn said(&self, _: &Arc<dyn AgentSession>, _: &Said) {}
    fn wrote(&self, _: &Arc<dyn AgentSession>, _: &str) {}
    fn closed(&self, _: &Arc<dyn AgentSession>) {}
    async fn may_begin(&self, _: &Arc<dyn AgentSession>, _: bool) -> Vec<String> {
        self.asked.notify_one();
        self.goes.notified().await;
        self.took.store(true, std::sync::atomic::Ordering::SeqCst);
        vec!["a line".into()]
    }
    fn given(&self, _: &Arc<dyn AgentSession>) {
        panic!("no agent is given its turn");
    }
}

/// REQ-HRNDRV-014, REQ-DAEMON-030: a turn given up while it waits for a line takes none, which
/// no agent would be told.
#[tokio::test]
async fn req_hrndrv_014_a_turn_given_up_takes_no_line() {
    let bench = Bench::new();
    let watch = Arc::new(Holds::default());
    let opening = Opening {
        watch: watch.clone(),
        ..bench.opening()
    };
    let session = bench.agent("double/m:high").await.open(opening).await;
    let session = session.unwrap();
    let (of, sink) = (session.clone(), bench.spent.clone());
    let taken = tokio::spawn(async move { of.turn(asks("echo on"), sink).await });
    watch.asked.notified().await;
    session.interrupt();
    assert!(taken.await.unwrap().is_err());
    watch.goes.notify_one();
    assert_eq!(bench.asked("double", "turn.start").len(), 0);
    let took = watch.took.load(std::sync::atomic::Ordering::SeqCst);
    assert!(!took, "it took a line no agent is told");
}

/// Whether turns may begin, and how often one asked.
#[derive(Default)]
struct Rewinds(
    Arc<Heard>,
    std::sync::atomic::AtomicUsize,
    tokio::sync::Notify,
);

#[async_trait]
impl Watch for Rewinds {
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
        self.1.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
        self.2.notified().await;
        self.0.may_begin(session, takes).await
    }
    fn given(&self, session: &Arc<dyn AgentSession>) {
        self.0.given(session);
    }
}

/// REQ-DAEMON-034: no round of a turn is put to an agent before it may begin, a command of the
/// harness's own among them, which takes no line; and one given up meanwhile never is, and leaves
/// what was to go with it.
#[tokio::test]
async fn req_daemon_034_a_turn_begins_as_it_may() {
    let bench = Bench::new();
    let watch = Arc::new(Rewinds(
        bench.heard.clone(),
        Default::default(),
        Default::default(),
    ));
    let opening = Opening {
        watch: watch.clone(),
        ..bench.opening()
    };
    let session = bench.agent("double/m:high").await.open(opening).await;
    let session = session.unwrap();
    let asked = |times: usize| {
        let watch = watch.clone();
        async move {
            while watch.1.load(std::sync::atomic::Ordering::SeqCst) < times {
                tokio::time::sleep(Duration::from_millis(5)).await;
            }
            tokio::time::sleep(Duration::from_millis(50)).await;
        }
    };
    for (n, native) in [false, true].into_iter().enumerate() {
        let request = TurnRequest {
            native,
            ..asks("echo on")
        };
        let (of, sink) = (session.clone(), bench.spent.clone());
        let taken = tokio::spawn(async move { of.turn(request, sink).await });
        asked(n + 1).await;
        assert_eq!(bench.count("begins"), n);
        assert_eq!(bench.asked("double", "turn.start").len(), n);
        lock(&bench.heard.lines).push("a line".into());
        watch.2.notify_one();
        assert!(taken.await.unwrap().is_ok());
        assert_eq!(lock(&bench.heard.lines).len(), n);
    }
    let (of, sink) = (session.clone(), bench.spent.clone());
    let taken = tokio::spawn(async move { of.turn(asks("echo on"), sink).await });
    asked(3).await;
    session.interrupt();
    assert!(taken.await.unwrap().is_err());
    assert_eq!(bench.asked("double", "turn.start").len(), 2);
    assert_eq!(*lock(&bench.heard.lines), ["a line"]);
}

/// REQ-DAEMON-030: what was to go with a turn that no agent was given is left for another, whatever
/// ended that; and it goes with the next round of a turn steered before.
#[tokio::test]
async fn req_daemon_030_what_no_agent_was_given_is_left() {
    let given = |bench: &Bench| bench.heard.given.load(std::sync::atomic::Ordering::SeqCst);
    let left = |bench: &Bench| lock(&bench.heard.lines).clone();
    let bench = Bench::new();
    let session = bench.session().await;
    lock(&bench.heard.lines).push("a line".into());
    assert_eq!(bench.turn(&session, "echo on").await, text("on\n\na line"));
    assert_eq!((given(&bench), left(&bench)), (1, Vec::new()));

    // A conversation gone on with is known not to be lost once it answers.
    assert!(bench.turn(&session, "die").await.is_err());
    lock(&bench.heard.lines).push("a line".into());
    assert!(bench.turn(&session, "echo on").await.is_ok());
    assert_eq!((given(&bench), left(&bench)), (3, Vec::new()));

    // Refused as it is opened again: the directory it works in is gone.
    let tree = bench.at("tree");
    std::fs::create_dir(&tree).unwrap();
    let opening = Opening {
        placement: placed(&tree),
        ..bench.opening()
    };
    let agent = bench.agent("double/m:high").await;
    let session = agent.open(opening).await.unwrap();
    assert!(bench.turn(&session, "die").await.is_err());
    std::fs::remove_dir(&tree).unwrap();
    lock(&bench.heard.lines).push("another".into());
    assert!(bench.turn(&session, "echo on").await.is_err());
    assert_eq!(bench.said("begins").last().unwrap(), "echo on\n\nanother");
    assert_eq!((given(&bench), left(&bench)), (4, vec!["another".into()]));

    // Cut off as it waits for its route.
    let here = "double/m:high";
    let book = Book {
        roots: HashMap::from([(here, vec![wait(60), take(here)])]),
        ..Book::default()
    };
    let bench = Bench::new().walked(book).still();
    let session = bench.session().await;
    lock(&bench.heard.lines).push("a line".into());
    let taken = bench.takes(&session, asks("the task"), "begins").await;
    session.steer("and this", false).await.unwrap();
    bench.until("begins", 2).await;
    let whole = "the task\n\nand this\n\na line";
    assert_eq!(bench.said("begins"), ["the task\n\na line", whole]);
    session.interrupt();
    assert!(taken.await.unwrap().is_err());
    assert_eq!((given(&bench), left(&bench)), (0, vec!["a line".into()]));
}

/// A turn, with a line to go with it, that its driver has and its CLI was not asked yet.
async fn readied(
    bench: &Bench,
    session: &Arc<dyn AgentSession>,
) -> tokio::task::JoinHandle<Result<Answer, Failure>> {
    let readies = bench.package("double").join("readies");
    std::fs::write(&readies, "").unwrap();
    lock(&bench.heard.lines).push("a line".into());
    let taken = bench.takes(session, asks("echo on"), "begins").await;
    waited("turn readied", || !readies.exists()).await;
    taken
}

/// The double answers whatever it fails at by itself, as the host of the real drivers does: nothing
/// that waits for it is left to wait for ever.
#[tokio::test]
async fn what_the_double_does_wrong_is_answered() {
    let bench = Bench::new();
    let session = bench.session().await;
    let taken = bench.turn(&session, "do nonsense");
    let taken = tokio::time::timeout(Duration::from_secs(30), taken).await;
    let failed = taken.expect("it is answered").unwrap_err();
    assert_eq!(failed.kind, "InternalError");
    assert!(failed.message.contains("JSONDecodeError"), "{failed:?}");
}

/// REQ-DAEMON-030: no sign that an agent has a turn is what its driver says of one its CLI was asked
/// nothing of: that its spending is not known, that its CLI is not installed, or nothing at all
/// where it is cut off first; nor what an earlier turn is still charged.
#[tokio::test]
async fn req_daemon_030_a_turn_its_cli_was_not_asked_leaves_its_line() {
    let given = |bench: &Bench| bench.heard.given.load(std::sync::atomic::Ordering::SeqCst);
    let left = |bench: &Bench| lock(&bench.heard.lines).clone();
    let bench = Bench::new();
    let session = bench.session().await;
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    std::fs::write(bench.package("double").join("uncounted"), "").unwrap();
    lock(&bench.heard.lines).push("a line".into());
    for kind in ["SessionError", "HarnessNotInstalled"] {
        let failed = bench.turn(&session, &format!("fail {kind} no")).await;
        let failed = failed.unwrap_err();
        assert_eq!((&*failed.kind, failed.asked), (kind, false));
        assert_eq!((given(&bench), left(&bench)), (1, vec!["a line".into()]));
    }
    // Its CLI may have gone without a word once it had the prompt.
    let failed = bench.turn(&session, "fail HarnessUnrecoverable no").await;
    assert!(failed.unwrap_err().asked);
    assert_eq!((given(&bench), left(&bench)), (2, Vec::new()));
    std::fs::remove_file(bench.package("double").join("uncounted")).unwrap();

    let taken = readied(&bench, &session).await;
    session.interrupt();
    assert!(taken.await.unwrap().is_err());
    assert_eq!((given(&bench), left(&bench)), (2, vec!["a line".into()]));
    // Cut off for words, it goes on with all it was to be asked.
    lock(&bench.heard.lines).clear();
    let taken = readied(&bench, &session).await;
    session.steer("and this", false).await.unwrap();
    assert_eq!(taken.await.unwrap(), text("on\n\nand this\n\na line"));
    assert_eq!((given(&bench), left(&bench)), (3, Vec::new()));

    // One its CLI had is not given again, whether anything was heard of it or not.
    lock(&bench.heard.lines).push("a line".into());
    let had = bench.asked("double", "turn.start").len();
    let waits = does(json!([{"wait": 1}]));
    let taken = bench.takes(&session, asks(&waits), "begins").await;
    waited("turn asked", || {
        bench.asked("double", "turn.start").len() > had
    })
    .await;
    session.interrupt();
    assert!(taken.await.unwrap().is_err());
    assert_eq!((given(&bench), left(&bench)), (4, Vec::new()));
}

/// REQ-HRNDRV-012, REQ-DAEMON-030: what an earlier turn is charged late says nothing of the one
/// going, which its driver sent nobody.
#[tokio::test]
async fn req_hrndrv_012_a_late_charge_gives_no_turn() {
    let bench = Bench::new();
    let session = bench.session().await;
    let first = does(json!([{"say": "one"}]));
    assert_eq!(bench.turn(&session, &first).await, text("one"));
    lock(&bench.heard.lines).push("a line".into());
    let late = json!([
        {"late": {"m": {"output": 2}}},
        {"fail": "SessionError", "why": "It is already in use."},
    ]);
    let failed = bench.turn(&session, &does(late)).await.unwrap_err();
    assert!(!failed.asked);
    assert_eq!(*lock(&bench.heard.lines), ["a line"]);
}

/// Two turns of one session are one after the other.
#[tokio::test]
async fn a_session_takes_one_turn_at_a_time() {
    let bench = Bench::new();
    let session = bench.session().await;
    let waits = does(json!([{"say": "one"}, {"wait": 1}]));
    let first = bench.takes(&session, asks(&waits), "text").await;
    let second = tokio::spawn({
        let (session, sink) = (session.clone(), bench.spent.clone());
        async move { session.turn(asks("echo two"), sink).await }
    });
    tokio::time::sleep(Duration::from_millis(50)).await;
    assert_eq!(bench.prompts("double").len(), 1);
    session.steer("on", true).await.unwrap();
    assert_eq!(first.await.unwrap(), text("one"));
    assert_eq!(second.await.unwrap(), text("two"));
    assert_eq!(bench.count("ends"), 2);
}

/// REQ-HRNDRV-024: a goal is told as one, and only where the harness has a command for it.
#[tokio::test]
async fn req_hrndrv_024_a_goal_is_told_as_one() {
    let bench = Bench::new();
    bench.serving("goes", r#"["goal-command"]"#);
    bench.hangs(HookKind::Stop, |moment| {
        let again = matches!(moment, Moment::Stop { again: 0, .. });
        Ok(stop(if again { "and on" } else { "" }))
    });
    let agent = bench.agent("goes/m").await;
    let session = agent.open(bench.opening()).await.unwrap();
    let asked = TurnRequest {
        native: true,
        effort: Some("high".into()),
        ..asks("/goal all is well")
    };
    let answer = session.turn(asked, bench.spent.clone()).await;
    assert_eq!(answer, text("and on"));
    let said = |id: &str| {
        let asked = bench.asked(id, "turn.start");
        let each = asked.into_iter().map(|one| {
            let [prompt, goal, native] = ["prompt", "goal", "native"].map(|key| one[key].clone());
            json!([prompt, goal, native])
        });
        each.collect::<Vec<_>>()
    };
    let goal = json!(["all is well", true, false]);
    assert_eq!(said("goes"), [goal, json!(["and on", false, false])]);
    // At the effort asked of it, all of it.
    let efforts = bench.asked("goes", "turn.start").into_iter();
    let efforts: Vec<_> = efforts.map(|one| one["effort"].clone()).collect();
    assert_eq!(efforts, [json!("high"), json!("high")]);

    // What answers on the side goes on with nothing by itself.
    let copy = session.copies("beside").open(bench.opening()).await;
    bench.hooks.set(HookKind::Stop, None);
    let answer = bench.turn(&copy.unwrap(), "/goal some").await;
    assert_eq!(answer, text("/goal some"));
    assert_eq!(said("goes")[2..], [json!(["/goal some", false, false])]);
    let opened = bench.asked("goes", "session.open");
    let goals = opened.iter().map(|one| one["agent"].get("goals"));
    assert_eq!(goals.collect::<Vec<_>>(), [None, Some(&json!(false))]);

    let session = bench.session().await;
    let answer = bench.turn(&session, "/goal none").await;
    assert_eq!(answer, text("/goal none"));
    assert_eq!(said("double"), [json!(["/goal none", false, false])]);
}

/// REQ-HRNDRV-019: a native line is told as one, and the model it chose is the session's.
#[tokio::test]
async fn req_hrndrv_019_a_native_line_changes_what_runs() {
    let bench = Bench::new();
    let session = bench.session().await;
    let script = json!([{"answer": "at k", "model": "k", "effort": "max"}]);
    let asked = TurnRequest {
        native: true,
        ..asks(&does(script))
    };
    let answer = session.turn(asked, bench.spent.clone()).await;
    assert_eq!(answer, text("at k"));
    assert_eq!(bench.asked("double", "turn.start")[0]["native"], true);
    assert_eq!(session.runs_at(), ("k".into(), "max".into()));
    assert_eq!(session.natives().await.unwrap()[0].name, "echo");
}

/// openrpc.json, `agent.run`: a turn answers the agent's last message, a schema asked for or not,
/// and it is the flow that reads a value out of it.
#[tokio::test]
async fn an_answer_to_a_schema_is_what_the_agent_said() {
    let bench = Bench::new();
    let session = bench.session().await;
    let asked = |prompt: &str| TurnRequest {
        output_schema: Some(json!({"type": "object"})),
        ..asks(prompt)
    };
    for said in ["{\"a\": 1, \"b\":123456789012345678901234567890}", "not so"] {
        let answer = session.turn(asked(&format!("echo {said}")), bench.spent.clone());
        assert_eq!(answer.await, text(said));
    }
    let told = &bench.asked("double", "turn.start")[0]["output_schema"];
    assert_eq!(*told, json!({"type": "object"}));
}

/// What people said meanwhile goes after the prompt of the round about to begin.
#[tokio::test]
async fn what_waits_for_a_turn_is_told_in_it() {
    let bench = Bench::new();
    let session = bench.session().await;
    lock(&bench.heard.lines).extend(["one".into(), "two".into()]);
    let whole = "go\n\none\n\ntwo";
    assert_eq!(bench.turn(&session, "go").await, text(whole));
    assert_eq!(bench.said("begins"), [whole]);
}

/// A CLI that cut its own turn off is told of, and what it said stands.
#[tokio::test]
async fn a_turn_the_harness_cut_off_is_told_of() {
    let bench = Bench::new();
    let session = bench.session().await;
    let cut = does(json!([{"answer": "so far ", "cut": "too long"}]));
    assert_eq!(bench.turn(&session, &cut).await, text("so far"));
    assert_eq!(bench.said("notice"), ["turn cut off: too long"]);
    assert_eq!(bench.said("result"), ["so far "]);
}

/// One whose driver says by itself that it was cut off is told of once.
#[tokio::test]
async fn a_turn_its_driver_says_was_cut_off_is_told_of_once() {
    let bench = Bench::new();
    let session = bench.session().await;
    let said = "turn cut off: too long";
    let cut =
        does(json!([{"event": "notice", "text": said}, {"answer": "so far", "cut": "too long"}]));
    bench.turn(&session, &cut).await.unwrap();
    assert_eq!(bench.said("notice"), [said]);
    // The next one is told of all the same.
    let cut = does(json!([{"answer": "so far", "cut": "too long"}]));
    bench.turn(&session, &cut).await.unwrap();
    assert_eq!(bench.said("notice"), [said; 2]);
}

/// What a driver tells of a turn in no kind the contract has is dropped, and the turn goes on: how it
/// ends is for its answer to say.
#[tokio::test]
async fn an_event_of_no_known_kind_is_dropped() {
    let bench = Bench::new();
    let session = bench.session().await;
    let turn = does(json!([{"event": "failed", "text": "no more"}, {"say": "all the same"}]));
    assert_eq!(bench.turn(&session, &turn).await, text("all the same"));
    assert!(bench.said("failed").is_empty());
    assert_eq!(bench.turn(&session, "echo b").await, text("b"));
    // By the process there was.
    assert_eq!(bench.asked("double", "driver.hello").len(), 1);
}

/// A turn steered before any agent had its prompt goes on with both.
#[tokio::test]
async fn a_prompt_nobody_was_given_is_not_lost() {
    let here = "double/m:high";
    let roots = HashMap::from([(here, vec![wait(60), take(here)])]);
    let book = Book {
        roots,
        ..Book::default()
    };
    let bench = Bench::new().walked(book).still();
    let session = bench.session().await;
    let taken = bench.takes(&session, asks("the task"), "begins").await;
    session.steer("and this", false).await.unwrap();
    bench.until("begins", 2).await;
    let passes = async {
        while !taken.is_finished() {
            bench.clock.passes(Duration::from_secs(60));
            tokio::time::sleep(Duration::from_millis(5)).await;
        }
    };
    passes.await;
    assert_eq!(taken.await.unwrap(), text("the task\n\nand this"));
    assert_eq!(bench.prompts("double"), ["the task\n\nand this"]);
}

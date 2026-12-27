//! Conversations whose process was lost, and which no other can take up.

use nix::sys::signal::{Signal, kill};
use nix::unistd::Pid;

use super::*;

const PLAIN: &str = "plain/m:high";
/// What a session's conversation is refused with.
fn gone(session: &Arc<dyn AgentSession>) -> String {
    format!("{} is not at its place", session.id().unwrap())
}

/// When a driver finds that there is nothing to go on with: as a session is opened for it, or, as
/// one whose harness runs on another machine does, only as that is to take a turn.
const FOUND: [&str; 2] = ["sole", "missing"];

/// Has nothing `plain` had be where a process of it can go on with it.
fn loses(bench: &Bench, found: &str) {
    std::fs::write(bench.package("plain").join(found), "").unwrap();
}

/// Ends the process a harness is driven in.
pub(super) async fn kills(bench: &Bench, id: &str) {
    let pid = std::fs::read_to_string(bench.package(id).join("pid")).unwrap();
    let pid = Pid::from_raw(pid.parse().unwrap());
    kill(pid, Signal::SIGKILL).unwrap();
    waited("end of the driver", || kill(pid, None).is_err()).await;
}

/// A bench whose harness `plain` finds no conversation again, for an agent walked along these steps.
fn bench(root: &'static str, steps: &[Step], found: &str) -> Bench {
    let mut roots = HashMap::new();
    roots.insert(root, steps.to_vec());
    let bench = Bench::new().walked(Book {
        roots,
        ..Book::default()
    });
    bench.installs("plain", |said| said);
    loses(&bench, found);
    bench.installs("other", |said| said);
    bench
}

/// REQ-HRNDRV-027, REQ-HRNDRV-028: a conversation that is not at its place any more is refused each
/// time, as its driver says it.
#[tokio::test]
async fn req_hrndrv_028_a_conversation_that_is_not_at_its_place_is_refused() {
    let bench = Bench::new();
    bench.installs("plain", |said| said);
    loses(&bench, "sole");
    let agent = bench.agent("plain/m").await;
    let session = agent.open(bench.opening()).await.unwrap();
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    let failed = bench.turn(&session, "fail HarnessError it could not").await;
    assert_eq!(failed.unwrap_err().lost, None);
    let died = bench.turn(&session, "die").await.unwrap_err();
    assert_eq!((&*died.kind, died.lost), ("HarnessDropped", None));
    for opened in [2, 3] {
        let refused = bench.turn(&session, "echo b").await.unwrap_err();
        assert_eq!(refused.kind, "SessionError");
        assert_eq!(refused.message, gone(&session));
        assert!(refused.fields.is_empty());
        let lost = refused.lost.unwrap();
        assert!(!lost.asked && lost.went.is_none());
        assert_eq!(bench.asked("plain", "session.open").len(), opened);
    }
    assert_eq!(bench.prompts("plain").len(), 3);
}

/// REQ-HRNDRV-028: one its CLI says that it does not have, which on another machine it alone can say,
/// is lost as well, and the turn was sent to nobody.
#[tokio::test]
async fn req_hrndrv_028_a_conversation_its_cli_does_not_have_is_lost() {
    let bench = Bench::new();
    bench.installs("plain", |said| said);
    loses(&bench, "missing");
    // Which its driver says before its CLI is asked anything.
    loses(&bench, "uncounted");
    let agent = bench.agent("plain/m").await;
    let session = agent.open(bench.opening()).await.unwrap();
    // Of one that carries none on, it is no more than the failure it is.
    let failed = json!([{"fail": "SessionError", "why": "no", "data": {"lost": true}}]);
    let failed = bench.turn(&session, &format!("do {failed}")).await;
    assert_eq!(failed.unwrap_err().lost, None);
    assert!(bench.turn(&session, "die").await.is_err());
    let written = bench.record.sessions().len();
    lock(&bench.heard.lines).push("a line".into());
    for _ in 0..2 {
        let refused = bench.turn(&session, "echo b").await.unwrap_err();
        // What was to go with it waits for a turn that somebody is given.
        assert_eq!(*lock(&bench.heard.lines), ["a line"]);
        assert_eq!(refused.kind, "SessionError");
        assert_eq!(refused.message, gone(&session));
        assert!(refused.fields.get("lost").is_none());
        let lost = refused.lost.unwrap();
        assert!(!lost.asked && lost.went.is_none());
    }
    assert_eq!(bench.asked("plain", "session.open").len(), 2);
    assert_eq!(bench.record.sessions().len(), written);
}

/// REQ-DAEMON-043, REQ-HRNDRV-027: a turn that is tried again fails with what its last attempt did,
/// and not with the refusal of its conversation, which is asked for once.
#[tokio::test]
async fn req_daemon_043_a_turn_lost_with_its_process_says_that_it_was() {
    for found in FOUND {
        let bench = bench(PLAIN, &vec![take(PLAIN); 4], found);
        let agent = bench.agent(PLAIN).await;
        let session = agent.open(bench.opening()).await.unwrap();
        assert_eq!(bench.turn(&session, "echo a").await, text("a"));
        let failed = bench.turn(&session, "die").await.unwrap_err();
        assert_eq!(failed.kind, "HarnessDropped");
        assert!(failed.message.contains("plain is gone"), "{failed}");
        let lost = failed.lost.unwrap();
        assert_eq!((&*lost.why, lost.asked), (&*gone(&session), true));
        assert_eq!(lost.went.unwrap().message, failed.message);
        assert_eq!(bench.asked("plain", "session.open").len(), 2);
    }
}

/// REQ-DAEMON-043: a turn an agent had fails with what that failed with where its conversation is
/// then found open elsewhere, which is not lost; and it is told apart from one that nobody had.
#[tokio::test]
async fn req_daemon_043_a_turn_says_whether_an_agent_had_it() {
    for (attempts, prompt, kind, asked) in [
        (2, "die", "HarnessDropped", true),
        (1, "echo b", "SessionError", false),
    ] {
        let bench = bench(PLAIN, &vec![take(PLAIN); attempts], "elsewhere");
        loses(&bench, "uncounted");
        let agent = bench.agent(PLAIN).await;
        let session = agent.open(bench.opening()).await.unwrap();
        assert_eq!(bench.turn(&session, "echo a").await, text("a"));
        if attempts == 1 {
            assert!(bench.turn(&session, "die").await.is_err());
        }
        let failed = bench.turn(&session, prompt).await.unwrap_err();
        assert_eq!((&*failed.kind, failed.asked), (kind, asked));
        assert_eq!(failed.lost, None);
    }
    let bench = Bench::new();
    let session = bench.session().await;
    let fails = json!({"fail": "SessionError", "why": "It is odd."});
    bench.turn(&session, "echo a").await.unwrap();
    let failed = bench.turn(&session, &does(json!([fails]))).await;
    assert!(!failed.unwrap_err().asked);
    let failed = does(json!([{"say": "one"}, fails]));
    let failed = bench.turn(&session, &failed).await;
    assert!(failed.unwrap_err().asked);
    // Had in the round before.
    bench.hangs(HookKind::Stop, |moment| {
        let again = matches!(moment, Moment::Stop { again: 0, .. });
        Ok(turns::stop(if again {
            "fail SessionError It is odd."
        } else {
            ""
        }))
    });
    let failed = bench.turn(&session, "echo on").await.unwrap_err();
    assert_eq!((&*failed.message, failed.asked), ("It is odd.", true));
}

/// REQ-HRNDRV-027: every call a process leaves unanswered as it ends fails, whoever made it.
#[tokio::test]
async fn req_hrndrv_027_every_turn_of_a_process_that_ends_fails() {
    let bench = Bench::new();
    bench.serving("plain", "[]");
    let agent = bench.agent("plain/m").await;
    let mut held = Vec::new();
    for _ in 0..3 {
        let session = agent.open(bench.opening()).await.unwrap();
        assert_eq!(bench.turn(&session, "echo a").await, text("a"));
        held.push(session);
    }
    assert_eq!(bench.asked("plain", "driver.hello").len(), 1);
    let [one, two, dies] = &held[..] else {
        panic!("three")
    };
    let dying = async {
        while bench.prompts("plain").len() < 5 {
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
        bench.turn(dies, "die").await
    };
    let all = async { tokio::join!(bench.turn(one, "wait"), bench.turn(two, "wait"), dying) };
    let all = tokio::time::timeout(Duration::from_secs(60), all).await;
    let (one, two, dies) = all.expect("no turn waits for an answer that cannot come");
    for failed in [one, two, dies] {
        assert_eq!(failed.unwrap_err().kind, "HarnessDropped");
    }
}

/// REQ-DAEMON-043: a turn whose conversation is lost goes on at the next route, and the next turn
/// begins anew where its nous does, which is said.
#[tokio::test]
async fn req_daemon_043_a_turn_goes_on_where_its_conversation_is_lost() {
    let there = "other/n:low";
    // Whichever it is told by, the route begins anew once.
    for (found, carries) in [
        ("sole", &[false, true, true, false][..]),
        ("missing", &[false, true, false]),
    ] {
        let bench = bench(PLAIN, &[take(PLAIN), take(PLAIN), take(there)], found);
        let agent = bench.agent(PLAIN).await;
        let session = agent.open(bench.opening()).await.unwrap();
        assert_eq!(bench.turn(&session, "echo a").await, text("a"));
        let why = gone(&session);
        let dies = |step| does(json!({"plain": [{"die": 1}], "other": [step]}));
        let landed = bench.turn(&session, &dies(json!({"say": "there"}))).await;
        assert_eq!(landed, text("there"));
        let notice = bench.said("notice").pop().unwrap();
        assert!(notice.contains("; carrying on as other/n:low"), "{notice}");
        assert_eq!(session.runs_at(), ("n".into(), "low".into()));

        assert_eq!(bench.turn(&session, "echo b").await, text("b"));
        let notice = bench.said("notice").pop().unwrap();
        assert_eq!(
            notice,
            format!(
                "what was said to plain before could not be carried on ({why}); beginning anew there"
            )
        );
        assert_eq!(session.runs_at(), ("m".into(), "high".into()));
        // The conversation is a new one, and the turn its first.
        let last = bench.asked("plain", "turn.start").pop().unwrap();
        assert_ne!(last["onward"], json!(true));
        let opened = bench.asked("plain", "session.open");
        let carried: Vec<_> = opened
            .iter()
            .map(|one| one["carry_on"].is_object())
            .collect();
        assert_eq!(carried, carries);
    }
}

/// REQ-HRNDRV-028, REQ-DAEMON-043: a conversation is lost with its process where the harness says of
/// itself that it goes on with none, whatever it refuses it as: the turn goes on at the next route,
/// and a route the turns come back to begins anew.
#[tokio::test]
async fn req_daemon_043_a_harness_that_goes_on_with_none_begins_anew() {
    let steps = [take(PLAIN), take(PLAIN), take("other/n:low")];
    let bench = bench(PLAIN, &steps, "profile.json");
    for id in ["plain", "other"] {
        let said = json!({"resumes": false}).to_string();
        std::fs::write(bench.package(id).join("profile.json"), said).unwrap();
    }
    let agent = bench.agent(PLAIN).await;
    let session = agent.open(bench.opening()).await.unwrap();
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    let had = session.id();
    let said = || {
        let said = bench.said("notice").into_iter();
        said.filter(|one| one.contains("beginning anew"))
            .collect::<Vec<_>>()
    };
    let anew = |harness| {
        format!(
            "what was said to {harness} before could not be carried on ({harness} cannot go on \
             with a session); beginning anew there"
        )
    };
    let dies = does(json!({"plain": [{"die": 1}], "other": [{"say": "there"}]}));
    assert_eq!(bench.turn(&session, &dies).await, text("there"));
    let there = session.id();
    assert_eq!(bench.turn(&session, "echo b").await, text("b"));
    assert_eq!(said(), [anew("plain")]);
    assert_eq!(session.runs_at(), ("m".into(), "high".into()));
    assert!(session.id() != had && session.id() != there);

    // So does the other, whose process goes while the turns are had at the first.
    kills(&bench, "other").await;
    let away = does(json!({"plain": [failing("refused")], "other": [{"say": "anew"}]}));
    assert_eq!(bench.turn(&session, &away).await, text("anew"));
    assert_eq!(said(), [anew("plain"), anew("other")]);
    assert_ne!(session.id(), there);
}

/// REQ-DAEMON-043: a route that begins anew within a turn is the one the turn is at already, which
/// is said to go on there once, as it comes to it.
#[tokio::test]
async fn req_daemon_043_a_route_begun_anew_is_come_to_once() {
    let steps = [take("double/m:high"), take(PLAIN), wait(0), take(PLAIN)];
    let bench = bench("double/m:high", &steps, "missing");
    let agent = bench.agent("double/m:high").await;
    let session = agent.open(bench.opening()).await.unwrap();
    let onward = "double was refused the credentials (that account needs signing in again); \
                  carrying on as plain/m:high";
    let mut said = 0;
    let mut told = || {
        let all = bench.said("notice").split_off(said);
        said += all.len();
        all
    };
    let goes = async |plain| {
        let prompt = does(json!({"double": [failing("refused")], "plain": plain}));
        assert_eq!(bench.turn(&session, &prompt).await, text("done"));
    };

    // Lost as it is tried again there.
    goes(json!([[{"die": 1}], [{"say": "done"}]])).await;
    let [come, waits, anew] = &told()[..] else {
        panic!("{:?}", bench.said("notice"));
    };
    assert_eq!(come, onward);
    assert!(waits.contains("; trying again in 0s"), "{waits}");
    assert!(anew.ends_with("; beginning anew there"), "{anew}");

    // And as it is first tried in a turn, of a session that was had elsewhere since.
    let there = does(json!({"double": [{"say": "there"}]}));
    assert_eq!(bench.turn(&session, &there).await, text("there"));
    assert_eq!(told(), Vec::<String>::new());
    kills(&bench, "plain").await;
    goes(json!([{"say": "done"}])).await;
    let [come, anew] = &told()[..] else {
        panic!("{:?}", bench.said("notice"));
    };
    assert_eq!(come, onward);
    assert!(anew.ends_with("; beginning anew there"), "{anew}");
}

/// REQ-DAEMON-043, REQ-DAEMON-032: one lost between turns fails the next, wherever it was had, and
/// no other route answers it with nothing of what was said.
#[tokio::test]
async fn req_daemon_043_a_turn_with_nothing_tried_fails_where_its_conversation_is_lost() {
    let there = "other/n:low";
    for root in [
        &[take(PLAIN), take(there)][..],
        &[take(there), take(PLAIN), take(there)],
    ] {
        let bench = bench(PLAIN, root, "sole");
        let agent = bench.agent(PLAIN).await;
        let session = agent.open(bench.opening()).await.unwrap();
        assert_eq!(bench.turn(&session, "echo a").await, text("a"));
        let at = if session.runs_at().0 == "n" {
            "other"
        } else {
            "plain"
        };
        std::fs::write(bench.package(at).join("sole"), "").unwrap();
        kills(&bench, at).await;
        let asked = || ["plain", "other"].map(|id| bench.prompts(id).len());
        let before = asked();
        // Which its owner knows once it can be asked nothing.
        while !session.natives().await.is_empty() {}
        let failed = bench.turn(&session, "echo b").await.unwrap_err();
        assert_eq!(failed.message, gone(&session));
        let lost = failed.lost.unwrap();
        assert!(!lost.asked && lost.went.is_none());
        assert_eq!(asked(), before);
    }
}

/// REQ-HRNDRV-017, REQ-DAEMON-043: a fork of a conversation its CLI does not have fails, and no
/// other route answers it with nothing of what was said.
#[tokio::test]
async fn req_hrndrv_017_a_fork_of_a_lost_conversation_fails() {
    let bench = bench(PLAIN, &[take(PLAIN), take("other/n:low")], "missing");
    let agent = bench.agent(PLAIN).await;
    let session = agent.open(bench.opening()).await.unwrap();
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    let pid = std::fs::read_to_string(bench.package("plain").join("pid")).unwrap();
    let pid = Pid::from_raw(pid.parse().unwrap());
    kill(pid, Signal::SIGKILL).unwrap();
    waited("end of the driver", || kill(pid, None).is_err()).await;
    let forks = Opening {
        fork_of: Some(session.clone()),
        ..bench.opening()
    };
    let fork = agent.open(forks).await.unwrap();
    for _ in 0..2 {
        let failed = bench.turn(&fork, "echo b").await.unwrap_err();
        assert_eq!(
            (&*failed.kind, &*failed.message),
            ("SessionError", &*gone(&session))
        );
    }
    assert_eq!(bench.prompts("other"), Vec::<String>::new());
}

/// REQ-HRNDRV-011, REQ-DAEMON-043: words that cut a turn off while a route begins anew go to the
/// agent with what the turn was to go on with there, which none has had.
#[tokio::test]
async fn req_hrndrv_011_a_prompt_nobody_had_goes_on_with_the_words() {
    let bench = bench(PLAIN, &[take(PLAIN), take("other/n:low")], "missing");
    // From when the conversation is found to be lost on, until it is let to.
    let held = bench.package("plain").join("held");
    std::fs::write(bench.package("plain").join("missing"), "held").unwrap();
    let agent = bench.agent(PLAIN).await;
    let session = agent.open(bench.opening()).await.unwrap();
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    let once = Mutex::new(true);
    bench.hangs(HookKind::Stop, move |_| {
        Ok(Verdict::Stop {
            block: std::mem::take(&mut *lock(&once)),
            reason: "echo more".into(),
        })
    });
    let dies = does(json!({"plain": [{"die": 1}], "other": [{"say": "there"}]}));
    let anew = |one: &String| one.ends_with("; beginning anew there");
    let taken = {
        let (session, spent) = (session.clone(), bench.spent.clone());
        tokio::spawn(async move { session.turn(asks(&dies), spent).await })
    };
    waited("route begun anew", || bench.said("notice").iter().any(anew)).await;
    waited("held", || held.exists()).await;
    session.steer("and this", false).await.unwrap();
    std::fs::remove_file(held).unwrap();
    assert_eq!(taken.await.unwrap(), text("more\n\nand this"));
}

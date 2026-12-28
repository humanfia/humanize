//! Turns whose attempts fail, walked along the nous of their agent.

use std::sync::atomic::{AtomicBool, Ordering};

use super::*;
use crate::seam::reach::Clock as _;

pub(super) fn book(roots: &[(&'static str, &[Step])]) -> Book {
    let roots = roots.iter().map(|(root, steps)| (*root, steps.to_vec()));
    Book {
        roots: roots.collect(),
        ..Book::default()
    }
}

const HERE: &str = "double/m:high";

/// REQ-DAEMON-043: an attempt that failed is made again after a wait, in the same session.
#[tokio::test]
async fn req_daemon_043_a_failed_attempt_is_made_again() {
    let steps = [take(HERE), wait(30), take(HERE)];
    let mut book = book(&[(HERE, &steps)]);
    book.again = Some(Again::Route { taken: 1, goes: 2 });
    let (told, landed) = (book.told.clone(), book.landed.clone());
    let bench = Bench::new().walked(book);
    let session = bench.session().await;
    let prompt = does(json!([[failing("throttled")], [{"say": "done"}]]));
    assert_eq!(bench.turn(&session, &prompt).await, text("done"));

    let turns = bench.asked("double", "turn.start");
    assert_eq!(turns.len(), 2);
    assert_eq!(turns[0]["session_id"], turns[1]["session_id"]);
    assert_ne!(turns[0]["turn_id"], turns[1]["turn_id"]);
    assert_eq!([&turns[0]["onward"], &turns[1]["onward"]], [false, true]);
    assert_eq!(bench.clock.passed(), Duration::from_secs(30));
    let notice = &bench.said("notice")[0];
    assert!(notice.starts_with("double is rate-limited ("), "{notice}");
    assert!(
        notice.ends_with("; trying again in 30s (1 of 2)"),
        "{notice}"
    );
    let kinds: Vec<_> = bench.heard.all().into_iter().map(|one| one.0).collect();
    let whole = ["opened", "begins", "notice", "text", "result", "ends"];
    assert_eq!(kinds, whole);
    let faults = [("-", false), ("throttled", false), ("throttled", false)];
    assert_eq!(*lock(&told), faults.map(|(one, on)| (one.to_owned(), on)));
    assert_eq!(*lock(&landed), 1);
}

/// REQ-DAEMON-043: a nous walked again says where each of its steps goes, the route it came from
/// included.
#[tokio::test]
async fn req_daemon_043_a_nous_walked_again_says_where_it_goes() {
    let steps = [take(HERE), wait(0), take(HERE), take(HERE)];
    let mut book = book(&[(HERE, &steps)]);
    let (name, goes) = ("deep".to_owned(), 1);
    book.again = Some(Again::Nous {
        name,
        taken: 1,
        goes,
    });
    let bench = Bench::new().walked(book);
    let session = bench.session().await;
    let fails = || [failing("refused")];
    let prompt = does(json!([fails(), fails(), [{"say": "done"}]]));
    assert_eq!(bench.turn(&session, &prompt).await, text("done"));
    let onward = "double was refused the credentials (that account needs signing in again); \
                  carrying on as double/m:high";
    let again = "deep failed; walking it again in 0s (1 of 1)";
    assert_eq!(bench.said("notice"), [again, onward, onward]);
}

/// REQ-DAEMON-043, REQ-HRNDRV-011: a turn goes on elsewhere in a conversation of its own, and the
/// next begins where its nous does.
#[tokio::test]
async fn req_daemon_043_a_turn_goes_on_at_another_route() {
    let steps = [take(HERE), take("other@work/n:low")];
    let mut bench = Bench::new().walked(book(&[(HERE, &steps)]));
    bench.means.accounts = Some(Arc::new(Saved));
    bench.installs("other", |said| said);
    let session = bench.session().await;
    let script = json!({"double": [failing("refused")], "other": [{"say": "from there"}]});
    let prompt = does(script);
    assert_eq!(bench.turn(&session, &prompt).await, text("from there"));

    let there = bench.asked("other", "session.open");
    assert_eq!(there.len(), 1);
    assert_eq!(there[0]["agent"]["model"], "n");
    assert_eq!(there[0]["agent"]["effort"], "low");
    assert_eq!(there[0]["agent"]["account"]["name"], "work");
    assert_eq!(there[0]["agent"]["name"], "Ada");
    let notice = &bench.said("notice")[0];
    assert!(
        notice.contains("; carrying on as other@work/n:low"),
        "{notice}"
    );
    let kept = bench.record.sessions();
    let (here, there) = (&kept[0], &kept[1]);
    assert_eq!([here.backend.as_str(), &there.backend], ["double", "other"]);
    assert_eq!(
        [&here.parent, &there.parent, &there.provider],
        ["", "", "work"]
    );
    assert_eq!(session.id().as_ref(), Some(&there.ident));
    assert_eq!(session.runs_at(), ("n".into(), "low".into()));
    assert_eq!(session.set_to(), "m");

    assert_eq!(bench.turn(&session, &prompt).await, text("from there"));
    assert_eq!(bench.asked("double", "session.open").len(), 1);
    assert_eq!(bench.asked("other", "session.open").len(), 1);
    assert_eq!(bench.prompts("double").len(), 2);
    let onward = bench.asked("other", "turn.start");
    assert_eq!([&onward[0]["onward"], &onward[1]["onward"]], [false, false]);
}

/// The accounts there are, until they are removed.
#[derive(Default)]
struct Removable(AtomicBool);

impl Accounts for Removable {
    fn find(&self, harness: &str, name: &str) -> Result<Option<Account>, Failure> {
        let is_there = !self.0.load(Ordering::Relaxed);
        Ok(Saved.find(harness, name)?.filter(|_| is_there))
    }
}

/// REQ-DAEMON-043: an account removed after an agent took a turn as it is still that agent's, there
/// as at its own route, and no other's.
#[tokio::test]
async fn req_daemon_043_an_agent_goes_on_as_an_account_removed_since() {
    let steps = [take(HERE), take("other@work/n:low")];
    let mut bench = Bench::new().walked(book(&[(HERE, &steps)]));
    let accounts = Arc::new(Removable::default());
    bench.means.accounts = Some(accounts.clone());
    bench.installs("other", |said| said);
    let script = json!({"double": [failing("refused")], "other": [{"say": "from there"}]});
    let prompt = does(script);
    let agent = bench.agent(HERE).await;
    let session = agent.open(bench.opening()).await.unwrap();
    assert_eq!(bench.turn(&session, &prompt).await, text("from there"));

    accounts.0.store(true, Ordering::Relaxed);
    assert_eq!(bench.turn(&session, &prompt).await, text("from there"));
    assert_eq!(bench.asked("other", "session.open").len(), 1);
    let another = agent.open(bench.opening()).await.unwrap();
    assert_eq!(bench.turn(&another, &prompt).await, text("from there"));
    let opened = bench.asked("other", "session.open").pop().unwrap();
    assert_eq!(opened["agent"]["account"]["name"], "work");

    // A copy of it that goes on from its conversation does so there too, as a side question does.
    let forks = Opening {
        fork_of: Some(session.clone()),
        ..bench.opening()
    };
    let fork = session.copies("a copy").open(forks).await.unwrap();
    assert_eq!(bench.turn(&fork, &prompt).await, text("from there"));
    let opened = bench.asked("other", "session.open").pop().unwrap();
    assert_eq!(opened["agent"]["account"]["name"], "work");
    assert!(opened["fork_of"].is_string());

    let later = bench.agent(HERE).await;
    let later = later.open(bench.opening()).await.unwrap();
    let failed = bench.turn(&later, &prompt).await.unwrap_err();
    assert_eq!(failed.fields["fault"], "refused");
    assert_eq!(bench.prompts("other").len(), 4);
}

/// What the fence of a session takes away is said of it once, not at each route again, and again
/// where it is moved to.
#[tokio::test]
async fn what_a_fence_takes_away_is_said_once() {
    let steps = [take(HERE), take("other/n")];
    let bench = Bench::new().walked(book(&[(HERE, &steps)]));
    bench.installs("other", |said| said);
    let session = bench.session().await;
    let fenced = json!({"event": "notice", "text": "Landlock holds this fence without them."});
    let own = json!({"event": "notice", "text": "Another model answered."});
    let here = json!([fenced, own, failing("refused")]);
    let prompt = does(json!({"double": here, "other": [fenced, own, {"say": "there"}]}));
    let said = || {
        let all = bench.said("notice").into_iter();
        let all = all.filter(|one| !one.contains("carrying on"));
        all.map(|one| one.split(' ').next().unwrap().to_owned())
            .collect::<Vec<_>>()
    };
    assert_eq!(bench.turn(&session, &prompt).await, text("there"));
    assert_eq!(said(), ["Landlock", "Another", "Another"]);
    session.relocate(placed(&bench.at("beside"))).await.unwrap();
    bench.turn(&session, &prompt).await.unwrap();
    assert_eq!(said()[3..], ["Landlock", "Another", "Another"]);
}

/// REQ-DAEMON-043: the last failure is the turn's, with what a person does about it.
#[tokio::test]
async fn req_daemon_043_a_nous_spent_fails_with_the_last_failure() {
    let steps = [take(HERE), take("other/n")];
    let bench = Bench::new().walked(book(&[(HERE, &steps)]));
    bench.installs("other", |said| said);
    let session = bench.session().await;
    let script = json!({"double": [failing("refused")], "other": [failing("throttled")]});
    let failed = bench.turn(&session, &does(script)).await.unwrap_err();
    assert_eq!(failed.message, "it was throttled");
    assert_eq!(failed.fields["fault"], "throttled");
    assert!(!failed.fields["fix"].as_str().unwrap().is_empty());
    // Whoever follows the run is not told: a flow may get over it.
    assert_eq!(bench.said("failed"), [""; 0]);
    assert_eq!(bench.heard.all().last().unwrap().0, "ends");
    // The session is where it was, and takes another.
    assert_eq!(bench.turn(&session, "echo on").await, text("on"));
    assert_eq!(session.runs_at(), ("m".into(), "high".into()));
}

/// REQ-DAEMON-043, REQ-HRNDRV-010: no other attempt is made after a failure none could help.
#[tokio::test]
async fn req_daemon_043_a_final_failure_ends_the_turn() {
    let steps = [take(HERE), take(HERE)];
    let bench = Bench::new().walked(book(&[(HERE, &steps)]));
    let session = bench.session().await;
    let last = json!({"final": true, "fault": "refused"});
    for (kind, data) in [("HarnessRefused", last), ("SessionError", json!({}))] {
        let prompt = does(json!([{"fail": kind, "why": "no", "data": data}]));
        let failed = why(bench.turn(&session, &prompt).await);
        assert_eq!(failed, (kind.to_owned(), "no".to_owned()));
    }
    assert_eq!(bench.prompts("double").len(), 2);
    assert!(bench.said("notice").is_empty());
}

/// REQ-DAEMON-043: a turn cut off while it waits to be tried again is not.
#[tokio::test]
async fn req_daemon_043_a_wait_is_cut_off() {
    let steps = [take(HERE), wait(3600), take(HERE)];
    let bench = Bench::new().walked(book(&[(HERE, &steps)])).still();
    let session = bench.session().await;
    let asked = asks(&does(json!([failing("throttled")])));
    let taken = bench.takes(&session, asked, "notice").await;
    session.interrupt();
    assert_eq!(why(taken.await.unwrap()).0, "Cancelled");
    assert_eq!(bench.prompts("double").len(), 1);
    assert_eq!(bench.said("notice")[1..], ["turn cut off: interrupted"]);
    // One nobody waits for any more is cut off too, and lets the next be taken.
    let asked = asks(&does(json!([failing("contended")])));
    let taken = bench.takes(&session, asked, "notice").await;
    taken.abort();
    assert_eq!(bench.turn(&session, "echo next").await, text("next"));
}

/// REQ-DAEMON-043: nor is one whose time runs out while it waits.
#[tokio::test]
async fn req_daemon_043_a_wait_ends_with_the_time_there_was() {
    let steps = [take(HERE), wait(3600), take(HERE)];
    let bench = Bench::new().walked(book(&[(HERE, &steps)])).still();
    let session = bench.session().await;
    let limits = Limits {
        deadline: Some(bench.clock.now() + Duration::from_secs(60)),
        deadline_graceful: false,
        ..Limits::default()
    };
    let asked = TurnRequest {
        limits,
        ..asks(&does(json!([failing("throttled")])))
    };
    let taken = bench.takes(&session, asked, "notice").await;
    bench.clock.passes(Duration::from_secs(59));
    // Nor by what the time of day is set to, which is no time that passed.
    for wall in [400, 0] {
        let wall = Duration::from_secs(wall * 86400);
        bench.clock.sets(std::time::UNIX_EPOCH + wall);
        tokio::time::sleep(Duration::from_millis(30)).await;
        assert!(!taken.is_finished());
    }
    bench.clock.passes(Duration::from_secs(1));
    let ended = tokio::time::timeout(Duration::from_secs(20), taken).await;
    let ended = ended.expect("it waits no longer than it may").unwrap();
    assert_eq!(why(ended).0, "DurationExceeded");
    assert_eq!(bench.prompts("double").len(), 1);
}

/// REQ-DAEMON-043: a route this turn cannot be taken at is passed over, and nothing asked of it.
#[tokio::test]
async fn req_daemon_043_a_route_that_cannot_take_the_turn_is_passed_over() {
    let steps = [
        "nothing/x",
        "other@gone/n",
        "plain/n",
        "other/refused",
        HERE,
    ]
    .map(take);
    let steps = [&[take(HERE)][..], &steps].concat();
    let book = book(&[(HERE, &steps)]);
    let told = book.told.clone();
    let mut bench = Bench::new().walked(book);
    bench.means.accounts = Some(Arc::new(Saved));
    bench.installs("other", |said| said);
    bench.installs("plain", |said| format!("{said}reflective = [\"cli\"]\n"));
    let agent = bench.agent(HERE).await;
    let tool = Tool {
        name: "look".into(),
        description: String::new(),
        parameters: json!({}),
        cli: false,
        call: Arc::new(turns::Says),
    };
    let opening = Opening {
        tools: vec![tool],
        ..bench.opening()
    };
    let session = agent.open(opening).await.unwrap();
    let prompt = does(json!([[failing("missing")], [{"say": "after all"}]]));
    assert_eq!(bench.turn(&session, &prompt).await, text("after all"));
    let skipped = [false, false, true, true, true, true];
    let told: Vec<_> = lock(&told).iter().map(|one| one.1).collect();
    assert_eq!(told, skipped);
    assert!(bench.prompts("plain").is_empty() && bench.prompts("other").is_empty());
}

/// REQ-DAEMON-043: a route whose harness is not installed is one the turn fails at, said as it goes
/// on from it, and the last failure where it goes on nowhere.
#[tokio::test]
async fn req_daemon_043_a_harness_not_installed_fails_the_turn_there() {
    let steps = [take(HERE), take("other/absent:high"), take("other/n:low")];
    for steps in [&steps[..], &steps[..2]] {
        let book = book(&[(HERE, steps)]);
        let told = book.told.clone();
        let bench = Bench::new().walked(book);
        bench.installs("other", |said| said);
        let session = bench.session().await;
        let script = json!({"double": [failing("refused")], "other": [{"say": "there"}]});
        let landed = bench.turn(&session, &does(script)).await;
        let moves = bench.said("notice");
        assert!(
            moves[0].ends_with("; carrying on as other/absent:high"),
            "{moves:?}"
        );
        if steps.len() == 3 {
            assert_eq!(landed, text("there"));
            let onward = "other is not installed here; carrying on as other/n:low";
            assert_eq!(moves[1], onward);
        } else {
            let failed = landed.unwrap_err();
            assert_eq!(failed.kind, "HarnessNotInstalled");
            assert_eq!(failed.message, "other is not installed here");
        }
        assert_eq!(lock(&told)[2], ("missing".to_owned(), false));
    }
}

/// REQ-DAEMON-043: a harness that works nowhere has no shell for a program of the flow's, whether or
/// not its manifest says so, and takes no turn of an agent offered one.
#[tokio::test]
async fn req_daemon_043_a_route_with_no_shell_is_passed_over() {
    let steps = [take(HERE), take("called/n"), take(HERE)];
    let mut bench = Bench::new().walked(book(&[(HERE, &steps)]));
    bench.means.accounts = Some(Arc::new(Saved));
    bench.installs("called", |said| said + "environment = false\n");
    let tool = Tool {
        name: "look".into(),
        description: String::new(),
        parameters: json!({}),
        cli: true,
        call: Arc::new(turns::Says),
    };
    let opening = Opening {
        tools: vec![tool],
        ..bench.opening()
    };
    let session = bench.agent(HERE).await.open(opening).await.unwrap();
    let prompt = does(json!([[failing("missing")], [{"say": "after all"}]]));
    assert_eq!(bench.turn(&session, &prompt).await, text("after all"));
    assert!(bench.asked("called", "session.open").is_empty());
}

/// A nous that comes to no agent at all fails as a harness that is missing.
#[tokio::test]
async fn a_nous_of_no_agent_here_says_so() {
    let bench = Bench::new().walked(book(&[(HERE, &[take("nothing/x")])]));
    let session = bench.session().await;
    let failed = bench.turn(&session, "echo a").await.unwrap_err();
    assert_eq!(failed.kind, "HarnessMissing");
    let said = "nothing/x names no agent that can take this turn";
    assert_eq!(failed.message, said);
    assert!(bench.prompts("double").is_empty());
}

/// REQ-DAEMON-043: the rung of the agent goes with the turn, in the words of the harness there.
#[tokio::test]
async fn a_rung_is_carried_to_another_harness() {
    let steps = [take(HERE), take("other/n")];
    let bench = Bench::new().walked(book(&[(HERE, &steps)]));
    bench.installs("other", |said| said);
    let efforts = json!(["ultra", "deep", "off"]).to_string();
    std::fs::write(bench.package("other").join("efforts.json"), efforts).unwrap();
    let session = bench.session().await;
    let script = json!({"double": [failing("refused")], "other": [{"say": "there"}]});
    assert_eq!(bench.turn(&session, &does(script)).await, text("there"));
    assert_eq!(
        bench.asked("other", "session.open")[0]["agent"]["effort"],
        "deep"
    );
    let moved = &bench.said("notice")[0];
    assert!(moved.ends_with("carrying on as other/n:deep"), "{moved}");
}

/// A virtual nous is an agent under its own name, whose entry it is itself.
#[tokio::test]
async fn an_agent_is_a_nous_somebody_wrote() {
    let steps = [take("double/m:low"), take("other/n")];
    let bench = Bench::new().walked(book(&[("mine", &steps)]));
    bench.installs("other", |said| said);
    let agent = bench.agent("mine").await;
    let at = (agent.harness(), agent.model(), agent.effort());
    assert_eq!(at, ("double", "m", "low"));
    let session = agent.open(bench.opening()).await.unwrap();
    let script = json!({"double": [failing("refused")], "other": [{"say": "there"}]});
    assert_eq!(bench.turn(&session, &does(script)).await, text("there"));
    // The rung the book pins at its entry is that entry's alone.
    assert_eq!(
        bench.asked("other", "session.open")[0]["agent"]["effort"],
        ""
    );

    let none = bench.harnesses().open("theirs", How::default()).await;
    assert_eq!(none.err().unwrap().message, "there is no nous theirs");
}

/// A turn at a rung of its own is taken where that rung is, and at nobody's else.
#[tokio::test]
async fn a_turn_is_taken_at_a_rung_of_its_own() {
    let steps = [take("double/m"), take("other/n"), take("other/k")];
    let bench = Bench::new().walked(book(&[("double/m", &steps)]));
    bench.installs("other", |said| said);
    let agent = bench.agent("double/m").await;
    let session = agent.open(bench.opening()).await.unwrap();
    let script = json!({"double": [failing("refused")], "other": [{"say": "there"}]});
    let asked = TurnRequest {
        effort: Some("max".into()),
        ..asks(&does(script))
    };
    let answer = session.turn(asked, bench.spent.clone()).await;
    assert_eq!(answer, text("there"));
    let checked = bench.asked("other", "agent.check");
    assert_eq!(checked.len(), 1);
    assert_eq!(checked[0]["agent"]["effort"], "max");
    assert_eq!(bench.asked("double", "turn.start")[0]["effort"], "max");
    assert_eq!(bench.asked("other", "turn.start")[0]["effort"], "max");
    assert_eq!(
        bench.asked("other", "session.open")[0]["agent"]["effort"],
        ""
    );
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    let usual = &bench.asked("double", "turn.start")[1];
    assert_eq!(usual.get("effort"), None);
}

/// REQ-DAEMON-043: in a nous somebody wrote, the entry's rung is the entry's alone: the same model
/// at none is another route, in a conversation of its own.
#[tokio::test]
async fn req_daemon_043_an_entry_with_a_rung_is_not_the_route_without() {
    let steps = [take("double/m:max"), take("double/m")];
    let bench = Bench::new().walked(book(&[("mine", &steps)]));
    let agent = bench.agent("mine").await;
    let plain = walk::plainly(bench.opening().permission);
    let checked = agent.check(&plain).await.unwrap();
    let checked: Vec<_> = checked.into_iter().map(|one| one.route.nous).collect();
    assert_eq!(checked, ["double/m:max", "double/m"]);

    let session = agent.open(bench.opening()).await.unwrap();
    let prompt = does(json!([[failing("throttled")], [{"say": "eased"}]]));
    assert_eq!(bench.turn(&session, &prompt).await, text("eased"));
    let opened = bench.asked("double", "session.open");
    let efforts: Vec<_> = opened.iter().map(|one| &one["agent"]["effort"]).collect();
    assert_eq!(efforts, ["max", ""]);
    let turns = bench.asked("double", "turn.start");
    assert_eq!(turns[1]["session_id"], opened[1]["session_id"]);
    assert_eq!(turns[1]["onward"], false);
    let notice = &bench.said("notice")[0];
    assert!(notice.ends_with("; carrying on as double/m"), "{notice}");
}

/// A turn at an effort the agent's own model does not take is not asked of it, and goes on where it
/// is taken; where that is nowhere, what the agent does run is said with it.
#[tokio::test]
async fn a_rung_the_agent_itself_does_not_take_is_passed_over() {
    let steps = [take("double/m"), take("other/n:low")];
    let mut bench = Bench::new().walked(book(&[("double/m", &steps)]));
    bench.means.models = Some(Arc::new(Offers(Offered {
        models: Vec::new(),
        asked: String::new(),
    })));
    bench.installs("other", |said| said);
    let agent = bench.agent("double/m").await;
    let session = agent.open(bench.opening()).await.unwrap();
    let at = |effort: &str| TurnRequest {
        effort: Some(effort.into()),
        ..asks("echo a")
    };
    let answer = session.turn(at("odd"), bench.spent.clone()).await;
    assert_eq!(answer, text("a"));
    assert!(bench.prompts("double").is_empty());
    assert_eq!(bench.prompts("other").len(), 1);
    assert!(bench.said("notice").is_empty());

    let agent = bench.agent("double/k").await;
    let session = agent.open(bench.opening()).await.unwrap();
    let chosen = does(json!([{"answer": "at j", "model": "j", "effort": ""}]));
    assert_eq!(bench.turn(&session, &chosen).await, text("at j"));
    let failed = session.turn(at("odd"), bench.spent.clone()).await;
    let failed = failed.unwrap_err();
    assert_eq!(failed.kind, "HarnessMissing");
    let said = "double/k names no agent that can take this turn";
    assert_eq!(failed.message, said);
    assert_eq!(failed.fields["fault"], "missing");
    let fix = failed.fields["fix"].as_str().unwrap();
    assert!(
        fix.starts_with("this account has not been checked"),
        "{fix}"
    );
    assert_eq!(bench.prompts("double").len(), 1);
    // It is asked of the model the session runs at now.
    let checked = bench.asked("double", "agent.check").pop().unwrap();
    assert_eq!(
        [&checked["agent"]["model"], &checked["agent"]["effort"]],
        ["j", "odd"]
    );
}

/// REQ-DAEMON-032, REQ-DAEMON-043: a conversation lost at a route the turns have come back from is
/// begun from nothing there alone: the one they are taken in is not lost with it.
#[tokio::test]
async fn a_conversation_lost_at_another_route_leaves_the_one_there_is() {
    let steps = [take(HERE), take("other/n:low")];
    let bench = Bench::new().walked(book(&[(HERE, &steps)]));
    bench.installs("other", |said| said);
    let session = bench.session().await;
    let away = |there| does(json!({"double": [failing("throttled")], "other": [there]}));
    let there = away(json!({"say": "there"}));
    assert_eq!(bench.turn(&session, &there).await, text("there"));
    assert_eq!(bench.turn(&session, "echo back").await, text("back"));
    let ident = session.id();
    std::fs::write(bench.package("other").join("sole"), "").unwrap();
    for _ in 0..2 {
        let died = bench.turn(&session, &away(json!({"die": 1}))).await;
        assert_eq!(died.unwrap_err().lost, None);
    }
    let failed = bench.turn(&session, &away(failing("refused"))).await;
    assert_eq!(failed.unwrap_err().lost, None);
    assert_eq!(session.id(), ident);
    assert_eq!(bench.turn(&session, "echo on").await, text("on"));
    assert_eq!(session.id(), ident);
    assert_eq!(bench.asked("double", "session.open").len(), 1);

    // It is lost where that is the one they are taken in.
    let there = away(json!({"say": "again"}));
    assert_eq!(bench.turn(&session, &there).await, text("again"));
    let died = bench.turn(&session, &away(json!({"die": 1}))).await;
    assert_eq!(died.unwrap_err().lost, None);
    let lost = bench.turn(&session, &there).await.unwrap_err();
    assert!(lost.lost.is_some(), "{lost:?}");
}

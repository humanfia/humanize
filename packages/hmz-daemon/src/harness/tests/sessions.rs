//! Conversations, as they are kept, forked, moved and gone on with.

use serde_json::Value;

use std::os::unix::fs::symlink;

use super::*;
#[cfg(target_os = "linux")]
use crate::coganchor::fake::{Does, FakeController};

const CARRIES: &str = r#"["steering", "fork", "memory"]"#;

/// REQ-HRNDRV-027: a turn whose driver process ended fails as one dropped, and the conversation
/// goes on in a new process.
#[tokio::test]
async fn req_hrndrv_027_a_conversation_outlives_its_process() {
    let bench = Bench::new();
    let session = bench.session().await;
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    let id = session.id().unwrap();
    let failed = bench.turn(&session, "die").await.unwrap_err();
    assert_eq!(failed.kind, "HarnessDropped");
    // What it spent nobody can say any more.
    assert_eq!(bench.spent().counting, Counting::Unknown);

    assert_eq!(bench.turn(&session, "echo b").await, text("b"));
    assert_eq!(bench.asked("double", "driver.hello").len(), 2);
    let opened = bench.asked("double", "session.open");
    let kept = json!({"harness": "double", "id": id, "at": bench.at("sessions/double")});
    assert_eq!(opened[0].get("carry_on"), None);
    assert_eq!(opened[1]["carry_on"], kept);
    assert_ne!(opened[0]["session_id"], opened[1]["session_id"]);
    assert_eq!(bench.count("opened"), 1);
}

/// REQ-HRNDRV-027, REQ-DAEMON-043: within one turn, too, where its nous tries again.
#[tokio::test]
async fn req_hrndrv_027_an_attempt_dropped_is_made_again() {
    let mut roots = HashMap::new();
    let here = "double/m:high";
    roots.insert(here, vec![take(here), wait(1), take(here)]);
    let bench = Bench::new().walked(Book {
        roots,
        ..Book::default()
    });
    let session = bench.session().await;
    let script = json!([[{"say": "half"}, {"die": 1}], [{"say": "whole"}]]);
    assert_eq!(bench.turn(&session, &does(script)).await, text("whole"));
    assert_eq!(bench.asked("double", "driver.hello").len(), 2);
    let notice = &bench.said("notice")[0];
    let resumes = "; reopening and resuming conversation-";
    assert!(notice.contains(resumes), "{notice}");

    // One whose process still is may begin anew, where it landed no turn to go on from.
    let session = bench.session().await;
    let killed = |then: &str| does(json!([[failing("killed")], [{"say": then}]]));
    for (say, whole) in [("a", false), ("b", true)] {
        assert_eq!(bench.turn(&session, &killed(say)).await, text(say));
        let notice = bench.said("notice").pop().unwrap();
        let anew = notice.contains("; reopening and resuming the conversation; ");
        assert_eq!(
            (anew, notice.contains(resumes)),
            (!whole, whole),
            "{notice}"
        );
    }
}

/// INV-DAEMON-002: a session named again is a fork of what its driver was given to carry on in a
/// copy, and of nothing where its harness only began anew, though it went on in its place before.
#[tokio::test]
async fn a_session_named_again_is_a_fork_only_of_what_it_carries_on() {
    let bench = Bench::new();
    let session = bench.session().await;
    let first = does(json!([{"say": "a"}, {"forgets": 1}]));
    assert_eq!(bench.turn(&session, &first).await, text("a"));
    assert_eq!(bench.turn(&session, "echo b").await, text("b"));
    bench.turn(&session, "die").await.unwrap_err();
    let on = does(json!([{"say": "c"}, {"forgets": 1}]));
    assert_eq!(bench.turn(&session, &on).await, text("c"));
    assert_eq!(bench.record.sessions().len(), 2);
    assert_eq!(bench.turn(&session, "echo d").await, text("d"));
    bench.turn(&session, "die").await.unwrap_err();
    assert_eq!(
        session.relocate(placed(&bench.at("beside"))).await,
        Ok(true)
    );
    assert_eq!(bench.turn(&session, "echo e").await, text("e"));
    let kept = bench.record.sessions();
    let parents: Vec<_> = kept.iter().map(|one| one.parent.as_str()).collect();
    assert_eq!(parents, ["", "", "", &kept[2].ident]);
    let named: std::collections::BTreeSet<_> = kept.iter().map(|one| &one.ident).collect();
    assert_eq!(named.len(), 4);
}

/// REQ-HRNDRV-017: a fork goes on from the conversation as it stands, and only of its own agent.
#[tokio::test]
async fn req_hrndrv_017_a_conversation_is_forked() {
    let bench = Bench::new();
    let agent = bench.agent("double/m").await;
    let session = agent.open(bench.opening()).await.unwrap();
    let forks = |of: &Arc<dyn AgentSession>| Opening {
        fork_of: Some(of.clone()),
        ..bench.opening()
    };
    let refused = agent.open(forks(&session)).await.err().unwrap();
    let none = "the session to fork has taken no turn to carry on from";
    assert_eq!(
        (refused.kind.as_str(), refused.message.as_str()),
        ("SessionError", none)
    );

    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    let fork = agent.open(forks(&session)).await.unwrap();
    let opened = bench.asked("double", "session.open");
    assert_eq!(opened[1]["fork_of"], opened[0]["session_id"]);
    assert_eq!(bench.turn(&fork, "echo b").await, text("b"));
    let kept = bench.record.sessions();
    assert_eq!(kept[1].parent, session.id().unwrap());
    assert_ne!(kept[1].ident, kept[0].ident);
    // One that has taken no turn of its own cannot be.
    let refused = agent.open(forks(&agent.open(forks(&session)).await.unwrap()));
    assert!(refused.await.is_err());

    let other = bench.agent("double/m").await;
    let refused = other.open(forks(&session)).await.err().unwrap();
    let mine = "a session is forked only by the agent it is a session of";
    assert_eq!(refused.message, mine);
    // Past the process it was had in, a fork is of the session that goes on with it in another.
    assert!(bench.turn(&session, "die").await.is_err());
    let fork = agent.open(forks(&session)).await.unwrap();
    let opened = bench.asked("double", "session.open");
    let [.., again, last] = &opened[..] else {
        panic!("{opened:?}");
    };
    assert_eq!(again["carry_on"]["id"], session.id().unwrap());
    assert_eq!(again["regain"], json!(true));
    assert_eq!(last["fork_of"], again["session_id"]);
    session.close().await;
    assert_eq!(bench.turn(&fork, "echo c").await, text("c"));
    let refused = agent.open(forks(&session)).await.err().unwrap();
    assert_eq!(refused.message, "the session to fork is closed");
}

/// REQ-HRNDRV-017: a copy of an agent forks the sessions of the one it is a copy of, and goes on
/// in that fork.
#[tokio::test]
async fn req_hrndrv_017_a_copy_forks_the_sessions_of_its_agent() {
    let bench = Bench::new();
    let session = bench.session().await;
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    let how = How {
        name: "beside".into(),
        copies: true,
        ..How::default()
    };
    let copy = bench.harnesses().open("double/m:high", how).await.unwrap();
    let fork = Opening {
        fork_of: Some(session.clone()),
        ..bench.opening()
    };
    let fork = copy.open(fork).await.unwrap();
    for said in ["b", "c"] {
        assert_eq!(bench.turn(&fork, &format!("echo {said}")).await, text(said));
    }
    let opened = bench.asked("double", "session.open");
    assert_eq!(opened.len(), 2);
    assert_eq!(opened[1]["fork_of"], opened[0]["session_id"]);
}

/// REQ-HRNDRV-017: a fork of what was had elsewhere is of the conversation there.
#[tokio::test]
async fn req_hrndrv_017_a_fork_is_of_what_answered_last() {
    let here = "double/m:high";
    let there = "other/n:low";
    let mut roots = HashMap::new();
    roots.insert(here, vec![take(here), take(there)]);
    let bench = Bench::new().walked(Book {
        roots,
        ..Book::default()
    });
    bench.installs("other", |said| said);
    let agent = bench.agent(here).await;
    let session = agent.open(bench.opening()).await.unwrap();
    let script = json!({"double": [failing("refused")], "other": [{"say": "there"}]});
    assert_eq!(bench.turn(&session, &does(script)).await, text("there"));
    let fork = Opening {
        fork_of: Some(session.clone()),
        ..bench.opening()
    };
    let fork = agent.open(fork).await.unwrap();
    let opened = bench.asked("other", "session.open");
    assert_eq!(opened[1]["fork_of"], opened[0]["session_id"]);
    // Its first turn is taken where that is, and the next from the beginning of the nous.
    assert_eq!(bench.turn(&fork, "echo a").await, text("a"));
    assert_eq!(bench.prompts("double").len(), 1);
    let line = bench.record.sessions().pop().unwrap();
    assert_eq!(line.parent, session.id().unwrap());
    assert_eq!(bench.turn(&fork, "echo b").await, text("b"));
    assert_eq!(bench.prompts("double").len(), 2);
    let own = bench.asked("double", "session.open").pop().unwrap();
    assert_eq!((own.get("fork_of"), own.get("carry_on")), (None, None));
}

/// REQ-HRNDRV-017, REQ-DAEMON-034: another agent like the one of a session that moved goes on
/// from where that answered last, by its own fork while it is open and from what was kept once
/// it has closed.
#[tokio::test]
async fn req_hrndrv_017_an_agent_like_one_that_moved_forks_where_it_answered() {
    let here = "double/m:high";
    let there = "other/n:low";
    let mut roots = HashMap::new();
    roots.insert(here, vec![take(here), take(there)]);
    let bench = Bench::new().walked(Book {
        roots,
        ..Book::default()
    });
    bench.installs("other", |said| said);
    let agent = bench.agent(here).await;
    let session = agent.open(bench.opening()).await.unwrap();
    let script = json!({"double": [failing("refused")], "other": [{"say": "there"}]});
    assert_eq!(bench.turn(&session, &does(script)).await, text("there"));
    assert!(session.forks());

    for closed in [false, true] {
        if closed {
            session.close().await;
        }
        let copy = session.copies("beside");
        let own = (copy.name(), copy.harness(), copy.model(), copy.effort());
        assert_eq!(own, ("beside", "double", "m", "high"));
        let fork = Opening {
            fork_of: Some(session.clone()),
            ..bench.opening()
        };
        let fork = copy.open(fork).await.unwrap();
        let opened = bench.asked("other", "session.open");
        let (first, last) = (&opened[0], opened.last().unwrap());
        assert_eq!(opened.len(), 2 + usize::from(closed));
        assert_eq!(last["agent"]["model"], "n");
        assert_eq!(last["agent"]["effort"], "low");
        if closed {
            assert_eq!(last.get("fork_of"), None);
            assert_eq!(last["carry_on"]["harness"], "other");
            assert_eq!(last["carry_on"]["id"], session.id().unwrap());
        } else {
            assert_eq!(last["fork_of"], first["session_id"]);
        }
        let had = bench.prompts("double").len();
        assert_eq!(bench.turn(&fork, "echo a").await, text("a"));
        assert_eq!(bench.prompts("double").len(), had);
        assert_eq!(bench.turn(&fork, "echo b").await, text("b"));
        assert_eq!(bench.prompts("double").len(), had + 1);
    }
}

/// REQ-HRNDRV-017, REQ-HRNDRV-018: a conversation kept is gone on with, and written down again
/// only as something new.
#[tokio::test]
async fn req_hrndrv_017_a_conversation_is_kept_and_carried_on() {
    let bench = Bench::new();
    let session = bench.session().await;
    let unnamed = session
        .keep(Path::new(&bench.at("kept")))
        .await
        .unwrap_err();
    let said = "double: the session has not been named yet";
    assert_eq!(unnamed.message, said);
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    let kept = session.keep(Path::new(&bench.at("kept"))).await.unwrap();
    let under = bench.at("kept/double/.kept/");
    assert_eq!(kept.harness, "double");
    assert!(kept.at.starts_with(&under), "{}", kept.at);

    let agent = bench.agent("double/m:high").await;
    let carries = |kept| Opening {
        carry_on: Some(kept),
        ..bench.opening()
    };
    let on = agent.open(carries(kept.clone())).await.unwrap();
    let opened = bench.asked("double", "session.open").pop().unwrap();
    assert_eq!(opened["carry_on"], serde_json::to_value(&kept).unwrap());
    assert_eq!(bench.turn(&on, "echo b").await, text("b"));
    assert_eq!(bench.record.sessions().pop().unwrap().parent, kept.id);

    bench.serving("plain", "[]");
    let plain = bench.agent("plain/m").await;
    let here = crate::wire::harness::Kept {
        harness: "plain".into(),
        ..kept.clone()
    };
    let refused = plain.open(carries(here)).await.err().unwrap();
    assert_eq!(refused.message, "plain cannot fork a session");

    let theirs = crate::wire::harness::Kept {
        harness: "claude".into(),
        ..kept
    };
    let refused = agent.open(carries(theirs)).await.err().unwrap();
    assert_eq!(refused.kind, "UnsupportedOperation");
    let said = "double cannot carry on a conversation claude kept";
    assert_eq!(refused.message, said);
}

/// REQ-HRNDRV-025: a session goes on somewhere else, under another id where its harness says so.
#[tokio::test]
async fn req_hrndrv_025_a_session_is_moved() {
    let bench = Bench::new();
    let session = bench.session().await;
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    let was = session.id().unwrap();
    assert_eq!(session.relocate(placed(&bench.at("work"))).await, Ok(false));
    assert!(bench.asked("double", "session.move").is_empty());

    assert_eq!(
        session.relocate(placed(&bench.at("beside"))).await,
        Ok(true)
    );
    assert_eq!(session.id(), None);
    assert_eq!(bench.turn(&session, "echo b").await, text("b"));
    let line = bench.record.sessions().pop().unwrap();
    assert_eq!(session.id().as_ref(), Some(&line.ident));
    assert_eq!(line.parent, was);
    assert_ne!(line.ident, was);

    let refused = session
        .relocate(placed(&bench.at("nowhere")))
        .await
        .unwrap_err();
    assert_eq!(refused.kind, "UnsupportedOperation");
    assert_eq!(
        session.relocate(placed(&bench.at("beside"))).await,
        Ok(false)
    );
}

/// What a conversation is opened with, as its harness driver is told.
#[tokio::test]
async fn a_conversation_is_opened_as_asked() {
    let bench = Bench::new();
    bench.serving("keeps", CARRIES);
    let agent = bench.agent("keeps/m:high").await;
    let skill = crate::seam::agent::Skill {
        name: "look".into(),
        at: "/skills/look".into(),
        root: "/".into(),
    };
    let opening = Opening {
        skills: vec![skill],
        memory: Some("/memory".into()),
        ..bench.opening()
    };
    agent.open(opening).await.unwrap();
    let opened = &bench.asked("keeps", "session.open")[0];
    let told = &opened["agent"];
    assert_eq!(told["harness"], "keeps");
    assert_eq!([&told["model"], &told["effort"]], ["m", "high"]);
    assert_eq!(told["memory_dir"], "/memory");
    assert_eq!(
        opened["skills"],
        json!([{"name": "look", "at": "/skills/look"}])
    );
    assert_eq!(opened["sessions"], bench.at("sessions"));
    assert_eq!(opened["prices"]["$blob"]["size"], 20);

    let nowhere = Opening {
        placement: placed("/no/such/place"),
        ..bench.opening()
    };
    let refused = agent.open(nowhere).await.err().unwrap();
    let said = "/no/such/place is not a directory to open a session in";
    assert_eq!(refused.message, said);
    assert_eq!(bench.count("opened"), 1);
}

/// An agent closed closes what was opened of it.
#[tokio::test]
async fn an_agent_closes_its_sessions() {
    let bench = Bench::new();
    let agent = bench.agent("double/m").await;
    let session = agent.open(bench.opening()).await.unwrap();
    let _other = agent.open(bench.opening()).await.unwrap();
    agent.close().await;
    agent.close().await;
    assert_eq!(bench.count("closed"), 2);
    assert_eq!(
        why(bench.turn(&session, "a").await).1,
        "the session is closed"
    );
    for refused in [
        session.steer("a", true).await,
        session.interject("a").await,
        session
            .relocate(placed(&bench.at("beside")))
            .await
            .map(drop),
    ] {
        assert_eq!(refused.unwrap_err().message, "the session is closed");
    }
    let closed = agent.open(bench.opening()).await.err().unwrap();
    assert_eq!(closed.message, "the agent's driver is closed");
}

/// REQ-HRNDRV-017: a fork whose original went on before it did is refused, in whatever process it
/// is opened again, and one whose original did not is not.
#[tokio::test]
async fn req_hrndrv_017_a_fork_is_refused_what_came_after_it() {
    let here = "double/m:high";
    let mut roots = HashMap::new();
    roots.insert(here, vec![take(here), take("other/n:low")]);
    let bench = Bench::new().walked(Book {
        roots,
        ..Book::default()
    });
    bench.installs("other", |said| said);
    let agent = bench.agent(here).await;
    let last = agent.open(bench.opening()).await.unwrap();
    for (id, script) in [
        ("double", json!([{"say": "there"}])),
        (
            "other",
            json!({"double": [failing("refused")], "other": [{"say": "there"}]}),
        ),
    ] {
        let session = agent.open(bench.opening()).await.unwrap();
        let forks = || Opening {
            fork_of: Some(session.clone()),
            ..bench.opening()
        };
        assert_eq!(
            bench.turn(&session, &does(script.clone())).await,
            text("there")
        );
        let (early, late) = (forks(), forks());
        let early = agent.open(early).await.unwrap();
        let ends = does(json!({"double": [failing("refused")], "other": [{"die": 1}]}));
        let ends = if id == "double" { "die" } else { ends.as_str() };
        assert!(bench.turn(&last, ends).await.is_err());
        assert_eq!(bench.turn(&early, "echo a").await, text("a"));

        let late = agent.open(late).await.unwrap();
        assert!(bench.turn(&last, ends).await.is_err());
        assert_eq!(bench.turn(&session, &does(script)).await, text("there"));
        let before = bench.prompts(id).len();
        let refused = why(bench.turn(&late, "echo b").await);
        let said = format!(
            "{id}: the conversation this one was forked from has taken a turn since; fork it \
             again to branch from where it is now"
        );
        assert_eq!(refused, ("SessionError".into(), said));
        assert_eq!(bench.prompts(id).len(), before);
    }
}

/// Nothing is opened of a session that is closed, or stays open where it was being
/// opened meanwhile.
#[tokio::test]
async fn a_session_closed_is_not_opened_again() {
    let bench = Bench::new();
    let session = bench.session().await;
    session.close().await;
    assert!(session.natives().await.is_err());
    assert_eq!(bench.asked("double", "session.open").len(), 1);

    let session = bench.session().await;
    assert!(bench.turn(&session, "die").await.is_err());
    let held = bench.package("double").join("held");
    std::fs::write(&held, "").unwrap();
    let asks = tokio::spawn({
        let session = session.clone();
        async move { session.natives().await }
    });
    let opening = || bench.asked("double", "session.open").len() == 3;
    waited("session being opened", opening).await;
    session.close().await;
    std::fs::remove_file(&held).unwrap();
    assert!(asks.await.unwrap().is_err());
    let ids = |method: &str| {
        let asked = bench.asked("double", method);
        let ids = asked.iter().map(|one| one["session_id"].clone());
        ids.collect::<Vec<_>>()
    };
    let opened = ids("session.open").split_off(2);
    let closed = ids("session.close").split_off(1);
    assert_eq!(opened.len(), 1);
    assert_eq!(opened, closed);
}

/// A harness that works in no environment takes a turn of an agent whose own was asked to run
/// somewhere, with the variables given for it there.
#[tokio::test]
async fn a_harness_that_works_nowhere_is_asked_to_run_nowhere() {
    let here = "double/m:high";
    let mut roots = HashMap::new();
    roots.insert(here, vec![take(here), take("called/n:low")]);
    let bench = Bench::new().walked(Book {
        roots,
        ..Book::default()
    });
    bench.installs("called", |said| said + "environment = false\n");
    let mut opening = bench.opening();
    let variables = BTreeMap::from([("KEY".to_owned(), Some("k".to_owned()))]);
    opening.placement.wire.harness = Some(PlacedHarness {
        kind: HarnessAt::Env,
        on: None,
        env_vars: Some(variables),
    });
    let agent = bench.agent(here).await;
    let session = agent.open(opening).await.unwrap();
    let turn = does(json!({"double": [failing("refused")], "called": [{"say": "there"}]}));
    assert_eq!(bench.turn(&session, &turn).await, text("there"));
    let at = |id: &str| bench.asked(id, "session.open")[0]["placement"]["harness"].clone();
    assert_eq!(
        at("double"),
        json!({"kind": "env", "env_vars": {"KEY": "k"}})
    );
    assert_eq!(
        at("called"),
        json!({"kind": "auto", "env_vars": {"KEY": "k"}})
    );
}

/// REQ-HRNDRV-017: a harness that forks nothing is asked for no fork, also where only the turns of
/// an agent whose own does went on to it, and whatever became of its process.
#[tokio::test]
async fn req_hrndrv_017_no_fork_is_asked_of_a_harness_that_makes_none() {
    let here = "double/m:high";
    let mut roots = HashMap::new();
    roots.insert(here, vec![take(here), take("plain/n:low")]);
    let bench = Bench::new().walked(Book {
        roots,
        ..Book::default()
    });
    bench.serving("plain", "[]");
    let agent = bench.agent(here).await;
    let session = agent.open(bench.opening()).await.unwrap();
    let there = |step| does(json!({"double": [failing("refused")], "plain": [step]}));
    let landed = bench.turn(&session, &there(json!({"say": "there"}))).await;
    assert_eq!(landed, text("there"));
    let forks = async || {
        let fork = Opening {
            fork_of: Some(session.clone()),
            ..bench.opening()
        };
        why(agent.open(fork).await.and_then(|_| text("forked")))
    };
    let refused = (
        "UnsupportedOperation".to_owned(),
        "plain cannot fork a session".to_owned(),
    );
    assert_eq!(forks().await, refused);
    let died = bench.turn(&session, &there(json!({"die": 1}))).await;
    assert_eq!(died.unwrap_err().kind, "HarnessDropped");
    assert_eq!(forks().await, refused);
    assert_eq!(bench.asked("plain", "session.open").len(), 1);
}

/// REQ-HRNDRV-017: a conversation is kept between two turns: once the one given up is answered.
#[tokio::test]
async fn a_conversation_is_kept_once_its_turn_is_answered() {
    let bench = Bench::new();
    let gate = bench.holds(HookKind::Notification, |_| Ok(Verdict::Notification {}));
    let session = bench.session().await;
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    let note = json!({"hook": "notification", "message": "still here"});
    let held = does(json!([{"say": "at it"}, {"hook": note}]));
    let given_up = bench.takes(&session, asks(&held), "text").await;
    gate.asked_of(1).await;
    given_up.abort();
    assert!(given_up.await.unwrap_err().is_cancelled());
    let into = bench.at("kept");
    let mut keeping = Box::pin(session.keep(Path::new(&into)));
    let early = tokio::time::timeout(Duration::from_millis(200), &mut keeping).await;
    assert!(early.is_err(), "{early:?}");
    gate.opens();
    assert_eq!(keeping.await.unwrap().harness, "double");
}

/// REQ-DAEMON-016: a driver that takes no notice of a machine that cannot fence is not asked for a
/// session there that its permission holds to anything.
#[tokio::test]
async fn req_daemon_016_nothing_is_run_where_nothing_would_hold_it() {
    let bench = Bench::new();
    let agent = bench.agent("double/m:high").await;
    let opening = |preset: Preset, unfenced: bool, anchored: bool| {
        let mut opening = bench.opening();
        opening.permission.preset = preset;
        let at = &mut opening.placement.wire;
        (at.driver, at.provider) = ("other".into(), "lab".into());
        at.unfenced = Some(unfenced);
        at.anchor = anchored.then(|| Anchor {
            target: "ssh://lab".into(),
            workspace: Some("/".into()),
            ..Anchor::default()
        });
        opening
    };
    let asked = || bench.asked("double", "session.open").len();
    for preset in [Preset::ReadOnly, Preset::WorkspaceWrite] {
        let before = asked();
        let refused = agent.open(opening(preset, true, true)).await.err().unwrap();
        assert_eq!(refused.kind, "HarnessSandboxed");
        let why = "other@lab: double cannot be held to its permission there: that runtime says its \
                   machines cannot fence";
        assert_eq!(refused.message, why);
        assert_eq!(asked(), before);
        // Held by the fence of that machine, or of this one.
        agent.open(opening(preset, false, true)).await.unwrap();
        agent.open(opening(preset, true, false)).await.unwrap();
    }
    let free = opening(Preset::DangerFullAccess, true, true);
    agent.open(free).await.unwrap();
    assert_eq!(asked(), 5);

    // Nor is one moved to where nothing holds it: it goes on where it was.
    let mut everywhere = opening(Preset::WorkspaceWrite, true, true);
    everywhere.placement.wire.workdir = "/".into();
    let mut within = everywhere.placement.clone();
    within.wire.workdir = "/work".into();
    let session = agent.open(everywhere).await.unwrap();
    let refused = session.relocate(within).await.unwrap_err();
    assert_eq!(refused.kind, "HarnessSandboxed");
    assert!(bench.asked("double", "session.move").is_empty());
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
}

/// The double under these ids, each of which says more, or other things, of itself.
fn says_of_itself(bench: &Bench, id: &str, profile: Value) {
    bench.installs(id, |said| said);
    let at = bench.package(id).join("profile.json");
    std::fs::write(at, profile.to_string()).unwrap();
}

/// Where the double keeps its own.
fn at_home() -> String {
    said(&std::env::home_dir().unwrap().join(".double"))
}

/// Works here, with variables set or unset for its harness.
fn given(bench: &Bench, variables: Value) -> Opening {
    let mut opening = bench.opening();
    opening.placement.wire.harness = Some(PlacedHarness {
        kind: HarnessAt::Auto,
        on: None,
        env_vars: serde_json::from_value(variables).unwrap(),
    });
    opening
}

/// REQ-DAEMON-028: one that is to rest has its turn, and whatever has it, ended at once; it can
/// still be kept, and gone on with.
#[tokio::test]
async fn a_conversation_that_rests_can_be_kept() {
    let bench = Bench::new();
    let session = bench.session().await;
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    let waits = does(json!([{"say": "half"}, {"wait": 1}]));
    let taken = bench.takes(&session, asks(&waits), "text").await;
    session.rests().await;
    let kind = ErrorKind::Cancelled.as_str().to_owned();
    let failed = why(taken.await.unwrap());
    assert_eq!(failed, (kind, "the turn was interrupted".into()));
    assert_eq!(bench.count("closed"), 0);
    let opened = || bench.asked("double", "session.open").len();
    assert_eq!(bench.asked("double", "session.close").len(), 1);
    assert_eq!(opened(), 1, "it is not begun anew");

    let kept = session.keep(Path::new(&bench.at("kept"))).await.unwrap();
    assert_eq!(Some(kept.id), session.id());
    assert_eq!(bench.turn(&session, "echo b").await, text("b"));
    assert_eq!(opened(), 2);
}

/// REQ-DAEMON-028: one that is being kept as it is to rest is kept to the end.
#[tokio::test]
async fn a_conversation_being_kept_rests_after() {
    let bench = Bench::new();
    let session = bench.session().await;
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    let waits = bench.package("double").join("keeping");
    std::fs::write(&waits, "").unwrap();
    let into = bench.at("kept");
    let keeping = tokio::spawn({
        let session = session.clone();
        async move { session.keep(Path::new(&into)).await }
    });
    waited("the session being kept", || {
        bench.asked("double", "session.keep").len() == 1
    })
    .await;
    let mut resting = Box::pin(session.rests());
    let early = tokio::time::timeout(Duration::from_millis(200), &mut resting).await;
    assert!(early.is_err(), "it is being kept");
    std::fs::remove_file(&waits).unwrap();
    resting.await;
    assert_eq!(keeping.await.unwrap().unwrap().harness, "double");
    assert_eq!(bench.asked("double", "session.close").len(), 1);
}

/// A conversation is written down, and told, where its CLI keeps it: with those of its run where
/// that can be had of the CLI and nobody has set otherwise, and in the CLI's own home if not. That
/// is where the variables it is started with put it (REQ-FLOW-006).
#[tokio::test]
async fn a_conversation_is_written_down_where_its_harness_keeps_it() {
    let mut bench = Bench::new();
    bench.means.accounts = Some(Arc::new(Moved));
    says_of_itself(&bench, "homely", json!({"sessions": []}));
    // One that forks nothing, whatever the manifest says of it.
    let single = json!({"sessions": [], "forks": false});
    says_of_itself(&bench, "single", single);
    let own = at_home();
    let own = own.as_str();
    let there = json!({"DOUBLE_HOME": "/put"});
    let settings = Places::under(bench.home.path()).settings_toml();
    std::fs::create_dir_all(settings.parent().unwrap()).unwrap();
    for (harness, unset, variables, home, forks) in [
        ("double", true, json!({}), None, true),
        ("double", true, there.clone(), None, true),
        ("homely", true, json!({}), Some(own), true),
        ("homely", true, there.clone(), Some("/put"), true),
        (
            "homely",
            true,
            json!({"HOME": "/put"}),
            Some("/put/.double"),
            true,
        ),
        ("homely@moved", true, json!({}), Some("/moved"), true),
        ("homely@moved", true, there, Some("/put"), true),
        (
            "homely@moved",
            true,
            json!({"DOUBLE_HOME": null}),
            Some(own),
            true,
        ),
        ("single", true, json!({}), Some(own), false),
        ("double", false, json!({}), Some(own), true),
        ("double@moved", false, json!({}), Some("/moved"), true),
    ] {
        std::fs::write(&settings, format!("sessions_in_epic = {unset}\n")).unwrap();
        let agent = bench.agent(&format!("{harness}/m:high")).await;
        let opening = given(&bench, variables.clone());
        let session = agent.open(opening).await.unwrap();
        let about = lock(&bench.heard.about).pop().unwrap();
        let with_run = bench.at("sessions/double");
        let case = format!("{harness} {variables}");
        assert_eq!(about.kept, home.unwrap_or(&with_run), "{case}");
        assert_eq!(about.sessions, Path::new(&bench.at("sessions")));
        assert_eq!((about.forks, session.forks()), (forks, forks), "{case}");
        assert_eq!(bench.turn(&session, "echo a").await, text("a"));
        let line = bench.record.sessions().pop().unwrap();
        assert_eq!(line.kept.as_deref(), home.map(Path::new), "{case}");
    }
}

/// One whose paths only a supervisor answers keeps its conversations in its own home on a machine
/// that lets none trace. The machine is asked once, and what holds for good is not asked again.
#[cfg(target_os = "linux")]
#[tokio::test]
async fn a_machine_that_traces_nothing_leaves_a_conversation_where_its_cli_has_it() {
    let own = at_home();
    let answers = [
        (Some(Does::ends(0, "")), None),
        (Some(Does::ends(1, "")), Some(own.as_str())),
        (Some(Does::Fails(libc::EPERM)), Some(own.as_str())),
        // No controller comes up.
        (None, Some(own.as_str())),
    ];
    for (does, home) in answers {
        let mut bench = Bench::new();
        // Its own answer is what it links there, which needs no supervisor; or what it is told.
        let linked = json!({"lodges": "skills"});
        says_of_itself(&bench, "linked", linked);
        says_of_itself(&bench, "told", json!({"told": true}));
        // And this one of neither: it needs a supervisor.
        says_of_itself(&bench, "double", json!({"told": false}));
        let is_there = does.is_some();
        let far = FakeController::new(move |_| does.clone().unwrap_or(Does::Echoes));
        if !is_there {
            let why = || Failure::refused(503, "no coganchor is built for this machine");
            (0..8).for_each(|_| far.fails("turns.start", why()));
        }
        bench.means.controller = Some(far.clone());
        for harness in ["linked", "told"] {
            let agent = bench.agent(&format!("{harness}/m:high")).await;
            agent.open(bench.opening()).await.unwrap();
            let about = lock(&bench.heard.about).pop().unwrap();
            assert_eq!(about.kept, bench.at(&format!("sessions/{harness}")));
        }
        assert_eq!(far.called("turns.start"), 0);
        for _ in 0..2 {
            let session = bench.session().await;
            let about = lock(&bench.heard.about).pop().unwrap();
            let with_run = bench.at("sessions/double");
            assert_eq!(about.kept, home.unwrap_or(&with_run));
            assert_eq!(bench.turn(&session, "echo a").await, text("a"));
            let line = bench.record.sessions().pop().unwrap();
            assert_eq!(line.kept.as_deref(), home.map(Path::new));
        }
        assert_eq!(far.called("turns.start"), 1);
        let (_, asked) = far
            .calls()
            .into_iter()
            .find(|one| one.0 == "turns.start")
            .unwrap();
        assert!(asked["cred"]["map"][0][0].is_string(), "{asked}");
    }
}

/// A copy of a conversation is asked for where that is kept, also in its CLI's own home: once its
/// session is closed, and once its process is gone and what it is had in moves elsewhere.
#[tokio::test]
async fn a_copy_is_made_of_a_conversation_where_its_harness_keeps_it() {
    let bench = Bench::new();
    let (own, dots) = (bench.at("own"), bench.home.path().join("dots"));
    says_of_itself(&bench, "homely", json!({"sessions": [], "home_dir": own}));
    // A home this user made a link of is where that leads. One in what the session works in, or
    // in what its run keeps, an agent may have made: it stays a link, for the driver to refuse.
    std::fs::create_dir_all(&dots).unwrap();
    let dots = dots.canonicalize().unwrap();
    symlink(&dots, bench.at("linked")).unwrap();
    let linked = json!({"sessions": [], "home_dir": bench.at("linked")});
    says_of_itself(&bench, "linked", linked);
    let worked = bench.at("work/home");
    symlink(&dots, &worked).unwrap();
    says_of_itself(
        &bench,
        "worked",
        json!({"sessions": [], "home_dir": worked}),
    );
    std::fs::create_dir_all(bench.at("sessions")).unwrap();
    symlink(&dots, bench.at("sessions/double")).unwrap();
    let double = bench.at("sessions/double");
    for (harness, home, had_away) in [
        ("homely", own.clone(), own),
        ("linked", said(&dots), said(&dots)),
        ("worked", worked, said(&dots)),
        ("double", double.clone(), double),
    ] {
        let agent = bench.agent(&format!("{harness}/m:high")).await;
        let had = agent.open(bench.opening()).await.unwrap();
        assert_eq!(bench.turn(&had, "echo a").await, text("a"));
        had.close().await;
        let fork = Opening {
            fork_of: Some(had.clone()),
            ..bench.opening()
        };
        had.copies("beside").open(fork).await.unwrap();
        let last = bench.asked(harness, "session.open").pop().unwrap();
        assert_eq!(last["carry_on"]["at"], json!(home), "{harness}");
        assert_eq!(last["carry_on"]["id"], json!(had.id().unwrap()));

        let away = bench.home.path().join("away");
        std::fs::create_dir_all(&away).unwrap();
        let mut opening = bench.opening();
        opening.placement = placed(&said(&away));
        let moves = agent.open(opening).await.unwrap();
        assert_eq!(bench.turn(&moves, "echo a").await, text("a"));
        let was = moves.id().unwrap();
        assert!(bench.turn(&moves, "die").await.is_err());
        std::fs::remove_dir(&away).unwrap();
        assert_eq!(moves.relocate(bench.opening().placement).await, Ok(true));
        assert_eq!(bench.turn(&moves, "echo b").await, text("b"));
        let all = bench.asked(harness, "session.open");
        let copies = all.iter().filter(|one| one["carry_on"]["id"] == json!(was));
        let copies: Vec<_> = copies.filter(|one| one.get("regain").is_none()).collect();
        assert_eq!(copies.len(), 1, "{harness}");
        assert_eq!(copies[0]["carry_on"]["at"], json!(had_away), "{harness}");
    }
}

/// Accounts whose CLI has its home somewhere else.
struct Moved;

impl Accounts for Moved {
    fn find(&self, harness: &str, name: &str) -> Result<Option<Account>, Failure> {
        let said = json!({"name": name, "cli": harness, "env": {"DOUBLE_HOME": "/moved"}});
        Ok((!name.is_empty()).then(|| serde_json::from_value(said).unwrap()))
    }
}

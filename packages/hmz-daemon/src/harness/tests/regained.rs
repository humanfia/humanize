//! Conversations gone on with in their place, once the process of their driver is lost.

use super::*;
use crate::seam::env::Placement;

/// A directory of another machine, whose harness runs where its driver sees fit.
fn afar(workdir: &str) -> Placement {
    let mut placed = placed(workdir);
    placed.wire.driver = "ssh".into();
    placed.wire.provider = "box".into();
    placed.wire.anchor = Some(Anchor {
        target: "ssh://box".into(),
        workspace: Some(workdir.into()),
        ..Anchor::default()
    });
    placed
}

/// An agent of the double, which makes no copy of what was had on another machine, and a session
/// of it there that has had a turn.
async fn had_afar(bench: &Bench) -> (Arc<dyn AgentDriver>, Arc<dyn AgentSession>) {
    std::fs::write(bench.package("double").join("afar"), "").unwrap();
    let agent = bench.agent("double/m").await;
    let opening = Opening {
        placement: afar("/work"),
        ..bench.opening()
    };
    let session = agent.open(opening).await.unwrap();
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    (agent, session)
}

/// Kills the process of the double between two turns.
async fn kills(bench: &Bench) {
    let pid = std::fs::read_to_string(bench.package("double").join("pid")).unwrap();
    let pid: i32 = pid.parse().unwrap();
    // SAFETY: a plain system call, of a process of this test.
    assert_eq!(unsafe { libc::kill(pid, libc::SIGKILL) }, 0);
    let process = Path::new("/proc").join(pid.to_string());
    waited("end of the driver", || !process.exists()).await;
}

/// How each session was asked to be opened: where, the conversation it goes on with, and whether in
/// its place.
fn opened(bench: &Bench, id: &str) -> Vec<(String, Option<String>, bool)> {
    let asked = bench.asked(id, "session.open").into_iter();
    let asked = asked.map(|one| {
        (
            one["placement"]["workdir"].as_str().unwrap().to_owned(),
            one["carry_on"]["id"].as_str().map(str::to_owned),
            one.get("regain") == Some(&json!(true)),
        )
    });
    asked.collect()
}

/// REQ-HRNDRV-027, REQ-HRNDRV-028: a turn goes on with the conversation its session had, by its own
/// name and whether or not its harness makes copies.
#[tokio::test]
async fn req_hrndrv_028_a_conversation_goes_on_in_its_place() {
    let bench = Bench::new();
    bench.serving("plain", "[]");
    let work = bench.at("work");
    for id in ["double", "plain"] {
        let agent = bench.agent(&format!("{id}/m")).await;
        let session = agent.open(bench.opening()).await.unwrap();
        assert_eq!(bench.turn(&session, "echo a").await, text("a"));
        let had = session.id();
        let written = bench.record.sessions().len();
        for prompt in ["b", "c"] {
            let died = bench.turn(&session, "die").await.unwrap_err();
            assert_eq!((&*died.kind, died.lost), ("HarnessDropped", None));
            let landed = bench.turn(&session, &format!("echo {prompt}")).await;
            assert_eq!(landed, text(prompt));
            assert_eq!(session.id(), had);
        }
        let again = (work.clone(), had, true);
        let all = [(work.clone(), None, false), again.clone(), again];
        assert_eq!(opened(&bench, id), all);
        // It is written down once, as the one it is.
        assert_eq!(bench.record.sessions().len(), written);
    }
}

/// REQ-HRNDRV-027: a turn that is tried again is, in the conversation it had named.
#[tokio::test]
async fn req_hrndrv_027_the_next_attempt_goes_on_in_the_conversation_there_is() {
    let here = "plain/m:high";
    let mut roots = HashMap::new();
    roots.insert(here, vec![take(here), take(here)]);
    let bench = Bench::new().walked(Book {
        roots,
        ..Book::default()
    });
    bench.serving("plain", "[]");
    let agent = bench.agent(here).await;
    let session = agent.open(bench.opening()).await.unwrap();
    let steps = json!([[{"die": 1}], [{"say": "landed"}]]);
    let landed = bench.turn(&session, &format!("do {steps}")).await;
    assert_eq!(landed, text("landed"));
    let work = bench.at("work");
    let all = [(work.clone(), None, false), (work, session.id(), true)];
    assert_eq!(opened(&bench, "plain"), all);
}

/// REQ-HRNDRV-017: what was kept is carried on in a copy, and again where the process that was to
/// make it is lost first.
#[tokio::test]
async fn req_hrndrv_017_one_that_was_kept_is_no_session_s_own() {
    let bench = Bench::new();
    let agent = bench.agent("double/m").await;
    let kept = hmz_wire::harness::Kept {
        harness: "double".into(),
        id: "kept".into(),
        at: "/kept/double".into(),
    };
    let opening = Opening {
        carry_on: Some(kept),
        ..bench.opening()
    };
    let session = agent.open(opening).await.unwrap();
    kills(&bench).await;
    let landed = async {
        loop {
            match bench.turn(&session, "echo a").await {
                Err(why) if why.kind == "HarnessDropped" => {}
                landed => return landed,
            }
        }
    };
    assert_eq!(landed.await, text("a"));
    let copied = (bench.at("work"), Some("kept".to_owned()), false);
    assert_eq!(opened(&bench, "double"), [copied.clone(), copied]);
    assert_ne!(session.id(), Some("kept".into()));
}

/// REQ-HRNDRV-028: one whose harness ran on another machine goes on there. What takes a copy of it
/// is refused as long as no turn of it has landed since, and leaves it as it is.
#[tokio::test]
async fn req_hrndrv_028_a_conversation_goes_on_on_another_machine() {
    let bench = Bench::new();
    let (agent, session) = had_afar(&bench).await;
    let had = session.id();
    let forks = || Opening {
        fork_of: Some(session.clone()),
        placement: afar("/work"),
        ..bench.opening()
    };
    assert!(bench.turn(&session, "die").await.is_err());
    let refused = agent.open(forks()).await.err().unwrap();
    assert_eq!(refused.kind, "UnsupportedOperation");
    let refused = session.relocate(afar("/beside")).await.unwrap_err();
    assert_eq!(
        (&*refused.kind, refused.lost),
        ("UnsupportedOperation", None)
    );
    assert_eq!(bench.turn(&session, "echo b").await, text("b"));
    assert_eq!(session.id(), had);
    let last = opened(&bench, "double").pop().unwrap();
    assert_eq!(last, ("/work".to_owned(), had, true));
    assert!(agent.open(forks()).await.is_ok());
    assert_eq!(session.relocate(afar("/beside")).await, Ok(true));
}

/// REQ-HRNDRV-028: where only the CLI can say that its conversation is not there any more, the turn
/// that asks it finds it lost; a turn that fails so in one there is loses nothing.
#[tokio::test]
async fn req_hrndrv_028_a_conversation_its_cli_does_not_have_is_lost() {
    let bench = Bench::new();
    let (_agent, session) = had_afar(&bench).await;
    let odd = "fail SessionError It is odd.";
    assert_eq!(bench.turn(&session, odd).await.unwrap_err().lost, None);
    assert!(bench.turn(&session, "die").await.is_err());
    assert_eq!(bench.turn(&session, odd).await.unwrap_err().lost, None);
    assert!(bench.turn(&session, "die").await.is_err());
    std::fs::write(bench.package("double").join("adrift"), "").unwrap();
    for _ in 0..2 {
        let refused = bench.turn(&session, "echo b").await.unwrap_err();
        assert_eq!(refused.kind, "SessionError");
        let lost = refused.lost.unwrap();
        assert_eq!(
            (&*lost.why, lost.asked),
            ("There is no such conversation.", true)
        );
    }
}

/// REQ-DAEMON-043: found lost at another route than the one its session is had at now, it is begun
/// anew there.
#[tokio::test]
async fn req_daemon_043_one_its_cli_does_not_have_is_begun_anew_at_another_route() {
    let (here, there) = ("double/m:high", "other/n:low");
    let mut roots = HashMap::new();
    roots.insert(here, vec![take(here), take(there)]);
    let bench = Bench::new().walked(Book {
        roots,
        ..Book::default()
    });
    bench.installs("other", |said| said);
    let session = bench.session().await;
    let away = |step| does(json!({"double": [failing("throttled")], "other": [step]}));
    let landed = bench.turn(&session, &away(json!({"say": "there"}))).await;
    assert_eq!(landed, text("there"));
    assert_eq!(bench.turn(&session, "echo back").await, text("back"));
    assert!(
        bench
            .turn(&session, &away(json!({"die": 1})))
            .await
            .is_err()
    );
    std::fs::write(bench.package("other").join("adrift"), "").unwrap();
    let again = away(json!({"say": "again"}));
    assert_eq!(bench.turn(&session, &again).await.unwrap_err().lost, None);
    assert_eq!(bench.turn(&session, &again).await, text("again"));
    let notices = bench.said("notice").into_iter();
    let anew = notices.filter(|one| one.contains("(There is no such conversation.)"));
    assert_eq!(anew.count(), 1);
}

/// REQ-HRNDRV-017, REQ-HRNDRV-028: a session that was opened again has had no turn to be forked,
/// and no other may have a conversation it has open: it is closed for the copy, and opened again.
#[tokio::test]
async fn req_hrndrv_017_a_regained_conversation_is_open_in_one_session() {
    let bench = Bench::new();
    let agent = bench.agent("double/m").await;
    let session = agent.open(bench.opening()).await.unwrap();
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    assert!(bench.turn(&session, "die").await.is_err());
    assert_eq!(session.natives().await.len(), 1);
    let forks = Opening {
        fork_of: Some(session.clone()),
        ..bench.opening()
    };
    let fork = agent.open(forks).await.unwrap();
    assert_eq!(bench.turn(&fork, "echo b").await, text("b"));
    assert_eq!(bench.turn(&session, "echo c").await, text("c"));
    let (work, had) = (bench.at("work"), session.id());
    let copies = |regain| (work.clone(), had.clone(), regain);
    let all = [
        (work.clone(), None, false),
        copies(true),
        copies(false),
        copies(true),
    ];
    assert_eq!(opened(&bench, "double"), all);
    let asked = bench.asked("double", "session.open");
    let closed = bench.asked("double", "session.close");
    assert_eq!(closed[0]["session_id"], asked[1]["session_id"]);
    assert_ne!(fork.id(), had);
}

/// REQ-HRNDRV-025, REQ-HRNDRV-017: a conversation whose process is lost goes somewhere else in a
/// copy, or is refused that and goes on where it was.
#[tokio::test]
async fn req_hrndrv_025_a_lost_conversation_moves_in_a_copy() {
    let bench = Bench::new();
    bench.serving("plain", "[]");
    let work = bench.at("work");
    for id in ["double", "plain"] {
        let agent = bench.agent(&format!("{id}/m")).await;
        let session = agent.open(bench.opening()).await.unwrap();
        assert_eq!(bench.turn(&session, "echo a").await, text("a"));
        let had = session.id();
        assert!(bench.turn(&session, "die").await.is_err());
        let moved = session.relocate(placed("/beside")).await;
        assert_eq!(bench.turn(&session, "echo b").await, text("b"));
        let last = opened(&bench, id).pop().unwrap();
        if id == "plain" {
            assert_eq!(moved.unwrap_err().kind, "UnsupportedOperation");
            assert_eq!(session.id(), had);
            assert_eq!(last, (work.clone(), had, true));
            continue;
        }
        assert_eq!(moved, Ok(true));
        assert_eq!(last, ("/beside".to_owned(), had.clone(), false));
        let line = bench.record.sessions().pop().unwrap();
        assert_eq!((Some(line.ident), Some(line.parent)), (session.id(), had));
        assert!(bench.asked(id, "session.move").is_empty());
    }
}

/// REQ-HRNDRV-029: a client is told the kinds of token a CLI reports as its driver says them, and
/// none where it says nothing of them.
#[tokio::test]
async fn req_hrndrv_029_what_a_cli_counts_is_told_as_its_driver_says_it() {
    let bench = Bench::new();
    bench.installs("plain", |said| said);
    let counts = json!(["input", "output"]);
    std::fs::write(
        bench.package("plain").join("counts.json"),
        counts.to_string(),
    )
    .unwrap();
    for id in ["double", "plain"] {
        let agent = bench.agent(&format!("{id}/m")).await;
        agent.open(bench.opening()).await.unwrap();
    }
    let counted = lock(&bench.heard.counts).clone();
    assert_eq!(
        counted,
        [vec![], vec!["input".to_owned(), "output".to_owned()]]
    );
}

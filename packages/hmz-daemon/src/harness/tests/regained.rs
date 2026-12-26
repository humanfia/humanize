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

/// REQ-HRNDRV-017, REQ-HRNDRV-028: a fork of a conversation lost on another machine is cut from it
/// there, once it is open again.
#[tokio::test]
async fn req_hrndrv_017_a_fork_of_one_lost_afar_is_cut_where_it_is() {
    let bench = Bench::new();
    let (agent, session) = had_afar(&bench).await;
    assert!(bench.turn(&session, "die").await.is_err());
    let forks = Opening {
        fork_of: Some(session.clone()),
        placement: afar("/work"),
        ..bench.opening()
    };
    let fork = agent.open(forks).await.unwrap();
    assert_eq!(bench.turn(&fork, "echo b").await, text("b"));
    let at = |id, regain| ("/work".to_owned(), id, regain);
    let all = [at(None, false), at(session.id(), true), at(None, false)];
    assert_eq!(opened(&bench, "double"), all);
    let asked = bench.asked("double", "session.open");
    assert_eq!(asked[2]["fork_of"], asked[1]["session_id"]);
    assert_eq!(bench.turn(&session, "echo c").await, text("c"));
    assert_eq!(bench.asked("double", "session.open").len(), 3);
}

/// REQ-HRNDRV-025, REQ-HRNDRV-028: a conversation that moved is still where it was until it has had
/// a turn at the new place. On another machine it is gone on with there and moved again; here it is
/// copied to the new place, for where it was may be gone.
#[tokio::test]
async fn req_hrndrv_025_a_conversation_lost_as_it_moved_is_moved_again() {
    let again = |bench: Bench, session: Arc<dyn AgentSession>| async move {
        kills(&bench).await;
        let was = session.id();
        loop {
            match bench.turn(&session, "echo b").await {
                Err(why) if why.kind == "HarnessDropped" => {}
                landed => break assert_eq!(landed, text("b")),
            }
        }
        (bench, session, was)
    };

    let bench = Bench::new();
    let (_agent, session) = had_afar(&bench).await;
    let had = session.id();
    assert_eq!(session.relocate(afar("/beside")).await, Ok(true));
    let (bench, session, was) = again(bench, session).await;
    assert_eq!(was, None);
    let last = opened(&bench, "double").pop().unwrap();
    assert_eq!(last, ("/work".to_owned(), had.clone(), true));
    let moved = bench.asked("double", "session.move");
    assert_eq!(moved.len(), 2);
    assert_eq!(moved[1]["placement"], moved[0]["placement"]);
    assert_eq!(moved[1]["placement"]["workdir"], "/beside");
    let line = bench.record.sessions().pop().unwrap();
    assert_eq!((Some(line.ident), Some(line.parent)), (session.id(), had));
    // Had there, it is regained there.
    assert!(bench.turn(&session, "die").await.is_err());
    assert_eq!(bench.turn(&session, "echo c").await, text("c"));
    let last = opened(&bench, "double").pop().unwrap();
    assert_eq!(last, ("/beside".to_owned(), session.id(), true));

    let bench = Bench::new();
    let session = bench.session().await;
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    let had = session.id();
    assert_eq!(session.relocate(placed("/beside")).await, Ok(true));
    let (bench, _session, _) = again(bench, session).await;
    let last = opened(&bench, "double").pop().unwrap();
    assert_eq!(last, ("/beside".to_owned(), had, false));
    assert_eq!(bench.asked("double", "session.move").len(), 1);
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

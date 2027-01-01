//! Conversations gone on with in their place, once the process of their driver is lost.

use nix::sys::signal::{Signal, kill};
use nix::unistd::Pid;

use super::placed::{has, lacks};
use super::*;
use crate::coganchor::fake::{Asks, Does, FakeController};
use crate::seam::env::Placement;

/// What a machine answers, by what it is asked.
type Script = fn(&Asks) -> Does;

/// A directory of another machine, whose harness runs where its driver sees fit. Whatever the
/// directory, it is one environment there.
pub(super) fn afar(workdir: &str) -> Placement {
    let mut placed = placed(workdir);
    placed.spot.driver = "ssh".into();
    placed.spot.provider = "box".into();
    placed.spot.anchor = Some(Anchor {
        target: "ssh://box".into(),
        workspace: Some("/work".into()),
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
pub(super) async fn kills(bench: &Bench) {
    let pid = std::fs::read_to_string(bench.package("double").join("pid")).unwrap();
    let pid = Pid::from_raw(pid.parse().unwrap());
    kill(pid, Signal::SIGKILL).unwrap();
    waited("end of the driver", || kill(pid, None).is_err()).await;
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

/// A turn goes on with the conversation its session had, by its own
/// name and whether or not its harness makes copies.
#[tokio::test]
async fn a_conversation_goes_on_in_its_place() {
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

/// A turn that is tried again is, in the conversation it had named.
#[tokio::test]
async fn the_next_attempt_goes_on_in_the_conversation_there_is() {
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

/// What was kept is carried on in a copy, and again where the process that was to
/// make it is lost first.
#[tokio::test]
async fn one_that_was_kept_is_no_session_s_own() {
    let bench = Bench::new();
    let agent = bench.agent("double/m").await;
    let first = agent.open(bench.opening()).await.unwrap();
    assert_eq!(bench.turn(&first, "echo a").await, text("a"));
    let kept = first.keep(Path::new(&bench.at("kept"))).await.unwrap();
    let named = Some(kept.id.clone());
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
    let copied = (bench.at("work"), named.clone(), false);
    assert_eq!(opened(&bench, "double")[1..], [copied.clone(), copied]);
    assert_ne!(session.id(), named);
}

/// One whose harness ran on another machine goes on there, and is forked and moved
/// there before it has taken a turn.
#[tokio::test]
async fn a_conversation_goes_on_on_another_machine() {
    let bench = Bench::new();
    let (agent, session) = had_afar(&bench).await;
    let had = session.id();
    let begun = ("/work".to_owned(), None, false);
    let again = ("/work".to_owned(), had.clone(), true);
    assert!(bench.turn(&session, "die").await.is_err());
    let forks = Opening {
        fork_of: Some(session.clone()),
        placement: afar("/work"),
        ..bench.opening()
    };
    let fork = agent.open(forks).await.unwrap();
    assert_eq!(bench.turn(&fork, "echo b").await, text("b"));
    assert_eq!(bench.turn(&session, "echo c").await, text("c"));
    assert_eq!(session.id(), had);
    assert_ne!(fork.id(), had);
    let all = [begun.clone(), again.clone(), begun.clone()];
    assert_eq!(opened(&bench, "double"), all);
    let asked = bench.asked("double", "session.open");
    assert_eq!(asked[2]["fork_of"], asked[1]["session_id"]);

    assert!(bench.turn(&session, "die").await.is_err());
    assert_eq!(session.relocate(afar("/beside")).await, Ok(true));
    assert_eq!(bench.turn(&session, "echo d").await, text("d"));
    let all = [begun.clone(), again.clone(), begun, again];
    assert_eq!(opened(&bench, "double"), all);
    let line = bench.record.sessions().pop().unwrap();
    assert_eq!((Some(line.ident), Some(line.parent)), (session.id(), had));
}

/// Where the harness was put first, there it is put again, whatever
/// is found here: what one logs on another machine is copied to the run, and may be behind.
#[tokio::test]
async fn a_harness_goes_on_where_it_ran() {
    let here = json!({"driver": "local", "provider": "", "workdir": "/"});
    let variables = json!({"KEY": "k"});
    let machines: [(Script, _, _); 2] = [
        (has, "env", json!({"kind": "env"})),
        (lacks, "local", json!({"kind": "env", "on": here})),
    ];
    for (script, ran, asked) in machines {
        let bench = Bench::new().reaching(&FakeController::new(script));
        std::fs::write(bench.package("double").join("afar"), "").unwrap();
        let mut given = asked.clone();
        given["env_vars"] = variables.clone();
        let mut at = afar("/work");
        at.spot.harness = Some(Runtime {
            kind: HarnessAt::Auto,
            on: None,
            env_vars: serde_json::from_value(variables.clone()).unwrap(),
        });
        let first = json!({"kind": "auto", "env_vars": variables});
        let agent = bench.agent("double/m").await;
        let opening = Opening {
            placement: at.clone(),
            ..bench.opening()
        };
        let session = agent.open(opening).await.unwrap();
        assert_eq!(bench.turn(&session, "echo a").await, text("a"));
        let had = session.id();
        let mut copies = std::fs::read_dir(bench.at("sessions/double")).unwrap();
        assert!(copies.next().is_some());
        // Told once, it holds however often the process is lost.
        for prompt in ["b", "c"] {
            assert!(bench.turn(&session, "die").await.is_err());
            let landed = bench.turn(&session, &format!("echo {prompt}")).await;
            assert_eq!(landed, text(prompt));
            assert_eq!(session.id(), had);
        }
        let harnesses = || {
            let asked = bench.asked("double", "session.open").into_iter();
            asked.map(|mut one| one["placement"]["harness"].take())
        };
        let all = [first, given.clone(), given.clone()];
        assert_eq!(harnesses().collect::<Vec<_>>(), all, "{ran}");
        assert_eq!(bench.record.sessions().pop().unwrap().harness, ran);
        // And where it moves on that machine, in a copy with a name of its own.
        at.spot.workdir = "/beside".into();
        assert_eq!(session.relocate(at).await, Ok(true));
        assert_eq!(bench.turn(&session, "echo d").await, text("d"));
        assert_ne!(session.id(), had);
        assert_eq!(bench.record.sessions().pop().unwrap().harness, ran);
        assert!(bench.turn(&session, "die").await.is_err());
        assert_eq!(bench.turn(&session, "echo e").await, text("e"));
        assert_eq!(harnesses().next_back().unwrap(), given, "{ran}");
    }
}

/// A hook that is hung, and asked nothing.
fn unasked(moment: Moment) -> Result<Verdict, Failure> {
    panic!("asked of: {moment:?}")
}

/// A harness that runs on another machine is refused a hook that gates its tools,
/// which says nothing of the conversation it had: that is kept, and gone on with once it can be.
#[tokio::test]
async fn a_conversation_is_not_lost_to_a_hook_hung_since() {
    for kind in [HookKind::PreToolUse, HookKind::PermissionRequest] {
        let bench = Bench::new().reaching(&FakeController::new(has));
        bench.serving("double", r#"["permission-request-hook"]"#);
        let (_agent, session) = had_afar(&bench).await;
        let had = session.id();
        bench.hangs(kind, unasked);
        kills(&bench).await;
        for _ in 0..2 {
            let refused = bench.turn(&session, "echo b").await.unwrap_err();
            assert_eq!(
                (&*refused.kind, refused.lost),
                ("UnsupportedOperation", None)
            );
            assert_eq!(session.id(), had);
        }
        bench.hooks.set(kind, None);
        assert_eq!(bench.turn(&session, "echo b").await, text("b"));
        assert_eq!(session.id(), had);
        // Its driver is asked nothing of it until then.
        let again = ("/work".to_owned(), had, true);
        assert_eq!(opened(&bench, "double")[1..], [again]);
    }
}

/// Nor is one had at a route the turns have come back from, which is
/// begun anew only where its conversation is not there any more.
#[tokio::test]
async fn nor_is_one_at_another_route() {
    let steps = vec![take("double/m:high"), take("other/n:low")];
    let bench = Bench::new().walked(Book {
        roots: HashMap::from([("double/m:high", steps)]),
        ..Book::default()
    });
    let bench = bench.reaching(&FakeController::new(has));
    bench.installs("other", |said| said);
    let opening = Opening {
        placement: afar("/work"),
        ..bench.opening()
    };
    let session = bench.agent("double/m:high").await.open(opening).await;
    let session = session.unwrap();
    let away = |there| does(json!({"double": [failing("throttled")], "other": [there]}));
    let there = away(json!({"say": "there"}));
    assert_eq!(bench.turn(&session, &there).await, text("there"));
    let had = session.id();
    assert_eq!(bench.turn(&session, "echo back").await, text("back"));
    assert!(
        bench
            .turn(&session, &away(json!({"die": 1})))
            .await
            .is_err()
    );
    bench.hangs(HookKind::PreToolUse, unasked);
    let refused = bench.turn(&session, &there).await.unwrap_err();
    assert_eq!(refused.lost, None);
    bench.hooks.set(HookKind::PreToolUse, None);
    assert_eq!(bench.turn(&session, &there).await, text("there"));
    assert_eq!(session.id(), had);
    let again = ("/work".to_owned(), had, true);
    assert_eq!(opened(&bench, "other")[1..], [again]);
    let anew = |one: &String| one.contains("beginning anew");
    assert!(!bench.said("notice").iter().any(anew));
}

/// Where the one so far is had at another route than the agent's own,
/// a turn refused there fails, and no other route answers it with nothing of what was said; but
/// goes on at the next once an attempt of it failed.
#[tokio::test]
async fn a_turn_is_refused_where_its_conversation_is() {
    let steps = vec![take("other/n:low"), take("double/m:high")];
    let bench = Bench::new().walked(Book {
        roots: HashMap::from([("double/m:high", steps)]),
        ..Book::default()
    });
    let bench = bench.reaching(&FakeController::new(has));
    bench.installs("other", |said| said);
    let opening = Opening {
        placement: afar("/work"),
        ..bench.opening()
    };
    let session = bench.agent("double/m:high").await.open(opening).await;
    let session = session.unwrap();
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    let had = session.id();
    lost::kills(&bench, "other").await;
    bench.hangs(HookKind::PreToolUse, unasked);
    for _ in 0..2 {
        let refused = bench.turn(&session, "echo b").await.unwrap_err();
        assert_eq!(
            (&*refused.kind, refused.lost),
            ("UnsupportedOperation", None)
        );
        assert_eq!(session.id(), had);
    }
    assert_eq!(bench.prompts("double"), Vec::<String>::new());

    bench.hooks.set(HookKind::PreToolUse, None);
    assert_eq!(bench.turn(&session, "echo b").await, text("b"));
    assert_eq!(session.id(), had);
    let again = ("/work".to_owned(), had, true);
    assert_eq!(opened(&bench, "other")[1..], [again]);
    let away = json!({"other": [failing("throttled")], "double": [{"say": "on"}]});
    assert_eq!(bench.turn(&session, &does(away)).await, text("on"));
}

/// A conversation that is open again has a session that can be
/// forked, and no other is given it.
#[tokio::test]
async fn a_regained_conversation_is_open_in_one_session() {
    let bench = Bench::new();
    let agent = bench.agent("double/m").await;
    let session = agent.open(bench.opening()).await.unwrap();
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    assert!(bench.turn(&session, "die").await.is_err());
    assert_eq!(session.natives().await.unwrap().len(), 1);
    let forks = Opening {
        fork_of: Some(session.clone()),
        ..bench.opening()
    };
    let fork = agent.open(forks).await.unwrap();
    assert_eq!(bench.turn(&fork, "echo b").await, text("b"));
    assert_eq!(bench.turn(&session, "echo c").await, text("c"));
    let (work, had) = (bench.at("work"), session.id());
    let begun = (work.clone(), None, false);
    let all = [begun.clone(), (work, had.clone(), true), begun];
    assert_eq!(opened(&bench, "double"), all);
    let asked = bench.asked("double", "session.open");
    assert_eq!(asked[2]["fork_of"], asked[1]["session_id"]);
    assert!(bench.asked("double", "session.close").is_empty());
    assert_ne!(fork.id(), had);
}

/// It is forked as well while the turn after the loss is under way,
/// which its CLI names nothing in before it lands.
#[tokio::test]
async fn a_regained_conversation_is_forked_in_its_first_turn() {
    let bench = Bench::new();
    let (agent, session) = had_afar(&bench).await;
    kills(&bench).await;
    let waits = asks(&does(json!([{"say": "at it"}, {"wait": 1}])));
    let taken = bench.takes(&session, waits, "text").await;
    let forks = Opening {
        fork_of: Some(session.clone()),
        placement: afar("/work"),
        ..bench.opening()
    };
    let fork = agent.open(forks).await.unwrap();
    assert_eq!(bench.turn(&fork, "echo b").await, text("b"));
    session.steer("a word", true).await.unwrap();
    assert!(taken.await.unwrap().is_ok());
    let asked = bench.asked("double", "session.open");
    assert_eq!(asked.len(), 3);
    assert_eq!(asked[2]["fork_of"], asked[1]["session_id"]);
}

/// A placement that differs only in the variables its harness is given is no other
/// place: the conversation is the one it was, whether or not its harness makes copies.
#[tokio::test]
async fn a_lost_conversation_in_its_place_is_not_moved() {
    let bench = Bench::new();
    bench.serving("plain", "[]");
    let work = bench.at("work");
    for id in ["double", "plain"] {
        let agent = bench.agent(&format!("{id}/m")).await;
        let session = agent.open(bench.opening()).await.unwrap();
        assert_eq!(bench.turn(&session, "echo a").await, text("a"));
        let had = session.id();
        assert!(bench.turn(&session, "die").await.is_err());
        let mut with = bench.opening().placement;
        with.spot.harness = Some(Runtime {
            kind: HarnessAt::Auto,
            on: None,
            env_vars: Some(BTreeMap::from([("KEY".to_owned(), Some("k".to_owned()))])),
        });
        assert_eq!(session.relocate(with).await, Ok(false));
        assert_eq!(bench.turn(&session, "echo b").await, text("b"));
        assert_eq!(session.id(), had);
        let all = [(work.clone(), None, false), (work.clone(), had, true)];
        assert_eq!(opened(&bench, id), all);
        let moved = bench.asked(id, "session.move").pop().unwrap();
        assert_eq!(
            moved["placement"]["harness"]["env_vars"],
            json!({"KEY": "k"})
        );
    }
}

/// A fork of a fork whose process is lost is cut from what each is of.
#[tokio::test]
async fn a_fork_is_cut_from_a_fork_that_is_gone_on_with() {
    let bench = Bench::new();
    let (agent, session) = had_afar(&bench).await;
    let forks = |of: &Arc<dyn AgentSession>| Opening {
        fork_of: Some(of.clone()),
        placement: afar("/work"),
        ..bench.opening()
    };
    let fork = agent.open(forks(&session)).await.unwrap();
    assert_eq!(bench.turn(&fork, "echo b").await, text("b"));
    kills(&bench).await;
    let last = agent.open(forks(&fork)).await.unwrap();
    assert_eq!(bench.turn(&last, "echo c").await, text("c"));
    let asked = bench.asked("double", "session.open").split_off(2);
    assert_eq!(asked.len(), 2);
    assert_eq!(
        asked[0]["carry_on"]["id"].as_str().map(str::to_owned),
        fork.id()
    );
    assert_eq!(asked[1]["fork_of"], asked[0]["session_id"]);
}

/// Where the harness of an agent ran is written down with its conversation, as it
/// was found to be where that was left to this.
#[tokio::test]
async fn where_a_harness_ran_is_written_down() {
    let puts = |kind, on: Option<Placement>| {
        let mut placed = afar("/work");
        placed.spot.harness = Some(Runtime {
            kind,
            on: on.map(|one| Box::new(one.spot)),
            env_vars: None,
        });
        placed
    };
    let asked = |kind| puts(kind, None);
    let on = |driver: &str, provider: &str| {
        let mut other = afar("/work");
        let target = format!("{driver}://{provider}");
        other.spot.anchor.as_mut().unwrap().target = target;
        (other.spot.driver, other.spot.provider) = (driver.to_owned(), provider.to_owned());
        Some(other)
    };
    let here = || Some(Bench::new().opening().placement);
    let cases: [(Script, _, _); 9] = [
        (has, afar("/work"), "env"),
        (lacks, afar("/work"), "local"),
        (lacks, asked(HarnessAt::Auto), "local"),
        (has, asked(HarnessAt::Env), "env"),
        // Put on a machine: that of its work, this one, or another, which is named.
        (has, puts(HarnessAt::Env, Some(afar("/work"))), "env"),
        (has, puts(HarnessAt::Env, here()), "local"),
        (
            has,
            puts(HarnessAt::Env, on("docker", "u12-gpu")),
            "docker@u12-gpu",
        ),
        (has, puts(HarnessAt::Env, on("docker", "")), "docker"),
        (has, placed(std::env::temp_dir().to_str().unwrap()), ""),
    ];
    for (script, placed, ran) in cases {
        let bench = Bench::new().reaching(&FakeController::new(script));
        let agent = bench.agent("double/m").await;
        // No fence can hold a harness that is on another machine than its work.
        let permission = json!({"preset": "danger-full-access", "network": true});
        let opening = Opening {
            placement: placed,
            permission: serde_json::from_value(permission).unwrap(),
            ..bench.opening()
        };
        let session = agent.open(opening).await.unwrap();
        assert_eq!(bench.turn(&session, "echo a").await, text("a"));
        assert_eq!(bench.record.sessions().pop().unwrap().harness, ran);
    }
}

/// A conversation whose process is lost goes somewhere else in a
/// copy, or is refused that and goes on where it was.
#[tokio::test]
async fn a_lost_conversation_moves_in_a_copy() {
    let bench = Bench::new();
    bench.serving("plain", "[]");
    let work = bench.at("work");
    for id in ["double", "plain"] {
        let agent = bench.agent(&format!("{id}/m")).await;
        let session = agent.open(bench.opening()).await.unwrap();
        assert_eq!(bench.turn(&session, "echo a").await, text("a"));
        let had = session.id();
        assert!(bench.turn(&session, "die").await.is_err());
        let moved = session.relocate(placed(&bench.at("beside"))).await;
        assert_eq!(bench.turn(&session, "echo b").await, text("b"));
        let last = opened(&bench, id).pop().unwrap();
        if id == "plain" {
            assert_eq!(moved.unwrap_err().kind, "UnsupportedOperation");
            assert_eq!(session.id(), had);
            assert_eq!(last, (work.clone(), had, true));
            continue;
        }
        assert_eq!(moved, Ok(true));
        assert_eq!(last, (work.clone(), had.clone(), true));
        let line = bench.record.sessions().pop().unwrap();
        assert_eq!((Some(line.ident), Some(line.parent)), (session.id(), had));
        assert_eq!(bench.asked(id, "session.move").len(), 1);
    }
}

/// Where the directory it worked in is gone too, a conversation whose
/// process is lost is moved and forked out of it all the same, in a copy of what was kept.
#[tokio::test]
async fn a_lost_conversation_leaves_a_directory_that_is_gone() {
    for moves in [true, false] {
        let bench = Bench::new();
        let agent = bench.agent("double/m").await;
        let (work, tree) = (bench.at("work"), bench.at("tree"));
        let (session, had) = left(&bench, &agent, &tree).await;
        let on = if moves {
            assert_eq!(session.relocate(placed(&work)).await, Ok(true));
            session
        } else {
            let forks = Opening {
                fork_of: Some(session),
                ..bench.opening()
            };
            agent.open(forks).await.unwrap()
        };
        assert_eq!(bench.turn(&on, "echo b").await, text("b"));
        let all = [(tree, None, false), (work, had.clone(), false)];
        assert_eq!(opened(&bench, "double"), all);
        let line = bench.record.sessions().pop().unwrap();
        assert_ne!(on.id(), had);
        assert_eq!((Some(line.ident), Some(line.parent)), (on.id(), had));
    }
}

/// It is kept all the same, which needs no directory. A turn of it is refused there as before, in the
/// words that say so.
#[tokio::test]
async fn a_lost_conversation_is_kept_though_its_directory_is_gone() {
    let bench = Bench::new();
    let agent = bench.agent("double/m").await;
    let tree = bench.at("tree");
    let (session, had) = left(&bench, &agent, &tree).await;
    let refused = bench.turn(&session, "echo b").await.unwrap_err();
    assert_eq!(refused.kind, "SessionError");
    assert!(
        refused.message.contains("is not a directory to open"),
        "{refused}"
    );
    let first = (tree.clone(), None, false);
    assert_eq!(opened(&bench, "double"), std::slice::from_ref(&first));

    let kept = session.keep(Path::new(&bench.at("kept"))).await.unwrap();
    assert_eq!(opened(&bench, "double"), [first, (tree, had, true)]);
    let opening = Opening {
        carry_on: Some(kept),
        ..bench.opening()
    };
    let on = agent.open(opening).await.unwrap();
    assert_eq!(bench.turn(&on, "echo b").await, text("b"));
}

/// One of a harness that makes no copies, or none that goes on in another directory
/// or on another machine, stays where it was, and goes on there once its directory is back.
#[tokio::test]
async fn a_lost_conversation_that_cannot_leave_stays() {
    for (serves, to, why) in [
        (
            r#"["fork-in-place"]"#,
            None,
            "plain cannot move a session into another workdir",
        ),
        (
            r#"["fork"]"#,
            Some(afar("/work")),
            "plain cannot move a session onto another machine",
        ),
        ("[]", None, "plain cannot move a session"),
    ] {
        let bench = Bench::new();
        bench.serving("plain", serves);
        let agent = bench.agent("plain/m").await;
        let tree = bench.at("tree");
        let (session, had) = left(&bench, &agent, &tree).await;
        let to = to.unwrap_or_else(|| placed(&bench.at("work")));
        let refused = session.relocate(to).await.unwrap_err();
        assert_eq!(refused.kind, "UnsupportedOperation");
        assert_eq!(refused.message, why);
        assert_eq!((session.id(), refused.lost), (had.clone(), None));
        std::fs::create_dir(&tree).unwrap();
        assert_eq!(bench.turn(&session, "echo b").await, text("b"));
        assert_eq!(session.id(), had);
        let last = opened(&bench, "plain").pop().unwrap();
        assert_eq!(last, (tree, had, true));
    }
}

/// A session of an agent that has had a turn in a directory, its process and that directory gone, and
/// what its conversation is called.
async fn left(
    bench: &Bench,
    agent: &Arc<dyn AgentDriver>,
    at: &str,
) -> (Arc<dyn AgentSession>, Option<String>) {
    std::fs::create_dir(at).unwrap();
    let opening = Opening {
        placement: placed(at),
        ..bench.opening()
    };
    let session = agent.open(opening).await.unwrap();
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    let had = session.id();
    assert!(bench.turn(&session, "die").await.is_err());
    std::fs::remove_dir(at).unwrap();
    (session, had)
}

/// A harness that starts no program ran here, wherever that of the
/// agent it takes a turn of was asked to.
#[tokio::test]
async fn a_harness_that_starts_no_program_ran_here() {
    let here = "double/m:high";
    let mut roots = HashMap::new();
    roots.insert(here, vec![take(here), take("called/n:low")]);
    let bench = Bench::new().walked(Book {
        roots,
        ..Book::default()
    });
    let bench = bench.reaching(&FakeController::new(has));
    bench.installs("called", |said| said + "environment = false\n");
    let mut placement = afar("/work");
    placement.spot.harness = Some(Runtime {
        kind: HarnessAt::Env,
        on: None,
        env_vars: None,
    });
    let opening = Opening {
        placement,
        ..bench.opening()
    };
    let session = bench.agent(here).await.open(opening).await.unwrap();
    let turn = does(json!({"double": [failing("refused")], "called": [{"say": "there"}]}));
    assert_eq!(bench.turn(&session, &turn).await, text("there"));
    let written = bench.record.sessions().into_iter();
    let ran: Vec<_> = written.map(|one| (one.backend, one.harness)).collect();
    let ran_at = |id: &str, at: &str| (id.to_owned(), at.to_owned());
    assert_eq!(ran, [ran_at("double", "env"), ran_at("called", "local")]);
}

/// A conversation no run keeps is where its harness keeps its own,
/// and is gone on with there.
#[tokio::test]
async fn a_conversation_no_run_keeps_is_in_its_harness_s_home() {
    let bench = Bench::new();
    let agent = bench.agent("double/m").await;
    let opening = || Opening {
        sessions: PathBuf::new(),
        ..bench.opening()
    };
    let session = agent.open(opening()).await.unwrap();
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    let had = session.id();
    assert!(bench.turn(&session, "die").await.is_err());
    assert_eq!(bench.turn(&session, "echo b").await, text("b"));
    assert_eq!(session.id(), had);
    let asked = bench.asked("double", "session.open").pop().unwrap();
    assert_eq!(asked["sessions"], json!(null));
    let home = std::env::home_dir().unwrap().join(".double");
    assert_eq!(asked["carry_on"]["at"], json!(said(&home)));
}

/// Two environments of one directory of a machine have each a mirror of its own here, which says
/// nothing of the machine.
#[test]
fn a_machine_is_one_wherever_its_work_is_mirrored_here() {
    let mirrored = |target: &str, shadow: Option<&str>| {
        let mut at = afar("/work");
        let anchor = at.spot.anchor.as_mut().unwrap();
        anchor.target = target.to_owned();
        anchor.shadow = shadow.map(str::to_owned);
        at
    };
    let one = mirrored("ssh://box", Some("/mirrors/one"));
    for shadow in [None, Some("/mirrors/other")] {
        assert!(driver::reached_alike(
            &one,
            &mirrored("ssh://box", shadow),
            false
        ));
    }
    let other = mirrored("ssh://other", Some("/mirrors/one"));
    assert!(!driver::reached_alike(&one, &other, false));
}

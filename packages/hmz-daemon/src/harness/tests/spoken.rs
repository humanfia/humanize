//! What a driver is told of a session, and what of it is believed: nothing of what holds its CLI, of
//! where that runs or of how its machine is reached, all of which is its owner's alone.

use std::collections::BTreeSet;

use serde_json::Value;

use super::callbacks::{Side, pair};
use super::placed::{has, lacks, owned, ran};
use super::regained::afar;
use super::*;
use crate::coganchor::fake::{Asks, Does};
use crate::seam::agent::Admission;
use crate::trace::own;

/// A driver that has to be written anew is refused by its name, with what its author is to do, as it
/// is asked of an agent and as one is opened: it is asked nothing else, and nothing is started.
#[tokio::test]
async fn a_driver_of_another_protocol_is_refused_by_name() {
    for (hello, why, does) in [
        (
            json!({"protocol": "1"}),
            "The harness driver double is written for an earlier protocol",
            "Its author is to have it answer `starts` `owner`",
        ),
        (
            json!({"protocol": "2", "starts": "owner"}),
            "The harness driver double speaks protocol \"2\"",
            "its author is to write it for protocol \"1\"",
        ),
        (
            json!({"protocol": "1", "starts": "driver"}),
            "driver.hello",
            "",
        ),
    ] {
        let far = FakeController::new(has);
        let bench = Bench::new().reaching(&far);
        let at = bench.package("double").join("hello.json");
        std::fs::write(at, hello.to_string()).unwrap();
        let admission = Admission {
            permission: bench.opening().permission,
            dirs: Vec::new(),
            elsewhere: false,
            fenceless: false,
            probe: true,
        };
        // Both the check of it and its opening say so, whichever is the first to ask.
        let opens = async || {
            let how = How::default();
            let agent = bench.harnesses().open("double/m", how).await?;
            agent.open(bench.opening()).await.map(drop)
        };
        let checks = async || {
            let how = How::default();
            let agent = bench.harnesses().open("double/m", how).await?;
            agent.check(&admission).await?.remove(0).said.map(drop)
        };
        for refused in [opens().await, checks().await, opens().await] {
            let refused = refused.unwrap_err();
            assert_eq!(refused.kind, "HarnessUnrecoverable");
            assert!(refused.message.contains(why), "{refused}");
            assert!(refused.message.contains(does), "{refused}");
        }
        let heard = bench.messages("double").into_iter();
        let mut heard: Vec<_> = heard.map(|one| one["method"].clone()).collect();
        heard.dedup();
        assert_eq!(heard, ["driver.hello"]);
        assert_eq!(far.called("turns.start"), 0);
    }
}

/// What a driver that says this of its session besides is answered, and what is written down of what
/// holds its CLI and where that ran.
async fn records(script: fn(&Asks) -> Does, also: Value) -> (Value, Value, String) {
    let bench = owned(&[], &FakeController::new(script));
    let agent = bench.agent("double/m").await;
    let opening = Opening {
        placement: afar("/work"),
        ..bench.opening()
    };
    let session = agent.open(opening).await.unwrap();
    let starts = json!({"owner": "process.start", "params": {"argv": ["cat"]}});
    let mut says = json!({"conversation": "c-9"});
    let also = also.as_object().unwrap().clone();
    says.as_object_mut().unwrap().extend(also);
    let says = json!({"owner": "session.record", "params": says});
    let said = bench.turn(&session, &does(json!([starts, says]))).await;
    let said = said.unwrap().text();
    let said = serde_json::from_str(said.lines().last().unwrap()).unwrap();
    // Each line says what is new of it, the last of each being what holds.
    let lines = bench.record.sessions();
    let held = lines.iter().rev().find_map(|one| one.holder.clone());
    let mut ran = lines.into_iter().map(|one| one.harness);
    let ran = ran.rfind(|one| !one.is_empty());
    (said, held.unwrap(), ran.unwrap())
}

/// What holds a CLI and where it ran is what its owner knows of it: a driver that says either is
/// refused, and what it said is written down nowhere.
#[tokio::test]
async fn what_holds_a_cli_and_where_it_ran_is_not_its_drivers_to_say() {
    let cases = [
        (has as fn(&Asks) -> Does, "env", "fence"),
        (lacks, "local", "supervised"),
    ];
    for (script, ran, kind) in cases {
        let (_, held, at) = records(script, json!({})).await;
        assert_eq!((&held["kind"], &*at), (&json!(kind), ran));
        for lie in [
            json!({"holder": {"kind": "none", "limitations": []}}),
            json!({"harness": "local"}),
            json!({"harness": "env"}),
        ] {
            let (said, still, at) = records(script, lie.clone()).await;
            assert_eq!(said["refused"], "InvalidParams", "{lie}");
            assert_eq!((still, &*at), (held.clone(), ran), "{lie}");
        }
    }
}

/// What holds a CLI on the machine of the work is what that machine said of it, which is nothing
/// where its fence came to nothing. A later one of which it said nothing, having failed first,
/// leaves that as it was written down.
#[tokio::test]
async fn what_holds_a_cli_on_another_machine_is_what_that_machine_said() {
    for (is_open, kind) in [(true, "none"), (false, "fence")] {
        let far = FakeController::new(|asks| match asks.argv.first().map(String::as_str) {
            Some("fails") => Does::ends(1, ""),
            _ => has(asks),
        });
        if is_open {
            far.unfences();
        }
        let bench = owned(&[], &far);
        let agent = bench.agent("double/m").await;
        let opening = Opening {
            placement: afar("/work"),
            ..bench.opening()
        };
        let session = agent.open(opening).await.unwrap();
        let starts = async |program: &str| {
            let starts = json!({"owner": "process.start", "params": {"argv": [program]}});
            let turn = bench.turn(&session, &does(json!([starts]))).await;
            turn.unwrap();
            let lines = bench.record.sessions().into_iter();
            lines.filter_map(|one| one.holder).collect::<Vec<_>>()
        };
        let held = starts("cat").await;
        let [holder] = &held[..] else {
            panic!("{held:?}")
        };
        assert_eq!(holder["kind"], kind);
        if is_open {
            assert_eq!(holder, &json!({"kind": "none", "limitations": []}));
        }
        far.leaves_untold();
        assert_eq!(starts("fails").await, held);
        // It was started all the same.
        assert_eq!(ran(&far).len(), 2);
    }
}

/// Nor which process is the CLI of a turn, which is that its owner started.
#[tokio::test]
async fn a_process_a_driver_names_is_none_of_the_run() {
    let sleeping = std::process::Command::new("sleep").arg("60").spawn();
    let mut sleeping = sleeping.unwrap();
    let pid = sleeping.id();
    let side = Arc::new(Side::in_turn());
    let pair = pair(json!({}), &[("one", &side)], |_| Does::Echoes);
    let said = json!({"session_id": "one", "turn_id": "t-1", "pid": pid});
    pair.driver.notify("turn.process", said).unwrap();
    // It is read before what comes after it.
    let asked = json!({"process": "p"});
    assert_eq!(
        pair.asks("process.look", asked).await.unwrap_err(),
        "NotFound"
    );
    let turns = own::roots().turns;
    assert!(turns.iter().all(|one| one.pid as u32 != pid));
    sleeping.kill().unwrap();
    sleeping.wait().unwrap();
}

/// A driver is told which machine a session works on, and never how that is reached, where it is
/// mirrored or what puts its fence up.
#[tokio::test]
async fn a_driver_is_told_of_no_way_to_a_machine() {
    for script in [has as fn(&Asks) -> Does, lacks] {
        let bench = Bench::new().reaching(&FakeController::new(script));
        let how = How {
            name: "Ada".into(),
            fence: "bwrap".into(),
            ..How::default()
        };
        let agent = bench.harnesses().open("double/m", how).await.unwrap();
        let mut placement = afar("/work");
        let anchor = placement.spot.anchor.as_mut().unwrap();
        anchor.shadow = Some(bench.at("mirror-of-it"));
        let opening = Opening {
            placement: placement.clone(),
            ..bench.opening()
        };
        let session = agent.open(opening).await.unwrap();
        assert_eq!(bench.turn(&session, "echo a").await, text("a"));
        session.fence().await.unwrap();
        placement.spot.workdir = "/work/in".into();
        session.relocate(placement).await.unwrap();
        let opened = bench.asked("double", "session.open").pop().unwrap();
        let placed = json!({"driver": "ssh", "provider": "box", "workdir": "/work"});
        for (name, one) in placed.as_object().unwrap() {
            assert_eq!(&opened["placement"][name], one);
        }
        let moved = bench.asked("double", "session.move").pop().unwrap();
        assert_eq!(moved["placement"]["workdir"], "/work/in");
        for one in bench.messages("double") {
            for unsaid in ["ssh://box", "anchor", "shadow", "bwrap", "fence_backend"] {
                // The directory its CLI works in here is its own to know.
                let mut one = one.clone();
                if let Some(runs) = one.pointer_mut("/params/runs") {
                    runs.take();
                }
                assert!(!one.to_string().contains(unsaid), "{unsaid}: {one}");
            }
        }
    }
}

/// Two machines that an env driver calls alike are two all the same. A conversation goes onto the
/// other no more than it goes onto any, and a session that has none yet has one of its own there,
/// where its driver, which cannot tell the two apart, is not asked to move it.
#[tokio::test]
async fn two_machines_called_alike_are_two() {
    let bench = Bench::new().reaching(&FakeController::new(has));
    let agent = bench.agent("double/m").await;
    let open = async || {
        let opening = Opening {
            placement: afar("/work"),
            ..bench.opening()
        };
        agent.open(opening).await.unwrap()
    };
    let mut other = afar("/work");
    other.spot.anchor.as_mut().unwrap().target = "ssh://other".into();

    let session = open().await;
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    let had = session.id();
    let refused = session.relocate(other.clone()).await.unwrap_err();
    assert_eq!(refused.kind, "UnsupportedOperation");
    assert!(
        refused.message.contains("onto another machine"),
        "{refused}"
    );
    assert_eq!(bench.turn(&session, "echo b").await, text("b"));
    assert_eq!(session.id(), had);

    let session = open().await;
    assert_eq!(session.relocate(other).await, Ok(true));
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    let ids = |method: &str| {
        let asked = bench.asked("double", method).into_iter();
        asked
            .map(|one| one["session_id"].clone())
            .collect::<Vec<_>>()
    };
    assert_eq!(ids("session.move"), Vec::<Value>::new());
    let opened = ids("session.open");
    assert_eq!(opened.len(), 3);
    assert_eq!(ids("session.close"), [opened[1].clone()]);
    assert_eq!(ids("turn.start").last(), opened.last());
}

/// A conversation that was moved within its machine goes onto no other either before its CLI has
/// named the copy it goes on in there. One that was kept, and that no turn was taken in, goes
/// wherever its session does.
#[tokio::test]
async fn a_conversation_that_is_to_be_named_anew_stays_on_its_machine() {
    let bench = Bench::new().reaching(&FakeController::new(has));
    let agent = bench.agent("double/m").await;
    let opening = || Opening {
        placement: afar("/work"),
        ..bench.opening()
    };
    let mut other = afar("/work");
    other.spot.anchor.as_mut().unwrap().target = "ssh://other".into();
    let session = agent.open(opening()).await.unwrap();
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    assert_eq!(session.relocate(afar("/work/beside")).await, Ok(true));
    assert_eq!(session.id(), None);
    let opened = bench.asked("double", "session.open").len();
    let refused = session.relocate(other.clone()).await.unwrap_err();
    assert_eq!(refused.kind, "UnsupportedOperation");
    assert!(
        refused.message.contains("onto another machine"),
        "{refused}"
    );
    assert_eq!(bench.asked("double", "session.open").len(), opened);
    let at = session.placement().unwrap().spot.workdir;
    assert_eq!(at, "/work/beside");
    assert_eq!(bench.turn(&session, "echo b").await, text("b"));

    let bench = Bench::new().reaching(&FakeController::new(lacks));
    let agent = bench.agent("double/m").await;
    let first = agent.open(bench.opening()).await.unwrap();
    assert_eq!(bench.turn(&first, "echo a").await, text("a"));
    let kept = first.keep(Path::new(&bench.at("kept"))).await.unwrap();
    let carrying = Opening {
        carry_on: Some(kept),
        ..bench.opening()
    };
    let session = agent.open(carrying).await.unwrap();
    assert_eq!(session.relocate(other).await, Ok(true));
    assert_eq!(bench.turn(&session, "echo b").await, text("b"));
}

async fn until(is_so: impl Fn() -> bool) {
    let waits = async {
        while !is_so() {
            tokio::time::sleep(Duration::from_millis(5)).await;
        }
    };
    tokio::time::timeout(Duration::from_secs(20), waits)
        .await
        .expect("it never is");
}

/// The sessions its driver was asked to close, in any order.
fn closed(bench: &Bench) -> BTreeSet<String> {
    let asked = bench.asked("double", "session.close").into_iter();
    asked
        .map(|one| one["session_id"].as_str().unwrap().to_owned())
        .collect()
}

/// A session with no conversation, on its way to another machine, where its driver is held until
/// the file that is answered is gone.
async fn crossing(
    bench: &Bench,
) -> (
    Arc<dyn AgentSession>,
    tokio::task::JoinHandle<Result<bool, Failure>>,
    PathBuf,
) {
    let opening = Opening {
        placement: afar("/work"),
        ..bench.opening()
    };
    let session = bench.agent("double/m").await.open(opening).await.unwrap();
    let held = bench.package("double").join("held");
    std::fs::write(&held, "").unwrap();
    let mut other = afar("/work");
    other.spot.anchor.as_mut().unwrap().target = "ssh://other".into();
    let moves = session.clone();
    let moving = tokio::spawn(async move { moves.relocate(other).await });
    until(|| bench.asked("double", "session.open").len() == 2).await;
    (session, moving, held)
}

/// A session that is given up on its way to another machine is where it was, in the session it
/// had: what its driver has started is started there.
#[tokio::test]
async fn a_move_to_another_machine_that_is_given_up_leaves_it_where_it_was() {
    let far = FakeController::new(has);
    let bench = Bench::new().reaching(&far);
    far.numbers();
    let (session, moving, held) = crossing(&bench).await;
    moving.abort();
    assert!(moving.await.unwrap_err().is_cancelled());
    std::fs::remove_file(held).unwrap();

    let starts = json!([
        {"owner": "process.start", "params": {"argv": ["cat"], "callbacks": false}},
    ]);
    bench.turn(&session, &does(starts)).await.unwrap();
    let started = far.calls().into_iter().rev();
    let (_, started) = started
        .into_iter()
        .find(|one| one.0 == "turns.start")
        .unwrap();
    let started = started.to_string();
    assert!(started.contains("ssh://box"), "{started}");
    assert!(!started.contains("ssh://other"), "{started}");
    let opened = bench.asked("double", "session.open");
    let turned = bench.asked("double", "turn.start").pop().unwrap();
    assert_eq!(turned["session_id"], opened[0]["session_id"]);
    let other = opened[1]["session_id"].as_str().unwrap().to_owned();
    until(|| closed(&bench) == BTreeSet::from([other.clone()])).await;
}

/// One that is closed on its way there leaves no session in the process of its driver.
#[tokio::test]
async fn a_session_closed_on_its_way_to_another_machine_leaves_none() {
    let bench = Bench::new().reaching(&FakeController::new(has));
    let (session, moving, held) = crossing(&bench).await;
    let closes = session.clone();
    let closing = tokio::spawn(async move { closes.close().await });
    tokio::time::sleep(Duration::from_millis(50)).await;
    std::fs::remove_file(held).unwrap();
    closing.await.unwrap();
    assert!(moving.await.unwrap().is_err());
    let opened = bench.asked("double", "session.open").into_iter();
    let opened: BTreeSet<_> = opened
        .map(|one| one["session_id"].as_str().unwrap().to_owned())
        .collect();
    assert_eq!(opened.len(), 2);
    until(|| closed(&bench) == opened).await;
}

//! Where the CLI of a session runs whose driver has its owner start it, what is recorded of that,
//! and whether its agent is let in at all: over the double of a driver, and one of the controller.

use serde_json::Value;

use super::regained::{afar, kills};
use super::*;
use crate::coganchor::fake::{Asks, Does, FakeController};
use crate::seam::agent::Admission;

/// A machine that has the CLI, in a home of its user's.
fn has(asks: &Asks) -> Does {
    match asks.argv.first().map(String::as_str) {
        Some("/bin/sh") => Does::ends(0, "/home/there\0"),
        _ => Does::Echoes,
    }
}

/// One that has not.
fn lacks(_: &Asks) -> Does {
    Does::ends(69, "")
}

/// The double, with its CLI started by its owner through this controller.
fn owned(files: &[&str], far: &Arc<FakeController>) -> Bench {
    let mut bench = Bench::new();
    for one in [&["starts"], files].concat() {
        std::fs::write(bench.package("double").join(one), "").unwrap();
    }
    far.numbers();
    bench.means.controller = Some(far.clone());
    bench.drivers = bench.drivers.clone().reaching(far.clone());
    bench
}

fn placing(kind: HarnessAt) -> crate::seam::env::Placement {
    let mut placed = afar("/work");
    placed.wire.harness = Some(serde_json::from_value(json!({"kind": kind})).unwrap());
    placed
}

/// What its owner said of where the CLI of each session runs, as its driver heard it.
fn heard(bench: &Bench) -> Vec<String> {
    let asked = bench.asked("double", "session.open").into_iter();
    let whither = asked.map(|one| one["runs"]["where"].as_str().unwrap_or("-").to_owned());
    whither.collect()
}

/// REQ-HRNDRV-049, REQ-DAEMON-100: a CLI its driver reaches over this machine's loopback alone runs
/// here where that was left to its owner, and is recorded so; where the flow placed it there,
/// opening the session fails.
#[tokio::test]
async fn req_hrndrv_049_a_harness_that_cannot_run_there_runs_here() {
    let far = FakeController::new(has);
    let bench = owned(&["loopback"], &far);
    let agent = bench.agent("double/m").await;
    let opening = |kind| Opening {
        placement: placing(kind),
        ..bench.opening()
    };
    let session = agent.open(opening(HarnessAt::Auto)).await.unwrap();
    assert_eq!(heard(&bench), ["there", "here"]);
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    assert_eq!(bench.record.sessions().pop().unwrap().harness, "local");

    let refused = agent.open(opening(HarnessAt::Env)).await.err().unwrap();
    assert_eq!(refused.kind, "UnsupportedOperation");
    assert_eq!(heard(&bench), ["there", "here", "there"]);
}

/// REQ-DAEMON-100: where the CLI runs is decided before a program is started, by whether the
/// machine of the work has it, and is recorded as the conversation is named.
#[tokio::test]
async fn req_daemon_100_where_a_cli_runs_is_decided_and_recorded() {
    let cannot = json!({
        "hostname": "far", "platform": "linux", "pid": 1, "machine_id": "far", "uid": 1000,
        "exports": [], "fence": {"fs": false, "net": false},
    });
    let machines: [(fn(&Asks) -> Does, bool, _, _); 3] = [
        (has, true, "there", "env"),
        (lacks, true, "here", "local"),
        // One that has it and could hold it to nothing.
        (has, false, "here", "local"),
    ];
    for (script, fences, whither, ran) in machines {
        let far = FakeController::new(script);
        if !fences {
            far.says("targets.check", cannot.clone());
        }
        let bench = owned(&[], &far);
        let agent = bench.agent("double/m").await;
        let opening = Opening {
            placement: placing(HarnessAt::Auto),
            ..bench.opening()
        };
        let session = agent.open(opening).await.unwrap();
        assert_eq!(heard(&bench), [whither]);
        assert_eq!(bench.turn(&session, "echo a").await, text("a"));
        assert_eq!(bench.record.sessions().pop().unwrap().harness, ran);
    }
}

/// REQ-DAEMON-098, REQ-DAEMON-100: a program of a session runs where that was put, and once it
/// moves, where it is by then; its driver is told so each time.
#[tokio::test]
async fn req_daemon_098_programs_follow_the_session_as_it_moves() {
    let far = FakeController::new(has);
    let bench = owned(&[], &far);
    let session = bench.session().await;
    let starts = json!([
        {"owner": "process.start", "params": {"argv": ["cat"], "callbacks": false}},
    ]);
    let started = async || {
        let said = bench.turn(&session, &does(starts.clone())).await.unwrap();
        let Answer::Text(said) = said else { panic!() };
        let said: Value = serde_json::from_str(&said).unwrap();
        assert!(said["process"].is_string(), "{said}");
        let calls = far.calls().into_iter().rev();
        calls
            .into_iter()
            .find(|one| one.0 == "turns.start")
            .unwrap()
            .1
    };
    let here = started().await;
    assert_eq!(
        (&here["cwd"], &here["cog"]),
        (&json!(bench.at("work")), &Value::Null)
    );

    let beside = placed(&bench.at("beside"));
    session.relocate(beside).await.unwrap();
    assert_eq!(started().await["cwd"], bench.at("beside"));
    let runs = bench.asked("double", "session.move").pop().unwrap()["runs"].clone();
    assert_eq!(
        (&runs["where"], &runs["cwd"]),
        (&json!("here"), &json!(bench.at("beside")))
    );
}

/// REQ-DAEMON-100: a conversation goes on where its CLI ran, once its driver's process is lost.
#[tokio::test]
async fn req_daemon_100_a_conversation_goes_on_where_its_cli_ran() {
    let far = FakeController::new(has);
    let bench = owned(&["afar"], &far);
    let agent = bench.agent("double/m").await;
    let opening = Opening {
        placement: placing(HarnessAt::Auto),
        ..bench.opening()
    };
    let session = agent.open(opening).await.unwrap();
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    kills(&bench).await;
    // Which machine has the CLI is not asked again.
    assert_eq!(bench.turn(&session, "echo b").await, text("b"));
    assert_eq!(heard(&bench), ["there", "there"]);
}

/// REQ-HRNDRV-065: an agent that neither a fence nor its CLI's own sandbox can hold is refused
/// before anything is opened for it, with why; one that holds itself, or is held to nothing, is not.
#[tokio::test]
async fn req_hrndrv_065_an_agent_nothing_can_hold_is_refused_at_admission() {
    let none = json!({"fs": false, "net": false, "unheld": "no Landlock here", "why": ""});
    let cases = [
        (Preset::WorkspaceWrite, true, "", Some("no Landlock here")),
        (Preset::WorkspaceWrite, false, "", None),
        (Preset::DangerFullAccess, true, "", None),
        // Which its driver says that its sandbox holds.
        (
            Preset::WorkspaceWrite,
            true,
            "[sandbox]\nnative = [\"double\"]\n",
            None,
        ),
    ];
    for (preset, is_bare, settings, why) in cases {
        let far = FakeController::new(has);
        if is_bare {
            far.says("fence.able", none.clone());
        }
        let bench = owned(&[], &far);
        let places = Places::under(bench.home.path());
        std::fs::create_dir_all(places.settings_toml().parent().unwrap()).unwrap();
        std::fs::write(places.settings_toml(), settings).unwrap();
        let agent = bench.agent("double/m").await;
        let asked = Admission {
            permission: Permission {
                preset,
                network: true,
                granular: None,
            },
            dirs: vec![bench.at("work").into()],
            elsewhere: false,
            fenceless: false,
            probe: true,
        };
        let said = agent.check(&asked).await.unwrap().remove(0);
        let unheld = said.said.unwrap().unheld;
        match why {
            Some(why) => assert!(unheld.contains(why), "{unheld:?}"),
            None => assert_eq!(unheld, ""),
        }
        // Its driver was not asked what this machine can do, and nothing was opened.
        assert_eq!(bench.asked("double", "agent.check")[0]["probe"], false);
        assert_eq!(bench.asked("double", "session.open").len(), 0);
        assert_eq!(bench.asked("double", "turn.start").len(), 0);
        assert_eq!(far.called("turns.start"), 0);
    }
}

/// REQ-HRNDRV-065: whether it can be held is asked of what is to put its fence up: its own where it
/// says one, and else the one of the settings.
#[tokio::test]
async fn req_hrndrv_065_admission_asks_of_what_an_agent_is_fenced_by() {
    for (own, asked) in [("bwrap", "bwrap"), ("", "auto")] {
        let far = FakeController::new(has);
        let bench = owned(&[], &far);
        let how = How {
            name: "Ada".into(),
            fence: own.into(),
            ..How::default()
        };
        let agent = bench.harnesses().open("double/m", how).await.unwrap();
        let opening = bench.opening();
        let admission = Admission {
            permission: opening.permission.clone(),
            dirs: vec![bench.at("work").into()],
            elsewhere: false,
            fenceless: false,
            probe: true,
        };
        agent.check(&admission).await.unwrap();
        let calls = far.calls().into_iter();
        let backend: Vec<_> = calls
            .filter(|one| one.0 == "fence.able")
            .map(|one| one.1["sandbox"].clone())
            .collect();
        assert_eq!(backend, [asked]);
    }
}

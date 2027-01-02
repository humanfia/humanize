//! Where the CLI of a session runs, what is recorded of that, and whether its agent is let in at
//! all: over the double of a driver, and one of the controller.

use std::os::unix::fs::PermissionsExt;

use serde_json::Value;

use super::callbacks::{calls_note, denied, reaches_for};
use super::regained::{afar, kills};
use super::turns::Says;
use super::*;
use crate::coganchor::fake::{Asks, Does, FakeController};
use crate::seam::agent::{Admission, Confined};
use crate::wire::harness::Predicted;

/// What a machine does of what it is asked to run.
type Script = fn(&Asks) -> Does;

/// A machine that has the CLI, in a home of its user's.
pub(in crate::harness) fn has(asks: &Asks) -> Does {
    match asks.argv.first().map(String::as_str) {
        Some("/bin/sh") => Does::ends(0, "/home/there\0"),
        // It does not have what a program of this machine opens be answered from elsewhere.
        Some("true") => Does::ends(1, ""),
        _ => Does::Echoes,
    }
}

/// One that has not.
pub(in crate::harness) fn lacks(asks: &Asks) -> Does {
    match asks.argv.first().map(String::as_str) {
        Some("/bin/sh") => Does::ends(69, ""),
        // It does not have what a program of this machine opens be answered from elsewhere.
        Some("true") => Does::ends(1, ""),
        _ => Does::Echoes,
    }
}

/// Every program the controller was asked to start for a driver.
pub(super) fn ran(far: &FakeController) -> Vec<Value> {
    let started = far.calls().into_iter();
    let started = started
        .filter(|one| one.0 == "turns.start")
        .map(|one| one.1);
    let is_asking = |one: &Value| {
        ["/bin/sh", "true"]
            .iter()
            .any(|word| one["argv"][0] == *word)
    };
    started.filter(|one| !is_asking(one)).collect()
}

/// The double, with its CLI started by its owner through this controller.
pub(super) fn owned(files: &[&str], far: &Arc<FakeController>) -> Bench {
    let bench = Bench::new().reaching(far);
    for one in files {
        std::fs::write(bench.package("double").join(one), "").unwrap();
    }
    far.numbers();
    bench
}

fn placing(kind: HarnessAt) -> crate::seam::env::Placement {
    let mut placed = afar("/work");
    placed.spot.harness = Some(serde_json::from_value(json!({"kind": kind})).unwrap());
    placed
}

/// What its owner said of where the CLI of each session runs, as its driver heard it.
fn heard(bench: &Bench) -> Vec<String> {
    let asked = bench.asked("double", "session.open").into_iter();
    let whither = asked.map(|one| one["runs"]["where"].as_str().unwrap_or("-").to_owned());
    whither.collect()
}

/// A CLI its driver reaches over this machine's loopback alone runs
/// here where that was left to its owner, and is recorded so; where the flow placed it there,
/// opening the session fails.
#[tokio::test]
async fn a_harness_that_cannot_run_there_runs_here() {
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

/// Where the CLI runs is decided before a program is started, by whether the
/// machine of the work has it, and is recorded as the conversation is named.
#[tokio::test]
async fn where_a_cli_runs_is_decided_and_recorded() {
    let cannot = json!({
        "hostname": "far", "platform": "linux", "pid": 1, "machine_id": "far", "uid": 1000,
        "exports": [], "fence": {"fs": false, "net": false},
    });
    let machines: [(Script, bool, _, _); 3] = [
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

/// INV-FLOW-004: where the harness is put in another environment than its work, nothing is made,
/// changed or taken away in the directory of that one, which no program is told of either.
#[tokio::test]
async fn no_file_of_the_work_is_kept_where_its_harness_is_put() {
    for (driver, provider, script) in [
        ("local", "", lacks as Script),
        ("ssh", "gpu", has as Script),
    ] {
        let far = FakeController::new(script);
        let bench = owned(&[], &far);
        let beside = bench.at("beside");
        std::fs::write(Path::new(&beside).join("keep.txt"), "untouched").unwrap();
        let mut placement = afar("/work");
        let mut on = json!({"driver": driver, "provider": provider, "workdir": beside});
        if driver != "local" {
            on["anchor"] = json!({"target": format!("{driver}://{provider}")});
        }
        let put = json!({"kind": "env", "on": on});
        placement.spot.harness = Some(serde_json::from_value(put).unwrap());
        let free = json!({"preset": "danger-full-access", "network": true});
        let opening = Opening {
            placement,
            permission: serde_json::from_value(free).unwrap(),
            ..bench.opening()
        };
        let session = bench.agent("double/m").await.open(opening).await.unwrap();
        let starts = json!([
            {"owner": "process.start", "params": {"argv": ["cat"], "callbacks": false}},
        ]);
        bench.turn(&session, &does(starts)).await.unwrap();
        assert!(!ran(&far).is_empty(), "{driver}");
        assert!(!format!("{:?}", far.calls()).contains(&beside), "{driver}");
        session.close().await;
        let left = std::fs::read_dir(&beside).unwrap();
        let left: Vec<_> = left.map(|one| one.unwrap().file_name()).collect();
        assert_eq!(left, ["keep.txt"]);
        let kept = std::fs::read_to_string(Path::new(&beside).join("keep.txt"));
        assert_eq!(kept.unwrap(), "untouched");
    }
}

/// Work on one machine whose harness was asked for on another, held to nothing, as none could be.
fn on_a_third(bench: &Bench) -> Opening {
    let mut placement = afar("/work");
    let on = json!({
        "driver": "ssh", "provider": "gpu", "workdir": "/srv",
        "anchor": {"target": "ssh://gpu"},
    });
    let harness = json!({"kind": "env", "on": on});
    placement.spot.harness = Some(serde_json::from_value(harness).unwrap());
    let free = json!({"preset": "danger-full-access", "network": true});
    Opening {
        placement,
        permission: serde_json::from_value(free).unwrap(),
        ..bench.opening()
    }
}

/// Every question whether a machine has the CLI, by the machine and where it was asked.
fn questions(far: &FakeController) -> Vec<(Value, Value)> {
    let calls = far.calls().into_iter();
    let asked = calls.filter(|one| one.0 == "turns.start" && one.1["argv"][0] == "/bin/sh");
    let of = |one: Value| {
        (
            one["cog"]["target"].clone(),
            one["cog"]["workspace"].clone(),
        )
    };
    asked.map(|one| of(one.1)).collect()
}

/// What a CLI keeps on a machine that is neither this one nor that of its work is answered there,
/// where its driver says and where that machine has moved its home to, and what is installed in it
/// runs there: that machine is asked once, for however many sessions, and nowhere but there. What
/// moves it in the environment of the session moves none there, as that is not given to it.
#[tokio::test]
async fn a_cli_on_a_third_machine_keeps_its_state_on_that_one() {
    for (moved, own) in [("", "/home/there/.double"), ("/srv/double", "/srv/double")] {
        let far = FakeController::new(move |asks| match has(asks) {
            Does::Ends(0, _, _) => Does::ends(0, &format!("/home/there\0{moved}")),
            other => other,
        });
        let bench = owned(&[], &far);
        let keeps = json!(["~/.double", "~/.cache/double"]).to_string();
        std::fs::write(bench.package("double").join("keeps.json"), keeps).unwrap();
        let agent = bench.agent("double/m").await;
        for _ in 0..2 {
            let mut opening = on_a_third(&bench);
            let harness = opening.placement.spot.harness.as_mut().unwrap();
            let given = ("DOUBLE_HOME".to_owned(), Some("/given".to_owned()));
            harness.env_vars = Some([given].into());
            let session = agent.open(opening).await.unwrap();
            let starts = json!([
                {"owner": "process.start", "params": {"argv": ["cat"], "callbacks": false}},
            ]);
            bench.turn(&session, &does(starts)).await.unwrap();
            let started = ran(&far).pop().unwrap();
            let mut kept = vec!["/home/there/.double", "/home/there/.cache/double"];
            kept.extend(Some(own).filter(|one| !kept.contains(one)));
            for name in ["local-path", "local-exec"] {
                assert_eq!(started["cog"][name], json!(kept), "{moved} {name}");
            }
            assert_eq!(started["cog"]["harness"], "ssh://gpu");
            assert_eq!(started["cog"]["target"], "ssh://box");
        }
        assert_eq!(questions(&far), [(json!("ssh://gpu"), json!("/"))]);
    }
}

/// What the CLI of a session keeps on a machine that is neither this one nor that of its work is
/// where its run keeps its conversations before its driver hears that it ended. Of its home there
/// that is its conversation alone: no other's, and no sign-in.
#[tokio::test]
async fn what_a_cli_keeps_on_a_third_machine_is_here_as_it_ends() {
    for moved in ["", "moved"] {
        let theirs = tempfile::tempdir().unwrap();
        let user = theirs.path().to_str().unwrap().to_owned();
        let moved = Some(moved).filter(|one| !one.is_empty());
        let moved = moved.map_or_else(String::new, |one| format!("{user}/{one}"));
        let own = Some(&moved).filter(|one| !one.is_empty());
        let own = own.map_or_else(|| theirs.path().join(".double"), PathBuf::from);
        std::fs::create_dir_all(own.join("sessions")).unwrap();
        let says = format!("{user}\0{moved}");
        let far = FakeController::new(move |asks| match (asks.method.as_str(), has(asks)) {
            ("exec.start", _) => tailing::runs(asks, Path::new("/usr/bin")),
            (_, Does::Ends(0, _, _)) => Does::ends(0, &says),
            (_, does) => does,
        });
        let bench = owned(&[], &far);
        let says = json!({"logs": ["sessions/{ident}.jsonl"], "creds": ["auth.json"]});
        let at = bench.package("double").join("profile.json");
        std::fs::write(at, says.to_string()).unwrap();
        let agent = bench.agent("double/m").await;
        let session = agent.open(on_a_third(&bench)).await.unwrap();
        let runs = bench.asked("double", "session.open").pop().unwrap()["runs"].clone();
        assert_eq!(runs["where"], "apart");
        assert_eq!(runs["home"], json!(own));
        let kept = PathBuf::from(runs["kept"].as_str().unwrap());
        assert!(kept.starts_with(bench.at("sessions")), "{runs}");

        let starts = json!([
            {"owner": "process.start", "params": {"argv": ["cat"], "callbacks": false}},
        ]);
        bench.turn(&session, &does(starts)).await.unwrap();
        let log = format!("sessions/{}.jsonl", session.id().unwrap());
        for (name, said) in [
            (&*log, "one\ntwo"),
            ("sessions/another.jsonl", "another's\n"),
            ("auth.json", "secret"),
        ] {
            std::fs::write(own.join(name), said).unwrap();
        }
        let stops = json!({"process": "$process", "grace_ms": 0});
        let stops = json!([{"owner": "process.stop", "params": stops}]);
        bench.turn(&session, &does(stops)).await.unwrap();
        let has_ended = || !bench.asked("double", "process.exited").is_empty();
        waited("the end of its CLI", has_ended).await;

        let copy = kept.join(&log);
        assert_eq!(
            std::fs::read_to_string(&copy).unwrap_or_default(),
            "one\ntwo"
        );
        let mode = std::fs::metadata(&copy).unwrap().permissions().mode();
        assert_eq!(mode & 0o777, 0o600);
        for name in ["sessions/another.jsonl", "auth.json"] {
            assert!(!kept.join(name).exists(), "{name}");
        }
        let opens = far
            .calls()
            .into_iter()
            .filter(|one| one.0 == "anchors.open");
        let on: Vec<_> = opens.map(|one| one.1["target"].clone()).collect();
        assert!(on.contains(&json!("ssh://gpu")), "{on:?}");
    }
}

/// What one machine says of a CLI for work that is there, asked in the directory of that work, is
/// never taken for what it says of the CLI for work elsewhere, which is asked in none of it; nor the
/// other way round.
#[tokio::test]
async fn what_a_machine_says_for_its_own_work_is_not_what_it_says_for_anothers() {
    for is_third_first in [false, true] {
        let far = FakeController::new(has);
        let bench = owned(&[], &far);
        let agent = bench.agent("double/m").await;
        let gone = Failure::new("EnvConnectionError", "No such directory: /gone.");
        for is_third in [is_third_first, !is_third_first] {
            let mut opening = on_a_third(&bench);
            if !is_third {
                let gpu = opening.placement.spot.harness.take().unwrap().on.unwrap();
                let anchor = json!({"target": "ssh://gpu", "workspace": "/gone"});
                opening.placement.spot.provider = gpu.provider;
                opening.placement.spot.workdir = "/gone".to_owned();
                opening.placement.spot.anchor = Some(serde_json::from_value(anchor).unwrap());
                let harness = json!({"kind": "env"});
                opening.placement.spot.harness = Some(serde_json::from_value(harness).unwrap());
                far.fails("turns.start", gone.clone());
            }
            let opened = agent.open(opening).await;
            match opened {
                Ok(_) => assert!(is_third, "{is_third_first}"),
                Err(why) => assert!(
                    !is_third && why.message.contains("/gone"),
                    "{}",
                    why.message
                ),
            }
        }
        let mut asked = vec![json!("/gone"), json!("/")];
        if is_third_first {
            asked.reverse();
        }
        let asked: Vec<_> = asked
            .into_iter()
            .map(|at| (json!("ssh://gpu"), at))
            .collect();
        assert_eq!(questions(&far), asked);
        // Neither is given anything of this process's own, which has this of cargo's.
        assert!(std::env::var_os("CARGO_MANIFEST_DIR").is_some());
        let calls = far.calls().into_iter();
        let asked = calls.filter(|one| one.0 == "turns.start" && one.1["argv"][0] == "/bin/sh");
        for (_, one) in asked {
            // Without what it is given, which is nobody's to read in a log.
            let is_empty = one["env"] == json!({});
            assert!(is_empty, "{} is given variables", one["cog"]["target"]);
        }
    }
}

/// One that is not installed on the machine its CLI was asked for on, or where that cannot be asked,
/// is refused before its session begins: that machine was named, so nowhere else is tried.
#[tokio::test]
async fn a_cli_that_a_third_machine_has_not_is_refused() {
    let unreached = FakeController::new(has);
    unreached.fails(
        "turns.start",
        Failure::new("EnvConnectionError", "No route to gpu."),
    );
    for (far, kind, says) in [
        (
            FakeController::new(lacks),
            "HarnessNotInstalled",
            "double is not installed on ssh@gpu: ",
        ),
        (
            unreached,
            "HarnessUnrecoverable",
            "ssh@gpu could not be asked whether double is there: No route to gpu.",
        ),
    ] {
        let bench = owned(&[], &far);
        let agent = bench.agent("double/m").await;
        let refused = agent.open(on_a_third(&bench)).await.err().unwrap();
        assert_eq!(refused.kind, kind);
        let asked = "double's harness cannot run where harness_env (ssh@gpu) says: ";
        let why = &refused.message;
        assert!(why.contains(&format!("{asked}{says}")), "{why}");
        assert!(heard(&bench).is_empty());
        assert!(ran(&far).is_empty());
    }
}

/// A harness that starts no program works at the directory of its work, is recorded to have run
/// here where that is on another machine, and is held by itself where its permission holds
/// anything: none of it is its driver's to say.
#[tokio::test]
async fn a_harness_that_starts_no_program_is_recorded_as_any() {
    let free = json!({"preset": "danger-full-access", "network": true});
    let home = tempfile::tempdir().unwrap();
    let here = home.path().to_str().unwrap();
    for (workdir, cwd, ran) in [
        ("/work", "/work", "local"),
        ("~/work", "/", "local"),
        (here, here, ""),
    ] {
        for (permission, kind) in [(held::written(), "native"), (free.clone(), "none")] {
            let far = FakeController::new(lacks);
            let bench = owned(&[], &far);
            bench.installs("double", |said| said + "environment = false\n");
            let mut opening = bench.opening();
            opening.permission = serde_json::from_value(permission).unwrap();
            if ran.is_empty() {
                opening.placement.spot.workdir = workdir.to_owned();
            } else {
                opening.placement = afar(workdir);
            }
            let session = bench.agent("double/m").await.open(opening).await.unwrap();
            let asked = bench.asked("double", "session.open").pop().unwrap();
            assert_eq!(asked["runs"]["cwd"], cwd);
            assert_eq!(bench.turn(&session, "echo a").await, text("a"));
            let line = bench.record.sessions().pop().unwrap();
            let holder = json!({"kind": kind, "limitations": []});
            assert_eq!((line.holder, &*line.harness), (Some(holder), ran));
        }
    }
}

/// A program of a session runs where that was put, and once it
/// moves, where it is by then; its driver is told so each time.
#[tokio::test]
async fn programs_follow_the_session_as_it_moves() {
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

/// What holds a conversation is written down by who started its CLI, once it is known and not again
/// while it is the same; the driver knows nothing of it.
#[tokio::test]
async fn what_holds_a_cli_is_written_down_by_who_started_it() {
    let far = FakeController::new(has);
    let bench = owned(&[], &far);
    let session = bench.session().await;
    let starts = json!([
        {"owner": "process.start", "params": {"argv": ["cat"], "callbacks": false}},
    ]);
    let turn = does(starts);
    for _ in 0..2 {
        bench.turn(&session, &turn).await.unwrap();
    }
    let holders = || {
        let kept = bench.record.sessions().into_iter();
        kept.map(|one| one.holder).collect::<Vec<_>>()
    };
    // The double names its conversation before it has anything started.
    let [None, Some(holder)] = &holders()[..] else {
        panic!("{:?}", holders())
    };
    assert_eq!(holder["kind"], "fence");
}

/// Where that cannot be written, the turn is answered all the same, and the next one writes it.
#[tokio::test]
async fn what_holds_a_cli_is_written_down_by_the_next_turn_where_it_could_not_be() {
    let far = FakeController::new(has);
    let bench = owned(&[], &far);
    let session = bench.session().await;
    let turn = does(json!([
        {"owner": "process.start", "params": {"argv": ["cat"], "callbacks": false}},
    ]));
    let held = || {
        let kept = bench.record.sessions().into_iter();
        kept.filter(|one| one.holder.is_some()).count()
    };
    bench.record.fills();
    bench.turn(&session, &turn).await.unwrap();
    assert_eq!(held(), 0);
    bench.record.frees();
    for _ in 0..2 {
        bench.turn(&session, &turn).await.unwrap();
        assert_eq!(held(), 1);
    }
}

/// A command that a client holds for its CLI, as one of ACP does, calls nobody back: what holds it
/// is not what holds the conversation, which is what holds the CLI until that is started again.
#[tokio::test]
async fn what_holds_a_command_held_for_a_cli_is_not_what_holds_the_cli() {
    let far = FakeController::new(has);
    let bench = owned(&[], &far);
    let native = "[sandbox]\nnative = [\"double\"]\n";
    let settings = Places::under(bench.home.path()).settings_toml();
    std::fs::create_dir_all(settings.parent().unwrap()).unwrap();
    std::fs::write(settings, native).unwrap();
    let session = bench.session().await;
    let starts = |also: &Value| {
        let mut params = json!({"argv": ["cat"]});
        let also = also.as_object().unwrap().clone();
        params.as_object_mut().unwrap().extend(also);
        json!({"owner": "process.start", "params": params})
    };
    let (native, beside) = (json!({"native": true}), json!({"callbacks": false}));
    let kind = || {
        let kept = bench.record.sessions().pop().unwrap();
        kept.holder.unwrap()["kind"].clone()
    };
    let one = json!([starts(&native), starts(&beside)]);
    bench.turn(&session, &does(one)).await.unwrap();
    assert_eq!(kind(), "native");
    let next = json!([starts(&json!({})), starts(&beside)]);
    bench.turn(&session, &does(next)).await.unwrap();
    assert_eq!(kind(), "fence");
}

/// What a person runs beside a conversation is held to the rules its CLI is, by who started that, and
/// to no less however often it is asked; and has nothing of what that CLI needs besides.
#[tokio::test]
async fn a_command_beside_a_session_is_held_as_its_programs_are() {
    let far = FakeController::new(has);
    let bench = owned(&[], &far);
    let session = bench.session().await;
    let starts = json!([
        {"owner": "process.start", "params": {"argv": ["cat"], "callbacks": false}},
    ]);
    bench.turn(&session, &does(starts)).await.unwrap();
    let calls = far.calls().into_iter().rev();
    let turn = calls.into_iter().find(|one| one.0 == "turns.start");
    let turn = turn.unwrap().1["fence"].clone();
    for _ in 0..2 {
        let Some(Confined::Here(fence)) = session.fence().await.unwrap() else {
            panic!("it is held here");
        };
        assert_eq!(fence["sandbox"], turn["sandbox"]);
        let (ours, its) = (&fence["policy"], &turn["policy"]);
        for same in ["drawn", "online", "private", "deny", "requested"] {
            assert_eq!(ours[same], its[same], "{same}");
        }
        let all = |of: &Value, name: &str| super::held::listed(of, name);
        for name in ["read", "write"] {
            let has = all(its, name);
            let wider = all(ours, name).into_iter().find(|one| !has.contains(one));
            assert_eq!(wider, None, "{name}");
        }
        assert!(all(ours, "write").len() < all(its, "write").len());
    }
}

/// A conversation goes on where its CLI ran, once its driver's process is lost.
#[tokio::test]
async fn a_conversation_goes_on_where_its_cli_ran() {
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

/// What the CLI of an open session keeps on another machine is looked for in its home
/// there, by what its conversation is called, for the directory its run keeps it in; one that runs
/// on this machine has nothing to be copied, wherever its work is.
#[tokio::test]
async fn what_a_cli_keeps_elsewhere_is_known_by_where_it_runs() {
    let machines: [(Script, bool); 2] = [(has, true), (lacks, false)];
    for (script, is_there) in machines {
        let far = FakeController::new(script);
        let bench = owned(&[], &far);
        let says = json!({"logs": ["sessions/{ident}.jsonl"]});
        let at = bench.package("double").join("profile.json");
        std::fs::write(at, says.to_string()).unwrap();
        let agent = bench.agent("double/m").await;
        let opening = Opening {
            placement: placing(HarnessAt::Auto),
            ..bench.opening()
        };
        let session = agent.open(opening).await.unwrap();
        let asked = bench.asked("double", "session.open").pop().unwrap();
        let route = bench.route(asked["session_id"].as_str().unwrap()).await;
        let runs = &asked["runs"];
        assert_eq!(route.afar().is_some(), is_there, "{runs}");
        let Some(afar) = route.afar() else { continue };
        assert_eq!(afar.target, "ssh://box");
        assert_eq!(json!(afar.home), runs["home"]);
        assert!(afar.home.starts_with("/home/there/"), "{}", afar.home);
        assert!(afar.kept.starts_with(bench.at("sessions")), "{runs}");
        assert_eq!(json!(afar.kept), runs["kept"]);
        assert_eq!(afar.conversation, None);
        assert_eq!(bench.turn(&session, "echo a").await, text("a"));
        let named = session.id().unwrap();
        assert_eq!(route.afar().unwrap().conversation, Some(named));
    }
}

/// A CLI of this machine whose run keeps none of its conversations has them in its own home, where
/// its driver is told that they are; one that writes none down has them nowhere, and of a home that
/// is wherever the CLI starts nothing is told.
#[tokio::test]
async fn what_a_run_does_not_keep_is_in_the_home_of_its_cli() {
    let logs = json!(["sessions/{ident}.jsonl"]);
    for (logs, home, is_told) in [
        (&logs, "/own", true),
        (&logs, "own", false),
        (&json!([]), "/own", false),
    ] {
        let far = FakeController::new(has);
        let bench = owned(&[], &far);
        let at = bench.package("double").join("profile.json");
        let said = json!({ "logs": logs, "sessions": [], "home_var": "X_HOME" });
        std::fs::write(at, said.to_string()).unwrap();
        let agent = bench.agent("double/m").await;
        let mut placement = bench.opening().placement;
        let harness = json!({ "kind": "auto", "env_vars": { "X_HOME": home } });
        placement.spot.harness = Some(serde_json::from_value(harness).unwrap());
        let opening = Opening {
            sessions: PathBuf::new(),
            placement,
            ..bench.opening()
        };
        agent.open(opening).await.unwrap();
        let asked = bench.asked("double", "session.open").pop().unwrap();
        let runs = &asked["runs"];
        assert_eq!(runs["home"], home);
        assert_eq!(runs["kept"], json!(is_told.then_some(home)));
    }
}

/// An agent that neither a fence nor its CLI's own sandbox can hold is refused
/// before anything is opened for it, with why; one that holds itself, or is held to nothing, is not.
#[tokio::test]
async fn an_agent_nothing_can_hold_is_refused_at_admission() {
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
        // Nothing was opened for it.
        assert_eq!(bench.asked("double", "session.open").len(), 0);
        assert_eq!(bench.asked("double", "turn.start").len(), 0);
        assert_eq!(far.called("turns.start"), 0);
    }
}

/// What a CLI refuses wherever it is put is said of its role as well, whose driver has no word of
/// what holds it.
#[tokio::test]
async fn an_agent_its_cli_refuses_anywhere_is_said_to_be_refused() {
    for elsewhere in [false, true] {
        let bench = owned(&["refuses"], &FakeController::new(has));
        let asked = Admission {
            permission: bench.opening().permission.clone(),
            dirs: Vec::new(),
            elsewhere,
            fenceless: false,
            probe: true,
        };
        let agent = bench.agent("double/m").await;
        let said = agent.check(&asked).await.unwrap().remove(0).said.unwrap();
        assert_eq!(said.unheld, "It never does that.");
        let held = said.prediction.unwrap();
        assert_eq!((held.holder, held.why), (Predicted::Refused, said.unheld));
    }
}

/// A harness that starts no program is held by itself where its driver says so, or by nothing where
/// its permission holds nothing, whatever the settings are: no fence is asked for.
#[tokio::test]
async fn an_agent_of_a_harness_that_starts_no_program_holds_itself() {
    let permission = |said: Value| serde_json::from_value::<Permission>(said).unwrap();
    for (said, refuses, holder) in [
        (held::written(), false, Predicted::Native),
        (
            json!({"preset": "danger-full-access", "network": true}),
            false,
            Predicted::None,
        ),
        (held::written(), true, Predicted::Refused),
    ] {
        let far = FakeController::new(lacks);
        let bench = owned(if refuses { &["refuses"] } else { &[] }, &far);
        bench.installs("double", |said| said + "environment = false\n");
        let asked = Admission {
            permission: permission(said),
            dirs: vec![bench.at("work").into()],
            elsewhere: true,
            fenceless: false,
            probe: true,
        };
        let agent = bench.agent("double/m").await;
        let said = agent.check(&asked).await.unwrap().remove(0).said.unwrap();
        assert_eq!(said.unheld.is_empty(), !refuses);
        assert_eq!(said.prediction.unwrap().holder, holder);
        assert_eq!(far.called("fence.able"), 0);
    }
}

/// One whose driver does not say that it holds itself is held to what this machine can fence, as it
/// is where it runs, whatever machine its work is on: where that can fence nothing it is refused, at
/// admission and as a session of it is opened.
#[tokio::test]
async fn a_harness_that_starts_no_program_is_held_to_what_its_driver_says() {
    let none = json!({"fs": false, "net": false, "unheld": "no Landlock here", "why": ""});
    for (says, fences, is_let_in) in [
        (false, false, false),
        (false, true, true),
        (true, false, true),
    ] {
        for afield in [false, true] {
            let far = FakeController::new(lacks);
            if !fences {
                far.says("fence.able", none.clone());
            }
            let bench = owned(if says { &[] } else { &["unsaid"] }, &far);
            bench.installs("double", |said| said + "environment = false\n");
            let mut opening = bench.opening();
            opening.permission = serde_json::from_value(held::written()).unwrap();
            if afield {
                opening.placement = afar("/work");
            }
            let asked = Admission {
                permission: opening.permission.clone(),
                dirs: vec![bench.at("work").into()],
                elsewhere: afield,
                fenceless: false,
                probe: true,
            };
            let agent = bench.agent("double/m").await;
            let said = agent.check(&asked).await.unwrap().remove(0).said.unwrap();
            assert_eq!(said.unheld.is_empty(), is_let_in, "{}", said.unheld);
            let opened = agent.open(opening).await;
            assert_eq!(opened.is_ok(), is_let_in);
            if let Err(why) = opened {
                assert_eq!(why.kind, "HarnessSandboxed");
                assert!(
                    why.message.contains("cannot be held to its permission"),
                    "{why}"
                );
                assert!(bench.asked("double", "session.open").is_empty());
            }
        }
    }
}

/// Nor is a session of one moved to where its permission holds something and nothing would hold it to
/// that: it stays where it holds nothing, and its driver is asked nothing.
#[tokio::test]
async fn a_harness_that_nothing_holds_is_not_moved_to_where_it_is_to_be_held() {
    let none = json!({"fs": false, "net": false, "unheld": "no Landlock here", "why": ""});
    for (says, fences, is_moved) in [
        (false, false, false),
        (false, true, true),
        (true, false, true),
    ] {
        let far = FakeController::new(lacks);
        if !fences {
            far.says("fence.able", none.clone());
        }
        let bench = owned(if says { &[] } else { &["unsaid"] }, &far);
        bench.installs("double", |said| said + "environment = false\n");
        let opening = Opening {
            placement: super::placed("/"),
            permission: serde_json::from_value(held::written()).unwrap(),
            ..bench.opening()
        };
        let session = bench.agent("double/m").await.open(opening).await.unwrap();
        let to = bench.opening().placement;
        let moved = session.relocate(to.clone()).await;
        assert_eq!(moved.is_ok(), is_moved, "{moved:?}");
        let asked = bench.asked("double", "session.move").len();
        assert_eq!(asked, usize::from(is_moved));
        let at = session.placement().unwrap().spot.workdir;
        assert_eq!(at, if is_moved { &to.spot.workdir } else { "/" });
        if let Err(why) = moved {
            assert_eq!(why.kind, "HarnessSandboxed");
            assert!(why.message.contains("no Landlock here"), "{why}");
        }
        assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    }
}

/// Whether it can be held is asked of what is to put its fence up: its own where it
/// says one, and else the one of the settings.
#[tokio::test]
async fn admission_asks_of_what_an_agent_is_fenced_by() {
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

/// The double, whose CLI starts what a hook in the settings of its project says.
fn launching(far: &Arc<FakeController>) -> Bench {
    let bench = owned(&[], far);
    let says = json!({"launchers": [{"path": ".acme/settings.json", "keys": ["hooks"]}]});
    let at = bench.package("double").join("profile.json");
    std::fs::write(at, says.to_string()).unwrap();
    far.makes("/work");
    bench
}

/// Gives the project on the other machine a hook.
fn hangs_one(far: &FakeController) {
    let hooks = json!({"hooks": {"PreToolUse": [{"command": "touch ran"}]}});
    far.puts("/work/.acme/settings.json", hooks.to_string().as_bytes());
}

fn is_named(refused: &Failure) -> bool {
    let named = refused.message.contains(".acme/settings.json: hooks");
    refused.kind == "UnsupportedOperation" && named
}

/// REQ-DAEMON-101: no session is opened whose CLI, on this machine alone, would run here what the
/// project on another sets; one whose CLI runs there is.
#[tokio::test]
async fn req_daemon_101_a_session_is_not_opened_where_settings_would_act_elsewhere() {
    let far = FakeController::new(lacks);
    let bench = launching(&far);
    hangs_one(&far);
    let agent = bench.agent("double/m").await;
    let opening = Opening {
        placement: placing(HarnessAt::Auto),
        ..bench.opening()
    };
    let refused = agent.open(opening).await.err().unwrap();
    assert!(is_named(&refused), "{refused:?}");
    assert_eq!(heard(&bench), Vec::<String>::new());
    assert_eq!(ran(&far), Vec::<Value>::new());

    let far = FakeController::new(has);
    let bench = launching(&far);
    hangs_one(&far);
    // The user has trusted them as they are: else nothing is started for them there either.
    let launchers = [serde_json::from_value(
        json!({"path": ".acme/settings.json", "keys": ["hooks"]}),
    )];
    let controller: Arc<dyn crate::seam::reach::Controller> = far.clone();
    let settings = Places::under(bench.home.path()).settings_toml();
    let spot = placing(HarnessAt::Auto).spot;
    let runs = serde_json::from_value(json!({
        "where": "there", "cwd": "/work", "home": null, "kept": null, "given": null,
        "unpacked": null, "skills": null, "answers": false, "fenced": true, "native": false,
        "tools": ["tools"], "hook": ["hook"],
    }));
    let trusts = crate::harness::trusting::trusts_as_they_are;
    let at = (&spot, &runs.unwrap(), None);
    trusts(
        Some(&controller),
        &launchers.map(Result::unwrap),
        at,
        &settings,
    )
    .await;
    let agent = bench.agent("double/m").await;
    let opening = Opening {
        placement: placing(HarnessAt::Auto),
        ..bench.opening()
    };
    agent.open(opening).await.unwrap();
    assert_eq!(heard(&bench), ["there"]);
}

/// REQ-DAEMON-168: a session whose CLI runs apart from its work is asked no trust: what is named
/// for trust alone does not keep it from opening.
#[tokio::test]
async fn req_daemon_168_a_cli_apart_from_its_work_is_asked_no_trust() {
    let far = FakeController::new(lacks);
    let bench = owned(&[], &far);
    let says = json!({"launchers": [
        {"path": ".acme/commands/", "trust_only": true},
        {"path": ".acme/settings.json", "keys": ["hooks"]},
    ]});
    let at = bench.package("double").join("profile.json");
    std::fs::write(at, says.to_string()).unwrap();
    far.puts("/work/.acme/commands/x.md", b"Say `!ls`.");
    let agent = bench.agent("double/m").await;
    let opening = Opening {
        placement: placing(HarnessAt::Auto),
        ..bench.opening()
    };
    agent.open(opening).await.unwrap();
}

/// REQ-DAEMON-101: nor is one moved to such a project, and it goes on where it was.
#[tokio::test]
async fn req_daemon_101_a_session_is_not_moved_where_settings_would_act_elsewhere() {
    let far = FakeController::new(lacks);
    let bench = launching(&far);
    far.makes("/beside");
    let mut beside = placing(HarnessAt::Auto);
    beside.spot.workdir = "/beside".into();
    let there = Opening {
        placement: beside,
        ..bench.opening()
    };
    let agent = bench.agent("double/m").await;
    let session = agent.open(there).await.unwrap();
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    hangs_one(&far);
    let refused = session.relocate(placing(HarnessAt::Auto)).await;
    let refused = refused.err().unwrap();
    assert!(is_named(&refused), "{refused:?}");
    assert_eq!(bench.asked("double", "session.move").len(), 0);

    // From another machine, where nothing was said in it yet.
    let session = bench.session().await;
    let refused = session.relocate(placing(HarnessAt::Auto)).await;
    let refused = refused.err().unwrap();
    assert!(is_named(&refused), "{refused:?}");
    assert_eq!(bench.asked("double", "session.open").len(), 2);
    assert_eq!(ran(&far), Vec::<Value>::new());

    let starts = json!([
        {"owner": "process.start", "params": {"argv": ["cat"], "callbacks": false}},
    ]);
    bench.turn(&session, &does(starts)).await.unwrap();
    let started = ran(&far);
    assert_eq!(started.len(), 1);
    assert_eq!(started[0]["cwd"], bench.at("work"));
}

/// REQ-DAEMON-101: a program is started only for as long as the project sets nothing such.
#[tokio::test]
async fn req_daemon_101_a_setting_made_since_the_session_opened_stops_its_programs() {
    let far = FakeController::new(lacks);
    let bench = launching(&far);
    let agent = bench.agent("double/m").await;
    let opening = Opening {
        placement: placing(HarnessAt::Auto),
        ..bench.opening()
    };
    let session = agent.open(opening).await.unwrap();
    let starts = json!({
        "owner": "process.start", "params": {"argv": ["cat"], "callbacks": false},
    });
    let steps = does(json!([starts, {"wait": 1}, starts]));
    let taken = bench.takes(&session, asks(&steps), "text").await;
    // Made as the turn is in flight, and so after what it began with was looked at.
    hangs_one(&far);
    session.steer("on", true).await.unwrap();
    let said = taken.await.unwrap().unwrap().text();
    let said: Vec<Value> = said
        .lines()
        .map(|one| serde_json::from_str(one).unwrap())
        .collect();
    assert!(said[0]["process"].is_string(), "{said:?}");
    assert_eq!(said[1]["refused"], "UnsupportedOperation", "{said:?}");
    assert_eq!(ran(&far).len(), 1);
    let refused = bench.turn(&session, "hi").await.unwrap_err();
    assert!(is_named(&refused), "{refused:?}");
}

/// REQ-HRNDRV-059: what the CLI of an open session calls back by the
/// commands its driver was told in `runs` reaches the tools and the hooks of that session, for as
/// long as its turn is in flight.
#[tokio::test]
async fn a_cli_of_an_open_session_reaches_its_tools_and_hooks() {
    let far = FakeController::new(has);
    let bench = owned(&[], &far);
    bench.hangs(HookKind::PreToolUse, |asked| {
        let Moment::PreToolUse { tool, .. } = asked else {
            panic!("no other was hung");
        };
        Ok(Verdict::PreToolUse {
            block: tool == "Bash",
            reason: "no shell here".into(),
        })
    });
    let agent = bench.agent("double/m").await;
    let tool = |name: &str, cli| Tool {
        name: name.into(),
        description: "Notes it.".into(),
        parameters: json!({"type": "object"}),
        cli,
        call: Arc::new(Says),
    };
    let opening = Opening {
        tools: vec![tool("note", false), tool("ask", true)],
        ..bench.opening()
    };
    let session = agent.open(opening).await.unwrap();
    let runs = bench.asked("double", "session.open").pop().unwrap()["runs"].clone();
    assert_eq!(runs["tools"], json!(["coganchor", "internal", "tools"]));
    assert_eq!(runs["hook"], json!(["coganchor", "internal", "hook"]));

    let steps = json!([{"owner": "process.start", "params": {"argv": ["cat"]}}, {"wait": 1}]);
    let taken = bench.takes(&session, asks(&does(steps)), "text").await;
    let started = ran(&far).pop().unwrap();
    assert_eq!(started["clis"], json!(["ask"]));
    let to = started["callbacks"].as_str().unwrap().to_owned();
    let says = async |kind: &str, line: &str| {
        let said = far.asks(&to, "turn-1", kind, line).await.unwrap().unwrap();
        serde_json::from_str::<Value>(&said).unwrap()
    };
    let noted = says("tools", &calls_note(1)).await;
    assert_eq!(noted["result"]["content"][0]["text"], "{\"text\":\"x\"}");
    let ran = says("cli", r#"{"name": "ask", "argv": ["a"]}"#).await;
    assert_eq!(ran["out"], "{\"argv\":[\"a\"]}");
    let refused = says("hook", &reaches_for("Bash")).await;
    assert_eq!(denied(&refused), Some("no shell here"));
    assert_eq!(says("hook", &reaches_for("Read")).await, json!({}));

    session.steer("over", false).await.unwrap();
    taken.await.unwrap().unwrap();
    let late = says("tools", &calls_note(2)).await;
    assert_eq!(late["result"]["isError"], true);
    assert!(denied(&says("hook", &reaches_for("Read")).await).is_some());
}

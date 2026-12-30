//! Agents, as `-a` spells them and as they are asked for before a run.

use super::*;
use crate::seam::agent::Admission;
use crate::wire::harness::Model;

fn admission() -> Admission {
    Admission {
        permission: Permission {
            preset: Preset::ReadOnly,
            network: false,
            granular: None,
        },
        dirs: vec!["/work".into()],
        elsewhere: true,
        fenceless: false,
        probe: true,
    }
}

async fn refused(bench: &Bench, spec: &str) -> Failure {
    let opened = bench.harnesses().open(spec, How::default()).await;
    opened.err().unwrap()
}

/// REQ-HRNDRV-020: an agent that cannot be configured is refused as it is opened.
#[tokio::test]
async fn req_hrndrv_020_an_agent_is_refused_before_it_runs() {
    let bench = Bench::new();
    let failed = refused(&bench, "double/m:odd").await;
    assert_eq!(failed.kind, "HarnessUnrecoverable");
    assert_eq!(failed.message, "double/m:odd: no such effort");
    assert!(bench.asked("double", "session.open").is_empty());
    let failed = refused(&bench, "nope/m").await;
    assert_eq!(failed.code, Some(400));
    let failed = refused(&bench, "double@work/m").await;
    assert!(failed.message.contains("not implemented yet"), "{failed}");

    let agent = bench.agent("double-alias/m:auto").await;
    let at = (agent.name(), agent.harness(), agent.model(), agent.effort());
    assert_eq!(at, ("Ada", "double", "m", ""));
    assert!(agent.capabilities().contains("steering"));
    assert_eq!(agent.reflective(), ["cli", "mcp"].map(str::to_owned).into());
}

/// REQ-HRNDRV-020: a refusal of its driver names an agent as whoever gave it knows it: by its role,
/// as `-a` spells it.
#[tokio::test]
async fn a_refusal_names_an_agent_by_its_role() {
    let bench = Bench::new();
    let refuses = async |spec: &str, role: &str| {
        let opening = Opening {
            role: role.into(),
            ..bench.opening()
        };
        let why = bench.agent(spec).await.open(opening).await.err().unwrap();
        assert_eq!(why.kind, "HarnessSandboxed");
        why.message
    };
    let no = "cannot put the fence up here";
    let whole = format!("worker=double/unfenced:high: {no}");
    assert_eq!(refuses("double/unfenced:high", "worker").await, whole);
    assert_eq!(refuses("double/unfenced:high", "worker[1]").await, whole);
    assert_eq!(
        refuses("double/unfenced:high", "").await,
        format!("Ada=double/unfenced:high: {no}")
    );

    let session = bench.session().await;
    let failed = bench
        .turn(&session, "fail HarnessError Ada=double/m:high: no")
        .await;
    assert_eq!(why(failed).1, "worker=double/m:high: no");
    let refused = session
        .relocate(placed(&bench.at("unfenced")))
        .await
        .unwrap_err();
    assert_eq!(refused.message, format!("worker=double/m:high: {no}"));
}

/// REQ-HRNDRV-008: its driver is told that it keeps no memory of its own unless it is to, and how
/// the fence of its turns is put up where that is pinned, as it is for a chat.
#[tokio::test]
async fn an_agent_is_opened_with_its_memory_off_and_its_fence_as_it_is_pinned() {
    let bench = Bench::new();
    let told = async |how: How| {
        let agent = bench.harnesses().open("double/m", how).await.unwrap();
        agent.open(bench.opening()).await.unwrap();
        let one = |method: &str| bench.asked("double", method).pop().unwrap()["agent"].clone();
        let of = |said: serde_json::Value| [said["memory"].clone(), said["fence_backend"].clone()];
        assert_eq!(of(one("agent.check")), of(one("session.open")));
        of(one("session.open"))
    };
    assert_eq!(told(How::default()).await, [json!(false), json!(null)]);
    let pinned = How {
        fence: "bwrap".into(),
        memory: true,
        ..How::default()
    };
    assert_eq!(told(pinned).await, [json!(true), json!("bwrap")]);
    let wrong = How {
        fence: "moat".into(),
        ..How::default()
    };
    let agent = bench.harnesses().open("double/m", wrong).await;
    let opened = match agent {
        Ok(agent) => agent.open(bench.opening()).await.map(drop),
        Err(why) => Err(why),
    };
    assert_eq!(opened.unwrap_err().message, "moat puts up no fence.");
}

/// An account is found by its name, and one nobody saved is not run as another.
#[tokio::test]
async fn an_agent_runs_as_its_account() {
    let mut bench = Bench::new();
    bench.means.accounts = Some(Arc::new(Saved));
    let agent = bench.agent("double@work/m").await;
    assert_eq!(agent.provider(), "work");
    let session = agent.open(bench.opening()).await.unwrap();
    let told = &bench.asked("double", "session.open")[0]["agent"]["account"];
    assert_eq!(told["name"], "work");
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    assert_eq!(bench.record.sessions()[0].provider, "work");
    let failed = refused(&bench, "double@gone/m").await;
    let said = "double@gone/m: double has no account called gone.";
    assert_eq!((failed.code, failed.message.as_str()), (Some(400), said));
}

/// REQ-HRNDRV-020: every route a turn may take is asked, and nothing is started for it.
#[tokio::test]
async fn req_hrndrv_020_every_route_is_asked() {
    let here = "double/m:high";
    let mut roots = HashMap::new();
    let steps = [take(here), take("other/refused"), take("gone/x")];
    roots.insert(here, steps.to_vec());
    let bench = Bench::new().walked(Book {
        roots,
        ..Book::default()
    });
    bench.installs("other", |said| said);
    let agent = bench.agent(here).await;
    let said = agent.check(&admission()).await.unwrap();
    let routes: Vec<_> = said.iter().map(|one| one.route.nous.as_str()).collect();
    assert_eq!(routes, [here, "other/refused", "gone/x"]);
    assert!(said[0].said.is_ok());
    assert_eq!(said[1].said.as_ref().unwrap_err().message, "no such model");
    assert_eq!(said[2].said.as_ref().unwrap_err().kind, "HarnessMissing");
    let asked = bench.asked("double", "agent.check").pop().unwrap();
    assert_eq!(
        asked["permission"],
        json!({"preset": "read-only", "network": false})
    );
    assert_eq!(asked["dirs"], json!(["/work"]));
    assert_eq!([&asked["elsewhere"], &asked["probe"]], [true, true]);
    assert!(bench.asked("double", "session.open").is_empty());
}

/// REQ-HRNDRV-020: an agent whose own harness works nowhere has no turn of it work on another
/// machine, and one whose harness does has them all.
#[tokio::test]
async fn a_route_is_asked_where_the_agent_works() {
    let mut roots = HashMap::new();
    for (own, other) in [
        ("double/m:high", "called/m:high"),
        ("called/m:high", "double/m:high"),
    ] {
        roots.insert(own, vec![take(own), take(other)]);
    }
    let bench = Bench::new().walked(Book {
        roots,
        ..Book::default()
    });
    bench.installs("called", |said| said + "environment = false\n");
    for (own, elsewhere) in [("double/m:high", true), ("called/m:high", false)] {
        let agent = bench.agent(own).await;
        agent.check(&admission()).await.unwrap();
        for harness in ["double", "called"] {
            let asked = bench.asked(harness, "agent.check").pop().unwrap();
            assert_eq!(asked["elsewhere"], elsewhere, "{own} at {harness}");
        }
    }
}

/// Adds harnesses of these names by hand, each `run-<name> --acp`, with the driver of their
/// protocol, in place of any added before.
fn adds(bench: &Bench, names: &[&str]) {
    if !bench.package("acp").exists() {
        bench.installs("acp", |said| said);
    }
    let settings = Places::under(bench.home.path()).settings_toml();
    std::fs::create_dir_all(settings.parent().unwrap()).unwrap();
    let mut said = "[clis]\n".to_owned();
    for one in names {
        said += &format!("{one} = [\"run-{one}\", \"--acp\"]\n");
    }
    std::fs::write(settings, said).unwrap();
}

/// A conversation kept of a harness somebody added is of the harness of its protocol, whatever it
/// is called by now; one that says its own name is gone on with too. So its refusals call it.
#[tokio::test]
async fn a_conversation_an_added_harness_kept_is_carried_on() {
    let bench = Bench::new();
    adds(&bench, &["mine", "renamed"]);
    let agent = bench.agent("mine/m").await;
    let session = agent.open(bench.opening()).await.unwrap();
    let unnamed = session
        .keep(Path::new(&bench.at("kept")))
        .await
        .unwrap_err();
    let said = "acp: the session has not been named yet";
    assert_eq!(unnamed.message, said);
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    let kept = session.keep(Path::new(&bench.at("kept"))).await.unwrap();
    assert_eq!(kept.harness, "acp");
    let carries = |harness: &str| Opening {
        carry_on: Some(crate::wire::harness::Kept {
            harness: harness.into(),
            ..kept.clone()
        }),
        ..bench.opening()
    };
    for (by, harness) in [("mine", "acp"), ("mine", "mine"), ("renamed", "acp")] {
        let on = bench.agent(&format!("{by}/m")).await;
        let on = on.open(carries(harness)).await.unwrap();
        let told = bench.asked("acp", "session.open").pop().unwrap();
        // Its driver knows it by the name it was added under.
        assert_eq!(told["carry_on"]["harness"], by);
        assert_eq!(told["carry_on"]["id"], json!(kept.id));
        assert_eq!(bench.turn(&on, "echo b").await, text("b"));
    }
    let refused = agent.open(carries("claude")).await.err().unwrap();
    let said = "acp cannot carry on a conversation claude kept";
    assert_eq!(refused.message, said);

    let mut far = Opening {
        fork_of: Some(session),
        ..bench.opening()
    };
    far.placement.wire.provider = "far".into();
    let refused = agent.open(far).await.err().unwrap();
    let said = "acp cannot fork a session onto another machine";
    assert_eq!(refused.message, said);

    bench.serving("acp", "[]");
    let agent = bench.agent("renamed/m").await;
    let session = agent.open(bench.opening()).await.unwrap();
    let refused = session.steer("a", true).await.unwrap_err();
    assert_eq!(refused.message, "acp cannot be steered");
}

/// An agent of a harness somebody added goes on with it as it was opened, though it is taken out of
/// the settings, or those cannot be read, while a session is had.
#[tokio::test]
async fn an_added_harness_taken_away_is_gone_on_with() {
    let bench = Bench::new();
    adds(&bench, &["mine"]);
    let agent = bench.agent("mine/m").await;
    let session = agent.open(bench.opening()).await.unwrap();
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    adds(&bench, &["renamed"]);
    assert_eq!(bench.turn(&session, "echo b").await, text("b"));
    let settings = Places::under(bench.home.path()).settings_toml();
    std::fs::write(settings, "[clis").unwrap();
    assert_eq!(bench.turn(&session, "echo c").await, text("c"));
    assert_eq!(bench.asked("acp", "session.open").len(), 1);
}

/// A harness somebody added is run by the driver of its protocol, with the command they gave.
#[tokio::test]
async fn an_added_harness_is_driven_by_its_protocol() {
    let bench = Bench::new();
    adds(&bench, &["mine"]);
    let agent = bench.agent("mine/m").await;
    assert_eq!((agent.harness(), agent.cli()), ("acp", "mine"));
    let session = agent.open(bench.opening()).await.unwrap();
    let told = &bench.asked("acp", "session.open")[0]["agent"];
    assert_eq!(told["harness"], "mine");
    assert_eq!(told["command"], json!(["run-mine", "--acp"]));
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    assert_eq!(bench.record.sessions()[0].backend, "mine");

    // Asked of before any agent is opened, it is the same.
    let asked = Asking {
        name: "coder".into(),
        harness: "mine".into(),
        model: "m".into(),
        effort: String::new(),
        account: None,
        strictness: crate::wire::harness::Strictness::Off,
        permission: bench.opening().permission,
        dirs: Vec::new(),
        elsewhere: false,
        fenceless: false,
        probe: false,
    };
    bench.harnesses().check(asked).await.unwrap();
    let checked = &bench.asked("acp", "agent.check").pop().unwrap()["agent"];
    assert_eq!(checked["harness"], "mine");
    assert_eq!(checked["command"], json!(["run-mine", "--acp"]));
}

/// REQ-HRNDRV-026: a harness is told the models its account was last offered, which a refusal of
/// one is explained by.
#[tokio::test]
async fn req_hrndrv_026_a_model_refused_is_told_by_the_list() {
    let mut bench = Bench::new();
    let model: Model = serde_json::from_value(json!({"name": "k", "efforts": []})).unwrap();
    bench.means.models = Some(Arc::new(Offers(Offered {
        models: vec![model],
        asked: "2026-09-09".into(),
    })));
    let session = bench.session().await;
    let told = &bench.asked("double", "session.open")[0]["agent"]["offered"];
    assert_eq!(told[0]["name"], "k");
    let asked = does(json!([failing("unlisted")]));
    let failed = bench.turn(&session, &asked).await.unwrap_err();
    let fix = failed.fields["fix"].as_str().unwrap();
    let said = "it is not among the 1 models this account was last offered (asked 2026-09-09)";
    assert!(fix.starts_with(said), "{fix}");
}

/// A driver that will not say hello, or says it in no words of the contract, leaves no process
/// behind, whatever it does as its input ends; nor does one nobody waits for any more.
#[tokio::test]
async fn a_driver_that_refuses_hello_is_ended() {
    let bench = Bench::new();
    let error = json!({"error": {
        "code": 409, "message": "not today", "data": {"kind": "HarnessUnrecoverable"},
    }});
    let answers = [
        ("rude", Some(error), "rude/m: not today"),
        (
            "odd",
            Some(json!({"result": {"protocol": "9"}})),
            "odd/m: The driver's driver.hello",
        ),
        ("mute", None, ""),
    ];
    for (id, answer, said) in answers {
        bench.installs(id, |said| said);
        let stays = r#"
import json, os, pathlib, sys, time
pathlib.Path(__file__).with_name("pid").write_text(str(os.getpid()))
line = json.loads(sys.stdin.readline())
if answer := json.loads(ANSWER):
    print(json.dumps({"jsonrpc": "2.0", "id": line["id"], **answer}), flush=True)
while True:
    time.sleep(1)
"#;
        let answers = json!(answer).to_string();
        let stays = stays.replace("ANSWER", &format!("{answers:?}"));
        std::fs::write(bench.package(id).join("harness_driver.py"), stays).unwrap();
        let at = bench.package(id).join("pid");
        let pid = || std::fs::read_to_string(&at).ok()?.parse::<i32>().ok();
        if answer.is_some() {
            let failed = refused(&bench, &format!("{id}/m")).await;
            assert!(failed.message.starts_with(said), "{}", failed.message);
        } else {
            tokio::select! {
                _ = refused(&bench, "mute/m") => panic!("it said nothing"),
                () = waited("process", || pid().is_some()) => {}
            }
        }
        let pid = pid().unwrap();
        // Well before a process whose input ended is taken for one that stays.
        let ended = async {
            // SAFETY: a plain system call, which signals nothing.
            while unsafe { libc::kill(pid, 0) } == 0 {
                tokio::time::sleep(Duration::from_millis(5)).await;
            }
        };
        let ended = tokio::time::timeout(Duration::from_secs(10), ended).await;
        ended.unwrap_or_else(|_| panic!("{id} is still there"));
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
    let about = lock(&bench.heard.about).clone();
    let counted: Vec<_> = about.into_iter().map(|one| one.counts).collect();
    assert_eq!(
        counted,
        [vec![], vec!["input".to_owned(), "output".to_owned()]]
    );
}

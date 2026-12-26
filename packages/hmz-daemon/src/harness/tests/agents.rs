//! Agents, as `-a` spells them and as they are asked for before a run.

use super::*;
use crate::seam::agent::Admission;
use hmz_wire::harness::Model;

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

/// A harness somebody added is run by the driver of its protocol, with the command they gave.
#[tokio::test]
async fn an_added_harness_is_driven_by_its_protocol() {
    let bench = Bench::new();
    bench.installs("acp", |said| said);
    let places = Places::under(bench.home.path());
    std::fs::create_dir_all(places.settings_toml().parent().unwrap()).unwrap();
    std::fs::write(
        places.settings_toml(),
        "[clis]\nmine = [\"my-agent\", \"--acp\"]\n",
    )
    .unwrap();
    let agent = bench.agent("mine/m").await;
    assert_eq!(agent.harness(), "mine");
    let session = agent.open(bench.opening()).await.unwrap();
    let told = &bench.asked("acp", "session.open")[0]["agent"];
    assert_eq!(told["harness"], "mine");
    assert_eq!(told["command"], json!(["my-agent", "--acp"]));
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    assert_eq!(bench.record.sessions()[0].backend, "mine");

    // Asked of before any agent is opened, it is the same.
    let asked = Asking {
        harness: "mine".into(),
        model: "m".into(),
        effort: String::new(),
        account: None,
        strictness: hmz_wire::harness::Strictness::Off,
        permission: bench.opening().permission,
        dirs: Vec::new(),
        elsewhere: false,
        fenceless: false,
        probe: false,
    };
    bench.harnesses().check(asked).await.unwrap();
    let checked = &bench.asked("acp", "agent.check").pop().unwrap()["agent"];
    assert_eq!(checked["harness"], "mine");
    assert_eq!(checked["command"], json!(["my-agent", "--acp"]));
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
/// behind.
#[tokio::test]
async fn a_driver_that_refuses_hello_is_ended() {
    let bench = Bench::new();
    let error = json!({"error": {
        "code": 409, "message": "not today", "data": {"kind": "HarnessUnrecoverable"},
    }});
    let answers = [
        ("rude", error, "rude/m: not today"),
        (
            "odd",
            json!({"result": {"protocol": "9"}}),
            "odd/m: The driver's driver.hello",
        ),
    ];
    for (id, answer, said) in answers {
        bench.installs(id, |said| said);
        let refuses = r#"
import json, os, pathlib, sys
pathlib.Path(__file__).with_name("pid").write_text(str(os.getpid()))
for line in sys.stdin:
    answer = json.loads(ANSWER)
    print(json.dumps({"jsonrpc": "2.0", "id": json.loads(line)["id"], **answer}), flush=True)
"#;
        let refuses = refuses.replace("ANSWER", &format!("{:?}", answer.to_string()));
        std::fs::write(bench.package(id).join("harness_driver.py"), refuses).unwrap();
        let failed = refused(&bench, &format!("{id}/m")).await;
        assert!(failed.message.starts_with(said), "{}", failed.message);
        let pid = std::fs::read_to_string(bench.package(id).join("pid")).unwrap();
        let pid: i32 = pid.parse().unwrap();
        // SAFETY: a plain system call, which signals nothing.
        waited("end of its process", || unsafe { libc::kill(pid, 0) } == -1).await;
    }
}

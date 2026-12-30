//! What an epic is refused with before its host is asked to start it.

use std::path::Path;
use std::sync::atomic::Ordering;

use serde_json::{Map, Value, json};

use super::admission::{Admission, Grounds, check};
use super::bench::{SHOWN, SIGNED, flow};
use super::doubles::Own;
use super::drivers::Machines;
use super::roles::Binding;
use super::stage::bench;
use super::starting::checks;
use crate::epic::under;
use crate::places::Places;
use crate::session::lock;

const SETTINGS: &str = r#"
strict_cost_caps = "accounted"
[machines.ssh.gpu-box]
host = "gpu.example"
[backup]
targets = [{name = "b1", url = "x"}]
"#;

struct Home {
    root: tempfile::TempDir,
    places: Places,
    grounds: Grounds,
    bench: std::sync::Arc<super::bench::Bench>,
}

impl Home {
    fn new() -> Self {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(&root.path().canonicalize().unwrap());
        let at = places.settings_toml();
        std::fs::create_dir_all(at.parent().unwrap()).unwrap();
        std::fs::write(at, SETTINGS).unwrap();
        let bench = bench();
        let grounds = bench.grounds(&places);
        Self {
            root,
            places,
            grounds,
            bench,
        }
    }

    fn work(&self) -> &Path {
        self.root.path()
    }
}

/// A start of the flow `one` that nothing is wrong with, but for `more`.
fn said(more: Value) -> Map<String, Value> {
    let mut said = json!({
        "flow": "one", "agents": {"coder": "claude/opus:high"}, "budget": {"cost": 5},
    });
    let all = said.as_object_mut().unwrap();
    all.extend(more.as_object().unwrap().clone());
    all.clone()
}

/// What `flows.check` answers, all but what the flow declares.
#[tokio::test]
async fn a_check_says_what_an_epic_would_be() {
    let home = Home::new();
    let told = SETTINGS.replace("\"accounted\"", "false");
    std::fs::write(home.places.settings_toml(), told).unwrap();
    let given = said(json!({"flow": "many", "agents": {
        "lead": "claude/opus:high", "crew": ["codex/x:low", "fast"],
    }, "backup": ["b1", "b1"]}));
    let (mut answer, admission) = check(&home.grounds, home.work(), &given).await.unwrap();
    let names = answer.shift_remove("names").unwrap();
    let names = names.as_object().unwrap();
    assert_eq!(
        names.keys().collect::<Vec<_>>(),
        ["lead", "crew[0]", "crew[1]"]
    );
    assert!(names.values().all(|one| !one.as_str().unwrap().is_empty()));
    let route = |route: &str, holder: &str| json!({"route": route, "holder": holder});
    assert_eq!(
        Value::Object(answer),
        json!({
            "flow": "many", "ref": "team/many:F",
            "budget": {"duration": null, "cost": 5.0, "output_tokens": null, "graceful": true},
            "backup": ["b1"],
            "unreadable": "nobody lists a price for codex/x:low (via crew[0]), so cost=5 cannot \
                           stop what it spends",
            "strict_cost_caps": {"on": false, "by": "settings", "accounted": false},
            "holders": {
                "lead": [route("claude/opus:high (via lead)", "native")],
                "crew[0]": [route("codex/x:low (via crew[0])", "start")],
                "crew[1]": [
                    route("claude/opus:high (via crew[1]=fast)", "native"),
                    route("codex/m (via crew[1]=fast)", "start"),
                ],
            },
        })
    );
    assert_eq!(admission.declared().1.name, "many");
    // Neither this machine nor any other was asked anything, and no price list was fetched.
    assert!(lock(&home.bench.asked).iter().all(|one| !one.probe));
    let fetched = &home.bench.fetched;
    assert!(fetched.iter().all(|one| one.load(Ordering::Relaxed) == 0));
}

/// REQ-DAEMON-010: `flow_env` is read as `-e` spells one, and refused with 400 by both.
#[tokio::test]
async fn a_malformed_flow_env_is_a_bad_request() {
    let home = Home::new();
    for given in [
        json!("://invalid"),
        json!("nope/x"),
        json!("ssh@ghost"),
        json!(3),
    ] {
        let given = said(json!({"flow_env": given}));
        let why = checks(&home.grounds, home.work(), &given)
            .await
            .unwrap_err();
        assert_eq!(why.code, 400, "{}", why.message);
        // One whose host is to refuse everything of it is told so of its flow_env first.
        let unnamed = json!({"flow": "", "flow_env": given["flow_env"]});
        let unnamed = unnamed.as_object().unwrap();
        assert_eq!(
            checks(&home.grounds, home.work(), unnamed)
                .await
                .unwrap_err()
                .code,
            400
        );
        if given["flow_env"].is_string() {
            let why = check(&home.grounds, home.work(), &given)
                .await
                .err()
                .unwrap();
            assert_eq!(why.code, 400);
        }
    }
    for given in [json!("ssh@gpu-box/srv/work"), json!(""), Value::Null] {
        let given = said(json!({"flow_env": given}));
        assert_eq!(checks(&home.grounds, home.work(), &given).await, Ok(None));
    }
}

/// What a start is refused with is what a check of it is, as a conflict.
#[tokio::test]
async fn a_start_is_refused_as_its_check_is() {
    let home = Home::new();
    for (given, data) in [
        (json!({"agents": {}}), false),
        (json!({"budget": null}), false),
        (json!({"flow": "ghost"}), false),
        (json!({"resume": true}), false),
        (json!({"backup": ["ghost"]}), false),
        (json!({"agents": {"coder": "codex/x"}}), false),
        // With every role's holders, for a client to see them all.
        (json!({"agents": {"coder": "claude/refuses"}}), true),
    ] {
        let given = said(given);
        let bad = check(&home.grounds, home.work(), &given)
            .await
            .err()
            .unwrap();
        let no = checks(&home.grounds, home.work(), &given)
            .await
            .unwrap_err();
        assert_eq!((bad.code, no.code), (400, 409), "{}", bad.message);
        assert_eq!((&bad.message, &bad.data), (&no.message, &no.data));
        assert_eq!(bad.data.is_some_and(|one| one["holders"].is_object()), data);
    }
}

/// REQ-DAEMON-029: an epic that saved nothing is refused apart from one that cannot be read,
/// which is not known to be refused at all.
#[tokio::test]
async fn an_epic_to_pick_up_is_refused_with_what_it_is() {
    let home = Home::new();
    let work = home.work().canonicalize().unwrap();
    let epic = under(&home.places.epics_dir(), &work).join("one");
    std::fs::create_dir_all(&epic).unwrap();
    let began = json!({
        "event": "began", "flow": "many", "ref": "team/many:F", "workspace": work,
        "resumable": true, "cost_accounting": 4, "picked_up": "",
    });
    let ended = json!({"event": "ended", "how": "stopped"});
    std::fs::write(epic.join("epic.jsonl"), format!("{began}\n{ended}\n")).unwrap();
    std::fs::write(epic.join("resume.jsonl"), "{\"t\":\"journal\",\"v\":1}\n").unwrap();
    let given = said(json!({
        "flow": "many", "resume": "one", "agents": {"lead": "claude/opus", "crew": "claude/opus"},
    }));
    let no = checks(&home.grounds, &work, &given).await.unwrap_err();
    assert_eq!((no.code, no.data), (409, Some(json!({"unsaved": true}))));

    // One whose lock for picking up cannot be held says so, and is no reason to start afresh.
    let lock = epic.parent().unwrap().join(".picking");
    std::fs::remove_file(&lock).unwrap();
    std::fs::create_dir(&lock).unwrap();
    let no = checks(&home.grounds, &work, &given).await.unwrap_err();
    assert_eq!((no.code, no.data), (409, None));
    let says = no.message.starts_with("one cannot be resumed: ");
    assert!(
        says && no.message.contains("cannot be opened"),
        "{}",
        no.message
    );
    std::fs::remove_dir(&lock).unwrap();

    std::fs::write(epic.join("epic.jsonl"), "{\"event\":\n").unwrap();
    for no in [
        checks(&home.grounds, &work, &given).await.unwrap_err(),
        check(&home.grounds, &work, &given).await.err().unwrap(),
    ] {
        assert_eq!((no.code, no.data), (503, Some(json!({"unreadable": true}))));
    }
    // Both files are as they were.
    assert_eq!(
        std::fs::read(epic.join("epic.jsonl")).unwrap(),
        b"{\"event\":\n"
    );
}

/// Each of the agents a role of several is given is held to what the role asks, and one that has
/// no shell may have a role whose tools need none.
#[tokio::test]
async fn every_agent_of_a_role_is_held_to_what_it_asks() {
    let tool = |mode: &str| json!([{"name": "t", "about": "", "mode": mode}]);
    let of = |more: &Value| {
        let mut spec = bench().flows[1].clone();
        spec.agents.retain(|one| one.name == "crew");
        let mut role = serde_json::to_value(&spec.agents[0]).unwrap();
        let more = more.as_object().unwrap().clone();
        role.as_object_mut().unwrap().extend(more);
        spec.agents = vec![serde_json::from_value(role).unwrap()];
        spec
    };
    let home = Home::new();
    let given = async |more: &Value, all: [&str; 2]| {
        let binding = Binding {
            workspace: home.work(),
            named: "many",
            spec: &of(more),
            drivers: &Own,
            book: &home.bench.book,
            accounts: &*home.bench,
            machines: &Machines::default(),
        };
        let agents = json!({"crew": all});
        binding.agents(agents.as_object().unwrap()).await
    };
    for (more, good, bad, says) in [
        (
            json!({"harness": "claude"}),
            "claude/m",
            "codex/m",
            "requires claude",
        ),
        (
            json!({"capabilities": ["ForkAgentMixin"]}),
            "litellm/m",
            "agy/m",
            "needs ForkAgentMixin",
        ),
        (
            json!({"tools": tool("cli")}),
            "agy/m",
            "litellm/m",
            "has no shell",
        ),
    ] {
        given(&more, [good, good]).await.unwrap();
        for all in [[good, bad], [bad, good]] {
            let why = given(&more, all).await.unwrap_err();
            assert_eq!(why.code, Some(409));
            assert!(why.message.contains(says), "{why}");
        }
    }
    given(&json!({"tools": tool("mcp")}), ["litellm/m", "claude/m"])
        .await
        .unwrap();
}

/// A flow kept on another machine is left to the host to check, once it has fetched it.
#[tokio::test]
async fn what_is_not_here_is_checked_by_the_host() {
    let home = Home::new();
    let given = said(json!({"flow": "git+https://example.com/f"}));
    assert_eq!(checks(&home.grounds, home.work(), &given).await, Ok(None));
    let no = check(&home.grounds, home.work(), &given)
        .await
        .err()
        .unwrap();
    assert_eq!(
        (no.code, no.message.as_str()),
        (
            400,
            "git+https://example.com/f is fetched from another machine; check it once fetched."
        )
    );
    let signed = |more: Value| {
        let mut given = said(more);
        given.insert("flow".into(), json!(format!("{SIGNED}one")));
        given
    };
    let no = check(&home.grounds, home.work(), &signed(json!({}))).await;
    let is_there = "is fetched from another machine; check it once fetched.";
    let no = no.err().unwrap().message;
    assert_eq!(no, format!("{SHOWN}one {is_there}"));
    // Nor is it remembered, not being on offer.
    let given = signed(json!({"remember": true}));
    let no = checks(&home.grounds, home.work(), &given).await;
    let no = no.unwrap_err().message;
    assert_eq!(no, format!("{SHOWN}one is not a flow on offer here."));
    assert!(lock(&home.bench.asked).is_empty());
    // Nor is one naming no flow checked at all.
    let none = checks(&home.grounds, home.work(), &Map::new()).await;
    assert_eq!(none, Ok(None));
}

/// What is to be remembered is checked with the start, and written by whoever took it.
#[tokio::test]
async fn a_start_is_remembered_where_it_is_asked_to_be() {
    let home = Home::new();
    let given = said(json!({"remember": true}));
    let before = std::fs::read(home.places.settings_toml()).unwrap();
    let setup = checks(&home.grounds, home.work(), &given).await.unwrap();
    assert!(setup.is_some());
    assert_eq!(std::fs::read(home.places.settings_toml()).unwrap(), before);
    for more in [
        json!({"remember": false}),
        json!({"remember": "yes"}),
        json!({}),
    ] {
        let setup = checks(&home.grounds, home.work(), &said(more)).await;
        assert_eq!(setup, Ok(None));
    }
}

/// REQ-DAEMON-024: settings that cannot be read are nothing set, but where what they say of the
/// start has to be known: whether its cost limit is held strictly, and what it would write.
#[tokio::test]
async fn settings_nobody_can_read_stand_in_the_way_of_what_needs_them() {
    let home = Home::new();
    let at = home.places.settings_toml();
    let broken = format!("{SETTINGS}\nno line of TOML\n");
    std::fs::write(&at, &broken).unwrap();
    let start = async |more| checks(&home.grounds, home.work(), &said(more)).await;
    for budget in [json!({"duration": 60}), json!({"cost": "inf"})] {
        assert_eq!(start(json!({"budget": budget})).await, Ok(None));
    }
    // What is wrong with it is said as ever.
    let why = start(json!({"flow": "ghost"})).await.unwrap_err();
    assert_eq!(why.message, "there is no flow ghost");
    let why = start(json!({"flow_env": "ssh@gpu-box"})).await.unwrap_err();
    assert_eq!(why.code, 400);

    let why = start(json!({})).await.unwrap_err();
    assert_eq!(why.code, 409);
    let named = at.to_string_lossy();
    assert!(
        why.message.contains(&*named) && why.message.contains("strict"),
        "{}",
        why.message
    );
    let why = start(json!({"budget": {"duration": 60}, "remember": true}));
    assert!(why.await.unwrap_err().message.contains(&*named));
    assert_eq!(std::fs::read_to_string(&at).unwrap(), broken);
}

/// A run is refused with its flow named without what signs in to where it is. What finds the flow,
/// and what is told and kept of it, is the name as it was given.
#[tokio::test]
async fn a_refusal_shows_no_sign_in_of_the_flow() {
    let home = Home::new();
    let golden: Value = serde_json::from_str(include_str!("golden/admitted.json")).unwrap();
    let flows = golden["flows"].as_array().unwrap();
    let there = std::sync::Arc::new(super::bench::Bench {
        flows: flows.iter().map(|one| flow(one.clone())).collect(),
        ..Default::default()
    });
    let grounds = there.grounds(&home.places);
    let lead = "claude/opus";
    for (name, more, says) in [
        ("one", json!({"budget": null}), " requires a budget"),
        ("one", json!({"resume": true}), " does not support resuming"),
        (
            "many",
            json!({"resume": true, "agents": {"lead": lead, "crew": lead}}),
            " has no run to resume here",
        ),
        ("one", json!({"agents": {}}), " needs an agent for 'coder'"),
        (
            "one",
            json!({"agents": {"x": lead}}),
            " has no agent role 'x'",
        ),
        (
            "one",
            json!({"agents": {"person": lead}}),
            ": 'person' is assigned",
        ),
        (
            "one",
            json!({"agents": {"coder": [lead, lead]}}),
            ": duplicate agent role 'coder'",
        ),
        (
            "one",
            json!({"agents": {"coder": [lead]}}),
            ": 'coder' expects a single",
        ),
        (
            "many",
            json!({"agents": {"lead": "codex/x", "crew": lead}}),
            ": 'lead' requires claude",
        ),
        (
            "one",
            json!({"agents": {"coder": "claude@ghost/opus"}}),
            ": 'coder' names no claude account",
        ),
        ("able", json!({"agents": {"a": "agy/m"}}), ": 'a' needs "),
        (
            "put",
            json!({"agents": {}, "envs": {}}),
            " needs an environment for",
        ),
        (
            "put",
            json!({"agents": {}, "envs": {"x": "local/tmp"}}),
            " has no environment role 'x'",
        ),
        (
            "put",
            json!({"agents": {}, "envs": {"far": "local/tmp"}}),
            ": 'far' is typed as ssh's own",
        ),
        (
            "put",
            json!({"agents": {}, "flow_env": "docker/x"}),
            ": flow_env is typed as ssh's own",
        ),
        (
            "one",
            json!({"agents": {"coder": "claude/refuses"}}),
            ": 'coder': it refuses this",
        ),
    ] {
        let mut given = said(more);
        given.insert("flow".into(), json!(format!("{SIGNED}{name}")));
        let no = match Admission::new(grounds.clone(), home.work(), given).await {
            Ok(admission) => admission.check().await.expect_err("it is refused"),
            Err(no) => no,
        };
        let shown = format!("{SHOWN}{name}{says}");
        assert!(no.message.starts_with(&shown), "{shown}: {no}");
        assert!(!no.message.contains("TOKEN"), "{no}");
    }
    let named = format!("{SIGNED}one");
    let mut given = said(json!({}));
    given.insert("flow".into(), json!(named));
    let admission = Admission::new(grounds.clone(), home.work(), given).await;
    let answer = admission.unwrap().check().await.unwrap();
    assert_eq!(answer["flow"], named);
}

//! Epics as a host starts, stops and ends them.

use std::sync::Arc;
use std::sync::atomic::Ordering;
use std::time::Duration;

use crate::wire::env::Owner;
use crate::wire::harness::{Permission, Preset, Strictness};
use serde_json::{Value, json};

use super::stage::{Client, House};
use crate::envs::Environments;
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::agent::{AgentDriver, HookTable, Opening, Said};
use crate::seam::fake::{FakeAgent, FakeRecord, placed};
use crate::seam::reach::Envs;
use crate::seam::run::{Derived, HeldEnv, Outcome, Running};
use crate::session::lock;

const STRICT: &str = "strict_cost_caps = true\n";

async fn eventually(what: &str, met: impl Fn() -> bool) {
    for _ in 0..2000 {
        if met() {
            return;
        }
        tokio::time::sleep(Duration::from_millis(5)).await;
    }
    panic!("not so in time: {what}");
}

fn runs(house: &House, at: usize) -> bool {
    lock(&house.run(at).asked).first() == Some(&"run")
}

async fn status(client: &Client) -> Value {
    Value::Object(client.asks(json!({"do": "status"})).await.unwrap())
}

/// The environments of an epic are listed as it says they came to be: one derived from another is
/// no root of its own, and none that is asked for by its role from outside.
#[tokio::test]
async fn an_epics_derived_environments_are_told_from_its_roots() {
    let house = House::new("", "", true);
    let client = house.attaches();
    client.starts(json!({})).await.unwrap();
    eventually("it runs", || lock(&house.run(0).told).is_some()).await;
    let root = tempfile::tempdir().unwrap();
    let owner = Owner {
        pid: std::process::id().into(),
        started: String::new(),
        run: None,
    };
    let envs = Environments::new(Places::under(root.path()), owner, None);
    let here = format!("local/{}", root.path().display());
    let held = async |id: &str, chain: &str, parent: Option<&str>| HeldEnv {
        id: id.to_owned(),
        role: "repo".to_owned(),
        driver: envs.open(&here).await.unwrap(),
        derived: Derived {
            chain: chain.to_owned(),
            parent: parent.map(str::to_owned),
            ..Derived::default()
        },
    };
    let all = vec![
        held("e1", "local@x", None).await,
        held("e2", "local@x#subdir(a)", Some("local@x")).await,
    ];
    *lock(&house.run(0).held) = all;
    let told = lock(&house.run(0).told).clone().unwrap();
    told.changed();
    let mut late = house.attaches();
    let envs = late.hears("envs").await["envs"].clone();
    assert_eq!(envs[1]["parent"], envs[0]["id"], "{envs}");
    assert_eq!(envs[1]["chain"], "repo#subdir(a)");
    let asks = json!({"do": "hosts.env.list"});
    let outside = house.host.env(asks.as_object().unwrap().clone()).await;
    let outside = outside.unwrap()["envs"].as_array().unwrap().len();
    assert_eq!(outside, 1);
}

/// REQ-DAEMON-005: an epic starting or going refuses another start, and goes on as it was; one
/// stopping does not.
#[tokio::test]
async fn a_host_takes_one_epic_at_a_time() {
    let house = House::new("", "", false);
    let (mut one, two) = (house.attaches(), house.attaches());
    house
        .stage
        .may
        .forget_permits(tokio::sync::Semaphore::MAX_PERMITS);
    let (first, second) = tokio::join!(one.starts(json!({"attempt": "a1"})), async {
        eventually("the first is starting", || !house.host.is_idle()).await;
        while status(&two).await["starting"] == json!([]) {
            tokio::task::yield_now().await;
        }
        assert_eq!(status(&two).await["starting"], json!(["a1"]));
        let said = two.starts(json!({"attempt": "a2"})).await;
        house.stage.may.add_permits(8);
        said
    });
    assert_eq!(second.unwrap_err().why, "a flow is already starting");
    assert_eq!(
        Value::Object(first.unwrap()),
        json!({"run": 1, "attempt": "a1"})
    );
    let no = two.starts(json!({})).await.unwrap_err();
    // Told no code, the daemon answers 409.
    assert_eq!(
        (no.code, no.why.as_str()),
        (None, "a flow is already running")
    );
    assert_eq!(one.hears("started").await["run"], 1);
    let now = status(&one).await;
    assert_eq!(
        (&now["state"], &now["epic_kind"]),
        (&json!("running"), &json!("flow"))
    );
    assert_eq!((&now["chat"], now.get("turn")), (&json!(""), None));
    assert_eq!(lock(&house.stage.loaded).len(), 1);

    eventually("it runs", || runs(&house, 0)).await;
    one.asks(json!({"do": "stop"})).await.unwrap();
    let started = two.starts(json!({})).await.unwrap();
    assert_eq!(started["run"], 2);
    // The first still unwinds behind it, and ends as its own.
    eventually("it runs too", || runs(&house, 1)).await;
    house.run(0).ends(Ok(Outcome::Stopped));
    let ended = one.hears("ended").await;
    assert_eq!(
        (&ended["run"], &ended["how"]),
        (&json!(1), &json!("stopped"))
    );
    assert_eq!(status(&one).await["state"], "running");
}

/// REQ-DAEMON-005: what a host of another kind, or one gone, starts.
#[tokio::test]
async fn a_host_starts_what_its_slot_is_for() {
    let house = House::new("chat:x", "", true);
    let said = house.attaches().starts(json!({})).await.unwrap_err();
    assert_eq!(said.why, "a chat is started with chat.start");

    let house = House::new("exec:x", "", true);
    let mut one = house.attaches();
    one.starts(json!({})).await.unwrap();
    eventually("it runs", || runs(&house, 0)).await;
    house.run(0).ends(Ok(Outcome::Done(Value::Null)));
    one.hears("ended").await;
    let said = one.starts(json!({})).await.unwrap_err();
    assert_eq!(said.why, "an exec host runs one epic");

    let house = House::new("ai:x", "", true);
    let one = house.attaches();
    one.starts(json!({})).await.unwrap();
    assert!(house.run(0).launch.admitted.ai);

    let house = House::new("", "", true);
    let one = house.attaches();
    house.host.detach(&one.id);
    let said = one.starts(json!({})).await.unwrap_err();
    assert_eq!(said.why, "this frontend is not attached");
    let one = house.attaches();
    for (given, why) in [
        (json!({"flow": ""}), "a flow to start is named"),
        (
            json!({"backup": ["b1", 3]}),
            "backup is a list of backup target names",
        ),
        (json!({"flow": "ghost"}), "there is no flow ghost"),
    ] {
        assert_eq!(one.starts(given).await.unwrap_err().why, why);
    }
    assert!(house.stage.loaded.lock().unwrap().is_empty());
}

/// A host closed while a flow is asked or loads starts nothing of it, and says that it has closed.
#[tokio::test]
async fn a_host_closed_meanwhile_starts_nothing() {
    for at_once in [true, false] {
        let house = House::new("", "", true);
        let one = house.attaches();
        house
            .stage
            .may
            .forget_permits(tokio::sync::Semaphore::MAX_PERMITS);
        let (said, ()) = tokio::join!(one.starts(json!({"attempt": "a"})), async {
            if at_once {
                assert!(!house.host.is_idle(), "it is starting");
            } else {
                eventually("it is starting", || !house.host.is_idle()).await;
                tokio::time::sleep(std::time::Duration::from_millis(50)).await;
            }
            house.host.close().await;
            house.stage.may.add_permits(1);
        });
        let no = said.unwrap_err();
        assert_eq!(
            (no.code, no.why.as_str()),
            (Some(409), "this host has closed"),
            "at once: {at_once}"
        );
        for run in lock(&house.stage.loaded).iter() {
            assert_eq!(*lock(&run.asked), Vec::<&str>::new());
        }
        assert!(house.host.status()["starting"] == json!([]));
    }
}

/// What a start is called is what it was given, or a name of the runner's own; it is said to be
/// starting until its epic is in place.
#[tokio::test]
async fn a_start_is_called_something() {
    let house = House::new("", "", true);
    let mut one = house.attaches();
    let answer = one.starts(json!({"attempt": "mine"})).await.unwrap();
    assert_eq!(answer["attempt"], "mine");
    let started = one.hears("started").await;
    assert_eq!(started["attempt"], "mine");
    assert_eq!(house.run(0).launch.attempt, "mine");
    eventually("it runs", || runs(&house, 0)).await;
    assert_eq!(status(&one).await["starting"], json!(["mine"]));
    house.run(0).settles("epic-1");
    let said = status(&one).await;
    assert_eq!(
        (&said["starting"], &said["epic"]),
        (&json!([]), &json!("epic-1"))
    );
    house.run(0).ends(Ok(Outcome::Done(Value::Null)));
    one.hears("ended").await;
    let mut named = Vec::new();
    for at in 1..4 {
        let answer = one.starts(json!({})).await.unwrap();
        named.push(answer["attempt"].as_str().unwrap().to_owned());
        eventually("it runs", || runs(&house, at)).await;
        house.run(at).ends(Ok(Outcome::Done(Value::Null)));
        one.hears("ended").await;
    }
    named.sort();
    named.dedup();
    assert_eq!(named.len(), 3);
    assert!(named.iter().all(|one| one.len() == 22), "{named:?}");
}

/// An epic goes by its flow's name as it was given, whatever the name is found as.
#[tokio::test]
async fn an_epic_goes_by_the_name_its_flow_was_given() {
    for named in ["git+file:///one", "git+https://me:TOKEN@h.test/one"] {
        let house = House::new("", "", true);
        let mut one = house.attaches();
        one.starts(json!({"flow": named})).await.unwrap();
        assert_eq!(one.hears("started").await["flow"], named);
        assert_eq!(house.run(0).flow(), named);
        assert_eq!(house.run(0).launch.flow.named, named);
    }
}

/// What `started` says of an epic, in its order.
#[tokio::test]
async fn a_start_is_told_whole() {
    let house = House::new("", "", true);
    let mut one = house.attaches();
    let given = json!({
        "agents": {"coder": "claude/opus:high"}, "params": {"rounds": 2}, "profile_flow": true,
        "budget": {"cost": 5, "duration": 3661.25, "graceful": {"cost": false}},
    });
    one.starts(given).await.unwrap();
    let mut said = one.hears("started").await;
    let all = said.as_object_mut().unwrap();
    let names: Vec<&String> = all.keys().collect();
    assert_eq!(
        names[..],
        [
            "type",
            "seq",
            "run",
            "kind",
            "flow",
            "ref",
            "attempt",
            "task",
            "by",
            "client",
            "roles",
            "names",
            "outworlders",
            "agents",
            "envs",
            "params",
            "budget",
            "profile_flow",
            "profile_environment",
            "backup",
            "resume",
            "began",
            "at"
        ]
    );
    for name in ["attempt", "by", "client", "began", "at", "seq"] {
        assert!(!all.shift_remove(name).unwrap().is_null(), "{name}");
    }
    assert_eq!(
        said,
        json!({
            "type": "started", "run": 1, "kind": "flow", "flow": "one", "ref": "team/one:F",
            "task": "it", "roles": ["coder"], "names": {"coder": "ada"}, "outworlders": ["person"],
            "agents": {"coder": "claude/opus:high"}, "envs": {}, "params": {"rounds": 2},
            "budget": {
                "duration": "PT1H1M1.25S", "cost": 5.0, "output_tokens": null,
                "graceful": {"duration": true, "cost": false, "output_tokens": true},
            },
            "profile_flow": true, "profile_environment": false, "backup": [], "resume": "",
        })
    );
}

/// REQ-DAEMON-028: each client is told once how an epic ended.
#[tokio::test]
async fn an_epic_ends_in_one_way_told_once() {
    let house = House::new("", "", true);
    let (mut one, mut two) = (house.attaches(), house.attaches());
    let raised = Failure::new("Raised", "boom")
        .with("type", json!("ValueError"))
        .with("traceback", json!("Traceback\nValueError: boom\n"));
    let ends = [
        (Ok(Outcome::Done(json!({"n": 3}))), "done", "", ""),
        (Ok(Outcome::Stopped), "stopped", "", ""),
        (
            Err(Failure::new("CostExceeded", "it spent it all")),
            "budget",
            "it spent it all",
            "CostExceeded",
        ),
        (
            Err(Failure::new("CostUnknown", "nobody can tell")),
            "refused",
            "nobody can tell",
            "CostUnknown",
        ),
        (Err(Failure::refused(409, "taken")), "refused", "taken", ""),
        (
            Err(Failure::new("FlowError", "no")),
            "failed",
            "FlowError: no",
            "FlowError",
        ),
        (Err(raised), "crashed", "Traceback\nValueError: boom", ""),
    ];
    for (at, (end, how, why, error)) in ends.into_iter().enumerate() {
        one.starts(json!({})).await.unwrap();
        eventually("it runs", || runs(&house, at)).await;
        let result = match &end {
            Ok(Outcome::Done(said)) => said.clone(),
            _ => Value::Null,
        };
        house.run(at).ends(end);
        for client in [&mut one, &mut two] {
            let said = client.hears("ended").await;
            assert_eq!(said["run"], json!(at + 1));
            assert_eq!(
                (&said["how"], &said["why"], &said["error"], &said["result"]),
                (&json!(how), &json!(why), &json!(error), &result)
            );
        }
        let last = status(&two).await;
        assert_eq!(
            (&last["state"], &last["ended"]["how"]),
            (&json!("idle"), &json!(how))
        );
    }
    assert_eq!((one.left("ended"), two.left("ended")), (0, 0));
}

/// REQ-DAEMON-028: stopped, it is said to be stopping, and to have stopped once it has unwound;
/// or as it returned, where it returned.
#[tokio::test]
async fn an_epic_stopped_ends_as_it_unwinds() {
    let house = House::new("", "", false);
    let (one, mut two) = (house.attaches(), house.attaches());
    let nothing = "no flow is running, so there is nothing to stop";
    for does in ["stop", "force"] {
        assert_eq!(one.refused(json!({"do": does})).await, nothing);
    }
    let ends = [
        (Outcome::Stopped, "stopped"),
        (Outcome::Done(json!(1)), "done"),
    ];
    for (at, (end, how)) in ends.into_iter().enumerate() {
        one.starts(json!({})).await.unwrap();
        eventually("it runs", || runs(&house, at)).await;
        one.asks(json!({"do": "stop"})).await.unwrap();
        let said = two.hears("stopping").await;
        assert_eq!(
            (&said["run"], &said["client"]),
            (&json!(at + 1), &json!(one.id))
        );
        assert_eq!(status(&one).await["state"], "stopping");
        assert_eq!(
            one.refused(json!({"do": "stop"})).await,
            "the flow is already stopping: it is closing out the turn it was in"
        );
        assert_eq!(*lock(&house.run(at).asked), ["run", "stop"]);
        house.run(at).ends(Ok(end));
        assert_eq!(two.hears("ended").await["how"], how);
        assert_eq!(status(&one).await["state"], "idle");
    }
}

/// REQ-DAEMON-028: forced, it reads as stopping until its flow has unwound, and is said to have
/// ended then.
#[tokio::test]
async fn an_epic_forced_is_stopping_until_it_ends() {
    let house = House::new("", "", false);
    let mut one = house.attaches();
    for (at, stopped) in [true, false].into_iter().enumerate() {
        one.starts(json!({})).await.unwrap();
        eventually("it runs", || runs(&house, at)).await;
        if stopped {
            one.asks(json!({"do": "stop"})).await.unwrap();
        }
        let said = one.asks(json!({"do": "force"})).await.unwrap();
        assert_eq!(Value::Object(said), json!({"closed": 0}));
        assert_eq!(status(&one).await["state"], "stopping");
        assert_eq!(*lock(&house.run(at).asked), ["run", "stop", "force"]);
        assert_eq!(one.hears("stopping").await["run"], json!(at + 1));
        house.run(at).ends(Ok(Outcome::Stopped));
        assert_eq!(one.hears("ended").await["how"], "stopped");
        assert_eq!(status(&one).await["state"], "idle");
    }
}

/// REQ-DAEMON-028: forcing one closes the sessions with a turn open, and says how many.
#[tokio::test]
async fn forcing_says_how_many_turns_it_closed() {
    let house = House::new("", "", false);
    let mut one = house.attaches();
    one.starts(json!({})).await.unwrap();
    eventually("it runs", || runs(&house, 0)).await;
    let told = lock(&house.run(0).told).clone().unwrap();
    let agent = FakeAgent::new("ada", []);
    for working in [true, false, true] {
        let opening = Opening {
            role: "coder".to_owned(),
            placement: placed("/w"),
            permission: Permission {
                preset: Preset::WorkspaceWrite,
                network: false,
                granular: None,
            },
            skills: Vec::new(),
            hooks: Arc::new(HookTable::default()),
            tools: Vec::new(),
            fork_of: None,
            carry_on: None,
            sessions: "/s".into(),
            memory: None,
            watch: told.clone(),
            record: FakeRecord::at("epic"),
        };
        let session = agent.open(opening).await.unwrap();
        if working {
            let begins = Said {
                kind: "begins".to_owned(),
                ..Said::default()
            };
            told.said(&session, &begins);
        }
    }
    let said = one.asks(json!({"do": "force"})).await.unwrap();
    assert_eq!(Value::Object(said), json!({"closed": 2}));
    let stands = loop {
        let said = one.hears("sessions").await;
        if said["open"].as_array().unwrap().len() == 3 && said["working"] == json!([]) {
            break said;
        }
    };
    assert_eq!(stands["open"], json!(["ada/1", "ada/2", "ada/3"]));
    house.run(0).ends(Ok(Outcome::Stopped));
    assert_eq!(one.hears("ended").await["how"], "stopped");
}

/// REQ-DAEMON-028: one stopped or forced right after it started, or while the price list is on its
/// way, runs nothing and lets go of what loading it opened.
#[tokio::test]
async fn an_epic_stopped_before_it_runs_lets_go_of_what_it_was_given() {
    for (does, asked) in [
        ("stop", vec!["stop", "run"]),
        ("force", vec!["stop", "force", "run"]),
    ] {
        for fetching in [false, true] {
            let house = House::new("", "", true);
            house.bench.slow.store(fetching, Ordering::Relaxed);
            let mut one = house.attaches();
            let given = json!({"budget": {"cost": 5}});
            one.starts(given).await.unwrap();
            if fetching {
                let waits = || house.bench.fetched[0].load(Ordering::Relaxed) == 1;
                eventually("it waits for prices", waits).await;
            }
            one.asks(json!({"do": does})).await.unwrap();
            assert_eq!(one.hears("ended").await["how"], "stopped");
            assert_eq!(*lock(&house.run(0).asked), asked, "{does}, {fetching}");
        }
    }
}

/// An epic that ended with nobody attached holds its host until somebody has come to read it.
#[tokio::test]
async fn an_end_nobody_saw_waits_for_somebody() {
    let house = House::new("", "", false);
    let one = house.attaches();
    one.starts(json!({})).await.unwrap();
    eventually("it runs", || runs(&house, 0)).await;
    house.run(0).settles("epic-1");
    house.host.detach(&one.id);
    house.run(0).ends(Ok(Outcome::Done(Value::Null)));
    let ended = || house.host.status()["ended"]["how"] == json!("done");
    eventually("it ended", ended).await;
    assert!(!house.host.is_idle());
    let late = house.attaches();
    assert_eq!(status(&late).await["ended"]["epic"], "epic-1");
    house.host.detach(&late.id);
    assert!(house.host.is_idle());
}

/// A price that is no number refuses an epic, whatever it may spend: before it starts, or once it
/// did where the list was read as it should be until then.
#[tokio::test]
async fn a_price_list_nobody_can_read_refuses_an_epic() {
    let house = House::new("", "", true);
    house.bench.spoils.store(true, Ordering::Relaxed);
    let mut one = house.attaches();
    one.starts(json!({})).await.unwrap();
    let said = one.hears("ended").await;
    let why = "the price of opus is not a number";
    assert_eq!(
        (&said["how"], &said["why"]),
        (&json!("refused"), &json!(why))
    );
    // Run all the same, stopped, for it to let go of what loading it opened.
    assert_eq!(*lock(&house.run(0).asked), ["stop", "run"]);

    for settings in ["", STRICT] {
        let house = House::new("", settings, false);
        house.bench.unpriced.store(true, Ordering::Relaxed);
        let no = house.attaches().starts(json!({})).await.unwrap_err();
        assert_eq!(no.why, why);
        assert!(lock(&house.stage.loaded).is_empty());
    }
}

/// The epic goes to the backup targets it names, each once, and is priced by the list its start
/// was admitted by.
#[tokio::test]
async fn an_epic_is_run_with_what_it_was_admitted_with() {
    let targets = "backup.targets = [{name = \"b1\", url = \"x\"}, {name = \"b2\", url = \"y\"}]\n";
    let house = House::new("", &format!("{STRICT}{targets}"), false);
    let one = house.attaches();
    let given = json!({"backup": ["b2", "b1", "b2"], "budget": {"cost": 5}});
    one.starts(given).await.unwrap();
    eventually("it runs", || runs(&house, 0)).await;
    let launch = &house.run(0).launch;
    assert_eq!(launch.backup, ["b2", "b1"]);
    assert!(launch.strictly_capped);
    let cap = &launch.admitted.cap;
    assert_eq!(cap.level, Strictness::Exact);
    assert_eq!(cap.budget.cost.unwrap().most, 5.0);
    // Waited for once, as it was admitted, and not again as it began.
    let fetched = [0, 1].map(|at| house.bench.fetched[at].load(Ordering::Relaxed));
    assert_eq!(fetched, [1, 0]);
}

/// An agent nothing could hold, and a cost cap nothing can hold strictly, refuse a start before
/// anything is loaded.
#[tokio::test]
async fn what_could_not_be_held_starts_nothing() {
    let house = House::new("", STRICT, true);
    let one = house.attaches();
    let refused = async |given: Value| {
        let no = one.starts(given).await.unwrap_err();
        assert!(no.code.is_none_or(|code| code == 409));
        no.why
    };
    let said = refused(json!({"agents": {"coder": "claude/unheld"}})).await;
    assert_eq!(said, "one: 'coder': nothing here holds it");
    assert_eq!(house.bench.fetched[0].load(Ordering::Relaxed), 0);
    // What no list of prices changes is not waited for.
    let said = refused(json!({"agents": {"coder": "codex/x"}, "budget": {"cost": 2}})).await;
    assert!(said.contains("cost=2"), "{said}");
    assert_eq!(house.bench.fetched[0].load(Ordering::Relaxed), 0);
    // Read once the list there is was brought up to date.
    *lock(&house.bench.due) = true;
    let unlisted = json!({"agents": {"coder": "claude/unlisted"}, "budget": {"cost": 2}});
    let said = refused(unlisted).await;
    assert!(said.contains("cost=2"), "{said}");
    assert_eq!(house.bench.fetched[0].load(Ordering::Relaxed), 1);
    assert!(lock(&house.stage.loaded).is_empty());
    assert!(house.host.is_idle() || status(&one).await["state"] == "idle");
}

/// A cost cap that cannot be held is told of, and the epic goes on; only a cost waits for prices.
#[tokio::test]
async fn a_cap_that_cannot_be_held_is_told_of() {
    let house = House::new("", "", true);
    let mut one = house.attaches();
    let blind = json!({"agents": {"coder": "codex/x"}, "budget": {"cost": 2}});
    one.starts(blind).await.unwrap();
    let said = one.hears("notice").await;
    assert_eq!(said["run"], 1);
    assert!(said["text"].as_str().unwrap().contains("cost=2"), "{said}");
    eventually("it runs", || runs(&house, 0)).await;
    assert!(house.run(0).launch.admitted.prices.get().is_some());
    let fetched = || [0, 1].map(|at| house.bench.fetched[at].load(Ordering::Relaxed));
    assert_eq!(fetched(), [1, 0]);
    house.run(0).ends(Ok(Outcome::Stopped));
    one.hears("ended").await;
    one.starts(json!({})).await.unwrap();
    eventually("it runs", || runs(&house, 1)).await;
    assert_eq!(fetched(), [1, 1]);
}

/// What a start is refused with as it is loaded reaches a client as a conflict, as what is wrong
/// with it before that does; what is not there for now, and what went wrong here, stay so.
#[tokio::test]
async fn a_start_that_will_not_load_is_a_conflict() {
    let house = House::new("", "", true);
    let one = house.attaches();
    let refused = |code| Failure {
        code,
        ..Failure::new("EnvUnavailable", "no such box").with("env", json!("box"))
    };
    for (code, answered) in [
        (Some(400), Some(409)),
        (Some(404), Some(409)),
        (Some(409), Some(409)),
        (Some(503), Some(503)),
        (Some(-32603), Some(-32603)),
        // Which the daemon answers 409.
        (None, None),
    ] {
        *lock(&house.stage.refuses) = Some(refused(code));
        let no = one.starts(json!({})).await.unwrap_err();
        assert_eq!((no.code, &*no.why), (answered, "no such box"), "{code:?}");
        assert_eq!(no.data, Some(json!({"env": "box"})));
    }
}

/// REQ-DAEMON-014: what a flow prints as it is loaded is told before its epic starts, and of a
/// start that is refused after that too.
#[tokio::test]
async fn what_a_flow_prints_as_it_is_loaded_is_told_first() {
    let house = House::new("", "", true);
    let mut one = house.attaches();
    let refused = one.starts(json!({"params": {"bad": 1}})).await;
    assert_eq!(refused.unwrap_err().why, "bad: no");
    assert_eq!(one.hears("printed").await["text"], "loaded");
    one.starts(json!({})).await.unwrap();
    assert_eq!(one.hears("printed").await["text"], "loaded");
    assert_eq!(one.hears("started").await["run"], 1);
    assert_eq!(one.left("printed"), 0);
}

/// REQ-DAEMON-014: it is told first, once, of an epic that runs in another worker than its flow was
/// asked in too, and of one that comes to nothing as it is loaded. That worker is no epic's where
/// the flow was given an environment, for whose machine nothing is made ready on this one.
#[tokio::test]
async fn what_a_flow_prints_as_it_is_loaded_is_told_first_wherever_it_runs() {
    for (leaves, given) in [(false, json!({"flow_env": "local/tmp"})), (true, json!({}))] {
        let house = House::new("", "", true);
        house.bench.leaves.store(leaves, Ordering::Relaxed);
        let mut one = house.attaches();
        let mut refused = given.clone();
        refused["params"] = json!({"bad": 1});
        let refused = one.starts(refused).await;
        assert_eq!(refused.unwrap_err().why, "bad: no");
        assert_eq!(one.hears("printed").await["text"], "loaded");
        *lock(&house.stage.refuses) = Some(Failure::new("EnvUnavailable", "no such box"));
        one.starts(given.clone()).await.unwrap_err();
        assert_eq!(one.hears("printed").await["text"], "loaded");
        *lock(&house.stage.refuses) = None;
        one.starts(given).await.unwrap();
        assert_eq!(*lock(&house.bench.here), [leaves; 3]);
        let said = one.hears("printed").await;
        assert_eq!(said["text"], "loaded");
        let started = one.hears("started").await;
        assert!(said["seq"].as_u64() < started["seq"].as_u64(), "{leaves}");
        assert_eq!(one.left("printed"), 0, "{leaves}");
    }
}

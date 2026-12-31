//! Environments: used, derived, made for a while, acquired of a pool, and let go of.

use std::sync::Arc;
use std::time::Duration;

use crate::wire::harness::Anchor;
use base64::Engine as _;
use base64::engine::general_purpose::STANDARD;
use proptest::prelude::*;
use proptest::strategy::ValueTree;
use serde_json::{Value, json};

use super::bench::{Bench, Said, Wire, env, spec as spec_of};
use super::calls::begins;
use crate::desk::Working;
use crate::seam::env::Hardware;
use crate::session::lock;

async fn kind(said: impl Future<Output = Said>) -> String {
    said.await.unwrap_err().kind().to_owned()
}

pub fn count(log: &[String], what: &str) -> usize {
    log.iter().filter(|one| one.starts_with(what)).count()
}

#[tokio::test(flavor = "multi_thread")]
async fn an_environment_does_what_it_was_granted() {
    let some = ["BashEnvMixin", "FilesEnvMixin", "GitEnvMixin"];
    let bench = Bench::new(json!({
        "envs": [env("one", &some, json!({})), env("none", &[], json!({}))],
    }));
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let (one, none) = (&call["envs"]["one"]["env"], &call["envs"]["none"]["env"]);
        let does = |method: &str, env: &Value, more: Value| {
            let mut said = json!({"env": env});
            for (key, value) in more.as_object().unwrap() {
                said[key] = value.clone();
            }
            let method = method.to_owned();
            let wire = wire.clone();
            async move { wire.call(&method, said).await }
        };
        assert_eq!(does("env.status", one, json!({})).await?["available"], true);
        let set = |value: Value| does("env.setenv", one, json!({"name": "HOW", "value": value}));
        set(json!("well")).await?;
        let script = json!({"script": "echo $HOW; echo no >&2; exit 5"});
        let ran = does("env.exec", one, script.clone()).await?;
        assert_eq!(
            ran,
            json!({"returncode": 5, "stdout": "well\n", "stderr": "no\n"})
        );
        set(json!(null)).await?;
        assert_eq!(does("env.exec", one, script).await?["stdout"], "\n");
        for name in ["", "A=B"] {
            let bad = json!({"name": name, "value": "x"});
            assert_eq!(kind(does("env.setenv", one, bad)).await, "ValueError");
        }
        let both = json!({"argv": ["true"], "script": "true"});
        assert_eq!(kind(does("env.exec", one, both)).await, "InvalidParams");
        let data = STANDARD.encode(b"\x00\xffbytes");
        does("env.write", one, json!({"path": "a", "data": data})).await?;
        let read = does("env.read", one, json!({"path": "a"})).await?;
        assert_eq!(read["data"], json!(data));
        let missing = does("env.read", one, json!({"path": "b"}));
        assert_eq!(kind(missing).await, "EnvFileNotFound");
        let taken = does("env.snapshot", one, json!({"name": "here"})).await?;
        // Among those of its line.
        assert_eq!(taken["ref"], "refs/run-1/here");
        does("env.rewind", one, json!({"ref": "refs/run-1/here"})).await?;
        assert_eq!(
            does("env.snapshots", one, json!({})).await?["refs"],
            json!(["refs/1"])
        );
        for (method, more) in [
            ("env.exec", json!({"argv": ["true"]})),
            ("env.exec", json!({"script": "true"})),
            ("env.setenv", json!({"name": "A", "value": null})),
            ("env.read", json!({"path": "a"})),
            ("env.write", json!({"path": "a", "data": ""})),
            ("env.snapshot", json!({})),
            ("env.rewind", json!({"ref": "r"})),
            ("env.snapshots", json!({})),
            ("env.derive", json!({"how": {"kind": "scratch", "id": "s"}})),
            ("env.derive", json!({"how": {"kind": "worktree"}})),
            ("env.destroy", json!({"kind": "temp_clone", "id": "s"})),
        ] {
            assert_eq!(
                kind(does(method, none, more)).await,
                "CapabilityNotGranted",
                "{method}"
            );
        }
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// A rewind is refused naming who else has a turn open in that tree, nothing having
/// been done; and where nobody has, others begin no turn before it is over.
#[tokio::test(flavor = "multi_thread")]
async fn no_flow_rewinds_where_others_work() {
    let bench = Bench::new(json!({"envs": [env("one", &["GitEnvMixin"], json!({}))]}));
    let spec = bench.launch.spec.clone();
    let (told, envs) = (bench.told.clone(), bench.envs.clone());
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let one = &call["envs"]["one"]["env"];
        let rewinds = || wire.call("env.rewind", json!({"env": one, "ref": "refs/here"}));
        rewinds().await?;
        let at = told.all();
        let at = at
            .into_iter()
            .rev()
            .find(|one| one.0 == "rewinds")
            .unwrap()
            .1;
        let there = |workdir: &str| {
            vec![Working {
                of: "the chat c-1".to_owned(),
                role: "chat".to_owned(),
                workdir: workdir.to_owned(),
            }]
        };
        *lock(&told.others) = there(&at);
        let why = rewinds().await.unwrap_err();
        assert_eq!(why.kind(), "RewindError");
        assert!(
            why.message.starts_with("the chat c-1 is working in "),
            "{why}"
        );
        assert_eq!(count(&envs.log(), "rewound"), 1);

        *lock(&told.others) = there("/");
        let (waits, mut over) = tokio::sync::oneshot::channel::<()>();
        *lock(&told.waits) = Some(Box::new(waits));
        assert!(over.try_recv().is_err());
        rewinds().await?;
        assert!(over.await.is_err(), "it is let go of");
        assert_eq!(count(&envs.log(), "rewound"), 2);
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// Whoever watches an epic is told of each of its environments what it was derived from, and what
/// its role declares: a workspace no role names, nothing.
#[tokio::test(flavor = "multi_thread")]
async fn an_environment_is_told_by_what_it_came_from() {
    let some = ["ShellEnvMixin", "ScratchDirEnvMixin"];
    let bench = Bench::new(json!({"envs": [env("one", &some, json!({}))]}));
    let spec = bench.launch.spec.clone();
    let running = bench.loads().await.unwrap();
    let live = running.clone();
    let ran = bench.drives(running, Wire::default(), |wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let one = &call["envs"]["one"];
        let derive = |env: &Value, how: Value| {
            let said = json!({"env": env["env"], "how": how});
            let wire = wire.clone();
            async move { wire.call("env.derive", said).await }
        };
        let less = json!({"kind": "scratch", "id": "s", "capabilities": ["SubdirEnvMixin"]});
        let scratch = derive(one, less).await?;
        let sub = derive(&scratch, json!({"kind": "subdir", "subdir": "a#b"})).await?;
        let told: Vec<_> = live
            .envs()
            .into_iter()
            .map(|held| {
                let how = held.derived;
                let declared: Vec<String> = how.declared.into_iter().collect();
                (held.role, how.chain, how.parent, declared)
            })
            .collect();
        let chain = |env: &Value| env["chain"].as_str().unwrap().to_owned();
        let all = ["ScratchDirEnvMixin", "ShellEnvMixin", "SubdirEnvMixin"];
        let declares = |some: &[&str]| some.iter().map(|one| (*one).to_owned()).collect();
        let role = || "one".to_owned();
        assert_eq!(told[0], (role(), chain(one), None, declares(&all)));
        assert_eq!(
            (&*told[1].0, &told[1].2, &told[1].3),
            ("workspace", &None, &vec![])
        );
        // One typed for less was still made of a role that declares more.
        let made = (role(), chain(&scratch), Some(chain(one)), declares(&all));
        assert_eq!(told[2], made);
        let within = (
            role(),
            chain(&sub),
            Some(chain(&scratch)),
            declares(&all[2..]),
        );
        assert_eq!(told[3], within);
        wire.ends(&call, true).await?;
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// `envs`: a run says none of its environments before all it was given, and the workspace by the
/// role that takes it, not only once the flow is loaded and its call begins.
#[tokio::test(flavor = "multi_thread")]
async fn environments_are_first_told_as_the_flow_has_them() {
    let some = ["ShellEnvMixin"];
    let local = env("code", &some, json!({"local": true}));
    let bench = Bench::new(
        json!({"envs": [env("one", &some, json!({})), env("two", &some, json!({})), local]}),
    );
    let spec = bench.launch.spec.clone();
    let running = bench.loads().await.unwrap();
    *lock(&bench.told.looks) = Some(Arc::downgrade(&running));
    let ran = bench.drives(running, Wire::default(), |wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        wire.ends(&call, true).await?;
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    let told = bench.told.all().into_iter();
    let told: Vec<_> = told
        .filter(|one| one.0 == "changed" && !one.1.is_empty())
        .collect();
    assert!(!told.is_empty());
    assert!(told.iter().all(|one| one.1 == "one two code"), "{told:?}");
}

/// REQ-FLOW-030: what a flow derives is there until it lets go of it, or its call ends.
#[tokio::test(flavor = "multi_thread")]
async fn what_is_derived_is_let_go_of_once() {
    let some = [
        "ShellEnvMixin",
        "GitWorktreeEnvMixin",
        "TemporaryClonedDirEnvMixin",
        "ScratchDirEnvMixin",
    ];
    let bench = Bench::new(json!({"envs": [env("one", &some, json!({}))]}));
    let spec = bench.launch.spec.clone();
    let envs = bench.envs.clone();
    let running = bench.loads().await.unwrap();
    let live = running.clone();
    let ran = bench.drives(running, Wire::default(), |wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let one = &call["envs"]["one"];
        let derive = |how: Value| wire.call("env.derive", json!({"env": one["env"], "how": how}));
        wire.call(
            "env.setenv",
            json!({"env": one["env"], "name": "A", "value": "b"}),
        )
        .await?;
        let sub = derive(json!({"kind": "subdir", "subdir": "in/side"})).await?;
        assert_eq!(sub["machine"], one["machine"]);
        let workdir = sub["workdir"].as_str().unwrap();
        assert!(workdir.ends_with("/in/side"), "{workdir}");
        assert_eq!(
            sub["chain"],
            json!(format!(
                "{}#subdir(in/side)",
                one["chain"].as_str().unwrap()
            ))
        );
        let echo = json!({"env": sub["env"], "argv": ["/bin/sh", "-c", "echo $A"]});
        assert_eq!(wire.call("env.exec", echo).await?["stdout"], "b\n");
        // They are its own from then on: what is set later in either is not in the other.
        for (at, value, other, was) in [(one, "c", &sub, "b\n"), (&sub, "d", one, "c\n")] {
            let set = json!({"env": at["env"], "name": "A", "value": value});
            wire.call("env.setenv", set).await?;
            let echo = json!({"env": other["env"], "argv": ["/bin/sh", "-c", "echo $A"]});
            assert_eq!(wire.call("env.exec", echo).await?["stdout"], was);
        }
        let tree = derive(json!({"kind": "worktree", "ref": "main"})).await?;
        assert!(
            tree["chain"]
                .as_str()
                .unwrap()
                .ends_with("#worktree(main,)")
        );
        let held = live.envs();
        for _ in 0..2 {
            wire.call("env.release", json!({"env": sub["env"]})).await?;
        }
        assert_eq!(count(&envs.log(), "released side"), 1);
        assert_eq!(live.envs().len(), held.len() - 1);
        // One let go of since it was listed is told as what it was.
        let chains = held.iter().map(|one| one.derived.chain.clone());
        let chains: Vec<String> = chains.collect();
        assert!(
            chains.contains(&sub["chain"].as_str().unwrap().to_owned()),
            "{chains:?}"
        );

        let held = live.envs().len();
        let clone = derive(json!({"kind": "temp_clone", "id": "c"})).await?;
        assert_eq!(live.envs().len(), held + 1);
        wire.call("env.release", json!({"env": clone["env"]}))
            .await?;
        assert_eq!(count(&envs.log(), "destroyed temp_clone c"), 1);
        let copy = derive(json!({"kind": "temp_clone", "id": "d"})).await?;
        let before = live.envs().len();
        let within = json!({"env": copy["env"], "how": {"kind": "subdir", "subdir": "in"}});
        wire.call("env.derive", within).await?;
        assert_eq!(live.envs().len(), before + 1);
        let destroy = json!({"env": one["env"], "kind": "temp_clone", "id": "d"});
        wire.call("env.destroy", destroy).await?;
        // What was made within it is gone with it.
        let left = live.envs();
        let gone = copy["chain"].as_str().unwrap();
        assert_eq!(left.len(), before - 1);
        assert!(left.iter().all(|one| !one.derived.chain.starts_with(gone)));
        let made = derive(json!({"kind": "scratch", "id": "t"})).await?;
        let of = one["chain"].as_str().unwrap();
        assert_eq!(made["chain"], json!(format!("{of}#scratch(t)")));
        assert_eq!(live.envs().len(), held + 1);
        let destroy = json!({"env": one["env"], "kind": "scratch", "id": "t"});
        wire.call("env.destroy", destroy).await?;
        // Each that is gone is among those the epic holds no longer.
        assert_eq!(live.envs().len(), held);
        derive(json!({"kind": "temp_clone", "id": "e"})).await?;
        derive(json!({"kind": "temp_clone", "id": "e"})).await?;

        let git = json!({"kind": "scratch", "id": "s", "capabilities": ["GitEnvMixin"]});
        assert_eq!(kind(derive(git)).await, "CapabilityMissing");
        let less = json!({"kind": "scratch", "id": "s", "capabilities": ["ShellEnvMixin"]});
        let scratch = derive(less).await?;
        assert_eq!(scratch["capabilities"], json!(["ShellEnvMixin"]));
        // What a flow was given it does not let go of.
        assert!(
            wire.call("env.release", json!({"env": one["env"]}))
                .await
                .is_err()
        );
        wire.ends(&call, true).await?;
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    let log = bench.envs.log();
    for (what, times) in [("c", 1), ("d", 1), ("e", 1)] {
        assert_eq!(
            count(&log, &format!("destroyed temp_clone {what}")),
            times,
            "{log:?}"
        );
    }
    assert_eq!(count(&log, "destroyed scratch s"), 1);
}

/// What a flow sets in an environment is there for whatever flow it hands that to, and for no run
/// after it.
#[tokio::test(flavor = "multi_thread")]
async fn a_variable_set_is_there_for_a_flow_called_and_for_no_later_run() {
    let mut bench = Bench::new(json!({"envs": [env("one", &["ShellEnvMixin"], json!({}))]}));
    bench.launch.envs[0].1 = "same".into();
    for _ in 0..2 {
        let spec = bench.launch.spec.clone();
        let ran = bench.runs(|wire: Wire| async move {
            let call = wire.begins(&spec).await?;
            let one = &call["envs"]["one"]["env"];
            let echo = async |of: &Value| {
                let echo = json!({"env": of, "argv": ["/bin/sh", "-c", "echo $HOW"]});
                wire.call("env.exec", echo).await
            };
            assert_eq!(echo(one).await?["stdout"], "\n");
            let set = json!({"env": one, "name": "HOW", "value": "well"});
            wire.call("env.setenv", set).await?;
            let role = env("at", &["ShellEnvMixin"], json!({}));
            let begin = json!({
                "parent": call["call"], "flow": spec_of(json!({"envs": [role]})), "task": "",
                "digest": "d", "agents": {}, "envs": {"at": one}, "pools": {},
                "default_env": call["default_env"]["env"],
            });
            let sub = wire.call("call.begin", begin).await?;
            assert_eq!(echo(&sub["envs"]["at"]["env"]).await?["stdout"], "well\n");
            Ok(json!({"value": null}))
        });
        ran.await.unwrap();
    }
}

/// REQ-FLOW-017: given up as it is made, it is made and let go of.
#[tokio::test(flavor = "multi_thread")]
async fn one_given_up_as_it_is_made_is_not_left() {
    let bench = Bench::new(json!({
        "envs": [env("one", &["ScratchDirEnvMixin"], json!({}))],
    }));
    let spec = bench.launch.spec.clone();
    let envs = bench.envs.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let making = envs.makes_wait();
        let how = json!({"kind": "scratch", "id": "s"});
        let said = json!({"env": call["envs"]["one"]["env"], "how": how});
        let (made, ()) = tokio::join!(wire.calls("made", "env.derive", said), async {
            tokio::time::sleep(Duration::from_millis(50)).await;
            wire.cancels("made").await;
        });
        assert_eq!(made.unwrap_err().kind(), "Cancelled");
        making.cancel();
        let gone = async {
            while count(&envs.log(), "destroyed scratch s") == 0 {
                tokio::time::sleep(Duration::from_millis(5)).await;
            }
        };
        tokio::time::timeout(Duration::from_secs(20), gone)
            .await
            .unwrap();
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// REQ-FLOW-017: given up as it is made once more, what was there goes on.
#[tokio::test(flavor = "multi_thread")]
async fn one_that_was_there_outlives_whoever_asks_for_it_again() {
    for resumable in [false, true] {
        let bench = Bench::new(json!({
            "resumable": resumable, "envs": [env("one", &["ScratchDirEnvMixin"], json!({}))],
        }));
        let spec = bench.launch.spec.clone();
        let envs = bench.envs.clone();
        let ran = bench.runs(|wire: Wire| async move {
            let call = wire.begins(&spec).await?;
            let how = |id: &str| json!({"kind": "scratch", "id": id});
            let said = |id: &str| json!({"env": call["envs"]["one"]["env"], "how": how(id)});
            wire.call("env.derive", said("s")).await?;
            let making = envs.makes_wait();
            for id in ["s", "new"] {
                let (made, ()) = tokio::join!(wire.calls(id, "env.derive", said(id)), async {
                    tokio::time::sleep(Duration::from_millis(50)).await;
                    wire.cancels(id).await;
                });
                assert_eq!(made.unwrap_err().kind(), "Cancelled");
            }
            making.cancel();
            tokio::time::sleep(Duration::from_millis(200)).await;
            let log = envs.log();
            assert_eq!(count(&log, "destroyed scratch s"), 0);
            // What an epic to be picked up made is kept for it, wanted or not.
            assert_eq!(
                count(&log, "destroyed scratch new"),
                usize::from(!resumable)
            );
            Ok(json!({"value": null}))
        });
        ran.await.unwrap();
        let left = usize::from(!resumable);
        assert_eq!(count(&bench.envs.log(), "destroyed scratch s"), left);
    }
}

fn pool(more: Value) -> Value {
    let mut whole = json!({
        "name": "farm", "required": true, "max": {"cpu_count": 4}, "total": {"cpu_count": 4},
        "env": env("farm", &["ShellEnvMixin"], json!({"amounts": {"cpu_count": 2}})),
    });
    for (key, value) in more.as_object().unwrap() {
        whole[key] = value.clone();
    }
    whole
}

/// The four amounts of an environment, in the order of the text.
async fn measured(wire: &Wire, env: &Value) -> Result<[u64; 4], crate::wire::Fault> {
    let mut all = [0; 4];
    for (at, of) in ["cpu_count", "memory", "gpu_count", "gpu_memory"]
        .into_iter()
        .enumerate()
    {
        let said = json!({"env": env["env"], "of": of});
        let answered = wire.call("env.amount", said).await?;
        assert_eq!(answered.as_object().unwrap().len(), 1, "{answered}");
        all[at] = answered["amount"].as_u64().unwrap();
    }
    Ok(all)
}

/// REQ-FLOW-037, scenarios "Machine larger than its role asks for", "Role that asks for nothing"
/// and "Directory derived from an environment", and one acquired from a pool.
#[tokio::test(flavor = "multi_thread")]
async fn an_environment_has_what_its_machine_has_whatever_its_role_asks_for() {
    for has in [
        [64, 137_438_953_472, 0, 0],
        [8, 34_359_738_368, 2, 25_769_803_776],
    ] {
        let cpus = json!({"amounts": {"cpu_count": 1}});
        let bench = Bench::new(json!({
            "envs": [
                env("one", &["CPUEnvMixin"], cpus),
                env("none", &["SubdirEnvMixin"], json!({})),
            ],
            "pools": [pool(json!({}))],
        }));
        *lock(&bench.envs.hardware) = Hardware {
            cpus: has[0].try_into().unwrap(),
            memory: has[1],
            gpus: has[2].try_into().unwrap(),
            gpu_memory: has[3],
        };
        let spec = bench.launch.spec.clone();
        let ran = bench.runs(|wire: Wire| async move {
            let call = wire.begins(&spec).await?;
            let (one, none) = (&call["envs"]["one"], &call["envs"]["none"]);
            assert_eq!(measured(&wire, one).await?, has);
            assert_eq!(measured(&wire, none).await?, has);
            let how = json!({"env": none["env"], "how": {"kind": "subdir", "subdir": "in"}});
            let within = wire.call("env.derive", how).await?;
            assert_eq!(measured(&wire, &within).await?, has);
            let three = json!({
                "call": call["call"], "pool": call["pools"]["farm"]["pool"],
                "amounts": {"cpu_count": 3},
            });
            let acquired = wire.call("pool.acquire", three).await?;
            assert_eq!(measured(&wire, &acquired).await?, has);
            for of in ["disk", "", "CpuCount"] {
                let bad = json!({"env": one["env"], "of": of});
                assert_eq!(kind(wire.call("env.amount", bad)).await, "InvalidParams");
            }
            let nowhere = json!({"env": "e999", "of": "memory"});
            assert_eq!(kind(wire.call("env.amount", nowhere)).await, "NotFound");
            Ok(json!({"value": null}))
        });
        ran.await.unwrap();
    }
}

/// An acquire waits until the caps hold with it, and is held to what the role says.
#[tokio::test(flavor = "multi_thread")]
async fn a_pool_brings_environments_up_within_its_caps() {
    let bench = Bench::new(json!({"pools": [pool(json!({}))]}));
    *lock(&bench.envs.hardware) = Hardware {
        cpus: 8,
        ..Hardware::default()
    };
    let spec = bench.launch.spec.clone();
    let envs = bench.envs.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let farm = &call["pools"]["farm"];
        assert_eq!(farm["total"], json!({"cpu_count": 4}));
        let acquire = |id: &str, cpus: Value| {
            let amounts = if cpus.is_null() {
                json!({})
            } else {
                json!({"cpu_count": cpus})
            };
            let said = json!({"call": call["call"], "pool": farm["pool"], "amounts": amounts});
            let (wire, id) = (wire.clone(), id.to_owned());
            async move { wire.calls(&id, "pool.acquire", said).await }
        };
        assert_eq!(kind(acquire("less", json!(1))).await, "ValueError");
        let why = acquire("more", json!(5)).await.unwrap_err();
        assert_eq!(
            why.message,
            "farm: 5 CPUs asked for, and one acquire may ask for 4 at most"
        );
        let first = acquire("first", json!(null)).await?;
        let exec = json!({"env": first["env"], "argv": ["true"]});
        assert_eq!(wire.call("env.exec", exec).await?["returncode"], 0);
        let whole = tokio::spawn(acquire("whole", json!(4)));
        let given_up = tokio::spawn(acquire("given-up", json!(4)));
        tokio::time::sleep(Duration::from_millis(100)).await;
        assert!(!whole.is_finished());
        wire.cancels("given-up").await;
        assert_eq!(given_up.await.unwrap().unwrap_err().kind(), "Cancelled");
        wire.call("env.release", json!({"env": first["env"]}))
            .await?;
        let second = whole.await.unwrap()?;
        assert_ne!(second["env"], first["env"]);
        let log = envs.log();
        assert_eq!(count(&log, "made scratch hmz-pool-farm-"), 2);
        assert_eq!(count(&log, "destroyed scratch hmz-pool-farm-"), 1);
        // Another epic on the same machine calls its own otherwise.
        assert_eq!(count(&log, "made scratch hmz-pool-farm-run-1-"), 2);
        wire.ends(&call, true).await?;
        assert_eq!(count(&envs.log(), "destroyed scratch hmz-pool-farm-"), 2);
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    let log = bench.envs.log();
    assert_eq!(count(&log, "opened"), count(&log, "closed"), "{log:?}");
}

/// What a flow and those it calls acquire of one pool counts against its caps together.
#[tokio::test(flavor = "multi_thread")]
async fn a_pool_handed_on_is_drawn_on_together() {
    let bench = Bench::new(json!({"pools": [pool(json!({}))]}));
    lock(&bench.envs.hardware).cpus = 8;
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let farm = &top["pools"]["farm"]["pool"];
        let calls = async |name: &str| {
            let sub = json!({"ref": format!("local/{name}:SUB"), "pools": [pool(json!({}))]});
            let more = json!({"pools": {"farm": farm}});
            wire.call("call.begin", begins(&top, sub, more)).await
        };
        let acquire = |of: &Value| {
            let farm = &of["pools"]["farm"]["pool"];
            let said = json!({"call": of["call"], "pool": farm, "amounts": {}});
            let wire = wire.clone();
            tokio::spawn(async move { wire.call("pool.acquire", said).await })
        };
        let (one, two) = (calls("one").await?, calls("two").await?);
        // Two of its four CPUs, and the two that are left.
        acquire(&top).await.unwrap()?;
        let held = acquire(&one).await.unwrap()?;
        let waits = acquire(&two);
        tokio::time::sleep(Duration::from_millis(100)).await;
        assert!(!waits.is_finished());
        wire.call("env.release", json!({"env": held["env"]}))
            .await?;
        waits.await.unwrap()?;
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// A pool handed to flows it calls is one pool: what any of them holds counts against its total.
#[tokio::test(flavor = "multi_thread")]
async fn a_pool_handed_on_counts_what_every_flow_holds_of_it() {
    let bench = Bench::new(json!({"pools": [pool(json!({}))]}));
    *lock(&bench.envs.hardware) = Hardware {
        cpus: 8,
        ..Hardware::default()
    };
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let farm = &top["pools"]["farm"]["pool"];
        let flow = || json!({"pools": [pool(json!({}))]});
        let given = json!({"pools": {"farm": farm}});
        let mut subs = Vec::new();
        for _ in 0..2 {
            let sub = begins(&top, flow(), given.clone());
            subs.push(wire.call("call.begin", sub).await?);
        }
        let acquire = |id: &str, of: &Value| {
            let own = &of["pools"]["farm"]["pool"];
            let said = json!({"call": of["call"], "pool": own, "amounts": {"cpu_count": 2}});
            let (wire, id) = (wire.clone(), id.to_owned());
            async move { wire.calls(&id, "pool.acquire", said).await }
        };
        let held = acquire("top", &top).await?;
        let one = acquire("one", &subs[0]).await?;
        let other = tokio::spawn(acquire("other", &subs[1]));
        tokio::time::sleep(Duration::from_millis(100)).await;
        assert!(!other.is_finished());
        // The other has its own as soon as one is let go, with the last still held.
        wire.call("env.release", json!({"env": held["env"]}))
            .await?;
        tokio::time::timeout(Duration::from_secs(30), other)
            .await
            .expect("what was let go is handed on")
            .unwrap()?;
        wire.call("env.release", json!({"env": one["env"]})).await?;
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// One brought up that is not what its role needs is not handed on, and its share is let go.
#[tokio::test(flavor = "multi_thread")]
async fn a_pool_hands_on_no_machine_that_is_too_small() {
    let bench = Bench::new(json!({"pools": [pool(json!({}))]}));
    let spec = bench.launch.spec.clone();
    let envs = bench.envs.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let farm = &call["pools"]["farm"]["pool"];
        let said = json!({"call": call["call"], "pool": farm, "amounts": {"cpu_count": 4}});
        let serves = std::mem::take(&mut *lock(&envs.capabilities));
        assert_eq!(
            kind(wire.call("pool.acquire", said.clone())).await,
            "CapabilityMissing"
        );
        *lock(&envs.capabilities) = serves;
        assert_eq!(
            kind(wire.call("pool.acquire", said.clone())).await,
            "ResourceUnmet"
        );
        lock(&envs.hardware).cpus = 4;
        wire.call("pool.acquire", said).await?;
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// REQ-DAEMON-011, REQ-DAEMON-012: each environment acquired of a pool nobody gave a machine is
/// on the first of those there are that is what it asks for, whatever was acquired before it.
#[tokio::test(flavor = "multi_thread")]
async fn what_is_acquired_of_a_pool_nobody_gave_anything_is_on_the_first_that_will_do() {
    let mut bench = Bench::new(json!({"pools": [pool(json!({"total": {}}))]}));
    bench.launch.envs = vec![("farm".to_owned(), "nowhere".to_owned())];
    let left = ["bare", "small", "big", "spare"]
        .map(str::to_owned)
        .to_vec();
    bench.launch.admitted.others = vec![("farm".to_owned(), left)];
    let sized = |cpus| Hardware {
        cpus,
        ..Hardware::default()
    };
    lock(&bench.envs.sized).extend([
        ("bare", sized(4)),
        ("small", sized(1)),
        ("big", sized(3)),
        ("spare", sized(3)),
    ]);
    lock(&bench.envs.bare).push("bare");
    let spec = bench.launch.spec.clone();
    let envs = bench.envs.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let farm = &call["pools"]["farm"]["pool"];
        let acquires = |id: &str, cpus: u64| {
            let amounts = json!({"cpu_count": cpus});
            let said = json!({"call": call["call"], "pool": farm, "amounts": amounts});
            let (wire, id) = (wire.clone(), id.to_owned());
            async move { wire.calls(&id, "pool.acquire", said).await }
        };
        let opened = || {
            let log = envs.log();
            ["bare", "small", "big", "spare"].map(|one| count(&log, &format!("opened {one}")))
        };
        let why = acquires("large", 4).await.unwrap_err();
        assert_eq!(why.kind(), "ResourceUnmet");
        let named = ["nowhere", "bare", "small", "big", "spare"].map(|one| {
            let said = format!("{one} cannot hold 'farm': ");
            why.message.contains(&said)
        });
        assert_eq!(named, [true; 5], "{}", why.message);
        assert_eq!(opened(), [1, 1, 1, 1]);
        acquires("one", 3).await?;
        assert_eq!(opened(), [2, 2, 2, 1]);
        // What that one is on holds no more, and the next does.
        lock(&envs.sized).insert("big", sized(1));
        acquires("another", 3).await?;
        assert_eq!(opened(), [3, 3, 3, 2]);
        // One that comes before both is gone back to as soon as it will do.
        lock(&envs.sized).insert("small", sized(2));
        acquires("less", 2).await?;
        assert_eq!(opened(), [4, 4, 3, 2]);
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    let log = bench.envs.log();
    assert_eq!(count(&log, "opened"), count(&log, "closed"), "{log:?}");
    let told = bench.told.all();
    let told = told.iter().filter(|one| one.0 == "notice");
    let told: Vec<&str> = told.map(|one| one.1.as_str()).collect();
    let start = "nowhere cannot hold 'farm': nowhere cannot be reached; bare cannot hold 'farm': ";
    assert!(told.iter().all(|one| one.starts_with(start)), "{told:?}");
    let ends = told.iter().map(|one| one.rsplit("; ").next().unwrap());
    let ends: Vec<&str> = ends.collect();
    assert_eq!(ends, ["using big", "using spare", "using small"]);
}

/// REQ-DAEMON-012: an acquire waits for no machine another one is waiting for, and one given up
/// goes on to no other machine.
#[tokio::test(flavor = "multi_thread")]
async fn an_acquire_waits_for_no_other_to_find_its_machine() {
    let mut bench = Bench::new(json!({"pools": [pool(json!({"total": {}}))]}));
    bench.launch.envs = vec![("farm".to_owned(), "slow".to_owned())];
    bench.launch.admitted.others = vec![("farm".to_owned(), vec!["big".to_owned()])];
    let sized = |cpus| Hardware {
        cpus,
        ..Hardware::default()
    };
    lock(&bench.envs.sized).extend([("slow", sized(1)), ("big", sized(3))]);
    let spec = bench.launch.spec.clone();
    let envs = bench.envs.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let farm = &call["pools"]["farm"]["pool"];
        let acquires = |id: &str| {
            let said = json!({"call": call["call"], "pool": farm, "amounts": {}});
            let (wire, id) = (wire.clone(), id.to_owned());
            async move { wire.calls(&id, "pool.acquire", said).await }
        };
        let making = envs.makes_wait();
        let first = tokio::spawn(acquires("first"));
        tokio::time::sleep(Duration::from_millis(100)).await;
        // It alone is still coming up from here on.
        envs.makes_at_once();
        let second = tokio::time::timeout(Duration::from_secs(20), acquires("second"));
        second.await.expect("it waits for the first")?;
        assert!(!first.is_finished());
        wire.cancels("first").await;
        assert_eq!(first.await.unwrap().unwrap_err().kind(), "Cancelled");
        making.cancel();
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    let log = bench.envs.log();
    let opened = |name: &str| count(&log, &format!("opened {name}"));
    assert_eq!((opened("slow"), opened("big")), (2, 1), "{log:?}");
    assert_eq!(count(&log, "opened"), count(&log, "closed"), "{log:?}");
}

/// What goes wrong with a machine of a pool that is not the machine's doing is told as it is.
#[tokio::test(flavor = "multi_thread")]
async fn a_pool_goes_nowhere_else_for_what_no_other_machine_mends() {
    let mut bench = Bench::new(json!({"pools": [pool(json!({}))]}));
    bench.launch.envs = vec![("farm".to_owned(), "broken".to_owned())];
    bench.launch.admitted.others = vec![("farm".to_owned(), vec!["big".to_owned()])];
    let spec = bench.launch.spec.clone();
    let envs = bench.envs.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let farm = &call["pools"]["farm"]["pool"];
        let said = json!({"call": call["call"], "pool": farm, "amounts": {}});
        let why = wire.call("pool.acquire", said).await.unwrap_err();
        assert_eq!(why.message, "its driver went wrong");
        assert_eq!(count(&envs.log(), "opened big"), 0);
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// REQ-FLOW-020: the environment a flow says it runs in, and what is not one it may.
#[tokio::test(flavor = "multi_thread")]
async fn the_environment_of_a_flow_is_what_its_turns_work_in() {
    let needs = env("", &["ShellEnvMixin"], json!({}));
    let one = env("one", &["ShellEnvMixin"], json!({}));
    let mut bench = Bench::new(json!({"flow_env": needs, "envs": [one]}));
    bench.launch.flow_env = Some("base".into());
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let run = wire.run();
        assert!(run["flow_env"].is_string());
        let call = wire.begins(&spec).await?;
        assert!(
            call["default_env"]["workdir"]
                .as_str()
                .unwrap()
                .contains("/there/base-")
        );
        // REQ-FLOW-011: a flow called with none of its own works where its caller does.
        let sub = super::calls::begins(&call, json!({}), json!({}));
        let sub = wire.call("call.begin", sub).await?;
        assert_eq!(
            sub["default_env"]["workdir"],
            call["default_env"]["workdir"]
        );
        wire.ends(&sub, true).await?;
        // Or where its caller works just then, granted nothing of what that was.
        let one = &call["envs"]["one"];
        assert_eq!(one["capabilities"], json!(["ShellEnvMixin"]));
        let mut within = super::calls::begins(&call, json!({}), json!({}));
        within["default_env"] = one["env"].clone();
        let sub = wire.call("call.begin", within).await?;
        let works = &sub["default_env"];
        assert_eq!(works["workdir"], one["workdir"]);
        assert_ne!(works["workdir"], call["default_env"]["workdir"]);
        assert_eq!(
            (&works["role"], &works["capabilities"]),
            (&json!(""), &json!([]))
        );
        let runs = |env: &Value| wire.call("env.exec", json!({"env": env, "argv": ["true"]}));
        assert_eq!(kind(runs(&works["env"])).await, "CapabilityNotGranted");
        runs(&one["env"]).await?;
        wire.ends(&sub, true).await?;
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// INV-FLOW-005, REQ-FLOW-011, for a flow called by another: refused before it is a call, and run
/// in the environment it was given otherwise.
#[tokio::test(flavor = "multi_thread")]
async fn a_subflow_whose_flow_env_lacks_what_it_needs_is_no_call() {
    let bench = Bench::new(json!({"envs": [env("at", &[], json!({}))]}));
    let served = &SERVED[..4];
    lock(&bench.envs.capabilities).clear();
    lock(&bench.envs.capabilities).extend(served);
    *lock(&bench.envs.hardware) = machine([2; 4]);
    let spec = bench.launch.spec.clone();
    let running = bench.loads().await.unwrap();
    let live = running.clone();
    let ran = bench.drives(running, Wire::default(), |wire: Wire| async move {
        let top = wire.begins(&spec).await?;
        let mut runner = proptest::test_runner::TestRunner::deterministic();
        let needs = (
            proptest::sample::subsequence(&SERVED, 0..=SERVED.len()),
            asked(),
        );
        for _ in 0..256 {
            let (needs, most): (Vec<&str>, [u32; 4]) =
                needs.new_tree(&mut runner).unwrap().current();
            let role = env("", &needs, amounts(most));
            let begin = json!({
                "parent": top["call"], "flow": spec_of(json!({"flow_env": role})), "task": "",
                "digest": "d", "agents": {}, "envs": {}, "pools": {},
                "flow_env": top["envs"]["at"]["env"],
                "default_env": top["default_env"]["env"],
            });
            let met =
                needs.iter().all(|one| served.contains(one)) && most.iter().all(|one| *one <= 2);
            let begun = wire.call("call.begin", begin).await;
            assert_eq!(
                live.calls().len(),
                1 + usize::from(met),
                "{needs:?} {most:?}: {begun:?}"
            );
            match begun {
                Ok(begun) => {
                    let (works, at) = (&begun["default_env"], &top["envs"]["at"]);
                    assert_eq!(works["workdir"], at["workdir"]);
                    assert_ne!(works["workdir"], top["default_env"]["workdir"]);
                    wire.ends(&begun, true).await?;
                }
                Err(why) if needs.iter().all(|one| served.contains(one)) => {
                    assert_eq!(why.kind(), "ResourceUnmet", "{why:?}");
                }
                Err(why) => assert_eq!(why.kind(), "CapabilityMissing", "{why:?}"),
            }
        }
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// What a machine may serve of all there is.
const SERVED: [&str; 6] = [
    "ShellEnvMixin",
    "FilesEnvMixin",
    "SubdirEnvMixin",
    "GitEnvMixin",
    "TemporaryClonedDirEnvMixin",
    "ScratchDirEnvMixin",
];

/// A machine of so many CPUs, bytes of memory, GPUs and bytes of memory on each of them.
fn machine([cpus, memory, gpus, gpu_memory]: [u32; 4]) -> Hardware {
    Hardware {
        cpus,
        memory: memory.into(),
        gpus,
        gpu_memory: gpu_memory.into(),
    }
}

/// What a role asks for of such a machine.
fn amounts([cpus, memory, gpus, gpu_memory]: [u32; 4]) -> Value {
    json!({"amounts": {
        "cpu_count": cpus, "memory": memory, "gpu_count": gpus, "gpu_memory": gpu_memory,
    }})
}

/// Mostly so little of each that one alone decides.
fn asked() -> impl Strategy<Value = [u32; 4]> {
    let one = || prop_oneof![3 => 0u32..3, 1 => 3u32..5];
    [one(), one(), one(), one()]
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(128))]

    /// INV-FLOW-005: an epic whose flow_env serves less than the flow needs never runs, and one
    /// that serves it all does.
    #[test]
    fn a_flow_env_that_lacks_what_the_flow_needs_is_refused(
        serves in proptest::sample::subsequence(&SERVED, 0..=SERVED.len()),
        needs in proptest::sample::subsequence(&SERVED, 0..=SERVED.len()),
        most in asked(),
    ) {
        let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
        runtime.block_on(async {
            let mut bench = Bench::new(json!({"flow_env": env("", &needs, amounts(most))}));
            bench.launch.flow_env = Some("base".into());
            lock(&bench.envs.capabilities).clone_from(&serves);
            *lock(&bench.envs.hardware) = machine([2; 4]);
            // What copies a directory makes one in it too.
            let makes = ["TemporaryClonedDirEnvMixin", "ScratchDirEnvMixin"];
            let subdir = serves.iter().any(|one| makes.contains(one));
            let has = |one: &&str| serves.contains(one) || (subdir && *one == "SubdirEnvMixin");
            let able = needs.iter().all(has);
            let fits = most.iter().all(|one| *one <= 2);
            let met = able && fits;
            let engine = bench.engine();
            let loaded = engine.loads(bench.launch.clone(), bench.person.clone()).await;
            let up = loaded.unwrap().epic.brings_all_up().await;
            assert_eq!(up.is_ok(), met, "{needs:?} of {serves:?}, {most:?}");
            if let Err(why) = up {
                // Either, where both are wanting.
                let kinds = [("CapabilityMissing", !able), ("ResourceUnmet", !fits)];
                assert!(kinds.contains(&(&*why.kind, true)), "{why:?}");
            }
        });
    }

    /// INV-FLOW-003: two are of one machine exactly where the machine and who is signed in are.
    /// Where neither says so, they are where they are reached alike, and one that is reached is
    /// not this one.
    #[test]
    fn machines_are_the_same_where_their_ids_and_users_are(
        all in proptest::collection::vec(
            (
                proptest::option::of("[a-c]{1,2}"),
                proptest::option::of(0u64..3),
                "[ab]",
                proptest::option::of("ssh://[ab]"),
            ),
            2..5,
        ),
    ) {
        let handles: Vec<_> = all.iter().map(|(id, uid, driver, target)| {
            let mut at = crate::seam::fake::placed("/work");
            at.wire.machine_id.clone_from(id);
            at.wire.uid = *uid;
            at.wire.driver.clone_from(driver);
            at.wire.anchor = target.clone().map(|target| Anchor {
                target,
                workspace: None,
                remote_path: None,
                shadow: None,
                target_paths: None,
            });
            crate::flow::held::machine(&at)
        }).collect();
        for (one, a) in handles.iter().zip(&all) {
            for (other, b) in handles.iter().zip(&all) {
                let known = |of: &(Option<String>, Option<u64>, String, Option<String>)| {
                    of.0.clone().zip(of.1)
                };
                match (known(a), known(b)) {
                    (Some(x), Some(y)) => prop_assert_eq!(one == other, x == y),
                    (None, None) => {
                        let alike = a.3 == b.3 && (a.3.is_none() || a.2 == b.2);
                        prop_assert_eq!(one == other, alike);
                    }
                    _ => prop_assert_ne!(one, other),
                }
                prop_assert_eq!(one == other, other == one);
            }
        }
    }
}

/// Every role that takes the run's own workspace names it, from before the flow
/// runs on, and it goes by no other name then; each thing held is listed once all the same.
#[tokio::test(flavor = "multi_thread")]
async fn each_role_of_a_workspace_is_a_name_of_it() {
    let local = || json!({"local": true, "required": false});
    let some = ["ShellEnvMixin"];
    let bench = Bench::new(json!({"envs": [
        env("one", &some, json!({})), env("code", &some, local()), env("docs", &some, local()),
    ]}));
    let spec = bench.launch.spec.clone();
    let running = bench.loads().await.unwrap();
    let live = running.clone();
    let ran = bench.drives(running, Wire::default(), |wire: Wire| async move {
        let stands = || {
            let roots = live.roots();
            let names: Vec<_> = roots.iter().map(|one| one.0.clone()).collect();
            assert_eq!(names, ["one", "code", "docs"]);
            assert!(Arc::ptr_eq(&roots[1].1, &roots[2].1));
            let held: Vec<_> = live.envs().into_iter().map(|one| one.role).collect();
            assert_eq!(held, ["one", "code"]);
        };
        // The flow is told to run, and has not begun its call yet.
        stands();
        let call = wire.begins(&spec).await?;
        stands();
        wire.ends(&call, true).await?;
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// A role that takes the flow's own environment, where that is not the run's workspace, is one of
/// what the run holds, with what the role declares; the workspace is another.
#[tokio::test(flavor = "multi_thread")]
async fn each_role_of_a_flows_own_environment_is_a_name_of_it() {
    let local = || json!({"local": true, "required": false});
    let some = ["ShellEnvMixin"];
    let mut bench = Bench::new(json!({"envs": [
        env("code", &some, local()), env("docs", &some, local()),
    ]}));
    bench.launch.flow_env = Some("base".into());
    let spec = bench.launch.spec.clone();
    let running = bench.loads().await.unwrap();
    let live = running.clone();
    let ran = bench.drives(running, Wire::default(), |wire: Wire| async move {
        let stands = || {
            let roots = live.roots();
            let names: Vec<_> = roots.iter().map(|one| one.0.clone()).collect();
            assert_eq!(names, ["code", "docs", "workspace"]);
            assert!(Arc::ptr_eq(&roots[0].1, &roots[1].1));
            assert!(!Arc::ptr_eq(&roots[0].1, &roots[2].1));
            let held = live.envs();
            let roles: Vec<_> = held.iter().map(|one| one.role.clone()).collect();
            assert_eq!(roles, ["code", "workspace"]);
            assert!(held[0].derived.declared.contains("ShellEnvMixin"));
            assert!(held[1].derived.declared.is_empty());
        };
        stands();
        let call = wire.begins(&spec).await?;
        stands();
        wire.ends(&call, true).await?;
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// A flow's own environment that is the run's workspace is no other one beside it.
#[tokio::test(flavor = "multi_thread")]
async fn a_workspace_that_is_the_flows_own_environment_is_held_once() {
    let local = json!({"local": true, "required": false});
    for (envs, name, declared) in [
        (json!([env("code", &["ShellEnvMixin"], local)]), "code", 1),
        (json!([]), "workspace", 0),
    ] {
        let mut bench = Bench::new(json!({ "envs": envs }));
        bench.launch.flow_env = Some("workspace".into());
        let running = bench.loads().await.unwrap();
        let live = running.clone();
        let ran = bench.drives(running, Wire::default(), |_: Wire| async move {
            let names: Vec<_> = live.roots().into_iter().map(|one| one.0).collect();
            assert_eq!(names, [name]);
            let held = live.envs();
            let held: Vec<_> = held
                .iter()
                .map(|one| (&*one.role, one.derived.declared.len()))
                .collect();
            assert_eq!(held, [(name, declared)]);
            Ok(json!({"value": null}))
        });
        ran.await.unwrap();
        // Each that was opened is let go of, once.
        let log = bench.envs.log();
        let count = |what: &str| log.iter().filter(|one| one.contains(what)).count();
        assert_eq!((count("opened"), count("closed")), (2, 2), "{log:?}");
    }
}

/// A workspace no role takes goes by a name of its own.
#[tokio::test(flavor = "multi_thread")]
async fn a_workspace_no_role_takes_is_named_for_what_it_is() {
    let bench = Bench::new(json!({"envs": [env("one", &["ShellEnvMixin"], json!({}))]}));
    let running = bench.loads().await.unwrap();
    let live = running.clone();
    let ran = bench.drives(running, Wire::default(), |_: Wire| async move {
        let names: Vec<_> = live.roots().into_iter().map(|one| one.0).collect();
        assert_eq!(names, ["one", "workspace"]);
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

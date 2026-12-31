//! Environments an env driver of format 1 brings up.

use std::path::Path;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use hmz_daemon::seam::env::Command;
use hmz_daemon::seam::reach::{Envs, Need};
use proptest::prelude::*;
use serde_json::{Value, json};

use crate::home::{Home, OWNER, ends, need};

/// REQ-ENVDRV-005, REQ-ENVDRV-007, REQ-ENVDRV-015: hello first and naming the owner, a sweep of
/// the same settings before the machine is opened, and the sandbox closed as it was answered.
#[tokio::test(flavor = "multi_thread")]
async fn a_machine_is_swept_opened_worked_in_and_closed() {
    let home = Home::new("[runtimes.double.a]\nzone = \"x\"\nworkdir = \"/w\"\nauto = true\n");

    let env = home.envs.open(&home.spec("a")).await.unwrap();
    env.write("sub/file", b"held").await.unwrap();
    let ran = Command::Argv(vec!["cat".into(), "sub/file".into()]);
    let ran = env.exec(ran, None, &[]).await.unwrap();
    assert_eq!((ran.status, ran.stdout.as_str()), (0, "held"));
    assert_eq!(env.spelled(), home.spec("a"));
    assert!(env.available());
    env.close().await;
    env.close().await;

    let heard = home.heard_by("double");
    let first = &heard[0];
    assert_eq!(first["method"], "driver.hello");
    let owner = json!({"pid": OWNER, "started": "2026-01-01T00:00:00Z"});
    assert_eq!(first["params"]["owner"], owner);
    assert_eq!(first["params"]["protocol"], "1");
    let [sweep] = &home.heard("env.sweep")[..] else {
        panic!("swept once");
    };
    let [open] = &home.heard("env.open")[..] else {
        panic!("opened once");
    };
    // What Humanize keeps of a machine for itself is no setting of its driver's.
    assert_eq!(sweep["config"], json!({"name": "a", "zone": "x"}));
    assert_eq!(open["config"], sweep["config"]);
    let methods = home.methods();
    let at = |method: &str| methods.iter().position(|one| one == method).unwrap();
    assert!(at("env.sweep") < at("env.open"));
    let request = &open["request"];
    assert_eq!(request["machine"], "a");
    assert_eq!(request["workdir"], home.work().to_str().unwrap());
    let sandbox = json!({
        "handle": request["name"],
        "target": "local",
        "workdir": request["workdir"],
        "managed": true,
    });
    assert_eq!(home.heard("env.close"), [json!({ "sandbox": sandbox })]);
}

/// REQ-ENVDRV-015: a driver that cannot sweep is not asked to.
#[tokio::test(flavor = "multi_thread")]
async fn a_driver_that_cannot_sweep_is_not_asked_to() {
    let home = Home::new("");
    std::fs::write(home.driver("double").join("can.json"), r#"["unfenced"]"#).unwrap();

    home.envs.open(&home.spec("")).await.unwrap();

    assert_eq!(home.heard("env.sweep"), [] as [Value; 0]);
    assert_eq!(home.heard("env.open").len(), 1);
}

const TWO: &str = r#"
[runtimes.double.a]
does = "refuse"
kind = "ResourceUnmet"
why = "one GPU is asked for, and none is left"
fallback = ["gone:x", "double:b"]
[runtimes.double.b]
"#;

/// REQ-ENVDRV-011, scenario "Falling back".
#[tokio::test(flavor = "multi_thread")]
async fn a_refusal_moves_an_environment_to_the_next_machine() {
    let home = Home::new(TWO);
    let moved = Arc::new(Mutex::new(Vec::new()));
    let kept = moved.clone();

    let told = move |line: String, at: String| kept.lock().unwrap().push((line, at));
    let (spec, need) = (home.spec("a"), need("worker"));
    let env = home.envs.open_for(&spec, &need, &told).await.unwrap();

    assert_eq!(env.provider(), "b");
    let heard = home.heard("env.open");
    let machines: Vec<&Value> = heard.iter().map(|one| &one["request"]["machine"]).collect();
    assert_eq!(machines, ["a", "b"]);
    assert_eq!(heard[1]["request"]["role"], "worker");
    let line = "double:a cannot hold 'worker': one GPU is asked for, and none is left; \
                using double:b";
    let at = home.spec("b");
    assert_eq!(*moved.lock().unwrap(), [(line.to_owned(), at)]);
}

/// REQ-ENVDRV-011: the machines tried are those the first one names, in its order, and none that
/// only one of them names.
#[tokio::test(flavor = "multi_thread")]
async fn the_machines_tried_are_the_first_ones_in_order() {
    let refuses = |fallback: &str| {
        format!(
            "does = \"refuse\"\nkind = \"ResourceUnmet\"\nwhy = \"none\"\nfallback = [{fallback}]\n"
        )
    };
    let home = Home::new(&format!(
        "[runtimes.double.a]\n{}[runtimes.double.b]\n{}[runtimes.double.c]\n{}\
         [runtimes.double.d]\n[runtimes.double.e]\n",
        refuses("\"double:c\", \"double:b\", \"double:e\""),
        refuses("\"double:d\""),
        refuses("\"double:d\""),
    ));

    let env = home.settles("a", &need("worker")).await.unwrap();

    assert_eq!(env.provider(), "e");
    let heard = home.heard("env.open");
    let machines: Vec<&Value> = heard.iter().map(|one| &one["request"]["machine"]).collect();
    assert_eq!(machines, ["a", "c", "b", "e"]);
}

/// REQ-ENVDRV-011, scenario "Nothing holds it"; REQ-ENVDRV-010 for the kinds.
#[tokio::test(flavor = "multi_thread")]
async fn where_nothing_holds_it_every_refusal_is_said_as_the_last_ones_kind() {
    let last = "does = \"refuse\"\nkind = \"EnvConnectionError\"\nwhy = \"no route\"\n";
    let home = Home::new(&format!("{TWO}{last}"));

    let why = home.settles("a", &need("worker")).await.err().unwrap();

    assert_eq!(why.kind, "EnvConnectionError");
    let both = "double:a cannot hold 'worker': one GPU is asked for, and none is left; \
                double:b cannot hold 'worker': no route";
    assert_eq!(why.message, both);
}

/// REQ-ENVDRV-011, scenario "Role of one driver".
#[tokio::test(flavor = "multi_thread")]
async fn a_role_of_one_driver_never_falls_back_to_another() {
    let home = Home::new(&TWO.replace("double:b", "other:b"));
    home.installs("other");
    let one = Need {
        driver: Some("double".to_owned()),
        ..need("worker")
    };

    let why = home.settles("a", &one).await.err().unwrap();

    assert_eq!(why.kind, "ResourceUnmet");
    assert_eq!(why.message, "one GPU is asked for, and none is left");
    assert_eq!(home.heard_by("other"), [] as [Value; 0]);
}

/// REQ-ENVDRV-011: a call given up is no refusal of the machine's.
#[tokio::test(flavor = "multi_thread")]
async fn one_that_was_cancelled_moves_nowhere() {
    let home = Home::new(&TWO.replace("ResourceUnmet", "Cancelled"));

    let env = home.settles("a", &need("worker")).await;

    assert!(env.err().unwrap().is_cancelled());
    assert_eq!(home.heard("env.open").len(), 1);
}

/// A machine smaller than its role asks for is refused, closed, and moved off.
#[tokio::test(flavor = "multi_thread")]
async fn a_machine_too_small_for_its_role_is_closed_and_moved_off() {
    let home = Home::new(
        r#"
        [runtimes.double.a]
        fallback = ["double:b"]
        [runtimes.double.a.sandbox.resources]
        cpu_count = 2
        memory = 1024
        gpu_count = 0
        gpu_memory = 0
        [runtimes.double.b.sandbox.resources]
        cpu_count = 4
        memory = 1024
        gpu_count = 0
        gpu_memory = 0
        "#,
    );
    let four = Need {
        cpu_count: 4,
        ..need("worker")
    };

    let env = home.settles("a", &four).await;

    assert_eq!(env.unwrap().provider(), "b");
    assert_eq!(home.heard("env.open")[0]["request"]["cpu_count"], 4);
    let closed = home.heard("env.close");
    assert_eq!(closed.len(), 1);
    let first = &home.heard("env.open")[0]["request"]["name"];
    assert_eq!(&closed[0]["sandbox"]["handle"], first);

    let more = Need {
        cpu_count: 5,
        ..need("worker")
    };
    let why = home.settles("b", &more).await.err().unwrap();
    assert_eq!(why.kind, "ResourceUnmet");
    let short = "a-flow: 'worker' needs 5 CPUs, and the environment given has 4";
    assert_eq!(why.message, short);
}

/// REQ-ENVDRV-017
#[tokio::test(flavor = "multi_thread")]
async fn an_amount_left_out_is_measured_and_one_that_is_zero_is_zero() {
    let home = Home::new("[runtimes.double.a.sandbox.resources]\ngpu_count = 0\nmemory = 7\n");

    let env = home.envs.open(&home.spec("a")).await.unwrap();
    let here = home.envs.local(&home.work()).await.unwrap();

    let (has, measured) = (env.hardware(), here.hardware());
    assert_eq!(has.cpus, measured.cpus);
    assert!(has.cpus >= 1);
    assert_eq!((has.memory, has.gpus), (7, 0));
}

/// REQ-ENVDRV-013: the sandbox of an open given up is closed where it is answered all the same.
/// REQ-ENVDRV-012 has it cancelled, by the id it was asked under.
#[tokio::test(flavor = "multi_thread")]
async fn a_sandbox_answered_after_its_caller_gave_up_is_closed() {
    let home = Home::new("[runtimes.double.a]\ndoes = \"late\"\n");
    let (envs, spec) = (home.envs.clone(), home.spec("a"));

    let asked = tokio::spawn(async move { envs.open(&spec).await.map(|_| ()) });
    home.hears("env.open", 1).await;
    asked.abort();
    home.hears("env.close", 1).await;

    let heard = home.heard_by("double");
    let open = heard
        .iter()
        .find(|one| one["method"] == "env.open")
        .unwrap();
    assert_eq!(home.heard("rpc.cancel"), [json!({"id": open["id"]})]);
    let name = &open["params"]["request"]["name"];
    assert_eq!(&home.heard("env.close")[0]["sandbox"]["handle"], name);
    home.envs.close().await;
    assert_eq!(home.heard("env.close").len(), 1);
}

/// REQ-ENVDRV-012: one that stops for its cancellation has nothing to close.
#[tokio::test(flavor = "multi_thread")]
async fn an_open_that_was_cancelled_is_not_closed() {
    let home = Home::new("[runtimes.double.a]\ndoes = \"wait\"\n");
    let (envs, spec) = (home.envs.clone(), home.spec("a"));

    let asked = tokio::spawn(async move { envs.open(&spec).await.map(|_| ()) });
    home.hears("env.open", 1).await;
    asked.abort();
    home.hears("rpc.cancel", 1).await;
    home.envs.close().await;

    assert_eq!(home.heard("env.close"), [] as [Value; 0]);
}

/// REQ-ENVDRV-005, scenario "Serving calls while one waits": one process serves every machine.
#[tokio::test(flavor = "multi_thread")]
async fn one_machine_is_opened_while_another_waits() {
    let home = Home::new("[runtimes.double.a]\ndoes = \"wait\"\n[runtimes.double.b]\n");
    let (envs, spec) = (home.envs.clone(), home.spec("a"));

    let asked = tokio::spawn(async move { envs.open(&spec).await.map(|_| ()) });
    home.hears("env.open", 1).await;
    let env = home.envs.open(&home.spec("b")).await.unwrap();

    assert!(env.available());
    assert_eq!(home.heard("driver.hello").len(), 1);
    asked.abort();
}

/// REQ-ENVDRV-021, scenario "Program that is missing".
#[tokio::test(flavor = "multi_thread")]
async fn a_driver_that_cannot_be_started_is_unavailable() {
    let home = Home::new("");
    let manifest = home.driver("double").join("hmz.toml");
    let said = std::fs::read_to_string(&manifest).unwrap();
    let said = said.replace("[\"python3\", \"env_driver.py\"]", "[\"no-such-program\"]");
    std::fs::write(manifest, said).unwrap();

    let why = home.refuses(&home.spec("")).await;

    assert_eq!(why.kind, "EnvUnavailable");
    assert!(why.message.contains("double"), "{why}");
}

/// A process that refused its hello serves nothing, and does not stay.
#[tokio::test(flavor = "multi_thread")]
async fn a_driver_that_refuses_its_hello_is_ended() {
    let home = Home::new("");
    std::fs::write(home.driver("double").join("refuses"), "not today").unwrap();

    let why = home.refuses(&home.spec("")).await;

    assert_eq!((&*why.kind, &*why.message), ("EnvUnavailable", "not today"));
    ends(home.heard_by("double")[0]["pid"].as_i64().unwrap() as i32).await;
}

/// A close goes on to its end whoever asked for it is gone.
#[tokio::test(flavor = "multi_thread")]
async fn a_sandbox_is_closed_though_whoever_closes_it_gives_up() {
    let home = Home::new("[runtimes.double.a.sandbox.resources]\ncpu_count = 1\n");
    let held = home.driver("double").join("held");
    std::fs::write(&held, "").unwrap();
    let two = Need {
        cpu_count: 2,
        ..need("worker")
    };
    let (envs, spec) = (home.envs.clone(), home.spec("a"));

    let asked =
        tokio::spawn(async move { envs.open_for(&spec, &two, &|_, _| ()).await.map(|_| ()) });
    home.hears("env.close", 1).await;
    asked.abort();
    assert!(asked.await.unwrap_err().is_cancelled());
    let work = home.spec("");
    let refused = home.envs.open(&work).await.map(|_| ());
    std::fs::remove_file(held).unwrap();
    home.envs.close().await;

    assert!(refused.is_ok(), "{refused:?}");
    assert_eq!(home.heard("rpc.cancel"), [] as [Value; 0]);
}

/// REQ-ENVDRV-021: a call its process died with is `EnvUnavailable`, and the next one is of a new
/// process, which says hello of its own.
#[tokio::test(flavor = "multi_thread")]
async fn a_driver_that_dies_fails_its_call_and_is_started_for_the_next() {
    let home = Home::new("[runtimes.double.a]\ndoes = \"die\"\n[runtimes.double.b]\n");

    let why = home.refuses(&home.spec("a")).await;
    assert_eq!(why.kind, "EnvUnavailable");
    assert!(why.message.contains("double"), "{why}");
    let env = home.envs.open(&home.spec("b")).await.unwrap();

    assert!(env.available());
    let heard = home.heard_by("double");
    let hello = heard.iter().filter(|one| one["method"] == "driver.hello");
    let pids: Vec<&Value> = hello.map(|one| &one["pid"]).collect();
    assert_eq!(pids.len(), 2);
    assert_ne!(pids[0], pids[1]);
}

/// REQ-ENVDRV-021, scenario "Closing after a crash".
#[tokio::test(flavor = "multi_thread")]
async fn a_sandbox_is_closed_through_a_new_process_where_its_own_is_gone() {
    let home = Home::new("");
    let env = home.envs.open(&home.spec("")).await.unwrap();
    let pid = home.heard_by("double")[0]["pid"].as_i64().unwrap();
    let pid = nix::unistd::Pid::from_raw(pid as i32);
    nix::sys::signal::kill(pid, nix::sys::signal::Signal::SIGKILL).unwrap();

    env.close().await;

    let heard = home.heard_by("double");
    let last = heard.last().unwrap();
    assert_eq!(last["method"], "env.close");
    assert_ne!(last["pid"], heard[0]["pid"]);
    let name = &home.heard("env.open")[0]["request"]["name"];
    assert_eq!(&last["params"]["sandbox"]["handle"], name);
}

/// REQ-ENVDRV-020: closing the environments ends the input of every driver, and waits for it.
#[tokio::test(flavor = "multi_thread")]
async fn closing_ends_the_processes_of_the_drivers() {
    let home = Home::new("");
    let env = home.envs.open(&home.spec("")).await.unwrap();
    let pid = home.heard_by("double")[0]["pid"].as_i64().unwrap();
    env.close().await;

    home.envs.close().await;

    let gone = nix::sys::signal::kill(nix::unistd::Pid::from_raw(pid as i32), None);
    assert_eq!(gone, Err(nix::errno::Errno::ESRCH));
}

/// A workdir under `~` is where the sandbox says that is, which need not be a home of this machine.
#[tokio::test(flavor = "multi_thread")]
async fn a_home_is_where_the_sandbox_says_it_is() {
    let home = Home::new("");
    let work = home.work();
    let machine = format!("[runtimes.double.a.sandbox]\nworkdir = {work:?}\n");
    std::fs::write(home.places.settings_toml(), machine).unwrap();
    std::fs::create_dir(work.join("sub")).unwrap();

    let env = home.envs.open("double@a/~/repo").await.unwrap();
    env.write("sub/file", b"held").await.unwrap();
    let sub = env.subdir("sub").await.unwrap();

    assert_eq!(home.heard("env.open")[0]["request"]["workdir"], "~/repo");
    assert_eq!(std::fs::read(work.join("sub/file")).unwrap(), b"held");
    assert_eq!(sub.read("file").await.unwrap(), b"held");
    let pwd = Command::Argv(vec!["pwd".to_owned()]);
    let ran = sub.exec(pwd, None, &[]).await.unwrap();
    assert_eq!(ran.stdout.trim(), work.join("sub").to_str().unwrap());
}

/// A machine nobody saved, whose settings its driver reads its address as.
#[tokio::test(flavor = "multi_thread")]
async fn an_address_in_brackets_is_read_by_the_driver() {
    let home = Home::new("");

    let env = home.envs.open(&home.spec("[north]")).await.unwrap();

    assert_eq!(home.heard("env.address"), [json!({"address": "north"})]);
    let open = &home.heard("env.open")[0];
    assert_eq!(open["config"], json!({"name": "", "zone": "north"}));
    assert_eq!(open["request"]["machine"], "");
    assert_eq!(env.provider(), "[north]");
}

#[tokio::test(flavor = "multi_thread")]
async fn a_machine_that_is_not_there_is_unavailable_and_says_what_to_do() {
    let home = Home::new("[runtimes.double]\nbad = 3\n");
    let work = home.work();
    let work = work.display();

    // What is no table is no machine either.
    for name in ["nobody", "bad"] {
        let spec = home.spec(name);
        let why = home.refuses(&spec).await;
        assert_eq!(why.code, Some(400));
        let said = format!(
            "-e 'env={spec}': no double runtime is saved as '{name}'; write \
             env=double@[{name}]{work} for one not saved"
        );
        assert_eq!(why.message, said);
    }

    let why = home.refuses("nothing/w").await;
    let said = "-e 'env=nothing/w': 'nothing' is not a driver; one of ";
    assert!(why.message.starts_with(said), "{why}");
    assert_eq!(home.methods(), [] as [String; 0]);
}

/// What a machine falls back to is not read as an `-e` is, and says so as it is opened.
#[tokio::test(flavor = "multi_thread")]
async fn a_machine_fallen_back_to_that_is_not_there_says_what_to_do() {
    let refuses = "does = \"refuse\"\nkind = \"ResourceUnmet\"\nwhy = \"none is left\"";
    let saved = format!("[runtimes.double.a]\n{refuses}\nfallback = [\"double:nobody\"]\n");
    let home = Home::new(&saved);
    let settings = home.places.settings_toml();

    let why = home.settles("a", &need("w")).await.err().unwrap();

    let said = format!(
        "double:a cannot hold 'w': none is left; double:nobody cannot hold 'w': no double \
         runtime is saved as 'nobody': add one as runtimes.double.nobody in {}, or name none for \
         the driver's defaults, as double/<workdir>, or name one not saved as double@[nobody]",
        settings.display()
    );
    assert_eq!((why.kind.as_str(), why.message), ("EnvUnavailable", said));
}

/// INV-ENVDRV-001: which drivers there are, and what is wrong with a spec, starts no process.
#[tokio::test(flavor = "multi_thread")]
async fn a_directory_of_this_machine_starts_no_driver() {
    let home = Home::new("");
    std::fs::create_dir(home.work().join("at")).unwrap();
    let work = home.work();

    let spec = format!("local{}/at/../at", work.display());
    let env = home.envs.open(&spec).await.unwrap();

    assert_eq!(Path::new(env.workdir()), work.join("at"));
    assert_eq!((env.driver(), env.provider()), ("local", ""));
    assert_eq!(env.placement().env, "");
    let why = home.refuses(&format!("local{}/gone", work.display())).await;
    let gone = work.join("gone");
    let said = format!("there is no directory {} on this machine", gone.display());
    assert_eq!((why.kind.as_str(), why.message), ("EnvUnavailable", said));
    assert_eq!(home.methods(), [] as [String; 0]);
}

/// INV-ENVDRV-001: a package a project brings runs nothing, whatever it goes by: a directory of
/// this machine is opened by Humanize itself, and a driver only a project has is none.
#[tokio::test(flavor = "multi_thread")]
async fn a_driver_a_project_brings_opens_nothing() {
    let home = Home::new("");
    let (work, brought) = (home.work(), home.work().join(".hmz/envdrivers"));
    std::fs::create_dir_all(&brought).unwrap();
    for id in ["local", "theirs"] {
        std::fs::rename(home.installs(id), brought.join(id)).unwrap();
    }
    let here = format!("local{}", work.display());
    let env = home.envs.open(&here).await.unwrap();
    assert_eq!(
        (env.driver(), env.workdir()),
        ("local", work.to_str().unwrap())
    );
    let there = format!("theirs{}", work.display());
    // Humanize's own are among those there are, whether or not they are on this machine.
    let all = "apple-container, docker, double, local, slurm, ssh, swarm";
    let none = format!("-e 'env={there}': 'theirs' is not a driver; one of {all}");
    assert_eq!(home.refuses(&there).await.message, none);
    for id in ["local", "theirs"] {
        assert!(!brought.join(id).join("heard.jsonl").exists(), "{id}");
    }
}

/// What one of the environments opened at a time comes to.
#[derive(Debug, Clone)]
struct Asked {
    does: &'static str,
    /// After how many milliseconds whoever asked for it is gone.
    gone: Option<u64>,
}

fn asked() -> impl Strategy<Value = Asked> {
    let does = prop_oneof![
        Just(""),
        Just(""),
        Just("wait"),
        Just("late"),
        Just("refuse")
    ];
    let gone = prop_oneof![Just(None), (0_u64..60).prop_map(Some)];
    (does, gone).prop_map(|(does, gone)| Asked {
        does,
        // One that waits until it is given up has to be.
        gone: gone.or((does == "wait" || does == "late").then_some(20)),
    })
}

/// INV-ENVDRV-003, REQ-ENVDRV-013: for any interleaving of opens, answers and ones given up, a
/// call is cancelled once at the most, and each sandbox there may be is closed once.
#[test]
fn every_sandbox_is_closed_once_whoever_gave_up_on_it() {
    let runtime = tokio::runtime::Runtime::new().unwrap();
    let machines = "[runtimes.double.wait]\ndoes = \"wait\"\n\
                    [runtimes.double.late]\ndoes = \"late\"\n\
                    [runtimes.double.refuse]\ndoes = \"refuse\"\nkind = \"EnvError\"\nwhy = \"no\"\n";
    let cases = ProptestConfig::with_cases(100);
    proptest!(cases, |(all in prop::collection::vec(asked(), 1..6))| {
        let home = Home::new(machines);
        let opened = runtime.block_on(async {
            let mut opening = Vec::new();
            for one in &all {
                let (envs, spec, gone) = (home.envs.clone(), home.spec(one.does), one.gone);
                opening.push(tokio::spawn(async move {
                    let opened = envs.open(&spec);
                    let env = match gone {
                        None => opened.await.ok(),
                        Some(gone) => {
                            let within = Duration::from_millis(gone);
                            let opened = tokio::time::timeout(within, opened).await;
                            opened.ok().and_then(Result::ok)
                        }
                    };
                    let is_open = env.is_some();
                    if let Some(env) = env {
                        env.close().await;
                    }
                    is_open
                }));
            }
            let mut opened = 0;
            for one in opening {
                opened += usize::from(one.await.unwrap());
            }
            home.envs.close().await;
            opened
        });
        let heard = home.heard_by("double");
        let of = |method: &'static str| heard.iter().filter(move |one| one["method"] == method);
        let mut cancelled: Vec<_> = of("rpc.cancel").map(|one| one["params"]["id"].to_string()).collect();
        let every = cancelled.len();
        cancelled.sort();
        cancelled.dedup();
        prop_assert_eq!(cancelled.len(), every, "cancelled twice");
        let mut closed: Vec<_> = of("env.close").map(|one| one["params"]["sandbox"]["handle"].to_string()).collect();
        let every = closed.len();
        closed.sort();
        closed.dedup();
        prop_assert_eq!(closed.len(), every, "closed twice");
        prop_assert!(closed.len() >= opened);
        let stays = all.iter().filter(|one| one.does.is_empty() && one.gone.is_none());
        prop_assert!(opened >= stays.count(), "one nobody gave up on was not opened");
        for open in of("env.open") {
            let (request, does) = (&open["params"]["request"], &open["params"]["config"]["does"]);
            let is_closed = closed.contains(&request["name"].to_string());
            let brought_up = does.is_null() || does == "late";
            prop_assert_eq!(is_closed, brought_up, "{}", open);
        }
    });
}

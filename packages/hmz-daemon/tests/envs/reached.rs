//! A machine an env driver answered, looked at before anything of a run starts there: one that is
//! out of reach, or has no working directory, is taken for one that refused.

use std::sync::{Arc, Mutex};
use std::time::Duration;

use hmz_daemon::seam::Failure;
use hmz_daemon::seam::reach::{Controller, Envs};
use nix::errno::Errno;
use proptest::prelude::*;
use serde_json::Value;

use crate::controller::{Double, Over, gone, refused};
use crate::home::{Home, need, soon};

/// `m` is brought up by its driver, and so are `t`, on a node of a swarm, and `f`, which has a
/// machine to fall back to; `b` is there whoever opens it.
const MACHINES: &str = r#"
[machines.double.m.sandbox]
target = "ssh://box"
[machines.double.b.sandbox]
target = "ssh://box"
managed = false
[machines.double.t.sandbox]
target = "docker://task@ssh://node"
[machines.double.f]
fallback = ["double:here"]
[machines.double.f.sandbox]
target = "ssh://box"
[machines.double.here]
"#;

fn machines() -> (Home, Arc<Double>) {
    let double = Arc::<Double>::default();
    let over: Arc<dyn Controller> = Arc::new(Over(double.clone()));
    (Home::with(MACHINES, Some(over)), double)
}

/// What nothing of a run is before a machine was looked at: a command, but for the one that asks
/// it what it has, or a change of its files.
fn is_untouched(double: &Double) -> bool {
    let changes = ["fs.write", "fs.mkdir", "fs.rename", "fs.unlink"];
    double.asked("exec.start").len() <= 1 && changes.iter().all(|one| double.asked(one).is_empty())
}

/// The sandbox is given back as it was answered.
#[tokio::test(flavor = "multi_thread")]
async fn a_machine_brought_up_that_is_out_of_reach_is_closed_once() {
    let (home, double) = machines();
    *double.refuses.lock().unwrap() = Some(gone("no route to host"));

    let why = home.refuses(&home.spec("m")).await;

    assert_eq!(why.kind, "EnvConnectionError");
    let said = "could not reach m over the double driver: no route to host";
    assert_eq!(why.message, said);
    let [closed] = &home.heard("env.close")[..] else {
        panic!("closed once");
    };
    let name = &home.heard("env.open")[0]["request"]["name"];
    assert_eq!(closed["sandbox"]["handle"], *name);
    assert!(is_untouched(&double));
    assert_eq!(double.open(), 0);
}

/// The host its container runs on is no machine anybody named.
#[tokio::test(flavor = "multi_thread")]
async fn a_node_whose_host_is_not_found_is_out_of_reach() {
    let (home, double) = machines();
    let nowhere = "ssh: Could not resolve hostname node: Name or service not known";
    *double.refuses.lock().unwrap() = Some(gone(nowhere));

    let why = home.refuses(&home.spec("t")).await;

    assert_eq!(why.kind, "EnvConnectionError");
    let said = format!("could not reach t over the double driver: {nowhere}");
    assert_eq!(why.message, said);
    assert_eq!(home.heard("env.close").len(), 1);
}

/// Nothing of the run has been started on it by then.
#[tokio::test(flavor = "multi_thread")]
async fn a_machine_brought_up_without_its_workdir_is_closed_once() {
    let (home, double) = machines();

    let why = home.refuses(&format!("{}/gone", home.spec("m"))).await;

    assert_eq!(why.kind, "EnvUnavailable");
    let at = home.work().join("gone");
    let said = format!("the workdir {} is not there on m", at.display());
    assert_eq!(why.message, said);
    assert_eq!(home.heard("env.close").len(), 1);
    assert!(is_untouched(&double));
}

/// A workdir that cannot be looked at is no other error of the machine's.
#[tokio::test(flavor = "multi_thread")]
async fn a_workdir_that_cannot_be_looked_at_is_unavailable() {
    let (home, _double) = machines();
    let at = "x".repeat(300);

    let why = home.refuses(&format!("{}/{at}", home.spec("m"))).await;

    assert_eq!(why.kind, "EnvUnavailable");
    let said = format!("could not look at {}/{at} on m: ", home.work().display());
    assert!(why.message.starts_with(&said), "{why}");
    assert_eq!(home.heard("env.close").len(), 1);
}

/// A workdir that is there and shut to the machine's user is none to work in, and the machine one
/// that refused.
#[tokio::test(flavor = "multi_thread")]
async fn a_workdir_that_cannot_be_looked_into_is_unavailable() {
    let (home, double) = machines();
    let shut = refused(Errno::EACCES, home.work().to_str().unwrap());
    *double.denies.lock().unwrap() = Some(("fs.listdir", shut));

    let why = home.refuses(&home.spec("m")).await;

    assert_eq!(why.kind, "EnvUnavailable");
    let said = format!("could not list {} on m: ", home.work().display());
    assert!(why.message.starts_with(&said), "{why}");
    assert_eq!(home.heard("env.close").len(), 1);
    assert!(is_untouched(&double));

    let told = |_, _| ();
    let (spec, need) = (home.spec("f"), need("worker"));
    let env = home.envs.open_for(&spec, &need, &told).await.unwrap();
    assert_eq!(env.provider(), "here");
    assert_eq!(home.heard("env.close").len(), 2);
}

/// The road is lost as the workdir is looked into.
#[tokio::test(flavor = "multi_thread")]
async fn a_machine_lost_as_its_workdir_is_looked_into_is_out_of_reach() {
    let (home, double) = machines();
    let lost = gone("no route to host");
    *double.denies.lock().unwrap() = Some(("fs.listdir", lost));

    let why = home.refuses(&home.spec("m")).await;

    assert_eq!(why.kind, "EnvConnectionError", "{why}");
    assert_eq!(home.heard("env.close").len(), 1);
}

/// One that was there before is looked at, and not into.
#[tokio::test(flavor = "multi_thread")]
async fn a_machine_nobody_brought_up_is_not_looked_into() {
    let (home, double) = machines();
    let shut = refused(Errno::EACCES, home.work().to_str().unwrap());
    *double.denies.lock().unwrap() = Some(("fs.listdir", shut));

    home.envs.open(&home.spec("b")).await.unwrap();

    assert!(double.asked("fs.listdir").is_empty());
}

/// One the driver did not bring up is not its to close.
#[tokio::test(flavor = "multi_thread")]
async fn a_machine_nobody_brought_up_is_never_closed() {
    let (home, double) = machines();

    let gone_from = home.refuses(&format!("{}/gone", home.spec("b"))).await;
    *double.refuses.lock().unwrap() = Some(gone("no route to host"));
    let beyond = home.refuses(&home.spec("b")).await;

    assert_eq!(gone_from.kind, "EnvUnavailable");
    assert!(
        gone_from.message.ends_with(" is not there on b"),
        "{gone_from}"
    );
    assert_eq!(beyond.kind, "EnvConnectionError");
    assert_eq!(home.heard("env.open").len(), 2);
    assert_eq!(home.heard("env.close"), [] as [Value; 0]);
}

/// A machine out of reach is one that refused, so the next of its `fallback` is asked.
#[tokio::test(flavor = "multi_thread")]
async fn a_machine_brought_up_that_is_out_of_reach_moves_to_the_next() {
    let (home, double) = machines();
    *double.refuses.lock().unwrap() = Some(gone("no route to host"));
    let moved = Arc::new(Mutex::new(Vec::new()));
    let kept = moved.clone();

    let told = move |line: String, _: String| kept.lock().unwrap().push(line);
    let (spec, need) = (home.spec("f"), need("worker"));
    let env = home.envs.open_for(&spec, &need, &told).await.unwrap();

    assert_eq!(env.provider(), "here");
    let opened = home.heard("env.open");
    let opened: Vec<_> = opened
        .iter()
        .map(|one| &one["request"]["machine"])
        .collect();
    assert_eq!(opened, ["f", "here"]);
    // The first is closed before the next is opened.
    let methods = home.methods();
    let calls: Vec<_> = methods
        .iter()
        .filter(|one| ["env.open", "env.close"].contains(&one.as_str()))
        .collect();
    assert_eq!(calls, ["env.open", "env.close", "env.open"]);
    let line = "double:f cannot hold 'worker': could not reach f over the double driver: \
                no route to host; using double:here";
    assert_eq!(*moved.lock().unwrap(), [line]);
}

/// Whoever asked gives up as the machine is being looked at, whatever it does not answer.
#[tokio::test(flavor = "multi_thread")]
async fn a_look_given_up_closes_the_machine_and_ends_with_it() {
    for (machine, closes) in [("m", 1), ("b", 0)] {
        for method in ["anchors.open", "exec.start", "fs.stat"] {
            let (home, double) = machines();
            double.is_late(method, Duration::from_secs(600));
            let spec = home.spec(machine);

            soon(async {
                tokio::select! {
                    _ = home.envs.open(&spec) => panic!("it was opened"),
                    () = double.hears(method) => {}
                }
            })
            .await;

            home.hears("env.close", closes).await;
            soon(double.is_let_go_of()).await;
            home.envs.close().await;
            assert_eq!(home.heard("env.close").len(), closes, "{machine}: {method}");
        }
    }
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(100))]

    /// Whatever is said of why, a machine out of reach is one of the two errors, and names it.
    #[test]
    fn a_machine_out_of_reach_is_one_of_two_errors(
        code in prop_oneof![Just(None), (400_i64..600).prop_map(Some)],
        errno in prop_oneof![Just(None), (1_i32..134).prop_map(Some)],
        said in "[ -~]{0,40}",
    ) {
        static HELD: std::sync::LazyLock<(tokio::runtime::Runtime, Home, Arc<Double>)> =
            std::sync::LazyLock::new(|| {
                let made = tokio::runtime::Runtime::new().unwrap();
                let (home, double) = made.block_on(async { machines() });
                (made, home, double)
            });
        let (runtime, home, double) = &*HELD;
        let mut refusal = Failure { code, ..Failure::new("Refused", said) };
        if let Some(errno) = errno {
            refusal = refusal.with("errno", errno.into());
        }
        *double.refuses.lock().unwrap() = Some(refusal);

        let why = runtime.block_on(home.refuses(&home.spec("b")));

        let kinds = ["EnvConnectionError", "EnvUnavailable"];
        prop_assert!(kinds.contains(&why.kind.as_str()), "{why}");
        prop_assert!(why.message.contains(" b"), "{why}");
        prop_assert_eq!(double.open(), 0);
    }
}

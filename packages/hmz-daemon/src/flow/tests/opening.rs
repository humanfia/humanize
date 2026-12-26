//! The environments an epic is brought up with: which one a role goes to, and what comes of one
//! that cannot hold it.

use std::time::Duration;

use serde_json::json;

use super::bench::{Bench, Wire, env};
use super::ending::{none_is_left, until};
use super::envs::count;
use crate::seam::env::Hardware;
use crate::seam::record::{Ending, Record};
use crate::seam::run::Outcome;
use crate::session::lock;

/// REQ-DAEMON-012: a role nobody gave an environment has the first of those there are for it that
/// is what it asks for, and what fell short is let go of. One that was given has no other.
#[tokio::test(flavor = "multi_thread")]
async fn a_role_nobody_gave_anything_has_the_first_that_will_do() {
    let role = env("one", &[], json!({"amounts": {"cpu_count": 4}}));
    let mut bench = Bench::new(json!({"envs": [role]}));
    // It never comes to a worker.
    let running = bench.loads().await.unwrap();
    let why = running.run(bench.told.clone()).await.unwrap_err();
    assert_eq!(why.kind, "ResourceUnmet");
    bench.launch.admitted.others = vec![("one".to_owned(), vec!["small".into(), "big".into()])];
    let envs = bench.envs.clone();
    lock(&envs.sized).insert(
        "big",
        Hardware {
            cpus: 4,
            ..Hardware::default()
        },
    );
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let at = call["envs"]["one"]["env"].clone();
        let status = wire.call("env.status", json!({"env": at})).await?;
        assert_eq!(status["available"], true);
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    let log = envs.log();
    let opened = |name: &str| count(&log, &format!("opened {name}"));
    assert_eq!((opened("one"), opened("small"), opened("big")), (2, 1, 1));
    assert_eq!(count(&log, "opened"), count(&log, "closed"), "{log:?}");
}

/// REQ-DAEMON-012: what cannot be reached, or does not serve what the role needs, is passed over
/// for the next there is, and whoever watches is told where the role went.
#[tokio::test(flavor = "multi_thread")]
async fn a_role_nobody_gave_anything_passes_over_what_cannot_hold_it() {
    let role = env("one", &["ShellEnvMixin"], json!({}));
    let mut bench = Bench::new(json!({"envs": [role]}));
    let goes_to = |bench: &mut Bench, first: &str, others: &[&str]| {
        bench.launch.envs[0].1 = first.to_owned();
        let others = others.iter().map(|one| (*one).to_owned()).collect();
        bench.launch.admitted.others = vec![("one".to_owned(), others)];
    };
    lock(&bench.envs.bare).push("bare");
    let needs = "local/top:FLOW: 'one' needs ShellEnvMixin";

    goes_to(&mut bench, "nowhere", &["bare", "good", "spare"]);
    bench
        .runs(|_| async { Ok(json!({"value": null})) })
        .await
        .unwrap();
    let told = bench.told.all();
    let told: Vec<&str> = told
        .iter()
        .filter(|one| one.0 == "notice")
        .map(|one| one.1.as_str())
        .collect();
    let [told] = told[..] else { panic!("{told:?}") };
    assert!(
        told.starts_with(
            "nowhere cannot hold 'one': nowhere cannot be reached; bare \
             cannot hold 'one': "
        ) && told.contains(needs)
            && told.ends_with("; using good"),
        "{told}"
    );
    let log = bench.envs.log();
    assert_eq!(
        (count(&log, "opened good"), count(&log, "opened spare")),
        (1, 0)
    );
    assert_eq!(count(&log, "opened"), count(&log, "closed"), "{log:?}");
    assert_eq!(lock(&bench.kept.made).len(), 1);

    // Where none will do, it ends as the last did, saying why of each.
    let refused = async |bench: &Bench| {
        let running = bench.loads().await.unwrap();
        let why = running.run(bench.told.clone()).await.unwrap_err();
        (why.kind, why.message)
    };
    goes_to(&mut bench, "bare", &["nowhere"]);
    let (kind, why) = refused(&bench).await;
    assert_eq!(kind, "EnvConnectionError");
    assert!(why.starts_with("bare cannot hold 'one': ") && why.contains("; nowhere cannot hold"));
    // What went wrong in this process says nothing of the machine.
    goes_to(&mut bench, "broken", &["good"]);
    let went_wrong = (
        "InternalError".to_owned(),
        "its driver went wrong".to_owned(),
    );
    assert_eq!(refused(&bench).await, went_wrong);
    // One that was given is the only one.
    goes_to(&mut bench, "nowhere", &[]);
    let (kind, why) = refused(&bench).await;
    assert_eq!(
        (kind.as_str(), why.as_str()),
        ("EnvConnectionError", "nowhere cannot be reached")
    );
    assert_eq!(count(&bench.envs.log(), "opened good"), 1);
    assert_eq!(lock(&bench.kept.made).len(), 1, "no epic is made of these");
}

/// REQ-DAEMON-012: what fell short of its role is closed to its end though the run is stopped
/// meanwhile, and the run does not end before it is.
#[tokio::test(flavor = "multi_thread")]
async fn what_fell_short_is_closed_though_the_run_is_stopped() {
    let mut bench = Bench::new(json!({"envs": [env("one", &["ShellEnvMixin"], json!({}))]}));
    bench.launch.envs[0].1 = "lingers".to_owned();
    bench.launch.admitted.others = vec![("one".to_owned(), vec!["good".to_owned()])];
    lock(&bench.envs.bare).push("lingers");
    let holds = bench.envs.holds();
    let running = bench.loads().await.unwrap();
    let mut ran = tokio::spawn(running.clone().run(bench.told.clone()));
    let closing = || count(&bench.envs.log(), "closing lingers") == 1;
    until("it is being closed", closing).await;
    running.stop();
    let early = tokio::time::timeout(Duration::from_millis(500), &mut ran).await;
    assert!(early.is_err(), "it ended with an environment open");
    holds.cancel();
    let ran = tokio::time::timeout(Duration::from_secs(20), ran).await;
    assert_eq!(ran.unwrap().unwrap().unwrap(), Outcome::Stopped);
    let log = bench.envs.log();
    assert_eq!(count(&log, "opened"), count(&log, "closed"), "{log:?}");
    assert_eq!(count(&log, "closing lingers"), 1, "{log:?}");
}

/// What is recorded of where a role is: what it was given, word for word, where that holds it, and
/// else which of the others there are for it does.
#[tokio::test(flavor = "multi_thread")]
async fn where_a_role_is_is_recorded_as_it_was_spelled() {
    let mut bench = Bench::new(json!({"envs": [env("one", &[], json!({}))]}));
    for (given, others, used) in [
        ("~/given", None, "one=~/given"),
        ("nowhere", Some("good"), "one=good"),
    ] {
        bench.launch.envs[0].1 = given.to_owned();
        let others: Vec<String> = others.into_iter().map(str::to_owned).collect();
        bench.launch.admitted.others = vec![("one".to_owned(), others)];
        let ran = bench.runs(|_| async { Ok(json!({"value": null})) });
        ran.await.unwrap();
        let begins = lock(&bench.kept.begins);
        let last = begins.last().unwrap();
        assert_eq!(last.used.as_deref(), Some(&[used.to_owned()][..]));
        assert_eq!(last.envs, [format!("one={given}")]);
    }
}

/// REQ-DAEMON-011: an environment that does not serve what its role needs refuses an epic that is
/// made by then, which is listed as one that failed. Its flow is never called.
#[tokio::test(flavor = "multi_thread")]
async fn an_environment_that_serves_too_little_fails_an_epic_that_is_made() {
    let given = json!({"envs": [env("one", &["ShellEnvMixin"], json!({}))]});
    let here = json!({"flow_env": env("", &["ShellEnvMixin"], json!({}))});
    for (spec, says) in [
        (given, "local/top:FLOW: 'one' needs ShellEnvMixin"),
        (here, "local/top:FLOW: '' needs ShellEnvMixin"),
    ] {
        let bench = Bench::new(spec);
        lock(&bench.envs.capabilities).clear();
        let never = |_| async { panic!("its flow is not run") };
        let why = bench.runs(never).await.unwrap_err();
        assert_eq!(
            (why.code, why.kind.as_str()),
            (Some(400), "CapabilityMissing")
        );
        assert!(why.message.starts_with(says), "{why}");
        let record = bench.record();
        assert_eq!(
            record.ended(),
            Some(Ending::Failed("CapabilityMissing".into()))
        );
        let began = ("began".to_owned(), record.path().display().to_string());
        assert!(bench.told.all().contains(&began));
        let log = bench.envs.log();
        assert_eq!(count(&log, "opened"), count(&log, "closed"), "{log:?}");
        none_is_left(&bench);
    }
}

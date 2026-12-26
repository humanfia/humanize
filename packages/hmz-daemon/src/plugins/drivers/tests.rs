//! The processes of the drivers, over a double that says what it is told to.

use super::*;
use crate::plugins::{Kind, load_manifest};

/// A package whose process is the double, which writes what it hears into it.
fn package(root: &Path, kind: &str, says: &str) -> DiscoveredPlugin {
    let program = concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/tests/doubles/driver/driver.py"
    );
    let text = format!(
        "format = \"1\"\ntype = \"{kind}\"\nid = \"one\"\nname = \"One\"\n\
         [exec]\ncommand = [\"python3\", \"{program}\"]\n"
    );
    std::fs::write(root.join(FILE), text).unwrap();
    std::fs::write(root.join("says.json"), says).unwrap();
    let kind = match kind {
        "env-driver" => Kind::Env,
        _ => Kind::Harness,
    };
    DiscoveredPlugin {
        manifest: load_manifest(root, kind).unwrap(),
        origin: "user".into(),
        root: root.to_owned(),
    }
}

fn harness(root: &Path, says: &str) -> DiscoveredPlugin {
    package(root, "harness-driver", says)
}

fn hellos(root: &Path) -> usize {
    let said = std::fs::read_to_string(root.join("heard")).unwrap();
    said.lines().filter(|one| one.ends_with("hello")).count()
}

fn pool(idle: Option<Duration>) -> Drivers {
    let owner = Owner {
        pid: 1,
        started: utc_stamp(),
        run: None,
    };
    Drivers::of(owner, idle)
}

async fn until(what: &str, holds: impl AsyncFn() -> bool) {
    let until = tokio::time::Instant::now() + Duration::from_secs(20);
    while !holds().await {
        assert!(tokio::time::Instant::now() < until, "{what}");
        tokio::time::sleep(Duration::from_millis(20)).await;
    }
}

/// REQ-DAEMON-016: one process serves whoever asks, until nobody has for a while.
#[tokio::test]
async fn a_process_is_shared_and_ends_once_it_is_idle() {
    let root = tempfile::tempdir().unwrap();
    let one = harness(root.path(), "{}");
    let pool = pool(Some(Duration::from_millis(300)));
    let (first, second) = tokio::join!(pool.using(&one), pool.using(&one));
    let (first, second) = (first.unwrap(), second.unwrap());
    assert!(first.is(&second));
    assert_eq!(hellos(root.path()), 1);
    // Used, and not only asked, for longer than that.
    drop(second);
    tokio::time::sleep(Duration::from_millis(600)).await;
    assert!(!first.is_closed());
    drop(first);
    let slot = lock(&pool.0.held)[root.path()].clone();
    until("it was kept", async || slot.process.lock().await.is_none()).await;
    pool.using(&one).await.unwrap();
    assert_eq!(hellos(root.path()), 2);
}

/// A package put in the place of another is driven from then on, and who used the one there was
/// goes on with it.
#[tokio::test]
async fn another_package_in_its_place_has_a_process_of_its_own() {
    let root = tempfile::tempdir().unwrap();
    let at = root.path().join("one");
    std::fs::create_dir(&at).unwrap();
    let one = harness(&at, "{}");
    let pool = pool(None);
    let was = pool.using(&one).await.unwrap();
    std::fs::rename(&at, root.path().join("old")).unwrap();
    std::fs::create_dir(&at).unwrap();
    let one = harness(&at, "{}");
    let now = pool.using(&one).await.unwrap();
    assert!(!now.is(&was) && !was.is_closed());
}

/// REQ-HRNDRV-027: a process that ends with a call unanswered fails it by its kind and its name,
/// and the next call starts another. What failed is not asked again at once, but where somebody
/// looks whether it was mended.
#[tokio::test]
async fn a_process_that_dies_fails_its_call_and_is_started_again() {
    let pool = pool(None);
    let root = tempfile::tempdir().unwrap();
    let mut one = harness(root.path(), r#"{"driver.info": {"die": 3}}"#);
    for count in [1, 2] {
        for _ in 0..2 {
            let failed = pool.info(&one).await.unwrap_err();
            assert_eq!(failed.kind, "HarnessDropped");
            assert_eq!(
                failed.message,
                "The driver process of one is gone: exit status: 3."
            );
            assert_eq!(hellos(root.path()), count);
        }
        pool.retries(root.path());
    }
    std::fs::write(
        root.path().join("says.json"),
        r#"{"driver.info": {"die": 4}}"#,
    )
    .unwrap();
    assert!(pool.info(&one).await.is_err());

    one.root = root.path().join("other");
    one.manifest.exec.as_mut().unwrap().command = vec!["/nowhere/at-all".into()];
    let failed = pool.info(&one).await.unwrap_err();
    assert_eq!(failed.kind, "HarnessUnrecoverable");
    assert!(
        failed
            .message
            .starts_with("The driver one cannot be started: ")
    );
}

/// REQ-DAEMON-022: an install given up takes with it what installs the dependencies.
#[tokio::test]
async fn one_no_longer_prepared_is_ended() {
    let root = tempfile::tempdir().unwrap();
    let says = r#"{"driver.prepare": {"hang": 1}}"#;
    let mut one = package(root.path(), "env-driver", says);
    let command = &mut one.manifest.exec.as_mut().unwrap().command;
    let (pid, program) = (root.path().join("pid"), command.join(" "));
    // One that goes on once its input ended.
    let script = format!("echo $$ > {}; {program}; sleep 60", pid.display());
    *command = vec!["sh".into(), "-c".into(), script];
    let pool = pool(None);
    let heard = || std::fs::read_to_string(root.path().join("heard")).unwrap_or_default();
    let asked = async {
        while !heard().contains("driver.prepare") {
            tokio::time::sleep(Duration::from_millis(20)).await;
        }
    };
    let call = CancellationToken::new();
    let gives_up = async {
        asked.await;
        call.cancel();
    };
    let (prepared, ()) = tokio::join!(pool.prepare(&one, &call), gives_up);
    assert_eq!(prepared.unwrap_err(), GIVEN_UP);
    let pid: i32 = std::fs::read_to_string(pid)
        .unwrap()
        .trim()
        .parse()
        .unwrap();
    let until = tokio::time::Instant::now() + Duration::from_secs(20);
    // SAFETY: a question of a process by its number.
    while unsafe { libc::kill(pid, 0) } == 0 {
        assert!(tokio::time::Instant::now() < until, "it was left running");
        tokio::time::sleep(Duration::from_millis(20)).await;
    }
}

/// REQ-DAEMON-016 (A driver that does not answer): the call is given up, and says so.
#[tokio::test]
async fn a_driver_that_does_not_answer_is_given_up() {
    let root = tempfile::tempdir().unwrap();
    let one = harness(root.path(), r#"{"driver.info": {"hang": 1}}"#);
    let pool = pool(None);
    let patience = Duration::from_secs(1);
    let nothing = json!({});
    let failed = pool.call::<Value>(&one, "driver.info", &nothing, patience);
    let failed = failed.await.unwrap_err();
    assert_eq!(failed.kind, "HarnessDropped");
    assert_eq!(
        failed.message,
        "The driver one did not answer driver.info in 1 s."
    );
    let heard = std::fs::read_to_string(root.path().join("heard")).unwrap();
    assert!(heard.contains("rpc.cancel"), "{heard}");
}

/// REQ-HRNDRV-027: one that takes long to get ready is let go on, is not asked twice, and is known
/// once it answers.
#[tokio::test]
async fn one_that_is_long_in_getting_ready_is_not_asked_again() {
    let root = tempfile::tempdir().unwrap();
    let ready = root.path().join("ready");
    let says = json!({ "driver.info": { "once": ready } }).to_string();
    let one = harness(root.path(), &says);
    let pool = pool(Some(Duration::from_millis(50)));
    let soon = Duration::from_millis(400);
    for _ in 0..2 {
        assert_eq!(pool.info_within(&one, soon).await.unwrap(), None);
    }
    std::fs::write(ready, "").unwrap();
    assert!(pool.info(&one).await.unwrap().is_some());
    let heard = std::fs::read_to_string(root.path().join("heard")).unwrap();
    assert_eq!(heard.matches("driver.info").count(), 1, "{heard}");
}

//! The processes of the drivers, over a double that says what it is told to.

mod known;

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

/// Has the process of a command go on once its input ended, and says where it writes its number.
fn lasting(root: &Path, command: &mut Vec<String>) -> PathBuf {
    let (pid, program) = (root.join("pid"), command.join(" "));
    let script = format!(
        "echo $$ > {0}.new; mv {0}.new {0}; {program}; sleep 60",
        pid.display()
    );
    *command = vec!["sh".into(), "-c".into(), script];
    pid
}

fn is_gone(pid: &Path) -> bool {
    let pid: i32 = std::fs::read_to_string(pid)
        .unwrap()
        .trim()
        .parse()
        .unwrap();
    // SAFETY: a question of a process by its number.
    unsafe { libc::kill(pid, 0) != 0 }
}

/// How often a driver was asked something.
fn heard(root: &Path, method: &str) -> usize {
    let said = std::fs::read_to_string(root.join("heard")).unwrap_or_default();
    said.lines().filter(|one| one.ends_with(method)).count()
}

/// One found in a place.
fn driver(root: &Path, says: &str) -> Driver {
    std::fs::create_dir_all(root).unwrap();
    Driver {
        plugin: harness(root, says),
        verse: String::new(),
        at: root.to_owned(),
        installed: None,
    }
}

fn hellos(root: &Path) -> usize {
    heard(root, "driver.hello")
}

fn pool(idle: Option<Duration>) -> Drivers {
    let owner = Owner {
        pid: 1,
        started: utc_stamp(),
        run: None,
    };
    Drivers::of(&Places::nowhere(), owner, idle)
}

async fn until(what: &str, holds: impl AsyncFn() -> bool) {
    let until = tokio::time::Instant::now() + Duration::from_secs(20);
    while !holds().await {
        assert!(tokio::time::Instant::now() < until, "{what}");
        tokio::time::sleep(Duration::from_millis(20)).await;
    }
}

/// Has a while pass for whoever waits, at once.
async fn passes(a_while: Duration) {
    tokio::time::pause();
    tokio::time::sleep(a_while).await;
    tokio::time::resume();
}

/// One process serves whoever asks, until nobody has for a while.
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

/// One that was only asked what it is ends sooner than one
/// that was used, and what it said is known without another; one used meanwhile, or since, stays.
#[tokio::test]
async fn one_only_asked_what_it_is_is_let_go_sooner() {
    let root = tempfile::tempdir().unwrap();
    let one = harness(root.path(), "{}");
    let owner = pool(None).0.owner.clone();
    let pool = Drivers::keeping(&pool(None).0.places, owner, Some(IDLE), Some(KNOWN));
    let info = pool.info(&one).await.unwrap().unwrap();
    let slot = lock(&pool.0.held)[root.path()].clone();
    let is_kept = async || slot.process.lock().await.is_some();
    assert!(is_kept().await);
    passes(KNOWN + Duration::from_secs(1)).await;
    until("one only asked is kept", async || !is_kept().await).await;
    let known = pool.info(&one).await.unwrap().unwrap();
    assert!(Arc::ptr_eq(&known, &info) && !is_kept().await);
    assert_eq!(hellos(root.path()), 1);

    // Asked in the process somebody uses.
    pool.forget(root.path()).await;
    let used = pool.using(&one).await.unwrap();
    pool.info(&one).await.unwrap().unwrap();
    let slot = lock(&pool.0.held)[root.path()].clone();
    let is_kept = async || slot.process.lock().await.is_some();
    let settles = Duration::from_millis(300);
    for used in [Some(used), None] {
        passes(KNOWN * 2).await;
        tokio::time::sleep(settles).await;
        assert!(is_kept().await, "{}", used.is_some());
        drop(used);
    }
    assert_eq!(hellos(root.path()), 2);
    passes(IDLE).await;
    until("one used no more is kept", async || !is_kept().await).await;
}

/// What a driver said it is is of the program its process runs: of one edited where it
/// is that is so until the process ends, and the next is asked anew.
#[tokio::test]
async fn one_edited_says_what_it_is_once_its_process_has_ended() {
    let root = tempfile::tempdir().unwrap();
    let one = harness(root.path(), "{}");
    let owner = pool(None).0.owner.clone();
    let pool = Drivers::keeping(&pool(None).0.places, owner, Some(IDLE), Some(KNOWN));
    let used = pool.using(&one).await.unwrap();
    let was = pool.info(&one).await.unwrap().unwrap();
    let mut said = json!(*was);
    said["profile"]["home_dir"] = json!(".other");
    let says = json!({ "driver.info": { "answer": said } }).to_string();
    std::fs::write(root.path().join("says.json"), says).unwrap();
    let same = pool.info(&one).await.unwrap().unwrap();
    assert!(Arc::ptr_eq(&same, &was));

    drop(used);
    let slot = lock(&pool.0.held)[root.path()].clone();
    passes(IDLE + Duration::from_secs(1)).await;
    until("it was kept", async || slot.process.lock().await.is_none()).await;
    let now = pool.info(&one).await.unwrap().unwrap();
    assert_eq!(now.profile.home_dir, ".other");
    assert_eq!(hellos(root.path()), 2);
}

/// A driver that writes in its own package as it ends is not asked at every look.
#[tokio::test]
async fn one_that_writes_as_it_ends_is_not_asked_at_every_look() {
    let root = tempfile::tempdir().unwrap();
    let mut one = harness(root.path(), "{}");
    let log = root.path().join("log");
    std::fs::write(&log, "").unwrap();
    let command = &mut one.manifest.exec.as_mut().unwrap().command;
    let script = format!("{}; echo ended >> {}", command.join(" "), log.display());
    *command = vec!["sh".into(), "-c".into(), script];
    let pool = pool(Some(Duration::from_millis(50)));
    let was = pool.info(&one).await.unwrap().unwrap();
    until("it does not end", async || {
        std::fs::read_to_string(&log).unwrap() == "ended\n"
    })
    .await;
    for _ in 0..3 {
        let now = pool.info(&one).await.unwrap().unwrap();
        assert!(Arc::ptr_eq(&now, &was));
    }
    assert_eq!(hellos(root.path()), 1);
}

/// The process of a driver is not started beside one of it that nobody used and
/// that is still ending, as a session of that may go on in the new one.
#[tokio::test]
async fn none_is_started_beside_one_that_is_ending() {
    let root = tempfile::tempdir().unwrap();
    let mut one = harness(root.path(), "{}");
    let ended = root.path().join("ended");
    let command = &mut one.manifest.exec.as_mut().unwrap().command;
    let script = format!("{}; sleep 2; touch {}", command.join(" "), ended.display());
    *command = vec!["sh".into(), "-c".into(), script];
    let pool = pool(Some(Duration::from_millis(50)));
    drop(pool.using(&one).await.unwrap());
    let slot = lock(&pool.0.held)[root.path()].clone();
    until("it was kept", async || slot.process.lock().await.is_none()).await;
    assert!(!ended.exists());
    let _next = pool.using(&one).await.unwrap();
    assert!(ended.exists(), "it was started beside the other");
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

/// A process that ends with a call unanswered fails it by its kind and its name,
/// and the next call starts another. What failed twice is not asked again at once, but where
/// somebody looks whether it was mended.
#[tokio::test]
async fn a_process_that_dies_fails_its_call_and_is_started_again() {
    let pool = pool(None);
    let root = tempfile::tempdir().unwrap();
    let mut one = harness(root.path(), r#"{"driver.info": {"die": 3}}"#);
    for count in [2, 4] {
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

/// An install given up takes with it what installs the dependencies. A harness
/// driver that does not go once its input ended is ended.
#[tokio::test]
async fn one_no_longer_prepared_is_ended() {
    let root = tempfile::tempdir().unwrap();
    let mut one = harness(root.path(), r#"{"driver.prepare": {"hang": 1}}"#);
    let command = &mut one.manifest.exec.as_mut().unwrap().command;
    let pid = lasting(root.path(), command);
    let pool = pool(None);
    let heard = || std::fs::read_to_string(root.path().join("heard")).unwrap_or_default();
    let call = CancellationToken::new();
    let gives_up = async {
        until("it was not asked", async || {
            heard().contains("driver.prepare")
        })
        .await;
        call.cancel();
    };
    let (prepared, ()) = tokio::join!(pool.prepare(&one, &call), gives_up);
    assert_eq!(prepared.unwrap_err(), GIVEN_UP);
    passes(Process::ENDING * 2).await;
    until("it was left running", async || is_gone(&pid)).await;
}

/// A harness driver of another protocol is refused by its name before it is asked to prepare itself;
/// an env driver, which starts nobody's CLI, says nothing of who does.
#[tokio::test]
async fn one_of_another_protocol_is_not_prepared() {
    for (answer, why) in [
        (
            json!({"protocol": "1"}),
            "is written for an earlier protocol",
        ),
        (
            json!({"protocol": "2", "starts": "owner"}),
            "speaks protocol \"2\"",
        ),
    ] {
        let root = tempfile::tempdir().unwrap();
        let says = json!({"driver.hello": {"answer": answer}}).to_string();
        let one = harness(root.path(), &says);
        let refused = pool(None).prepare(&one, &CancellationToken::new()).await;
        let refused = refused.unwrap_err();
        assert!(
            refused.contains(&format!("The harness driver one {why}")),
            "{refused}"
        );
        assert!(refused.contains("author"), "{refused}");
        assert_eq!(
            (hellos(root.path()), heard(root.path(), "driver.prepare")),
            (1, 0)
        );
    }
}

/// Every process of a harness driver has ended once they are closed, one that hangs
/// as it ends among them: at rest, renewed, or used on by somebody where its package is another.
#[tokio::test]
async fn none_that_hangs_as_it_ends_is_left_by_closing() {
    let mut left = Vec::new();
    for how in ["rests", "renewed", "replaced"] {
        let root = tempfile::tempdir().unwrap();
        let mut one = harness(root.path(), "{}");
        let command = &mut one.manifest.exec.as_mut().unwrap().command;
        let pid = lasting(root.path(), command);
        let pool = pool(None);
        let used = pool.using(&one).await.unwrap();
        let slot = lock(&pool.0.held)[root.path()].clone();
        let is_let_go = async || slot.process.lock().await.is_none();
        let mut held = Vec::new();
        match how {
            "rests" => {
                drop(used);
                pool.rests();
                until("it was kept", is_let_go).await;
            }
            "renewed" => {
                drop(used);
                pool.renews(&one).await;
                until("it was kept", is_let_go).await;
            }
            _ => {
                held.push(used);
                std::fs::remove_file(root.path().join(FILE)).unwrap();
                let other = harness(root.path(), "{}");
                held.push(pool.using(&other).await.unwrap());
                assert!(!held[1].is(&held[0]));
            }
        }
        assert!(!is_gone(&pid), "{how}");
        tokio::time::pause();
        pool.close().await;
        tokio::time::resume();
        if !is_gone(&pid) {
            left.push(how);
        }
        drop(held);
    }
    assert_eq!(left, [""; 0], "left running");
}

/// One that was asked to prepare its package, which no slot holds, is ended with the
/// others where it hangs, whether or not it was given up before.
#[tokio::test]
async fn one_that_prepares_is_not_left_by_closing() {
    for given_up in [false, true] {
        let root = tempfile::tempdir().unwrap();
        let mut one = harness(root.path(), r#"{"driver.prepare": {"hang": 1}}"#);
        let command = &mut one.manifest.exec.as_mut().unwrap().command;
        let pid = lasting(root.path(), command);
        let (pool, call) = (pool(None), CancellationToken::new());
        let closes = async {
            let asked = async || heard(root.path(), "driver.prepare") > 0;
            until("it was not asked", asked).await;
            if given_up {
                call.cancel();
            }
            pool.close_within(Duration::from_secs(1)).await;
            assert!(is_gone(&pid), "{given_up}");
        };
        let (prepared, ()) = tokio::join!(pool.prepare(&one, &call), closes);
        assert!(prepared.is_err());
    }
}

/// An env driver whose input ended takes as long as it needs to go, whether what
/// it was preparing is done or given up.
#[tokio::test]
async fn an_env_driver_that_prepared_is_let_finish() {
    for says in [
        r#"{"driver.prepare": {"answer": {}}}"#,
        r#"{"driver.prepare": {"hang": 1}}"#,
    ] {
        let root = tempfile::tempdir().unwrap();
        let mut one = package(root.path(), "env-driver", says);
        let at = |name: &str| root.path().join(name);
        let command = &mut one.manifest.exec.as_mut().unwrap().command;
        let script = format!(
            "{}; cd {}; touch began; while [ -e closing ]; do sleep 0.02; done; touch closed",
            command.join(" "),
            root.path().display()
        );
        *command = vec!["sh".into(), "-c".into(), script];
        std::fs::write(at("closing"), "").unwrap();
        let pool = pool(None);
        let given_up = says.contains("hang");
        let call = CancellationToken::new();
        let heard = || std::fs::read_to_string(at("heard")).unwrap_or_default();
        let ends = async {
            until("it was not asked", async || {
                heard().contains("driver.prepare")
            })
            .await;
            if given_up {
                call.cancel();
            }
            until("its input did not end", async || at("began").exists()).await;
            // Whoever waits for it waits no longer than this.
            passes(Process::ENDING * 2).await;
        };
        let (prepared, ()) = tokio::join!(pool.prepare(&one, &call), ends);
        assert_eq!(prepared.is_err(), given_up, "{says}: {prepared:?}");
        passes(Process::ENDING * 2).await;

        std::fs::remove_file(at("closing")).unwrap();
        until("it was ended", async || at("closed").exists()).await;
    }
}

/// The call is given up, and says so.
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

/// One that takes long to get ready is let go on, is not asked twice, and is known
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

/// A driver that has not said hello by the time nobody waits for it is ended.
#[tokio::test]
async fn one_that_says_no_hello_is_ended_with_who_waited() {
    let root = tempfile::tempdir().unwrap();
    let mut one = harness(root.path(), r#"{"driver.hello": {"hang": 1}}"#);
    let pid = lasting(
        root.path(),
        &mut one.manifest.exec.as_mut().unwrap().command,
    );
    let pool = pool(None);
    let soon = Duration::from_secs(1);
    let (asked, ()) = tokio::join!(
        pool.info_within(&one, soon),
        until("it was not started", async || pid.exists())
    );
    assert_eq!(asked.unwrap(), None);
    until("it was left running", async || is_gone(&pid)).await;
}

/// As many that hang as are loaded at once keep no other
/// from being loaded: each is waited for from when its turn came.
#[tokio::test]
async fn those_that_hang_keep_no_other_from_being_loaded() {
    let root = tempfile::tempdir().unwrap();
    let pool = pool(None);
    let all = pool.0.loading.available_permits();
    pool.0.loading.forget_permits(all - 2);
    let of = |at: &str, says: &str| driver(&root.path().join(at), says).plugin;
    let hangs = r#"{"driver.hello": {"hang": 1}}"#;
    let (one, two, good) = (of("one", hangs), of("two", hangs), of("good", "{}"));
    // Long enough for the double to start in on a busy machine.
    let patience = Duration::from_secs(5);
    let (one, two, good) = tokio::join!(
        pool.info_within(&one, patience),
        pool.info_within(&two, patience),
        pool.info_within(&good, patience),
    );
    assert_eq!((one.unwrap(), two.unwrap()), (None, None));
    assert!(good.unwrap().is_some());
}

/// A process ended with all the others is not started again for what it was asked.
#[tokio::test]
async fn one_still_asked_as_they_are_closed_is_not_started_again() {
    let root = tempfile::tempdir().unwrap();
    let one = harness(root.path(), r#"{"driver.info": {"hang": 1}}"#);
    let pool = pool(None);
    let asked = {
        let (pool, one) = (pool.clone(), one.clone());
        tokio::spawn(async move { pool.info(&one).await })
    };
    until("it was not asked", async || {
        heard(root.path(), "driver.info") == 1
    })
    .await;
    pool.close().await;
    let said = tokio::time::timeout(Duration::from_secs(20), asked).await;
    let said = said.expect("it was asked again");
    assert_eq!(said.unwrap().unwrap_err().kind, "Cancelled");
    assert_eq!(hellos(root.path()), 1);
    assert!(pool.using(&one).await.is_err());
}

/// No more are loaded at once than the machine takes, and
/// one that takes long to say what it is, installing say, leaves its place to the next.
#[tokio::test]
async fn so_many_are_loaded_at_once() {
    let root = tempfile::tempdir().unwrap();
    let pool = pool(None);
    let all = pool.0.loading.available_permits();
    pool.0.loading.forget_permits(all - 2);
    let go = root.path().join("go");
    let waits = json!({ "driver.info": { "once": go } }).to_string();
    let of = |at: &str, says: &str| driver(&root.path().join(at), says).plugin;
    let each = ["one", "two", "three"].map(|at| of(at, &waits));
    let begun = || each.iter().filter(|one| hellos(&one.root) == 1).count();

    let patience = Duration::from_secs(5);
    let asked =
        futures_util::future::join_all(each.iter().map(|one| pool.info_within(one, patience)));
    let looks = async {
        until("two were not loaded", async || begun() == 2).await;
        tokio::time::sleep(Duration::from_millis(500)).await;
        assert_eq!(begun(), 2);
        until("the third was kept out", async || begun() == 3).await;
        assert!(!go.exists());
        std::fs::write(&go, "").unwrap();
    };
    let (asked, ()) = tokio::join!(asked, looks);
    assert!(asked[2].as_ref().unwrap().is_some());
}

/// A pool that is closed waits for no driver that is slow to say hello, and starts
/// none after.
#[tokio::test]
async fn a_pool_that_closes_gives_up_one_that_starts() {
    let root = tempfile::tempdir().unwrap();
    let mut one = harness(root.path(), r#"{"driver.hello": {"hang": 1}}"#);
    let pid = lasting(
        root.path(),
        &mut one.manifest.exec.as_mut().unwrap().command,
    );
    let pool = pool(None);
    let (asked, ()) = tokio::join!(pool.using(&one), async {
        until("it was not started", async || pid.exists()).await;
        let closes = tokio::time::timeout(Duration::from_secs(10), pool.close());
        closes.await.expect("it waits for the driver");
    });
    assert_eq!(asked.err().unwrap().kind, "Cancelled");
    until("it was left running", async || is_gone(&pid)).await;
    std::fs::remove_file(&pid).unwrap();
    assert!(pool.using(&one).await.is_err());
    assert!(!pid.exists());
}

/// A pool that rests ends what nobody uses, and the rest once nobody does; one
/// used anew is kept again.
#[tokio::test]
async fn a_pool_that_rests_keeps_what_is_used() {
    let root = tempfile::tempdir().unwrap();
    let one = harness(root.path(), "{}");
    let pool = pool(None);
    drop(pool.using(&one).await.unwrap());
    let slot = lock(&pool.0.held)[root.path()].clone();
    let is_kept = async || slot.process.lock().await.is_some();
    pool.rests();
    until("one nobody uses is kept", async || !is_kept().await).await;
    let used = pool.using(&one).await.unwrap();
    pool.rests();
    tokio::time::sleep(Duration::from_millis(300)).await;
    assert!(is_kept().await && !used.is_closed());
    drop(used);
    until("one used no more is kept", async || !is_kept().await).await;
    drop(pool.using(&one).await.unwrap());
    tokio::time::sleep(Duration::from_millis(300)).await;
    assert!(is_kept().await, "it goes on resting");
}

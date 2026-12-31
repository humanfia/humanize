//! Which package a harness is known by, and what that says as it is edited.

use crate::wire::harness::DriverInfo;

use super::*;
use crate::plugins::drivers::files::files;
use crate::plugins::drivers::telling::{Answer, LATER, Written};
use crate::plugins::{Hosting, Lacking, Python, Unusable, Wanted};
use crate::store::backends::Backends;
use crate::store::epics::Harnesses as _;
use crate::trace::drivers::{Drivers as Reads, Logs as _};

fn python() -> Python {
    Python {
        program: "/nowhere/python".into(),
        path: Vec::new(),
        version: "3.13.1".into(),
        implementation: "cpython".into(),
        platform: "linux-x86_64".into(),
    }
}

/// REQ-DAEMON-016: a process that died once is no package that will not load: it is asked again
/// before the one behind it is driven, and that one is where it dies again.
#[tokio::test]
async fn one_whose_process_died_once_is_still_the_one_driven() {
    let root = tempfile::tempdir().unwrap();
    let places = Places::under(root.path());
    let none = Hosting::Found(Err("no Python".to_owned().into()));
    let died = root.path().join("died");
    let once = json!({ "driver.info": { "die": 9, "first": died } }).to_string();
    let behind = driver(&root.path().join("behind"), "{}");
    let of = |at: &str, says: &str| driver(&root.path().join(at), says);

    let nearest = of("once", &once);
    let pool = pool(None);
    let (one, said) = pool
        .first(&places, &nearest, [&behind], &none, Wanted::Known)
        .await;
    assert_eq!((one.at.as_path(), said.is_ok()), (&*nearest.at, true));
    assert_eq!(hellos(&nearest.at), 2);

    let nearest = of("always", r#"{"driver.info": {"die": 9}}"#);
    let (one, said) = pool
        .first(&places, &nearest, [&behind], &none, Wanted::Known)
        .await;
    assert_eq!((one.at.as_path(), said.is_ok()), (&*behind.at, true));

    // Nor one whose process could not be started.
    let nearest = of("starts", r#"{"driver.hello": {"die": 9}}"#);
    let (says, tries) = (nearest.at.join("says.json"), nearest.at.join("tries"));
    let mut late = nearest.clone();
    let command = &mut late.plugin.manifest.exec.as_mut().unwrap().command;
    let (says, tries) = (says.display(), tries.display());
    let mends = format!(
        "test -e {tries} && rm -f {says}; touch {tries}; exec {}",
        command.join(" ")
    );
    *command = vec!["sh".into(), "-c".into(), mends];
    let (one, said) = pool
        .first(&places, &late, [&behind], &none, Wanted::Known)
        .await;
    assert_eq!((one.at.as_path(), said.is_ok()), (&*late.at, true));
}

/// REQ-DAEMON-016: where none behind one that will not load does, the first there that only waits
/// for its dependencies is the one to drive, which installs them.
#[tokio::test]
async fn one_behind_that_waits_for_its_dependencies_is_driven() {
    let root = tempfile::tempdir().unwrap();
    let places = Places::under(root.path());
    let dies = r#"{"driver.info": {"die": 9}}"#;
    let of = |at: &str, says: &str| driver(&root.path().join(at), says);
    let (nearest, broken, loads) = (of("nearest", dies), of("broken", dies), of("loads", "{}"));
    let mut waits = of("waits", "{}");
    waits.plugin.manifest.dependencies = vec!["six".into()];
    let (pool, python) = (pool(None), Hosting::Found(Ok(python())));
    let said = pool.profiled(&places, &waits, &python).await;
    assert!(said.unwrap_err().passes());

    let behind = [&broken, &waits];
    let (one, said) = pool
        .first(&places, &nearest, behind, &python, Wanted::Known)
        .await;
    assert_eq!(one.at, waits.at);
    assert!(matches!(said, Err(Unusable::Unready(_))));
    // One that loads as it is goes before it.
    let behind = [&waits, &loads];
    let (one, said) = pool
        .first(&places, &nearest, behind, &python, Wanted::Known)
        .await;
    assert_eq!((one.at.as_path(), said.is_ok()), (&*loads.at, true));
}

/// REQ-DAEMON-041: a driver whose process goes, that the machine has no room for, or that waits for
/// its dependencies may be used the next time; one that will not load, or that is no program, may
/// not. Behind one that will not, one that may the next time is the one to drive.
#[tokio::test]
async fn what_may_be_used_the_next_time_is_told_from_what_may_not() {
    let root = tempfile::tempdir().unwrap();
    let places = Places::under(root.path());
    let none = Hosting::Found(Err("no Python".to_owned().into()));
    let of = |at: &str, says: &str| driver(&root.path().join(at), says);
    let refuses = r#"{"driver.info": {"refuse": ["HarnessUnrecoverable", "It will not load."]}}"#;
    let (broken, dies) = (
        of("broken", refuses),
        of("dies", r#"{"driver.info": {"die": 9}}"#),
    );
    let mut missing = of("missing", "{}");
    missing.plugin.manifest.exec.as_mut().unwrap().command = vec!["/nowhere/at-all".into()];
    let pool = pool(None);
    for one in [&broken, &missing] {
        let said = pool.profiled(&places, one, &none).await.unwrap_err();
        assert!(
            matches!(said, Unusable::Refused(_)) && !said.passes(),
            "{said}"
        );
    }
    let said = pool.profiled(&places, &dies, &none).await.unwrap_err();
    assert!(
        matches!(said, Unusable::Dropped(_)) && said.passes(),
        "{said}"
    );

    let (one, said) = pool
        .first(&places, &broken, [&missing, &dies], &none, Wanted::Known)
        .await;
    assert_eq!(
        (one.at.as_path(), said.unwrap_err().passes()),
        (&*dies.at, true)
    );
    let (one, said) = pool
        .first(&places, &dies, [&broken], &none, Wanted::Known)
        .await;
    assert_eq!(
        (one.at.as_path(), said.unwrap_err().passes()),
        (&*dies.at, true)
    );
    let (one, said) = pool
        .first(&places, &broken, [&missing], &none, Wanted::Known)
        .await;
    assert_eq!(
        (one.at.as_path(), said.unwrap_err().passes()),
        (&*broken.at, false)
    );
}

/// REQ-DAEMON-036: a driver that keeps files beside its program, as the double does what it heard,
/// is not another for it: its process goes on, whoever looks what it says it is.
#[tokio::test(flavor = "multi_thread")]
async fn one_that_writes_in_its_own_package_is_not_started_for_it() {
    let root = tempfile::tempdir().unwrap();
    let places = Places::under(root.path());
    let one = driver(&places.harnessdrivers_dir().join("one"), "{}");
    let pool = pool(None);
    let logs = Reads::at(places.clone(), pool.clone()).reading();
    for _ in 0..3 {
        assert!(logs.info("one").await.is_some());
    }
    assert_eq!(hellos(&one.at), 1);
    let process = pool.using(&one.plugin).await.unwrap();

    let backends = Backends::new(places, pool.clone(), Handle::current());
    let named = move || (0..3).all(|_| backends.named("one").unwrap().is_some());
    assert!(tokio::task::spawn_blocking(named).await.unwrap());
    assert_eq!(hellos(&one.at), 1);
    assert!(pool.using(&one.plugin).await.unwrap().is(&process));

    // One edited where it is is asked in a process apart, once.
    std::fs::write(one.at.join("says.json"), "{} ").unwrap();
    for _ in 0..3 {
        assert!(logs.info("one").await.is_some());
    }
    assert_eq!(hellos(&one.at), 2);
    assert!(pool.using(&one.plugin).await.unwrap().is(&process));
    assert!(!process.is_closed());
}

/// A driver in a directory, with some files beside it, that runs a line of shell each time it
/// starts.
fn starts(at: &Path, files: &[&str], line: &str) {
    driver(at, "{}");
    for file in files {
        let file = at.join(file);
        std::fs::create_dir_all(file.parent().unwrap()).unwrap();
        std::fs::write(file, "").unwrap();
    }
    let program = concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/tests/doubles/driver/driver.py"
    );
    let manifest = std::fs::read_to_string(at.join(FILE)).unwrap();
    let before = manifest.split("command = ").next().unwrap();
    let command = json!([
        "sh",
        "-c",
        format!("{line}; exec python3 {program}"),
        "beside"
    ]);
    std::fs::write(at.join(FILE), format!("{before}command = {command}\n")).unwrap();
}

/// REQ-DAEMON-038: a driver edited as it is asked what it is, by whoever works on it, is one edited:
/// what it said then may be of its program as it was, whichever of its files that was.
#[tokio::test(flavor = "multi_thread")]
async fn one_edited_as_it_is_asked_is_asked_again() {
    for edited in ["parts/more.py", "parts/more.js", "hmz.toml", "beside"] {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        let at = places.harnessdrivers_dir().join("one");
        let (says, once) = (at.join(edited), root.path().join("once"));
        let (says, once) = (says.display(), once.display());
        let edits = format!("test -e {once} || echo '# more' >> {says}; touch {once}");
        starts(&at, &["parts/more.py", "parts/more.js", "beside"], &edits);
        let logs = Reads::at(places, pool(None)).reading();
        for _ in 0..3 {
            assert!(logs.info("one").await.is_some());
        }
        assert_eq!(hellos(&at), 2, "{edited}");
        std::fs::write(at.join("parts/more.js"), "edited").unwrap();
        for _ in 0..3 {
            assert!(logs.info("one").await.is_some());
        }
        assert_eq!(hellos(&at), 3, "{edited}");
    }
}

/// REQ-DAEMON-038: a driver edited each time it was asked is looked at still: whichever of its files
/// is edited next, it is asked again.
#[tokio::test(flavor = "multi_thread")]
async fn one_edited_whenever_it_was_asked_is_asked_again_once_edited() {
    for edited in ["parts/more.py", "parts/more.js", "beside"] {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        let at = places.harnessdrivers_dir().join("one");
        let (says, asked) = (at.join(edited), root.path().join("asked"));
        let (file, asked) = (says.display(), asked.display());
        let edits =
            format!("echo >> {asked}; test $(wc -l < {asked}) -gt 2 || echo '# more' >> {file}");
        starts(&at, &["parts/more.py", "parts/more.js", "beside"], &edits);
        let logs = Reads::at(places, pool(None)).reading();
        for asked in [2, 3] {
            for _ in 0..3 {
                assert!(logs.info("one").await.is_some());
            }
            assert_eq!(hellos(&at), asked, "{edited}");
            std::fs::write(&says, "edited").unwrap();
        }
    }
}

/// REQ-DAEMON-038: a driver that writes a file of its own package each time it starts is not one
/// edited each time: only what somebody else writes there has it asked again.
#[tokio::test(flavor = "multi_thread")]
async fn one_that_writes_its_own_files_as_it_starts_is_not_asked_for_ever() {
    for own in ["parts/made.py", "parts/made.json"] {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        let at = places.harnessdrivers_dir().join("one");
        let made = at.join(own);
        starts(
            &at,
            &[own, "more.py"],
            &format!("echo made > {}", made.display()),
        );
        let logs = Reads::at(places, pool(None)).reading();
        for _ in 0..4 {
            assert!(logs.info("one").await.is_some());
        }
        assert_eq!(hellos(&at), 2, "{own}");
        std::fs::write(at.join("more.py"), "edited").unwrap();
        for _ in 0..3 {
            assert!(logs.info("one").await.is_some());
        }
        assert_eq!(hellos(&at), 3, "{own}");
    }
}

/// REQ-DAEMON-038: nor is one that writes on in a file that its package had already, as the double
/// does of each call: it is asked a few times, however often it is called and looked at, and again
/// once another of its files is edited, or its manifest.
#[tokio::test(flavor = "multi_thread")]
async fn one_that_writes_a_file_of_its_own_at_every_call_is_not_asked_for_ever() {
    let root = tempfile::tempdir().unwrap();
    let places = Places::under(root.path());
    let one = driver(&places.harnessdrivers_dir().join("one"), "{}");
    for file in ["heard", "more.py"] {
        std::fs::write(one.at.join(file), "").unwrap();
    }
    let pool = pool(None);
    let logs = Reads::at(places, pool.clone()).reading();
    let looks = async |aliases: &[&str]| {
        for _ in 0..8 {
            let info = logs.info("one").await.unwrap();
            assert_eq!(info.profile.aliases, aliases);
            let nothing = json!({});
            let called = pool.call::<Value>(&one.plugin, method::DRIVER_INFO, &nothing, PREPARING);
            called.await.unwrap();
        }
    };
    looks(&["one"]).await;
    assert_eq!(hellos(&one.at), 3);
    std::fs::write(one.at.join("more.py"), "edited").unwrap();
    looks(&["one"]).await;
    assert_eq!(hellos(&one.at), 4);
    // Its manifest alone edited, it is what that says, in the process everybody asks and apart.
    let manifest = std::fs::read_to_string(one.at.join(FILE)).unwrap();
    let edited = format!("{manifest}[driver]\naliases = [\"uno\"]\n");
    std::fs::write(one.at.join(FILE), edited).unwrap();
    looks(&["one", "uno"]).await;
    assert_eq!(hellos(&one.at), 6);
}

/// REQ-DAEMON-038: a file that was written each time a driver was asked may be one that somebody
/// works on: an edit of it alone has the driver asked again after a while.
#[tokio::test]
async fn an_edit_of_a_file_its_driver_seems_to_write_is_seen_after_a_while() {
    let root = tempfile::tempdir().unwrap();
    let one = driver(root.path(), "{}");
    let info = logs_info(&pool(None), &one).await;
    tokio::time::pause();
    let file = one.at.join("more.py");
    std::fs::write(&file, "").unwrap();
    let mut before = Written::default();
    for times in 1..5_usize {
        let of = files(&one.at);
        std::fs::write(&file, "#".repeat(times)).unwrap();
        let answer = Answer::now(&one.at, of, Ok(info.clone()), &before);
        assert_eq!(answer.written[&file], times);
        if times > 1 {
            assert!(answer.holds(), "{times}");
        }
        std::fs::write(&file, "edited").unwrap();
        assert_eq!(answer.holds(), times > 2, "{times}");
        tokio::time::advance(LATER).await;
        assert!(!answer.holds(), "{times}");
        before = answer.written;
    }
}

/// REQ-DAEMON-038: what a driver said of its program as it was before a file of it was saved, which
/// fell twice in a row in the time it was asked, is kept for a while only, whether or not it is
/// edited again.
#[tokio::test]
async fn an_edit_as_a_driver_is_asked_again_is_seen_after_a_while() {
    let root = tempfile::tempdir().unwrap();
    let one = driver(root.path(), "{}");
    let info = logs_info(&pool(None), &one).await;
    tokio::time::pause();
    let file = one.at.join("more.py");
    std::fs::write(&file, "").unwrap();
    let mut before = Written::default();
    for (saved, holds) in [("#", false), ("##", true)] {
        let of = files(&one.at);
        std::fs::write(&file, saved).unwrap();
        let answer = Answer::now(&one.at, of, Ok(info.clone()), &before);
        assert_eq!(answer.holds(), holds, "{saved}");
        tokio::time::advance(LATER).await;
        assert!(!answer.holds(), "{saved}");
        before = answer.written;
    }
    // One that nobody wrote anything of meanwhile is kept for as long as that is so.
    let answer = Answer::now(&one.at, files(&one.at), Ok(info), &before);
    tokio::time::advance(LATER * 2).await;
    assert!(answer.holds());
}

/// REQ-DAEMON-038: a driver that keeps the last few logs of its own in its package, each called anew,
/// is not asked at every look for the one it takes away as it starts.
#[tokio::test(flavor = "multi_thread")]
async fn one_that_prunes_its_own_logs_as_it_starts_is_not_asked_for_ever() {
    let root = tempfile::tempdir().unwrap();
    let places = Places::under(root.path());
    let at = places.harnessdrivers_dir().join("one");
    let (logs, count) = (at.join("logs"), root.path().join("count"));
    let (logs, count) = (logs.display(), count.display());
    let prunes = format!(
        "echo >> {count}; touch {logs}/2$(wc -l < {count}); rm {logs}/$(ls {logs} | head -n 1)"
    );
    starts(&at, &["more.py", "logs/11", "logs/12", "logs/13"], &prunes);
    let logs = Reads::at(places, pool(None)).reading();
    for _ in 0..6 {
        assert!(logs.info("one").await.is_some());
    }
    assert_eq!(hellos(&at), 2);
    std::fs::write(at.join("more.py"), "edited").unwrap();
    for _ in 0..6 {
        assert!(logs.info("one").await.is_some());
    }
    assert_eq!(hellos(&at), 3);
}

/// REQ-DAEMON-038: nor is one that takes one away at every call, once it did as it was asked several
/// times in a row; what else is edited has it asked at once.
#[tokio::test]
async fn one_that_prunes_its_own_logs_at_every_call_is_not_asked_for_ever() {
    let root = tempfile::tempdir().unwrap();
    let one = driver(root.path(), "{}");
    let info = logs_info(&pool(None), &one).await;
    tokio::time::pause();
    let log = |nth: usize| one.at.join(format!("{nth}.log"));
    let more = one.at.join("more.py");
    std::fs::write(&more, "").unwrap();
    for nth in 0..4 {
        std::fs::write(log(nth), "").unwrap();
    }
    let prunes = |nth: usize| {
        std::fs::write(log(nth + 4), "").unwrap();
        std::fs::remove_file(log(nth)).unwrap();
    };
    let mut before = Written::default();
    for times in 1..5_usize {
        let of = files(&one.at);
        prunes(2 * times - 2);
        let answer = Answer::now(&one.at, of, Ok(info.clone()), &before);
        prunes(2 * times - 1);
        assert_eq!(answer.holds(), times > 2, "{times}");
        std::fs::write(&more, "#".repeat(times)).unwrap();
        assert!(!answer.holds(), "{times}");
        before = answer.written;
    }
}

/// REQ-DAEMON-036, REQ-DAEMON-038: an edited driver that does not say what it is keeps no other
/// edited one from saying so.
#[tokio::test(flavor = "multi_thread")]
async fn one_edited_that_hangs_keeps_no_other_from_being_asked() {
    let root = tempfile::tempdir().unwrap();
    let places = Places::under(root.path());
    let of = |id: &str| {
        let one = driver(&places.harnessdrivers_dir().join(id), "{}");
        let manifest = std::fs::read_to_string(one.at.join(FILE)).unwrap();
        let named = manifest.replace("id = \"one\"", &format!("id = \"{id}\""));
        std::fs::write(one.at.join(FILE), named).unwrap();
        one.at
    };
    let (hangs, good) = (of("hangs"), of("good"));
    let pool = pool(None);
    let logs = Arc::new(Reads::at(places.clone(), pool.clone()).reading());
    for one in ["hangs", "good"] {
        assert!(logs.info(one).await.is_some());
    }
    std::fs::write(hangs.join("says.json"), r#"{"driver.info": {"hang": 1}}"#).unwrap();
    std::fs::write(good.join("says.json"), "{} ").unwrap();
    let waits = {
        let logs = logs.clone();
        tokio::spawn(async move { logs.info("hangs").await })
    };
    until("it was not asked anew", async || {
        heard(&hangs, "driver.info") == 2
    })
    .await;
    // Less than the time the other is given to answer, and long enough for a busy machine.
    let said = tokio::time::timeout(Duration::from_secs(30), logs.info("good")).await;
    assert!(said.expect("it waits for the other").is_some());
    assert!(!waits.is_finished());
    assert_eq!(hellos(&good), 2);
    waits.abort();
    pool.close().await;
}

/// REQ-DAEMON-038: whoever asks of one edited driver at once is answered what one process of it says.
#[tokio::test(flavor = "multi_thread")]
async fn one_edited_is_asked_once_for_all_who_ask() {
    let root = tempfile::tempdir().unwrap();
    let places = Places::under(root.path());
    let one = driver(&places.harnessdrivers_dir().join("one"), "{}");
    let logs = Reads::at(places, pool(None)).reading();
    assert!(logs.info("one").await.is_some());
    std::fs::write(one.at.join("says.json"), "{} ").unwrap();
    let (first, second) = tokio::join!(logs.info("one"), logs.info("one"));
    assert!(first.is_some() && first == second);
    assert_eq!(hellos(&one.at), 2);
}

/// REQ-DAEMON-016: to drive an agent, what a package depends on is installed as it is looked at, and
/// one that proves not to load then is passed over at once.
#[tokio::test]
async fn one_to_drive_an_agent_by_is_installed_first() {
    let root = tempfile::tempdir().unwrap();
    let places = Places::under(root.path());
    let cache = format!(
        "XDG_CACHE_HOME={}",
        places.cache.parent().unwrap().display()
    );
    let wants = |at: &str, says: &str| {
        let mut one = driver(&root.path().join(at), says);
        let file = one.at.join(FILE);
        let text = std::fs::read_to_string(&file).unwrap();
        let text = text.replace("[exec]", &format!("dependencies = [\"{at}\"]\n[exec]"));
        std::fs::write(&file, text).unwrap();
        // Of a driver that is a program its manifest reads none, which the double does.
        one.plugin.manifest.dependencies = vec![at.to_owned()];
        let command = &mut one.plugin.manifest.exec.as_mut().unwrap().command;
        command.splice(..0, ["env".to_owned(), cache.clone()]);
        one
    };
    let nearest = wants("nearest", r#"{"driver.info": {"die": 9}}"#);
    let (waits, loads) = (
        wants("waits", "{}"),
        driver(&root.path().join("loads"), "{}"),
    );
    let (pool, python) = (pool(None), Hosting::Found(Ok(python())));

    let behind = [&waits, &loads];
    let one = pool.first(&places, &nearest, behind, &python, Wanted::Driven);
    let (one, said) = one.await;
    assert_eq!((one.at.as_path(), said.is_ok()), (&*waits.at, true));
    assert_eq!(heard(&nearest.at, "driver.prepare"), 1);
    assert_eq!(heard(&waits.at, "driver.prepare"), 1);
    assert_eq!(hellos(&loads.at), 0);
}

/// REQ-DAEMON-036: one edited into what does not load still logs where it did, and one whose
/// process died once as it was asked anew is taken as it is now.
#[tokio::test(flavor = "multi_thread")]
async fn one_that_fails_apart_logs_where_it_did() {
    let root = tempfile::tempdir().unwrap();
    let places = Places::under(root.path());
    let one = driver(&places.harnessdrivers_dir().join("one"), "{}");
    let pool = pool(None);
    let logs = Reads::at(places.clone(), pool.clone()).reading();
    assert!(logs.info("one").await.is_some());
    let backends = Arc::new(Backends::new(places, pool.clone(), Handle::current()));
    let home = async || {
        let backends = backends.clone();
        let named = tokio::task::spawn_blocking(move || backends.named("one").unwrap());
        named.await.unwrap().unwrap().profile.home_dir
    };
    let edits = |says: &Value| {
        std::fs::write(one.at.join("says.json"), says.to_string()).unwrap();
    };

    edits(&json!({ "driver.info": { "die": 9 } }));
    assert_eq!(home().await, ".one");
    assert_eq!(hellos(&one.at), 3);
    assert!(logs.info("one").await.is_none());

    let mut said = json!(logs_info(&pool, &one).await);
    said["profile"]["home_dir"] = json!(".other");
    let once = root.path().join("died");
    edits(&json!({
        "driver.hello": { "die": 9, "first": once }, "driver.info": { "answer": said },
    }));
    assert_eq!(home().await, ".other");
    said["profile"]["name"] = json!("two");
    edits(&json!({ "driver.info": { "answer": said } }));
    assert_eq!(home().await, ".one");
}

/// REQ-DAEMON-036: a harness whose package was put in its place again logs where it did once no
/// driver is started any more, as in a runner that ends, whatever package of its id is behind it.
#[tokio::test(flavor = "multi_thread")]
async fn one_installed_again_logs_where_it_did_as_its_pool_ends() {
    let root = tempfile::tempdir().unwrap();
    let places = Places::under(root.path());
    let at = places.harnessdrivers_dir().join("one");
    let one = driver(&at, "{}");
    let mut said = json!(logs_info(&pool(None), &one).await);
    said["profile"]["home_dir"] = json!(".mine");
    let says = json!({ "driver.info": { "answer": said } }).to_string();
    std::fs::write(at.join("says.json"), &says).unwrap();
    let pool = pool(None);
    let backends = Arc::new(Backends::new(places, pool.clone(), Handle::current()));
    let home = async || {
        let backends = backends.clone();
        let named = tokio::task::spawn_blocking(move || backends.named("one").unwrap());
        named.await.unwrap().unwrap().profile.home_dir
    };
    assert_eq!(home().await, ".mine");
    std::fs::rename(&at, root.path().join("before")).unwrap();
    driver(&at, &says);
    pool.close().await;
    assert_eq!(home().await, ".mine");
    assert_eq!(hellos(&at), 0);
}

/// REQ-DAEMON-088: a driver whose Python could not be brought may be used the next time, and one there
/// is no Python for at all may not.
#[tokio::test]
async fn one_whose_python_was_not_brought_may_be_used_later() {
    let root = tempfile::tempdir().unwrap();
    let places = Places::under(root.path());
    let mut one = driver(&root.path().join("one"), "{}");
    one.plugin.manifest.format = "0".to_owned();
    let pool = pool(None);
    for passes in [true, false] {
        let why = "no Python".to_owned();
        let lacks = Hosting::Found(Err(Lacking { why, passes }));
        let said = pool.profiled(&places, &one, &lacks).await.unwrap_err();
        assert_eq!((said.passes(), &*said.to_string()), (passes, "no Python"));
    }
}

/// REQ-DAEMON-036: what a package said it is is known once the one behind it is driven instead.
#[tokio::test(flavor = "multi_thread")]
async fn one_that_loaded_is_known_once_another_is_driven() {
    let root = tempfile::tempdir().unwrap();
    let places = Places::under(root.path());
    let none = Hosting::Found(Err("no Python".to_owned().into()));
    let nearest = driver(&root.path().join("nearest"), "{}");
    let behind = driver(&root.path().join("behind"), "{}");
    let pool = pool(None);
    assert!(pool.kept(&nearest).is_none());
    let said = pool.profiled(&places, &nearest, &none).await.unwrap();
    std::fs::write(
        nearest.at.join("says.json"),
        r#"{"driver.info": {"refuse": ["HarnessUnrecoverable", "It will not load."]}}"#,
    )
    .unwrap();
    pool.forget(&nearest.plugin.root).await;
    let (one, _) = pool
        .first(&places, &nearest, [&behind], &none, Wanted::Known)
        .await;
    assert_eq!(one.at, behind.at);
    assert!(Arc::ptr_eq(&pool.kept(&nearest).unwrap(), &said));
    // What another harness said there is none of its.
    let mut other = nearest.clone();
    other.plugin.manifest.id = "two".into();
    assert!(pool.kept(&other).is_none());
}

/// What the one there is of a driver says it is.
async fn logs_info(pool: &Drivers, one: &Driver) -> DriverInfo {
    (*pool.info(&one.plugin).await.unwrap().unwrap()).clone()
}

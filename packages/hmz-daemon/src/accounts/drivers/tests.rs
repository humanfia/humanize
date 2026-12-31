//! What a driver says it is and needs, over a double that answers when it is let.

use crate::wire::harness::Installing;
use serde_json::json;

use super::*;

fn answers(installed: bool, ready: bool) -> Option<InstallCheckResult> {
    let missing = if installed { "" } else { "it" };
    Some(InstallCheckResult {
        installed,
        missing: missing.to_owned(),
        ready,
    })
}

/// The harnesses that are the user's: Humanize's own are always there, and none of them is a double.
fn theirs(places: &Places) -> Known {
    let theirs = |one: &&Harness| match &one.source {
        Source::Driver(driver) => !driver.is_builtin(),
        Source::Added(_) => true,
    };
    let known = Known::read(places);
    Known::new(known.iter().filter(theirs).cloned().collect())
}

/// REQ-DAEMON-016 (A driver that does not answer): a driver that fails to say what it needs is
/// asked once more in a fresh process, and that it failed is no answer to keep.
#[tokio::test]
async fn a_driver_that_fails_to_say_what_it_needs_is_asked_again() {
    let home = tempfile::tempdir().unwrap();
    let places = Places::under(home.path());
    let at = places.data.join("harnessdrivers/one");
    std::fs::create_dir_all(&at).unwrap();
    let double = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/doubles/told");
    let program = "harness_driver.py";
    std::fs::copy(double.join(program), at.join(program)).unwrap();
    let manifest = "format = \"1\"\ntype = \"harness-driver\"\nid = \"one\"\nname = \"one\"\n\n\
                    [exec]\ncommand = [\"python3\", \"harness_driver.py\"]\n";
    std::fs::write(at.join("hmz.toml"), manifest).unwrap();
    let install = Some(Installing {
        requirement: "it".to_owned(),
        programless: true,
    });
    let info = DriverInfo {
        install,
        ..added("one")
    };
    std::fs::write(at.join("info.json"), serde_json::to_string(&info).unwrap()).unwrap();
    let fails = |all: &str| std::fs::write(at.join("fails.json"), all).unwrap();
    let asked = || {
        let heard = std::fs::read_to_string(at.join("heard.jsonl")).unwrap();
        ["driver.hello", "install.check"].map(|one| heard.matches(one).count())
    };
    let drivers = Drivers::new(places.clone(), Pool::own());
    let known = theirs(&places);
    let one = &drivers.told(&known).await[0];
    let (mine, other) = (Path::new("/mine"), Path::new("/other"));
    let soon = Duration::from_secs(5);

    // One no answer was ever had of is not installed, which is not kept.
    fails(r#"["die", "refuse"]"#);
    let none = drivers.install(one, mine).await.unwrap();
    assert!(!none.installed && !none.ready);
    assert_eq!(asked(), [2, 2]);
    fails(r#"["refuse"]"#);
    assert_eq!(drivers.install(one, mine).await, answers(true, true));
    assert_eq!(asked(), [3, 4]);

    // What it said last holds where it fails twice, and is asked again all the same.
    tokio::time::pause();
    tokio::time::advance(INSTALLED).await;
    tokio::time::resume();
    std::fs::write(at.join("missing"), "").unwrap();
    fails(r#"["hang", "die"]"#);
    let said = drivers.install_within(one, mine, soon).await;
    assert_eq!(said, answers(true, true));
    fails(r#"["die", "die"]"#);
    assert_eq!(drivers.install(one, other).await, answers(true, false));
    for of in [mine, other] {
        assert_eq!(drivers.install(one, of).await, answers(false, false));
    }
    drivers.pool.close().await;
}

/// Installs a driver which says what it is once its `info.wait` is gone, and where it is.
fn holds_back(places: &Places, id: &str) -> PathBuf {
    let at = places.data.join("harnessdrivers").join(id);
    std::fs::create_dir_all(&at).unwrap();
    let double = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/doubles/told");
    let program = "harness_driver.py";
    std::fs::copy(double.join(program), at.join(program)).unwrap();
    let manifest = format!(
        "format = \"1\"\ntype = \"harness-driver\"\nid = \"{id}\"\nname = \"{id}\"\n\n\
         [exec]\ncommand = [\"python3\", \"{program}\"]\n"
    );
    std::fs::write(at.join("hmz.toml"), manifest).unwrap();
    let info = serde_json::to_string(&added(id)).unwrap();
    std::fs::write(at.join("info.json"), info).unwrap();
    std::fs::write(at.join("info.wait"), "").unwrap();
    at
}

/// Those that are not ready are waited for together, and one that is ready is told all the same.
/// What is asked of one then is told that it is getting ready, not that it is missing.
#[tokio::test]
async fn those_that_are_not_ready_are_waited_for_together() {
    let home = tempfile::tempdir().unwrap();
    let places = Places::under(home.path());
    let [ready, cat, one] = ["ready", "cat", "one"].map(|id| holds_back(&places, id));
    std::fs::remove_file(ready.join("info.wait")).unwrap();
    let drivers = Drivers::new(places.clone(), Pool::own());
    let known = theirs(&places);
    // What this one says is kept.
    drivers.tell(known.named("ready").unwrap()).await.unwrap();
    let moves = async {
        while ![&cat, &one]
            .iter()
            .all(|at| at.join("heard.jsonl").exists())
        {
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
        // Its process is up before whoever waits for it may have begun to: that comes first.
        tokio::task::yield_now().await;
        tokio::time::pause();
        tokio::time::advance(Duration::from_mins(1)).await;
        tokio::time::resume();
    };
    let asked = async { tokio::join!(drivers.told(&known), moves).0 };
    // Less than a minute for each.
    let told = tokio::time::timeout(Duration::from_secs(90), asked).await;
    let told = told.expect("they were waited for one after another");
    assert_eq!(told.len(), 3);

    let account: Account = serde_json::from_value(json!({"cli": "sh", "name": "work"})).unwrap();
    for one in &told {
        if one.id() == "ready" {
            assert!(one.info.is_some() && !one.pending && !one.passing);
            continue;
        }
        assert!(one.pending && one.passing && one.info.is_none());
        assert_eq!(drivers.installed(one).await, one.id() == "cat");
        assert!(drivers.usable(one, account.clone()).await);
        let why = drivers.models(one, None, false).await.unwrap_err().message;
        let getting = format!("The driver {} is still getting ready.", one.id());
        assert_eq!(why, getting);
    }
    drivers.pool.close().await;
}

//! How long a driver is waited for, by a clock of the test's own.

use super::*;
use crate::seam::fake::FakeClock;

/// Waits for something a process does.
async fn until(is: impl Fn() -> bool) {
    for _ in 0..3000 {
        if is() {
            return;
        }
        tokio::time::sleep(Duration::from_millis(10)).await;
    }
    panic!("it never came");
}

/// Installs a driver which says what it is once its `info.wait` is gone, and where it is.
fn holds_back(places: &Places, id: &str) -> std::path::PathBuf {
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

/// One that installs what it needs first is not ready meanwhile, is not asked twice, and is
/// given fifteen minutes for it.
#[tokio::test]
async fn a_driver_that_takes_its_time_is_waited_for() {
    let home = tempfile::tempdir().unwrap();
    let places = Places::under(home.path());
    let at = holds_back(&places, "slow");
    let holds = || std::fs::write(at.join("info.wait"), "").unwrap();
    let asked = || {
        let heard = std::fs::read_to_string(at.join("heard.jsonl")).unwrap_or_default();
        heard.matches("driver.info").count()
    };

    let clock = FakeClock::new(false);
    let drivers = Drivers::over(places.clone(), clock.clone());
    let known = Known::read(&places);
    let slow = known.iter().next().unwrap();
    // Where the clock is once whoever asks has been told.
    let is_told = async |drivers: &Drivers, by: Duration| {
        let told = drivers.told(&known);
        let moves = async {
            until(|| asked() > 0).await;
            clock.passes(by);
        };
        let (told, ()) = tokio::join!(told, moves);
        told.into_iter().next().unwrap()
    };
    let minutes = |some| Duration::from_mins(some);
    let one = is_told(&drivers, minutes(1)).await;
    assert!(one.pending && one.info.is_none());
    let (why, ()) = tokio::join!(drivers.info(slow), async {
        tokio::task::yield_now().await;
        clock.passes(minutes(13));
    });
    let why = why.unwrap_err().message;
    assert_eq!(why, "The driver slow is still getting ready.");
    std::fs::remove_file(at.join("info.wait")).unwrap();
    assert_eq!(drivers.info(slow).await.unwrap().profile.name, "slow");
    assert_eq!(asked(), 1);

    // Another that never says is given up, and is no harness then.
    std::fs::remove_file(at.join("heard.jsonl")).unwrap();
    holds();
    let drivers = Drivers::over(places.clone(), clock.clone());
    assert!(is_told(&drivers, minutes(1)).await.pending);
    clock.passes(minutes(14));
    let one = drivers.told(&known).await.remove(0);
    assert!(!one.pending && one.info.is_none());
    let why = drivers.info(slow).await.unwrap_err().message;
    assert_eq!(why, "it did not answer in 900s");
}

/// However many are not ready, and only some are asked at once, they are waited for a minute in
/// all; and what is asked of one then is told that it is getting ready, not that it is missing.
#[tokio::test]
async fn those_that_are_not_ready_are_waited_for_together() {
    let home = tempfile::tempdir().unwrap();
    let places = Places::under(home.path());
    let names = ["cat", "ls", "one", "sh", "three", "two"];
    let all = names.map(|id| holds_back(&places, id));
    let clock = FakeClock::new(false);
    let drivers = Drivers::over(places.clone(), clock.clone());
    let known = Known::read(&places);
    let moves = async {
        until(|| {
            let asked = all.iter().filter(|at| at.join("heard.jsonl").exists());
            asked.count() >= AT_ONCE
        })
        .await;
        clock.passes(Duration::from_mins(1));
    };
    let told = async { tokio::join!(drivers.told(&known), moves).0 };
    let told = tokio::time::timeout(Duration::from_mins(1), told).await;
    let told = told.expect("they were waited for one after another");
    assert!(told.iter().all(|one| one.pending));
    assert_eq!(told.len(), names.len());

    let account: Account =
        serde_json::from_value(serde_json::json!({"cli": "sh", "name": "work"})).unwrap();
    for one in &told {
        let is_program = ["cat", "ls", "sh"].contains(&one.id());
        assert_eq!(drivers.installed(one).await, is_program, "{}", one.id());
        assert!(drivers.usable(one, account.clone()).await);
        let why = drivers.models(one, None, false).await.unwrap_err().message;
        let getting = format!("The driver {} is still getting ready.", one.id());
        assert_eq!(why, getting);
    }
}

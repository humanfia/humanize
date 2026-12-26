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

/// Those that are not ready are waited for together, however many, and only some are started at
/// once; one that is ready is told all the same. What is asked of one then is told that it is
/// getting ready, not that it is missing.
#[tokio::test]
async fn those_that_are_not_ready_are_waited_for_together() {
    let home = tempfile::tempdir().unwrap();
    let places = Places::under(home.path());
    let names = ["cat", "ls", "one", "sh", "ready", "two"];
    let all = names.map(|id| holds_back(&places, id));
    std::fs::remove_file(all[4].join("info.wait")).unwrap();
    let clock = FakeClock::new(false);
    let drivers = Drivers::over(places.clone(), clock.clone());
    let read = Known::read(&places);
    // The one that is ready is the last to be asked.
    let known = names.map(|id| read.named(id).unwrap().clone());
    let mut known = known.to_vec();
    let ready = known.remove(4);
    known.push(ready);
    let known = Known::new(known);
    let has_said = |id: &str| {
        let slot = drivers.slot(id);
        let held = slot.try_lock();
        held.is_ok_and(|held| {
            let telling = held.said.as_ref().map(|one| &one.1);
            telling.is_some_and(|one| one.said.borrow().is_some())
        })
    };
    let moves = async {
        until(|| all.iter().all(|at| at.join("heard.jsonl").exists())).await;
        until(|| has_said("ready")).await;
        clock.passes(Duration::from_mins(1));
    };
    let (told, ()) = tokio::join!(drivers.told(&known), moves);
    assert_eq!(told.len(), names.len());

    let account: Account =
        serde_json::from_value(serde_json::json!({"cli": "sh", "name": "work"})).unwrap();
    for one in &told {
        if one.id() == "ready" {
            assert!(one.info.is_some() && !one.pending && !one.passing);
            continue;
        }
        assert!(one.pending && one.passing);
        let is_program = ["cat", "ls", "sh"].contains(&one.id());
        assert_eq!(drivers.installed(one).await, is_program, "{}", one.id());
        assert!(drivers.usable(one, account.clone()).await);
        let why = drivers.models(one, None, false).await.unwrap_err().message;
        let getting = format!("The driver {} is still getting ready.", one.id());
        assert_eq!(why, getting);
    }
}

/// One that waits for its turn to be started is given its minute from then on.
#[tokio::test]
async fn a_driver_is_given_its_time_from_its_turn_on() {
    let home = tempfile::tempdir().unwrap();
    let places = Places::under(home.path());
    let at = holds_back(&places, "slow");
    let clock = FakeClock::new(false);
    let drivers = Drivers::over(places.clone(), clock.clone());
    let known = Known::read(&places);
    let others = drivers
        .starting
        .acquire_many(u32::try_from(AT_ONCE).unwrap())
        .await
        .unwrap();
    let moves = async {
        until(|| !drivers.held.lock().unwrap().is_empty()).await;
        clock.passes(Duration::from_mins(5));
        drop(others);
        until(|| at.join("heard.jsonl").exists()).await;
        std::fs::remove_file(at.join("info.wait")).unwrap();
    };
    let (told, ()) = tokio::join!(drivers.told(&known), moves);
    assert!(told[0].info.is_some());
}

/// A driver that will not load is not to be waited for, but where what it depends on could not be
/// installed, though whoever else has installed it meanwhile.
#[tokio::test]
async fn a_driver_that_will_not_load_is_not_one_that_failed_once() {
    let home = tempfile::tempdir().unwrap();
    let places = Places::under(home.path());
    let at = holds_back(&places, "one");
    // What it says is not what it is to say, as one says that cannot be loaded.
    std::fs::write(at.join("info.json"), "{}").unwrap();
    let python = || {
        Ok(Python {
            program: std::path::PathBuf::new(),
            harnessdrivers: std::path::PathBuf::new(),
            envdrivers: std::path::PathBuf::new(),
            version: "3.12.7".to_owned(),
            implementation: "cpython".to_owned(),
            platform: "linux-x86_64".to_owned(),
        })
    };
    let clock = FakeClock::new(false);
    let drivers = Drivers::on(places.clone(), clock.clone(), python);
    let mut one = Known::read(&places).iter().next().unwrap().clone();
    let Source::Driver(plugin) = &mut one.source else {
        panic!("a package");
    };
    plugin.manifest.dependencies = vec!["wheel>=1".to_owned()];
    let site = {
        let one = crate::plugins::finding::Driver {
            at: plugin.root.clone(),
            plugin: (**plugin).clone(),
            verse: String::new(),
            installed: None,
        };
        crate::plugins::site::site(&places, &one, &python().unwrap()).unwrap()
    };
    let known = Known::new(vec![one]);
    let installs = async {
        until(|| at.join("heard.jsonl").exists()).await;
        std::fs::create_dir_all(site).unwrap();
        std::fs::remove_file(at.join("info.wait")).unwrap();
    };
    let (told, ()) = tokio::join!(drivers.told(&known), installs);
    assert!(told[0].info.is_none() && !told[0].pending && told[0].passing);
    // Asked again, it has all it depends on.
    clock.passes(FAILED);
    let told = drivers.told(&known).await;
    assert!(told[0].info.is_none() && !told[0].pending && !told[0].passing);
}

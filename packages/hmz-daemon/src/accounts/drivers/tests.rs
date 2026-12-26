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

/// One that installs what it needs first is not ready meanwhile, is not asked twice, and is
/// given fifteen minutes for it.
#[tokio::test]
async fn a_driver_that_takes_its_time_is_waited_for() {
    let home = tempfile::tempdir().unwrap();
    let places = Places::under(home.path());
    let at = places.data.join("harnessdrivers/slow");
    std::fs::create_dir_all(&at).unwrap();
    let double = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/doubles/told");
    std::fs::copy(
        double.join("harness_driver.py"),
        at.join("harness_driver.py"),
    )
    .unwrap();
    let manifest = "format = \"1\"\ntype = \"harness-driver\"\nid = \"slow\"\nname = \"slow\"\n\n\
                    [exec]\ncommand = [\"python3\", \"harness_driver.py\"]\n";
    std::fs::write(at.join("hmz.toml"), manifest).unwrap();
    let info = serde_json::to_string(&added("slow")).unwrap();
    std::fs::write(at.join("info.json"), info).unwrap();
    let holds = || std::fs::write(at.join("info.wait"), "").unwrap();
    let asked = || {
        let heard = std::fs::read_to_string(at.join("heard.jsonl")).unwrap_or_default();
        heard.matches("driver.info").count()
    };
    holds();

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

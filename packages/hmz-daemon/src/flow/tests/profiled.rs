//! A run whose programs are sampled while it goes.

use std::process::Command;
use std::time::Duration;

use serde_json::json;

use super::bench::{Bench, Wire};
use crate::seam::record::Record as _;
use crate::trace::profile::{PROFILE, programs};

/// A program of this process, which is the runner of the run, until it is dropped.
struct Runs(std::process::Child);

impl Runs {
    fn sleeps(how_long: &str) -> Self {
        Self(Command::new("sleep").arg(how_long).spawn().unwrap())
    }
}

impl Drop for Runs {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

/// `epic.start` with `profile_environment`: what a run starts is sampled from its start to its
/// end, and neither Humanize's own processes nor what ran before it.
#[tokio::test(flavor = "multi_thread")]
async fn what_a_run_starts_is_written_down_while_it_goes() {
    let _before = Runs::sleeps("61.5");
    let mut bench = Bench::new(json!({}));
    bench.launch.profile_environment = true;
    let at = bench.kept.clone();
    let worker = bench.launch.flow.at.join("pid");
    let ran = bench.runs(|_: Wire| async move {
        let started = Runs::sleeps("61.25");
        let epic = crate::session::lock(&at.made)
            .last()
            .unwrap()
            .path()
            .to_owned();
        let worker = std::fs::read_to_string(worker).unwrap();
        let worker: i64 = worker.trim().parse().unwrap();
        // It is caught between two looks or not, and a busy machine is looked at less often.
        for _ in 0..1200 {
            tokio::time::sleep(Duration::from_millis(50)).await;
            let seen = programs(&epic);
            // The workers of other tests are of this process too, and sleep as this one does.
            let has_started = seen.iter().any(|one| one.argv == ["sleep", "61.25"]);
            if has_started && seen.iter().any(|one| one.ppid == worker) {
                break;
            }
        }
        // It still runs as the flow answers.
        std::mem::forget(started);
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    let epic = bench.record().path().to_owned();
    let held = programs(&epic);
    let started = held.iter().find(|one| one.argv == ["sleep", "61.25"]);
    let started = started.expect("it was sampled");
    nix::sys::signal::kill(
        nix::unistd::Pid::from_raw(started.pid as i32),
        nix::sys::signal::Signal::SIGKILL,
    )
    .unwrap();
    assert_eq!(started.ppid, i64::from(std::process::id()));
    assert!(!held.iter().any(|one| one.argv == ["sleep", "61.5"]));
    // The worker is Humanize's own; what it starts, as its `sleep 0.02` here, is the run's.
    let worker = i64::from(bench.worker());
    assert!(held.iter().all(|one| one.pid != worker), "{held:?}");
    assert!(held.iter().any(|one| one.ppid == worker), "{held:?}");

    // It is over with the run: nothing more is written, and all it saw is said to have ended.
    let said = std::fs::read_to_string(epic.join(PROFILE)).unwrap();
    let (ran, left): (Vec<_>, Vec<_>) = said
        .lines()
        .partition(|one| one.contains(r#""event": "ran""#));
    assert_eq!(ran.len(), left.len(), "{said}");
    let _after = Runs::sleeps("61.75");
    tokio::time::sleep(Duration::from_millis(300)).await;
    assert_eq!(std::fs::read_to_string(epic.join(PROFILE)).unwrap(), said);
}

/// The same: one that was not asked to is not sampled, and one that cannot be runs all the same.
#[tokio::test(flavor = "multi_thread")]
async fn a_run_is_sampled_only_where_it_is_asked_and_never_fails_of_it() {
    for asked in [false, true] {
        let mut bench = Bench::new(json!({}));
        bench.launch.profile_environment = asked;
        let at = bench.kept.clone();
        let ran = bench.runs(|_: Wire| async move {
            let epic = crate::session::lock(&at.made)
                .last()
                .unwrap()
                .path()
                .to_owned();
            if asked {
                // Nothing can be written there.
                let _ = std::fs::remove_file(epic.join(PROFILE));
                std::fs::create_dir_all(epic.join(PROFILE)).unwrap();
            }
            tokio::time::sleep(Duration::from_millis(300)).await;
            Ok(json!({"value": 1}))
        });
        ran.await.unwrap();
        assert!(!bench.record().path().join(PROFILE).is_file());
    }
}

//! One epic's backups as it runs, each as its target's policies say.

use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::Duration;

use tokio::task::JoinHandle;

use super::{Backups, configured};
use crate::seam::reach::Clock;

/// Backs one epic up as it goes on, until it is dropped.
pub struct Keeping {
    backups: Arc<Backups>,
    epic: PathBuf,
    session: Vec<String>,
    end: Vec<String>,
    ticking: Vec<JoinHandle<()>>,
}

impl Keeping {
    /// Begins backing an epic up to those of `names` settings still hold, on the runtime it is
    /// called on.
    pub fn new(
        backups: &Arc<Backups>,
        epic: &Path,
        names: &[String],
        clock: &Arc<dyn Clock>,
    ) -> Self {
        let (targets, _) = configured(&backups.places);
        let named = names
            .iter()
            .filter_map(|name| targets.iter().find(|one| one.name == *name));
        let named: Vec<_> = named.collect();
        let of = |policy: &str| {
            let due = named
                .iter()
                .filter(|one| one.policies.iter().any(|own| own == policy));
            due.map(|one| one.name.clone()).collect::<Vec<_>>()
        };
        let ticks = named
            .iter()
            .filter(|one| one.policies.iter().any(|own| own == "interval"));
        let ticking = ticks.map(|one| {
            let every = Duration::from_secs(one.every.saturating_mul(60));
            let (backups, clock) = (backups.clone(), clock.clone());
            let (epic, name) = (epic.to_owned(), [one.name.clone()]);
            tokio::spawn(async move {
                loop {
                    clock.sleep(every).await;
                    backups.push(&epic, &name, "interval");
                }
            })
        });
        Self {
            ticking: ticking.collect(),
            session: of("session"),
            end: of("end"),
            backups: backups.clone(),
            epic: epic.to_owned(),
        }
    }

    /// A session of the epic closed.
    pub fn closed(&self) {
        self.backups.push(&self.epic, &self.session, "session");
    }

    /// The epic ended, however it did. A session may close after, which it waited for no longer.
    pub fn ended(&self) {
        self.stops();
        self.backups.push(&self.epic, &self.end, "end");
    }

    fn stops(&self) {
        for one in &self.ticking {
            one.abort();
        }
    }
}

impl Drop for Keeping {
    fn drop(&mut self) {
        self.stops();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::places::Places;
    use crate::seam::fake::FakeClock;
    use crate::store::epics::{Harness, Harnesses};

    struct NoHarness;

    impl Harnesses for NoHarness {
        fn named(&self, _name: &str) -> Result<Option<Harness>, String> {
            Ok(None)
        }
    }

    /// REQ-DAEMON-037: an epic goes to each of its targets as that target's policies say, and
    /// to one with none, or that settings no longer hold, only by hand.
    #[tokio::test]
    async fn an_epic_is_backed_up_as_each_policy_says() {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        std::fs::create_dir_all(&places.config).unwrap();
        // Repositories that are not there: a backup that failed is said with its reason too.
        let target = |name: &str, policies: &str| {
            let url = root.path().join("gone.git");
            let url = url.display();
            format!(
                "[[backup.targets]]\nname = \"{name}\"\nurl = \"{url}\"\n\
                 policies = [{policies}]\nevery = 5\n"
            )
        };
        let said = [
            target("each", r#""session""#),
            target("often", r#""interval""#),
            target("last", r#""end", "session""#),
            target("hand", ""),
        ];
        std::fs::write(places.settings_toml(), said.concat()).unwrap();
        let epic = places.epics_dir().join("20260102T000000.000Z-aaaaaa");
        std::fs::create_dir_all(&epic).unwrap();
        let record = epic.join("epic.jsonl");
        std::fs::write(&record, "").unwrap();
        let backups = Backups::new(places, Arc::new(NoHarness));
        // What each was backed up for since it was last asked, in no order.
        let went = || {
            assert!(backups.wait(Duration::from_secs(60)), "still backing up");
            let said = std::fs::read_to_string(&record).unwrap();
            std::fs::write(&record, "").unwrap();
            let one = |line: &str| {
                let said: serde_json::Value = serde_json::from_str(line).unwrap();
                let of = |name: &str| said[name].as_str().unwrap().to_owned();
                (of("to"), of("why"))
            };
            let mut went: Vec<_> = said.lines().map(one).collect();
            went.sort();
            went
        };
        let of = |said: &[(&str, &str)]| -> Vec<(String, String)> {
            let one = |(to, why): &(&str, &str)| ((*to).to_owned(), (*why).to_owned());
            said.iter().map(one).collect()
        };
        let settles = || async {
            for _ in 0..10 {
                tokio::task::yield_now().await;
            }
        };

        let clock = FakeClock::new(false);
        let ticks: Arc<dyn Clock> = clock.clone();
        let names = ["each", "often", "last", "hand", "gone"].map(str::to_owned);
        let keeping = Keeping::new(&backups, &epic, &names, &ticks);
        settles().await;
        clock.passes(Duration::from_secs(299));
        settles().await;
        assert_eq!(went(), of(&[]));
        clock.passes(Duration::from_secs(1));
        settles().await;
        assert_eq!(went(), of(&[("often", "interval")]));
        clock.passes(Duration::from_secs(300));
        settles().await;
        assert_eq!(went(), of(&[("often", "interval")]));
        keeping.closed();
        assert_eq!(went(), of(&[("each", "session"), ("last", "session")]));
        keeping.ended();
        assert_eq!(went(), of(&[("last", "end")]));
        settles().await;
        clock.passes(Duration::from_secs(3600));
        settles().await;
        assert_eq!(went(), of(&[]), "backed up after it ended");
        keeping.closed();
        assert_eq!(went(), of(&[("each", "session"), ("last", "session")]));
    }
}

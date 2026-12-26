//! An epic backed up as it runs.

use std::panic::{AssertUnwindSafe, resume_unwind};
use std::path::Path;
use std::sync::{Arc, OnceLock};

use async_trait::async_trait;
use futures_util::FutureExt as _;

use super::{Backups, Keeping};
use crate::seam::Failure;
use crate::seam::agent::{AgentSession, Opened, Said, Watch};
use crate::seam::reach::Clock;
use crate::seam::run::{Outcome, Running, Told};

impl Backups {
    /// Drives a run to its end, as [`Running::run`] does, and backs it up meanwhile to those of
    /// `names` settings hold: from when its record is in place, as each session of it closes, and
    /// once it has ended and let go of what it made, by a panic too.
    pub async fn follows(
        self: &Arc<Self>,
        run: Arc<dyn Running>,
        names: Vec<String>,
        clock: &Arc<dyn Clock>,
        told: Arc<dyn Told>,
    ) -> Result<Outcome, Failure> {
        let following = Arc::new(Following {
            told,
            names,
            backups: self.clone(),
            clock: clock.clone(),
            keeping: OnceLock::new(),
        });
        let runs = AssertUnwindSafe(run.run(following.clone()));
        let ran = runs.catch_unwind().await;
        if let Some(keeping) = following.keeping.get() {
            keeping.ended();
        }
        ran.unwrap_or_else(|panic| resume_unwind(panic))
    }
}

/// Whoever is told of a run, and its backups beside.
struct Following {
    told: Arc<dyn Told>,
    names: Vec<String>,
    backups: Arc<Backups>,
    clock: Arc<dyn Clock>,
    /// From when its record is in place.
    keeping: OnceLock<Keeping>,
}

#[async_trait]
impl Watch for Following {
    fn opened(&self, session: &Arc<dyn AgentSession>, about: &Opened) {
        self.told.opened(session, about);
    }
    fn said(&self, session: &Arc<dyn AgentSession>, said: &Said) {
        self.told.said(session, said);
    }
    fn closed(&self, session: &Arc<dyn AgentSession>) {
        self.told.closed(session);
        if let Some(keeping) = self.keeping.get() {
            keeping.closed();
        }
    }
    async fn waiting(&self, session: &Arc<dyn AgentSession>) -> Vec<String> {
        self.told.waiting(session).await
    }
}

impl Told for Following {
    fn began(&self, at: &Path) {
        let keeping = Keeping::new(&self.backups, at, &self.names, &self.clock);
        let _ = self.keeping.set(keeping);
        self.told.began(at);
    }
    fn noticed(&self, text: &str) {
        self.told.noticed(text);
    }
    fn printed(&self, text: &str) {
        self.told.printed(text);
    }
    fn changed(&self) {
        self.told.changed();
    }
}

#[cfg(test)]
mod tests {
    use std::path::PathBuf;
    use std::time::Duration;

    use serde_json::{Map, Value};

    use super::*;
    use crate::host::Board;
    use crate::places::Places;
    use crate::seam::env::EnvDriver;
    use crate::seam::fake::{FakeClock, Heard};
    use crate::seam::money::Usage;
    use crate::seam::run::{HeldEnv, LiveCall};
    use crate::store::epics::{Harness, Harnesses};

    struct NoHarness;

    impl Harnesses for NoHarness {
        fn named(&self, _name: &str) -> Result<Option<Harness>, String> {
            Ok(None)
        }
    }

    /// One that begins the epic there is and panics.
    struct Panics(PathBuf);

    #[async_trait]
    impl Running for Panics {
        fn kind(&self) -> &'static str {
            "flow"
        }
        fn flow(&self) -> &str {
            ""
        }
        fn about(&self) -> Map<String, Value> {
            Map::new()
        }
        fn budget(&self) -> Option<Value> {
            None
        }
        fn usage(&self) -> Usage {
            Usage::default()
        }
        fn at(&self) -> Option<PathBuf> {
            Some(self.0.clone())
        }
        fn envs(&self) -> Vec<HeldEnv> {
            Vec::new()
        }
        fn roots(&self) -> Vec<(String, Arc<dyn EnvDriver>)> {
            Vec::new()
        }
        fn calls(&self) -> Vec<LiveCall> {
            Vec::new()
        }
        fn board(&self) -> Option<Arc<Board>> {
            None
        }
        async fn run(self: Arc<Self>, told: Arc<dyn Told>) -> Result<Outcome, Failure> {
            told.began(&self.0);
            panic!("it is broken");
        }
        fn stop(&self) {}
        fn force(&self) {
            self.stop();
        }
    }

    /// REQ-DAEMON-037: an epic is backed up at its end though it panicked, and it is a panic still
    /// to whoever drives it.
    #[tokio::test]
    async fn an_epic_that_panics_is_backed_up_at_its_end() {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        std::fs::create_dir_all(&places.config).unwrap();
        // A repository that is not there: a backup that failed is said with its reason too.
        let url = root.path().join("gone.git");
        let said = format!(
            "[[backup.targets]]\nname = \"last\"\nurl = \"{}\"\npolicies = [\"end\"]\nevery = 5\n",
            url.display()
        );
        std::fs::write(places.settings_toml(), said).unwrap();
        let epic = places.epics_dir().join("20260102T000000.000Z-aaaaaa");
        std::fs::create_dir_all(&epic).unwrap();
        let record = epic.join("epic.jsonl");
        std::fs::write(&record, "").unwrap();
        let backups = Backups::new(places, Arc::new(NoHarness));
        let clock: Arc<dyn Clock> = FakeClock::new(false);
        let (run, told) = (Arc::new(Panics(epic)), Arc::new(Heard::default()));
        let names = vec!["last".to_owned()];
        let ran = AssertUnwindSafe(backups.follows(run, names, &clock, told));
        let why = ran.catch_unwind().await.unwrap_err();
        assert_eq!(why.downcast_ref::<&str>(), Some(&"it is broken"));
        assert!(backups.wait(Duration::from_secs(60)), "still backing up");
        let said = std::fs::read_to_string(&record).unwrap();
        let went: Vec<Value> = said
            .lines()
            .map(|one| serde_json::from_str(one).unwrap())
            .collect();
        assert_eq!(went.len(), 1, "{said}");
        assert_eq!(
            (&went[0]["to"], &went[0]["why"]),
            (&"last".into(), &"end".into())
        );
    }
}

//! An epic backed up as it runs.

use std::path::Path;
use std::sync::{Arc, OnceLock};

use async_trait::async_trait;

use super::{Backups, Keeping};
use crate::seam::Failure;
use crate::seam::agent::{AgentSession, Opened, Said, Watch};
use crate::seam::reach::Clock;
use crate::seam::run::{Outcome, Running, Told};

impl Backups {
    /// Drives a run to its end, as [`Running::run`] does, and backs it up meanwhile to those of
    /// `names` settings hold: from when its record is in place, as each session of it closes, and
    /// once it has ended and let go of what it made.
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
        let ran = run.run(following.clone()).await;
        if let Some(keeping) = following.keeping.get() {
            keeping.ended();
        }
        ran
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

    use hmz_wire::harness::{Permission, Preset};
    use serde_json::{Map, Value};

    use super::*;
    use crate::places::Places;
    use crate::seam::agent::{AgentDriver, HookTable, Opening};
    use crate::seam::fake::{FakeAgent, FakeClock, FakeRecord, Heard, placed};
    use crate::seam::money::Usage;
    use crate::session::lock;
    use crate::store::epics::{Harness, Harnesses};

    struct NoHarness;

    impl Harnesses for NoHarness {
        fn named(&self, _name: &str) -> Result<Option<Harness>, String> {
            Ok(None)
        }
    }

    /// A run that opens a session, and is over before that has closed.
    struct Hasty(PathBuf, std::sync::Mutex<Option<Arc<dyn AgentSession>>>);

    #[async_trait]
    impl Running for Hasty {
        fn kind(&self) -> &'static str {
            "flow"
        }
        fn about(&self) -> Map<String, Value> {
            Map::new()
        }
        fn usage(&self) -> Usage {
            Usage::default()
        }
        fn at(&self) -> Option<PathBuf> {
            Some(self.0.clone())
        }
        fn envs(&self) -> Vec<crate::seam::run::HeldEnv> {
            Vec::new()
        }
        async fn run(self: Arc<Self>, told: Arc<dyn Told>) -> Result<Outcome, Failure> {
            told.began(&self.0);
            let opening = Opening {
                role: "worker".into(),
                placement: placed("/work"),
                permission: Permission {
                    preset: Preset::WorkspaceWrite,
                    network: true,
                    granular: None,
                },
                skills: Vec::new(),
                hooks: Arc::new(HookTable::default()),
                tools: Vec::new(),
                fork_of: None,
                carry_on: None,
                sessions: PathBuf::new(),
                memory: None,
                watch: told,
                record: FakeRecord::at(&self.0),
            };
            let session = FakeAgent::new("ada", []).open(opening).await?;
            *lock(&self.1) = Some(session);
            Ok(Outcome::Stopped)
        }
        fn stop(&self) {}
    }

    /// REQ-DAEMON-037: a session that closes once its epic is over is backed up all the same.
    #[tokio::test]
    async fn a_session_that_closes_after_its_run_is_backed_up() {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        std::fs::create_dir_all(&places.config).unwrap();
        // A repository that is not there: that it was backed up is said all the same.
        let gone = root.path().join("gone.git");
        let said = format!(
            "[[backup.targets]]\nname = \"one\"\nurl = \"{}\"\npolicies = [\"session\", \"end\"]\n",
            gone.display()
        );
        std::fs::write(places.settings_toml(), said).unwrap();
        let epic = places.epics_dir().join("20260102T000000.000Z-aaaaaa");
        std::fs::create_dir_all(&epic).unwrap();
        let record = epic.join("epic.jsonl");
        std::fs::write(&record, "").unwrap();
        let backups = Backups::new(places, Arc::new(NoHarness));
        let went = || {
            assert!(backups.wait(Duration::from_secs(60)), "still backing up");
            let said = std::fs::read_to_string(&record).unwrap();
            let why = |one: &str| {
                let said: Value = serde_json::from_str(one).unwrap();
                said["why"].as_str().unwrap().to_owned()
            };
            said.lines().map(why).collect::<Vec<_>>()
        };
        let run = Arc::new(Hasty(epic.clone(), std::sync::Mutex::default()));
        let clock: Arc<dyn Clock> = FakeClock::new(false);
        let told = Arc::new(Heard::default());
        let names = vec!["one".to_owned()];
        let ran = backups.follows(run.clone(), names, &clock, told.clone());
        assert_eq!(ran.await.unwrap(), Outcome::Stopped);
        assert_eq!(went(), ["end"]);
        let session = lock(&run.1).take().unwrap();
        session.close().await;
        assert_eq!(went(), ["end", "session"]);
        assert!(told.all().iter().any(|one| one.0 == "closed"));
    }
}

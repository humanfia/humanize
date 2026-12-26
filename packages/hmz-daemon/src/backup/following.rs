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

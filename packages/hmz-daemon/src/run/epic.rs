//! An epic made ready to run: what it was given admitted, and what runs it loaded.

use std::panic::{AssertUnwindSafe, resume_unwind};
use std::path::PathBuf;
use std::sync::Arc;

use async_trait::async_trait;
use base64::Engine as _;
use base64::engine::general_purpose::URL_SAFE_NO_PAD;
use futures_util::FutureExt as _;
use serde_json::{Map, Value};
use tokio_util::sync::CancellationToken;

use super::admission::{Admission, Grounds, conflict};
use super::readied::{Readied, Stands};
use super::waking::beside;
use crate::flow::Printed;
use crate::host::Board;
use crate::seam::Failure;
use crate::seam::env::EnvDriver;
use crate::seam::flow::Engine;
use crate::seam::money::Usage;
use crate::seam::run::{EpicSpec, HeldEnv, LiveCall, Outcome, Outworlder, Running, Told};

/// Makes the epics of one process.
pub struct Epics {
    pub grounds: Grounds,
    pub engine: Arc<dyn Engine>,
    /// The one its host was told may start, which it then does at once.
    pub readied: Readied,
}

impl Epics {
    /// Admits an epic that may start next, for as long as this is waited for and it did not:
    /// nothing of it runs, and nobody is told what is wrong with it but whoever starts it.
    /// Where what a driver of it depends on is still to be installed, that is left to whoever
    /// checks it: tried here meanwhile, it would be tried twice.
    pub async fn readies(&self, spec: EpicSpec) {
        let admits = async {
            // Whoever has this begun at once waits for no more of it than that it is kept.
            tokio::task::yield_now().await;
            // Asked in here, where a start that comes meanwhile waits for it.
            if self.grounds.is_unprepared(&spec.said) {
                let why = "what a driver depends on is still to be installed";
                return (
                    None,
                    Arc::default(),
                    Err(Failure::new("InternalError", why)),
                );
            }
            let was = Stands::of(&self.grounds, &spec).await;
            let printed = Arc::default();
            let admitted = self.admits(&spec, &printed).await;
            (was, printed, admitted)
        };
        let given_up = || self.grounds.drivers.rests();
        self.readied
            .keeps(spec.said.clone(), admits, given_up)
            .await;
    }

    async fn admits(&self, spec: &EpicSpec, printed: &Arc<Printed>) -> Result<Admission, Failure> {
        let admits = async {
            let (grounds, said) = (self.grounds.clone(), spec.said.clone());
            let admission = Admission::starting(grounds, &spec.workspace, said, printed).await?;
            admission.admit().await?;
            Ok(admission)
        };
        beside(admits, self.grounds.wakes(&spec.said, false)).await
    }

    /// Loads the flow of an epic, checks all it is given and admits it: nothing of it has run,
    /// and nothing is written down.
    pub async fn epic(
        &self,
        spec: EpicSpec,
        outworlder: Arc<dyn Outworlder>,
    ) -> Result<Arc<dyn Running>, Failure> {
        let made = self.made(spec, outworlder).await;
        if made.is_err() {
            self.grounds.drivers.rests();
        }
        made.map_err(|why| Failure {
            code: why.code.map(conflict),
            ..why
        })
    }

    async fn made(
        &self,
        spec: EpicSpec,
        outworlder: Arc<dyn Outworlder>,
    ) -> Result<Arc<dyn Running>, Failure> {
        let text = |name: &str| spec.said.get(name).and_then(Value::as_str).unwrap_or("");
        let (task, mut attempt) = (text("task").to_owned(), text("attempt").to_owned());
        if attempt.is_empty() {
            attempt = URL_SAFE_NO_PAD.encode(rand::random::<[u8; 16]>());
        }
        let readied = self.readied.takes(&spec.said).await;
        let (printed, admission) = match readied {
            // By a flow and settings that are as they were. What refused one may be over by now.
            Some((Some(was), printed, Ok(admitted))) if was.stands(&self.grounds).await => {
                (printed, Ok(admitted))
            }
            _ => {
                let printed = Arc::default();
                let admitted = self.admits(&spec, &printed).await;
                (printed, admitted)
            }
        };
        // It is told of before the epic is, and where it is refused too. One that runs in another
        // worker is told by that one, which loads the flow again.
        if admission.as_ref().map_or(true, Admission::is_kept) {
            for line in printed.takes() {
                outworlder.printed(&line);
            }
        }
        let admission = admission?;
        let launch = admission.launch(&task, &attempt, spec.ai);
        let about = launch.admitted.about.clone();
        let running = self.engine.load(launch, outworlder).await?;
        Ok(Arc::new(Admitted {
            admission,
            about,
            running,
            stopped: CancellationToken::new(),
        }))
    }
}

/// An epic loaded, held to what it was admitted by as it starts.
struct Admitted {
    admission: Admission,
    about: Map<String, Value>,
    running: Arc<dyn Running>,
    stopped: CancellationToken,
}

#[async_trait]
impl Running for Admitted {
    fn kind(&self) -> &'static str {
        self.running.kind()
    }
    fn flow(&self) -> &str {
        self.running.flow()
    }
    fn about(&self) -> Map<String, Value> {
        let mut said = self.about.clone();
        said.extend(self.running.about());
        said
    }
    fn budget(&self) -> Option<Value> {
        self.running.budget()
    }
    fn usage(&self) -> Usage {
        self.running.usage()
    }
    fn at(&self) -> Option<PathBuf> {
        self.running.at()
    }
    fn envs(&self) -> Vec<HeldEnv> {
        self.running.envs()
    }
    fn roots(&self) -> Vec<(String, Arc<dyn EnvDriver>)> {
        self.running.roots()
    }
    fn calls(&self) -> Vec<LiveCall> {
        self.running.calls()
    }
    fn board(&self) -> Option<Arc<Board>> {
        self.running.board()
    }

    async fn run(self: Arc<Self>, told: Arc<dyn Told>) -> Result<Outcome, Failure> {
        let held = async {
            self.admission.unheld(true).await?;
            self.admission.unreadable(true).await
        };
        // One stopped is not held up by a price list on its way.
        let held = tokio::select! {
            biased;
            () = self.stopped.cancelled() => Ok(Ok(String::new())),
            said = AssertUnwindSafe(held).catch_unwind() => said,
        };
        match held {
            Ok(Ok(blind)) => {
                if !blind.is_empty() {
                    told.noticed(&blind);
                }
                self.running.clone().run(told).await
            }
            // Run all the same, to nothing: what loading it opened is let go of there.
            why => {
                self.running.stop();
                let _ = self.running.clone().run(told).await;
                why.unwrap_or_else(|panic| resume_unwind(panic))
                    .map(|_| Outcome::Stopped)
            }
        }
    }

    // What runs is told first: `run` goes on to run it as soon as `stopped` says so.
    fn stop(&self) {
        self.running.stop();
        self.stopped.cancel();
    }
    fn force(&self) {
        self.running.force();
        self.stopped.cancel();
    }
}

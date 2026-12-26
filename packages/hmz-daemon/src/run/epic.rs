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

use super::admission::{Admission, Grounds, admits, conflict};
use super::roles::refused;
use super::waking::beside;
use crate::host::{Board, UNATTACHED};
use crate::seam::Failure;
use crate::seam::env::EnvDriver;
use crate::seam::flow::Engine;
use crate::seam::money::Usage;
use crate::seam::run::{EpicSpec, HeldEnv, LiveCall, Outcome, Outworlder, Running, Told};

/// Makes the epics of one process.
pub struct Epics {
    pub grounds: Grounds,
    pub engine: Arc<dyn Engine>,
}

impl Epics {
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
        let printed = Arc::default();
        let admits = admits(&self.grounds, &spec.workspace, &spec.said, &printed);
        let admits = beside(admits, self.grounds.wakes(&spec.said, true));
        let admission = tokio::select! {
            biased;
            admission = admits => admission,
            () = spec.left.cancelled() => return Err(refused(UNATTACHED)),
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

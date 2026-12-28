//! Nothing of an epic begins once it was told to stop, on however many threads that is told.

use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use async_trait::async_trait;
use serde_json::{Map, Value, json};
use tokio_util::sync::CancellationToken;

use super::epic::Epics;
use super::stage::bench;
use crate::host::Board;
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::env::EnvDriver;
use crate::seam::fake::{FakeOutworlder, Heard};
use crate::seam::flow::{Engine, Launch};
use crate::seam::money::Usage;
use crate::seam::run::{EpicSpec, HeldEnv, LiveCall, Outcome, Outworlder, Running, Told};
use crate::session::lock;

/// How many epics are stopped each way.
const ROUNDS: usize = 200;

/// A run slow to hear that it is to stop, which says how often one began that had not.
#[derive(Clone, Default)]
struct Deaf {
    told: Arc<AtomicBool>,
    began: Arc<AtomicUsize>,
    /// How many were run, to nothing or not.
    ran: Arc<AtomicUsize>,
}

impl Deaf {
    fn hears(&self) {
        std::thread::sleep(Duration::from_micros(200));
        self.told.store(true, Ordering::SeqCst);
    }
}

#[async_trait]
impl Running for Deaf {
    fn kind(&self) -> &'static str {
        "flow"
    }
    fn flow(&self) -> &'static str {
        "one"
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
        None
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
    async fn run(self: Arc<Self>, _: Arc<dyn Told>) -> Result<Outcome, Failure> {
        self.ran.fetch_add(1, Ordering::SeqCst);
        if !self.told.load(Ordering::SeqCst) {
            self.began.fetch_add(1, Ordering::SeqCst);
        }
        Ok(Outcome::Stopped)
    }
    fn stop(&self) {
        self.hears();
    }
    fn force(&self) {
        self.hears();
    }
}

/// Loads a run of its own for each launch, all counting in one place.
#[derive(Default)]
struct Loads(Arc<AtomicUsize>, Mutex<usize>, Arc<AtomicUsize>);

#[async_trait]
impl Engine for Loads {
    async fn load(&self, _: Launch, _: Arc<dyn Outworlder>) -> Result<Arc<dyn Running>, Failure> {
        *lock(&self.1) += 1;
        Ok(Arc::new(Deaf {
            began: self.0.clone(),
            ran: self.2.clone(),
            ..Deaf::default()
        }))
    }
}

async fn loads(epics: &Epics, workspace: &Path) -> Arc<dyn Running> {
    let said: Value = json!({
        "flow": "one", "task": "it", "agents": {"coder": "claude/opus:high"},
        "budget": {"cost": 5},
    });
    let spec = EpicSpec {
        workspace: workspace.to_owned(),
        said: said.as_object().unwrap().clone(),
        ai: false,
        left: CancellationToken::new(),
    };
    let run = epics.epic(spec, Arc::new(FakeOutworlder::default()));
    run.await.unwrap()
}

/// REQ-DAEMON-028: an epic waiting for the price list as it is stopped or forced has nothing of
/// it begin, whichever thread goes first.
#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn nothing_begins_after_a_stop() {
    let root = tempfile::tempdir().unwrap();
    let bench = bench();
    bench.slow.store(true, Ordering::Relaxed);
    let engine = Arc::new(Loads::default());
    let epics = Epics {
        grounds: bench.grounds(&Places::under(root.path())),
        engine: engine.clone(),
    };
    for round in 0..2 * ROUNDS {
        let run = loads(&epics, root.path()).await;
        let goes = tokio::spawn(run.clone().run(Arc::new(Heard::default())));
        while bench.fetched[0].load(Ordering::Relaxed) <= round {
            tokio::task::yield_now().await;
        }
        if round % 2 == 0 {
            run.stop();
        } else {
            run.force();
        }
        assert_eq!(goes.await.unwrap().unwrap(), Outcome::Stopped);
    }
    assert_eq!(*lock(&engine.1), 2 * ROUNDS);
    let began = engine.0.load(Ordering::SeqCst);
    assert_eq!(began, 0, "of {} runs", 2 * ROUNDS);
}

/// One that panics before its run is run lets go of what was loaded for it, and ends as one that
/// panicked.
#[tokio::test]
async fn one_that_panics_is_run_to_nothing() {
    let root = tempfile::tempdir().unwrap();
    let bench = bench();
    let engine = Arc::new(Loads::default());
    let epics = Epics {
        grounds: bench.grounds(&Places::under(root.path())),
        engine: engine.clone(),
    };
    let run = loads(&epics, root.path()).await;
    bench.breaks.store(true, Ordering::Relaxed);
    let why = tokio::spawn(run.run(Arc::new(Heard::default()))).await;
    assert!(why.unwrap_err().is_panic());
    let count = |of: &Arc<AtomicUsize>| of.load(Ordering::SeqCst);
    assert_eq!((count(&engine.2), count(&engine.0)), (1, 0));
}

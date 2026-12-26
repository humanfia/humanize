//! Nothing of an epic begins once it was told to stop, on however many threads that is told.

use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use async_trait::async_trait;
use serde_json::{Map, Value, json};

use super::epic::Epics;
use super::stage::bench;
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::fake::{FakeOutworlder, Heard};
use crate::seam::flow::{Engine, Launch};
use crate::seam::money::Usage;
use crate::seam::run::{EpicSpec, HeldEnv, Outcome, Outworlder, Running, Told};
use crate::session::lock;

/// How many epics are stopped each way.
const ROUNDS: usize = 200;

/// A run slow to hear that it is to stop, which says how often one began that had not.
#[derive(Clone, Default)]
struct Deaf {
    told: Arc<AtomicBool>,
    began: Arc<AtomicUsize>,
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
    fn usage(&self) -> Usage {
        Usage::default()
    }
    fn at(&self) -> Option<PathBuf> {
        None
    }
    fn envs(&self) -> Vec<HeldEnv> {
        Vec::new()
    }
    async fn run(self: Arc<Self>, _: Arc<dyn Told>) -> Result<Outcome, Failure> {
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
struct Loads(Arc<AtomicUsize>, Mutex<usize>);

#[async_trait]
impl Engine for Loads {
    async fn load(&self, _: Launch, _: Arc<dyn Outworlder>) -> Result<Arc<dyn Running>, Failure> {
        *lock(&self.1) += 1;
        Ok(Arc::new(Deaf {
            began: self.0.clone(),
            ..Deaf::default()
        }))
    }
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
    let said: Value = json!({
        "flow": "one", "task": "it", "agents": {"coder": "claude/opus:high"},
        "budget": {"cost": 5},
    });
    for round in 0..2 * ROUNDS {
        let spec = EpicSpec {
            workspace: root.path().to_owned(),
            said: said.as_object().unwrap().clone(),
            ai: false,
        };
        let run = epics.epic(spec, Arc::new(FakeOutworlder::default()));
        let run = run.await.unwrap();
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

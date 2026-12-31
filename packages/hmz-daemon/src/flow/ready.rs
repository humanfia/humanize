//! A worker that answered what its flow declares, kept for the epic that is to run in it.

use std::collections::HashMap;
use std::sync::{Arc, Mutex, OnceLock};
use std::time::Duration;

use crate::wire::Fault;
use crate::wire::flow::{ErrorKind, RequestId};
use async_trait::async_trait;
use serde_json::Value;
use tokio::sync::oneshot;

use super::talk::{Dispatch, Fate, Speaker, Talk};
use super::worker::{DRAINING, Prints, Worker};
use super::workers::Workers;
use crate::lifecycle::logs;
use crate::seam::reach::Clock;
use crate::session::lock;

/// How much of what is printed before an epic took the worker is kept for it, in bytes: what a
/// host keeps of a run.
const EARLY: usize = 32 << 20;
/// How long a worker on another machine is to print nothing for all it printed to have come, and one
/// here whose flow did not load: what it printed may say why.
const QUIET: Duration = Duration::from_millis(200);
/// The same of one that the controller started on this machine and that answered: what it printed
/// before it did is on its way by then.
const SOON: Duration = Duration::from_millis(20);

/// How long one on this machine is to print nothing, by whether it answered what was asked.
const fn moment(has_answered: bool) -> Duration {
    if has_answered { SOON } else { QUIET }
}

/// Waits until nothing more is `heard` for as long as one wait takes.
async fn quiets<Wait: Future<Output = ()>>(waits: impl Fn() -> Wait, heard: impl Fn() -> usize) {
    let mut before = heard();
    loop {
        waits().await;
        let was = std::mem::replace(&mut before, heard());
        if was == before {
            return;
        }
    }
}

/// What serves a worker: `loading` as it answers what its flow declares, and the epic from then
/// on.
pub struct Hands {
    loading: OnceLock<Arc<dyn Dispatch>>,
    epic: OnceLock<Arc<dyn Dispatch>>,
}

impl Hands {
    /// Those of a worker nobody has asked anything, which has nothing to ask either.
    pub fn idle() -> Arc<Self> {
        let (loading, epic) = (OnceLock::new(), OnceLock::new());
        Arc::new(Self { loading, epic })
    }

    pub fn new(loading: Arc<dyn Dispatch>) -> Arc<Self> {
        let hands = Self::idle();
        hands.loads(loading);
        hands
    }

    /// Has it served by what serves one that is asked what a flow declares.
    pub fn loads(&self, loading: Arc<dyn Dispatch>) {
        let _ = self.loading.set(loading);
    }
}

#[async_trait]
impl Dispatch for Hands {
    async fn call(
        &self,
        id: &RequestId,
        method: &str,
        params: Value,
        speaker: &Speaker,
    ) -> Result<Value, Fault> {
        let Some(serves) = self.epic.get().or_else(|| self.loading.get()) else {
            let why = format!("{method} is served to a worker that was asked something alone.");
            return Err(ErrorKind::MethodNotFound.fault(why));
        };
        serves.call(id, method, params, speaker).await
    }
}

/// What a worker printed before an epic took it, which is told of as the epic starts: a flow may
/// print as it is loaded. It holds nothing of the epic but where that is told: a program the flow left behind
/// may have the worker's output open long after.
#[derive(Default)]
pub struct Printed(Mutex<Lines>);

#[derive(Default)]
struct Lines {
    told: Option<Prints>,
    early: Vec<String>,
    size: usize,
    /// How many were printed in all.
    heard: usize,
    /// How many there was no room for.
    more: usize,
}

impl Lines {
    fn takes(&mut self) -> Vec<String> {
        let mut all = std::mem::take(&mut self.early);
        let more = std::mem::take(&mut self.more);
        self.size = 0;
        if more > 0 {
            all.push(format!("({more} more lines, kept in the log)"));
        }
        all
    }
}

impl Printed {
    pub fn prints(&self, line: &str) {
        let mut lines = lock(&self.0);
        lines.heard += 1;
        let size = lines.size + size_of::<String>() + line.len();
        if let Some(told) = &lines.told {
            told(line);
        } else if lines.more == 0 && size <= EARLY {
            lines.size = size;
            lines.early.push(line.to_owned());
        } else {
            lines.more += 1;
            logs(line);
        }
    }

    /// Waits until all that `worker` printed so far is here, as nearly as can be told of one that
    /// the controller started: until it prints no more for a moment, which is longer where it did
    /// not answer what it was asked.
    pub(super) async fn catches_up(&self, worker: &Worker, has_answered: bool) {
        if !worker.catches_up().await {
            let sleeps = || tokio::time::sleep(moment(has_answered));
            quiets(sleeps, || lock(&self.0).heard).await;
        }
    }

    /// What was printed since this was last asked, for whoever tells of it.
    pub fn takes(&self) -> Vec<String> {
        lock(&self.0).takes()
    }

    pub(super) fn goes_to(&self, told: Prints) {
        let mut lines = lock(&self.0);
        lines.takes().iter().for_each(|line| told(line));
        lines.told = Some(told);
    }
}

impl Drop for Printed {
    fn drop(&mut self) {
        for line in &lock(&self.0).early {
            logs(line);
        }
    }
}

/// What another worker prints as it loads a flow again, which goes to the log alone: it was told as
/// the flow was loaded before. What it prints otherwise is told where the flow will not load here.
pub struct Reloads {
    told: Prints,
    /// None once the flow is loaded, or will not be.
    loading: Mutex<Option<Loading>>,
}

struct Loading {
    /// What was told, and how often each line this one did not print yet.
    before: HashMap<String, usize>,
    otherwise: Printed,
    heard: usize,
}

impl Reloads {
    pub fn new(printed: &[String], told: Prints) -> Arc<Self> {
        let mut before = HashMap::new();
        for line in printed {
            *before.entry(line.clone()).or_default() += 1;
        }
        let loading = Mutex::new(Some(Loading {
            before,
            otherwise: Printed::default(),
            heard: 0,
        }));
        Arc::new(Self { told, loading })
    }

    pub fn prints(&self, line: &str) {
        let mut loading = lock(&self.loading);
        let Some(loading) = &mut *loading else {
            return (self.told)(line);
        };
        loading.heard += 1;
        match loading.before.get_mut(line) {
            Some(left) if *left > 0 => {
                *left -= 1;
                logs(line);
            }
            _ => loading.otherwise.prints(line),
        }
    }

    /// Has all that `worker` prints told from here on, once what it printed so far has come: of one
    /// the controller started nothing tells when, which is waited for until it prints no more, a second
    /// at the most. What it printed otherwise than before is told too where the flow `is_loaded`
    /// not, and may say why.
    pub async fn ends(&self, worker: &Worker, clock: &dyn Clock, is_loaded: bool) {
        let comes = async {
            if worker.catches_up().await {
                return;
            }
            if worker.is_here() {
                quiets(|| tokio::time::sleep(moment(is_loaded)), || self.heard()).await;
            } else {
                quiets(|| clock.sleep(QUIET), || self.heard()).await;
            }
        };
        tokio::select! {
            () = comes => {}
            () = clock.sleep(DRAINING) => {}
        }
        let mut loading = lock(&self.loading);
        if let Some(loading) = loading.take()
            && !is_loaded
        {
            let otherwise = loading.otherwise.takes();
            otherwise.iter().for_each(|line| (self.told)(line));
        }
    }

    /// How many lines it printed so far, while it loads the flow.
    pub(super) fn heard(&self) -> usize {
        lock(&self.loading).as_ref().map_or(0, |one| one.heard)
    }
}

/// A worker, and what is between it and whoever has it.
pub struct Kept {
    pub worker: Worker,
    pub talk: Arc<Talk>,
    pub hands: Arc<Hands>,
    pub printed: Arc<Printed>,
}

impl Kept {
    /// Hands the worker over to an epic, which has its conversation from here on.
    pub fn serves(self, epic: Arc<dyn Dispatch>, prints: Prints) -> Worker {
        let _ = self.hands.epic.set(epic);
        self.printed.goes_to(prints);
        self.worker
    }

    /// Keeps the worker until an epic takes it, and ends it where none does, or once it went or
    /// the workers of this process are over.
    pub async fn stays(
        self,
        asked: oneshot::Receiver<oneshot::Sender<Self>>,
        workers: Arc<Workers>,
    ) {
        let mut fate = self.talk.fate();
        let asked = tokio::select! {
            biased;
            () = workers.over() => None,
            _ = fate.wait_for(|one| matches!(one, Fate::Gone(_))) => None,
            asked = asked => asked.ok(),
        };
        let left = match asked {
            Some(gives) => gives.send(self).err(),
            None => Some(self),
        };
        if let Some(left) = left {
            // One that has yet to ask for its first call has nothing to end: it only starts.
            let is_starting = *left.talk.fate().borrow() == Fate::Awaited;
            left.worker.ends(is_starting).await;
        }
    }
}

/// What a worker that is kept is asked for by, which ends once this is let go of.
pub struct Ready(Mutex<Option<Asks>>);

type Asks = oneshot::Sender<oneshot::Sender<Kept>>;

impl Ready {
    /// This, and what [`Kept::stays`] is given for it.
    pub fn new() -> (Arc<Self>, oneshot::Receiver<oneshot::Sender<Kept>>) {
        let (asks, asked) = oneshot::channel();
        (Arc::new(Self(Mutex::new(Some(asks)))), asked)
    }

    /// The worker, or None where it went meanwhile or was taken before.
    pub async fn taken(&self) -> Option<Kept> {
        let asks = lock(&self.0).take()?;
        let (gives, given) = oneshot::channel();
        asks.send(gives).ok()?;
        given.await.ok()
    }

    /// Whether the worker is there, for an epic to take.
    pub fn stands(&self) -> bool {
        lock(&self.0).as_ref().is_some_and(|one| !one.is_closed())
    }

    /// Has it end where nothing took it, which is not waited for.
    pub fn lets_go(&self) {
        lock(&self.0).take();
    }
}

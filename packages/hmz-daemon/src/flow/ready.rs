//! A worker that answered what its flow declares, kept for the epic that is to run in it.

use std::collections::VecDeque;
use std::sync::{Arc, Mutex, OnceLock};

use async_trait::async_trait;
use hmz_wire::Fault;
use hmz_wire::flow::RequestId;
use serde_json::Value;
use tokio::sync::oneshot;

use super::talk::{Dispatch, Fate, Speaker, Talk};
use super::worker::{Prints, Worker};
use super::workers::Workers;
use crate::lifecycle::logs;
use crate::session::lock;

/// How much of what is printed before an epic took the worker is kept for it, in bytes: what a
/// host keeps of a run.
const EARLY: usize = 32 << 20;

/// What serves a worker: `loading` as it answers what its flow declares, and the epic from then
/// on.
pub struct Hands {
    loading: Arc<dyn Dispatch>,
    epic: OnceLock<Arc<dyn Dispatch>>,
}

impl Hands {
    pub fn new(loading: Arc<dyn Dispatch>) -> Arc<Self> {
        let epic = OnceLock::new();
        Arc::new(Self { loading, epic })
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
        let serves = self.epic.get().unwrap_or(&self.loading);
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

    /// What was printed since this was last asked, for whoever tells of it.
    pub fn takes(&self) -> Vec<String> {
        lock(&self.0).takes()
    }

    fn goes_to(&self, told: Prints) {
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

/// What another worker prints as it loads a flow again, which was told as it was loaded before: that
/// goes to the log alone, and what comes after to whoever is told.
pub struct Reloads {
    told: Prints,
    /// How it was told, of what this one is still to print of it.
    left: Mutex<Option<Left>>,
}

struct Left {
    lines: VecDeque<String>,
    is_loaded: bool,
}

impl Reloads {
    pub fn new(printed: &[String], told: Prints) -> Arc<Self> {
        let left = Mutex::new(Some(Left {
            lines: printed.iter().cloned().collect(),
            is_loaded: false,
        }));
        Arc::new(Self { told, left })
    }

    pub fn prints(&self, line: &str) {
        let mut left = lock(&self.left);
        let is_again = match &mut *left {
            // It may print otherwise than before, as where that is by the machine it is on.
            Some(left) if !left.is_loaded => {
                left.lines.pop_front();
                true
            }
            Some(left) => {
                let at = left.lines.iter().position(|one| one == line);
                at.map(|at| left.lines.drain(..=at)).is_some()
            }
            None => false,
        };
        if is_again {
            logs(line);
        } else {
            *left = None;
            (self.told)(line);
        }
    }

    /// Has the flow loaded. Where not all it printed by then is sure to have come, `may_come`, the
    /// first lines after that are taken for it as long as they were told before.
    pub fn loaded(&self, may_come: bool) {
        let mut left = lock(&self.left);
        *left = left.take().filter(|_| may_come).map(|left| Left {
            is_loaded: true,
            ..left
        });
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
            left.worker.ends().await;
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

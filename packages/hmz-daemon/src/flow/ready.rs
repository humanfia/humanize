//! A worker that answered what its flow declares, kept for the epic that is to run in it.

use std::sync::{Arc, Mutex, OnceLock};

use async_trait::async_trait;
use hmz_wire::Fault;
use hmz_wire::flow::RequestId;
use serde_json::Value;

use super::talk::{Dispatch, Speaker, Talk};
use super::worker::{Prints, Worker};
use crate::session::lock;

/// How many lines printed before an epic took the worker are kept for it.
const EARLY: usize = 1000;

/// What serves a worker: `loading` as it answers what its flow declares, and the epic from then
/// on.
pub struct Hands {
    loading: Arc<dyn Dispatch>,
    epic: OnceLock<(Arc<dyn Dispatch>, Prints)>,
    /// What it printed so far, which is the epic's too: a flow may print as it is loaded.
    early: Mutex<Vec<String>>,
}

impl Hands {
    pub fn new(loading: Arc<dyn Dispatch>) -> Arc<Self> {
        Arc::new(Self {
            loading,
            epic: OnceLock::new(),
            early: Mutex::default(),
        })
    }

    pub fn prints(&self, line: &str) {
        let mut early = lock(&self.early);
        match self.epic.get() {
            Some((_, prints)) => prints(line),
            None if early.len() < EARLY => early.push(line.to_owned()),
            None => eprintln!("{line}"),
        }
    }

    fn taken(&self, epic: Arc<dyn Dispatch>, prints: Prints) {
        let mut early = lock(&self.early);
        early.drain(..).for_each(|line| prints(&line));
        let _ = self.epic.set((epic, prints));
    }
}

impl Drop for Hands {
    fn drop(&mut self) {
        for line in lock(&self.early).drain(..) {
            eprintln!("{line}");
        }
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
        let serves = self.epic.get().map_or(&self.loading, |one| &one.0);
        serves.call(id, method, params, speaker).await
    }
}

/// The worker, which ends once this is let go of unless an epic took it.
pub struct Ready {
    /// None once it was taken: what serves it holds the epic then, which holds this.
    worker: Mutex<Option<(Worker, Arc<Hands>)>>,
    talk: Arc<Talk>,
}

impl Ready {
    pub fn new(worker: Worker, talk: Arc<Talk>, hands: Arc<Hands>) -> Self {
        Self {
            worker: Mutex::new(Some((worker, hands))),
            talk,
        }
    }

    /// The conversation with it, or None where it went meanwhile.
    pub fn talk(&self) -> Option<Arc<Talk>> {
        (!self.talk.is_over()).then(|| self.talk.clone())
    }

    /// Hands it over to the epic that has its conversation.
    pub fn taken(
        &self,
        talk: &Arc<Talk>,
        epic: Arc<dyn Dispatch>,
        prints: Prints,
    ) -> Option<Worker> {
        if !Arc::ptr_eq(&self.talk, talk) {
            return None;
        }
        let (worker, hands) = lock(&self.worker).take()?;
        hands.taken(epic, prints);
        Some(worker)
    }

    /// Ends it where nothing took it.
    pub async fn ends(&self) {
        let worker = lock(&self.worker).take();
        if let Some((worker, _)) = worker {
            worker.ends().await;
        }
    }
}

impl Drop for Ready {
    fn drop(&mut self) {
        let worker = lock(&self.worker).take();
        if let (Some((worker, _)), Ok(going)) = (worker, tokio::runtime::Handle::try_current()) {
            going.spawn(worker.ends());
        }
    }
}

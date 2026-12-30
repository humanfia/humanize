//! The tree of flow calls of one epic: what each is of, what it made, and when it is over.

use std::collections::HashMap;
use std::sync::{Arc, Mutex};
use std::time::Instant;

use crate::wire::flow::{ErrorKind, FlowSpec};
use async_trait::async_trait;
use tokio::sync::Notify;

use super::failing::failure;
use super::held::View;
use crate::seam::Failure;
use crate::seam::money::{Budget, Usage};
use crate::seam::record::Record;
use crate::session::lock;

/// How deep flows may call flows.
pub const DEPTH: u32 = 64;

/// Something a call made, let go of once it and every call under it are over.
#[async_trait]
pub trait Releasable: Send + Sync {
    async fn release(&self) -> Result<(), Failure>;

    /// Whether it is what was made of one kind and name, through one environment.
    fn is_of(&self, _through: u64, _kind: &str, _name: &str) -> bool {
        false
    }
}

/// What of a flow a call of it goes by after it began.
#[derive(Debug, Clone, Default)]
pub struct Flow {
    pub canonical: String,
    pub name: String,
    pub resumable: bool,
}

impl Flow {
    pub fn of(spec: &FlowSpec) -> Self {
        Self {
            canonical: spec.r#ref.clone(),
            name: spec.name.clone(),
            resumable: spec.resumable,
        }
    }
}

/// One flow call; the epic's own, above the first flow's, is one of no flow.
pub struct Call {
    pub number: u64,
    pub parent: Option<Arc<Self>>,
    pub flow: Option<Flow>,
    pub depth: u32,
    pub own: Option<Budget>,
    pub since: Instant,
    /// The same on the clock every program of the machine reads.
    pub began: f64,
    /// When its budget's duration is spent, or that of one over it.
    pub deadline: Option<Instant>,
    /// Where its flow runs, as the nearest call around it, itself included, was given that.
    pub flow_env: Option<View>,
    /// What the journal knows it by, and whether an earlier epic wrote it there.
    pub journaled: u64,
    pub resumed: bool,
    pub writes: Mutex<Writes>,
    pub live: Mutex<Live>,
    /// Told as a turn under it ends, or it does.
    pub moved: Notify,
}

/// Where a call writes.
#[derive(Clone)]
pub enum Writes {
    /// Where the one around it does.
    Around,
    Own(Arc<dyn Record>),
    /// Nowhere any more: all it made is let go of.
    Over,
}

/// What of a call changes.
#[derive(Default)]
pub struct Live {
    pub ended: bool,
    /// How many are not over: itself, and each call it made.
    pub going: usize,
    /// Whether what it made was let go of.
    pub released: bool,
    /// Whether that is done.
    pub cleaned: bool,
    /// How many turns are under way, its own and those of every call under it.
    pub turns: usize,
    /// Whether its deadline stopped it.
    pub expired: bool,
    /// Whether a turn or a call in it was refused, or cut short, by a spent budget, and it has
    /// asked for neither since.
    pub spent_out: bool,
    pub done: Option<f64>,
    pub total: Option<f64>,
    pub spent: Usage,
    /// The most it was counted as having spent: a correction takes back no limit reached.
    pub peak: f64,
    /// How often a call of each digest was made in it.
    pub counts: HashMap<String, u64>,
    held: Vec<(usize, Arc<dyn Releasable>)>,
}

impl Live {
    pub fn new() -> Self {
        Self {
            going: 1,
            ..Self::default()
        }
    }
}

fn key(one: &Arc<dyn Releasable>) -> usize {
    Arc::as_ptr(one).cast::<()>().addr()
}

impl Call {
    /// The canonical ref of its flow, or "" for the epic's own call.
    pub fn canonical(&self) -> &str {
        self.flow.as_ref().map_or("", |one| &one.canonical)
    }

    /// Itself, and every call around it, the nearest first.
    pub fn around(&self) -> impl Iterator<Item = &Self> {
        std::iter::successors(Some(self), |one| one.parent.as_deref())
    }

    /// Refuses anything more of a call that is over, or in one that is; `canonical` is the flow
    /// it is asked for.
    pub fn goes_on_for(&self, canonical: &str) -> Result<(), Failure> {
        let ended = self.around().find(|one| lock(&one.live).ended);
        ended.map_or(Ok(()), |one| {
            let whose = match &one.flow {
                None => "the run",
                Some(flow) => &flow.canonical,
            };
            let why = format!("{canonical}: {whose} has ended");
            Err(failure(ErrorKind::FlowCancelled, why))
        })
    }

    pub fn runs_out(&self) {
        lock(&self.live).spent_out = true;
    }

    /// Whatever budget was spent, its flow goes on to ask for more.
    pub fn asks_more(&self) {
        lock(&self.live).spent_out = false;
    }

    pub fn goes_on(&self) -> Result<(), Failure> {
        self.goes_on_for(self.canonical())
    }

    /// Keeps something it made. What a call that is over made after all is let go of by whoever
    /// made it, whom this answers false.
    pub fn holds(&self, one: Arc<dyn Releasable>) -> bool {
        let mut live = lock(&self.live);
        if !live.released {
            live.held.push((key(&one), one));
            return true;
        }
        false
    }

    /// Keeps something no more, which was let go of already.
    pub fn drops(&self, one: &Arc<dyn Releasable>) {
        let key = key(one);
        lock(&self.live).held.retain(|held| held.0 != key);
    }

    /// Keeps no more what was made of one kind and name, through one environment.
    pub fn unmakes(&self, through: u64, kind: &str, name: &str) {
        let mut live = lock(&self.live);
        live.held.retain(|held| !held.1.is_of(through, kind, name));
    }

    /// Takes what it made, for good, the last made first.
    pub fn lets_go(&self) -> Vec<Arc<dyn Releasable>> {
        let mut live = lock(&self.live);
        live.released = true;
        let held = std::mem::take(&mut live.held);
        held.into_iter().rev().map(|one| one.1).collect()
    }

    /// Keeps of a call that is over only what may still be asked of it. Its id is good for as long
    /// as its worker is, and a flow may make any number of calls.
    pub fn slims(&self) {
        *lock(&self.writes) = Writes::Over;
        lock(&self.live).counts = HashMap::new();
    }

    /// Counts a turn as under way, in it and in every call around it, until let go of.
    pub fn turns(self: &Arc<Self>) -> Turning {
        for one in self.around() {
            lock(&one.live).turns += 1;
        }
        Turning(self.clone())
    }
}

/// A turn under way.
pub struct Turning(Arc<Call>);

impl Drop for Turning {
    fn drop(&mut self) {
        for one in self.0.around() {
            lock(&one.live).turns -= 1;
            one.moved.notify_waiters();
        }
    }
}

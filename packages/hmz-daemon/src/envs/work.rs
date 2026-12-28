//! What is being done on a machine, each piece of it over only once its commands are dead: whoever
//! gives it up is not waited for by it, and what is to come after it waits for it.

use std::collections::HashMap;
use std::pin::pin;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use tokio::time::timeout;
use tokio_util::sync::{CancellationToken, DropGuard};

use super::here::KILLED_WITHIN;
use super::machine::{Ended, Running, killed};
use super::trouble::error;
use crate::seam::Failure;
use crate::session::lock;

/// How long closing waits for what it called off, which is longer than any command is given to die.
const OVER_WITHIN: Duration = Duration::from_secs(2 * KILLED_WITHIN.as_secs());

/// How long closing waits for a machine to answer what it was already asked: a command it says it
/// started is killed then, where otherwise it goes on until its start is answered.
const ANSWERED_WITHIN: Duration = Duration::from_secs(2);

/// How long a program asked to end is given to, before it is killed.
const ASKED_WITHIN: Duration = Duration::from_secs(2);

/// Why called off work comes to nothing, as whoever still waits for it is told.
fn gone() -> Failure {
    error("the environment was closed")
}

/// One piece of work.
#[derive(Default)]
pub struct Work {
    called_off: CancellationToken,
    /// Whether it was called off by its environment, which was closed.
    closing: CancellationToken,
    /// Whether a command of it was started that is not known to have ended.
    runs: AtomicBool,
    over: CancellationToken,
}

impl Work {
    pub fn is_called_off(&self) -> bool {
        self.called_off.is_cancelled()
    }

    fn closes(&self) {
        self.closing.cancel();
        self.called_off.cancel();
    }

    /// Refuses to go on once it is called off. Looked at right before anything is asked of a
    /// machine that is not to be asked for work nobody waits for.
    pub fn goes_on(&self) -> Result<(), Failure> {
        if self.is_called_off() {
            return Err(gone());
        }
        Ok(())
    }

    /// Waits for what changes nothing, or is no matter if it does, for as long as this is not
    /// called off.
    pub async fn while_wanted<T>(
        &self,
        does: impl Future<Output = Result<T, Failure>>,
    ) -> Result<T, Failure> {
        tokio::select! {
            biased;
            () = self.called_off.cancelled() => Err(gone()),
            done = does => done,
        }
    }

    /// Waits for a change asked of a machine, whose answer may never come: once the environment is
    /// closed, no longer than a little.
    pub async fn while_open<T>(
        &self,
        does: impl Future<Output = Result<T, Failure>>,
    ) -> Result<T, Failure> {
        let mut does = pin!(does);
        tokio::select! {
            biased;
            done = &mut does => return done,
            () = self.closing.cancelled() => {}
        }
        let late = timeout(ANSWERED_WITHIN, does).await;
        late.unwrap_or_else(|_| Err(gone()))
    }

    /// Waits for a command to end. Where the work is called off it is killed, and dead once this
    /// says so, as `shown`; dropped, this leaves it running.
    pub async fn waits(&self, running: &dyn Running, shown: &str) -> Result<Arc<Ended>, Failure> {
        self.waits_for(running, shown, false).await
    }

    /// As [`waits`](Self::waits), for what is asked to end before it is killed.
    pub async fn waits_asking(
        &self,
        running: &dyn Running,
        shown: &str,
    ) -> Result<Arc<Ended>, Failure> {
        self.waits_for(running, shown, true).await
    }

    async fn waits_for(
        &self,
        running: &dyn Running,
        shown: &str,
        asking: bool,
    ) -> Result<Arc<Ended>, Failure> {
        self.runs.store(true, Ordering::SeqCst);
        let said = tokio::select! {
            biased;
            () = self.called_off.cancelled() => {
                if asking {
                    running.asks();
                    let _ = timeout(ASKED_WITHIN, running.finished()).await;
                }
                running.kill().await;
                return Err(killed(shown));
            }
            said = running.finished() => said,
        };
        self.runs.store(false, Ordering::SeqCst);
        if self.closing.is_cancelled() {
            return Err(killed(shown));
        }
        said
    }

    /// Whether a command of it is being killed for nobody waiting for it any more.
    fn is_dying(&self) -> bool {
        self.is_called_off() && self.runs.load(Ordering::SeqCst)
    }

    /// Waits for a terminal to end, and kills it where the work is called off.
    pub async fn ends(&self, running: &dyn Running) {
        tokio::select! {
            () = self.called_off.cancelled() => running.kill().await,
            _ = running.finished() => {}
        }
    }
}

/// Work not yet over, which whoever ends it all finds here.
#[derive(Default)]
pub struct Works(Mutex<HashMap<u64, Arc<Work>>>);

impl Works {
    /// Begins a piece of work, found in each of `within` until it is over.
    pub fn begins<'a>(within: impl IntoIterator<Item = &'a Arc<Self>>) -> Begun {
        static NEXT: AtomicU64 = AtomicU64::new(0);
        let id = NEXT.fetch_add(1, Ordering::Relaxed);
        let work = Arc::<Work>::default();
        let within: Vec<Arc<Self>> = within.into_iter().cloned().collect();
        for one in &within {
            lock(&one.0).insert(id, work.clone());
        }
        Begun { work, id, within }
    }

    fn held(&self) -> Vec<Arc<Work>> {
        lock(&self.0).values().cloned().collect()
    }

    /// Calls it all off, and waits until it is over.
    pub async fn close(&self) {
        let held = self.held();
        for one in &held {
            one.closes();
        }
        over(&held).await;
    }

    /// Waits until the commands of what was given up are dead.
    pub async fn buries(&self) {
        let mut held = self.held();
        held.retain(|one| one.is_dying());
        over(&held).await;
    }
}

async fn over(held: &[Arc<Work>]) {
    let over = async {
        for one in held {
            one.over.cancelled().await;
        }
    };
    let _ = timeout(OVER_WITHIN, over).await;
}

/// A piece of work, over once this is dropped.
pub struct Begun {
    work: Arc<Work>,
    id: u64,
    within: Vec<Arc<Works>>,
}

impl Begun {
    pub fn work(&self) -> &Arc<Work> {
        &self.work
    }

    /// Calls it off, its environment having been closed before it began.
    pub fn closes(&self) {
        self.work.closes();
    }

    /// What calls it off once it is dropped.
    pub fn given_up(&self) -> DropGuard {
        self.work.called_off.clone().drop_guard()
    }

    /// Does it in a task of its own, called off where whoever waits for it is gone. What it comes
    /// to is dropped there where nobody takes it.
    pub async fn does<T, F>(self, does: impl FnOnce(Arc<Work>) -> F) -> Result<T, Failure>
    where
        T: Send + 'static,
        F: Future<Output = Result<T, Failure>> + Send + 'static,
    {
        let _given_up = self.given_up();
        let doing = does(self.work.clone());
        let done = tokio::spawn(async move {
            let said = doing.await;
            drop(self);
            said
        });
        done.await.unwrap_or_else(|why| match why.try_into_panic() {
            Ok(panic) => std::panic::resume_unwind(panic),
            Err(why) => Err(error(why.to_string())),
        })
    }
}

impl Drop for Begun {
    fn drop(&mut self) {
        for one in &self.within {
            lock(&one.0).remove(&self.id);
        }
        self.work.over.cancel();
    }
}

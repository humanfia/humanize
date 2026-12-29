//! How what an epic made is let go of: as each call ends, whoever asked for it, and by the end of
//! the epic at the latest.

use std::sync::Arc;

use super::calls::REAP;
use super::epic::Epic;
use super::tree::{Call, Releasable};
use crate::lifecycle::logs;
use crate::plugins::waited;
use crate::session::lock;

impl Epic {
    /// Lets go of what a call made once it and every call under it are over, and then of what
    /// the one around it did where it was waiting for this alone. Answers once that is done.
    pub async fn over(&self, call: &Arc<Call>) {
        let mut at = call.clone();
        loop {
            {
                let mut live = lock(&at.live);
                live.going -= 1;
                if live.going > 0 {
                    return;
                }
            }
            releases(at.lets_go()).await;
            at.slims();
            lock(&at.live).cleaned = true;
            at.moved.notify_waiters();
            match &at.parent {
                Some(above) if above.flow.is_some() => at = above.clone(),
                _ => return,
            }
        }
    }

    /// Waits for what a call that is over made to be gone, where the calls under it are over
    /// too: the last of them may still be letting go of its own, and then of this one's.
    pub async fn cleaned(&self, call: &Arc<Call>) {
        let under = |one: &Arc<Call>| one.around().any(|above| std::ptr::eq(above, &**call));
        if self.going().iter().any(under) {
            return;
        }
        loop {
            let moved = call.moved.notified();
            tokio::pin!(moved);
            moved.as_mut().enable();
            if lock(&call.live).cleaned {
                return;
            }
            moved.await;
        }
    }

    /// Carries something out that goes on whatever becomes of whoever asked for it, and that the
    /// end of the epic waits for.
    pub fn reaps(
        &self,
        work: impl Future<Output = ()> + Send + 'static,
    ) -> tokio::task::JoinHandle<()> {
        *lock(&self.reaping) += 1;
        let me = self.own();
        tokio::spawn(async move {
            let _reaped = Reaped(me);
            work.await;
        })
    }

    /// Ends every turn at once, with the harness that has it, and has no agent take one any more.
    /// What was said can still be kept in the state of the flow.
    pub fn quiets(&self) {
        let _ = self.shut_at.set(self.parts.clock.now());
        self.shut.cancel();
        for one in self.all_sessions() {
            // Waited for by the end of the epic, and by nobody here.
            drop(self.reaps(async move { one.rests().await }));
        }
    }

    /// Ends every call still going, and waits for what they made to be let go of and for their
    /// turns, whose spending is not all known before.
    pub async fn settles(&self) {
        let root = self.root.get().expect("begun");
        lock(&root.live).ended = true;
        root.moved.notify_waiters();
        self.ending.cancel();
        for call in self.going() {
            if self.ended(&call) {
                self.closes_out(&call, false, None);
                let me = self.own();
                self.reaps(async move { me.over(&call).await });
            }
        }
        self.changed();
        // Whoever has that lock may be waiting for the disk.
        let none_turns = || waited(|| *lock(&self.turning) == 0);
        tokio::select! {
            () = self.are_reaped(none_turns) => {}
            () = self.parts.clock.sleep(REAP) => {
                logs("cleaning up after a run took longer than 30 s");
            }
        }
    }

    /// Waits until nothing is carried out apart any more, and `also` holds.
    pub async fn are_reaped(&self, also: impl Fn() -> bool) {
        loop {
            let reaped = self.reaped.notified();
            tokio::pin!(reaped);
            reaped.as_mut().enable();
            if *lock(&self.reaping) == 0 && also() {
                return;
            }
            reaped.await;
        }
    }

    /// Lets go of something, whether or not this is waited for.
    pub async fn gives_back(&self, one: Arc<dyn Releasable>) {
        let _ = self.reaps(async move { lets_go(&*one).await }).await;
    }

    /// Whether the flow itself was called: what it was given met what it declares.
    pub fn is_called(&self) -> bool {
        lock(&self.calls).keys().any(|one| *one > 0)
    }

    /// The calls going, the oldest first.
    pub fn going(&self) -> Vec<Arc<Call>> {
        lock(&self.going).values().cloned().collect()
    }

    /// Ends a call, and answers whether it had not ended before.
    pub fn ended(&self, call: &Call) -> bool {
        let ended = std::mem::replace(&mut lock(&call.live).ended, true);
        lock(&self.going).remove(&call.number);
        call.moved.notify_waiters();
        !ended
    }
}

/// Something made for whoever waits for it, let go of where they gave it up, however late.
pub struct Handed<T> {
    epic: Arc<Epic>,
    made: Option<(T, Option<Arc<dyn Releasable>>)>,
}

impl<T> Handed<T> {
    pub fn new(epic: Arc<Epic>, made: T, by: Option<Arc<dyn Releasable>>) -> Self {
        Self {
            epic,
            made: Some((made, by)),
        }
    }

    pub fn takes(mut self) -> T {
        self.made.take().expect("taken once").0
    }
}

impl<T> Drop for Handed<T> {
    fn drop(&mut self) {
        if let Some((_, Some(by))) = self.made.take() {
            self.epic.reaps(async move { lets_go(&*by).await });
        }
    }
}

struct Reaped(Arc<Epic>);

impl Drop for Reaped {
    fn drop(&mut self) {
        *lock(&self.0.reaping) -= 1;
        self.0.reaped.notify_waiters();
    }
}

/// Lets go of some things one after another. Nothing one of them does keeps the next.
pub async fn releases(all: Vec<Arc<dyn Releasable>>) {
    for one in all {
        lets_go(&*one).await;
    }
}

/// Lets go of something nobody waits for: what goes wrong is only logged.
pub async fn lets_go(one: &dyn Releasable) {
    if let Err(why) = one.release().await {
        logs(format_args!("cleaning up after a flow failed: {why}"));
    }
}

#[cfg(test)]
mod tests {
    use std::sync::Mutex;

    use async_trait::async_trait;

    use super::*;
    use crate::seam::Failure;

    /// What a call opened, which writes down that it was let go of.
    struct Opened(&'static str, Arc<Mutex<Vec<&'static str>>>);

    #[async_trait]
    impl Releasable for Opened {
        async fn release(&self) -> Result<(), Failure> {
            lock(&self.1).push(self.0);
            match self.0 {
                "broken" => Err(Failure::new("SessionError", "it does not close")),
                _ => Ok(()),
            }
        }
    }

    /// REQ-DAEMON-028: one session that goes wrong in closing keeps none after it open.
    #[tokio::test]
    async fn what_goes_wrong_in_closing_keeps_nothing_after_it_open() {
        let closed = Arc::default();
        let opened = |name| Arc::new(Opened(name, Arc::clone(&closed))) as Arc<dyn Releasable>;
        releases(["one", "broken", "two"].map(opened).into()).await;
        assert_eq!(*lock(&closed), ["one", "broken", "two"]);
    }
}

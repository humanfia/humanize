//! The lines a control channel has still to write.
//!
//! What a command writes comes faster than a channel carries it, and as many lines as wait are
//! held in memory, out of reach of a client that asks for the command to be held. Whoever has
//! something of no known end to say waits for [`Queue::room`] first, off the runtime's threads,
//! or for [`Queue::comes_room`] on them. Everything else is queued at once.

use std::sync::{Arc, Condvar, Mutex, MutexGuard, PoisonError};
use std::time::Duration;

use serde_json::Value;
use tokio::sync::Notify;

/// The most lines that wait before one of no known end does. A command's are 87 KiB at most.
const MOST: usize = 32;

/// How often one that waits looks whether it still has to.
const LOOKING: Duration = Duration::from_millis(100);

/// How many lines wait to be written.
#[derive(Default)]
pub struct Queue {
    lines: Mutex<usize>,
    fewer: Condvar,
    /// Told as `fewer` is.
    told: Notify,
}

/// A line that waits, until it is written or the channel that was to write it has ended.
pub struct Line {
    said: Value,
    queue: Arc<Queue>,
}

impl Queue {
    fn lines(&self) -> MutexGuard<'_, usize> {
        self.lines.lock().unwrap_or_else(PoisonError::into_inner)
    }

    /// `said`, counted for as long as it is held.
    pub fn line(self: &Arc<Self>, said: Value) -> Line {
        *self.lines() += 1;
        let queue = Arc::clone(self);
        Line { said, queue }
    }

    /// Waits until fewer than [`MOST`] lines wait.
    pub fn room(&self) {
        let lines = self.lines();
        let waited = self.fewer.wait_while(lines, |lines| *lines >= MOST);
        drop(waited.unwrap_or_else(PoisonError::into_inner));
    }

    /// [`Queue::room`], holding up no thread.
    pub async fn comes_room(&self) {
        loop {
            // Told of each line written from here on.
            let fewer = self.told.notified();
            if *self.lines() < MOST {
                return;
            }
            fewer.await;
        }
    }

    /// [`Queue::room`], or until `hurried` says that what is to be said has an end after all.
    pub fn room_unless(&self, hurried: impl Fn() -> bool) {
        let mut lines = self.lines();
        while *lines >= MOST && !hurried() {
            let waited = self.fewer.wait_timeout(lines, LOOKING);
            lines = waited.unwrap_or_else(PoisonError::into_inner).0;
        }
    }

    /// Waits a moment for what [`Queue::room`] waits for, and says whether it came.
    pub fn room_soon(&self) -> bool {
        let waited = self
            .fewer
            .wait_timeout_while(self.lines(), LOOKING, |lines| *lines >= MOST);
        !waited.unwrap_or_else(PoisonError::into_inner).1.timed_out()
    }
}

impl std::fmt::Display for Line {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        self.said.fmt(f)
    }
}

impl Drop for Line {
    fn drop(&mut self) {
        *self.queue.lines() -= 1;
        self.queue.fewer.notify_all();
        self.queue.told.notify_waiters();
    }
}

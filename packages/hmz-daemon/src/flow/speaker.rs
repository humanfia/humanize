//! Who speaks on a connection of a worker, and what is over only once the worker has the answer
//! that says so.

use std::collections::HashMap;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use super::tree::Turning;
use crate::session::lock;

/// How long the blobs of an answer are waited for: a worker is not bound to close them.
pub(super) const READING: Duration = Duration::from_secs(30);

/// What one connection was used for, and what goes on until its worker has the answer it waits
/// for on it.
#[derive(Default)]
pub struct Speaker {
    takes: AtomicBool,
    held: Mutex<Vec<Turning>>,
}

impl Speaker {
    /// It took its calls over this connection.
    pub fn takes_here(&self) {
        self.takes.store(true, Ordering::Relaxed);
    }

    pub fn is_taking(&self) -> bool {
        self.takes.load(Ordering::Relaxed)
    }

    /// Has a turn count as under way until its answer is written.
    pub fn holds(&self, turning: Turning) {
        lock(&self.held).push(turning);
    }

    pub fn is_holding(&self) -> bool {
        !lock(&self.held).is_empty()
    }

    /// The answer was written.
    pub fn written(&self) {
        let written = std::mem::take(&mut *lock(&self.held));
        drop(written);
    }
}

/// The turns whose answers name blobs that are yet to be read, by each blob.
#[derive(Default)]
pub struct Unread(Mutex<HashMap<String, Arc<Vec<Turning>>>>);

impl Unread {
    /// Has what a speaker holds go on until every one of these blobs is closed, or has had its
    /// time.
    pub fn keeps(self: &Arc<Self>, speaker: &Speaker, blobs: Vec<String>) {
        let held = std::mem::take(&mut *lock(&speaker.held));
        if held.is_empty() {
            return;
        }
        let held = Arc::new(held);
        lock(&self.0).extend(blobs.iter().map(|one| (one.clone(), held.clone())));
        drop(held);
        let me = Arc::downgrade(self);
        tokio::spawn(async move {
            tokio::time::sleep(READING).await;
            if let Some(me) = me.upgrade() {
                blobs.iter().for_each(|one| me.read(one));
            }
        });
    }

    /// A blob was read, or never will be.
    pub fn read(&self, blob: &str) {
        let read = lock(&self.0).remove(blob);
        drop(read);
    }

    pub fn clear(&self) {
        let all = std::mem::take(&mut *lock(&self.0));
        drop(all);
    }
}

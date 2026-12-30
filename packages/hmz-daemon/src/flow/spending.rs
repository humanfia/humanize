//! What an epic spends as its record says it, and what becomes of one that cannot say it.

use std::sync::atomic::Ordering;

use crate::wire::flow::ErrorKind;
use serde_json::{Map, json};

use super::epic::Epic;
use super::failing::failure;
use crate::lifecycle::logs;
use crate::plugins::waited;
use crate::seam::Failure;
use crate::seam::money::Counting;
use crate::session::lock;

impl Epic {
    /// Writes down that a turn begins; false where what it spends could not be told of after, or
    /// what one before it spent could not.
    pub fn turn_begins(&self) -> bool {
        // With the lock: whoever has it may be waiting for the disk.
        waited(|| {
            let mut turning = lock(&self.turning);
            *turning += 1;
            let told = *turning > 1 || self.says_spent("spending", false);
            // Another may have failed to be written down while this one waited for it.
            told && !self.unaccounted.load(Ordering::Relaxed)
        })
    }

    pub fn turn_ends(&self) -> bool {
        let told = waited(|| {
            let mut turning = lock(&self.turning);
            *turning -= 1;
            self.says_spent("spending", *turning == 0)
        });
        self.reaped.notify_waiters();
        told
    }

    /// Writes down what the epic spent, in dollars only where that is all of it: no turn is
    /// under way, and what each spent is known.
    pub fn says_spent(&self, event: &str, settled: bool) -> bool {
        let Some(record) = self.record.get() else {
            return true;
        };
        if self.accounted_for.load(Ordering::Relaxed) {
            return true;
        }
        let spent = self.usage();
        let mut said = Map::new();
        let known = settled && spent.counting >= Counting::Accounted;
        if known && spent.cost.is_finite() && spent.cost >= 0.0 {
            let name = if spent.counting == Counting::Exact {
                "cost"
            } else {
                "accounted_cost"
            };
            said.insert(name.to_owned(), json!(spent.cost));
        }
        said.insert("output_tokens".to_owned(), json!(spent.output_tokens));
        said.insert("seconds".to_owned(), json!(spent.duration));
        match record.keep(event, said) {
            Ok(()) => true,
            Err(why) => {
                // At once, for a turn that waits to begin until this is over.
                self.unaccounted.store(true, Ordering::Relaxed);
                logs(format_args!(
                    "what the run has spent could not be written down: {why}"
                ));
                false
            }
        }
    }

    /// Takes no further turn, and keeps no more of the epic's progress: what it spent could not
    /// be written down.
    pub fn loses_count(&self) {
        self.unaccounted.store(true, Ordering::Relaxed);
        if let Some(journal) = self.journal.get() {
            journal.stops("what the run spent could not be written down");
        }
    }

    /// Refuses a turn of an epic that could not say what an earlier one spent.
    pub fn accounted(&self, canonical: &str) -> Result<(), Failure> {
        if !self.unaccounted.load(Ordering::Relaxed) {
            return Ok(());
        }
        let why = format!(
            "{canonical}: what the run spent could not be written down, so it takes no further \
             turn"
        );
        Err(failure(ErrorKind::FlowRuntimeError, why))
    }

    /// Keeps the first spend a finite cost could not count, which the epic's end says.
    pub fn uncountable(&self, why: Failure) -> Failure {
        lock(&self.uncounted).get_or_insert_with(|| why.clone());
        why
    }
}

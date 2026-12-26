//! Work taken step by step to its end, though one of the steps panics.

use std::any::Any;
use std::panic::{AssertUnwindSafe, resume_unwind};

use futures_util::FutureExt as _;

/// What the first step that panicked said, if one did.
#[derive(Default)]
pub struct Steps(Option<Box<dyn Any + Send>>);

impl Steps {
    /// Takes one, and answers what it came to, or None where it panicked.
    pub async fn takes<T>(&mut self, step: impl Future<Output = T>) -> Option<T> {
        match AssertUnwindSafe(step).catch_unwind().await {
            Ok(done) => Some(done),
            Err(why) => {
                self.0.get_or_insert(why);
                None
            }
        }
    }

    pub fn has_panicked(&self) -> bool {
        self.0.is_some()
    }

    /// Goes on with the panic, once all that was to be done is.
    pub fn goes_on(self) {
        if let Some(why) = self.0 {
            resume_unwind(why);
        }
    }
}

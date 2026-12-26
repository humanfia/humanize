//! The questions of what flows declare this process asks, each of a worker started for it, so that
//! none of the workers is left as the process goes.

use tokio_util::sync::{CancellationToken, WaitForCancellationFutureOwned};

use crate::api::{DaemonApp, Part};
use crate::going::{Going, Held};

/// The questions whose worker is not gone yet.
#[derive(Default)]
pub struct Questions {
    asked: Going,
    over: CancellationToken,
}

impl Part for Questions {
    fn new(_app: &DaemonApp) -> Self {
        Self::default()
    }
}

impl Questions {
    /// Counts one, for as long as this is held; None once they are over.
    pub fn hold(&self) -> Option<Held> {
        // Counted first, so that whoever ends them waits for it or this sees that they are over.
        let held = self.asked.hold();
        (!self.over.is_cancelled()).then_some(held)
    }

    /// Waits until they are over.
    pub fn over(&self) -> WaitForCancellationFutureOwned {
        self.over.clone().cancelled_owned()
    }

    /// Has every worker told to stop and none started any more, and waits until all are gone: each
    /// is killed that is still there 20 s after.
    pub async fn end(&self) {
        self.over.cancel();
        self.asked.ended().await;
    }
}

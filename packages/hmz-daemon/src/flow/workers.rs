//! The flow workers this process started, so that none of them is left as it goes.

use std::time::Duration;

use hmz_wire::flow::ErrorKind;
use tokio_util::sync::{CancellationToken, WaitForCancellationFutureOwned};

use super::checked::Checked;
use super::failing::failure;
use crate::api::{DaemonApp, Part};
use crate::going::{Going, Held};
use crate::seam::Failure;

/// Whose the sockets of the daemon's own workers are, which no runner's are named by.
pub const DAEMON: &str = "daemon";

/// The workers that are not gone yet: asked what a flow declares, kept for an epic, or running one.
#[derive(Default)]
pub struct Workers {
    there: Going,
    over: CancellationToken,
    /// What the sockets they call back on are named by, so that those of a process that was killed
    /// are known for its own.
    pub whose: String,
    /// What those that are gone said of a flow whose epic may start next.
    pub checked: Checked,
}

impl Part for Workers {
    fn new(_app: &DaemonApp) -> Self {
        Self::of(DAEMON)
    }
}

impl Workers {
    pub fn of(whose: &str) -> Self {
        Self {
            whose: whose.to_owned(),
            ..Self::default()
        }
    }

    /// Counts one, for as long as this is held: refused once they are over.
    pub fn hold(&self) -> Result<Held, Failure> {
        // Counted first, so that whoever ends them waits for it or this sees that they are over.
        let held = self.there.hold();
        if self.over.is_cancelled() {
            return Err(over());
        }
        Ok(held)
    }

    /// For how long each has been gone, or None while one is there.
    pub fn gone(&self) -> Option<Duration> {
        self.there.over()
    }

    /// Waits until they are over: whoever holds one is to end it then.
    pub fn over(&self) -> WaitForCancellationFutureOwned {
        self.over.clone().cancelled_owned()
    }

    /// Has every worker told to stop and none started any more, and waits until all are gone: each
    /// is killed that is still there 20 s after.
    pub async fn end(&self) {
        self.over.cancel();
        self.there.ended().await;
    }
}

/// Why no worker is started or answers any more.
pub fn over() -> Failure {
    failure(ErrorKind::Cancelled, "The daemon is stopping.")
}

//! The flow workers this process started, so that none of them is left as it goes.

use std::sync::Arc;
use std::time::Duration;

use crate::wire::flow::ErrorKind;
use tokio_util::sync::{CancellationToken, WaitForCancellationFutureOwned};

use super::failing::failure;
use super::spare::{After, Ahead};
use crate::api::{DaemonApp, Part};
use crate::going::{Going, Held};
use crate::seam::Failure;
use crate::seam::reach::Controller;

/// Whose the sockets of the daemon's own workers are, which no runner's are named by.
pub const DAEMON: &str = "daemon";

/// The workers that are not gone yet: asked what a flow declares, kept for an epic, or running one.
#[derive(Default)]
pub struct Workers {
    there: Going,
    over: CancellationToken,
    /// What the sockets of those started here are named by, so that those of a daemon that was killed
    /// are known for its own.
    pub whose: String,
    /// What starts them, of the runner of epics: those of the daemon, which runs none, are started
    /// here.
    pub(super) controller: Option<Arc<dyn Controller>>,
    /// Those started before anybody asked anything of one, which are none of `there`.
    pub(super) ahead: Ahead,
}

impl Part for Workers {
    fn new(_app: &DaemonApp) -> Self {
        Self::of(DAEMON).ahead_after(After::Questions)
    }
}

impl Workers {
    pub fn of(whose: &str) -> Self {
        Self {
            whose: whose.to_owned(),
            ..Self::default()
        }
    }

    /// Those of a runner, which the coganchor controller starts.
    pub fn through(controller: Arc<dyn Controller>) -> Self {
        Self {
            controller: Some(controller),
            ..Self::default()
        }
    }

    /// Whether epics are run in them.
    pub(super) fn run_epics(&self) -> bool {
        self.controller.is_some()
    }

    /// The same, which start the next one ahead after something.
    pub fn ahead_after(mut self, after: After) -> Self {
        self.ahead.after = after;
        self
    }

    pub(super) fn starts_after(&self, what: After) -> bool {
        self.ahead.after == what
    }

    /// Counts one, for as long as this is held: refused once they are over.
    pub fn hold(&self) -> Result<Held, Failure> {
        // Counted first, so that whoever ends them waits for it or this sees that they are over.
        let held = self.there.hold();
        if self.is_over() {
            return Err(over());
        }
        Ok(held)
    }

    pub(super) fn is_over(&self) -> bool {
        self.over.is_cancelled()
    }

    /// For how long each has been gone, or None while one is there. One that was started ahead and
    /// is asked nothing yet is none to stay for.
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
        tokio::join!(self.there.ended(), self.ahead.there.ended());
    }
}

/// Why no worker is started or answers any more.
pub fn over() -> Failure {
    failure(ErrorKind::Cancelled, "The daemon is stopping.")
}

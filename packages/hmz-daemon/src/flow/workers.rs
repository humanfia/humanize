//! The flow workers this process started, so that none of them is left as it goes.

use std::path::Path;
use std::sync::Arc;
use std::time::Duration;

use crate::wire::flow::ErrorKind;
use tokio::sync::OnceCell;
use tokio_util::sync::{CancellationToken, WaitForCancellationFutureOwned};

use super::failing::failure;
use super::spare::{After, Ahead};
use super::there::opens;
use super::worker::{Launch, launch};
use crate::api::{DaemonApp, Part};
use crate::coganchor::CogAnchorClient;
use crate::going::{Going, Held};
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::flow::Found;
use crate::seam::reach::Controller;

/// The workers that are not gone yet: asked what a flow declares, kept for an epic, or running one.
pub struct Workers {
    there: Going,
    over: CancellationToken,
    /// What starts them.
    pub(super) controller: Arc<dyn Controller>,
    /// Set once that was seen to run, or not to.
    is_up: Arc<OnceCell<()>>,
    /// Those started before anybody asked anything of one, which are none of `there`.
    pub(super) ahead: Ahead,
}

impl Part for Workers {
    fn new(app: &DaemonApp) -> Self {
        let controller = Arc::new(CogAnchorClient::new(app.places.clone()));
        Self::through(controller).ahead_after(After::Questions)
    }
}

impl Workers {
    /// Those that a coganchor controller starts.
    pub fn through(controller: Arc<dyn Controller>) -> Self {
        Self {
            there: Going::default(),
            over: CancellationToken::new(),
            controller,
            is_up: Arc::default(),
            ahead: Ahead::default(),
        }
    }

    /// Those of a test that starts none.
    #[cfg(test)]
    pub fn none() -> Arc<Self> {
        use crate::coganchor::fake::{Does, FakeController};
        Arc::new(Self::through(FakeController::new(|_| Does::ends(1, ""))))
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

    /// What a flow is run by here. The first time the controller is brought up meanwhile: finding
    /// the Python of a flow starts one, which takes as long.
    pub(super) async fn launches(
        &self,
        flow: &Found,
        workspace: Option<&Path>,
        places: &Places,
    ) -> Result<Launch, Failure> {
        if !self.is_up.initialized() {
            tokio::spawn(self.comes_up());
        }
        tokio::select! {
            biased;
            () = self.over() => Err(over()),
            launch = launch(flow, workspace, places) => launch,
        }
    }

    /// Waits until the controller was seen to run, once. Why it does not is said to whoever starts
    /// a worker by it then.
    pub(super) fn comes_up(&self) -> impl Future<Output = ()> + Send + 'static {
        let (is_up, controller) = (self.is_up.clone(), self.controller.clone());
        async move {
            let opens = async {
                if let Ok(session) = opens(controller).await {
                    session.close();
                }
            };
            is_up.get_or_init(|| opens).await;
        }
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

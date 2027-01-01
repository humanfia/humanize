//! A conversation that is lost: the process it was had in went, and no other could take it up.

use std::sync::Arc;

use super::shell;
use super::talk::Chat;
use crate::seam::Failure;
use crate::seam::agent::AgentSession;
use crate::seam::env::{EnvDriver, Ran};
use crate::seam::failure::Lost;
use crate::session::lock;
use crate::wire::harness::How;

/// What the person is told of a conversation that could not be carried on.
pub(super) fn restarted(why: &str) -> String {
    format!("This conversation could not be carried on ({why}), so this is a new one.")
}

/// A conversation opened that is the chat's once this is emptied: closed where it is given up
/// before that.
pub(super) struct Opened(pub(super) Option<Arc<dyn AgentSession>>);

impl Drop for Opened {
    fn drop(&mut self) {
        if let Some(session) = self.0.take() {
            tokio::spawn(async move { session.close().await });
        }
    }
}

/// What a `!` command came to.
pub(super) struct Shelled {
    /// What it printed: None where it was stopped before its end, or where nothing holds the
    /// assistant and the command is its harness's to run.
    pub ran: Option<Ran>,
    pub stopped: bool,
    /// The conversation opened in place of a lost one, and what the person is told of it.
    pub anew: Option<(Arc<dyn AgentSession>, String)>,
}

/// What opening another comes to: None where the person stopped it.
type Renewed = Option<Result<Arc<dyn AgentSession>, Failure>>;

impl Chat {
    /// Opens another conversation in place of one that is lost, and says whether the person
    /// stopped the turn that found it so, which is still open for that until this is over.
    pub(super) async fn renews(&self) -> (Renewed, bool) {
        self.unless_stopped(self.goes_anew()).await
    }

    /// Opens a conversation for the turn that is open, which the person may stop meanwhile: what
    /// that came to, None where it was given up, and whether they did.
    pub(super) async fn unless_stopped<T>(
        &self,
        opens: impl Future<Output = T>,
    ) -> (Option<T>, bool) {
        let turning = lock(&self.state).turning.clone();
        let stops = turning.unwrap_or_default();
        let opened = tokio::select! {
            biased;
            () = stops.cancelled() => None,
            opened = opens => Some(opened),
        };
        let mut state = lock(&self.state);
        state.turning = None;
        let stopped = std::mem::take(&mut state.interrupted);
        (opened, stopped)
    }

    /// Runs a `!` command held to what the assistant is, in another conversation where the one
    /// that says so is lost. One that is the chat's open turn is the person's to stop from here to
    /// its end, whatever it is in the middle of.
    pub(super) async fn shells(
        &self,
        (command, how): (&str, How),
        session: &Arc<dyn AgentSession>,
        local: &Arc<dyn EnvDriver>,
    ) -> Shelled {
        let mut anew = None;
        let asked = (command, how != How::Emulate);
        let runs = self.shells_in(asked, session, local, &mut anew);
        let (ran, stopped) = if shell::is_turn(how) {
            {
                let mut state = lock(&self.state);
                state.begins();
                state.took = true;
            }
            let (ran, stopped) = self.unless_stopped(runs).await;
            (ran.flatten(), stopped)
        } else {
            (runs.await, false)
        };
        Shelled { ran, stopped, anew }
    }

    /// The same, for as long as nobody stops it. Another conversation it opens is the chat's from
    /// then on, and is said at once: this may be given up at any moment after.
    async fn shells_in(
        &self,
        asked: (&str, bool),
        session: &Arc<dyn AgentSession>,
        local: &Arc<dyn EnvDriver>,
        anew: &mut Option<(Arc<dyn AgentSession>, String)>,
    ) -> Option<Ran> {
        let controller = self.controller.as_ref();
        let unheld = |why| Some(shell::unheld(asked.0, why));
        let why = match shell::runs(asked, session, local, controller).await {
            Ok(ran) => return ran,
            Err(why) => why,
        };
        let opened = match self.goes_anew().await {
            Ok(opened) => opened,
            Err(none) => return unheld(none),
        };
        *anew = Some((opened.clone(), restarted(&why.message)));
        let ran = shell::runs(asked, &opened, local, controller).await;
        ran.unwrap_or_else(unheld)
    }
}

/// What a turn its conversation was lost with failed with: what the last attempt of it did, and
/// why no other conversation could be had, where none could.
pub(super) fn went(lost: &Lost, none: Option<&Failure>) -> String {
    let went = lost.went.as_ref().map(|one| one.message.as_str());
    match (went, none) {
        (Some(went), Some(none)) => format!("{went}\n{none}"),
        (None, Some(none)) => none.message.clone(),
        (went, None) => went.unwrap_or(&lost.why).to_owned(),
    }
}

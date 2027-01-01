//! A conversation that is lost: the process it was had in went, and no other could take it up.

use std::sync::Arc;

use super::shell;
use super::talk::Chat;
use crate::seam::Failure;
use crate::seam::agent::AgentSession;
use crate::seam::env::{EnvDriver, Ran};
use crate::seam::failure::Lost;
use crate::session::lock;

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
    /// that says so is lost: that one, and what the person is told of it, beside what it printed.
    /// None was run where nothing holds the assistant and `is_its`: its harness runs them itself.
    pub(super) async fn shells(
        &self,
        (command, is_its): (&str, bool),
        session: &Arc<dyn AgentSession>,
        local: &Arc<dyn EnvDriver>,
    ) -> (Option<Ran>, Option<(Arc<dyn AgentSession>, String)>) {
        let controller = self.controller.as_ref();
        let unheld = |why| Some(shell::unheld(command, why));
        let asked = (command, is_its);
        let why = match shell::runs(asked, session, local, controller).await {
            Ok(ran) => return (ran, None),
            Err(why) => why,
        };
        let anew = match self.renews().await.0 {
            Some(Ok(anew)) => anew,
            Some(Err(none)) => return (unheld(none), None),
            None => return (unheld(why), None),
        };
        let ran = shell::runs(asked, &anew, local, controller).await;
        let ran = ran.unwrap_or_else(unheld);
        (ran, Some((anew, restarted(&why.message))))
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

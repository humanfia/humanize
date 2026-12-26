//! What a chat's conversations say, as whoever follows the chat is told it.

use std::sync::Arc;

use async_trait::async_trait;

use crate::seam::agent::{AgentSession, Opened, Said, Watch};
use crate::seam::run::Told;

/// What a turn that failed is said as.
const FAILED: &str = "failed";

/// Passes on what the conversations of a chat say, but for a turn that failed: which the chat
/// says itself, once it knows that it goes on with that turn lost, by [`fails`].
pub(super) struct Telling(pub Arc<dyn Told>);

#[async_trait]
impl Watch for Telling {
    fn opened(&self, session: &Arc<dyn AgentSession>, about: &Opened) {
        self.0.opened(session, about);
    }

    fn said(&self, session: &Arc<dyn AgentSession>, said: &Said) {
        if said.kind != FAILED {
            self.0.said(session, said);
        }
    }

    fn closed(&self, session: &Arc<dyn AgentSession>) {
        self.0.closed(session);
    }

    async fn waiting(&self, session: &Arc<dyn AgentSession>) -> Vec<String> {
        self.0.waiting(session).await
    }
}

/// Says why a turn failed, by which whoever follows that turn alone tells it from one that
/// answered.
pub(super) fn fails(told: &Arc<dyn Told>, session: &Arc<dyn AgentSession>, why: &str) {
    let said = Said {
        kind: FAILED.to_owned(),
        text: why.to_owned(),
        ..Said::default()
    };
    told.said(session, &said);
}

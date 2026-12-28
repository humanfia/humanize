//! What a chat says of its own to whoever follows it.

use std::sync::Arc;

use crate::seam::agent::{AgentSession, Said};
use crate::seam::run::Told;

/// Says why a turn failed, by which whoever follows that turn alone tells it from one that
/// answered.
pub(super) fn fails(told: &Arc<dyn Told>, session: &Arc<dyn AgentSession>, why: &str) {
    let said = Said {
        kind: "failed".to_owned(),
        text: why.to_owned(),
        ..Said::default()
    };
    told.said(session, &said);
}

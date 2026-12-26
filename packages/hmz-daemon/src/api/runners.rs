//! `runners.hello`: a runner dialling this daemon.

use serde_json::json;

use super::Ask;
use crate::rpc::{PROTOCOL_VERSION, RpcError, RpcResult};

methods! {
    "runners.hello" => hello,
}

pub(super) const LOCAL: &str = "Only a runner on this daemon's own socket says hello as a runner.";

/// Takes the session on as the link of the runner that said it: a session no longer, it keeps
/// the daemon no more than its host does.
async fn hello(ask: Ask) -> RpcResult {
    let session = &ask.session;
    if session.kind() != "runner" || !session.local() {
        return Err(RpcError::forbidden(LOCAL));
    }
    let said = ask.text("protocol");
    if said.split('.').next() != PROTOCOL_VERSION.split('.').next() {
        return Err(RpcError::conflict(format!(
            "This daemon speaks protocol {PROTOCOL_VERSION}, not {said}."
        )));
    }
    ask.app.hosts.hello(session, &ask.params)?;
    ask.app.sessions.forget(session);
    // Closed as it was taken on, when its closing found no host to let go of.
    if let Some(hosted) = session.runner.get().filter(|_| session.is_closed()) {
        ask.app.hosts.went(hosted);
    }
    Ok(json!({}))
}

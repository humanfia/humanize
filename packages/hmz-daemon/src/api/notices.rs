//! `notices.*`: what a person is to be told of.

use std::sync::Arc;

use serde_json::{Value, json};
use tokio::sync::Notify;

use super::Ask;
use crate::rpc::{RpcError, RpcResult};
use crate::session::{Reach, Session, lock};
use crate::watch::notices::Notices;

methods! {
    "notices.list" => list,
    "notices.subscribe" => subscribe,
    "notices.unsubscribe" => unsubscribe,
}

/// The id a caller says it heard last.
fn heard(ask: &Ask) -> Result<Option<i64>, RpcError> {
    let after = &ask.params["after"];
    if after.is_null() {
        return Ok(None);
    }
    let whole = after.as_i64().or_else(|| {
        // JSON writes one whole number in more than one way.
        let one = after.as_f64().filter(|one| one.fract() == 0.0);
        one.map(|one| one as i64)
    });
    let whole = whole.filter(|one| *one >= 0);
    whole
        .map(Some)
        .ok_or_else(|| RpcError::bad_request("Say after as a whole number."))
}

async fn list(ask: Ask) -> RpcResult {
    let after = heard(&ask)?.unwrap_or(0);
    let notices = ask.app.part::<Notices>();
    let last = *notices.last().borrow();
    let mut kept = notices.since(after);
    kept.retain(|one| reached(ask.session.reach.as_ref(), one));
    Ok(json!({"notices": kept, "last": last}))
}

async fn subscribe(ask: Ask) -> RpcResult {
    let after = heard(&ask)?;
    let notices = ask.app.part::<Notices>();
    let last = *notices.last().borrow();
    let (sub, told) = (ask.session.numbered(), Arc::new(Notify::new()));
    lock(&ask.session.notices).insert(sub.clone(), told.clone());
    let after = after.unwrap_or(last);
    tokio::spawn(sends(ask.session, notices, sub.clone(), told, after));
    Ok(json!({"sub": sub, "last": last}))
}

async fn unsubscribe(ask: Ask) -> RpcResult {
    let sub = ask.text("sub");
    let held = lock(&ask.session.notices).remove(sub);
    held.ok_or_else(|| RpcError::gone(sub))?.notify_one();
    Ok(json!({}))
}

/// Sends every notice after one, and then each as it is made, until the subscription ends.
/// `told` first once the client has been answered with its `sub`.
async fn sends(
    session: Arc<Session>,
    notices: Arc<Notices>,
    sub: String,
    told: Arc<Notify>,
    mut after: i64,
) {
    let Some(peer) = session.peer().cloned() else {
        return;
    };
    let mut last = notices.last();
    tokio::select! {
        () = told.notified() => {}
        () = peer.closed() => return,
    }
    loop {
        last.borrow_and_update();
        for one in notices.since(after) {
            after = one["id"].as_i64().unwrap_or(after);
            if !reached(session.reach.as_ref(), &one) {
                continue;
            }
            // Held as it goes out, so that none goes once the subscription has ended.
            let held = lock(&session.notices);
            if !held.contains_key(&sub) {
                return;
            }
            session.tell("notices.event", json!({"sub": sub, "notice": one}));
        }
        tokio::select! {
            made = last.changed() => if made.is_err() { return },
            () = told.notified() => {}
            () = peer.closed() => return,
        }
        if !lock(&session.notices).contains_key(&sub) {
            return;
        }
    }
}

/// Whether a session may be told of a notice: Ai-chan only of the hosts her reach reaches, and
/// of none of her own.
fn reached(reach: Option<&Reach>, notice: &Value) -> bool {
    let Some(reach) = reach else { return true };
    let text = |name: &str| notice[name].as_str().unwrap_or("");
    if text("slot").starts_with("ai:") {
        return false;
    }
    match reach.scope.as_str() {
        "daemon" => true,
        "workspace" => reach.workspace.as_deref() == Some(text("workspace")),
        "epic" => {
            let named = [text("epic"), text("chat")];
            let named = named.into_iter().find(|one| !one.is_empty());
            named.is_some() && named == reach.epic.as_deref()
        }
        _ => false,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// REQ-DAEMON-039: what a session may not reach it is not told of.
    #[test]
    fn a_reach_is_told_of_its_own_hosts_alone() {
        let reach = |scope: &str| Reach {
            id: 1,
            scope: scope.to_owned(),
            workspace: Some("/w".to_owned()),
            epic: Some("e1".to_owned()),
        };
        let notice = |workspace: &str, slot: &str, epic: &str, chat: &str| json!({"workspace": workspace, "slot": slot, "epic": epic, "chat": chat});
        let told = [
            notice("/w", "", "e1", ""),
            notice("/w", "chat:1", "", "e1"),
            notice("/w", "", "e2", ""),
            notice("/v", "", "", ""),
            notice("/w", "ai:1", "e1", ""),
        ];
        let each = |reach: Option<&Reach>| told.each_ref().map(|one| reached(reach, one));
        assert_eq!(each(None), [true; 5]);
        assert_eq!(
            each(Some(&reach("daemon"))),
            [true, true, true, true, false]
        );
        assert_eq!(
            each(Some(&reach("workspace"))),
            [true, true, true, false, false]
        );
        assert_eq!(
            each(Some(&reach("epic"))),
            [true, true, false, false, false]
        );
        assert_eq!(each(Some(&reach("none"))), [false; 5]);
    }
}

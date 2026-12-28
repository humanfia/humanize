//! `notices.*`: what a person is to be told of.

use std::sync::Arc;

use serde_json::json;
use tokio::sync::Notify;

use super::{Ask, DaemonApp};
use crate::aichan::reach::Held as Reaching;
use crate::rpc::{RpcError, RpcResult};
use crate::session::{Session, lock};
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
    let (kept, last) = notices.since(after);
    Ok(json!({"notices": kept, "last": last}))
}

async fn subscribe(ask: Ask) -> RpcResult {
    let after = heard(&ask)?;
    let notices = ask.app.part::<Notices>();
    let last = notices.last();
    let (sub, told) = (ask.session.numbered(), Arc::new(Notify::new()));
    lock(&ask.session.notices).insert(sub.clone(), told.clone());
    let after = after.unwrap_or(last);
    tokio::spawn(sends(
        ask.app,
        ask.session,
        notices,
        sub.clone(),
        told,
        after,
    ));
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
    app: Arc<DaemonApp>,
    session: Arc<Session>,
    notices: Arc<Notices>,
    sub: String,
    told: Arc<Notify>,
    mut after: i64,
) {
    let Some(peer) = session.peer().cloned() else {
        return;
    };
    let mut last = notices.told();
    tokio::select! {
        () = told.notified() => {}
        () = peer.closed() => return,
    }
    // Past any it was too far behind for, only its end is still to be told.
    let falls = session.falls();
    loop {
        last.borrow_and_update();
        let reaching = Reaching::of(&app, &session);
        for one in notices.since(after).0 {
            after = one["id"].as_i64().unwrap_or(after);
            if let Some(reaching) = &reaching
                && !reaching.notice(&one).await
            {
                continue;
            }
            // Held as it goes out, so that none goes once the subscription has ended.
            let held = lock(&session.notices);
            if !held.contains_key(&sub) {
                return;
            }
            session.tell_since(falls, "notices.event", json!({"sub": sub, "notice": one}));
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

#[cfg(test)]
mod tests {
    use super::*;
    use crate::aichan::reach::Reach;
    use crate::places::Places;
    use crate::session::{Carried, Sessions};

    /// REQ-DAEMON-039: what a session may not reach it is not told of.
    #[tokio::test]
    async fn a_reach_is_told_of_its_own_hosts_alone() {
        let root = tempfile::tempdir().unwrap();
        let app = Arc::new(DaemonApp::new(Places::under(root.path())));
        let notice = |workspace: &str, slot: &str, epic: &str, chat: &str| json!({"workspace": workspace, "slot": slot, "epic": epic, "chat": chat});
        let told = [
            notice("/w", "", "e1", ""),
            notice("/w", "chat:1", "", "e1"),
            notice("/w", "", "e2", ""),
            notice("/v", "", "", ""),
            notice("/w", "ai:1", "e1", ""),
        ];
        for (scope, expected) in [
            ("daemon", [true, true, true, true, false]),
            ("workspace", [true, true, true, false, false]),
            ("epic", [true, true, false, false, false]),
            ("none", [false; 5]),
        ] {
            let reach = Reach {
                scope: scope.to_owned(),
                workspace: "/w".to_owned(),
                epic: "e1".to_owned(),
                ..Reach::default()
            };
            let carried = Carried {
                reach: Some(reach),
                ..Carried::local()
            };
            let pipe = tokio::io::split(tokio::io::duplex(64).0);
            let session = Sessions::admit(&app, pipe, carried, || true).unwrap();
            let reaching = Reaching::of(&app, &session).unwrap();
            for (one, expected) in told.iter().zip(expected) {
                assert_eq!(reaching.notice(one).await, expected, "{scope}: {one}");
            }
        }
    }
}

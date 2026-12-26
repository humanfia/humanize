//! `epic.*`: an attached frontend, and what it asks.

use std::sync::Arc;

use serde_json::{Value, json};

use super::{Ask, DaemonApp, workspace};
use crate::hosts::{CLOSED, Subscription, checked};
use crate::rpc::{RpcError, RpcResult};
use crate::run::parts::Shelf;
use crate::session::lock;
use crate::trace::drivers::Drivers;
use crate::watch::following::Following;

methods! {
    "epic.attach" => attach,
    "epic.start" => crate::run::starting::start,
    "epic.say" => asks,
    "epic.unsay" => asks,
    "epic.answer" => asks,
    "epic.face" => asks,
    "epic.stop" => asks,
    "epic.force" => asks,
    "epic.afk" => asks,
    "epic.claim" => asks,
    "epic.release" => asks,
    "epic.board" => asks,
    "epic.aside" => asks,
    "epic.unaside" => asks,
    "epic.status" => asks,
    "epic.detach" => asks,
    "epic.quit" => asks,
}

/// What an epic's figures are worked out of: the logs its harnesses keep, and the prices this
/// machine does.
fn figuring(app: &DaemonApp) -> Following {
    let logs = Arc::new(app.part::<Drivers>().reading());
    Following::new(logs, app.part::<Shelf>().prices.clone())
}

async fn attach(ask: Ask) -> RpcResult {
    let app = &ask.app;
    let since = ask.params.get("since").filter(|one| one.is_object());
    let whole = |one: &Value| one["epoch"].is_string() && one["seq"].as_i64().is_some();
    if !since.is_none_or(whole) {
        let why = "epic.attach takes since as {epoch, seq}.";
        return Err(RpcError::invalid_params(why));
    }
    let slotted = || workspace::slot(ask.said("slot"), true);
    let named = if ask.flag("scratch") {
        None
    } else if ask.params.get("workspace").is_none() {
        return Err(RpcError::invalid_params("epic.attach needs workspace."));
    } else {
        // One already held is attached to whatever became of its directory.
        let named = workspace::named(&ask, true)?;
        Some(match app.hosts.get(&named, &slotted()?) {
            Some(_) => named,
            None => workspace::named(&ask, false)?,
        })
    };
    let slot = slotted()?;
    let attempt = ask.said("attempt");
    if let Some(attempt) = attempt {
        let flows = !slot.starts_with("chat:") && !slot.starts_with("ai:");
        checked(attempt, flows, || app.places.daemon_id())?;
    }
    let workspace = match named {
        Some(named) => named,
        // Once nothing is left to refuse, which would leave it behind.
        None => {
            let made = app.places.nofolder();
            made.map_err(|why| RpcError::new(503, why.to_string()))?
        }
    };
    let sub = loop {
        let hosted = app.hosts.opened(&workspace, &slot).await?;
        let figures = ask.flag("figures").then(|| figuring(app));
        let sub = Subscription::new(ask.session.clone(), hosted.clone(), figures);
        let replay = ask.params.get("replay") != Some(&json!(false));
        let Err(why) = hosted.attach(&sub, replay, since, &app.places.user()).await else {
            break sub;
        };
        lock(&ask.session.subs).remove(&sub.sub);
        // Ai-chan's host closing as it is attached to is started again once it has gone.
        let again = slot.starts_with("ai:") && why.message == CLOSED;
        if !again || !app.hosts.outwaited(&hosted).await {
            return Err(why);
        }
    };
    if ask.session.is_closed() {
        sub.dropped();
        let why = "the frontend went while it was saying hello";
        return Err(RpcError::conflict(why));
    }
    if let Some(attempt) = attempt
        && let Err(why) = app.hosts.reserves(attempt, &sub).await
    {
        sub.dropped();
        return Err(why);
    }
    if sub.is_gone() {
        // Its client was told of no `sub` yet, so it is told of no end either.
        sub.dropped();
        return Err(RpcError::conflict("This frontend has gone."));
    }
    let hosted = &sub.hosted;
    Ok(json!({
        "sub": sub.sub, "client": sub.client(),
        "workspace": hosted.workspace, "slot": hosted.slot,
    }))
}

/// What an attached frontend asks its host, which answers it.
async fn asks(ask: Ask) -> RpcResult {
    let sub = ask.session.subscription(ask.text("sub"))?;
    let mut said = ask.but(&["sub", "idem"]);
    let does = ask.method.trim_start_matches("epic.");
    said.insert("do".into(), Value::from(does));
    sub.hosted.ask(sub.client(), said).await
}

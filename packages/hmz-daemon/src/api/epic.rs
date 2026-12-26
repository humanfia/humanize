//! `epic.*`: an attached frontend, and what it asks.

use serde_json::{Value, json};

use super::{Ask, workspace};
use crate::hosts::Subscription;
use crate::rpc::{RpcError, RpcResult};
use crate::session::lock;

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

async fn attach(ask: Ask) -> RpcResult {
    let app = &ask.app;
    let slot = workspace::slot(ask.said("slot"), true)?;
    let workspace = if ask.flag("scratch") {
        let made = app.places.nofolder();
        made.map_err(|why| RpcError::new(503, why.to_string()))?
    } else if ask.params.get("workspace").is_some() {
        // One already held is attached to whatever became of its directory.
        let named = workspace::named(&ask, true)?;
        match app.hosts.get(&named, &slot) {
            Some(_) => named,
            None => workspace::named(&ask, false)?,
        }
    } else {
        return Err(RpcError::invalid_params("epic.attach needs workspace."));
    };
    let hosted = app.hosts.opened(&workspace, &slot).await?;
    let sub = Subscription::new(ask.session.clone(), hosted.clone());
    let replay = ask.params.get("replay") != Some(&json!(false));
    let since = ask.params.get("since").filter(|one| one.is_object());
    let user = app.places.user();
    if let Err(why) = hosted.attach(&sub, replay, since, &user).await {
        lock(&ask.session.subs).remove(&sub.sub);
        return Err(why);
    }
    if ask.session.is_closed() {
        sub.dropped();
        let why = "the frontend went while it was saying hello";
        return Err(RpcError::conflict(why));
    }
    if let Some(attempt) = ask.said("attempt") {
        if let Err(why) = app.hosts.reserve(&workspace, attempt, &sub) {
            sub.dropped();
            return Err(why);
        }
        *lock(&sub.attempt) = attempt.to_owned();
    }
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

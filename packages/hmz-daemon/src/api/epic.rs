//! `epic.*`: an attached frontend, and what it asks.

use serde_json::{Value, json};

use super::{Ask, workspace};
use crate::hosts::{CLOSED, Subscription, checked};
use crate::rpc::{RpcError, RpcResult};
use crate::session::lock;
use crate::store::settings::read_settings_json;

methods! {
    "epic.attach" => attach,
    "epic.start" => start,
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
    let attempt = ask.said("attempt");
    if let Some(attempt) = attempt {
        // Before any host is opened, or any workspace made, for it.
        let flows = !slot.starts_with("chat:") && !slot.starts_with("ai:");
        checked(attempt, flows, || app.places.daemon_id())?;
    }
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
    let sub = loop {
        let hosted = app.hosts.opened(&workspace, &slot).await?;
        let figures = ask.flag("figures");
        let sub = Subscription::new(&app.hosts, ask.session.clone(), hosted.clone(), figures);
        let replay = ask.params.get("replay") != Some(&json!(false));
        let since = ask.params.get("since").filter(|one| one.is_object());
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

/// Starts an epic on the host attached, by the name its frontend attached with, once.
async fn start(ask: Ask) -> RpcResult {
    let sub = ask.session.subscription(ask.text("sub"))?;
    let hosted = &sub.hosted;
    if hosted.slot.starts_with("chat:") {
        return Err(RpcError::conflict("a chat is started with chat.start"));
    }
    let attempt = std::mem::take(&mut *lock(&sub.attempt));
    let _handing = if attempt.is_empty() {
        None
    } else {
        let hosts = &ask.app.hosts;
        Some(hosts.handing(&hosted.workspace, &attempt, &sub)?)
    };
    let settings = read_settings_json(&ask.app.places.settings_toml());
    // Settings that cannot be read are not known to be off.
    hosted.starts_epics(&settings.unwrap_or_else(|_| json!({"strict_cost_caps": true})))?;
    // The epic is checked here as `flows.check` checks it, before its host is asked.
    let mut said = ask.but(&["sub", "idem", "attempt"]);
    said.insert("do".into(), json!("start"));
    if !attempt.is_empty() {
        said.insert("attempt".into(), json!(attempt));
    }
    let mut answer = hosted.ask(sub.client(), said).await?;
    answer["slot"] = json!(hosted.slot);
    answer["workspace"] = json!(hosted.workspace);
    Ok(answer)
}

/// What an attached frontend asks its host, which answers it.
async fn asks(ask: Ask) -> RpcResult {
    let sub = ask.session.subscription(ask.text("sub"))?;
    let mut said = ask.but(&["sub", "idem"]);
    let does = ask.method.trim_start_matches("epic.");
    said.insert("do".into(), Value::from(does));
    sub.hosted.ask(sub.client(), said).await
}

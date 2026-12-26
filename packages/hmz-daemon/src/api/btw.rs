//! `btw.*`: side questions beside an epic, asked of a copy of one of its sessions.
//!
//! An aside is kept by the name a client gives it, per workspace, and is asked through a
//! frontend of the daemon's own on the host that holds its epic.

mod asides;
mod asking;
mod following;
mod link;
mod past;
mod prompts;
#[cfg(test)]
mod tests;

use std::collections::HashMap;
use std::sync::{Arc, Mutex};

use serde_json::json;

use super::{Ask, DaemonApp, Part, workspace};
use crate::rpc::RpcResult;
use crate::session::lock;
use asides::Asides;
use link::Hosting;

methods! {
    "btw.list" => list,
    "btw.ask" => ask,
    "btw.leave" => leave,
}

/// The asides of every workspace, by its path.
struct Btw(Mutex<HashMap<String, Arc<Asides>>>);

impl Part for Btw {
    fn new(_app: &DaemonApp) -> Self {
        Self(Mutex::default())
    }
}

fn held(ask: &Ask) -> Result<Option<Arc<Asides>>, crate::rpc::RpcError> {
    let named = workspace::named(ask, true)?;
    Ok(lock(&ask.app.part::<Btw>().0).get(&named).cloned())
}

/// The chat or epic a call is about, or "" for the epic in view.
fn about(ask: &Ask) -> &str {
    match ask.text("chat") {
        "" => ask.text("epic"),
        chat => chat,
    }
}

async fn list(ask: Ask) -> RpcResult {
    let asides = held(&ask)?.map(|held| held.listed(about(&ask)));
    Ok(json!({ "asides": asides.unwrap_or_default() }))
}

async fn ask(ask: Ask) -> RpcResult {
    let named = workspace::named(&ask, false)?;
    let held = lock(&ask.app.part::<Btw>().0)
        .entry(named.clone())
        .or_insert_with(|| {
            let reach = Hosting(Arc::downgrade(&ask.app));
            Asides::new(&named, ask.app.places.clone(), Arc::new(reach))
        })
        .clone();
    let question = prompts::spaced(ask.text("question"));
    let (name, to) = (ask.text("aside"), ask.text("to"));
    held.ask(name, to, about(&ask), &question).await
}

async fn leave(ask: Ask) -> RpcResult {
    if let Some(held) = held(&ask)? {
        held.leave(ask.said("aside")).await;
    }
    Ok(json!({}))
}

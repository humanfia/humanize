//! `chat.harness.*`: the sessions people had of a harness outside Humanize.

use std::path::PathBuf;

use serde_json::{Value, json};

use super::super::{Ask, workspace};
use super::kept::{reason, within};
use crate::chat::adopting::{self, Asked, Found};
use crate::chat::shelf::Shelf;
use crate::rpc::{RpcError, RpcResult};
use crate::trace::runs::Runs;

/// The workspace a call names, as it was said, which is how a harness wrote it down; and the
/// sessions each harness had there that no chat and no epic opened.
async fn found(ask: &Ask) -> Result<(PathBuf, Vec<Found>), RpcError> {
    let workspace = workspace::absolute(ask.text("workspace"))?;
    let app = ask.app.clone();
    let opened = tokio::task::spawn_blocking(move || app.part::<Shelf>().sessions()).await;
    let opened = opened.map_err(|why| RpcError::internal(why.to_string()))?;
    let owned =
        |harness: &str, ident: &str| opened.contains(&(harness.to_owned(), ident.to_owned()));
    let asked = ask.app.part::<Asked>();
    let found = asked.listed(&workspace.to_string_lossy(), owned).await;
    Ok((workspace, found))
}

fn row(one: &Found, workspace: &std::path::Path) -> Value {
    json!({
        "id": one.ident, "harness": one.harness, "title": one.title,
        "workspace": workspace::resolved(workspace), "model": one.model, "began": one.began,
        "updated": one.updated, "continuable": one.continuable,
    })
}

/// The session a call names.
async fn named(ask: &Ask) -> Result<(PathBuf, Found), RpcError> {
    let (harness, session) = (ask.text("harness"), ask.text("session"));
    let (workspace, found) = found(ask).await?;
    let mut found = found.into_iter();
    match found.find(|one| one.harness == harness && one.ident == session) {
        Some(one) => Ok((workspace, one)),
        None => Err(RpcError::not_found(format!(
            "There is no {harness} session {session} of {}.",
            workspace.display()
        ))),
    }
}

pub async fn list(ask: Ask) -> RpcResult {
    let offset = within(&ask, "offset", 0, 0)?;
    let limit = within(&ask, "limit", 50, 1)?;
    let (workspace, found) = found(&ask).await?;
    let page = found.iter().skip(offset).take(limit);
    let page: Vec<Value> = page.map(|one| row(one, &workspace)).collect();
    Ok(json!({"sessions": page, "total": found.len(), "offset": offset, "limit": limit}))
}

pub async fn get(ask: Ask) -> RpcResult {
    let (workspace, one) = named(&ask).await?;
    let mut said = row(&one, &workspace);
    if ask.flag("trace") {
        said["trace"] = ask
            .app
            .part::<Runs>()
            .said(&one.harness, &one.ident)
            .await?;
    }
    Ok(said)
}

pub async fn adopt(ask: Ask) -> RpcResult {
    let harness = ask.text("harness");
    if !ask.app.part::<Asked>().carries(harness).await {
        let why = format!("A session of {harness} cannot be continued in a chat.");
        return Err(RpcError::conflict(why));
    }
    let (workspace, one) = named(&ask).await?;
    let (places, agent) = (ask.app.places.clone(), ask.text("agent").to_owned());
    let adopting = move || adopting::adopt(&places, &one, &workspace, &agent);
    let adopted = tokio::task::spawn_blocking(adopting).await;
    let adopted = adopted.map_err(|why| RpcError::internal(why.to_string()))?;
    let adopted = adopted.map_err(|why| RpcError::conflict(reason(&why)))?;
    Ok(json!({ "chat": adopted }))
}

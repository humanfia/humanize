//! `chat.*`: conversations.

use std::path::Path;
use std::sync::Arc;

use serde_json::{Value, json};

use super::hosts::none_held;
use super::{Ask, unfinished, workspace};
use crate::chat;
use crate::hosts::Hosted;
use crate::rpc::{RpcError, RpcResult};

methods! {
    "chat.start" => start,
    "chat.say" => say,
    "chat.commands" => commands,
    "chat.set" => set,
    "chat.move" => moves,
    "chat.stop" => stop,
    "chat.list" => unfinished,
    "chat.get" => unfinished,
    "chat.rename" => unfinished,
    "chat.agent" => unfinished,
    "chat.fork" => unfinished,
    "chat.archive" => unfinished,
    "chat.unarchive" => unfinished,
    "chat.backup" => unfinished,
    "chat.delete" => unfinished,
    "chat.harness.list" => unfinished,
    "chat.harness.get" => unfinished,
    "chat.harness.adopt" => unfinished,
}

/// Starts a chat on a host of its own, once all it is given has been checked here.
async fn start(ask: Ask) -> RpcResult {
    let workspace = workspace::named(&ask, false)?;
    let given = Some(ask.text("slot")).filter(|one| !one.is_empty());
    let given = given.unwrap_or("chat:");
    if !given.starts_with("chat:") {
        return Err(RpcError::bad_request(format!(
            "{given} is not a chat slot."
        )));
    }
    let slot = workspace::slot(Some(given), true)?;
    let checked = chat::checked(&ask.app.places, Path::new(&workspace), &ask.but(&[]))?;
    if checked.resume.is_some() {
        return Err(RpcError::unfinished("chat.start with resume"));
    }
    let hosted = ask.app.hosts.opened(&workspace, &slot).await?;
    let said = json!({
        "do": "start", "agent": checked.agent, "task": checked.task, "resume": null,
        "prefer": checked.prefer, "permission": checked.permission,
        "worktree": checked.worktree, "env": checked.env, "remember": ask.flag("remember"),
    });
    let started = chatted(&ask, &hosted, said).await?;
    let named = started["chat"].as_str().unwrap_or("");
    Ok(json!({"slot": hosted.slot, "chat": named}))
}

/// What the chat a host holds answers whoever this session is.
async fn chatted(ask: &Ask, hosted: &Hosted, mut said: Value) -> RpcResult {
    let (name, kind) = (ask.session.name(), ask.session.kind());
    said["by"] = match name {
        "" => json!(format!("somebody@{kind}")),
        name => json!(name),
    };
    hosted.chat(said).await
}

/// The host of the chat a call names, an Ai-chan conversation being one too.
fn held(ask: &Ask) -> Result<Arc<Hosted>, RpcError> {
    let workspace = workspace::named(ask, true)?;
    let slot = workspace::slot(ask.said("slot"), false)?;
    if !slot.starts_with("chat:") && !slot.starts_with("ai:") {
        let slot = if slot.is_empty() {
            "(the workspace)"
        } else {
            &slot
        };
        return Err(RpcError::bad_request(format!("{slot} is not a chat slot.")));
    }
    if let Some(held) = ask.app.hosts.get(&workspace, &slot) {
        return Ok(held);
    }
    if ask.app.hosts.gone(&workspace, &slot) {
        return Err(RpcError::conflict(chat::FOLDED));
    }
    Err(none_held(&workspace, &slot))
}

async fn say(ask: Ask) -> RpcResult {
    let said = json!({"do": "say", "text": ask.text("text")});
    chatted(&ask, &*held(&ask)?, said).await?;
    Ok(json!({}))
}

async fn commands(ask: Ask) -> RpcResult {
    chatted(&ask, &*held(&ask)?, json!({"do": "commands"})).await
}

async fn set(ask: Ask) -> RpcResult {
    let mut said = ask.but(&["workspace", "slot", "idem"]);
    said.retain(|_, one| !one.is_null());
    chat::set_refused(&said)?;
    said.insert("do".into(), json!("set"));
    chatted(&ask, &*held(&ask)?, Value::Object(said)).await?;
    Ok(json!({}))
}

async fn moves(ask: Ask) -> RpcResult {
    let env = chat::env_spec(ask.params.get("env")).map_err(RpcError::bad_request)?;
    chatted(&ask, &*held(&ask)?, json!({"do": "move", "env": env})).await
}

async fn stop(ask: Ask) -> RpcResult {
    chatted(&ask, &*held(&ask)?, json!({"do": "stop"})).await?;
    Ok(json!({}))
}

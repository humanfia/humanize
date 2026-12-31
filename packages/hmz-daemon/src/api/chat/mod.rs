//! `chat.*`: conversations.

mod harness;
mod kept;

use std::collections::HashMap;
use std::path::Path;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use futures_util::future::join_all;
use serde_json::{Value, json};

use super::hosts::none_held;
use super::{Ask, DaemonApp, Part, workspace};
use crate::chat;
use crate::hosts::Hosted;
use crate::rpc::{RpcError, RpcResult};
use crate::session::lock;
use crate::store::settings::read_settings_json;

/// How long a host a chat ends on is waited for to let go of it.
const ENDING: Duration = Duration::from_secs(20);

methods! {
    "chat.start" => start,
    "chat.say" => say,
    "chat.commands" => commands,
    "chat.set" => set,
    "chat.move" => moves,
    "chat.stop" => stop,
    "chat.list" => kept::list,
    "chat.get" => kept::get,
    "chat.rename" => kept::rename,
    "chat.agent" => agent,
    "chat.fork" => kept::fork,
    "chat.archive" => kept::archive,
    "chat.unarchive" => kept::unarchive,
    "chat.backup" => kept::backup,
    "chat.delete" => delete,
    "chat.harness.list" => harness::list,
    "chat.harness.get" => harness::get,
    "chat.harness.adopt" => harness::adopt,
}

/// The chats being carried on or given another agent, each by one caller at a time, so that two
/// who carry one on at once are answered the one host.
struct Carrying(Mutex<HashMap<String, Arc<tokio::sync::Mutex<()>>>>);

impl Part for Carrying {
    fn new(_: &DaemonApp) -> Self {
        Self(Mutex::default())
    }
}

impl Carrying {
    async fn alone(&self, chat: &str) -> tokio::sync::OwnedMutexGuard<()> {
        let one = {
            let mut held = lock(&self.0);
            held.retain(|_, one| Arc::strong_count(one) > 1);
            held.entry(chat.to_owned()).or_default().clone()
        };
        one.lock_owned().await
    }
}

/// How the host of each chat, and of each of Ai-chan's conversations, stands where it goes on.
async fn hosted(app: &DaemonApp) -> Vec<(Arc<Hosted>, Value)> {
    let held = app.hosts.listed().into_iter();
    let held = held.filter(|one| one.slot.starts_with("chat:") || one.slot.starts_with("ai:"));
    let held = held.map(|one| async move {
        let status = one.status().await;
        (one, status)
    });
    let mut held = join_all(held).await;
    held.retain(|(_, status)| {
        let named = status["chat"].as_str().is_some_and(|one| !one.is_empty());
        named && matches!(status["state"].as_str(), Some("running" | "stopping"))
    });
    held
}

/// The host a chat goes on, and how it stands.
async fn holding(app: &DaemonApp, chat: &str) -> Option<(Arc<Hosted>, Value)> {
    let held = hosted(app).await;
    let is = |one: &(Arc<Hosted>, Value)| one.0.slot.starts_with("chat:") && one.1["chat"] == chat;
    held.into_iter().find(is)
}

/// Waits a while for the host that held a chat to have ended.
async fn let_go(app: &DaemonApp, chat: &str) {
    let gone = async {
        while holding(app, chat).await.is_some() {
            tokio::time::sleep(Duration::from_millis(50)).await;
        }
    };
    let _ = tokio::time::timeout(ENDING, gone).await;
}

/// Starts a chat on a host of its own, or carries one on, once all it is given has been checked
/// here.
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
    let checked = chat::checked(&ask.app.places, Path::new(&workspace), &ask.but(&["ai"]))?;
    if ask.flag("remember") {
        // What cannot be remembered is said before anything is started.
        let settings = ask.app.places.settings_toml();
        workspace::aside(move || read_settings_json(&settings)).await??;
    }
    let resumed = checked.resume.as_ref().and_then(|one| one.file_name());
    let resumed = resumed.map(|one| one.to_string_lossy().into_owned());
    let Some(resumed) = resumed else {
        return started(&ask, &workspace, &slot, &checked, None).await;
    };
    // One of Ai-chan's is carried on at its own slot, and is none of a workspace's chats.
    if crate::aichan::kept(&ask.app).holds(&resumed) {
        let why = format!("{resumed} is not a chat of {workspace}.");
        return Err(RpcError::not_found(why));
    }
    let _alone = ask.app.part::<Carrying>().alone(&resumed).await;
    let Some((host, status)) = holding(&ask.app, &resumed).await else {
        return started(&ask, &workspace, &slot, &checked, Some(&resumed)).await;
    };
    let says = !checked.task.is_empty();
    // Said to the host standing by with it as its first turn there; one of another agent ends as
    // it was first, and the chat goes on in a new one.
    let first = json!({
        "agent": checked.agent, "prefer": checked.prefer, "permission": checked.permission,
    });
    if !checked.env.is_empty() && status["env"] != json!(checked.env) {
        // Before anything is said there, and never answered as though it were there.
        let mut order = json!({"do": "move", "env": checked.env});
        if says {
            order["first"] = first.clone();
        }
        chatted(&ask, &host, order).await?;
    }
    if says {
        let said = json!({"do": "say", "text": checked.task, "first": first});
        if chatted(&ask, &host, said).await?["ended"] == true {
            let_go(&ask.app, &resumed).await;
            return started(&ask, &workspace, &slot, &checked, Some(&resumed)).await;
        }
    }
    Ok(json!({"slot": host.slot, "chat": resumed}))
}

/// Starts a chat checked on a host of its own, and answers its slot and its name.
async fn started(
    ask: &Ask,
    workspace: &str,
    slot: &str,
    checked: &chat::Checked,
    resumed: Option<&str>,
) -> RpcResult {
    let hosted = ask.app.hosts.opened(workspace, slot).await?;
    let said = json!({
        "do": "start", "agent": checked.agent, "task": checked.task, "resume": resumed,
        "prefer": checked.prefer, "permission": checked.permission,
        "worktree": checked.worktree, "env": checked.env, "remember": ask.flag("remember"),
    });
    let started = chatted(ask, &hosted, said).await?;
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
    let kept_from = ask.app.hosts.kept_from(&workspace, &slot);
    Err(kept_from.unwrap_or_else(|| none_held(&workspace, &slot)))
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
    chat::set_refused(&said)?;
    said.insert("do".into(), json!("set"));
    chatted(&ask, &*held(&ask)?, Value::Object(said)).await?;
    Ok(json!({}))
}

async fn moves(ask: Ask) -> RpcResult {
    let env = chat::env_spec(&ask.app.places, ask.params.get("env"));
    let env = env.map_err(RpcError::bad_request)?;
    chatted(&ask, &*held(&ask)?, json!({"do": "move", "env": env})).await
}

async fn stop(ask: Ask) -> RpcResult {
    chatted(&ask, &*held(&ask)?, json!({"do": "stop"})).await?;
    Ok(json!({}))
}

/// Carries a chat on with another model or effort: asked of the host that holds it, which takes
/// it up ahead of its next turn, and else written in its record.
async fn agent(ask: Ask) -> RpcResult {
    let name = ask.text("chat").to_owned();
    let _alone = ask.app.part::<Carrying>().alone(&name).await;
    if let Some((host, _)) = holding(&ask.app, &name).await {
        let said = json!({"do": "agent", "agent": ask.text("agent")});
        chatted(&ask, &host, said).await?;
    }
    kept::agent(ask).await
}

/// Deletes a chat, ending first, as an empty message does, the host that holds it between turns.
async fn delete(ask: Ask) -> RpcResult {
    let name = ask.text("chat").to_owned();
    let _alone = ask.app.part::<Carrying>().alone(&name).await;
    if let Some((host, status)) = holding(&ask.app, &name).await
        && status["turn"] == "done"
        && chatted(&ask, &host, json!({"do": "say", "text": ""}))
            .await
            .is_ok()
    {
        let_go(&ask.app, &name).await;
    }
    kept::delete(ask).await
}

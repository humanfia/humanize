//! Chats: one person talking to one coding agent, in one conversation, with no flow around it.

mod lines;
mod talk;

use std::path::{Path, PathBuf};

use hmz_wire::harness::Preset;
use hmz_wire::pyjson::quoted;
use serde_json::{Map, Value, json};

pub use lines::{Kind, RESERVED, Resolved, resolve};
pub use talk::Chat;

use crate::epic::{find_chat, read_chat};
use crate::harness::known;
use crate::harness::spec::Spec;
use crate::places::Places;
use crate::rpc::RpcError;
use crate::store::settings::{read_settings_json, update_settings};

/// What a chat's assistant may touch unless it is said otherwise.
pub const PERMISSION: &str = "workspace-write";
/// The role it is written down as.
pub const ASSISTANT: &str = "assistant";

/// Why a chat whose host folded it away takes nothing more.
pub const FOLDED: &str = "this chat has folded away; carry it on with chat.start";

/// What a chat is to be started with, checked before anything is started for it.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Checked {
    pub agent: String,
    pub task: String,
    /// The directory of the chat carried on.
    pub resume: Option<PathBuf>,
    pub prefer: Option<String>,
    pub permission: Option<String>,
    pub worktree: bool,
    /// As `-e` spells one, or "".
    pub env: String,
}

/// Why a chat cannot be held to a permission, where it is no preset.
pub fn preset(said: &Value) -> Result<Preset, String> {
    let said = said.as_str().and_then(|one| one.parse().ok());
    said.ok_or_else(|| "permission is read-only, workspace-write or danger-full-access".to_owned())
}

fn prefers(said: &Map<String, Value>) -> Result<Option<String>, RpcError> {
    match said.get("prefer") {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(one)) if one == "native" || one == "flow" => Ok(Some(one.clone())),
        _ => Err(RpcError::bad_request("prefer is native or flow")),
    }
}

/// Refuses what `chat.set` cannot take.
pub fn set_refused(said: &Map<String, Value>) -> Result<(), RpcError> {
    let permission = said.get("permission").filter(|one| !one.is_null());
    if permission.is_none() && said.get("prefer").is_none_or(Value::is_null) {
        return Err(RpcError::bad_request("chat.set takes prefer or permission"));
    }
    prefers(said)?;
    permission.map_or(Ok(()), |one| {
        preset(one).map(drop).map_err(RpcError::bad_request)
    })
}

/// An environment a chat is put in, as `-e` spells one after `<role>=`.
pub fn env_spec(said: Option<&Value>) -> Result<String, String> {
    let said = said.and_then(Value::as_str).map_or("", str::trim);
    if said.is_empty() {
        return Err("env is <driver>[@<runtime>][/<directory>]".to_owned());
    }
    // Everything but a directory of this machine waits for the environment drivers.
    match said.strip_prefix("local/") {
        Some(_) => Ok(said.to_owned()),
        None => Err(format!("{said} is not implemented yet.")),
    }
}

/// Reads an agent of a chat, in the words `-a` refuses one with.
pub fn assistant(places: &Places, said: &str) -> Result<Spec, String> {
    let known = |name: &str| known(places, name);
    let within = |why: String| format!("-a {}: {why}", quoted(&format!("{ASSISTANT}={said}")));
    let said = said.trim();
    if !said.is_empty() && !said.contains(['/', '@', ':', ',']) && !known(said).map_err(within)? {
        return Err(within(format!("{} is no nous written down", quoted(said))));
    }
    Spec::read(said, &known).map_err(within)
}

/// Checks what `chat.start` is given: the same whoever asks, before a host is asked.
pub fn checked(
    places: &Places,
    workspace: &Path,
    said: &Map<String, Value>,
) -> Result<Checked, RpcError> {
    let text = |name: &str| said.get(name).and_then(Value::as_str).unwrap_or("");
    let bad = RpcError::bad_request;
    let env = match said.get("env") {
        None | Some(Value::Null) => String::new(),
        Some(Value::String(one)) if one.is_empty() => String::new(),
        env => env_spec(env).map_err(bad)?,
    };
    // One of Ai-chan's, or carried on, waits between turns for what is said.
    let waits = said.get("ai").is_some_and(|one| !one.is_null()) || !text("resume").is_empty();
    let task = said.get("task").and_then(Value::as_str);
    let Some(task) = task.filter(|one| !one.is_empty() || waits) else {
        return Err(bad("a chat starts with something said".into()));
    };
    let prefer = prefers(said)?;
    let mut permission = match said.get("permission").filter(|one| !one.is_null()) {
        None => None,
        Some(one) => Some(preset(one).map_err(bad)?.to_string()),
    };
    let mut agent = text("agent").to_owned();
    let mut resume = None;
    let worktree = said.get("worktree") == Some(&json!(true));
    if !text("resume").is_empty() {
        let name = text("resume");
        let Some(at) = find_chat(&places.chats_dir(), workspace, name) else {
            let why = format!("{name} is not a chat of {}.", workspace.display());
            return Err(RpcError::not_found(why));
        };
        if worktree {
            return Err(bad("a chat carried on works where it worked".into()));
        }
        let had = read_chat(&at).map_err(|why| {
            // Unknown now, rather than a chat that is not there.
            let why = format!("The record of chat {name} cannot be read: {why}.");
            RpcError::with_data(503, why, json!({"unreadable": true}))
        })?;
        if let Some(had) = had {
            if agent.is_empty() {
                agent = had.agents.first().map_or(String::new(), |one| one.spec());
            }
            if permission.is_none() && preset(&json!(had.permission)).is_ok() {
                permission = Some(had.permission);
            }
        }
        resume = Some(at);
    }
    if agent.is_empty() {
        return Err(bad("an agent for the chat is named".into()));
    }
    assistant(places, &agent).map_err(bad)?;
    Ok(Checked {
        agent,
        task: task.to_owned(),
        resume,
        prefer,
        permission,
        worktree,
        env,
    })
}

/// What `$<name>` in a chat means where it names both a native skill and a flow, as the settings
/// say it now.
pub fn preferred(places: &Places) -> String {
    let held = read_settings_json(&places.settings_toml()).unwrap_or(Value::Null);
    let flow = held["chat"]["prefer"] == json!("flow");
    if flow { "flow" } else { "native" }.to_owned()
}

/// Has a new chat of a workspace talk to an agent, from now on.
pub fn remember(places: &Places, workspace: &Path, agent: &str) -> Result<(), RpcError> {
    let known = |name: &str| known(places, name);
    let read = Spec::read(agent, &known).map_err(RpcError::bad_request)?;
    let agent = read.recorded(ASSISTANT, "").spec();
    update_settings(&places.settings_toml(), |held| {
        let mut at = held;
        for key in ["workspaces", &workspace.to_string_lossy(), "chat"] {
            let within = at.as_object_mut();
            let within = within.ok_or_else(|| RpcError::internal("settings hold no table"))?;
            let next = within.entry(key).or_insert_with(|| json!({}));
            if !next.is_object() {
                *next = json!({});
            }
            at = next;
        }
        at["agent"] = json!(agent);
        Ok(())
    })
}

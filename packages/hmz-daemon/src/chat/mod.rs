//! Chats: one person talking to one coding agent, in one conversation, with no flow around it.

pub mod adopting;
mod changing;
#[cfg(test)]
mod doubles;
pub mod figures;
#[cfg(test)]
mod golden;
mod holding;
mod keeping;
mod lines;
mod losing;
mod placing;
pub mod rows;
pub mod shelf;
mod shell;
mod shifting;
mod talk;
mod telling;
#[cfg(test)]
mod tests;
mod titling;
mod turns;

use std::path::{Path, PathBuf};

use crate::wire::harness::Preset;
use crate::wire::pyjson::quoted;
use serde_json::{Map, Value, json};

pub use lines::{Kind, RESERVED, Resolved, resolve};
pub use placing::{Place, env_spec};
pub use talk::Chat;

use crate::accounts::store::Store;
use crate::epic::{Agent, find_chat, historical, read_chat};
use crate::harness::known;
use crate::harness::spec::{AUTO, Spec};
use crate::nous::routes::starts;
use crate::places::Places;
use crate::plugins::{Kind as Package, find_plugin};
use crate::rpc::RpcError;
use crate::seam::Failure;
use crate::store::settings::{read_settings_json, update_settings};

use shelf::unreadable;

/// What a chat's assistant may touch unless it is said otherwise.
pub const PERMISSION: &str = "workspace-write";
/// The role it is written down as.
pub const ASSISTANT: &str = "assistant";

/// The harness whose agents are configured on their own side, and told nothing.
const UNTOLD: &str = "acp";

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

/// Refuses what `chat.set` cannot take, null among it: what is not to be set is not said.
pub fn set_refused(said: &Map<String, Value>) -> Result<(), RpcError> {
    let (prefer, permission) = (said.get("prefer"), said.get("permission"));
    if prefer.is_none() && permission.is_none() {
        return Err(RpcError::bad_request("chat.set takes prefer or permission"));
    }
    if prefers(said)?.is_none() && prefer.is_some() {
        return Err(RpcError::bad_request("prefer is native or flow"));
    }
    permission.map_or(Ok(()), |one| {
        preset(one).map(drop).map_err(RpcError::bad_request)
    })
}

/// An agent, as `-a` spells one after `<role>=`: a virtual nous read as the agent it starts at.
pub fn assistant(places: &Places, said: &str) -> Result<Spec, String> {
    named(places, said).map(|one| one.1)
}

/// An agent, and the virtual nous it was named by, or "" where it was spelled out: what a session
/// is opened at, the agent being only where the first turn of it goes.
fn named(places: &Places, said: &str) -> Result<(String, Spec), String> {
    let known = |name: &str| known(places, name);
    let whole = format!("{ASSISTANT}={}", said.trim_end());
    let within = |why: String| format!("-a {}: {why}", quoted(&whole));
    let said = said.trim();
    let bare = !said.is_empty() && !said.contains(['/', '@', ':', ',']);
    let (nous, mut read) = if bare && !known(said).map_err(within)? {
        starts(places, said).map_err(within)?
    } else {
        let read = Spec::read(said, &known).map_err(within)?;
        (String::new(), read)
    };
    read.harness = canonical(places, &read.harness);
    Ok((nous, read))
}

/// What an agent is told apart from another by, however it was spelled: the virtual nous it names,
/// which is another agent than the one it starts at, or the agent; as said where it is neither.
pub fn told_by(places: &Places, said: &str) -> String {
    match named(places, said) {
        Ok((nous, _)) if !nous.is_empty() => nous,
        Ok((_, read)) => read.recorded(ASSISTANT, "").spec(),
        Err(_) => said.to_owned(),
    }
}

/// As [`named`] reads one, refused where it names an account nobody saved.
fn assigned(places: &Places, said: &str) -> Result<Spec, String> {
    let read = assistant(places, said)?;
    let accounts = Store::new(places.clone());
    if accounts.find(&read.harness, &read.provider).is_none() {
        let (cli, account) = (&read.harness, quoted(&read.provider));
        return Err(format!(
            "the chat names no {cli} account called {account}; make it on the accounts page of \
             /settings"
        ));
    }
    Ok(read)
}

/// A harness by its driver's id, where an alias or its id names one, and as it was said elsewhere.
pub fn canonical(places: &Places, harness: &str) -> String {
    let found = find_plugin(places, Package::Harness, harness);
    found.map_or_else(|| harness.to_owned(), |one| one.manifest.id)
}

/// The model and the effort an agent runs at, the effort as a line names it.
fn runs(one: &Agent) -> (&str, &str) {
    let effort = one.effort.as_str();
    (&one.model, if effort.is_empty() { AUTO } else { effort })
}

/// Why a chat had with a harness that copies no conversation keeps its model and its effort.
pub fn uncopied(had: &str) -> Failure {
    let why = format!(
        "{had} cannot carry a conversation on with another model or effort; start a new chat for \
         another"
    );
    Failure::refused(409, why)
}

/// What a chat's assistant is written down as, carried on with another model or effort: by the
/// harness that had it, as the account it ran as. 409 for an agent the chat cannot go on with,
/// and 400 for one that is none. That its driver copies a conversation as its manifest says is
/// for whoever asks to see to.
pub fn carried_as(places: &Places, now: &Agent, said: &str) -> Result<Agent, Failure> {
    let kept = |why: String| Err(Failure::refused(409, why));
    let read = assigned(places, said).map_err(|why| Failure::refused(400, why))?;
    let wanted = read.recorded(ASSISTANT, &now.name);
    let had = &now.backend;
    if canonical(places, had) != wanted.backend {
        return kept(format!(
            "a chat keeps its harness, and this one is had with {had}; start a new chat to talk \
             to {}",
            wanted.backend
        ));
    }
    if wanted.provider != now.provider {
        let named = |one: &str| match one {
            "" => "this machine's own".to_owned(),
            one => one.to_owned(),
        };
        return kept(format!(
            "a chat keeps the account it runs as, {}; start a new chat to run as {}",
            named(&now.provider),
            named(&wanted.provider)
        ));
    }
    if runs(&wanted) == runs(now) {
        return Ok(wanted);
    }
    let found = find_plugin(places, Package::Harness, had);
    let forks = found.as_ref().is_some_and(|one| {
        let serves = one.manifest.words("agent-mixins").unwrap_or_default();
        serves.contains(&"fork") || serves.contains(&"fork-in-place")
    });
    if !forks {
        return Err(uncopied(had));
    }
    if found.is_some_and(|one| one.manifest.id == UNTOLD) {
        return kept(format!(
            "{had} is told no model and no effort, so this chat keeps its own; start a new chat \
             for another"
        ));
    }
    Ok(wanted)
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
        env => env_spec(places, env).map_err(bad)?,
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
        let had = read_chat(&at).map_err(|why| unreadable(name, &why))?;
        if let Some(had) = had {
            if historical(&at) {
                return Err(bad(migrated(name)));
            }
            if agent.is_empty() {
                agent = had.agents.last().map_or(String::new(), Agent::spec);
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
    assigned(places, &agent).map_err(bad)?;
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

/// Why a chat an earlier release left in its own storage cannot be gone on from.
fn migrated(name: &str) -> String {
    format!("{name} worked in an earlier directory left in place by hmz migrate")
}

/// Has a new chat of a workspace talk to an agent, from now on.
pub async fn remember(places: &Places, workspace: &Path, agent: &str) -> Result<(), RpcError> {
    // Never by a nous's name, which names nothing once that nous is renamed or cleared.
    let agent = assistant(places, agent).map_err(RpcError::bad_request)?;
    let agent = agent.recorded(ASSISTANT, "").spec();
    let workspace = workspace.to_string_lossy().into_owned();
    update_settings(&places.settings_toml(), move |held| {
        let mut at = held;
        for key in ["workspaces", &workspace, "chat"] {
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
    .await
}

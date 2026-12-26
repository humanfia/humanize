//! `settings.*`: what Humanize remembers, read and changed. Nothing signed in comes out: a backup
//! URL is shown with its credentials struck and a TURN server's credential as `true`, and either
//! sent back as it was shown is kept as it is written.

mod budget;
mod refs;
mod remembered;
mod taken;

use serde_json::{Map, Value, json};

use super::workspace::{self, aside};
use super::{Ask, DaemonApp};
use crate::rpc::{RpcError, RpcResult};
use crate::store::backups;
use crate::store::settings::{self, table, update_settings};

methods! {
    "settings.get" => get,
    "settings.set" => set,
    "settings.forget" => forget,
}

/// Every kind of notice there is.
const KINDS: [&str; 5] = ["done", "failed", "stopped", "asked", "listening"];
/// Which side of its theme the terminal interface draws, and the languages it speaks.
const APPEARANCES: [&str; 4] = ["auto", "light", "dark", "terminal"];
const LANGUAGES: [&str; 3] = ["en", "zh-Hans", "zh-Hant"];
/// Where the terminal interface's look is kept.
const LOOK: &str = "tui";

fn refused(why: impl Into<String>) -> RpcError {
    RpcError::bad_request(why)
}

async fn get(ask: Ask) -> RpcResult {
    let workspace = of(&ask, true)?;
    let flow = ask.said("flow").map(key).transpose()?;
    let app = ask.app.clone();
    aside(move || shown(&app, &workspace, flow.as_deref())).await
}

async fn set(ask: Ask) -> RpcResult {
    let workspace = of(&ask, false)?;
    let flow = taken::keyed(&ask.app.places, &ask.params)?;
    aside(move || {
        written(&ask, &workspace, flow.as_ref())?;
        let flow = flow.as_ref().map(|(flow, _)| flow.as_str());
        Ok(shown(&ask.app, &workspace, flow))
    })
    .await?
}

async fn forget(ask: Ask) -> RpcResult {
    let workspace = of(&ask, true)?;
    aside(move || {
        let forgot = update_settings(&ask.app.places.settings_toml(), |held| {
            let kept = held.get_mut("workspaces").and_then(Value::as_object_mut);
            Ok(kept.is_some_and(|kept| kept.shift_remove(&workspace).is_some()))
        })?;
        let mut said = shown(&ask.app, &workspace, None);
        said["forgot"] = json!(forgot);
        Ok(said)
    })
    .await?
}

/// The workspace a call is about, the home directory where it names none. `gone` where one no
/// longer there may be named.
fn of(ask: &Ask, gone: bool) -> Result<String, RpcError> {
    let said = ask.said("workspace");
    if said.is_none() && ask.params.get("flow").is_some() {
        return Err(refused("A flow is set up in a workspace: say which."));
    }
    let at = workspace::absolute(said.unwrap_or("~"))?;
    if !gone && !at.is_dir() {
        let why = format!("There is no directory {}.", at.display());
        return Err(RpcError::not_found(why));
    }
    Ok(workspace::resolved(&at))
}

/// The key a call names a flow by, kept exactly as it is said.
fn key(said: &str) -> Result<String, RpcError> {
    if said.trim().is_empty() {
        return Err(refused("flow names a flow."));
    }
    Ok(said.to_owned())
}

/// One change to what the settings hold.
type Change<'a> = &'a dyn Fn(&mut Map<String, Value>) -> Result<(), RpcError>;

/// Makes each change that was sent, all of it read before any of it is made.
fn written(
    ask: &Ask,
    workspace: &str,
    flow: Option<&(String, remembered::SetUp)>,
) -> Result<(), RpcError> {
    let sent = |name: &str| ask.params.get(name);
    if ask.params.values().any(is_too_big) {
        let why = format!("A number is at most {}.", i64::MAX);
        return Err(refused(why));
    }
    let at = ask.app.places.settings_toml();
    let held = settings::read_settings_json(&at)?;
    let chat = ask
        .said("chat")
        .map(|one| taken::chat(&ask.app.places, one));
    let chat = chat.transpose()?;
    if sent("prefer").is_some_and(|one| one != "native" && one != "flow") {
        return Err(refused("prefer is native or flow."));
    }
    if let Some(nous) = ask.said("ai_chan") {
        taken::nous(&ask.app.places, nous)?;
    }
    let (notifications, look) = (sent("notifications"), sent("look"));
    notifications
        .map(|one| taken::notifications(one, &held))
        .transpose()?;
    look.map(|one| taken::look(one, &held)).transpose()?;
    let listen = sent("listen").map(taken::listen).transpose()?;
    let servers = sent("ice_servers").map(|one| taken::ice(one, &ice_servers(&held)));
    let servers = servers.transpose()?;
    let backup = sent("backup")
        .map(|one| taken::backup(one, &held))
        .transpose()?;

    // One change apiece, as each part of the file is laid out by itself.
    let changes = |change: Change| {
        update_settings(&at, |held| change(held.as_object_mut().expect("a table")))
    };
    let sets = |name: &str, value: &Value| {
        changes(&|held| {
            held.insert(name.to_owned(), value.clone());
            Ok(())
        })
    };
    if let Some(backup) = &backup {
        sets("backup", backup)?;
    }
    if listen.is_some() || servers.is_some() || notifications.is_some() || look.is_some() {
        changes(&|held| {
            for (name, value) in [("listen", &listen), ("ice_servers", &servers)] {
                if let Some(value) = value {
                    held.insert(name.to_owned(), value.clone());
                }
            }
            // Merged into the file as it is now.
            let now = Value::Object(held.clone());
            if let Some(sent) = notifications {
                held.insert("notifications".into(), taken::notifications(sent, &now)?);
            }
            if let Some(sent) = look {
                held.insert(LOOK.into(), taken::look(sent, &now)?);
            }
            Ok(())
        })?;
    }
    if let Some(chat) = &chat {
        changes(&|held| {
            let mine = table(table(held, "workspaces"), workspace);
            table(mine, "chat").insert("agent".into(), json!(chat));
            Ok(())
        })?;
    }
    if let Some(prefer) = sent("prefer") {
        changes(&|held| {
            table(held, "chat").insert("prefer".into(), prefer.clone());
            Ok(())
        })?;
    }
    for (name, kept) in [
        ("details", "details"),
        ("harness_sessions", "harness_sessions"),
        ("ai_chan", "ai_chan"),
        ("reports", "enable_sentry"),
        ("every_epic", "every_epic"),
    ] {
        if let Some(value) = sent(name) {
            sets(kept, value)?;
        }
    }
    if let Some((flow, set_up)) = flow {
        changes(&|held| {
            set_up.remember(table(table(held, "workspaces"), workspace), flow);
            Ok(())
        })?;
    }
    Ok(())
}

/// Whether there is a whole number in a value that TOML has no room for.
fn is_too_big(said: &Value) -> bool {
    match said {
        Value::Number(one) => one.as_u64().is_some_and(|one| i64::try_from(one).is_err()),
        Value::Array(all) => all.iter().any(is_too_big),
        Value::Object(all) => all.values().any(is_too_big),
        _ => false,
    }
}

/// What a client is shown of the settings, and of one workspace's.
fn shown(app: &DaemonApp, workspace: &str, flow: Option<&str>) -> Value {
    let held = settings::read(&app.places.settings_toml());
    let here = &held["workspaces"][workspace];
    let on = |name: &str| held[name] == Value::Bool(true);
    let text = |one: &Value| one.as_str().unwrap_or("").to_owned();
    let known = |word: &str| crate::harness::known(&app.places, word).unwrap_or(true);
    let agent = here["chat"]["agent"].as_str();
    let (targets, defaults) = backups::of(&held);
    let targets: Vec<Value> = targets.iter().map(backups::Target::shown).collect();
    let mut flows: Vec<&String> = here["flows"]
        .as_object()
        .into_iter()
        .flat_map(Map::keys)
        .collect();
    flows.sort_unstable();
    let servers = ice_servers(&held).into_iter().map(|mut one| {
        if let Some(credential) = one.get_mut("credential") {
            *credential = json!(true);
        }
        one
    });
    let mut said = json!({
        "workspace": workspace,
        "flow": text(&here["flow"]),
        "chat": agent.and_then(|one| remembered::agent(one, &known)).unwrap_or_default(),
        "prefer": if held["chat"]["prefer"] == "flow" { "flow" } else { "native" },
        "ai_chan": text(&held["ai_chan"]),
        "details": on("details"),
        "harness_sessions": on("harness_sessions"),
        "every_epic": on("every_epic"),
        "reports": held["enable_sentry"].as_bool(),
        "notifications": preferences(&held),
        "look": looks(&held),
        "flows": flows,
        "backup": { "targets": targets, "defaults": defaults },
        "listen": listening(&held),
        "ice_servers": servers.collect::<Vec<_>>(),
    });
    if let Some(flow) = flow {
        said["remembered"] = remembered::shown(&here["flows"][flow], &known);
    }
    said
}

/// The listeners a reading of the settings names.
fn listening(held: &Value) -> Vec<&str> {
    let all = held["listen"].as_array().into_iter().flatten();
    all.filter_map(Value::as_str).collect()
}

/// The STUN and TURN servers a reading of the settings names, credentials and all.
fn ice_servers(held: &Value) -> Vec<Map<String, Value>> {
    let all = held["ice_servers"].as_array().into_iter().flatten();
    all.filter_map(|one| one.as_object().cloned()).collect()
}

/// Which notifications are wanted: every one, where the settings are silent.
fn preferences(held: &Value) -> Value {
    let wanted = &held["notifications"];
    let on = |one: &Value| *one != Value::Bool(false);
    let kinds = KINDS
        .iter()
        .map(|kind| ((*kind).to_owned(), json!(on(&wanted["kinds"][kind]))));
    json!({ "kinds": kinds.collect::<Map<_, _>>(), "system": on(&wanted["system"]) })
}

/// How the terminal interface looks, each as it is where nothing there is kept of it.
fn looks(held: &Value) -> Value {
    let look = |name: &str| held[LOOK][name].as_str().unwrap_or("");
    let appearance = Some(look("appearance")).filter(|one| APPEARANCES.contains(one));
    let language = Some(look("language")).filter(|one| LANGUAGES.contains(one));
    json!({
        "theme": look("theme"),
        "appearance": appearance.unwrap_or("auto"),
        "language": language.unwrap_or(""),
    })
}

#[cfg(test)]
mod tests;

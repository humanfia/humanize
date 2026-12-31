//! `aichan.*`: Ai-chan's conversations, each on a host of an `ai:` slot of the workspace of its
//! scope, and kept until it is forgotten, whether or not that host is up.

use std::sync::Arc;

use serde_json::{Value, json};

use super::{Ask, DaemonApp, workspace};
use crate::aichan::{self, Entry, Links, PRESETS, ROLE, SCOPES, preview, store, turning};
use crate::chat::assistant;
use crate::chat::rows::cut;
use crate::chat::shelf::{Shelf, ran_in};
use crate::epic::first_line;
use crate::hosts::Hosted;
use crate::lifecycle::logs;
use crate::places::make_private_dir;
use crate::rpc::{RpcError, RpcResult};
use crate::session::lock;
use crate::store::settings::{read_settings_json, update_settings};
use crate::trace::runs::Runs;

/// How long a title taken from the task is, at most, and one given.
const TITLE: usize = 80;
const RENAMED: usize = 240;

methods! {
    "aichan.create" => create,
    "aichan.list" => list,
    "aichan.rename" => rename,
    "aichan.forget" => forget,
}

fn bad(why: impl Into<String>) -> RpcError {
    RpcError::bad_request(why)
}

/// The nous a conversation is made with: the one given, or the one last used.
fn nous(ask: &Ask) -> Result<String, RpcError> {
    let places = &ask.app.places;
    // It is written there for the next one, so a file that cannot be read makes none.
    let held = read_settings_json(&places.settings_toml())?;
    let nous = match ask.text("nous") {
        "" => held[ROLE].as_str().unwrap_or(""),
        nous => nous,
    };
    if nous.is_empty() {
        return Err(bad("Name Ai-chan's nous: the ai_chan setting names none."));
    }
    let wrong = |_| bad(format!("{nous} is not a nous or an agent spec."));
    assistant(places, nous).map_err(wrong)?;
    Ok(nous.to_owned())
}

/// The scope a creation names, and the workspace and the epic it is of, or "".
fn scoped(ask: &Ask) -> Result<(&str, &str, &str), RpcError> {
    let (scope, of, epic) = (ask.text("scope"), ask.text("workspace"), ask.text("epic"));
    let why = match scope {
        scope if !SCOPES.contains(&scope) => {
            "An Ai-chan's scope is daemon, workspace or epic.".to_owned()
        }
        "daemon" if !of.is_empty() || !epic.is_empty() => {
            "A daemon scope names no workspace and no epic.".to_owned()
        }
        "workspace" | "epic" if of.is_empty() => format!("A {scope} scope names its workspace."),
        "workspace" if !epic.is_empty() => "A workspace scope names no epic.".to_owned(),
        "epic" if epic.is_empty() => "An epic scope names its epic.".to_owned(),
        _ => return Ok((scope, of, epic)),
    };
    Err(bad(why))
}

async fn create(ask: Ask) -> RpcResult {
    let (scope, _, epic) = scoped(&ask)?;
    let preset = ask.said("preset").unwrap_or(PRESETS[0]);
    if !PRESETS.contains(&preset) {
        return Err(bad(
            "An Ai-chan's preset is read-only or danger-full-access.",
        ));
    }
    let nous = nous(&ask)?;
    let task = ask.text("task");
    let first = first_line(task);
    if first.is_empty() {
        return Err(bad("Tell Ai-chan something to start with."));
    }
    let kept = aichan::kept(&ask.app);
    let unwritten = |why: anyhow::Error| {
        RpcError::internal(format!("The conversation cannot be written down: {why:#}."))
    };
    let of = if scope == "daemon" {
        make_private_dir(&kept.at).map_err(unwritten)?;
        workspace::resolved(&kept.at)
    } else {
        workspace::named(&ask, false)?
    };
    if !epic.is_empty() && ran_in(&ask.app.part::<Shelf>(), epic) != of {
        let why = format!("There is no epic {epic} in {of}.");
        return Err(RpcError::not_found(why));
    }
    let new = uuid::Uuid::new_v4().simple().to_string();
    let slot = format!("ai:{}", &new[..12]);
    let said = json!({
        "title": cut(first, TITLE), "scope": scope, "workspace": of, "epic": epic,
        "nous": nous, "preset": preset, "slot": slot, "latest": preview(task),
    });
    let said = said.as_object().cloned().unwrap_or_default();
    let made = store::ident(&kept.made(said).map_err(unwritten)?);
    let links = ask.app.part::<Links>();
    lock(&links.tasks).insert(slot.clone(), task.to_owned());
    if let Err(why) = ask.app.hosts.opened(&of, &slot).await {
        lock(&links.tasks).remove(&slot);
        kept.forgot(&slot, "").map_err(unwritten)?;
        return Err(why);
    }
    // Her host took the start: its nous is the one the next conversation is offered.
    let (at, nous) = (ask.app.places.settings_toml(), json!(nous));
    let noted = update_settings(&at, move |held| {
        held[ROLE] = nous;
        Ok(())
    });
    if let Err(why) = noted.await {
        logs(format_args!(
            "Ai-chan's nous cannot be kept for the next conversation: {why}"
        ));
    }
    Ok(json!({"id": made, "workspace": of, "slot": slot}))
}

fn hosted(app: &DaemonApp, one: &Entry) -> Option<Arc<Hosted>> {
    let of = |name: &str| store::text(one, name);
    app.hosts.get(of("workspace"), of("slot"))
}

/// Gives a conversation that an earlier hmz kept without either its `latest` and its `updated`:
/// what its chat last said is read out of its record, once, and written down.
async fn dated(app: &Arc<DaemonApp>, one: &mut Entry) {
    if one.contains_key("latest") {
        return;
    }
    let read = recorded(app, store::text(one, "record")).await;
    let known = read.is_some();
    let mut said = Entry::new();
    said.insert("latest".into(), json!(read.unwrap_or_default()));
    let created = one.get("created").cloned().unwrap_or(Value::Null);
    said.insert("updated".into(), created);
    one.extend(said.clone());
    if !known {
        return;
    }
    if let Err(why) = aichan::kept(app).changed(store::text(one, "slot"), said) {
        logs(format_args!(
            "what was last said to Ai-chan cannot be kept: {why}"
        ));
    }
}

/// The last thing a chat's assistant said, read out of its record, or its task: "" for a
/// conversation written in none, and None where the record cannot be read this time.
async fn recorded(app: &Arc<DaemonApp>, record: &str) -> Option<String> {
    if record.is_empty() {
        return Some(String::new());
    }
    let story = app.part::<Shelf>().named(record).ok()?;
    let (sessions, whole) = app.part::<Runs>().transcribed(&story).await.ok()?;
    if !whole {
        return None;
    }
    let actions = |one: &Value| one["actions"].as_array().cloned().unwrap_or_default();
    let all = sessions.as_array().into_iter().flatten().flat_map(actions);
    let last = all
        .filter(|one| one["category"] == "message")
        .map(|one| {
            let text = one["args"]["text"].as_str().unwrap_or("").to_owned();
            (one["start"].as_f64().unwrap_or(0.0), text)
        })
        .max_by(|one, other| one.0.total_cmp(&other.0).then_with(|| one.1.cmp(&other.1)));
    Some(preview(
        &last.map_or_else(|| story.task.clone(), |one| one.1),
    ))
}

/// Every conversation, or why they cannot be read.
fn all(ask: &Ask) -> Result<Vec<Entry>, RpcError> {
    let all = aichan::kept(&ask.app).all();
    all.map_err(|why| RpcError::internal(format!("{why:#}.")))
}

async fn list(ask: Ask) -> RpcResult {
    let mut listed = Vec::new();
    for mut one in all(&ask)?.into_iter().rev() {
        let state = match hosted(&ask.app, &one) {
            None => "folded",
            Some(host) if turning(&host.status().await) => "running",
            Some(_) => "waiting",
        };
        dated(&ask.app, &mut one).await;
        let keys = [
            "id",
            "title",
            "scope",
            "workspace",
            "epic",
            "nous",
            "preset",
            "slot",
            "created",
            "latest",
            "updated",
        ];
        let mut said: Entry = keys
            .iter()
            .map(|key| {
                (
                    (*key).to_owned(),
                    one.get(*key).cloned().unwrap_or(Value::Null),
                )
            })
            .collect();
        said.insert("state".into(), json!(state));
        listed.push(Value::Object(said));
    }
    Ok(json!({ "conversations": listed }))
}

/// The conversation a call names by its `id`.
fn held(ask: &Ask) -> Result<Entry, RpcError> {
    let of = ask.params["id"].as_i64().unwrap_or(0);
    let found = all(ask)?
        .into_iter()
        .find(|one| i64::try_from(store::ident(one)) == Ok(of));
    found.ok_or_else(|| RpcError::not_found(format!("There is no Ai-chan #{of}.")))
}

async fn rename(ask: Ask) -> RpcResult {
    let one = held(&ask)?;
    let title = ask.text("title").split_whitespace().collect::<Vec<_>>();
    let title = cut(&title.join(" "), RENAMED);
    if title.is_empty() {
        return Err(bad("A conversation's title says something."));
    }
    let mut said = Entry::new();
    said.insert("title".into(), json!(title));
    let kept = aichan::kept(&ask.app);
    // It waits for whatever else is written of any conversation, one being forgotten among them.
    let changed = workspace::aside(move || kept.changed(store::text(&one, "slot"), said)).await?;
    changed.map_err(|why| RpcError::internal(format!("It cannot be renamed: {why:#}.")))?;
    Ok(json!({}))
}

async fn forget(ask: Ask) -> RpcResult {
    let one = held(&ask)?;
    let host = hosted(&ask.app, &one);
    // Forgotten before its host is closed: a frontend that attaches again as it goes finds no
    // conversation to start it again for. Its chat as its host names it, where that is not
    // written down yet, so that it stays off every list of chats.
    let record = match &host {
        Some(host) => {
            let status = host.status().await;
            status["chat"].as_str().unwrap_or("").to_owned()
        }
        None => String::new(),
    };
    let unforgotten = |why| RpcError::internal(format!("It cannot be forgotten: {why}."));
    // Forgotten, nothing would close a host that the next daemon was left.
    if host.as_ref().is_some_and(|one| !ask.app.hosts.closes(one)) {
        return Err(unforgotten("the daemon is going".to_owned()));
    }
    let of = |name| store::text(&one, name);
    let kept_from = || ask.app.hosts.kept_from(of("workspace"), of("slot"));
    if let Some(why) = host.is_none().then(kept_from).flatten() {
        let why = format!("It cannot be forgotten: {}", why.message);
        return Err(RpcError::internal(why));
    }
    let (kept, slot) = (aichan::kept(&ask.app), store::text(&one, "slot").to_owned());
    // With the directory it worked in, which may hold much.
    let forgot = workspace::aside(move || kept.forgot(&slot, &record)).await;
    let forgot = forgot.and_then(|done| done.map_err(|why| unforgotten(format!("{why:#}"))));
    match (forgot, host) {
        (Ok(()), Some(host)) => host.stop(),
        // Its runner may have dialled since it was looked for, and been taken up for what was
        // still kept. One that dials from now on is closed as it does.
        (Ok(()), None) => {
            if let Some(host) = hosted(&ask.app, &one) {
                ask.app.part::<Links>().ends(&host).await;
            }
        }
        (Err(why), host) => {
            if let Some(host) = host {
                host.stays();
            }
            return Err(why);
        }
    }
    Ok(json!({}))
}

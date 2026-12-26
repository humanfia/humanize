//! `workspaces.*`: every workspace of this machine, and what was had in each.

use std::collections::{BTreeSet, HashMap, HashSet};
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};

use serde_json::{Map, Value, json};

use super::{Ask, workspace};
use crate::epic::CHATTED;
use crate::places::Places;
use crate::rpc::{RpcError, RpcResult};
use crate::store::settings::{self, table, update_settings};

methods! {
    "workspaces.list" => list,
    "workspaces.add" => add,
    "workspaces.forget" => forget,
}

/// The record of an epic, in its own directory.
const JOURNAL: &str = "epic.jsonl";

async fn list(ask: Ask) -> RpcResult {
    listed(&ask).await
}

async fn add(ask: Ask) -> RpcResult {
    let at = workspace::named(&ask, false)?;
    let kept = json!(at);
    changed(&ask, move |held| {
        table(table(held, "workspaces"), &at);
    })
    .await?;
    let mut said = listed(&ask).await?;
    said["kept"] = kept;
    Ok(said)
}

async fn forget(ask: Ask) -> RpcResult {
    let at = workspace::named(&ask, true)?;
    changed(&ask, move |held| {
        if let Some(Value::Object(kept)) = held.get_mut("workspaces") {
            kept.shift_remove(&at);
        }
    })
    .await?;
    listed(&ask).await
}

/// Makes one change to the settings.
async fn changed(
    ask: &Ask,
    change: impl FnOnce(&mut Map<String, Value>) + Send + 'static,
) -> Result<(), RpcError> {
    let at = ask.app.places.settings_toml();
    let does = move || {
        update_settings(&at, |held| {
            change(held.as_object_mut().expect("a table"));
            Ok(())
        })
    };
    workspace::aside(does).await?
}

/// A workspace's path as one is compared with another: whole, every link followed.
fn whole(said: &str) -> Result<String, RpcError> {
    let at = workspace::expanded(said)
        .ok_or_else(|| RpcError::bad_request("Could not determine home directory."))?;
    Ok(workspace::resolved(&at))
}

/// One epic or chat, as far as a workspace is told of it.
struct Ran {
    workspace: String,
    began: String,
    chat: bool,
}

/// Each workspace once: the client's own first, then those something goes in, then those
/// something was had in, the newest first, then those only written down.
async fn listed(ask: &Ask) -> RpcResult {
    let (app, here) = (&ask.app, ask.text("here"));
    let here = if here.is_empty() {
        String::new()
    } else {
        whole(here)?
    };
    let (mut running, mut hers) = (BTreeSet::new(), HashSet::new());
    for hosted in app.hosts.listed() {
        let status = hosted.status().await;
        if hosted.slot.starts_with("ai:") {
            let names = ["chat", "epic"]
                .iter()
                .filter_map(|one| status[one].as_str());
            hers.extend(names.map(ToOwned::to_owned));
        } else if matches!(status["state"].as_str(), Some("running" | "stopping")) {
            running.insert(hosted.workspace.clone());
        }
    }
    let app = app.clone();
    workspace::aside(move || offered(&app.places, &here, &running, hers)).await
}

fn offered(
    places: &Places,
    here: &str,
    running: &BTreeSet<String>,
    mut hers: HashSet<String>,
) -> Value {
    hers.extend(of_hers(places));
    let mut had = ran(&places.epics_dir(), JOURNAL, &hers);
    had.extend(ran(&places.chats_dir(), CHATTED, &hers));
    had.sort_by(|one, other| other.began.cmp(&one.began));
    let held = settings::read(&places.settings_toml());
    let written = held.get("workspaces").and_then(Value::as_object);
    let mut mine: HashMap<&str, Vec<&Ran>> = HashMap::new();
    let mut order: Vec<&str> = Vec::new();
    order.extend(Some(here).filter(|one| !one.is_empty()));
    order.extend(running.iter().map(String::as_str));
    for one in &had {
        mine.entry(&one.workspace).or_default().push(one);
        order.push(&one.workspace);
    }
    order.extend(written.into_iter().flat_map(Map::keys).map(String::as_str));
    let mut seen = HashSet::new();
    order.retain(|one| seen.insert(*one) && !workspace::folderless(places, Path::new(one)));
    let entry = |at: &str| {
        let mine = mine.get(at).map_or(&[][..], Vec::as_slice);
        let chats = mine.iter().filter(|one| one.chat).count();
        let name = Path::new(at).file_name().map(|name| name.to_string_lossy());
        json!({
            "path": at,
            "name": name.as_deref().unwrap_or(at),
            "epics": mine.len() - chats,
            "chats": chats,
            "last": mine.first().map_or("", |one| &one.began),
            "running": running.contains(at),
            "here": at == here,
            "there": Path::new(at).is_dir(),
        })
    };
    let all: Vec<Value> = order.into_iter().map(entry).collect();
    json!({ "here": here, "workspaces": all })
}

/// The epics of Ai-chan's conversations, kept or forgotten: no workspace's.
fn of_hers(places: &Places) -> Vec<String> {
    let machines = std::fs::read_dir(places.ai_dir())
        .into_iter()
        .flatten()
        .flatten();
    let mut said = Vec::new();
    for machine in machines {
        let read = |name: &str| -> Vec<Value> {
            let text = std::fs::read_to_string(machine.path().join(name)).unwrap_or_default();
            serde_yaml_ng::from_str(&text).unwrap_or_default()
        };
        let kept = read("conversations.yaml").into_iter();
        let kept = kept.map(|one| one["record"].clone());
        let all = kept.chain(read("forgotten.yaml"));
        said.extend(all.filter_map(|one| one.as_str().map(ToOwned::to_owned)));
    }
    said
}

/// Every epic or chat a directory keeps, the last named first, but for Ai-chan's. One that
/// cannot be read is passed over.
fn ran(kept: &Path, record: &str, hers: &HashSet<String>) -> Vec<Ran> {
    let within = |at: PathBuf| std::fs::read_dir(at).into_iter().flatten().flatten();
    let mut all: Vec<_> = within(kept.to_owned())
        .flat_map(|one| within(one.path()))
        .collect();
    all.retain(|one| !hers.contains(&*one.file_name().to_string_lossy()));
    all.sort_by_key(|one| std::cmp::Reverse(one.file_name()));
    let read = |one: std::fs::DirEntry| {
        let began = began(&one.path().join(record))?;
        if began.get("ai") == Some(&Value::Bool(true)) {
            return None;
        }
        let text = |name: &str| began.get(name).and_then(Value::as_str).unwrap_or("");
        let at = text("workspace");
        Some(Ran {
            workspace: if at.is_empty() {
                String::new()
            } else {
                whole(at).ok()?
            },
            began: text("at").to_owned(),
            chat: record == CHATTED,
        })
    };
    all.into_iter().filter_map(read).collect()
}

/// The line of a record that says it began: its first, but for lines that are none.
fn began(record: &Path) -> Option<Map<String, Value>> {
    let file = std::fs::File::open(record).ok()?;
    let mut lines = BufReader::new(file).split(b'\n').map_while(Result::ok);
    lines.find_map(|line| {
        let said: Map<String, Value> = serde_json::from_slice(&line).ok()?;
        (said.get("event") == Some(&json!("began"))).then_some(said)
    })
}

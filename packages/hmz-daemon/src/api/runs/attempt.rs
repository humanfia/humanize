//! Where one start of an epic is: under way, made, or found nowhere.

use std::collections::BTreeSet;
use std::fs::File;
use std::io::ErrorKind;
use std::path::{Path, PathBuf};
use std::sync::LazyLock;

use regex::Regex;
use serde_json::{Value, json};

use super::asked_of;
use crate::api::files::aside;
use crate::api::workspace::resolved;
use crate::api::{Ask, DaemonApp};
use crate::epic::{Event, attempted, picking, strerror, text};
use crate::hosts::recorded;
use crate::places::Places;
use crate::rpc::{RpcError, RpcResult};
use crate::store::epics::{locks, name_of};

static NAMED: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^(?:([0-9a-f]{12})_)?[A-Za-z0-9_-]+$").expect("a pattern"));

fn answer(state: &str, epic: &str, why: &str) -> Value {
    json!({"state": state, "epic": epic, "why": why})
}

/// Answers for one start of a workspace: under way first and then made, so that one going from
/// the one to the other between two looks is found.
pub async fn attempt(ask: Ask) -> RpcResult {
    let attempt = ask.text("attempt").to_owned();
    let named = NAMED
        .captures(&attempt)
        .filter(|_| (8..=128).contains(&attempt.len()));
    let Some(named) = named else {
        let why = "attempt is 8 to 128 letters, digits, '-' or '_'.";
        return Err(RpcError::bad_request(why));
    };
    let workspace = asked_of(&ask)?;
    let workspace = workspace
        .ok_or_else(|| RpcError::invalid_params("runs.attempt takes workspace as a string."))?;
    let own = ask.app.places.daemon_id();
    let own = own.map_err(|why| RpcError::internal(format!("{why}.")))?;
    // Made for another daemon: what that one holds, this one cannot see.
    let other = named
        .get(1)
        .map(|one| one.as_str())
        .filter(|one| *one != own);
    let mut unseen = Vec::new();
    if other.is_none() {
        if ask.app.hosts.attempted(&workspace, &attempt)
            || starts(&ask.app, &workspace, &attempt, &mut unseen).await?
        {
            return Ok(answer("pending", "", ""));
        }
    } else if let Some(other) = other {
        unseen.push(format!("{attempt} names another daemon ({other})"));
    }
    let (told, elsewhere) = (ask.session.reach.is_none(), other.is_some());
    let places = ask.app.places.clone();
    let said = aside(move || Ok(made(&places, &workspace, &attempt, unseen, elsewhere))).await?;
    if !told && said["why"] != "" {
        // What could not be looked at is of no workspace that can be read off it.
        let why = "something kept for the workspace could not be looked at";
        return Ok(answer("unknown", "", why));
    }
    Ok(said)
}

/// Where a start is among the epics of its workspace, `unseen` being what could not be looked at
/// before them.
fn made(
    places: &Places,
    workspace: &str,
    attempt: &str,
    mut unseen: Vec<String>,
    elsewhere: bool,
) -> Value {
    let (made, unread) = attempted(places, attempt, Path::new(workspace));
    match &made[..] {
        [(epic, began)] if put(places, epic, began, attempt, workspace) => {
            return answer("present", &name_of(epic), "");
        }
        _ if elsewhere => {}
        [] => {}
        [(epic, _)] => unseen.push(format!("{} is not in place for good yet", name_of(epic))),
        several => {
            let names: Vec<String> = several.iter().map(|one| name_of(&one.0)).collect();
            let names = names.join(", ");
            unseen.push(format!("more than one epic says it: {names}"));
        }
    }
    if !elsewhere {
        unseen.extend(unread);
    }
    if unseen.is_empty() {
        return answer("absent", "", "");
    }
    answer("unknown", "", &unseen.join("; "))
}

/// Whether an epic is in place for good. One that picks another up is so once it has claimed
/// that, and is taken out of place where it cannot: read again once nothing is picking one up.
fn put(places: &Places, epic: &Path, began: &Event, attempt: &str, workspace: &str) -> bool {
    if text(began.get("picked_up")).is_empty() {
        return true;
    }
    let Some(Ok(_still)) = epic.parent().map(picking) else {
        return false;
    };
    let (made, _) = attempted(places, attempt, Path::new(workspace));
    made.iter().any(|one| one.0 == epic)
}

/// Whether a host of the workspace took the start and has not made its epic yet. Each host that
/// does not say is put among the `unseen`.
async fn starts(
    app: &DaemonApp,
    workspace: &str,
    attempt: &str,
    unseen: &mut Vec<String>,
) -> Result<bool, RpcError> {
    let (places, of) = (app.places.clone(), workspace.to_owned());
    let (mut slots, unread) = aside(move || Ok(runners(&places, &of))).await?;
    unseen.extend(unread);
    let held = app.hosts.listed();
    let here = held.iter().filter(|one| one.workspace == workspace);
    slots.extend(here.map(|one| one.slot.clone()));
    let asked = slots.iter().map(|slot| async move {
        let status = match app.hosts.get(workspace, slot) {
            Some(hosted) => hosted.status().await,
            None => Value::Null,
        };
        (slot, status)
    });
    let mut found = false;
    for (slot, status) in futures_util::future::join_all(asked).await {
        // Null where the host is not held, and where it is and says nothing in time.
        if status["state"].is_null() {
            unseen.push(format!("the host of {} does not answer", called(slot)));
        }
        let starting = status["starting"].as_array().into_iter().flatten();
        found |= starting.into_iter().any(|one| one == attempt);
    }
    Ok(found)
}

fn called(slot: &str) -> &str {
    if slot.is_empty() {
        "the workspace"
    } else {
        slot
    }
}

/// The slot of every runner of a workspace, off the records of those that run; and what could
/// not be looked at.
fn runners(places: &Places, workspace: &str) -> (BTreeSet<String>, Vec<String>) {
    let (mut slots, mut unseen) = (BTreeSet::new(), Vec::new());
    let listed: std::io::Result<Vec<_>> =
        std::fs::read_dir(places.machine.join("hosts")).and_then(Iterator::collect);
    let mut kept: Vec<PathBuf> = match listed {
        Ok(listed) => listed.iter().map(std::fs::DirEntry::path).collect(),
        // None was ever started.
        Err(why) if why.kind() == ErrorKind::NotFound => Vec::new(),
        Err(why) => {
            let why = strerror(&why);
            unseen.push(format!("the hosts' records cannot be listed ({why})"));
            Vec::new()
        }
    };
    kept.retain(|one| name_of(one).ends_with(".json.lock"));
    kept.sort();
    for lock in kept {
        if !may_run(&lock) {
            continue;
        }
        let record = lock.with_extension("");
        let said = recorded(&record);
        let (Some(theirs), Some(slot)) = (said["workspace"].as_str(), said["slot"].as_str()) else {
            unseen.push(unsaid(&record));
            continue;
        };
        if places.host_record(theirs, slot) != record {
            unseen.push(unsaid(&record));
        } else if theirs == workspace {
            if stores_here(places, &said) {
                slots.insert(slot.to_owned());
            } else {
                // Its epics are written where this daemon reads none.
                let slot = called(slot);
                unseen.push(format!("the host of {slot} keeps its epics elsewhere"));
            }
        }
    }
    (slots, unseen)
}

/// Whether whoever locks a runner's record may still run: not where the lock can be had.
fn may_run(lock: &Path) -> bool {
    match File::open(lock) {
        Ok(held) => locks(&held, libc::LOCK_SH | libc::LOCK_NB).is_err(),
        Err(why) => why.kind() != ErrorKind::NotFound,
    }
}

fn unsaid(record: &Path) -> String {
    let name = name_of(record);
    format!("the runner of {name} says nothing readable of itself")
}

/// Whether a runner writes its epics where this daemon keeps its own.
fn stores_here(places: &Places, said: &Value) -> bool {
    let data = said["data"].as_str().map(Path::new);
    data.is_some_and(|data| data.is_absolute() && resolved(data) == resolved(&places.data))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::epic::JOURNAL;
    use crate::store::epics::{Kind, under};

    fn begins(places: &Places, name: &str, said: Value) -> PathBuf {
        let at = under(places, Kind::Epic, "/w").join(name);
        std::fs::create_dir_all(&at).unwrap();
        let mut began = json!({"event": "began", "workspace": "/w", "attempt": "attempt-1"});
        began
            .as_object_mut()
            .unwrap()
            .extend(said.as_object().unwrap().clone());
        std::fs::write(at.join(JOURNAL), format!("{began}\n")).unwrap();
        at
    }

    /// openrpc.json, `runs.attempt`: a start is where exactly one epic says it, and is not said to
    /// be nowhere while something could not be looked at.
    #[test]
    fn a_start_is_looked_for_among_the_epics() {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        let asked = |unseen: &[&str], elsewhere| {
            let unseen = unseen.iter().map(|&one| one.into()).collect();
            made(&places, "/w", "attempt-1", unseen, elsewhere)
        };
        assert_eq!(asked(&[], false), answer("absent", "", ""));
        assert_eq!(asked(&["a", "b"], false), answer("unknown", "", "a; b"));
        let one = begins(&places, "1", json!({}));
        assert_eq!(asked(&["a"], true), answer("present", "1", ""));
        begins(&places, "2", json!({}));
        let why = "more than one epic says it: 1, 2";
        assert_eq!(asked(&[], false), answer("unknown", "", why));
        assert_eq!(asked(&["other"], true), answer("unknown", "", "other"));
        std::fs::remove_dir_all(one).unwrap();
        let two = begins(&places, "2", json!({"picked_up": "0"}));
        assert_eq!(asked(&[], false), answer("present", "2", ""));
        std::fs::write(two.join(JOURNAL), "no\n").unwrap();
        assert_eq!(asked(&[], false)["state"], "unknown");
    }

    /// openrpc.json, `runs.attempt`: a runner is one to ask while it may run, by what its record
    /// says.
    #[test]
    fn runners_are_told_by_their_locks() {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        assert_eq!(runners(&places, "/w"), (BTreeSet::new(), Vec::new()));
        let runs = |slot: &str, said: Value| {
            let record = places.host_record("/w", slot);
            std::fs::create_dir_all(record.parent().unwrap()).unwrap();
            std::fs::write(&record, said.to_string()).unwrap();
            let held = File::create(record.with_extension("json.lock")).unwrap();
            locks(&held, libc::LOCK_EX).unwrap();
            held
        };
        let data = places.data.to_str().unwrap();
        let of = |slot: &str, data: &str| json!({"workspace": "/w", "slot": slot, "data": data});
        let own = runs("", of("", data));
        let _chat = runs("chat:1", of("chat:1", data));
        assert_eq!(runners(&places, "/w").0.len(), 2);
        assert_eq!(runners(&places, "/other").0.len(), 0);
        // Let go of for a program another test is starting too, which has it until it runs.
        locks(&own, libc::LOCK_UN).unwrap();
        let (slots, unseen) = runners(&places, "/w");
        assert_eq!((slots.len(), unseen.len()), (1, 0));
        let _odd = runs("chat:2", json!({"slot": 1}));
        let _far = runs("chat:3", of("chat:3", "/elsewhere"));
        let (slots, unseen) = runners(&places, "/w");
        assert_eq!((slots.len(), unseen.len()), (1, 2), "{unseen:?}");
        // One that says this very store by a link to it is of it.
        let linked = root.path().join("linked");
        std::fs::create_dir_all(&places.data).unwrap();
        std::os::unix::fs::symlink(&places.data, &linked).unwrap();
        let _linked = runs("chat:4", of("chat:4", linked.to_str().unwrap()));
        assert_eq!(runners(&places, "/w").0.len(), 2);
    }
}

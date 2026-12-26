//! How epics follow one another: a run picked up goes on in an epic of its own, beside the one it
//! picks up and naming it, so that the epics of one run are a line.

use std::collections::{HashMap, HashSet};
use std::io::{self, ErrorKind};
use std::path::{Path, PathBuf};

use serde_json::Value;

use super::live::{Liveness, liveness};
use super::record::{JOURNAL, Line, beside, first, name, named, why};
use super::taking::{Bars, saved};

/// What claims an epic for the one that picked it up, in its own directory, naming that one.
pub const TAKEN: &str = ".taken";

fn text<'a>(began: &'a Line, name: &str) -> &'a str {
    began.get(name).and_then(Value::as_str).unwrap_or("")
}

/// The epics of the line one is of, oldest first, as far as it can be read; none for a directory
/// holding no epic. It stops at an epic two picked up.
pub fn line(epic: &Path) -> Vec<PathBuf> {
    let known = known(epic);
    let mut chain = vec![name(epic)];
    if !known.contains_key(&chain[0]) {
        return Vec::new();
    }
    let picked = |one: &str| {
        known
            .get(one)
            .map(|one| named(one.get("picked_up")).to_owned())
    };
    while let Some(before) = picked(&chain[0]) {
        if !known.contains_key(&before) || chain.contains(&before) {
            break;
        }
        chain.insert(0, before);
    }
    loop {
        let last = chain.last().map(String::as_str).unwrap_or_default();
        let mut nexts = known
            .keys()
            .filter(|one| picked(one).as_deref() == Some(last));
        let (Some(next), None) = (nexts.next(), nexts.next()) else {
            break;
        };
        if chain.contains(next) {
            break;
        }
        chain.push(next.clone());
    }
    chain.iter().map(|one| epic.with_file_name(one)).collect()
}

/// The `began` of every epic beside one, of the workspace it ran in, by name.
fn known(epic: &Path) -> HashMap<String, Line> {
    let Ok(Some(own)) = first(epic) else {
        return HashMap::new();
    };
    let all = epic.parent().map(beside).and_then(Result::ok);
    let read = all.unwrap_or_default().into_iter().filter_map(|one| {
        let began = first(&one).ok()??;
        (began.get("workspace") == own.get("workspace")).then(|| (name(&one), began))
    });
    read.collect()
}

/// The epic a claim names, or "" for what is no claim.
fn claimant(claim: &str) -> String {
    let said = claim.strip_suffix('\n').unwrap_or("");
    named(Some(&Value::from(said))).to_owned()
}

fn claim(epic: &Path) -> io::Result<Option<String>> {
    match std::fs::read_to_string(epic.join(TAKEN)) {
        Err(why) if why.kind() == ErrorKind::NotFound => Ok(None),
        said => said.map(Some),
    }
}

/// Whether an epic is known not to be claimed by the one named: no claim, or another's.
pub fn unclaimed(epic: &Path, by: &str) -> bool {
    match claim(epic) {
        Ok(None) => true,
        Ok(Some(claim)) => {
            let claimed = claimant(&claim);
            !claimed.is_empty() && claimed != by
        }
        Err(_) => false,
    }
}

/// Why an epic was picked up already, or cannot be said not to have been; "" for neither.
pub fn taken(epic: &Path, workspace: Option<&Value>) -> Result<String, Bars> {
    let own = name(epic);
    let at = epic.join(TAKEN);
    let claim = match claim(epic) {
        Ok(claim) => claim,
        Err(said) => {
            return Ok(format!(
                "whether it was picked up cannot be told: its claim, {}, cannot be read ({})",
                at.display(),
                why(&said)
            ));
        }
    };
    let mut after: Vec<String> = Vec::new();
    after.extend(claim.as_deref().map(claimant).filter(|one| !one.is_empty()));
    let kept = epic.parent().unwrap_or(Path::new("/"));
    let all = beside(kept).map_err(|said| {
        Bars::Other(format!(
            "{own} cannot be resumed: the epics beside it cannot be listed ({})",
            why(&said)
        ))
    })?;
    for one in all.iter().filter(|one| name(one) != own) {
        let Ok(began) = first(one) else {
            return Ok(format!(
                "whether another epic picked it up cannot be told: {} cannot be read; repair it, \
                 or remove it where it is no epic",
                one.display()
            ));
        };
        let picked = began.is_some_and(|began| {
            began.get("workspace") == workspace && text(&began, "picked_up") == own
        });
        if picked && !after.contains(&name(one)) {
            after.push(name(one));
        }
    }
    let [successor] = &after[..] else {
        return Ok(match (&claim, after.is_empty()) {
            (None, true) => String::new(),
            (_, true) => "it was picked up already".to_owned(),
            _ => format!(
                "it was picked up already by {}: its line forks there",
                after.join(", ")
            ),
        });
    };
    let there = kept.join(successor);
    if !there.is_dir() {
        return Ok(format!(
            "it was picked up already by {successor}, which is not here: take away {} to pick it \
             up again",
            at.display()
        ));
    }
    let newest = line(&there)
        .pop()
        .map_or(successor.clone(), |one| name(&one));
    Ok(format!(
        "it was picked up already by {successor}; the newest epic of its line is {newest}"
    ))
}

/// The newest epic of each line of a flow that can be picked up, newest first. `kept` is where the
/// epics of `workspace` are.
pub fn newest(flow: &str, kept: &Path, workspace: &str) -> Vec<PathBuf> {
    let (mut picked, mut found) = (HashSet::new(), Vec::new());
    for epic in beside(kept).unwrap_or_default().into_iter().rev() {
        if !epic.join(JOURNAL).is_file() {
            continue;
        }
        let Some(began) = first(&epic).ok().flatten() else {
            continue;
        };
        if text(&began, "workspace") != workspace {
            continue;
        }
        picked.insert(named(began.get("picked_up")).to_owned());
        // One that says not plainly whether it can be is refused as it is picked up, and never
        // passed over for an older one.
        let resumable = began
            .get("resumable")
            .is_some_and(|one| *one != Value::Bool(false));
        let ours = [text(&began, "ref"), text(&began, "flow")].contains(&flow);
        if resumable && ours && !picked.contains(&name(&epic)) {
            found.push(epic);
        }
    }
    found
}

/// The epic the next run of a flow picks up where none is named: the newest of its line, passing
/// over one that is going and one that saved no progress.
pub fn resumed(flow: &str, kept: &Path, workspace: &str) -> Option<PathBuf> {
    newest(flow, kept, workspace).into_iter().find(|epic| {
        if liveness(epic) == Liveness::Running {
            return false;
        }
        let began = first(epic).ok().flatten();
        let plain = began.is_some_and(|one| one.get("resumable").is_none_or(Value::is_boolean));
        // What else stands in the way is said as it is picked up.
        !plain || !matches!(saved(epic, true), Err(Bars::Unsaved(_)))
    })
}

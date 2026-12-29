//! What a run opened and called, read across every record it holds: its own, and one of each flow
//! it called.

use std::collections::HashSet;
use std::io;
use std::path::{Component, Path, PathBuf};

use serde_json::Value;

use super::files::strerror;
use super::json::{kind, short, text};
use super::reading::{Event, here, is, record as recorded};
use super::{CHATTED, JOURNAL, LOCAL, MANIFEST, RESUME, SESSIONS, journal, name_of};

/// One session a run opened, in the record of the flow it was opened in.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Kept {
    pub backend: String,
    pub ident: String,
    /// Where it is kept, from the record's directory where it is kept in it; "" in a record
    /// written before one said so.
    pub at: String,
    /// Whose it is, by the agent's own name.
    pub agent: String,
    /// The account, or `local` for this machine's own.
    pub provider: String,
    /// What the run calls it.
    pub name: String,
    /// When it was opened.
    pub opened: String,
    /// The flow it was opened in, as that was asked for.
    pub flow: String,
    /// The conversation it was forked from, or "".
    pub parent: String,
    /// The file of the epic it was written down in, which says which call of the flow it was.
    pub record: String,
    /// Where its harness ran, or "" for work on this machine.
    pub harness: String,
}

/// One flow a run called.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Called {
    pub flow: String,
    pub task: String,
    /// The file of the epic it was written down in.
    pub record: String,
    pub began: String,
    /// "" for a call that never returned.
    pub ended: String,
    /// How it ended, as its own record says, where it was read by [`tree`].
    pub how: String,
    /// What it called in turn, where it was read by [`tree`].
    pub calls: Vec<Self>,
}

/// The directory one session of a run is kept under, laid out as its CLI lays out its home: a
/// directory of links to its logs, of one written before a session was kept with its run.
pub fn where_kept(run: &Path, session: &Kept) -> PathBuf {
    if session.at.is_empty() {
        return run.join(SESSIONS).join(&session.name);
    }
    run.join(&session.at)
}

/// Whether a file's name is that of the record of a flow an epic called.
pub fn is_record(name: &str) -> bool {
    name.len() >= "epic..jsonl".len() && name.starts_with("epic.") && name.ends_with(".jsonl")
}

fn is_file(at: &Path) -> bool {
    at.symlink_metadata().is_ok_and(|one| one.is_file())
}

/// Every record an epic holds: its own first, and one per flow it called, by name.
pub fn records(at: &Path) -> Vec<PathBuf> {
    let own = journal(at);
    let mut held = if is_file(&own) { vec![own] } else { Vec::new() };
    let listed = names(at).unwrap_or_default().into_iter();
    let called = listed
        .filter(|name| is_record(name))
        .map(|name| at.join(name));
    held.extend(called.filter(|one| is_file(one)));
    held
}

fn names(at: &Path) -> io::Result<Vec<String>> {
    let mut names = Vec::new();
    for one in std::fs::read_dir(at)? {
        // One that is no text is no name a record has.
        names.extend(one?.file_name().into_string());
    }
    names.sort();
    Ok(names)
}

/// Every session one run opened, the oldest first, and why not every one can be told: a record
/// that is not there or cannot be read whole, or a line of one that is none; "" for all of them.
pub fn sessions(at: &Path) -> (Vec<Kept>, String) {
    let mut held: Vec<Kept> = Vec::new();
    let mut why_not: Vec<String> = Vec::new();
    let own = journal(at);
    let own_name = name_of(&own);
    let mut found = Vec::new();
    if is_file(&own) {
        found.push(own_name.clone());
    } else if own.exists() {
        why_not.push(format!("{own_name} is no file of a record"));
    }
    let listed = names(at).unwrap_or_else(|why| {
        why_not.push(format!("its records cannot be listed ({})", strerror(&why)));
        Vec::new()
    });
    for name in listed.into_iter().filter(|name| is_record(name)) {
        if is_file(&at.join(&name)) {
            found.push(name);
        } else {
            why_not.push(format!("{name} is no file of a record"));
        }
    }
    let mut named: Vec<(String, String)> = Vec::new();
    let mut imported = is_file(&at.join(MANIFEST));
    for record in &found {
        let read = match recorded(&at.join(record)) {
            Ok(read) => read,
            Err(why) => {
                why_not.push(format!("{record} cannot be read ({})", strerror(&why)));
                continue;
            }
        };
        let events = read.events;
        if !read.lined.whole {
            why_not.push(format!("{record} cannot be read whole"));
        }
        if !events.first().is_some_and(|one| is(one, "began")) {
            why_not.push(format!("{record} does not begin as a record does"));
        }
        // Only the run's own record goes on here once it was imported: the flows it called
        // belong to the run it was.
        let mut own = if [JOURNAL, CHATTED].contains(&record.as_str()) {
            here(&events)
        } else {
            0
        };
        if own > 0 {
            imported = true;
        } else if imported {
            own = events.len();
        }
        let began = events.iter().find(|one| is(one, "began"));
        let flow = text(began.and_then(|one| one.get("flow")));
        for (index, said) in events.iter().enumerate() {
            let one = formed(said).and_then(|()| session(record, said, &flow, index < own));
            match one {
                Err(why) => {
                    why_not.push(format!("a line of {record} is not one ({why})"));
                    continue;
                }
                Ok(one) => held.extend(one),
            }
            if is(said, "called")
                && let Some(Value::String(callee)) = said.get("epic")
                && !named.iter().any(|one| one.0 == *callee)
            {
                named.push((callee.clone(), record.clone()));
            }
        }
    }
    let there: HashSet<&String> = found.iter().collect();
    for (record, caller) in named.iter().filter(|one| !there.contains(&one.0)) {
        why_not.push(format!("{caller} names {record}, which is not there"));
    }
    // The records are one run, which happened in one order.
    held.sort_by(|one, other| one.opened.cmp(&other.opened));
    (held, why_not.into_iter().next().unwrap_or_default())
}

/// Refuses a line saying a session was opened, or a flow called, that says no time or a member
/// of the wrong type.
fn formed(said: &Event) -> Result<(), String> {
    let event = said.get("event").and_then(Value::as_str).unwrap_or("");
    let keys: &[&str] = match event {
        "opened" => &[
            "agent", "backend", "provider", "session", "name", "where", "parent", "harness",
        ],
        "called" => &["flow", "task", "epic"],
        _ => return Ok(()),
    };
    if !said.get("at").is_some_and(Value::is_string) {
        return Err(format!("{event} says no time it was written at"));
    }
    match keys
        .iter()
        .find(|key| said.get(**key).is_some_and(|one| !one.is_string()))
    {
        Some(key) => Err(format!("{event}.{key} is not text")),
        None => Ok(()),
    }
}

/// The session a line of a record says was opened, the paths in it checked to lead nowhere else:
/// None for any other line. One `imported` that was kept elsewhere is kept in the epic here.
pub fn session(
    record: &str,
    said: &Event,
    flow: &str,
    imported: bool,
) -> Result<Option<Kept>, String> {
    let event = said.get("event").and_then(Value::as_str).unwrap_or("");
    let invalid = |field: &str| {
        let value = said.get(field);
        let detail = match value {
            Some(one @ Value::String(_)) => short(one),
            other => kind(other).to_owned(),
        };
        format!("{record}: invalid {event}.{field} {detail}")
    };
    let full = |field: &str| match said.get(field) {
        Some(Value::String(one)) if !one.is_empty() => Ok(one.clone()),
        _ => Err(invalid(field)),
    };
    let component = |field: &str| {
        let one = full(field)?;
        if one == "." || one == ".." || one.contains(['/', '\\', '\0', '*', '?', '[']) {
            return Err(invalid(field));
        }
        Ok(one)
    };
    if event == "called" {
        if said.contains_key("epic") && !is_record(&component("epic")?) {
            return Err(invalid("epic"));
        }
        return Ok(None);
    }
    if event != "opened" {
        return Ok(None);
    }
    let home = match said.get("where") {
        None => "",
        Some(Value::String(one)) if !one.contains('\0') => one,
        _ => return Err(invalid("where")),
    };
    let whole = home.starts_with('/');
    if !home.is_empty() && !whole {
        let mut parts = Path::new(home)
            .components()
            .filter(|one| *one != Component::CurDir);
        // At the record's own directory a log could stand in the place of a record.
        let bad = match parts.next() {
            Some(Component::Normal(first)) => {
                let first = first.to_string_lossy();
                [JOURNAL, CHATTED, RESUME].contains(&&*first) || is_record(&first)
            }
            _ => true,
        };
        if bad || parts.any(|one| one == Component::ParentDir) {
            return Err(invalid("where"));
        }
    }
    let backend = component("backend")?;
    let ident = if imported {
        component("session")?
    } else {
        full("session")?
    };
    let or = |field: &str, other: &str| {
        let said = text(said.get(field));
        if said.is_empty() {
            other.to_owned()
        } else {
            said
        }
    };
    Ok(Some(Kept {
        ident,
        name: component("name")?,
        at: if imported && whole {
            format!("{SESSIONS}/{backend}")
        } else {
            home.to_owned()
        },
        agent: or("agent", ""),
        provider: or("provider", LOCAL),
        opened: or("at", ""),
        flow: flow.to_owned(),
        parent: or("parent", ""),
        record: record.to_owned(),
        harness: or("harness", ""),
        backend,
    }))
}

/// Every flow one record says it called, in that order, each paired with its return by the
/// record it was written to: two calls going at once end in either order.
pub(super) fn calls(events: &[Event]) -> Vec<Called> {
    let mut held: Vec<Called> = Vec::new();
    for said in events {
        let text = |name: &str| text(said.get(name));
        let record = text("epic");
        if is(said, "called") {
            held.push(Called {
                flow: text("flow"),
                task: text("task"),
                record,
                began: text("at"),
                ..Called::default()
            });
        } else if is(said, "returned")
            && let Some(one) = held.iter_mut().rev().find(|one| one.record == record)
        {
            one.ended = text("at");
        }
    }
    held
}

/// Every flow one epic called, as the tree of calls it was: each saying how it ended, by its own
/// record, and what it called in turn.
pub fn tree(at: &Path) -> Vec<Called> {
    let root = at.join(JOURNAL);
    if !is_file(&root) {
        return Vec::new();
    }
    let files: Vec<PathBuf> = records(at).into_iter().filter(|one| *one != root).collect();
    branches(&files, &told(&root), &mut Vec::new())
}

fn told(record: &Path) -> Vec<Event> {
    recorded(record).map_or_else(|_| Vec::new(), |read| read.events)
}

fn branches(files: &[PathBuf], said: &[Event], walked: &mut Vec<String>) -> Vec<Called> {
    let mut held = calls(said);
    for one in &mut held {
        let of = |at: &&PathBuf| name_of(at) == one.record;
        let Some(file) = files.iter().find(of) else {
            continue;
        };
        let said = told(file);
        // Read once: a record somebody wrote into a ring does not go round it.
        if !walked.contains(&one.record) {
            walked.push(one.record.clone());
            one.calls = branches(files, &said, walked);
            walked.pop();
        }
        let ended = said.iter().rev().find(|one| is(one, "ended"));
        one.how = text(ended.and_then(|one| one.get("how")));
    }
    held
}

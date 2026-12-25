//! An epic's records, read for what its trace is made of.
//!
//! An epic keeps its own record and one for each flow it called, and every one of them may have
//! opened sessions. Its own has to be read whole; what cannot be read of the others is left out.

use std::collections::{BTreeSet, HashMap};
use std::fs;
use std::io::{self, ErrorKind};
use std::os::unix::fs::MetadataExt;
use std::path::{Component, Path, PathBuf};

use nix::errno::Errno;
use serde_json::{Map, Value};

use crate::epic::{Agent, CHATTED, SESSIONS};

/// An epic's own record, in its directory.
const JOURNAL: &str = "epic.jsonl";
/// The progress a flow keeps, in the directory of its epic.
const RESUME: &str = "resume.jsonl";
/// What says an epic came in an archive or a backup, in its directory.
const MANIFEST: &str = "manifest.json";

type Event = Map<String, Value>;

/// One session an epic opened.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Opened {
    /// What its agent is called.
    pub agent: String,
    pub backend: String,
    /// The id its CLI gave it.
    pub ident: String,
    /// The record that says so.
    pub record: String,
    /// Where it is kept, from the epic's directory where it is kept in it.
    pub(super) place: String,
    pub(super) at: String,
}

/// One flow an epic called, and what that one called.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Called {
    pub flow: String,
    pub task: String,
    pub record: String,
    pub began: String,
    /// "" for a call that never returned.
    pub ended: String,
    pub how: String,
    pub calls: Vec<Called>,
}

/// An epic, as its records tell it.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Ran {
    pub at: PathBuf,
    pub flow: String,
    pub task: String,
    pub began: String,
    /// "" for one that has not ended, or was opened again since.
    pub ended: String,
    pub how: String,
    pub agents: Vec<Agent>,
    /// In the order they were opened, those of every flow it called among them.
    pub sessions: Vec<Opened>,
}

impl Ran {
    pub fn name(&self) -> String {
        let name = self.at.file_name().unwrap_or_default();
        name.to_string_lossy().into_owned()
    }

    /// The sessions each agent opened, by the ids their CLIs gave them, in the order the agents
    /// first opened one.
    pub fn opened(&self) -> Vec<(String, Vec<String>)> {
        let mut held: Vec<(String, Vec<String>)> = Vec::new();
        for one in &self.sessions {
            match held.iter_mut().find(|(agent, _)| *agent == one.agent) {
                Some((_, opened)) => opened.push(one.ident.clone()),
                None => held.push((one.agent.clone(), vec![one.ident.clone()])),
            }
        }
        held
    }

    /// Where Humanize kept its sessions, each with a directory per CLI laid out as that CLI's
    /// home is: its own, and those of other runs an agent of it went on in. Not a CLI's home.
    pub fn kept(&self, data: &Path) -> Vec<PathBuf> {
        let mut held = BTreeSet::from([self.at.join(SESSIONS)]);
        for one in &self.sessions {
            let at = self.at.join(&one.place);
            if at.file_name().is_some_and(|name| *name == *one.backend) && at.starts_with(data) {
                held.extend(at.parent().map(Path::to_owned));
            }
        }
        held.into_iter().collect()
    }
}

/// Why something could not be read, in the system's words.
pub fn reason(why: &io::Error) -> String {
    match why.raw_os_error() {
        Some(code) => Errno::from_raw(code).desc().to_owned(),
        None => why.to_string(),
    }
}

fn gone(why: &io::Error) -> bool {
    matches!(why.kind(), ErrorKind::NotFound | ErrorKind::NotADirectory)
}

fn text(of: &Event, name: &str) -> String {
    of.get(name)
        .and_then(Value::as_str)
        .unwrap_or("")
        .to_owned()
}

fn is(of: &Event, event: &str) -> bool {
    of.get("event").and_then(Value::as_str) == Some(event)
}

/// The lines of a record, each that is an object, and whether every one was. A last line with no
/// end is what a process was writing as it went, and is none.
fn framed(data: &[u8]) -> (Vec<Event>, bool) {
    let end = data.iter().rposition(|one| *one == b'\n').unwrap_or(0);
    let lines = data[..end].split(|one| *one == b'\n');
    let (mut held, mut whole) = (Vec::new(), true);
    for line in lines.filter(|one| !one.is_empty()) {
        match serde_json::from_slice(line) {
            Ok(event) => held.push(event),
            Err(_) => whole = false,
        }
    }
    (held, whole)
}

/// An epic's own record, which has to be whole: none for one nothing was written to.
fn whole(data: &[u8]) -> io::Result<Vec<Event>> {
    let unread = |why| Err(io::Error::new(ErrorKind::InvalidData, why));
    if data.iter().all(|one| *one == b'\n') {
        return Ok(Vec::new());
    }
    let (events, whole) = framed(data);
    if !whole {
        return unread("it is not whole");
    }
    match events.split_first() {
        Some((first, rest)) if is(first, "began") => {
            if rest.iter().any(|one| is(one, "began")) {
                return unread("it says it began more than once");
            }
            Ok(events)
        }
        _ => unread("it does not say it began"),
    }
}

/// Whether a file's name is that of a called flow's record.
fn recorded(name: &str) -> bool {
    name.len() > "epic.jsonl".len() && name.starts_with("epic.") && name.ends_with(".jsonl")
}

fn is_file(at: &Path) -> bool {
    fs::symlink_metadata(at).is_ok_and(|one| one.is_file())
}

/// The records of the flows an epic called, by name.
fn records(epic: &Path) -> Vec<PathBuf> {
    let held = fs::read_dir(epic).into_iter().flatten().flatten();
    let held = held.filter(|one| one.file_name().to_str().is_some_and(recorded));
    let mut held: Vec<PathBuf> = held.map(|one| one.path()).collect();
    held.retain(|one| is_file(one));
    held.sort();
    held
}

fn named(at: &Path) -> String {
    let name = at.file_name().unwrap_or_default();
    name.to_string_lossy().into_owned()
}

/// Where in an epic's events this machine's own begin: after the last time it was imported.
fn here(events: &[Event]) -> usize {
    let imported = events.iter().rposition(|one| is(one, "imported"));
    imported.map_or(0, |at| at + 1)
}

/// The session one line says was opened, or None for a line that says none, or says it as none
/// can be: a trace reads files by what it says.
fn opened(said: &Event, record: &str, imported: bool) -> Option<Opened> {
    const TEXT: [&str; 8] = [
        "agent", "backend", "provider", "session", "name", "where", "parent", "harness",
    ];
    let written = |name: &&str| said.get(*name).is_none_or(Value::is_string);
    if !is(said, "opened") || !said.get("at")?.is_string() || !TEXT.iter().all(|one| written(&one))
    {
        return None;
    }
    let component = |name: &str| {
        let held = text(said, name);
        let plain = !held.is_empty() && held != "." && held != "..";
        (plain && !held.contains(['/', '\\', '\0', '*', '?', '['])).then_some(held)
    };
    let place = text(said, "where");
    let (backend, name) = (component("backend")?, component("name")?);
    let away = Path::new(&place).is_absolute();
    if place.contains('\0') || !place.is_empty() && !away && !within(&place) {
        return None;
    }
    let place = match () {
        () if imported && away => format!("{SESSIONS}/{backend}"),
        () if place.is_empty() => format!("{SESSIONS}/{name}"),
        () => place,
    };
    let ident = if imported {
        component("session")?
    } else {
        Some(text(said, "session")).filter(|one| !one.is_empty())?
    };
    Some(Opened {
        agent: text(said, "agent"),
        backend,
        ident,
        record: record.to_owned(),
        place,
        at: text(said, "at"),
    })
}

/// Whether a relative place is one of an epic's directory where no log replaces a record of it.
fn within(place: &str) -> bool {
    let parts: Vec<_> = Path::new(place)
        .components()
        .filter(|one| *one != Component::CurDir)
        .collect();
    let first = parts.first().and_then(|one| one.as_os_str().to_str());
    !parts.contains(&Component::ParentDir)
        && first.is_some_and(|one| ![JOURNAL, CHATTED, RESUME].contains(&one) && !recorded(one))
}

/// Every session an epic opened, in every record of it that can be read, oldest first.
fn sessions(epic: &Path, own: &[Event]) -> Vec<Opened> {
    let mut imported = is_file(&epic.join(MANIFEST));
    let from = here(own);
    imported |= from > 0;
    let mut held = Vec::new();
    let mut reads = |events: &[Event], record: &str, from: usize| {
        let said = events.iter().enumerate();
        held.extend(said.filter_map(|(at, one)| opened(one, record, at < from)));
    };
    // What was imported and never opened again here is all of the other machine's.
    let all = |from: usize, events: &[Event]| {
        if from == 0 && imported {
            events.len()
        } else {
            from
        }
    };
    reads(own, JOURNAL, all(from, own));
    for at in records(epic) {
        let events = framed(&fs::read(&at).unwrap_or_default()).0;
        reads(&events, &named(&at), all(0, &events));
    }
    held.sort_by(|one: &Opened, other| one.at.cmp(&other.at));
    held
}

/// An epic, or None for a directory that holds none; an error for a record of one that cannot be
/// read.
pub fn read(epic: &Path) -> io::Result<Option<Ran>> {
    let data = match fs::read(epic.join(JOURNAL)) {
        Err(why) if gone(&why) => return Ok(None),
        data => data?,
    };
    let events = whole(&data)?;
    let Some(began) = events.first() else {
        return Ok(None);
    };
    // One an earlier Humanize wrote for a chat, when a chat was the flow of that name.
    let chat = match began.get("kind") {
        None | Some(Value::Null) => text(began, "flow") == "chat",
        Some(kind) => kind == "chat",
    };
    if chat {
        return Ok(None);
    }
    let since = events.iter().rposition(|one| is(one, "reopened"));
    let since = &events[since.map_or(0, |at| at + 1)..];
    let ended = since.iter().rev().find(|one| is(one, "ended"));
    let says = |name| ended.map_or_else(String::new, |one| text(one, name));
    let mut set = events
        .iter()
        .rev()
        .filter(|one| is(one, "began") || is(one, "set"));
    let agents = set.find_map(|one| one.get("agents"));
    let agents = agents.and_then(Value::as_array).into_iter().flatten();
    Ok(Some(Ran {
        at: epic.to_owned(),
        flow: text(began, "flow"),
        task: text(began, "task"),
        began: text(began, "at"),
        ended: says("at"),
        how: says("how"),
        agents: agents
            .filter(|one| one.is_object())
            .map(Agent::read)
            .collect(),
        sessions: sessions(epic, &events),
    }))
}

/// The epic of a name, of whichever workspace it ran in, or None; an error where one may be
/// there and cannot be told of.
pub fn find(epics: &Path, name: &str) -> io::Result<Option<PathBuf>> {
    if name.is_empty() || name.starts_with('.') || name.contains(['/', '\0']) {
        return Ok(None);
    }
    let workspaces = match fs::read_dir(epics) {
        Err(why) if gone(&why) => return Ok(None),
        workspaces => workspaces?,
    };
    let mut unread = None;
    for workspace in workspaces {
        let at = workspace?.path().join(name);
        match fs::metadata(at.join(JOURNAL)) {
            Ok(_) => return Ok(Some(at)),
            Err(why) if gone(&why) => {}
            Err(why) => unread = Some(why),
        }
    }
    unread.map_or(Ok(None), Err)
}

/// What says an epic's records have changed: the times of its directory, and of each record of
/// it with its size. None where they cannot be looked at.
pub fn stamp(epic: &Path) -> Option<Vec<i64>> {
    let mut stamp = Vec::new();
    let mut looks = |at: &Path| {
        let said = fs::symlink_metadata(at).ok()?;
        let times = [
            said.mtime(),
            said.mtime_nsec(),
            said.ctime(),
            said.ctime_nsec(),
        ];
        stamp.push(said.ino() as i64);
        stamp.extend(times);
        // A directory grows with what is kept beside its records, which says nothing of them.
        stamp.extend(said.is_file().then(|| said.len() as i64));
        Some(())
    };
    looks(epic)?;
    looks(&epic.join(JOURNAL))?;
    for at in records(epic) {
        looks(&at)?;
    }
    Some(stamp)
}

/// Every flow an epic called, each with what it called.
pub fn tree(epic: &Path) -> Vec<Called> {
    let files = records(epic).into_iter().map(|at| (named(&at), at));
    let files: HashMap<String, PathBuf> = files.collect();
    under(&files, &events(&epic.join(JOURNAL)), &mut Vec::new())
}

fn events(at: &Path) -> Vec<Event> {
    framed(&fs::read(at).unwrap_or_default()).0
}

/// What one record called. `walked` has the records already read on the way to it, so that some
/// written by hand into a ring are read once.
fn under(
    files: &HashMap<String, PathBuf>,
    said: &[Event],
    walked: &mut Vec<String>,
) -> Vec<Called> {
    let mut held = calls(said);
    for one in &mut held {
        let Some(child) = files.get(&one.record) else {
            continue;
        };
        let said = events(child);
        let ended = said.iter().rev().find(|one| is(one, "ended"));
        // As the call itself says it: one that failed in a run that carried on has failed.
        one.how = ended.map_or_else(String::new, |one| text(one, "how"));
        if !walked.contains(&one.record) {
            walked.push(one.record.clone());
            one.calls = under(files, &said, walked);
            walked.pop();
        }
    }
    held
}

/// Every flow one record says it called, paired with its end by the record each wrote to: two
/// calls going at once end in any order.
fn calls(said: &[Event]) -> Vec<Called> {
    let mut held: Vec<Called> = Vec::new();
    for one in said {
        let record = text(one, "epic");
        if is(one, "called") {
            held.push(Called {
                flow: text(one, "flow"),
                task: text(one, "task"),
                record,
                began: text(one, "at"),
                ..Called::default()
            });
        } else if is(one, "returned")
            && let Some(call) = held.iter_mut().rev().find(|call| call.record == record)
        {
            call.ended = text(one, "at");
        }
    }
    held
}

//! What one epic or chat was, read back off its record and those of the flows it called.

use std::collections::{BTreeMap, HashMap};
use std::io::{self, ErrorKind};
use std::path::{Component, Path, PathBuf};

use serde_json::{Map, Value, json};

pub use super::framed::Event;
use super::framed::{framed, spelled, text, truth};
use super::{
    CHATTED, JOURNAL, Kind, MANIFEST, RESUME, absent, is_called, journal, name_of, reason, records,
    respelled, spend,
};
use crate::epic::{Agent, LOCAL, SESSIONS};
use crate::places::Places;

/// How an `-e` is spelled since an `@` names a provider alone.
const SPELLING: i64 = 2;

/// One session a run opened.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Session {
    pub agent: String,
    pub backend: String,
    pub provider: String,
    pub ident: String,
    pub name: String,
    pub at: String,
    /// The flow it was opened in, and the record that says so.
    pub flow: String,
    pub record: String,
    pub parent: String,
    /// Where it is kept, from the epic's directory where it is kept in it.
    pub place: String,
    /// Where its harness ran.
    pub harness: String,
}

/// One flow a run called, and what that called.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Called {
    pub flow: String,
    pub task: String,
    pub record: String,
    pub began: String,
    pub ended: String,
    pub how: String,
    pub calls: Vec<Called>,
}

/// What one epic or chat was.
#[derive(Debug, Clone)]
pub struct Ran {
    pub at: PathBuf,
    pub name: String,
    pub kind: Kind,
    /// The flow as it was named, or "" for a chat.
    pub flow: String,
    /// The flow's canonical ref, or "".
    pub reference: String,
    pub task: String,
    pub workspace: String,
    pub began: String,
    pub ended: String,
    pub how: String,
    pub error: String,
    pub agents: Vec<Agent>,
    pub sessions: Vec<Session>,
    /// Why not every session it opened could be read, or "".
    pub unread: String,
    pub resumable: bool,
    pub envs: Vec<String>,
    pub used: Vec<String>,
    pub params: Map<String, Value>,
    pub budget: Option<Value>,
    pub picked_up: String,
    /// What its line had spent as it began, where that was counted exactly.
    pub spent_before: Option<f64>,
    pub profile_flow: bool,
    pub profile_environment: bool,
    pub spent: Option<Map<String, Value>>,
    /// The backup targets it was started with, and how the last backup to each went.
    pub backup: Vec<String>,
    pub backed: Map<String, Value>,
    pub ai: bool,
}

pub(super) fn unread(why: impl Into<String>) -> io::Error {
    io::Error::new(ErrorKind::InvalidData, why.into())
}

pub(super) fn is(one: &Event, event: &str) -> bool {
    one.get("event").and_then(Value::as_str) == Some(event)
}

fn said(one: &Event, name: &str) -> String {
    text(one.get(name))
}

/// A record's lines, read whole, `began` first and once; none for one nothing was written to.
pub fn recorded(data: &[u8]) -> io::Result<Vec<Event>> {
    if data.iter().all(|one| *one == b'\n') {
        return Ok(Vec::new());
    }
    let (events, whole) = framed(data);
    if !whole {
        return Err(unread("it is not whole"));
    }
    match events.split_first() {
        Some((first, rest)) if is(first, "began") => {
            if rest.iter().any(|one| is(one, "began")) {
                return Err(unread("it says it began more than once"));
            }
            Ok(events)
        }
        _ => Err(unread("it does not say it began")),
    }
}

/// Whose record it is: a chat's, or an epic's -- one an earlier version began for a chat is a
/// chat's.
pub fn kind_of(record: &Path, began: &Event) -> Kind {
    let chat = match began.get("kind").and_then(Value::as_str) {
        Some("flow") => false,
        Some("chat") => true,
        _ => {
            began.get("kind").is_none_or(Value::is_null)
                && began.get("flow").and_then(Value::as_str) == Some("chat")
        }
    };
    if chat || name_of(record) == CHATTED {
        Kind::Chat
    } else {
        Kind::Epic
    }
}

/// How many of a record's lines came here in an import: those up to the last that says so.
pub(super) fn brought(events: &[Event]) -> usize {
    let last = events.iter().rposition(|one| is(one, "imported"));
    last.map_or(0, |at| at + 1)
}

/// What one epic or chat was: None where nothing was written, and an error for a record that is
/// there and cannot be read.
pub fn read(places: &Places, at: &Path) -> io::Result<Option<Ran>> {
    let record = journal(at);
    let events = match std::fs::read(&record) {
        Err(why) if absent(&why) => return Ok(None),
        data => recorded(&data?)?,
    };
    let Some(began) = events.first() else {
        return Ok(None);
    };
    let kind = kind_of(&record, began);
    // One opened again has ended only once it has since.
    let last = events.iter().rposition(|one| is(one, "reopened"));
    let opening = &events[last.map_or(0, |at| at + 1)..];
    let ended = opening.iter().rev().find(|one| is(one, "ended"));
    let ending = |name| ended.map(|one| said(one, name)).unwrap_or_default();
    let mut set = events
        .iter()
        .rev()
        .filter(|one| is(one, "began") || is(one, "set"));
    let agents = set.find_map(|one| one.get("agents"));
    let listed = |name: &str| began.get(name).and_then(Value::as_array);
    let current = began.get("spelling").and_then(Value::as_i64) == Some(SPELLING);
    let respelled = |one: &Value| {
        let one = spelled(one);
        if current {
            one
        } else {
            respelled::respelled(places, &one)
        }
    };
    let envs: Vec<String> = listed("envs")
        .into_iter()
        .flatten()
        .map(respelled)
        .collect();
    let used = listed("used").map(|used| used.iter().map(respelled).collect());
    let here = brought(&events);
    let mut backed = Map::new();
    for one in events[here..].iter().filter(|one| is(one, "backed")) {
        let went = json!({
            "at": said(one, "at"), "ok": one.get("ok") == Some(&json!(true)),
            "error": said(one, "error"), "why": said(one, "why"),
        });
        backed.insert(spelled(one.get("to").unwrap_or(&Value::Null)), went);
    }
    // One imported was given another machine's targets, which are nothing to back up to here.
    let backup = listed("backup").filter(|_| here == 0);
    let (sessions, unread) = opened(at);
    let picked_up = said(began, "picked_up");
    Ok(Some(Ran {
        at: at.to_owned(),
        name: name_of(at),
        kind,
        flow: match kind {
            Kind::Chat => String::new(),
            Kind::Epic => said(began, "flow"),
        },
        reference: said(began, "ref"),
        task: said(began, "task"),
        workspace: said(began, "workspace"),
        began: said(began, "at"),
        ended: ending("at"),
        how: ending("how"),
        error: ending("error"),
        agents: agents
            .and_then(Value::as_array)
            .into_iter()
            .flatten()
            .filter_map(Value::as_object)
            .map(agent)
            .collect(),
        sessions,
        unread,
        resumable: truth(began.get("resumable")),
        used: used.unwrap_or_else(|| envs.clone()),
        envs,
        params: began
            .get("params")
            .and_then(Value::as_object)
            .cloned()
            .unwrap_or_default(),
        budget: began.get("budget").filter(|one| one.is_object()).cloned(),
        spent_before: spend::before(began).or_else(|| picked_up.is_empty().then_some(0.0)),
        picked_up,
        profile_flow: truth(began.get("profile_flow")),
        profile_environment: truth(began.get("profile_environment")),
        spent: spend::spent(&events),
        backup: backup.into_iter().flatten().map(respelled).collect(),
        backed,
        ai: began.get("ai") == Some(&json!(true)),
    }))
}

fn agent(one: &Event) -> Agent {
    Agent {
        role: said(one, "agent"),
        backend: said(one, "backend"),
        model: said(one, "model"),
        effort: said(one, "effort"),
        provider: said(one, "provider"),
        name: said(one, "name"),
    }
}

/// Every session an epic opened that can be read, oldest first.
pub fn sessions(at: &Path) -> Vec<Session> {
    opened(at).0
}

/// Every session an epic opened, oldest first, in whichever of its records; and why not every
/// one could be read, or "".
fn opened(at: &Path) -> (Vec<Session>, String) {
    let mut held = Vec::new();
    let mut why_not = Vec::new();
    let own = journal(at);
    let found = records(at);
    if found.first() != Some(&own) && own.exists() {
        why_not.push(format!("{} is no file of a record", name_of(&own)));
    }
    match std::fs::read_dir(at) {
        Ok(listed) => {
            let mut odd: Vec<String> = listed
                .flatten()
                .filter(|one| one.path() != own && !found.contains(&one.path()))
                .filter_map(|one| one.file_name().into_string().ok())
                .filter(|name| is_called(name))
                .collect();
            odd.sort();
            why_not.extend(
                odd.iter()
                    .map(|name| format!("{name} is no file of a record")),
            );
        }
        Err(why) => why_not.push(format!("its records cannot be listed ({})", reason(&why))),
    }
    let mut named = Vec::new();
    let mut imported = at
        .join(MANIFEST)
        .symlink_metadata()
        .is_ok_and(|one| one.is_file());
    for one in &found {
        let name = name_of(one);
        let (events, whole) = match std::fs::read(one) {
            Ok(data) => framed(&data),
            Err(why) => {
                why_not.push(format!("{name} cannot be read ({})", reason(&why)));
                continue;
            }
        };
        if !whole {
            why_not.push(format!("{name} cannot be read whole"));
        }
        if !events.first().is_some_and(|one| is(one, "began")) {
            why_not.push(format!("{name} does not begin as a record does"));
        }
        // Its own record alone is written on here: a flow it called is of the run brought in.
        let mut brought = if one == &own { brought(&events) } else { 0 };
        if brought > 0 {
            imported = true;
        } else if imported {
            brought = events.len();
        }
        let began = events.iter().find(|one| is(one, "began"));
        let flow = began.map(|one| said(one, "flow")).unwrap_or_default();
        for (at, one) in events.iter().enumerate() {
            match formed(one).and_then(|()| checked_paths(&name, one, &flow, at < brought)) {
                Ok(session) => held.extend(session),
                Err(why) => {
                    why_not.push(format!("a line of {name} is not one ({why})"));
                    continue;
                }
            }
            if is(one, "called")
                && let Some(record) = one.get("epic").and_then(Value::as_str)
                && !named.iter().any(|(said, _)| said == record)
            {
                named.push((record.to_owned(), name.clone()));
            }
        }
    }
    let there = |record: &str| found.iter().any(|one| name_of(one) == record);
    why_not.extend(
        named
            .iter()
            .filter(|(record, _)| !there(record))
            .map(|(record, caller)| format!("{caller} names {record}, which is not there")),
    );
    held.sort_by(|one, other| one.at.cmp(&other.at));
    (held, why_not.into_iter().next().unwrap_or_default())
}

/// Refuses a line saying a session was opened or a flow called that is not one.
fn formed(one: &Event) -> Result<(), String> {
    let (event, keys): (_, &[&str]) = if is(one, "opened") {
        let keys = [
            "agent", "backend", "provider", "session", "name", "where", "parent", "harness",
        ];
        ("opened", &keys.clone())
    } else if is(one, "called") {
        ("called", &["flow", "task", "epic"])
    } else {
        return Ok(());
    };
    if !one.get("at").is_some_and(Value::is_string) {
        return Err(format!("{event} says no time it was written at"));
    }
    match keys
        .iter()
        .find(|key| one.get(**key).is_some_and(|one| !one.is_string()))
    {
        Some(key) => Err(format!("{event}.{key} is not text")),
        None => Ok(()),
    }
}

/// The session a line says was opened, its paths checked; None for a line that says none.
///
/// Whatever a line says is where something is kept must stay where it is looked for: one
/// `imported` came from elsewhere, and what it says was kept outside the epic is in it here.
pub fn checked_paths(
    record: &str,
    one: &Event,
    flow: &str,
    imported: bool,
) -> Result<Option<Session>, String> {
    let event = if is(one, "opened") {
        "opened"
    } else if is(one, "called") {
        "called"
    } else {
        return Ok(None);
    };
    let invalid = |field: &str| {
        let detail = match one.get(field) {
            Some(Value::String(said)) => brief(said),
            None | Some(Value::Null) => "NoneType".to_owned(),
            Some(Value::Bool(_)) => "bool".to_owned(),
            Some(Value::Number(one)) if one.is_f64() => "float".to_owned(),
            Some(Value::Number(_)) => "int".to_owned(),
            Some(Value::Array(_)) => "list".to_owned(),
            Some(Value::Object(_)) => "dict".to_owned(),
        };
        format!("{record}: invalid {event}.{field} {detail}")
    };
    let text = |field: &str| {
        let said = one.get(field).and_then(Value::as_str);
        said.filter(|said| !said.is_empty())
            .ok_or_else(|| invalid(field))
    };
    let component = |field: &str| {
        let plain = |said: &&str| {
            !matches!(*said, "." | "..") && !said.contains(['/', '\\', '\0', '*', '?', '['])
        };
        text(field).and_then(|said| Some(said).filter(plain).ok_or_else(|| invalid(field)))
    };
    if event == "called" {
        if one.contains_key("epic") && !is_called(component("epic")?) {
            return Err(invalid("epic"));
        }
        return Ok(None);
    }
    let home = match one.get("where") {
        None => "",
        Some(Value::String(said)) if !said.contains('\0') => said,
        Some(_) => return Err(invalid("where")),
    };
    let path = Path::new(home);
    if !home.is_empty() && !path.is_absolute() {
        let mut parts = path.components().filter(|one| *one != Component::CurDir);
        let first = parts.next().map(|one| one.as_os_str().to_string_lossy());
        // At the top of the epic, a log could stand where a record is once it is checked.
        let over = first.as_deref().is_none_or(|first| {
            [JOURNAL, CHATTED, RESUME, ".."].contains(&first) || is_called(first)
        });
        if over || parts.any(|one| one == Component::ParentDir) {
            return Err(invalid("where"));
        }
    }
    let backend = component("backend")?;
    let provider = said(one, "provider");
    Ok(Some(Session {
        agent: said(one, "agent"),
        backend: backend.to_owned(),
        provider: if provider.is_empty() {
            LOCAL.to_owned()
        } else {
            provider
        },
        ident: if imported {
            component("session")?
        } else {
            text("session")?
        }
        .to_owned(),
        name: component("name")?.to_owned(),
        at: said(one, "at"),
        flow: flow.to_owned(),
        record: record.to_owned(),
        parent: said(one, "parent"),
        place: if imported && path.is_absolute() {
            format!("{SESSIONS}/{backend}")
        } else {
            home.to_owned()
        },
        harness: said(one, "harness"),
    }))
}

/// Text as Python writes it for a person to read, cut in the middle where it is long.
pub(super) fn brief(said: &str) -> String {
    const MOST: usize = 30;
    const FIRST: usize = (MOST - 3) / 2;
    const LAST: usize = MOST - 3 - FIRST;
    let said: Vec<char> = said.chars().collect();
    let shown = quoted(&said[..said.len().min(MOST)]);
    if shown.len() <= MOST {
        return shown.into_iter().collect();
    }
    let ends = [&said[..FIRST], &said[said.len() - LAST..]].concat();
    let shown = quoted(&ends);
    let last = &shown[shown.len() - LAST..];
    let cut = shown[..FIRST].iter().chain(&['.', '.', '.']).chain(last);
    cut.collect()
}

fn quoted(said: &[char]) -> Vec<char> {
    let quote = if said.contains(&'\'') && !said.contains(&'"') {
        '"'
    } else {
        '\''
    };
    let mut held = vec![quote];
    for one in said {
        match one {
            '\\' => held.extend("\\\\".chars()),
            '\n' => held.extend("\\n".chars()),
            '\r' => held.extend("\\r".chars()),
            '\t' => held.extend("\\t".chars()),
            one if *one == quote => held.extend(['\\', *one]),
            one if one.is_control() => held.extend(format!("\\x{:02x}", u32::from(*one)).chars()),
            one => held.push(*one),
        }
    }
    held.push(quote);
    held
}

/// Every flow one epic called, each with what it called under it.
pub fn tree(at: &Path) -> Vec<Called> {
    let mut files: BTreeMap<String, PathBuf> = records(at)
        .into_iter()
        .map(|one| (name_of(&one), one))
        .collect();
    let root = files.remove(JOURNAL);
    root.map_or_else(Vec::new, |root| {
        branches(&files, &events(&root), &mut Vec::new())
    })
}

fn events(record: &Path) -> Vec<Event> {
    std::fs::read(record).map_or_else(|_| Vec::new(), |data| framed(&data).0)
}

fn branches(
    files: &BTreeMap<String, PathBuf>,
    said: &[Event],
    walked: &mut Vec<String>,
) -> Vec<Called> {
    let mut held = calls(said);
    for one in &mut held {
        let Some(child) = files.get(&one.record) else {
            continue;
        };
        let events = events(child);
        // Written by hand into a ring, it is read once.
        if !walked.contains(&one.record) {
            walked.push(one.record.clone());
            one.calls = branches(files, &events, walked);
            walked.pop();
        }
        let ended = events.iter().rev().find(|one| is(one, "ended"));
        one.how = ended.map(|one| text(one.get("how"))).unwrap_or_default();
    }
    held
}

/// Every flow one record says it called, in order. Each call's end is told by its record: two
/// of one flow may go at once.
fn calls(events: &[Event]) -> Vec<Called> {
    let mut held: Vec<Called> = Vec::new();
    let mut at: HashMap<String, usize> = HashMap::new();
    for one in events {
        let record = said(one, "epic");
        if is(one, "called") {
            at.insert(record.clone(), held.len());
            held.push(Called {
                flow: said(one, "flow"),
                task: said(one, "task"),
                record,
                began: said(one, "at"),
                ..Called::default()
            });
        } else if is(one, "returned")
            && let Some(at) = at.get(&record)
        {
            held[*at].ended = said(one, "at");
        }
    }
    held
}

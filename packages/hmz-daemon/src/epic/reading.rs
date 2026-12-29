//! An epic, or a chat, read back off its own record.
//!
//! - [`read`]: what one was, whole: `Ok(None)` for a directory that holds none, and an error
//!   saying why, in words a client is told, where a record is there and cannot be read whole.
//!   Never read as nothing, and never as over.
//! - [`read_some`]: the same as far as it can be read.
//! - [`read_chat`]: the same of a chat alone.
//! - [`sessions`]: every session one opened, and why not every one of them can be told.
//! - [`tree`]: the flows an epic called, as the tree of calls it was.
//! - [`where_kept`]: the directory a session's files are in.
//!
//! What a [`Had`] says: how it ended and with what (`ended`, `how`, `error`), its `agents` and
//! `sessions`, what it `spent` (`cost` only where all of it is known exactly), what its line spent
//! before it (`spent_before`), and why not all it opened could be read (`unread`). Whether it
//! still goes is no part of its record: [`super::liveness`] says that.

use std::fs::File;
use std::io::{self, BufRead, BufReader, ErrorKind};
use std::path::{Path, PathBuf};

use serde_json::{Map, Value, json};

use super::files::strerror;
use super::json::text;
use super::lineage::before;
use super::replay::{Lined, framed, lines};
use super::sessions::calls;
use super::spend::{figures, says, tallied};
use super::{CHATTED, LOCAL, MIGRATED, journal};
use crate::places::Places;
use crate::seam::money::Counting;
use crate::store::settings::{effective_machines, read_settings_json};

pub use super::sessions::{Called, Kept, is_record, records, session, sessions, tree, where_kept};

/// The spelling of `envs` and `used` in a record that says it: an `@` is before a runtime alone.
pub(super) const SPELLING: u64 = 2;

/// One line of a record.
pub type Event = Map<String, Value>;

/// One agent a run was given, as its record says it.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Agent {
    pub role: String,
    pub backend: String,
    pub model: String,
    /// `auto` for the CLI's own default.
    pub effort: String,
    /// The account, or "" for this machine's own.
    pub provider: String,
    /// What the agent is called, which its sessions are written down under.
    pub name: String,
}

impl Agent {
    /// What it runs, as `-a` spells one after its role.
    pub fn spec(&self) -> String {
        let effort = if self.effort.is_empty() {
            "auto"
        } else {
            &self.effort
        };
        let at = if self.provider.is_empty() { "" } else { "@" };
        let (cli, provider, model) = (&self.backend, &self.provider, &self.model);
        format!("{cli}{at}{provider}/{model}:{effort}")
    }

    pub fn to_json(&self) -> Value {
        json!({
            "agent": self.role, "backend": self.backend, "model": self.model,
            "effort": self.effort, "provider": self.provider, "name": self.name,
        })
    }

    fn read(said: &Value) -> Self {
        let text = |name: &str| text(said.get(name));
        Self {
            role: text("agent"),
            backend: text("backend"),
            model: text("model"),
            effort: text("effort"),
            provider: text("provider"),
            name: text("name"),
        }
    }
}

/// An epic or a chat, as its record tells it.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Had {
    pub at: PathBuf,
    /// Whether it is a chat's: one recorded as an epic by an earlier release among them.
    pub chat: bool,
    /// The flow as it was named, or "" for a chat's.
    pub flow: String,
    /// The flow's canonical reference, where it is known.
    pub canonical: String,
    pub task: String,
    pub workspace: String,
    pub began: String,
    /// When it ended, or "" where it has not since it was last opened.
    pub ended: String,
    /// `done`, `failed`, `stopped`, or "" where it has not ended.
    pub how: String,
    /// The class of `hmz.flows` it ended with, or "".
    pub error: String,
    pub agents: Vec<Agent>,
    /// Every one it opened, the oldest first, and those of the flows it called.
    pub sessions: Vec<Kept>,
    /// Why not every session it opened can be told, or "".
    pub unread: String,
    /// The flows it called itself, in that order.
    pub called: Vec<Called>,
    pub resumable: bool,
    /// Each environment as it was given and where it was put, as `-e` spells one now.
    pub envs: Vec<String>,
    pub used: Vec<String>,
    pub params: Map<String, Value>,
    pub budget: Option<Map<String, Value>>,
    /// The epic it picked up, by name, or "".
    pub picked_up: String,
    /// What its line spent before it, in US dollars, where that is known exactly.
    pub spent_before: Option<f64>,
    pub profile_flow: bool,
    pub profile_environment: bool,
    /// `cost`, `output_tokens` and `seconds`, each where it is known; None where nothing is said.
    pub spent: Option<Map<String, Value>>,
    pub backup: Vec<String>,
    /// How its last backup to each target went: `at`, `ok`, `error` and `why`.
    pub backed: Map<String, Value>,
    /// When a chat was last opened again, or "".
    pub reopened: String,
    /// When its record was last written to.
    pub updated: String,
    pub title: String,
    pub archived: bool,
    pub prefer: String,
    pub permission: String,
    /// Where a chat's assistant works, where that is not its workspace, or "".
    pub workdir: String,
    /// The environment a chat was last moved to, or "".
    pub env: String,
    /// The chat a chat was forked from, or "".
    pub forked: String,
    /// The session of a harness's own a chat was made from, as `<harness>:<id>`, or "".
    pub adopted: String,
    /// Whether it is a conversation of Ai-chan's.
    pub ai: bool,
}

impl Had {
    /// Its name, which is its directory's.
    pub fn name(&self) -> String {
        super::name_of(&self.at)
    }

    pub fn kind(&self) -> &'static str {
        if self.chat { "chat" } else { "flow" }
    }
}

pub(super) fn is(one: &Event, event: &str) -> bool {
    one.get("event").and_then(Value::as_str) == Some(event)
}

/// What a record tells its readers, read off it line by line.
#[derive(Debug, Default)]
pub(super) struct Record {
    /// Its events but for those no reader goes by. Of what an opening spent, which a run writes
    /// down for as long as it goes, the one alone that says it: the last `usage`, else the last
    /// `spending`, after the others of that opening.
    pub events: Vec<Event>,
    /// When its last line was written, or "".
    pub updated: String,
    pub lined: Lined,
}

impl Record {
    fn of(from: impl BufRead) -> io::Result<Self> {
        let mut read = Self::default();
        let mut spent: Option<(bool, Event)> = None;
        read.lined = lines(from, |one, _| {
            read.updated = text(one.get("at"));
            let event = one.get("event").and_then(Value::as_str).unwrap_or("");
            match event {
                // Whatever it is: what a record begins with says whether it is one.
                _ if read.events.is_empty() => {}
                "usage" => return spent = Some((true, one)),
                "spending" => {
                    if spent.as_ref().is_none_or(|one| !one.0) {
                        spent = Some((false, one));
                    }
                    return;
                }
                "reopened" => read.events.extend(spent.take().map(|one| one.1)),
                "began" | "set" | "opened" | "called" | "returned" | "ended" | "backed"
                | "imported" | MIGRATED => {}
                _ => return,
            }
            read.events.push(one);
        })?;
        read.events.extend(spent.map(|one| one.1));
        Ok(read)
    }

    /// The same, `began` its first, with no event for one nothing was written to. An error says
    /// why it is no record that can be read whole.
    pub fn whole(self) -> Result<Self, String> {
        if !self.lined.whole {
            return Err("it is not whole".to_owned());
        }
        match self.events.split_first() {
            None if !self.lined.half => Ok(self),
            Some((first, rest)) if is(first, "began") => {
                if rest.iter().any(|one| is(one, "began")) {
                    return Err("it says it began more than once".to_owned());
                }
                Ok(self)
            }
            _ => Err("it does not say it began".to_owned()),
        }
    }
}

/// Reads the record a file is.
pub(super) fn record(at: &Path) -> io::Result<Record> {
    Record::of(BufReader::new(File::open(at)?))
}

/// The events of a record that its readers go by, read whole, `began` the first: none for one
/// nothing was written to.
pub fn recorded(data: &[u8]) -> Result<Vec<Event>, String> {
    let read = Record::of(data).map_err(|why| strerror(&why))?;
    Ok(read.whole()?.events)
}

/// Every line a record holds, as far as each can be read.
pub fn events(at: &Path) -> Vec<Event> {
    std::fs::read(at).map_or_else(|_| Vec::new(), |data| framed(&data).0)
}

/// An error whose words are those a client is told.
fn told(why: &io::Error) -> io::Error {
    io::Error::new(why.kind(), strerror(why))
}

/// What the record one directory holds says it was; see the module.
pub fn read(places: &Places, at: &Path) -> io::Result<Option<Had>> {
    strictly(at, journal(at), &|spec| respelled(places, spec))
}

/// What a chat was: None for a directory that holds no chat, and an error for a record there
/// that cannot be read.
pub fn read_chat(at: &Path) -> io::Result<Option<Had>> {
    // No environment is written down in the way `-e` once spelled one: a chat never had any.
    strictly(at, at.join(CHATTED), &str::to_owned)
}

/// As [`read_chat`], as far as the record can be read.
pub fn read_chat_some(at: &Path) -> Option<Had> {
    told_by(at, &record(&at.join(CHATTED)).ok()?, &str::to_owned)
}

/// As [`read`], as far as the record can be read: None where it does not even say it began.
pub fn read_some(places: &Places, at: &Path) -> Option<Had> {
    told_by(at, &record(&journal(at)).ok()?, &|spec| {
        respelled(places, spec)
    })
}

fn strictly(at: &Path, from: PathBuf, spelled: &dyn Fn(&str) -> String) -> io::Result<Option<Had>> {
    let read = match record(&from) {
        Err(why) if matches!(why.kind(), ErrorKind::NotFound | ErrorKind::NotADirectory) => {
            return Ok(None);
        }
        Err(why) => return Err(told(&why)),
        Ok(read) => read.whole(),
    };
    let read = read.map_err(|why| io::Error::new(ErrorKind::InvalidData, why))?;
    Ok(told_by(at, &read, spelled))
}

/// Whether an epic's `began` is a chat's: one that says no kind was written when a chat was the
/// flow `chat`.
pub(super) fn chat_began(began: &Event) -> bool {
    match began.get("kind") {
        Some(Value::String(kind)) if kind == "chat" => true,
        None | Some(Value::Null) => began.get("flow").and_then(Value::as_str) == Some("chat"),
        _ => false,
    }
}

/// Where in a record's events this machine's own begin: after the last import, if any.
pub(super) fn here(events: &[Event]) -> usize {
    let imported = events.iter().rposition(|one| is(one, "imported"));
    imported.map_or(0, |at| at + 1)
}

/// The first line of what somebody said, as Python tells lines and spaces apart.
pub fn first_line(said: &str) -> &str {
    let space = |one: char| one.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&one);
    let ends = |one: char| matches!(one, '\n'..='\r' | '\u{1c}'..='\u{1e}' | '\u{85}' | '\u{2028}' | '\u{2029}');
    let said = said.trim_matches(space);
    said.split(ends)
        .next()
        .unwrap_or("")
        .trim_end_matches(space)
}

fn told_by(at: &Path, read: &Record, spelled: &dyn Fn(&str) -> String) -> Option<Had> {
    let events = &read.events[..];
    let began = events.iter().find(|one| is(one, "began"))?;
    let (sessions, unread) = sessions(at);
    // One opened again has ended only once it has since.
    let last = events.iter().rposition(|one| is(one, "reopened"));
    let since = &events[last.map_or(0, |at| at + 1)..];
    let ended = since.iter().rev().find(|one| is(one, "ended"));
    let ended = |name: &str| text(ended.and_then(|one| one.get(name)));
    let spent = figures(events);
    // What a chat is set to is what the last line to say it says, its `began` the first of them.
    let set = |name: &str| {
        let mut said = events.iter().rev().filter(|one| is(one, "set"));
        said.find_map(|one| one.get(name)).or(began.get(name))
    };
    let chat = journal(at) == at.join(CHATTED) || chat_began(began);
    let of_chat = |name: &str| if chat { text(set(name)) } else { String::new() };
    let said = |name: &str| text(began.get(name));
    let task = said("task");
    // Beneath any title set, whenever either was written: a rename is never undone by it.
    let mut title = text(set("title"));
    if title.is_empty() {
        title = text(set("auto_title"));
    }
    if title.is_empty() {
        first_line(&task).clone_into(&mut title);
    }
    let list = |said: Option<&Value>| said.and_then(Value::as_array).cloned();
    let agents = list(set("agents")).unwrap_or_default();
    // What one written before its spelling was said means by an env turns on what is saved now.
    let now = began.get("spelling").and_then(Value::as_f64) == Some(SPELLING as f64);
    let env = |one: &Value| {
        let one = match one {
            Value::String(one) => one.clone(),
            one => super::json::repr(one),
        };
        match one.split_once('=') {
            Some((role, spec)) if !now => format!("{role}={}", spelled(spec)),
            _ => one,
        }
    };
    let envs = list(began.get("envs")).unwrap_or_default();
    let used = list(began.get("used"));
    let own = here(events);
    let backed = events[own..].iter().filter(|one| is(one, "backed"));
    let backup = list(began.get("backup")).filter(|_| own == 0);
    let table = |name: &str| began.get(name).and_then(Value::as_object).cloned();
    Some(Had {
        at: at.to_owned(),
        chat,
        flow: if chat { String::new() } else { said("flow") },
        canonical: said("ref"),
        task,
        workspace: said("workspace"),
        began: said("at"),
        ended: ended("at"),
        how: ended("how"),
        error: ended("error"),
        agents: agents
            .iter()
            .filter(|one| one.is_object())
            .map(Agent::read)
            .collect(),
        sessions,
        unread,
        called: calls(events),
        resumable: says(began, "resumable"),
        used: used.as_ref().unwrap_or(&envs).iter().map(env).collect(),
        envs: envs.iter().map(env).collect(),
        params: table("params").unwrap_or_default(),
        budget: table("budget"),
        picked_up: said("picked_up"),
        spent_before: before(began)
            .filter(|one| one.counting == Counting::Exact)
            .map(|one| one.cost)
            .or_else(|| (!says(began, "picked_up")).then_some(0.0)),
        profile_flow: says(began, "profile_flow"),
        profile_environment: says(began, "profile_environment"),
        spent: spent.iter().any(Option::is_some).then(|| tallied(&spent)),
        backup: backup.iter().flatten().map(said_whole).collect(),
        backed: backed
            .map(|one| {
                let how = json!({
                    "at": text(one.get("at")), "ok": one.get("ok") == Some(&Value::Bool(true)),
                    "error": text(one.get("error")), "why": text(one.get("why")),
                });
                (one.get("to").map_or("None".to_owned(), said_whole), how)
            })
            .collect(),
        reopened: last.map_or(String::new(), |at| text(events[at].get("at"))),
        updated: read.updated.clone(),
        title,
        archived: set("archived") == Some(&Value::Bool(true)),
        prefer: of_chat("prefer"),
        permission: of_chat("permission"),
        workdir: said("workdir"),
        env: of_chat("env"),
        forked: said("forked"),
        adopted: said("adopted"),
        ai: began.get("ai") == Some(&Value::Bool(true)),
    })
}

/// `str(value)`.
fn said_whole(said: &Value) -> String {
    match said {
        Value::String(one) => one.clone(),
        one => super::json::repr(one),
    }
}

/// An `-e` kept from before an `@` was before a runtime alone, as `-e` spells it now: beside the
/// runtimes saved here, `ssh@gpu/x` is the one called `gpu`, or else the host `ssh@[gpu]/x`.
fn respelled(places: &Places, spec: &str) -> String {
    let whole = || spec.to_owned();
    let said = spec.trim();
    let Some((driver, rest)) = said.split_once('@').filter(|one| !one.0.contains('/')) else {
        return whole();
    };
    let (driver, cut) = (driver.trim(), rest.find('/').unwrap_or(rest.len()));
    let (runtime, workdir) = (rest[..cut].trim(), &rest[cut..]);
    if driver == LOCAL && runtime.is_empty() && !workdir.is_empty() {
        return format!("{driver}{workdir}");
    }
    let known = ["ssh", "docker", "swarm", "apple-container", "slurm"];
    if !known.contains(&driver) || runtime.is_empty() || runtime.starts_with('[') {
        return whole();
    }
    // One whose name no runtime may have is none.
    let plain = |one: char| one.is_ascii_alphanumeric() || "._-".contains(one);
    let named =
        runtime.chars().all(plain) && runtime.starts_with(|one: char| one.is_alphanumeric());
    let saved = named && {
        let held = read_settings_json(&places.settings_toml()).unwrap_or_default();
        let held = effective_machines(&held);
        let one = held.get(driver).and_then(|all| all.get(runtime));
        one.is_some_and(Value::is_object)
    };
    match driver {
        _ if saved => whole(),
        "ssh" => format!("{driver}@[{runtime}]{workdir}"),
        _ if runtime == LOCAL => format!("{driver}{workdir}"),
        _ => whole(),
    }
}

/// Whether migration copied this run as history, which is never gone on from.
pub fn historical(at: &Path) -> bool {
    record(&journal(at)).is_ok_and(|read| read.events.iter().any(|one| is(one, MIGRATED)))
}

#[cfg(test)]
mod tests {
    use proptest::prelude::*;

    use super::super::spend::owed;
    use super::*;

    fn line() -> impl Strategy<Value = Value> {
        let kinds = [
            "began", "set", "opened", "called", "returned", "ended", "backed", "imported",
            "reopened", "usage", "usage", "spending", "spending", "spending", "held", "unsaid",
        ];
        (prop::sample::select(kinds.to_vec()), 0..4_u32, 0..60_u32).prop_map(|(kind, k, at)| {
            let mut one = json!({
                "event": kind, "at": format!("2026-01-01T00:00:{at:02}Z"), "epic": "epic.g_1.jsonl",
                "title": format!("t{k}"), "to": format!("r{k}"), "how": "done", "seconds": k,
            });
            match k {
                0 => {}
                1 => one["accounted_cost"] = json!(1.5),
                _ => one["cost"] = json!(k),
            }
            one
        })
    }

    proptest! {
        #![proptest_config(ProptestConfig::with_cases(400))]

        /// What a record is read to say, as it is gone over, is what every line of it says.
        #[test]
        fn a_record_gone_over_says_what_all_its_lines_do(
            all in prop::collection::vec(line(), 0..24), begins in any::<bool>(), half in any::<bool>(),
        ) {
            let began = json!({"event": "began", "at": "2026-01-01T00:00:00Z", "flow": "f"});
            let all = begins.then_some(began).into_iter().chain(all);
            let mut data: String = all.map(|one| format!("{one}\n")).collect();
            if half {
                data += "{\"event\": \"ended\"";
            }
            let every = framed(data.as_bytes()).0;
            let read = Record::of(data.as_bytes()).unwrap();
            prop_assert_eq!(read.lined, Lined { whole: true, half });
            prop_assert_eq!(read.events.first(), every.first());
            prop_assert_eq!(owed(&read.events), owed(&every));
            let updated = text(every.last().and_then(|one| one.get("at")));
            let every = Record { events: every, updated, lined: read.lined };
            let at = Path::new("/nowhere/20260101T000000.000Z-abcdef");
            let told = |read: &Record| told_by(at, read, &str::to_owned);
            prop_assert_eq!(told(&read), told(&every));
            let whole = |read: Record| read.whole().map(|_| ());
            prop_assert_eq!(whole(read), whole(every));
        }
    }
}

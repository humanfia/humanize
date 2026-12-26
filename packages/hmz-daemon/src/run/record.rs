//! An epic's record and its saved progress, read strictly: what cannot be told is never read as
//! nothing there.

use std::collections::HashMap;
use std::fs::File;
use std::io::{self, BufRead, BufReader, ErrorKind};
use std::path::{Path, PathBuf};

use hmz_wire::pyjson::{quoted, repr};
use serde_json::{Map, Value, json};

/// One line of a record.
pub type Line = Map<String, Value>;

/// The record of an epic, in its directory.
pub const JOURNAL: &str = "epic.jsonl";
/// What a flow that can be picked up saved of its progress.
pub const RESUME: &str = "resume.jsonl";
/// What that is put aside as once a run could not write all it had to into it.
pub const LOST: &str = "resume.lost";
/// The event at the end of a run copied as history.
pub const MIGRATED: &str = "migrated";

/// The lines of a file of JSON lines, and whether every one of them was an object. A last line
/// without its newline is no line, nor is an empty one.
pub fn framed(data: &[u8]) -> (Vec<Line>, bool) {
    let end = data.iter().rposition(|one| *one == b'\n').unwrap_or(0);
    let (mut held, mut whole) = (Vec::new(), true);
    let lines = data[..end].split(|one| *one == b'\n');
    for line in lines.filter(|one| !one.is_empty()) {
        match serde_json::from_slice::<Line>(line) {
            Ok(said) => held.push(said),
            Err(_) => whole = false,
        }
    }
    (held, whole)
}

pub fn is(line: &Line, event: &str) -> bool {
    line.get("event").and_then(Value::as_str) == Some(event)
}

/// A record's lines: whole, and beginning with its `began`; or none for a record nothing was
/// written to. Otherwise, why it cannot be read.
pub fn recorded(data: &[u8]) -> Result<Vec<Line>, &'static str> {
    if data.iter().all(|one| *one == b'\n') {
        return Ok(Vec::new());
    }
    let (events, whole) = framed(data);
    if !whole {
        return Err("it is not whole");
    }
    if !events.first().is_some_and(|one| is(one, "began")) {
        return Err("it does not say it began");
    }
    if events[1..].iter().any(|one| is(one, "began")) {
        return Err("it says it began more than once");
    }
    Ok(events)
}

/// A record there and not read now: what the system said of it, or what is wrong with it.
pub fn why(error: &io::Error) -> String {
    match error.raw_os_error() {
        Some(code) => {
            let said = io::Error::from_raw_os_error(code).to_string();
            let cut = said.find(" (os error").unwrap_or(said.len());
            said[..cut].to_owned()
        }
        None => error.to_string(),
    }
}

/// An epic's first line, which its `began` is; None for a directory that holds no epic.
pub fn first(epic: &Path) -> io::Result<Option<Line>> {
    let mut reading = match File::open(epic.join(JOURNAL)) {
        Err(why) if matches!(why.kind(), ErrorKind::NotFound | ErrorKind::NotADirectory) => {
            return Ok(None);
        }
        file => BufReader::new(file?),
    };
    let mut line = Vec::new();
    loop {
        line.clear();
        if reading.read_until(b'\n', &mut line)? == 0 {
            return Ok(None);
        }
        if line != b"\n" {
            break;
        }
    }
    let said = line
        .strip_suffix(b"\n")
        .and_then(|one| serde_json::from_slice(one).ok());
    said.filter(|one| is(one, "began"))
        .map(Some)
        .ok_or_else(|| {
            io::Error::new(
                ErrorKind::InvalidData,
                "its record does not begin as an epic's does",
            )
        })
}

/// An epic's name as a record says one, or "" for what is not one directory's plain name.
pub fn named(said: Option<&Value>) -> &str {
    let said = said.and_then(Value::as_str).unwrap_or("");
    let printed = |one: char| !quoted(&one.to_string()).starts_with("'\\");
    if said.starts_with('.') || !said.chars().all(|one| !"/\\".contains(one) && printed(one)) {
        return "";
    }
    said
}

/// The epics kept in a directory, by name: a name with a dot is none, the directory one is made in
/// before it is put in place among them.
pub fn beside(kept: &Path) -> io::Result<Vec<PathBuf>> {
    let mut all = Vec::new();
    for one in std::fs::read_dir(kept)? {
        let one = one?;
        if !one.file_name().to_string_lossy().starts_with('.') {
            all.push(one.path());
        }
    }
    all.sort();
    Ok(all)
}

pub fn name(epic: &Path) -> String {
    epic.file_name()
        .unwrap_or_default()
        .to_string_lossy()
        .into_owned()
}

// ------------------------------------------------------------------------------ saved progress

/// The flow calls of a saved journal, as a run going on from it matches its own against them.
#[derive(Default)]
struct Calls {
    root: bool,
    /// Every call by its id.
    known: std::collections::HashSet<i128>,
    /// How many calls were made under each parent with each digest.
    under: HashMap<(i128, String), i128>,
}

/// Whether saved progress holds the call at the top, which a run that saved none does not; or what
/// is wrong with it. Every line has to be a record that can be replayed.
pub fn replayable(journal: &[u8]) -> Result<bool, String> {
    let (records, whole) = framed(journal);
    if !whole {
        return Err("a line is not a record".to_owned());
    }
    let Some((first, rest)) = records.split_first() else {
        return Ok(false);
    };
    if json!(first) != json!({"t": "journal", "v": 1}) {
        return Err("it does not begin as a journal of version 1 does".to_owned());
    }
    let mut calls = Calls::default();
    for (at, said) in rest.iter().enumerate() {
        calls.replays(said).map_err(|why| {
            let kind = short(said.get("t").unwrap_or(&Value::Null));
            format!(
                "record {} ({kind}) is no record replay takes ({why})",
                at + 1
            )
        })?;
    }
    Ok(calls.root)
}

impl Calls {
    fn replays(&mut self, said: &Line) -> Result<(), String> {
        let kind = said.get("t").and_then(Value::as_str).unwrap_or("");
        if kind == "call" {
            let id = number(said, "id", 1)?;
            let parent = number(said, "parent", 0)?;
            let digest = text(said, "digest")?.to_owned();
            let seq = number(said, "seq", 0)?;
            if said.contains_key("ref") {
                text(said, "ref")?;
            }
            let before = self.under.entry((parent, digest)).or_default();
            let known = parent == 0 || self.known.contains(&parent);
            if !known || (parent == 0 && self.root) || seq != *before || !self.known.insert(id) {
                return Err("a call no run makes".to_owned());
            }
            *before += 1;
            self.root |= parent == 0;
            return Ok(());
        }
        let noted: &[&str] = match kind {
            "set" | "del" | "end" => &[],
            "session" => &["role", "harness", "model", "session"],
            "tmp" => &["env", "kind", "name", "chain", "workdir"],
            _ => return Err("a record of no kind a run writes down".to_owned()),
        };
        if !self.known.contains(&number(said, "id", 1)?) {
            return Err("a record of a call never made".to_owned());
        }
        match kind {
            "set" | "del" => {
                text(said, "key")?;
                if kind == "set" && !said.contains_key("value") {
                    return Err(quoted("value"));
                }
            }
            "end" => match said.get("ok") {
                None | Some(Value::Bool(_)) => {}
                Some(one) => return Err(format!("{} is no truth value", short(one))),
            },
            _ => {
                for name in noted {
                    if said.get(*name).is_some_and(|one| !one.is_null()) {
                        text(said, name)?;
                    }
                }
            }
        }
        Ok(())
    }
}

fn number(said: &Line, name: &str, least: i128) -> Result<i128, String> {
    let value = said.get(name).ok_or_else(|| quoted(name))?;
    let read = value.as_number().filter(|one| !one.is_f64());
    let read = read.and_then(serde_json::Number::as_i128);
    let read = read.ok_or_else(|| format!("{} is no integer", short(value)))?;
    if read < least {
        return Err(format!("{read} is below {least}"));
    }
    Ok(read)
}

fn text<'a>(said: &'a Line, name: &str) -> Result<&'a str, String> {
    let value = said.get(name).ok_or_else(|| quoted(name))?;
    let read = value.as_str();
    read.ok_or_else(|| format!("{} is no string", short(value)))
}

/// A value as Python writes it, cut to a glance: what a flow kept is never said whole.
fn short(value: &Value) -> String {
    match value {
        Value::Null => "None".to_owned(),
        Value::Bool(one) => if *one { "True" } else { "False" }.to_owned(),
        Value::Number(one) if one.is_f64() => repr(one.as_f64().unwrap_or_default()),
        Value::Number(one) => one.to_string(),
        Value::String(one) => {
            const MOST: usize = 30;
            let chars: Vec<char> = one.chars().collect();
            let said = quoted(&chars.iter().take(MOST).collect::<String>());
            if chars.len() <= MOST && said.chars().count() <= MOST {
                return said;
            }
            let (head, tail) = ((MOST - 3) / 2, MOST - 3 - (MOST - 3) / 2);
            let ends = chars[..head.min(chars.len())].iter();
            let ends = ends.chain(&chars[chars.len().saturating_sub(tail)..]);
            let said: Vec<char> = quoted(&ends.collect::<String>()).chars().collect();
            let (head, tail) = (&said[..head], &said[said.len() - tail..]);
            head.iter().chain(&['.'; 3]).chain(tail).collect()
        }
        Value::Array(all) => {
            let mut said: Vec<String> = all.iter().take(6).map(short).collect();
            if all.len() > 6 {
                said.push("...".to_owned());
            }
            format!("[{}]", said.join(", "))
        }
        Value::Object(all) => {
            let mut names: Vec<&String> = all.keys().collect();
            names.sort();
            let one = |name: &&String| format!("{}: {}", quoted(name), short(&all[name.as_str()]));
            let mut said: Vec<String> = names.iter().take(4).map(one).collect();
            if all.len() > 4 {
                said.push("...".to_owned());
            }
            format!("{{{}}}", said.join(", "))
        }
    }
}

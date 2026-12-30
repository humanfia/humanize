//! What a resumable run's journal, `resume.jsonl`, holds: read one way by the engine that goes on
//! from it and by whatever asks whether it can be. And how any file of JSON lines is read.

use std::collections::HashMap;
use std::fs::File;
use std::io::{self, BufRead, BufReader, ErrorKind};
use std::path::Path;

use crate::wire::pyjson::quoted;
use serde_json::{Map, Value};

use super::RESUME;
use super::files::strerror;
use super::json::{loads, object, short, written};
use super::reading::record;
use super::spend::says;

/// The journal's first line, which says its format.
pub const HEADER: &[u8] = b"{\"t\":\"journal\",\"v\":1}\n";
/// What a journal is put aside as once a run could not write all it had to into it.
pub const LOST: &str = "resume.lost";

/// How a file of JSON lines was found to be.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub(super) struct Lined {
    /// Whether every complete line was an object.
    pub whole: bool,
    /// Whether it ends in a line half written.
    pub half: bool,
}

/// Goes over the lines of a file of JSON lines, `each` given one and the text it is.
///
/// One at a time is held, however long the file: an allocator may keep for good all that it once
/// gave for a record held whole, which is many times what the record takes on a disk.
///
/// A last line without its newline is what a process was writing as it went, and is no line; nor
/// is an empty one.
pub(super) fn lines(
    mut from: impl BufRead,
    mut each: impl FnMut(Map<String, Value>, &[u8]),
) -> io::Result<Lined> {
    let mut whole = true;
    let mut line = Vec::new();
    loop {
        line.clear();
        from.read_until(b'\n', &mut line)?;
        let Some(said) = line.strip_suffix(b"\n") else {
            let half = !line.is_empty();
            return Ok(Lined { whole, half });
        };
        if said.is_empty() {
            continue;
        }
        match object(said) {
            Some(one) => each(one, said),
            None => whole = false,
        }
    }
}

/// The lines of a file of JSON lines, and whether every complete one was an object.
pub fn framed(data: &[u8]) -> (Vec<Map<String, Value>>, bool) {
    let mut held = Vec::new();
    let lined = lines(data, |said, _| held.push(said));
    (held, lined.is_ok_and(|one| one.whole))
}

/// What a call kept, key by key in the order it was kept, each value in the text it was written
/// in: JSON as Python writes it, which may be no JSON to anything else.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct State(Map<String, Value>);

impl State {
    pub fn is_empty(&self) -> bool {
        self.0.is_empty()
    }

    pub fn iter(&self) -> impl Iterator<Item = (&str, &str)> {
        let all = self.0.iter();
        all.map(|(key, said)| (key.as_str(), said.as_str().unwrap_or_default()))
    }

    /// The values themselves, a number that is none of JSON's as the word for it.
    pub fn read(&self) -> Map<String, Value> {
        let all = self.iter();
        all.map(|(key, said)| {
            (
                key.to_owned(),
                loads(said.as_bytes()).unwrap_or(Value::Null),
            )
        })
        .collect()
    }
}

/// One call as a journal left it.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Call {
    pub id: u64,
    pub parent: u64,
    pub digest: String,
    pub seq: u64,
    pub flow: String,
    pub state: State,
    /// Whether it returned, once it ended.
    pub ended: Option<bool>,
    /// Its `session` and `tmp` records, as they are.
    pub extra: Vec<Map<String, Value>>,
}

/// What an earlier run left in its journal.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Past {
    /// The call at the top, or None for a run that saved no progress.
    pub root: Option<u64>,
    /// In the order they were made.
    pub calls: Vec<Call>,
    at: HashMap<u64, usize>,
    under: HashMap<(u64, String), HashMap<u64, u64>>,
}

impl Past {
    pub fn call(&self, id: u64) -> Option<&Call> {
        self.at.get(&id).map(|at| &self.calls[*at])
    }

    /// The first id after those of the earlier run's calls. None where no id is left.
    pub fn next_id(&self) -> Option<u64> {
        self.at
            .keys()
            .max()
            .map_or(Some(1), |most| most.checked_add(1))
    }

    /// The earlier call under `parent` with this digest, the `seq`th of them, if there was one.
    pub fn claim(&self, parent: u64, digest: &str, seq: u64) -> Option<&Call> {
        let found = self.under.get(&(parent, digest.to_owned()))?;
        self.call(*found.get(&seq)?)
    }

    /// Replays one record onto what the records before it held, or says why it cannot be.
    fn replays(
        &mut self,
        said: &Map<String, Value>,
        line: &[u8],
        strict: bool,
    ) -> Result<(), String> {
        let has = |name: &str| said.get(name).ok_or_else(|| quoted(name));
        let kind = said.get("t").and_then(Value::as_str).unwrap_or("");
        if kind == "call" {
            let made = Call {
                id: number(has("id")?, 1)?,
                parent: number(has("parent")?, 0)?,
                digest: string(has("digest")?)?,
                seq: number(has("seq")?, 0)?,
                flow: said.get("ref").map_or(Ok(String::new()), string)?,
                ..Call::default()
            };
            let alike = (made.parent, made.digest.clone());
            let before = self.under.get(&alike).map_or(0, HashMap::len) as u64;
            if strict
                && (self.at.contains_key(&made.id)
                    || made.parent != 0 && !self.at.contains_key(&made.parent)
                    || made.parent == 0 && self.root.is_some()
                    || made.seq != before)
            {
                return Err("a call no run makes".to_owned());
            }
            self.under
                .entry(alike)
                .or_default()
                .insert(made.seq, made.id);
            if made.parent == 0 && self.root.is_none() {
                self.root = Some(made.id);
            }
            match self.at.get(&made.id) {
                Some(at) => self.calls[*at] = made,
                None => {
                    self.at.insert(made.id, self.calls.len());
                    self.calls.push(made);
                }
            }
            return Ok(());
        }
        let noted: &[&str] = match kind {
            "session" => &["role", "harness", "model", "session"],
            "tmp" => &["env", "kind", "name", "chain", "workdir"],
            "set" | "del" | "end" => &[],
            _ => return Err("a record of no kind a run writes down".to_owned()),
        };
        let Some(at) = self.at.get(&number(has("id")?, 1)?) else {
            let why = Err("a record of a call never made".to_owned());
            return if strict { why } else { Ok(()) };
        };
        let kept = &mut self.calls[*at];
        match kind {
            "set" => {
                let key = has("key").and_then(string);
                // Python looks the value up before the key it is kept under.
                has("value")?;
                let value = written(line, "value").unwrap_or("null").to_owned();
                kept.state.0.insert(key?, value.into());
            }
            "del" => {
                kept.state.0.shift_remove(&string(has("key")?)?);
            }
            "end" => match said.get("ok") {
                None => kept.ended = Some(true),
                Some(Value::Bool(ok)) => kept.ended = Some(*ok),
                Some(other) => return Err(format!("{} is no truth value", short(other))),
            },
            _ => {
                for name in noted {
                    if let Some(one) = said.get(*name).filter(|one| !one.is_null()) {
                        string(one)?;
                    }
                }
                kept.extra.push(said.clone());
            }
        }
        Ok(())
    }
}

fn number(said: &Value, least: u64) -> Result<u64, String> {
    if !said.is_i64() && !said.is_u64() {
        return Err(format!("{} is no integer", short(said)));
    }
    let number = said.as_u64().filter(|one| *one >= least);
    number.ok_or_else(|| format!("{said} is below {least}"))
}

fn string(said: &Value) -> Result<String, String> {
    let text = said.as_str().map(str::to_owned);
    text.ok_or_else(|| format!("{} is no string", short(said)))
}

/// What a journal holds as far as it can be read: what replay cannot take is passed over.
pub fn replayed(journal: impl BufRead) -> io::Result<Past> {
    let mut past = Past::default();
    let mut begins = true;
    lines(journal, |said, line| {
        if !std::mem::take(&mut begins) || !headed(&said, false) {
            let _ = past.replays(&said, line, false);
        }
    })?;
    Ok(past)
}

/// A journal a run picking it up goes on from, or why it cannot: every line one replay takes, the
/// first the header of the version this reads. One with no line at all saved nothing.
pub fn replayable(journal: &[u8]) -> Result<Past, String> {
    let read = replays(journal).map_err(|why| strerror(&why))?;
    read.map(|(past, _)| past)
}

/// As [`replayable`], and whether the journal holds a line, of one read as it is replayed.
pub(super) fn replays(journal: impl BufRead) -> io::Result<Result<(Past, bool), String>> {
    let mut past = Past::default();
    let mut read = 0_usize;
    let mut why_not = None;
    let lined = lines(journal, |said, line| {
        read += 1;
        if why_not.is_some() {
            return;
        }
        if read == 1 {
            if !headed(&said, true) {
                why_not = Some("it does not begin as a journal of version 1 does".to_owned());
            }
        } else if let Err(why) = past.replays(&said, line, true) {
            let kind = short(said.get("t").unwrap_or(&Value::Null));
            // Named by where it is and what kind it is: what a flow kept is never said.
            why_not = Some(format!(
                "record {} ({kind}) is no record replay takes ({why})",
                read - 1
            ));
        }
    })?;
    if !lined.whole {
        return Ok(Err("a line is not a record".to_owned()));
    }
    Ok(why_not.map_or(Ok((past, read > 0)), Err))
}

/// What a resumable flow kept in one epic, key by key, as its run left it: `flow` by its
/// canonical reference, as of the last call of it, or "" for the flow the epic is of.
///
/// An error, in words, for what it kept that cannot be told: a journal that cannot be read whole,
/// or one not there, or with no line, of an epic that keeps one from its start.
pub fn state(epic: &Path, flow: &str) -> Result<State, String> {
    let name = super::name_of(epic);
    let keeps = || {
        let said = record(&super::journal(epic)).map_err(|why| strerror(&why))?;
        let said = said.whole();
        let said = said.map_err(|why| format!("{name}'s record cannot be read ({why})"))?;
        Ok(said
            .events
            .first()
            .is_some_and(|one| says(one, "resumable")))
    };
    let read = |journal| replays(BufReader::new(journal));
    let read = match File::open(epic.join(RESUME)) {
        Err(why) if why.kind() == ErrorKind::NotFound => {
            let lost = format!("{name} keeps no {RESUME}, which its flow keeps");
            return keeps().and_then(|keeps: bool| {
                if keeps {
                    Err(lost)
                } else {
                    Ok(State::default())
                }
            });
        }
        journal => journal.and_then(read).map_err(|why| strerror(&why))?,
    };
    let (past, holds) =
        read.map_err(|why| format!("{name}'s {RESUME} cannot be read whole ({why})"))?;
    if !holds && keeps()? {
        return Err(format!("{name}'s {RESUME} holds no line"));
    }
    Ok(kept(&past, flow))
}

/// As [`state`], as far as the journal can be read.
pub fn state_some(epic: &Path, flow: &str) -> State {
    let journal = File::open(epic.join(RESUME)).map(BufReader::new);
    kept(&journal.and_then(replayed).unwrap_or_default(), flow)
}

fn kept(past: &Past, flow: &str) -> State {
    let call = if flow.is_empty() {
        past.root.and_then(|root| past.call(root))
    } else {
        past.calls.iter().rev().find(|one| one.flow == flow)
    };
    call.map(|one| one.state.clone()).unwrap_or_default()
}

fn headed(said: &Map<String, Value>, strict: bool) -> bool {
    let version = said.get("v");
    said.len() == 2
        && said.get("t").and_then(Value::as_str) == Some("journal")
        && match version {
            Some(Value::Bool(one)) => *one && !strict,
            Some(Value::Number(one)) if one.is_f64() => one.as_f64() == Some(1.0) && !strict,
            Some(one) => one.as_u64() == Some(1),
            None => false,
        }
}

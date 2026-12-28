//! Blobs: a string or JSON value too large for its line, kept by the daemon's side and named by
//! `{"$blob": {id, size, sha256}}` in its place.

use std::collections::{BTreeMap, HashMap};
use std::sync::{Mutex, MutexGuard, PoisonError};

use base64::{Engine, engine::general_purpose::STANDARD};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

use crate::fault::{Fault, code};
use crate::line;
use crate::shape::{Shape, Stands};

/// The one key of what stands in a blob's place.
pub const KEY: &str = "$blob";

/// How the text of a blob that stands for a value which is no string is written.
pub type Dumps = fn(&Value) -> String;

struct Held {
    size: u64,
    sha256: String,
    data: Vec<u8>,
    /// Where each piece written begins and ends, those that touch taken as one.
    pieces: BTreeMap<u64, u64>,
}

impl Held {
    fn is_whole(&self) -> bool {
        self.size == 0 || self.pieces.get(&0) == Some(&self.size)
    }
}

/// The blobs of one process, whichever side of its conversation made them.
pub struct Blobs {
    held: Mutex<HashMap<String, Held>>,
    /// The most bytes one process may have kept at once.
    most: u64,
}

fn conflict(said: impl Into<String>) -> Fault {
    Fault::of(code::CONFLICT, "Conflict", said)
}

fn hash(data: &[u8]) -> String {
    hex::encode(Sha256::digest(data))
}

/// The ids of every blob named within a message, to let go of once it has been read.
pub fn names(value: &Value) -> Vec<String> {
    match value {
        _ if named(value).is_some() => {
            let id = value[KEY]["id"].as_str();
            id.map(str::to_owned).into_iter().collect()
        }
        Value::Array(items) => items.iter().flat_map(names).collect(),
        Value::Object(members) => members.values().flat_map(names).collect(),
        _ => Vec::new(),
    }
}

/// Whether a value is a blob's name.
fn named(value: &Value) -> Option<&Value> {
    let members = value.as_object().filter(|members| members.len() == 1)?;
    members.get(KEY)
}

impl Blobs {
    pub fn new(most: u64) -> Self {
        Self {
            held: Mutex::default(),
            most,
        }
    }

    fn lock(&self) -> MutexGuard<'_, HashMap<String, Held>> {
        self.held.lock().unwrap_or_else(PoisonError::into_inner)
    }

    fn admit(&self, held: &HashMap<String, Held>, size: u64) -> bool {
        let sum: u64 = held.values().map(|one| one.size).sum();
        sum.checked_add(size).is_some_and(|all| all <= self.most)
    }

    /// `blob.create`: a new blob of a size and hash, nothing of it written yet.
    pub fn create(&self, size: u64, sha256: &str) -> Result<String, Fault> {
        let mut held = self.lock();
        if !self.admit(&held, size) {
            let said = format!("A blob of {size} bytes is more than is kept here.");
            return Err(Fault::of(code::TOO_LARGE, "TooLarge", said));
        }
        let id = hex::encode(rand::random::<[u8; 16]>());
        held.insert(
            id.clone(),
            Held {
                size,
                sha256: sha256.to_owned(),
                data: Vec::new(),
                pieces: BTreeMap::new(),
            },
        );
        Ok(id)
    }

    /// `blob.write`: a piece, in any order, over none written before.
    pub fn write(&self, id: &str, offset: u64, data: &str) -> Result<(), Fault> {
        let data = STANDARD
            .decode(data)
            .map_err(|_| Fault::of(code::INVALID_PARAMS, "InvalidParams", "data is no base64."))?;
        let mut held = self.lock();
        let one = held.get_mut(id).ok_or_else(|| missing(id))?;
        let end = offset.checked_add(data.len() as u64);
        let Some(end) = end.filter(|end| *end <= one.size) else {
            return Err(conflict(format!("Blob {id} is {} bytes long.", one.size)));
        };
        if data.is_empty() {
            return Ok(());
        }
        let before = one
            .pieces
            .range(..end)
            .next_back()
            .map(|(at, to)| (*at, *to));
        if before.is_some_and(|(_, to)| to > offset) {
            return Err(conflict(format!(
                "Blob {id} is written at {offset} already."
            )));
        }
        // No larger than what was admitted, which `size` was counted for.
        let (from, to) = (offset as usize, end as usize);
        if one.data.len() < to {
            one.data.resize(to, 0);
        }
        one.data[from..to].copy_from_slice(&data);
        let begins = match before {
            Some((at, to)) if to == offset => at,
            _ => offset,
        };
        let ends = one.pieces.remove(&end).unwrap_or(end);
        one.pieces.insert(begins, ends);
        Ok(())
    }

    /// `blob.read`: up to `length` bytes from `offset`, in base64.
    pub fn read(&self, id: &str, offset: u64, length: u64) -> Result<String, Fault> {
        let held = self.lock();
        let one = held.get(id).ok_or_else(|| missing(id))?;
        whole(id, one)?;
        let from = usize::try_from(offset)
            .unwrap_or(usize::MAX)
            .min(one.data.len());
        let to = from
            .saturating_add(usize::try_from(length).unwrap_or(usize::MAX))
            .min(one.data.len());
        Ok(STANDARD.encode(&one.data[from..to]))
    }

    /// `blob.close`: lets a blob go. One there is none of is let go of already.
    pub fn close(&self, id: &str) {
        self.lock().remove(id);
    }

    /// Keeps bytes of this side's own, and answers what stands in their place.
    pub fn keep(&self, data: Vec<u8>) -> Value {
        let id = hex::encode(rand::random::<[u8; 16]>());
        let (size, sha256) = (data.len() as u64, hash(&data));
        let name = json!({ KEY: {"id": id, "size": size, "sha256": sha256} });
        let pieces = BTreeMap::from([(0, size)]);
        let held = Held {
            size,
            sha256,
            data,
            pieces,
        };
        self.lock().insert(id, held);
        name
    }

    /// The bytes a blob's name stands for.
    pub fn bytes(&self, name: &Value) -> Result<Vec<u8>, Fault> {
        let id = name.get("id").and_then(Value::as_str).unwrap_or("");
        let held = self.lock();
        let one = held.get(id).ok_or_else(|| missing(id))?;
        whole(id, one)?;
        if name.get("sha256").and_then(Value::as_str) != Some(&one.sha256)
            || name.get("size").and_then(Value::as_u64) != Some(one.size)
        {
            return Err(conflict(format!("Blob {id} is not as it is named.")));
        }
        Ok(one.data.clone())
    }

    /// Puts back every blob within a value of a shape: `params`, a `result` or an `error.data`.
    ///
    /// What a blob holds is not searched for further ones. One where the contract knows of no
    /// shape is read as the list or object its text is JSON of, or else as text.
    pub fn restore(&self, value: &mut Value, shape: Shape<'_>) -> Result<(), Fault> {
        self.restores(value, shape, false)
    }

    fn restores(&self, value: &mut Value, shape: Shape<'_>, within: bool) -> Result<(), Fault> {
        let stands = if within { Stands::Free } else { shape.stands() };
        if let Some(name) = named(value) {
            let data = self.bytes(name)?;
            let unread = |why: &dyn std::fmt::Display| {
                Fault::of(
                    code::INVALID_PARAMS,
                    "InvalidParams",
                    format!("A blob does not hold what stands there: {why}."),
                )
            };
            *value = match stands {
                Stands::Bytes => Value::String(STANDARD.encode(data)),
                Stands::Text => Value::String(String::from_utf8(data).map_err(|why| unread(&why))?),
                Stands::Free if within => {
                    let text = String::from_utf8(data).map_err(|why| unread(&why))?;
                    match serde_json::from_str(&text) {
                        Ok(held @ (Value::Array(_) | Value::Object(_))) => held,
                        _ => Value::String(text),
                    }
                }
                _ => serde_json::from_slice(&data).map_err(|why| unread(&why))?,
            };
            return Ok(());
        }
        let within = stands == Stands::Free;
        match value {
            Value::Array(items) => {
                let shape = shape.item();
                items
                    .iter_mut()
                    .try_for_each(|item| self.restores(item, shape, within))
            }
            Value::Object(members) => members
                .iter_mut()
                .try_for_each(|(key, member)| self.restores(member, shape.member(key), within)),
            _ => Ok(()),
        }
    }

    /// Makes a value of a shape fit `room` bytes of a line, its largest parts moved into blobs
    /// first, and has one of the flow's own that looks like a blob's name go as one. Many small
    /// parts go together, as the list or object that holds them.
    ///
    /// The value itself is never moved, being no string or JSON value within a message but a
    /// part of it. Answers the ids it made, for whoever lets go of them later.
    pub fn fit(
        &self,
        value: &mut Value,
        shape: Shape<'_>,
        room: usize,
        dumps: Dumps,
    ) -> Vec<String> {
        let mut made = Vec::new();
        self.guard(value, shape, true, dumps, &mut made);
        loop {
            let over = line::size(value).saturating_sub(room);
            if over == 0 {
                return made;
            }
            let Some((path, stands)) = largest(value, shape, over) else {
                return made;
            };
            let (mut at, mut within) = (&mut *value, shape);
            for step in &path {
                (at, within) = match at {
                    Value::Array(items) => {
                        let at = step.parse::<usize>().expect("an index");
                        (&mut items[at], within.item())
                    }
                    other => (&mut other[step.as_str()], within.member(step)),
                };
            }
            // Nobody searches what a blob holds for others.
            let moved = names(at);
            if !moved.is_empty() {
                if self.restores(at, within, false).is_err() {
                    return made;
                }
                made.retain(|id| !moved.contains(id));
                moved.iter().for_each(|id| self.close(id));
            }
            self.moves(at, stands, dumps, &mut made);
        }
    }

    fn moves(&self, value: &mut Value, stands: Stands, dumps: Dumps, made: &mut Vec<String>) {
        let data = match (&mut *value, stands) {
            (Value::String(text), Stands::Text) => std::mem::take(text).into_bytes(),
            // Said in base64 that is none, it is the receiver's to refuse.
            (Value::String(text), Stands::Bytes) => match STANDARD.decode(&*text) {
                Ok(data) => data,
                Err(_) => return,
            },
            (other, _) => dumps(other).into_bytes(),
        };
        let name = self.keep(data);
        made.push(name[KEY]["id"].as_str().unwrap_or("").to_owned());
        *value = name;
    }

    /// Moves every value of no stated shape that a blob's name could be read in.
    fn guard(
        &self,
        value: &mut Value,
        shape: Shape<'_>,
        top: bool,
        dumps: Dumps,
        made: &mut Vec<String>,
    ) {
        if !top && shape.stands() == Stands::Free {
            if holds_name(value) {
                self.moves(value, Stands::Free, dumps, made);
            }
            return;
        }
        match value {
            Value::Array(items) => {
                for item in items {
                    self.guard(item, shape.item(), false, dumps, made);
                }
            }
            Value::Object(members) => {
                for (key, member) in members {
                    self.guard(member, shape.member(key), false, dumps, made);
                }
            }
            _ => {}
        }
    }
}

fn holds_name(value: &Value) -> bool {
    named(value).is_some()
        || match value {
            Value::Array(items) => items.iter().any(holds_name),
            Value::Object(members) => members.values().any(holds_name),
            _ => false,
        }
}

fn missing(id: &str) -> Fault {
    Fault::of(
        code::NOT_FOUND,
        "NotFound",
        format!("There is no blob {id}."),
    )
}

fn whole(id: &str, one: &Held) -> Result<(), Fault> {
    if !one.is_whole() {
        return Err(conflict(format!("Blob {id} is not whole.")));
    }
    if hash(&one.data) != one.sha256 {
        return Err(conflict(format!("Blob {id} is not what its hash says.")));
    }
    Ok(())
}

/// What a name in a blob's place takes up in a line, about: moving less than it gains nothing.
const NAME: usize = 160;

/// How many of the largest parts, about, may be moved one by one to make a value fit.
const APART: usize = 16;

type Found = Option<(usize, Vec<String>, Stands)>;

/// The part worth moving first of a value `over` bytes too large: the largest string or value of
/// no stated shape or, where that is a small part of what has to go, the largest list or object.
fn largest(value: &Value, shape: Shape<'_>, over: usize) -> Option<(Vec<String>, Stands)> {
    let (mut leaves, mut others): (Found, Found) = (None, None);
    measure(value, shape, &mut Vec::new(), &mut leaves, &mut others);
    let small = leaves.as_ref().is_none_or(|one| one.0 * APART < over);
    let (_, path, stands) = if small { others.or(leaves) } else { leaves }?;
    Some((path, stands))
}

fn measure(
    value: &Value,
    shape: Shape<'_>,
    path: &mut Vec<String>,
    leaves: &mut Found,
    others: &mut Found,
) -> usize {
    if named(value).is_some() {
        return NAME;
    }
    let stands = shape.stands();
    let keeps = |best: &mut Found, size: usize, path: &[String]| {
        let more = best.as_ref().is_none_or(|held| size > held.0);
        // What a contract decides by is never moved, nor is the whole of what is said.
        let moved = !path.is_empty() && path != ["kind"];
        if size > NAME && more && moved {
            *best = Some((size, path.to_vec(), stands));
        }
    };
    let size = match value {
        Value::Array(items) if stands != Stands::Free || path.is_empty() => {
            let mut size = 2;
            for (at, item) in items.iter().enumerate() {
                path.push(at.to_string());
                size += 1 + measure(item, shape.item(), path, leaves, others);
                path.pop();
            }
            size
        }
        Value::Object(members) if stands != Stands::Free || path.is_empty() => {
            let mut size = 2;
            for (key, member) in members {
                path.push(key.clone());
                size += key.len() + 4 + measure(member, shape.member(key), path, leaves, others);
                path.pop();
            }
            size
        }
        _ => {
            let size = line::size(value);
            keeps(leaves, size, path);
            return size;
        }
    };
    keeps(others, size, path);
    size
}

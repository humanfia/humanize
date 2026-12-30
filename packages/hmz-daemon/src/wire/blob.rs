//! Blobs: a string or JSON value too large for its line, kept by the daemon's side and named by
//! `{"$blob": {id, size, sha256}}` in its place.

use std::collections::{BTreeMap, HashMap};
use std::sync::{Mutex, MutexGuard, PoisonError};
use std::time::Duration;

use base64::{Engine, engine::general_purpose::STANDARD};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use tokio::sync::Notify;

use crate::wire::fault::{Fault, code};
use crate::wire::line;
use crate::wire::shape::{Shape, Stands};

/// The one key of what stands in a blob's place.
pub const KEY: &str = "$blob";

/// The most blobs one process may have kept at once, as even one of no bytes takes room. A line of
/// a flow's names some 450 at the very most, and both ends let go of theirs after each call.
const MOST_HELD: usize = 65_536;

/// How the text of a blob that stands for a value which is no string is written.
pub type Dumps = fn(&Value) -> String;

struct Held {
    size: u64,
    sha256: String,
    data: Vec<u8>,
    /// Where each piece written begins and ends, those that touch taken as one.
    pieces: BTreeMap<u64, u64>,
    /// Whether the bytes are what the hash says, once that was asked of all of them: nothing is
    /// written over any, so it stays so.
    sound: Option<bool>,
    /// Whether this side made it, and the other is to let go of it.
    own: bool,
}

impl Held {
    fn is_whole(&self) -> bool {
        self.size == 0 || self.pieces.get(&0) == Some(&self.size)
    }

    /// Refuses one that is not whole, or not what its hash says.
    fn checked(&mut self, id: &str) -> Result<(), Fault> {
        if !self.is_whole() {
            return Err(conflict(format!("Blob {id} is not whole.")));
        }
        let (data, sha256) = (&self.data, &self.sha256);
        if !*self.sound.get_or_insert_with(|| hash(data) == *sha256) {
            return Err(conflict(format!("Blob {id} is not what its hash says.")));
        }
        Ok(())
    }
}

/// Every blob kept, and what they come to.
#[derive(Default)]
struct Store {
    held: HashMap<String, Held>,
    /// The bytes of them all, written yet or not.
    sum: u64,
    /// The bytes of those this side made, and the other is to let go of.
    own: u64,
}

impl Store {
    fn one(&mut self, id: &str) -> Result<&mut Held, Fault> {
        self.held.get_mut(id).ok_or_else(|| missing(id))
    }

    fn puts(&mut self, one: Held) -> String {
        let id = hex::encode(rand::random::<[u8; 16]>());
        self.sum += one.size;
        if one.own {
            self.own += one.size;
        }
        self.held.insert(id.clone(), one);
        id
    }

    /// Refuses one more where there are as many as may be.
    fn has_place(&self) -> Result<(), Fault> {
        if self.held.len() < MOST_HELD {
            return Ok(());
        }
        let said = format!("There are {MOST_HELD} blobs already, which is the most kept here.");
        Err(Fault::of(code::TOO_LARGE, "TooLarge", said))
    }
}

/// What the blobs one message names came to so far, and the most they may.
struct Taken {
    sum: u64,
    most: u64,
}

impl Taken {
    fn of(most: u64) -> Self {
        Self { sum: 0, most }
    }

    /// Counts one more. The first is let by whatever its size, as this side may keep one that is
    /// larger than all it lets the other make.
    fn takes(&mut self, size: u64) -> Result<(), Fault> {
        let sum = self.sum.saturating_add(size);
        if self.sum > 0 && sum > self.most {
            let said = format!(
                "The blobs of one message are more than {} bytes.",
                self.most
            );
            return Err(Fault::of(code::TOO_LARGE, "TooLarge", said));
        }
        self.sum = sum;
        Ok(())
    }
}

/// The blobs of one process, whichever side of its conversation made them.
pub struct Blobs {
    store: Mutex<Store>,
    /// Told of each piece the other side reads of what this one made, and of all that makes room.
    read: Notify,
    /// The most bytes one process may have kept at once, and have one message name.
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
            store: Mutex::default(),
            read: Notify::new(),
            most,
        }
    }

    fn lock(&self) -> MutexGuard<'_, Store> {
        self.store.lock().unwrap_or_else(PoisonError::into_inner)
    }

    /// `blob.create`: a new blob of a size and hash, nothing of it written yet.
    pub fn create(&self, size: u64, sha256: &str) -> Result<String, Fault> {
        let mut store = self.lock();
        let sum = store.sum.checked_add(size);
        if sum.is_none_or(|sum| sum > self.most) {
            let said = format!("A blob of {size} bytes is more than is kept here.");
            return Err(Fault::of(code::TOO_LARGE, "TooLarge", said));
        }
        store.has_place()?;
        Ok(store.puts(Held {
            size,
            sha256: sha256.to_owned(),
            data: Vec::new(),
            pieces: BTreeMap::new(),
            sound: None,
            own: false,
        }))
    }

    /// `blob.write`: a piece, in any order, over none written before.
    pub fn write(&self, id: &str, offset: u64, data: &str) -> Result<(), Fault> {
        let data = STANDARD
            .decode(data)
            .map_err(|_| Fault::of(code::INVALID_PARAMS, "InvalidParams", "data is no base64."))?;
        let mut store = self.lock();
        let one = store.one(id)?;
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
        let mut store = self.lock();
        let one = store.one(id)?;
        one.checked(id)?;
        if one.own {
            self.read.notify_waiters();
        }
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
        let mut store = self.lock();
        let was_full = store.has_place().is_err();
        if let Some(one) = store.held.remove(id) {
            store.sum -= one.size;
            if one.own {
                store.own -= one.size;
            }
            if one.own || was_full {
                self.read.notify_waiters();
            }
        }
    }

    /// Refuses, as `TooLarge`, while what this side keeps and the other has yet to let go of comes
    /// to the most that may be kept.
    ///
    /// For whoever is about to do what may bring more, before it is done: [`Blobs::keep`] itself
    /// refuses nothing, since what was done cannot be told of otherwise.
    pub fn has_room(&self) -> Result<(), Fault> {
        let store = self.lock();
        store.has_place()?;
        if store.own < self.most {
            return Ok(());
        }
        let said = format!(
            "Blobs of {} bytes wait to be read and closed, and no more are kept meanwhile.",
            store.own
        );
        Err(Fault::of(code::TOO_LARGE, "TooLarge", said))
    }

    /// As [`Blobs::has_room`], once there is, waited for as long as the other side goes on reading:
    /// refused where it neither read a piece nor closed a blob for so long.
    pub async fn room(&self, patience: Duration) -> Result<(), Fault> {
        loop {
            let read = self.read.notified();
            tokio::pin!(read);
            read.as_mut().enable();
            if self.has_room().is_ok() {
                return Ok(());
            }
            if tokio::time::timeout(patience, read).await.is_err() {
                return self.has_room();
            }
        }
    }

    /// Has one of this side's own be no longer counted to what the other has to let go of, as this
    /// side does that itself.
    pub fn lends(&self, id: &str) {
        let mut store = self.lock();
        let lent = store.held.get_mut(id).filter(|one| one.own).map(|one| {
            one.own = false;
            one.size
        });
        store.own -= lent.unwrap_or(0);
        self.read.notify_waiters();
    }

    /// Keeps bytes of this side's own, and answers what stands in their place.
    pub fn keep(&self, data: Vec<u8>) -> Value {
        let (size, sha256) = (data.len() as u64, hash(&data));
        let id = self.lock().puts(Held {
            size,
            sha256: sha256.clone(),
            data,
            pieces: BTreeMap::from([(0, size)]),
            sound: Some(true),
            own: true,
        });
        json!({ KEY: {"id": id, "size": size, "sha256": sha256} })
    }

    /// The bytes a blob's name stands for.
    pub fn bytes(&self, name: &Value) -> Result<Vec<u8>, Fault> {
        self.takes(name, &mut Taken::of(u64::MAX))
    }

    /// As [`Blobs::bytes`], counted to what its message takes before it is looked at.
    fn takes(&self, name: &Value, taken: &mut Taken) -> Result<Vec<u8>, Fault> {
        let id = name.get("id").and_then(Value::as_str).unwrap_or("");
        let mut store = self.lock();
        let one = store.one(id)?;
        taken.takes(one.size)?;
        one.checked(id)?;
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
    /// shape is read as the list or object its text is JSON of, or else as text. All of them are
    /// held to what may be kept, one named twice counted twice: a short message may name a large
    /// one hundreds of times.
    pub fn restore(&self, value: &mut Value, shape: Shape<'_>) -> Result<(), Fault> {
        self.restores(value, shape, false, &mut Taken::of(self.most))
    }

    fn restores(
        &self,
        value: &mut Value,
        shape: Shape<'_>,
        within: bool,
        taken: &mut Taken,
    ) -> Result<(), Fault> {
        let stands = if within { Stands::Free } else { shape.stands() };
        if let Some(name) = named(value) {
            let data = self.takes(name, taken)?;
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
                    .try_for_each(|item| self.restores(item, shape, within, taken))
            }
            Value::Object(members) => members.iter_mut().try_for_each(|(key, member)| {
                self.restores(member, shape.member(key), within, taken)
            }),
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
                if self
                    .restores(at, within, false, &mut Taken::of(u64::MAX))
                    .is_err()
                {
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

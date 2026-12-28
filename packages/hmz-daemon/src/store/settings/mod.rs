//! `settings.toml`: everything Humanize was told, in the one file it is told it in.
//!
//! A reading is a JSON object, its keys in the order of the file; what JSON has no form for, a date
//! or a number it has no room for, is its text.
//! [`read`] is for whoever asks what is set, and answers nothing set for a file that cannot be
//! read; [`read_settings_json`] refuses that one. [`at`], [`switched`], [`number`], [`text`] and
//! [`source`] take one setting out of a reading. [`update_settings`] is the only way to write.
//!
//! What an older Humanize wrote is read as it is meant and written so by the next change, never by
//! a read ([`fixed`]).

mod fixed;

use std::collections::BTreeMap;
use std::fs::{self, File, OpenOptions};
use std::io::ErrorKind;
use std::os::fd::AsRawFd;
use std::os::unix::fs::{OpenOptionsExt, PermissionsExt};
use std::path::Path;
use std::time::{Duration, Instant};

use serde_json::{Map, Value, json};

use super::backups;
pub use super::document::restored;
use super::document::{self, Document};
use crate::lifecycle::logs;
use crate::places::atomic_write;
use crate::rpc::RpcError;

/// How long a write waits for another to be done before going ahead without it: for a writer that
/// has stopped, not for one that is slow.
const PATIENCE: Duration = Duration::from_secs(30);

/// What the settings hold: nothing where there is no file, an error where it cannot be read.
pub fn read_settings_json(path: &Path) -> Result<Value, RpcError> {
    let mut held = reading(path)?.map_or_else(Map::new, |(_, held)| held);
    fixed::fix(&mut held);
    Ok(as_read(Value::Object(held)))
}

/// What the settings hold as they are read and shown.
pub fn as_read(mut held: Value) -> Value {
    backups::fits(&mut held);
    document::plain(held)
}

/// What the settings hold: nothing where there is no file, or none that can be read.
pub fn read(path: &Path) -> Value {
    read_settings_json(path).unwrap_or_else(|_| json!({}))
}

/// What a reading holds under a key of a table of a table, null where that is nothing.
pub fn at<'a>(held: &'a Value, keys: &[&str]) -> &'a Value {
    keys.iter().fold(held, |held, key| &held[*key])
}

/// A setting that is on or off, and whether the file says which.
pub fn switched(held: &Value, keys: &[&str], otherwise: bool) -> (bool, bool) {
    let said = at(held, keys).as_bool();
    (said.unwrap_or(otherwise), said.is_some())
}

/// A setting that is a number.
pub fn number(held: &Value, keys: &[&str]) -> Option<f64> {
    at(held, keys).as_f64()
}

/// A setting that is text, stripped: "" where the file says none.
pub fn text<'a>(held: &'a Value, keys: &[&str]) -> &'a str {
    at(held, keys).as_str().unwrap_or("").trim()
}

/// Where something is fetched from, a URL or a path: "" where the file turns that off, with
/// `false` or nothing between the quotes.
pub fn source<'a>(held: &'a Value, keys: &[&str], otherwise: &'a str) -> &'a str {
    match at(held, keys) {
        Value::Bool(false) => "",
        Value::String(said) => said.trim(),
        _ => otherwise,
    }
}

/// Makes one change to what the file holds now, and to nothing else in it: every other part keeps
/// its comments and its layout. Refused, and nothing written, where the file cannot be read or
/// `change` refuses. A part made null is one taken out. What JSON has no form for is there as an
/// object `change` may move about, [`as_read`] what it is shown as, and [`restored`] what a client
/// sent in place of a part of it.
///
/// It may wait for another writer, and does so beside whatever else the daemon does.
pub async fn update_settings<F, R>(path: &Path, change: F) -> Result<R, RpcError>
where
    F: FnOnce(&mut Value) -> Result<R, RpcError> + Send + 'static,
    R: Send + 'static,
{
    let path = path.to_owned();
    let done = tokio::task::spawn_blocking(move || updates(&path, change)).await;
    done.map_err(|why| RpcError::internal(why.to_string()))?
}

/// The same on this thread, which a lock may keep for as long as [`PATIENCE`]: for nobody else.
fn updates<F, R>(path: &Path, change: F) -> Result<R, RpcError>
where
    F: FnOnce(&mut Value) -> Result<R, RpcError>,
{
    let failed = |why: String| RpcError::internal(format!("{} {why}", path.display()));
    let _alone = Alone::on(path, PATIENCE);
    let (kept, mut held) = match reading(path)? {
        Some((text, held)) => (Document::parse(&text).ok(), held),
        None => (Some(Document::default()), Map::new()),
    };
    let kept = kept.ok_or_else(|| unreadable(path))?;
    let was = held.clone();
    let done = fixed::fix(&mut held);
    // Said now, whatever the change writes: an environment it writes is spelled as one is now.
    held.insert(fixed::SPELLED.to_owned(), json!(fixed::SPELLING));
    let mut held = Value::Object(held);
    let answer = change(&mut held)?;
    let Value::Object(held) = document::settled(held) else {
        return Err(failed("holds a table".to_owned()));
    };
    let text = written(&kept, &was, &held).ok_or_else(|| {
        failed("cannot hold what is to be set: TOML has no way to say it".to_owned())
    })?;
    let mode = fs::metadata(path).map_or(0o600, |one| one.permissions().mode() & 0o7777);
    atomic_write(path, text.as_bytes(), mode).map_err(|why| RpcError::internal(why.to_string()))?;
    for one in done {
        logs(format_args!("{one} in {}", path.display()));
    }
    Ok(answer)
}

fn unreadable(path: &Path) -> RpcError {
    let at = path.display();
    RpcError::internal(format!("{at} cannot be read: correct or remove it"))
}

/// What a file says, and what it holds.
type Kept = (String, Map<String, Value>);

/// The file's text, each line ending in a newline alone, and what it holds. None for no file.
fn reading(path: &Path) -> Result<Option<Kept>, RpcError> {
    let text = match fs::read_to_string(path) {
        Ok(text) => text.replace("\r\n", "\n").replace('\r', "\n"),
        Err(why) if why.kind() == ErrorKind::NotFound => return Ok(None),
        Err(_) => return Err(unreadable(path)),
    };
    let held = document::standard(&text).ok_or_else(|| unreadable(path))?;
    // The same, in the order it is written.
    let ordered = Document::parse(&text).and_then(|one| one.value()).ok();
    let held = ordered.filter(|one| *one == held).unwrap_or(held);
    Ok(Some((text, held)))
}

/// The text of a document that holds `held`: `kept` changed, which held `was`, or a new one where
/// what that comes to would be read as something else.
fn written(kept: &Document, was: &Map<String, Value>, held: &Map<String, Value>) -> Option<String> {
    let as_told = |one: &Document| {
        one.becomes(held).ok()?;
        let text = one.text();
        let read = document::standard(&text)?;
        says(&read, was, held).then_some(text)
    };
    as_told(kept).or_else(|| as_told(&Document::default()))
}

/// Whether what a file reads as is what it was to hold, but for the tables a change emptied: those
/// may go with the last of what was in them.
fn says(read: &Map<String, Value>, was: &Map<String, Value>, held: &Map<String, Value>) -> bool {
    let none = Map::new();
    let of = |key: &str| was.get(key).and_then(Value::as_object).unwrap_or(&none);
    read.keys().all(|key| held.contains_key(key))
        && held.iter().all(|(key, one)| match (read.get(key), one) {
            (Some(Value::Object(read)), Value::Object(one)) => says(read, of(key), one),
            (Some(read), one) => read == one,
            (None, one) => is_emptied(one, was.get(key)),
        })
}

/// Whether a table held something and holds nothing now, but for tables of which that is so too.
fn is_emptied(one: &Value, was: Option<&Value>) -> bool {
    let (Value::Object(one), Some(Value::Object(was))) = (one, was) else {
        return false;
    };
    let mut all = one.iter();
    !was.is_empty() && all.all(|(name, one)| is_emptied(one, was.get(name)))
}

/// The lock every writer of the file takes, held until it is dropped.
struct Alone(#[expect(dead_code, reason = "closing it lets go of the lock")] Option<File>);

impl Alone {
    /// Waits for whoever writes the file to be done, for as long as `patience`. Where the lock cannot be had the write goes
    /// ahead: one that may meet another is better than none.
    fn on(path: &Path, patience: Duration) -> Self {
        let name = path.file_name().unwrap_or_default().to_string_lossy();
        if let Some(parent) = path.parent() {
            let _ = std::fs::create_dir_all(parent);
        }
        // Read alone, which a lock needs no more than, so that one another user made will do.
        let opened = OpenOptions::new()
            .read(true)
            .custom_flags(libc::O_CREAT)
            .mode(0o600)
            .open(path.with_file_name(format!(".{name}.lock")));
        let Ok(file) = opened else {
            return Self(None);
        };
        let until = Instant::now() + patience;
        // SAFETY: a plain system call on a descriptor this holds.
        while unsafe { libc::flock(file.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } != 0 {
            let held = std::io::Error::last_os_error().kind() == ErrorKind::WouldBlock;
            if !held || Instant::now() > until {
                break;
            }
            std::thread::sleep(Duration::from_millis(10));
        }
        Self(Some(file))
    }
}

/// The machines a reading saves, by driver and name, under `machines` or, where that has none of
/// the name, the earlier `runtimes`. Each has its `name`, and an `auto` that is true only where
/// the file says `true` (`INV-DAEMON-004`).
pub fn effective_machines(held: &Value) -> BTreeMap<String, BTreeMap<String, Value>> {
    let mut merged: BTreeMap<String, BTreeMap<String, Value>> = BTreeMap::new();
    for section in ["runtimes", "machines"] {
        for (driver, table) in held[section].as_object().into_iter().flatten() {
            let Some(table) = table.as_object() else {
                continue;
            };
            let by_name = merged.entry(driver.clone()).or_default();
            for (name, entry) in table {
                let Some(mut entry) = entry.as_object().cloned() else {
                    continue;
                };
                let auto = entry.get("auto") == Some(&Value::Bool(true));
                entry.insert("name".into(), json!(name));
                entry.insert("auto".into(), json!(auto));
                by_name.insert(name.clone(), Value::Object(entry));
            }
        }
    }
    merged
}

/// Moves the earlier `runtimes` into `machines`, whose own entries stay, and answers the table.
pub fn migrate_runtimes_to_machines(held: &mut Value) -> &mut Map<String, Value> {
    if !held.is_object() {
        *held = json!({});
    }
    let root = held.as_object_mut().expect("made one");
    let earlier = root.shift_remove("runtimes");
    let machines = table(root, "machines");
    for (driver, entries) in earlier
        .as_ref()
        .and_then(Value::as_object)
        .into_iter()
        .flatten()
    {
        let Some(entries) = entries.as_object() else {
            continue;
        };
        let kept = table(machines, driver);
        for (name, entry) in entries {
            if entry.is_object() && !kept.contains_key(name) {
                kept.insert(name.clone(), entry.clone());
            }
        }
    }
    machines
}

/// The table under a key, made where there is none.
pub fn table<'a>(held: &'a mut Map<String, Value>, key: &str) -> &'a mut Map<String, Value> {
    let one = held.entry(key).or_insert_with(|| json!({}));
    if !one.is_object() {
        *one = json!({});
    }
    one.as_object_mut().expect("made one")
}

/// What TOML holds, as JSON: a date or a time as its text.
pub fn toml_to_json(value: toml::Value) -> Value {
    document::plain(document::of_toml(value))
}

#[cfg(test)]
mod tests;

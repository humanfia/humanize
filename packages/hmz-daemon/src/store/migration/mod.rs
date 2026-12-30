//! Homes of earlier releases: whether there is anything in one to bring over, looked for once and
//! kept in `migration.json`. Bringing it over is `hmz migrate`'s, which asks first.

mod plan;

use std::fs::{self, File, OpenOptions};
use std::io::{self, ErrorKind};
use std::os::fd::AsRawFd;
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};
use std::sync::Arc;

use crate::wire::pyjson::{self, Style};
use serde_json::{Map, Value, json};

use crate::api::DaemonApp;
use crate::api::workspace::resolved;
use crate::lifecycle::logs;
use crate::places::{Places, atomic_write};

const RECORD: &str = "migration.json";
const LOCK: &str = ".migration.lock";
const PHASES: [&str; 5] = ["pending", "declined", "copying", "copied", "cleaned"];
/// What tells the default earlier home from a project's own `.hmz`.
const SIGNATURES: [&str; 11] = [
    "providers",
    "flowverses",
    "identity",
    "ai",
    "history.jsonl",
    "web-port",
    "epics",
    "chats",
    "local",
    "server.json",
    "settings.yaml",
];
/// Another, held apart as it is looked at by itself too.
const ENVS: &str = "envs";

/// Looks for the home of an earlier release as the daemon starts, and says once where there is
/// one, or why that cannot be told.
pub fn begins(app: &Arc<DaemonApp>) {
    match checked(&app.places) {
        Ok(true) => logs("Earlier Humanize paths were found. Run `hmz migrate` to continue later."),
        Ok(false) => {}
        Err(why) => {
            logs(format_args!(
                "Could not check for earlier Humanize paths: {why}"
            ));
        }
    }
}

/// Whether the project directory of a workspace is an earlier home as well, whose flows are the
/// user's own rather than the project's.
pub fn earlier_workspace(at: &Path) -> bool {
    let target = resolved(at);
    let (named, default) = former_homes();
    if named.is_some_and(|one| resolved(&one) == target) {
        return true;
    }
    target == resolved(&default) && (default.is_symlink() || is_signed(&names(&default)))
}

/// The earlier home as its variable names it, and the default one.
fn former_homes() -> (Option<PathBuf>, PathBuf) {
    let default = crate::places::home().unwrap_or_default().join(".hmz");
    let named = std::env::var_os("HUMANIZE_HOME").filter(|one| !one.is_empty());
    let named = named.and_then(|one| std::path::absolute(PathBuf::from(one)).ok());
    (named.filter(|one| *one != default), default)
}

fn is_signed(names: &[String]) -> bool {
    let is_one = |one: &String| one == ENVS || SIGNATURES.contains(&one.as_str());
    names.iter().any(is_one)
}

/// What a directory holds, in order: nothing for what is none, or cannot be read.
fn names(at: &Path) -> Vec<String> {
    let all = fs::read_dir(at).into_iter().flatten().flatten();
    let mut all: Vec<String> = all
        .map(|one| one.file_name().to_string_lossy().into_owned())
        .collect();
    all.sort_unstable();
    all
}

/// Whether there is something at a path. An empty directory is a place a fence keeps.
fn is_kept(at: &Path) -> bool {
    match at.symlink_metadata() {
        Err(_) => false,
        Ok(there) if there.is_dir() => {
            fs::read_dir(at).map_or(true, |mut held| held.next().is_some())
        }
        Ok(_) => true,
    }
}

/// Checks once, and says whether anything was found then. A migration going on is left to it.
fn checked(places: &Places) -> Result<bool, String> {
    let at = &places.state;
    let (named, default) = former_homes();
    let homes: Vec<PathBuf> = named.into_iter().chain([default]).collect();
    if !is_due(record(at)?.as_ref(), &homes) {
        return Ok(false);
    }
    let at = PathBuf::from(resolved(at));
    let within = |old: &&PathBuf| old.symlink_metadata().is_ok() && at.starts_with(resolved(old));
    if homes.iter().any(|old| within(&old)) {
        return Ok(false);
    }
    let mut makes = fs::DirBuilder::new();
    let made = makes.recursive(true).mode(0o700).create(&at);
    made.map_err(|why| format!("{}: {why}", at.display()))?;
    let Some(_alone) = alone(&at.join(LOCK))? else {
        return Ok(false);
    };
    // Another may have checked while this waited for nothing.
    let was = record(&at)?;
    if !is_due(was.as_ref(), &homes) {
        return Ok(false);
    }
    let found = plan::has_any(places, &homes);
    let mut was = was.unwrap_or_default();
    let mut now = Map::new();
    if found {
        now.insert("found".into(), json!(true));
    }
    let homes: Vec<_> = homes.iter().map(|one| one.to_string_lossy()).collect();
    now.insert("checked_homes".into(), json!(homes));
    for key in ["transaction", "items"] {
        now.extend(was.remove(key).map(|said| (key.to_owned(), said)));
    }
    now.insert("version".into(), json!(1));
    now.insert("phase".into(), json!("pending"));
    let text = pyjson::dumps(&Value::Object(now), Style::DEFAULT) + "\n";
    atomic_write(&at.join(RECORD), text.as_bytes(), 0o600).map_err(|why| format!("{why:#}"))?;
    Ok(found)
}

/// Whether an earlier home there is has not been looked at yet, and nothing was found so far.
fn is_due(record: Option<&Map<String, Value>>, homes: &[PathBuf]) -> bool {
    let Some(record) = record else {
        return true;
    };
    let pending = record.get("phase").is_none_or(|one| one == "pending");
    let found = record.get("found") == Some(&json!(true));
    let seen = record.get("checked_homes").and_then(Value::as_array);
    let looked = |home: &PathBuf| {
        let home = home.to_string_lossy();
        seen.is_some_and(|seen| seen.iter().any(|one| *one == *home))
    };
    pending && !found && homes.iter().any(|home| !looked(home) && is_kept(home))
}

/// What the record says, or None where there is none.
fn record(at: &Path) -> Result<Option<Map<String, Value>>, String> {
    let at = at.join(RECORD);
    let read = || -> io::Result<String> {
        let file = OpenOptions::new()
            .read(true)
            .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
            .open(&at)?;
        if !file.metadata()?.is_file() {
            return Err(io::Error::other("not a regular file"));
        }
        io::read_to_string(file)
    };
    let text = match read() {
        Ok(text) => text,
        Err(why) if why.kind() == ErrorKind::NotFound => return Ok(None),
        Err(why) => return Err(format!("{}: {why}", at.display())),
    };
    let said: Option<Map<String, Value>> = serde_json::from_str(&text).ok();
    let whole = |said: &Map<String, Value>| {
        said.iter().all(|(key, one)| match key.as_str() {
            "version" => *one == json!(1),
            "phase" => one.as_str().is_some_and(|one| PHASES.contains(&one)),
            "found" => one.is_boolean(),
            "checked_homes" | "items" => one.is_array(),
            "transaction" => one.is_string(),
            _ => false,
        })
    };
    let said = said.filter(whole);
    said.map(Some)
        .ok_or_else(|| format!("cannot read the migration record {}", at.display()))
}

/// The lock of whoever writes the record, or None while another holds it.
fn alone(at: &Path) -> Result<Option<File>, String> {
    let file = OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .mode(0o600)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(at)
        .map_err(|why| format!("{}: {why}", at.display()))?;
    let there = file.metadata().map_err(|why| why.to_string())?;
    if !there.is_file() || there.uid() != nix::unistd::getuid().as_raw() || there.nlink() != 1 {
        return Err(format!("unsafe migration lock: {}", at.display()));
    }
    // SAFETY: a plain system call on a descriptor this holds.
    if unsafe { libc::flock(file.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } == 0 {
        return Ok(Some(file));
    }
    match io::Error::last_os_error() {
        why if why.kind() == ErrorKind::WouldBlock => Ok(None),
        why => Err(format!("{}: {why}", at.display())),
    }
}

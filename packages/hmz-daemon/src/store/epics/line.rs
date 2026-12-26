//! How epics follow one another, and what stands in the way of picking one up.
//!
//! A run picked up goes on in an epic of its own, beside the one it goes on from and naming it:
//! the epics of one run are a line. Of a line the newest is picked up, and once: it is checked,
//! and claimed, under a lock of the directory its workspace's epics are kept in.

use std::collections::BTreeMap;
use std::fs::{File, OpenOptions};
use std::io::{self, ErrorKind, Write};
use std::os::unix::fs::OpenOptionsExt;
use std::path::{Path, PathBuf};
use std::sync::{Mutex, MutexGuard, PoisonError};
use std::time::Duration;

use serde_json::Value;
use unicode_general_category::{GeneralCategory, get_general_category};

use super::framed::{Event, framed, text, truth};
use super::going::{Liveness, first};
use super::read::{is, recorded};
use super::replay::replayable;
use super::{JOURNAL, Kind, LOST, PICKING, RESUME, TAKEN, journal, locks, name_of, reason};
use crate::api::workspace::resolved;
use crate::places::Places;
use crate::store::running::{Ended, Program};

/// The event an older version's migration marks a run copied as history with.
const MIGRATED: &str = "migrated";

/// Why an epic cannot be picked up.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Barred {
    /// Its run saved no progress: the one reason a run may start afresh for.
    Unsaved(String),
    /// Its record is there and cannot be read now.
    Unreadable(String),
    Other(String),
}

/// An epic's name as a record says one: one directory's, or "" for what is none.
fn plain(said: Option<&Value>) -> &str {
    let said = said.and_then(Value::as_str).unwrap_or("");
    let odd = |one: char| {
        use GeneralCategory::{
            Control, Format, LineSeparator, ParagraphSeparator, PrivateUse, SpaceSeparator,
            Surrogate, Unassigned,
        };
        let kind = get_general_category(one);
        one == '/'
            || one == '\\'
            || one != ' '
                && matches!(
                    kind,
                    Control
                        | Format
                        | LineSeparator
                        | ParagraphSeparator
                        | PrivateUse
                        | SpaceSeparator
                        | Surrogate
                        | Unassigned
                )
    };
    if said.starts_with('.') || said.contains(odd) {
        ""
    } else {
        said
    }
}

/// The epics of the line one epic is of, oldest first, as far as each can be read and while
/// one alone picked it up.
pub fn line(at: &Path) -> Vec<PathBuf> {
    let known = beside(at);
    let mut chain = vec![name_of(at)];
    if !known.contains_key(&chain[0]) {
        return Vec::new();
    }
    loop {
        let before = plain(known[&chain[0]].get("picked_up"));
        if !known.contains_key(before) || chain.iter().any(|one| one == before) {
            break;
        }
        chain.insert(0, before.to_owned());
    }
    loop {
        let last = &chain[chain.len() - 1];
        let mut after = known
            .iter()
            .filter(|(_, began)| plain(began.get("picked_up")) == last);
        match (after.next(), after.next()) {
            (Some((next, _)), None) if !chain.contains(next) => chain.push(next.clone()),
            _ => break,
        }
    }
    let kept = at.parent().unwrap_or(at);
    chain.into_iter().map(|one| kept.join(one)).collect()
}

/// The `began` of every epic beside one, of its workspace, it among them, by name.
fn beside(at: &Path) -> BTreeMap<String, Event> {
    let mut known = BTreeMap::new();
    let (Ok(Some(own)), Some(kept)) = (first(at), at.parent()) else {
        return known;
    };
    for one in std::fs::read_dir(kept).into_iter().flatten().flatten() {
        let name = name_of(&one.path());
        if name.starts_with('.') {
            continue;
        }
        if let Ok(Some(began)) = first(&one.path())
            && began.get("workspace") == own.get("workspace")
        {
            known.insert(name, began);
        }
    }
    known
}

/// Why a run brought here cannot be picked up here, or "" for nothing.
pub fn foreign(at: &Path) -> String {
    let events = std::fs::read(journal(at)).map_or_else(|_| Vec::new(), |data| framed(&data).0);
    foreign_of(&events)
}

fn foreign_of(events: &[Event]) -> String {
    if events.iter().any(|one| is(one, MIGRATED)) {
        return "the run was copied as history by hmz migrate".to_owned();
    }
    let Some(imported) = events.iter().rev().find(|one| is(one, "imported")) else {
        return String::new();
    };
    let began = events.iter().find(|one| is(one, "began"));
    let ran_in = text(began.and_then(|one| one.get("workspace")));
    let at = Path::new(&ran_in);
    if ran_in.is_empty() || !at.is_dir() {
        let said = if ran_in.is_empty() { "unsaid" } else { &ran_in };
        return format!("the workspace it ran in, {said}, is not on this machine");
    }
    let here = resolved(at);
    if Path::new(&here) != at {
        return format!("the workspace it ran in, {ran_in}, is {here} here");
    }
    let head = text(imported.get("head"));
    if !head.is_empty() && !holds(at, &head) {
        let head: String = head.chars().take(12).collect();
        return format!("the workspace it ran in, {ran_in}, has no commit {head}");
    }
    String::new()
}

/// Whether a workspace holds a commit, or is no repository to hold one in.
fn holds(at: &Path, head: &str) -> bool {
    // Reaching no other machine: neither a transport it configures, nor what a partial clone
    // left out.
    let git = |asked: &[&str]| {
        let program = Program::new("git")
            .args(["-C".as_ref(), at.as_os_str()])
            .args(asked)
            .env("GIT_ALLOW_PROTOCOL", "")
            .env("GIT_NO_LAZY_FETCH", "1");
        !matches!(program.runs(Duration::from_secs(20)), Ok(Ended::Failed(..)))
    };
    git(&["cat-file", "-e", &format!("{head}^{{commit}}")]) || !git(&["rev-parse", "--git-dir"])
}

/// What stands in the way of picking an epic up now, read under [`picking`]; `named` where
/// whatever picked it up already may be said by name.
pub fn checked(at: &Path, named: bool, live: Liveness) -> Result<(), Barred> {
    let name = name_of(at);
    let unreadable = |why: String| {
        Barred::Unreadable(format!("The record of epic {name} cannot be read: {why}."))
    };
    let gone = || {
        let at = at.display();
        Barred::Other(format!("{name} cannot be resumed: no epic is kept at {at}"))
    };
    let data = std::fs::read(journal(at)).map_err(|why| {
        if why.kind() == ErrorKind::NotFound {
            gone()
        } else {
            unreadable(reason(&why))
        }
    })?;
    let events = recorded(&data).map_err(|why| unreadable(why.to_string()))?;
    let began = events.first().ok_or_else(gone)?;
    let resumable = match began.get("resumable") {
        None => false,
        Some(Value::Bool(said)) => *said,
        Some(_) => {
            let why = "it says not whether its flow can be picked up";
            return Err(unreadable(why.to_owned()));
        }
    };
    let saved = saved(at, &name, resumable);
    if let Err(Barred::Other(_)) = &saved {
        return saved;
    }
    let why = foreign_of(&events);
    if !why.is_empty() {
        let why = format!("{name} cannot be resumed here: {why}");
        return Err(Barred::Other(why));
    }
    let why = if let Some(why) = unlined(at) {
        format!("its line is not one: {why}")
    } else if live == Liveness::Running {
        "it is still going".to_owned()
    } else if live == Liveness::Unknown {
        "nothing can tell whether it is still going".to_owned()
    } else {
        taken(at, began.get("workspace"), named)
    };
    if !why.is_empty() {
        return Err(Barred::Other(format!("{name} cannot be resumed: {why}")));
    }
    // Last, since nothing else that stands in the way may read as this.
    saved
}

/// Whether an epic's journal is one a run goes on from.
fn saved(at: &Path, name: &str, resumable: bool) -> Result<(), Barred> {
    let barred = |why: String| Barred::Other(format!("{name} cannot be resumed: {why}"));
    if at.join(LOST).exists() {
        let why = "what it saved of its progress could not all be written down";
        return Err(barred(why.to_owned()));
    }
    let gone = |why: &str| barred(format!("its saved progress cannot be read: {RESUME} {why}"));
    let kept = match std::fs::read(at.join(RESUME)) {
        Ok(kept) => kept,
        Err(why) if why.kind() == ErrorKind::NotFound && resumable => {
            return Err(gone("is not there"));
        }
        Err(why) if why.kind() == ErrorKind::NotFound => Vec::new(),
        Err(why) => {
            let why = reason(&why);
            return Err(barred(format!("its saved progress cannot be read ({why})")));
        }
    };
    let past = replayable(&kept)
        .map_err(|why| barred(format!("its saved progress cannot be read whole ({why})")))?;
    if resumable && framed(&kept).0.is_empty() {
        return Err(gone("holds no line"));
    }
    if past.root.is_none() {
        let why = format!("{name} has no saved progress to resume from");
        return Err(Barred::Unsaved(why));
    }
    Ok(())
}

/// Why the line an epic is of is not one, back as far as each epic of it can be read.
fn unlined(at: &Path) -> Option<&'static str> {
    let kept = at.parent().unwrap_or(at);
    let mut seen: Vec<String> = Vec::new();
    let mut workspace = None;
    let mut now = name_of(at);
    loop {
        let Ok(Some(began)) = first(&kept.join(&now)) else {
            return None;
        };
        let ran_in = began.get("workspace").cloned();
        if !seen.is_empty() && ran_in != workspace {
            return Some("it goes on from an epic of another workspace");
        }
        workspace = ran_in;
        seen.push(now);
        if !truth(began.get("picked_up")) {
            return None;
        }
        let before = plain(began.get("picked_up"));
        if before.is_empty() {
            return Some("it says it goes on from no epic it could");
        }
        if seen.iter().any(|one| one == before) {
            return Some("it goes on from itself");
        }
        now = before.to_owned();
    }
}

/// Why an epic was picked up already, or cannot be said not to have been; "" for neither. Its
/// claim says, and so does each epic beside it that says it goes on from it.
fn taken(at: &Path, workspace: Option<&Value>, named: bool) -> String {
    let taken = at.join(TAKEN);
    let claim = match std::fs::read_to_string(&taken) {
        Ok(claim) => Some(claim),
        Err(why) if why.kind() == ErrorKind::NotFound => None,
        Err(why) => {
            return format!(
                "whether it was picked up cannot be told: its claim, {}, cannot be read ({})",
                taken.display(),
                reason(&why)
            );
        }
    };
    let kept = at.parent().unwrap_or(at);
    let listed: io::Result<Vec<_>> = std::fs::read_dir(kept).and_then(Iterator::collect);
    let mut listed = match listed {
        Ok(listed) => listed
            .iter()
            .map(std::fs::DirEntry::path)
            .collect::<Vec<_>>(),
        Err(why) => {
            let why = reason(&why);
            return format!("the epics beside it cannot be listed ({why})");
        }
    };
    listed.sort();
    let mut after: Vec<String> = claim.iter().filter_map(|one| claimant(one)).collect();
    for one in listed {
        let name = name_of(&one);
        if one == at || name.starts_with('.') {
            continue;
        }
        let Ok(began) = first(&one) else {
            let which = if named {
                format!(
                    "{} cannot be read; repair it, or remove it where it is no epic",
                    one.display()
                )
            } else {
                "an epic beside it cannot be read".to_owned()
            };
            return format!("whether another epic picked it up cannot be told: {which}");
        };
        let goes_on = began.is_some_and(|began| {
            began.get("workspace") == workspace
                && began.get("picked_up").and_then(Value::as_str) == Some(&name_of(at))
        });
        if goes_on && !after.contains(&name) {
            after.push(name);
        }
    }
    if claim.is_none() && after.is_empty() {
        return String::new();
    }
    let [successor] = &after[..] else {
        if !named || after.is_empty() {
            return "it was picked up already".to_owned();
        }
        let after = after.join(", ");
        return format!("it was picked up already by {after}: its line forks there");
    };
    if !named {
        return "it was picked up already".to_owned();
    }
    if !kept.join(successor).is_dir() {
        return format!(
            "it was picked up already by {successor}, which is not here: take away {} to pick it \
             up again",
            taken.display()
        );
    }
    let line = line(&kept.join(successor));
    let newest = line.last().map_or(successor.clone(), |one| name_of(one));
    format!("it was picked up already by {successor}; the newest epic of its line is {newest}")
}

/// The epics of a workspace the start of one name made, each with its `began`, oldest first;
/// and why any kept there could not be read.
pub fn attempted(
    places: &Places,
    attempt: &str,
    workspace: &str,
) -> (Vec<(PathBuf, Event)>, Vec<String>) {
    let kept = super::under(places, Kind::Epic, workspace);
    let listed: io::Result<Vec<_>> = std::fs::read_dir(&kept).and_then(Iterator::collect);
    let mut listed: Vec<_> = match listed {
        Ok(listed) => listed.iter().map(std::fs::DirEntry::path).collect(),
        Err(why) if why.kind() == ErrorKind::NotFound => return (Vec::new(), Vec::new()),
        Err(why) => {
            let why = format!("{} cannot be listed ({})", kept.display(), reason(&why));
            return (Vec::new(), vec![why]);
        }
    };
    listed.sort();
    let (mut made, mut unread) = (Vec::new(), Vec::new());
    for one in listed {
        let name = name_of(&one);
        if name.starts_with('.') {
            continue;
        }
        let is = |began: &Event, key: &str, said: &str| {
            began.get(key).and_then(Value::as_str) == Some(said)
        };
        match first(&one) {
            Err(why) => unread.push(format!("{name} cannot be read ({})", reason(&why))),
            // Every epic is put in place with its `began` written: one without is damaged.
            Ok(None) if one.is_dir() => {
                unread.push(format!("{name} says nothing of an epic in {JOURNAL}"));
            }
            Ok(Some(began)) if is(&began, "attempt", attempt) => {
                if is(&began, "workspace", workspace) {
                    made.push((one, began));
                }
            }
            Ok(_) => {}
        }
    }
    (made, unread)
}

/// The epics of one directory held still while one of them is picked up, or put in place.
pub struct Picking {
    _held: File,
    /// A lock some file systems carry between machines is one per process.
    _here: MutexGuard<'static, ()>,
}

/// Holds the epics kept in one directory still, waiting for whatever else does.
pub fn picking(kept: &Path) -> io::Result<Picking> {
    static HERE: Mutex<()> = Mutex::new(());
    let _here = HERE.lock().unwrap_or_else(PoisonError::into_inner);
    let at = kept.join(PICKING);
    let refused = |what: &str, why: io::Error| {
        let why = reason(&why);
        io::Error::other(format!("{} cannot be {what} ({why})", at.display()))
    };
    let held = OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .mode(0o600)
        .custom_flags(libc::O_NOFOLLOW)
        .open(&at)
        .map_err(|why| refused("opened", why))?;
    locks(&held, libc::LOCK_EX).map_err(|why| refused("locked", why))?;
    Ok(Picking { _held: held, _here })
}

/// The epic a claim names, made whole.
fn claimant(claim: &str) -> Option<String> {
    let said = Value::from(claim.strip_suffix('\n')?);
    Some(plain(Some(&said)).to_owned()).filter(|one| !one.is_empty())
}

/// Whether an epic is known not to be claimed by the one named: by none, or by another.
pub fn unclaimed(at: &Path, name: &str) -> bool {
    match std::fs::read_to_string(at.join(TAKEN)) {
        Ok(claim) => claimant(&claim).is_some_and(|one| one != name),
        Err(why) => why.kind() == ErrorKind::NotFound,
    }
}

/// Claims an epic for the one named that goes on from it, where none has: whether this did.
/// Made whole or not at all, and lasting a crash, under [`picking`].
pub fn claims(at: &Path, name: &str) -> io::Result<bool> {
    let taken = at.join(TAKEN);
    let made = hex::encode(rand::random::<[u8; 8]>());
    let beside = at.join(format!("{TAKEN}.{made}.new"));
    let claim = || {
        let mut file = OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o600)
            .open(&beside)?;
        writeln!(file, "{name}")?;
        file.sync_all()?;
        std::fs::hard_link(&beside, &taken)
    };
    let claimed = claim();
    let _ = std::fs::remove_file(&beside);
    match claimed {
        Err(why) if why.kind() == ErrorKind::AlreadyExists => return Ok(false),
        claimed => claimed?,
    }
    synced(at)?;
    Ok(true)
}

/// Makes which names a directory holds last a crash, where its file system can.
pub fn synced(at: &Path) -> io::Result<()> {
    match File::open(at)?.sync_all() {
        Err(why) if matches!(why.raw_os_error(), Some(libc::EINVAL | libc::ENOTSUP)) => Ok(()),
        done => done,
    }
}

/// The epic one goes on from, kept in `kept`, of its workspace; None where there is none.
pub fn predecessor(at: &Path, kept: &Path) -> Result<Option<PathBuf>, String> {
    let name = name_of(at);
    let began = first(at).map_err(|why| format!("{name} cannot be read ({})", reason(&why)))?;
    let Some(began) = began else {
        return Ok(None);
    };
    let named = plain(began.get("picked_up"));
    if named.is_empty() {
        return Ok(None);
    }
    let before = first(&kept.join(named)).map_err(|why| {
        let why = reason(&why);
        format!(
            "{name} cannot be imported: whether it goes on from {named} here cannot be told, as \
             that epic cannot be read ({why})"
        )
    })?;
    let same = before.is_some_and(|before| before.get("workspace") == began.get("workspace"));
    Ok(same.then(|| kept.join(named)))
}

//! Picking an epic up: checked, held still while its successor is put in place, and claimed for it.
//! An epic is picked up once.

use std::fs::{File, OpenOptions};
use std::io::{self, ErrorKind, Write};
use std::os::fd::AsRawFd;
use std::os::unix::fs::OpenOptionsExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::{Mutex, MutexGuard};
use std::time::{Duration, Instant};

use serde_json::{Map, Value, json};

use super::lines::{TAKEN, taken, unclaimed};
use super::live::{Liveness, liveness};
use super::record::{
    JOURNAL, LOST, Line, MIGRATED, RESUME, framed, is, name, recorded, replayable, why,
};
use super::spent::{SPENT_BEFORE_ACCOUNTED, Spent, certified, outlay, unlined};
use crate::api::workspace::resolved;
use crate::epic::under;
use crate::seam::Failure;
use crate::seam::money::Counting;
use crate::session::lock;

/// What a pick-up holds locked, of the directory the epics of a workspace are kept in.
pub const PICKING: &str = ".picking";
/// How long git is given to say what a repository holds.
const LOOKING: Duration = Duration::from_secs(20);

/// Why an epic cannot be picked up.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Bars {
    /// Its record is there and cannot be read now: whatever it is, it is not known.
    Unreadable(String),
    /// It saved no progress: the one refusal a start afresh is not stood in the way of by.
    Unsaved(String),
    Other(String),
}

impl From<Bars> for Failure {
    fn from(bars: Bars) -> Self {
        match bars {
            Bars::Unreadable(why) => Self::refused(503, why).with("unreadable", json!(true)),
            Bars::Unsaved(why) => Self::refused(409, why).with("unsaved", json!(true)),
            Bars::Other(why) => Self::refused(409, why),
        }
    }
}

/// Where an epic is to be picked up: in a workspace, by a flow.
#[derive(Debug, Clone, Copy)]
pub struct By<'a> {
    /// The directory every workspace's epics are kept under.
    pub epics: &'a Path,
    pub workspace: &'a Path,
    /// The flow, by its ref and as it was named.
    pub flows: [&'a str; 2],
}

/// Refuses an epic a run cannot pick up now, saying why; else answers its saved progress, without
/// the line a process left half-written.
pub fn checked(epic: &Path, by: By<'_>) -> Result<Vec<u8>, Bars> {
    let own = name(epic);
    // Looked at before its progress is read, so that what is read of one seen stopped is all it
    // saved.
    let live = liveness(epic);
    let unread =
        |why: &str| Bars::Unreadable(format!("The record of epic {own} cannot be read: {why}."));
    let other = |why: String| Err(Bars::Other(format!("{own} cannot be resumed{why}")));
    let gone = || other(format!(": no epic is kept at {}", epic.display()));
    let events = match std::fs::read(epic.join(JOURNAL)) {
        Ok(data) => recorded(&data).map_err(unread)?,
        Err(why) if why.kind() == ErrorKind::NotFound => return gone(),
        Err(said) => return Err(unread(&why(&said))),
    };
    let Some(began) = events.first() else {
        return gone();
    };
    let resumable = match began.get("resumable") {
        None => false,
        Some(Value::Bool(one)) => *one,
        Some(_) => {
            return Err(unread("it says not whether its flow can be picked up"));
        }
    };
    // That it saved nothing is told last: nothing else standing in the way may read as that.
    let kept = match saved(epic, resumable) {
        Err(bars @ Bars::Unsaved(_)) => Err(bars),
        kept => Ok(kept?),
    };
    let why = foreign(&events);
    if !why.is_empty() {
        return other(format!(" here: {why}"));
    }
    let here = resolved(by.workspace);
    let kept_in = resolved(&under(by.epics, Path::new(&here)));
    let ran_in = began.get("workspace").and_then(Value::as_str);
    if epic.parent().map(resolved) != Some(kept_in) || ran_in != Some(&here) {
        return other(format!(" here: it is not an epic of {here}"));
    }
    let text = |name: &str| began.get(name).and_then(Value::as_str).unwrap_or("");
    let of = Some(text("ref"))
        .filter(|one| !one.is_empty())
        .unwrap_or(text("flow"));
    if !by.flows.contains(&of) {
        return other(format!(" by {}: it is an epic of {of}", by.flows[0]));
    }
    let why = unlined(epic);
    if !why.is_empty() {
        return other(format!(": its line is not one: {why}"));
    }
    match live {
        Liveness::Running => return other(": it is still going".to_owned()),
        Liveness::Unknown => {
            return other(": nothing can tell whether it is still going".to_owned());
        }
        Liveness::Stopped => {}
    }
    let why = taken(epic, began.get("workspace"))?;
    if !why.is_empty() {
        return other(format!(": {why}"));
    }
    kept
}

/// An epic's saved progress as a run going on from it replays it: whole, and holding a flow call.
pub fn saved(epic: &Path, resumable: bool) -> Result<Vec<u8>, Bars> {
    let own = name(epic);
    let other = |why: String| Bars::Other(format!("{own} cannot be resumed: {why}"));
    if epic.join(LOST).exists() {
        return Err(other(
            "what it saved of its progress could not all be written down".to_owned(),
        ));
    }
    const UNREAD: &str = "its saved progress cannot be read";
    let mut kept = match std::fs::read(epic.join(RESUME)) {
        Ok(kept) => kept,
        Err(why) if why.kind() == ErrorKind::NotFound && !resumable => Vec::new(),
        Err(why) if why.kind() == ErrorKind::NotFound => {
            return Err(other(format!("{UNREAD}: {RESUME} is not there")));
        }
        Err(said) => return Err(other(format!("{UNREAD} ({})", why(&said)))),
    };
    let progress = replayable(&kept).map_err(|why| other(format!("{UNREAD} whole ({why})")))?;
    if resumable && framed(&kept).0.is_empty() {
        return Err(other(format!("{UNREAD}: {RESUME} holds no line")));
    }
    if !progress {
        return Err(Bars::Unsaved(format!(
            "{own} has no saved progress to resume from"
        )));
    }
    kept.truncate(
        kept.iter()
            .rposition(|one| *one == b'\n')
            .map_or(0, |at| at + 1),
    );
    Ok(kept)
}

/// Why a recorded run cannot be picked up on this machine, or "".
fn foreign(events: &[Line]) -> String {
    if events.iter().any(|one| is(one, MIGRATED)) {
        return "the run was copied as history by hmz migrate".to_owned();
    }
    let Some(imported) = events.iter().rev().find(|one| is(one, "imported")) else {
        return String::new();
    };
    let ran_in = events[0]
        .get("workspace")
        .and_then(Value::as_str)
        .unwrap_or("");
    let at = Path::new(ran_in);
    if ran_in.is_empty() || !at.is_dir() {
        let ran_in = if ran_in.is_empty() { "unsaid" } else { ran_in };
        return format!("the workspace it ran in, {ran_in}, is not on this machine");
    }
    let here = resolved(at);
    if here != ran_in {
        return format!("the workspace it ran in, {ran_in}, is {here} here");
    }
    let head = imported.get("head").and_then(Value::as_str).unwrap_or("");
    let holds = head.is_empty()
        || git(at, &["cat-file", "-e", &format!("{head}^{{commit}}")])
        || !git(at, &["rev-parse", "--git-dir"]);
    if holds {
        return String::new();
    }
    let short: String = head.chars().take(12).collect();
    format!("the workspace it ran in, {ran_in}, has no commit {short}")
}

/// Whether git ends well, reaching no other machine; taken to where it cannot be asked.
fn git(at: &Path, said: &[&str]) -> bool {
    let ran = Command::new("git")
        .arg("-C")
        .arg(at)
        .args(said)
        .env("GIT_ALLOW_PROTOCOL", "")
        .env("GIT_NO_LAZY_FETCH", "1")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn();
    let Ok(mut ran) = ran else {
        return true;
    };
    let began = Instant::now();
    loop {
        match ran.try_wait() {
            Ok(Some(status)) => return status.success(),
            Ok(None) if began.elapsed() < LOOKING => {
                std::thread::sleep(Duration::from_millis(5));
            }
            _ => {
                let _ = ran.kill();
                let _ = ran.wait();
                return true;
            }
        }
    }
}

// --------------------------------------------------------------------------------- the takeover

/// The epics kept in one directory, held still while one of them is picked up.
pub struct Picking {
    _file: File,
    /// Held by the thread that picks one up too: a lock a file system carries between machines may
    /// be one per process.
    _here: MutexGuard<'static, ()>,
}

/// Holds the epics of a directory still, waiting for whoever does.
pub fn picking(kept: &Path) -> Result<Picking, String> {
    static HERE: Mutex<()> = Mutex::new(());
    let here = lock(&HERE);
    let at = kept.join(PICKING);
    let file = OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .mode(0o600)
        .custom_flags(libc::O_NOFOLLOW)
        .open(&at)
        .map_err(|said| format!("{} cannot be opened ({})", at.display(), why(&said)))?;
    loop {
        // SAFETY: a lock asked for on a descriptor that is open.
        if unsafe { libc::flock(file.as_raw_fd(), libc::LOCK_EX) } == 0 {
            break;
        }
        let said = io::Error::last_os_error();
        if said.kind() != ErrorKind::Interrupted {
            return Err(format!(
                "{} cannot be locked ({})",
                at.display(),
                why(&said)
            ));
        }
    }
    Ok(Picking {
        _file: file,
        _here: here,
    })
}

/// Claims an epic for the one named that goes on from it, where none has: whether this did. Made
/// whole or not at all, and lasting a crash before this returns.
pub fn claims(epic: &Path, by: &str) -> io::Result<bool> {
    let random = hex::encode(rand::random::<[u8; 8]>());
    let written = epic.join(format!("{TAKEN}.{random}.new"));
    let mut file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(&written)?;
    let made = writeln!(file, "{by}")
        .and_then(|()| file.sync_all())
        .and_then(|()| std::fs::hard_link(&written, epic.join(TAKEN)));
    let _ = std::fs::remove_file(&written);
    match made {
        Err(why) if why.kind() == ErrorKind::AlreadyExists => return Ok(false),
        made => made?,
    }
    match File::open(epic)?.sync_all() {
        // A file system that syncs no directory is taken at its word.
        Err(why) if matches!(why.raw_os_error(), Some(libc::EINVAL | libc::ENOTSUP)) => Ok(true),
        synced => synced.map(|()| true),
    }
}

/// An epic being picked up, as it was found once it was checked, the epics beside it held still for
/// as long as this lasts.
///
/// Whoever makes the epic going on from it writes `journal` into it and [`Taking::began`] into its
/// `began`, puts it in place, and then claims this one for it.
pub struct Taking {
    pub source: PathBuf,
    /// Its saved progress: what the new epic goes on from.
    pub journal: Vec<u8>,
    /// What its line spent, it included, or None where that cannot be counted.
    pub spent: Option<Spent>,
    /// Whether that is counted under the rule in force.
    pub certified: bool,
    _still: Picking,
}

/// Checks one epic to pick up again, holding the epics beside it still.
pub fn taking(source: &Path, by: By<'_>) -> Result<Taking, Bars> {
    let kept = source.parent().unwrap_or(Path::new("/"));
    let still = picking(kept)
        .map_err(|why| Bars::Other(format!("{} cannot be resumed: {why}", name(source))))?;
    let journal = checked(source, by)?;
    Ok(Taking {
        // Read once its run is known to have stopped: the last it wrote.
        spent: outlay(source),
        certified: certified(source),
        source: source.to_owned(),
        journal,
        _still: still,
    })
}

impl Taking {
    /// What the `began` of the epic going on from it says of it.
    pub fn began(&self) -> Map<String, Value> {
        let mut said = Map::new();
        said.insert("picked_up".into(), json!(name(&self.source)));
        let accounted = self.spent.filter(|one| one.counting == Counting::Accounted);
        let exact = self.spent.filter(|_| accounted.is_none());
        said.insert("spent_before".into(), json!(exact.map(|one| one.cost)));
        if let Some(one) = accounted {
            said.insert(SPENT_BEFORE_ACCOUNTED.into(), json!(one.cost));
        }
        said
    }

    /// Claims it for the epic named, once that one is in place.
    pub fn claim(&self, by: &str) -> Result<(), Failure> {
        let own = name(&self.source);
        match claims(&self.source, by) {
            Ok(true) => Ok(()),
            Ok(false) => Err(Failure::refused(
                409,
                format!("{own} cannot be resumed: it was picked up already, as this was"),
            )),
            Err(said) => Err(Failure::refused(
                409,
                format!("{own} cannot be resumed: {}", why(&said)),
            )),
        }
    }

    /// Whether it is known not to be claimed by the epic named, which then may be taken out of
    /// place again.
    pub fn unclaimed(&self, by: &str) -> bool {
        unclaimed(&self.source, by)
    }
}

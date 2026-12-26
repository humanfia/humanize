//! Every epic and chat of this machine, read back off its own record.

mod cached;
mod figures;
pub mod framed;
mod going;
mod line;
mod logs;
mod read;
mod replay;
mod respelled;
mod spend;

use std::fs::{File, OpenOptions};
use std::io::{self, ErrorKind};
use std::os::unix::fs::OpenOptionsExt;
use std::path::{Path, PathBuf};

use serde_json::{Map, Value, json};

use crate::api::workspace::resolved;
use crate::epic;
use crate::places::Places;

pub use cached::{RanIn, Runs, unreadable};
pub use going::{Liveness, liveness};
pub use line::{
    Barred, attempted, checked, claims, foreign, line, picking, predecessor, synced, unclaimed,
};
pub use logs::{Harness, Harnesses, kept_at, logs};
pub use read::{
    Called, Event, Ran, Session, checked_paths, kind_of, read, recorded, sessions, tree,
};
pub use replay::state;
pub use spend::{ending, labelled, moment, spending};

/// The record of an epic, in its directory.
pub const JOURNAL: &str = "epic.jsonl";
/// The record of a chat, in its directory.
pub const CHATTED: &str = epic::CHATTED;
/// What a resumable run kept of its progress.
pub const RESUME: &str = "resume.jsonl";
/// What that is put aside as once a run could not write all of it.
pub const LOST: &str = "resume.lost";
/// Where the traces gathered of a run are kept.
pub const TRACES: &str = "traces";
/// What an imported epic keeps of the bundle it came in.
pub const MANIFEST: &str = "manifest.json";
/// Names the epic that picked this one up.
pub const TAKEN: &str = ".taken";
/// The file whose lock holds the epics of a workspace still.
pub const PICKING: &str = ".picking";

/// The most a name on a disk may have, in bytes.
const NAME: usize = 255;

/// Whether what is read are the epics or the chats.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    Epic,
    Chat,
}

impl Kind {
    pub fn word(self) -> &'static str {
        match self {
            Self::Epic => "epic",
            Self::Chat => "chat",
        }
    }

    pub fn record(self) -> &'static str {
        match self {
            Self::Epic => JOURNAL,
            Self::Chat => CHATTED,
        }
    }

    pub fn kept(self, places: &Places) -> PathBuf {
        match self {
            Self::Epic => places.epics_dir(),
            Self::Chat => places.chats_dir(),
        }
    }
}

/// What went wrong, without the number Rust says beside it.
pub fn reason(why: &io::Error) -> String {
    match why.raw_os_error() {
        Some(number) => nix::errno::Errno::from_raw(number).desc().to_owned(),
        None => why.to_string(),
    }
}

/// Whether nothing is there, rather than something that cannot be told of.
pub fn absent(why: &io::Error) -> bool {
    matches!(why.kind(), ErrorKind::NotFound | ErrorKind::NotADirectory)
}

/// What a directory or a file is called.
pub fn name_of(at: &Path) -> String {
    at.file_name()
        .unwrap_or_default()
        .to_string_lossy()
        .into_owned()
}

/// Whether a file is the record of a flow an epic called: `epic.*.jsonl`.
pub fn is_called(name: &str) -> bool {
    let within = name.strip_prefix("epic.");
    within.is_some_and(|rest| rest.ends_with(".jsonl"))
}

/// The directory the epics, or chats, of a workspace are kept in.
pub fn under(places: &Places, kind: Kind, workspace: &str) -> PathBuf {
    epic::under(
        &kind.kept(places),
        Path::new(&resolved(Path::new(workspace))),
    )
}

/// The record of the epic or chat a directory is of.
pub fn journal(at: &Path) -> PathBuf {
    let own = at.join(JOURNAL);
    if own.is_file() { own } else { at.join(CHATTED) }
}

/// Every epic, or chat, of every workspace, oldest first, as far as each can be listed.
pub fn every(places: &Places, kind: Kind) -> Vec<PathBuf> {
    let mut found = Vec::new();
    for kept in std::fs::read_dir(kind.kept(places))
        .into_iter()
        .flatten()
        .flatten()
    {
        for one in std::fs::read_dir(kept.path())
            .into_iter()
            .flatten()
            .flatten()
        {
            if one.path().join(kind.record()).is_file() {
                found.push(one.path());
            }
        }
    }
    found.sort_by(|one, other| one.file_name().cmp(&other.file_name()));
    found
}

/// The epic, or chat, of a name, looked for where it would be: an error where one may be there
/// and cannot be told of.
pub fn looked_up(places: &Places, kind: Kind, name: &str) -> io::Result<Option<PathBuf>> {
    if name.is_empty() || name.starts_with('.') || name.contains(['/', '\0']) || name.len() > NAME {
        return Ok(None);
    }
    let listed = match std::fs::read_dir(kind.kept(places)) {
        Err(why) if why.kind() == ErrorKind::NotFound => return Ok(None),
        listed => listed?,
    };
    let mut unseen = None;
    for kept in listed {
        let at = kept?.path().join(name);
        match std::fs::metadata(at.join(kind.record())) {
            Ok(_) => return Ok(Some(at)),
            Err(why) if absent(&why) => {}
            // It may be of another workspace, whose epics can be looked through.
            Err(why) => unseen = Some(why),
        }
    }
    unseen.map_or(Ok(None), Err)
}

/// Every record one epic holds: its own first, then each called flow's by name. Regular files
/// alone.
pub fn records(at: &Path) -> Vec<PathBuf> {
    let regular = |one: &Path| one.symlink_metadata().is_ok_and(|one| one.is_file());
    let own = journal(at);
    let mut held = Vec::new();
    for one in std::fs::read_dir(at).into_iter().flatten().flatten() {
        let called = one.file_name().to_str().is_some_and(is_called);
        if called && one.path() != own && regular(&one.path()) {
            held.push(one.path());
        }
    }
    held.sort();
    if regular(&own) {
        held.insert(0, own);
    }
    held
}

/// Locks an open file, waiting for it or not.
pub(crate) fn locks(file: &File, how: i32) -> io::Result<()> {
    use std::os::fd::AsRawFd;
    loop {
        // SAFETY: flock takes an open descriptor and nothing else.
        if unsafe { libc::flock(file.as_raw_fd(), how) } == 0 {
            return Ok(());
        }
        let why = io::Error::last_os_error();
        if why.kind() != ErrorKind::Interrupted {
            return Err(why);
        }
    }
}

/// Opens a file of an epic's, never one a link names.
fn unlinked(at: &Path, write: bool) -> io::Result<File> {
    OpenOptions::new()
        .read(!write)
        .append(write)
        .custom_flags(libc::O_NOFOLLOW)
        .open(at)
}

/// Appends one line to an epic's or a chat's own record from outside whatever run writes it.
///
/// Where no run holds it, one such writer at a time does so, and first cuts off a line a
/// process left half-written; else what is there is left as it is.
pub fn noted(at: &Path, event: &str, said: Map<String, Value>) -> io::Result<()> {
    let record = journal(at);
    let alone = || -> io::Result<(File, File)> {
        let held = unlinked(&at.join(epic::HELD), false)?;
        locks(&held, libc::LOCK_SH | libc::LOCK_NB)?;
        let own = unlinked(&record, true)?;
        locks(&own, libc::LOCK_EX)?;
        Ok((held, own))
    };
    let held = alone().ok();
    let mut line = Map::new();
    line.insert("event".into(), json!(event));
    line.insert("at".into(), json!(epic::now()));
    line.extend(said);
    epic::appended(&record, &Value::Object(line), held.is_some(), false)
}

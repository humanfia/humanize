//! Whether a run goes, which its lock says, and what is written of one from outside it.
//!
//! The process running a record holds its `.held` for as long as it goes, so that one killed
//! outright lets go of it. A copy of an epic taken while it ran, put where it was, holds a lock
//! of its own that nothing holds: `began` says which file the lock was (`held`), and where the
//! two are not one, or no lock can be asked, whether the run goes is not known. That is never
//! read as ended.

use std::fs::{File, OpenOptions};
use std::io::{self, ErrorKind};
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::path::Path;

use serde_json::{Map, Value, json};

use super::files::{Locked, appended, locked, same};
use super::lineage::first;
use super::listing::every_record;
use super::reading::{Event, is, record};
use super::{HELD, HOST_LOG, event, journal};
use crate::lifecycle::adds;
use crate::places::Places;

/// Whether a run goes, as its lock says it.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Liveness {
    Running,
    Stopped,
    /// Nothing can say. It may be going.
    Unknown,
}

impl Liveness {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Running => "running",
            Self::Stopped => "stopped",
            Self::Unknown => "unknown",
        }
    }
}

/// Whether the run an epic, or a chat, is of goes, in this process or in any other.
pub fn liveness(at: &Path) -> Liveness {
    let lock = match lock_of(at) {
        Ok(lock) => lock,
        Err(why) => return unheld(at, why.kind() == ErrorKind::NotFound),
    };
    let held = locked(lock, libc::LOCK_SH | libc::LOCK_NB);
    let own = held.and_then(|held| began_with(at, &held));
    match own {
        Ok(true) => Liveness::Stopped,
        Ok(false) => unheld(at, true),
        Err(why) if why.kind() == ErrorKind::WouldBlock => Liveness::Running,
        Err(_) => unheld(at, false),
    }
}

/// Whether one may still be going: it is, or nothing can say it is not.
pub fn going(at: &Path) -> bool {
    liveness(at) != Liveness::Stopped
}

/// Whether the run of an epic whose end is written since it was last opened goes all the same: its
/// lock is held. As [`going`] says it of such a one, and without reading its record: with its end
/// there, no lock that is free, gone, another's or not to be asked says that it goes.
pub fn still_held(at: &Path) -> bool {
    let held = lock_of(at).and_then(|lock| locked(lock, libc::LOCK_SH | libc::LOCK_NB));
    held.is_err_and(|why| why.kind() == ErrorKind::WouldBlock)
}

fn lock_of(at: &Path) -> io::Result<File> {
    OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW)
        .open(at.join(HELD))
}

/// Whether a lock is the one its epic began with. True where no record says which that is, as
/// that of a chat, and of an epic begun before epics said so, does not.
fn began_with(at: &Path, held: &File) -> io::Result<bool> {
    let began = first(at)?;
    let Some(said) = began.as_ref().and_then(|one| one.get("held")) else {
        return Ok(true);
    };
    let unsaid = || io::Error::other("its record says not which file its lock is");
    same(said, held)?.ok_or_else(unsaid)
}

/// Whether a run goes that no lock can say of: as its record says, or not known. One imported
/// from elsewhere is stopped here, where no lock of it was ever held.
fn unheld(at: &Path, unlocked: bool) -> Liveness {
    let events = match record(&journal(at)) {
        Ok(read) => read.events,
        Err(why) if why.kind() == ErrorKind::NotFound => return Liveness::Stopped,
        Err(_) => return Liveness::Unknown,
    };
    let last = events.iter().rposition(|one| is(one, "reopened"));
    let mut since = events[last.map_or(0, |at| at + 1)..].iter();
    if since.any(|one| is(one, "ended") || unlocked && is(one, "imported")) {
        Liveness::Stopped
    } else {
        Liveness::Unknown
    }
}

/// A record nothing runs, held so that one writer at a time adds to it from outside, and may cut
/// off what a process that went left half written.
pub struct Alone {
    _record: Locked,
    _held: Locked,
}

/// Holds a record nothing runs. None, without waiting, where its run or a chat carried on holds
/// it, or its lock cannot be taken.
///
/// Its lock is shared, so that it reads as stopped meanwhile, as it is; its record is held
/// exclusively, and waited for.
pub fn alone(at: &Path) -> Option<Alone> {
    held_alone(at).ok().flatten()
}

/// As [`alone`], failing where it is not known that another holds it, or that it has no lock.
fn held_alone(at: &Path) -> io::Result<Option<Alone>> {
    let held = lock_of(at).and_then(|lock| locked(lock, libc::LOCK_SH | libc::LOCK_NB));
    let held = match held {
        Err(why) if matches!(why.kind(), ErrorKind::NotFound | ErrorKind::WouldBlock) => {
            return Ok(None);
        }
        held => held.map_err(|why| named(&at.join(HELD), &why))?,
    };
    // Open for writing, as an exclusive lock over NFS wants it.
    let record = OpenOptions::new()
        .append(true)
        .custom_flags(libc::O_NOFOLLOW)
        .open(journal(at));
    let record = record.and_then(|record| locked(record, libc::LOCK_EX));
    Ok(Some(Alone {
        _record: record.map_err(|why| named(&journal(at), &why))?,
        _held: held,
    }))
}

/// An error with the file it is of.
fn named(at: &Path, why: &io::Error) -> io::Error {
    io::Error::new(why.kind(), format!("{}: {why}", at.display()))
}

/// Appends one line to a record from outside whatever writes it.
pub fn note(at: &Path, name: &str, said: Map<String, Value>) -> io::Result<()> {
    let only = alone(at);
    appended(&journal(at), &event(name, said), only.is_some(), false)
}

/// Writes down how one ended whose process went, where nothing holds it, and says whether it did.
///
/// Only one that process opened last, in the workspace it ran, that did not end. One held, or
/// that cannot be locked or read whole, or imported since, is left as it is.
pub fn settled(at: &Path, how: &str, pid: u32, workspace: &str) -> bool {
    ends(at, how, pid, workspace).unwrap_or(false)
}

/// As [`settled`], failing where whether it is that process's to end cannot be told now, or its
/// end cannot be written.
fn ends(at: &Path, how: &str, pid: u32, workspace: &str) -> Result<bool, Unsettled> {
    // Read before it is held too: nothing that is not that process's may stand in the way.
    if !left_by(at, pid, workspace).map_err(Unsettled::Unread)? {
        return Ok(false);
    }
    ends_own(at, how, pid, workspace).map_err(Unsettled::Own)
}

/// As [`ends`], of one that was that process's to end as it was last read.
fn ends_own(at: &Path, how: &str, pid: u32, workspace: &str) -> io::Result<bool> {
    let Some(_only) = held_alone(at)? else {
        return Ok(false);
    };
    if !left_by(at, pid, workspace)? {
        return Ok(false);
    }
    let ended = event("ended", Map::from_iter([("how".to_owned(), json!(how))]));
    let written = appended(&journal(at), &ended, true, false);
    written.map_err(|why| named(&journal(at), &why))?;
    Ok(true)
}

/// Whether a process opened a record last, in a workspace, and wrote no end of it. One that is
/// broken says of nobody that it did; one that cannot be read may.
fn left_by(at: &Path, pid: u32, workspace: &str) -> io::Result<bool> {
    let read = match record(&journal(at)) {
        Err(why) if why.kind() == ErrorKind::NotFound => return Ok(false),
        read => read.map_err(|why| named(&journal(at), &why))?,
    };
    let events = read.whole().unwrap_or_default().events;
    let last = events.iter().rposition(|one| is(one, "reopened"));
    let opening = &events[last.unwrap_or(0)..];
    let said = |one: &Event, name: &str, value: Value| one.get(name) == Some(&value);
    Ok(opening
        .first()
        .is_some_and(|one| said(one, "pid", json!(pid)))
        && said(&events[0], "workspace", json!(workspace))
        && !opening
            .iter()
            .any(|one| is(one, "ended") || is(one, "imported")))
}

/// Why not everything a dead runner left is settled.
#[derive(Debug)]
pub enum Unsettled {
    /// One of its own could not be ended.
    Own(io::Error),
    /// One could not be read, which says of nobody that it is theirs.
    Unread(io::Error),
}

impl Unsettled {
    /// Whether it stays as long as nobody changes a file's mode, owner or kind. Any other, as that
    /// of a full disk, may pass by itself.
    pub fn lasts(&self) -> bool {
        use ErrorKind::{IsADirectory, NotADirectory, PermissionDenied};
        let (Self::Own(why) | Self::Unread(why)) = self;
        matches!(why.kind(), PermissionDenied | IsADirectory | NotADirectory)
    }

    /// Which of several is told: what may pass, which is worth another try whatever else is not,
    /// and then what is the runner's own.
    fn weight(&self) -> (bool, bool) {
        (!self.lasts(), matches!(self, Self::Own(_)))
    }
}

impl std::fmt::Display for Unsettled {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        let (Self::Own(why) | Self::Unread(why)) = self;
        why.fmt(f)
    }
}

impl std::error::Error for Unsettled {}

/// Ends as failed every epic and chat of a workspace that a runner which died left without an
/// end, each with a line saying so in its `host.log`.
///
/// `started` is when the runner did, in seconds since 1970: a record not written since is none
/// of its. `status` is what it exited with, or None where nobody saw it end. Fails with why one
/// of them could not be ended, or one could not be read, once the others are ended.
pub fn settles(
    places: &Places,
    workspace: &str,
    pid: u32,
    started: f64,
    status: Option<i32>,
) -> Result<(), Unsettled> {
    let mut failed: Option<Unsettled> = None;
    let how = status.map_or(String::new(), |status| format!(" (status {status})"));
    let at = Path::new(workspace);
    for one in every_record(places, at) {
        let ended = one.map_err(|(at, why)| Unsettled::Unread(named(&at, &why)));
        let ended = ended.and_then(|(one, about)| {
            let written = about.mtime() as f64 + about.mtime_nsec() as f64 / 1e9;
            let ended = written >= started && ends(&one, "failed", pid, workspace)?;
            Ok(ended.then_some(one))
        });
        let one = match ended {
            Ok(Some(one)) => one,
            Ok(None) => continue,
            Err(why) => {
                let most = failed.as_ref().map(Unsettled::weight);
                if most.is_none_or(|most| most < why.weight()) {
                    failed = Some(why);
                }
                continue;
            }
        };
        let said = format!("the runner running this died{how}\n");
        adds(&one.join(HOST_LOG), said.as_bytes());
    }
    failed.map_or(Ok(()), Err)
}

#[cfg(test)]
mod tests {
    use std::os::unix::fs::PermissionsExt;

    use super::super::files::guard;
    use super::*;

    /// EpicRow.how: whether an epic whose end is written goes is told by its lock alone, just as
    /// all that is asked of any other tells it.
    #[test]
    fn whether_an_ended_epic_goes_is_told_by_its_lock_alone() {
        let root = tempfile::tempdir().unwrap();
        let at = root.path();
        let lock = at.join(HELD);
        let makes = || File::create(&lock).unwrap();
        let ends = |held: Option<&File>| {
            let mut began = json!({"event": "began", "at": "2026-01-01T00:00:00Z", "flow": "f"});
            if let Some(held) = held {
                began["held"] = Value::Object(guard(held).unwrap());
            }
            let ended = json!({"event": "ended", "at": "2026-01-01T00:00:01Z", "how": "done"});
            std::fs::write(journal(at), format!("{began}\n{ended}\n")).unwrap();
        };
        let goes = |expected: bool, what: &str| {
            assert_eq!(still_held(at), expected, "{what}");
            assert_eq!(going(at), expected, "{what}");
        };

        ends(None);
        goes(false, "no lock");
        let own = makes();
        for held in [None, Some(&own)] {
            ends(held);
            goes(false, "a free lock");
            own.lock().unwrap();
            goes(true, "a held lock");
            own.unlock().unwrap();
            own.lock_shared().unwrap();
            goes(false, "a lock others only ask of");
            own.unlock().unwrap();
        }
        std::fs::set_permissions(&lock, PermissionsExt::from_mode(0o000)).unwrap();
        goes(false, "a lock that cannot be opened");

        // The one it began with is kept open, so that no other file is given its number.
        std::fs::remove_file(&lock).unwrap();
        let other = makes();
        goes(false, "another's free lock");
        other.lock().unwrap();
        goes(true, "another's held lock");
        std::fs::remove_file(&lock).unwrap();
        std::os::unix::fs::symlink(journal(at), &lock).unwrap();
        goes(false, "a link");
    }
}

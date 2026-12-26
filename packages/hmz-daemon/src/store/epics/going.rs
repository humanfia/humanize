//! Whether the run an epic is of is going, as the lock it holds while it does says.

use std::fs::File;
use std::io::{self, BufRead, BufReader, ErrorKind};
use std::os::unix::fs::MetadataExt;
use std::path::Path;

use serde_json::Value;

use super::framed::{Event, framed, parsed};
use super::read::{is, unread};
use super::{JOURNAL, absent, journal, locks, name_of, unlinked};
use crate::epic::HELD;

/// Whether a run is going. What cannot be told is never read as ended.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Liveness {
    Running,
    Stopped,
    Unknown,
}

impl Liveness {
    pub fn word(self) -> &'static str {
        match self {
            Self::Running => "running",
            Self::Stopped => "stopped",
            Self::Unknown => "unknown",
        }
    }
}

/// An epic's `began`, read alone: None for no epic.
pub(super) fn first(at: &Path) -> io::Result<Option<Event>> {
    let file = match File::open(at.join(JOURNAL)) {
        Err(why) if absent(&why) => return Ok(None),
        file => file?,
    };
    let mut reading = BufReader::new(file);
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
    let whole = line.last() == Some(&b'\n');
    match parsed(&line).filter(|_| whole) {
        Some(Value::Object(said)) if is(&said, "began") => Ok(Some(said)),
        _ => Err(unread("its record does not begin as an epic's does")),
    }
}

/// Whether the run of an epic, or of a chat, is going, here or in any other process.
pub fn liveness(at: &Path) -> Liveness {
    let held = match unlinked(&at.join(HELD), false) {
        Ok(held) => held,
        Err(why) => return unheld(at, why.kind() == ErrorKind::NotFound),
    };
    let free = locks(&held, libc::LOCK_SH | libc::LOCK_NB).and_then(|()| began_with(at, &held));
    match free {
        Ok(true) => Liveness::Stopped,
        Ok(false) => unheld(at, true),
        Err(why) if why.kind() == ErrorKind::WouldBlock => Liveness::Running,
        Err(_) => unheld(at, false),
    }
}

/// Whether a run is going that no lock can say of, as its record says: `alone` where there is
/// no lock of it here, so that one brought in from elsewhere is stopped here too.
fn unheld(at: &Path, alone: bool) -> Liveness {
    let events = match std::fs::read(journal(at)) {
        Ok(data) => framed(&data).0,
        Err(why) if why.kind() == ErrorKind::NotFound => return Liveness::Stopped,
        Err(_) => return Liveness::Unknown,
    };
    let last = events.iter().rposition(|one| is(one, "reopened"));
    let opening = &events[last.map_or(0, |at| at + 1)..];
    let says = |event| opening.iter().any(|one| is(one, event));
    if says("ended") || alone && says("imported") {
        Liveness::Stopped
    } else {
        Liveness::Unknown
    }
}

/// Whether a lock is the file the epic's `began` says its run held: a copy of the epic taken
/// while it ran has a lock of its own, which nothing holds.
fn began_with(at: &Path, held: &File) -> io::Result<bool> {
    let began = first(at)?;
    let Some(said) = began.as_ref().and_then(|began| began.get("held")) else {
        return Ok(true);
    };
    let handle = said.get("handle");
    let named = handle.is_none_or(|one| one.as_str().is_some_and(|one| !one.is_empty()));
    let ino = said.get("ino").and_then(Value::as_u64);
    let (Some(ino), true) = (ino, named) else {
        let name = name_of(at);
        return Err(unread(format!("{name} says not which file its lock is")));
    };
    if held.metadata()?.ino() != ino {
        return Ok(false);
    }
    match handle.and_then(Value::as_str) {
        Some(said) => Ok(handled(held)? == said),
        None => Ok(true),
    }
}

/// The handle Linux's file system gives an open file, `<type>:<hex>`, or "" where it gives
/// none: what no copy of the file has, even one that keeps its number.
#[cfg(target_os = "linux")]
fn handled(held: &File) -> io::Result<String> {
    use std::os::fd::AsRawFd;

    const MOST: usize = 128;
    #[repr(C)]
    struct Handle {
        bytes: libc::c_uint,
        kind: libc::c_int,
        held: [u8; MOST],
    }
    let mut handle = Handle {
        bytes: MOST as libc::c_uint,
        kind: 0,
        held: [0; MOST],
    };
    let mut mount: libc::c_int = 0;
    // SAFETY: the kernel writes at most `bytes` bytes after the header, which `held` has.
    let done = unsafe {
        libc::syscall(
            libc::SYS_name_to_handle_at,
            held.as_raw_fd(),
            c"".as_ptr(),
            &raw mut handle,
            &raw mut mount,
            libc::AT_EMPTY_PATH,
        )
    };
    if done != 0 {
        let why = io::Error::last_os_error();
        return match why.raw_os_error() {
            Some(libc::EOPNOTSUPP | libc::ENOSYS) => Ok(String::new()),
            _ => Err(why),
        };
    }
    let said = hex::encode(&handle.held[..handle.bytes as usize]);
    Ok(format!("{}:{said}", handle.kind))
}

#[cfg(not(target_os = "linux"))]
fn handled(_: &File) -> io::Result<String> {
    Ok(String::new())
}

#[cfg(test)]
mod tests {
    use serde_json::json;

    use super::*;

    #[test]
    fn a_run_goes_while_its_own_lock_is_held() {
        let root = tempfile::tempdir().unwrap();
        let at = root.path();
        let says = |lines: &[Value]| {
            let said: String = lines.iter().map(|one| format!("{one}\n")).collect();
            std::fs::write(at.join(JOURNAL), said).unwrap();
        };
        assert_eq!(liveness(at), Liveness::Stopped);
        says(&[json!({"event": "began"})]);
        assert_eq!(liveness(at), Liveness::Unknown);
        let lock = File::create(at.join(HELD)).unwrap();
        assert_eq!(liveness(at), Liveness::Stopped);

        let ino = lock.metadata().unwrap().ino();
        let handle = handled(&lock).unwrap();
        for (said, went) in [
            (json!({"ino": ino}), Liveness::Stopped),
            (json!({"ino": ino + 1}), Liveness::Unknown),
            (json!({"ino": ino, "handle": "1:00"}), Liveness::Unknown),
            (json!({"ino": ino, "handle": ""}), Liveness::Unknown),
            (json!({}), Liveness::Unknown),
        ] {
            says(&[json!({"event": "began", "held": said})]);
            assert_eq!(liveness(at), went, "{said}");
        }
        if !handle.is_empty() {
            says(&[json!({"event": "began", "held": {"ino": ino, "handle": handle}})]);
            assert_eq!(liveness(at), Liveness::Stopped);
        }
        locks(&lock, libc::LOCK_EX | libc::LOCK_NB).unwrap();
        says(&[json!({"event": "began"}), json!({"event": "ended"})]);
        assert_eq!(liveness(at), Liveness::Running);
        drop(lock);
        std::fs::remove_file(at.join(HELD)).unwrap();
        assert_eq!(liveness(at), Liveness::Stopped);
        says(&[json!({"event": "began"}), json!({"event": "imported"})]);
        assert_eq!(liveness(at), Liveness::Stopped);
    }
}

//! Whether an epic's run is going: its lock says so, held by the process running it.

use std::fs::{File, OpenOptions};
use std::io::{self, ErrorKind};
use std::os::fd::AsRawFd;
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::path::Path;

use serde_json::{Value, json};

use super::record::{JOURNAL, Line, first, framed, is};
use crate::epic::{CHATTED, HELD};

/// Whether a run goes. Not known is never read as ended.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Liveness {
    Running,
    Stopped,
    Unknown,
}

/// Which file a run's lock is, as its `began` says it under `held`: its inode, and the handle the
/// file system gives it where it gives one, which no copy of the epic has.
pub fn guard(held: &File) -> io::Result<Value> {
    let mut said = json!({"ino": held.metadata()?.ino()});
    if let Some(handle) = handle(held)? {
        said["handle"] = json!(handle);
    }
    Ok(said)
}

/// The handle Linux's file system gives an open file, `<type>:<hex>`; None where none is given.
#[cfg(target_os = "linux")]
fn handle(held: &File) -> io::Result<Option<String>> {
    const MOST: usize = 128;
    #[repr(C)]
    struct Handle {
        bytes: libc::c_uint,
        kind: libc::c_int,
        handle: [u8; MOST],
    }
    let mut given = Handle {
        bytes: MOST as libc::c_uint,
        kind: 0,
        handle: [0; MOST],
    };
    let mut mount: libc::c_int = 0;
    // SAFETY: the path is empty and ended, the handle says how much it holds, and both it and the
    // mount outlive the call.
    let done = unsafe {
        libc::syscall(
            libc::SYS_name_to_handle_at,
            held.as_raw_fd(),
            c"".as_ptr(),
            &raw mut given,
            &raw mut mount,
            libc::AT_EMPTY_PATH,
        )
    };
    if done != 0 {
        let why = io::Error::last_os_error();
        return match why.raw_os_error() {
            Some(libc::EOPNOTSUPP | libc::ENOSYS) => Ok(None),
            _ => Err(why),
        };
    }
    let said = hex::encode(&given.handle[..given.bytes as usize]);
    Ok(Some(format!("{}:{said}", given.kind)))
}

#[cfg(not(target_os = "linux"))]
fn handle(_: &File) -> io::Result<Option<String>> {
    Ok(None)
}

/// Whether the run an epic, or a chat, is of is going, here or in any other process.
pub fn liveness(epic: &Path) -> Liveness {
    let held = OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW)
        .open(epic.join(HELD));
    let held = match held {
        Ok(held) => held,
        Err(why) => return unheld(epic, why.kind() == ErrorKind::NotFound),
    };
    // SAFETY: a lock asked for on a descriptor that is open.
    let locked = unsafe { libc::flock(held.as_raw_fd(), libc::LOCK_SH | libc::LOCK_NB) };
    if locked != 0 {
        return match io::Error::last_os_error().raw_os_error() {
            Some(libc::EWOULDBLOCK) => Liveness::Running,
            _ => unheld(epic, false),
        };
    }
    match began_with(epic, &held) {
        Ok(true) => Liveness::Stopped,
        Ok(false) => unheld(epic, true),
        Err(_) => unheld(epic, false),
    }
}

/// Whether a lock is the one its epic began with; true where its `began` says none.
fn began_with(epic: &Path, held: &File) -> io::Result<bool> {
    let Some(said) = first(epic)?.and_then(|mut one| one.shift_remove("held")) else {
        return Ok(true);
    };
    let ino = said["ino"].as_number().filter(|one| !one.is_f64());
    let named = said.get("handle").map(|one| one.as_str().unwrap_or(""));
    let Some(ino) = ino.filter(|_| named != Some("")) else {
        return Err(io::Error::other("it says not which file its lock is"));
    };
    if ino.as_u64() != Some(held.metadata()?.ino()) {
        return Ok(false);
    }
    Ok(match named {
        Some(named) => handle(held)?.as_deref() == Some(named),
        None => true,
    })
}

/// What a record says of a run no lock can say of. `imported` where it has no lock at all, or
/// another: then one imported from elsewhere is stopped here too.
fn unheld(epic: &Path, imported: bool) -> Liveness {
    let own = epic.join(JOURNAL);
    let at = if own.is_file() {
        own
    } else {
        epic.join(CHATTED)
    };
    let events = match std::fs::read(at) {
        Ok(data) => framed(&data).0,
        Err(why) if why.kind() == ErrorKind::NotFound => return Liveness::Stopped,
        Err(_) => return Liveness::Unknown,
    };
    let since = events.iter().rposition(|one| is(one, "reopened"));
    let last = &events[since.map_or(0, |at| at + 1)..];
    let says = |event: &str| last.iter().any(|one: &Line| is(one, event));
    if says("ended") || (imported && says("imported")) {
        Liveness::Stopped
    } else {
        Liveness::Unknown
    }
}

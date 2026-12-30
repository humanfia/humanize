//! How a record's files are written: appended to a line at a time, made whole or not at all,
//! made to last a crash of the machine, and locked.

use std::fs::{DirBuilder, File, OpenOptions};
use std::io::{self, ErrorKind, Read, Seek, SeekFrom, Write};
use std::os::fd::AsRawFd;
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt, PermissionsExt};
use std::path::Path;
use std::time::{Duration, Instant};

use crate::wire::pyjson::{self, Style, quoted};
use serde_json::{Map, Value, json};

/// How long one that would hold a record alone waits for those that only read it.
const READING: Duration = Duration::from_secs(1);

/// What the system calls an error, with no number after it.
pub fn strerror(why: &io::Error) -> String {
    let Some(number) = why.raw_os_error() else {
        return why.to_string();
    };
    let said = io::Error::from_raw_os_error(number).to_string();
    let numbered = format!(" (os error {number})");
    said.strip_suffix(&numbered).unwrap_or(&said).to_owned()
}

/// An error as Python says it whole, the file it is of after it.
pub fn whole(why: &io::Error, at: &Path) -> String {
    match why.raw_os_error() {
        Some(number) => {
            let at = quoted(&at.to_string_lossy());
            format!("[Errno {number}] {}: {at}", strerror(why))
        }
        None => why.to_string(),
    }
}

/// An error as Python says it whole of a file that is open, whose name it then does not say.
pub fn numbered(why: &io::Error) -> String {
    let number = why.raw_os_error();
    number.map_or_else(
        || why.to_string(),
        |number| format!("[Errno {number}] {}", strerror(why)),
    )
}

/// Why a line was not written to a record that is there, as Python says it whole: one that could
/// be opened and has no room is not named.
pub fn unwritten(why: &io::Error, at: &Path) -> String {
    match why.kind() {
        ErrorKind::StorageFull | ErrorKind::QuotaExceeded | ErrorKind::FileTooLarge => {
            numbered(why)
        }
        _ => whole(why, at),
    }
}

/// Makes a directory of `mode`, where there is none, and those missing above it as the umask has
/// them. Where one cannot be made, the error says which, as Python says it whole.
pub fn makes(at: &Path, mode: u32) -> io::Result<()> {
    let make = || DirBuilder::new().mode(mode).create(at);
    let mut made = make();
    let is_orphan = made
        .as_ref()
        .is_err_and(|why| why.kind() == ErrorKind::NotFound);
    let above = at
        .parent()
        .filter(|one| is_orphan && !one.as_os_str().is_empty());
    if let Some(above) = above {
        makes(above, 0o777)?;
        made = make();
    }
    match made {
        Err(_) if at.is_dir() => Ok(()),
        made => made.map_err(|why| io::Error::new(why.kind(), whole(&why, at))),
    }
}

/// Appends one line to a record, whole, in one write, on a line of its own.
///
/// Where the record ends partway through a line, which a process that died writing it left,
/// that is cut off where `cut`: for one alone to do that holds the record.
pub fn appended(at: &Path, line: &Value, cut: bool, synced: bool) -> io::Result<()> {
    let mut said = pyjson::dumps(line, Style::DEFAULT).into_bytes();
    said.push(b'\n');
    let mut file = OpenOptions::new()
        .read(true)
        .append(true)
        .create(true)
        .open(at)?;
    let end = file.seek(SeekFrom::End(0))?;
    if end > 0 {
        let mut last = [0];
        file.seek(SeekFrom::Start(end - 1))?;
        file.read_exact(&mut last)?;
        if last != *b"\n" {
            if cut {
                let whole = std::fs::read(at)?;
                let kept = whole
                    .iter()
                    .rposition(|one| *one == b'\n')
                    .map_or(0, |at| at + 1);
                file.set_len(kept as u64)?;
            } else {
                said.insert(0, b'\n');
            }
        }
    }
    file.write_all(&said)?;
    if synced { file.sync_all() } else { Ok(()) }
}

/// Makes what a file holds, or which names a directory holds, last a crash of the machine. A
/// file system that syncs no directory is taken at its word.
pub fn synced(at: &Path) -> io::Result<()> {
    match File::open(at)?.sync_all() {
        Err(why) if at.is_dir() => match why.raw_os_error() {
            Some(libc::EINVAL | libc::ENOTSUP) => Ok(()),
            _ => Err(why),
        },
        done => done,
    }
}

/// Makes a file that is not there yet, whole, and on disk before it is there: of two making it
/// at once one does, and the other is told `AlreadyExists`.
pub fn creates(at: &Path, said: &[u8], mode: u32) -> io::Result<()> {
    let name = at.file_name().unwrap_or_default().to_string_lossy();
    let which = hex::encode(rand::random::<[u8; 8]>());
    let beside = at.with_file_name(format!(".{name}.{which}.new"));
    let mut file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .custom_flags(libc::O_NOFOLLOW)
        .open(&beside)?;
    let made = file
        // Exactly, which is more than the umask allows.
        .set_permissions(std::fs::Permissions::from_mode(mode))
        .and_then(|()| file.write_all(said))
        .and_then(|()| file.sync_all())
        // The name as it is, never followed.
        .and_then(|()| std::fs::hard_link(&beside, at));
    let _ = std::fs::remove_file(&beside);
    made
}

/// An open file held locked by this process.
#[derive(Debug)]
pub(super) struct Locked(File);

impl std::ops::Deref for Locked {
    type Target = File;

    fn deref(&self) -> &File {
        &self.0
    }
}

impl Drop for Locked {
    fn drop(&mut self) {
        // Said, rather than left to its closing: a process being started this moment has the file
        // open too until it runs its own program, and would keep it locked till then.
        // SAFETY: a plain system call on a descriptor this holds open.
        unsafe { libc::flock(self.0.as_raw_fd(), libc::LOCK_UN) };
    }
}

/// Locks an open file as `flock` is told: `WouldBlock` where it is told not to wait and another
/// holds it.
pub(super) fn locked(file: File, how: i32) -> io::Result<Locked> {
    loop {
        // SAFETY: a plain system call on a descriptor this holds open.
        if unsafe { libc::flock(file.as_raw_fd(), how) } == 0 {
            return Ok(Locked(file));
        }
        let why = io::Error::last_os_error();
        if why.kind() != ErrorKind::Interrupted {
            return Err(why);
        }
    }
}

/// Holds what says a run is going, for as long as this is. None where it cannot be held, which is
/// a run that cannot say it goes; `WouldBlock` where another process holds it.
///
/// One `made` just now, for a record of its own, is taken away again where it cannot be held: a
/// lock that is free would say its process went.
pub(super) fn hold(at: &Path, made: bool) -> io::Result<Option<Locked>> {
    let opened = OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .mode(0o600)
        .open(at);
    let Ok(file) = opened else {
        return Ok(None);
    };
    match locked(file, libc::LOCK_EX | libc::LOCK_NB) {
        Ok(held) => Ok(Some(held)),
        Err(why) if why.kind() == ErrorKind::WouldBlock => Err(why),
        Err(_) => {
            if made {
                std::fs::remove_file(at)?;
            }
            Ok(None)
        }
    }
}

/// Holds what says a run is going, as [`hold`] does, waiting a moment for whoever only asks of it
/// or adds to its record from outside: they share it, where a run holds it alone.
pub(super) fn hold_from_readers(at: &Path) -> io::Result<Option<Locked>> {
    let until = Instant::now() + READING;
    loop {
        let why = match hold(at, false) {
            Err(why) if why.kind() == ErrorKind::WouldBlock => why,
            held => return held,
        };
        let shared = locked(File::open(at)?, libc::LOCK_SH | libc::LOCK_NB);
        if shared.is_err() || Instant::now() >= until {
            return Err(why);
        }
        drop(shared);
        std::thread::sleep(Duration::from_millis(1));
    }
}

/// Which file a run's lock is, as its epic's `began` says it: its inode, and the handle its file
/// system gives it where that gives one. A copy of the epic holds another file.
pub(super) fn guard(held: &File) -> io::Result<Map<String, Value>> {
    let mut said = Map::new();
    said.insert("ino".into(), json!(held.metadata()?.ino()));
    let handle = handle(held)?;
    if !handle.is_empty() {
        said.insert("handle".into(), json!(handle));
    }
    Ok(said)
}

/// Whether an open lock is the file a record says its lock is. None where the record says not
/// which file that is.
pub(super) fn same(said: &Value, held: &File) -> io::Result<Option<bool>> {
    let Some(ino) = said.get("ino").filter(|one| one.is_i64() || one.is_u64()) else {
        return Ok(None);
    };
    let named = match said.get("handle") {
        None => None,
        Some(Value::String(one)) if !one.is_empty() => Some(one),
        Some(_) => return Ok(None),
    };
    if ino.as_u64() != Some(held.metadata()?.ino()) {
        return Ok(Some(false));
    }
    let Some(named) = named else {
        return Ok(Some(true));
    };
    Ok(Some(handle(held)? == *named))
}

/// The handle Linux's file system gives an open file, `<type>:<hex>`, or "" where it gives none.
#[cfg(target_os = "linux")]
fn handle(held: &File) -> io::Result<String> {
    const MOST: usize = 128;
    #[repr(C)]
    struct Handle {
        bytes: libc::c_uint,
        kind: libc::c_int,
        handle: [u8; MOST],
    }
    let mut named = Handle {
        bytes: MOST as libc::c_uint,
        kind: 0,
        handle: [0; MOST],
    };
    let mut mount: libc::c_int = 0;
    // SAFETY: the kernel reads the empty path, and writes one handle of at most the length it is
    // told and one mount id, each into what is here for it.
    let done = unsafe {
        libc::syscall(
            libc::SYS_name_to_handle_at,
            held.as_raw_fd(),
            c"".as_ptr(),
            &raw mut named,
            &raw mut mount,
            libc::AT_EMPTY_PATH,
        )
    };
    if done == 0 {
        let handle = hex::encode(&named.handle[..(named.bytes as usize).min(MOST)]);
        return Ok(format!("{}:{handle}", named.kind));
    }
    let why = io::Error::last_os_error();
    match why.raw_os_error() {
        // What a file system that can give none says, and a kernel with no such call.
        Some(libc::EOPNOTSUPP | libc::ENOSYS) => Ok(String::new()),
        _ => Err(why),
    }
}

#[cfg(not(target_os = "linux"))]
fn handle(_: &File) -> io::Result<String> {
    Ok(String::new())
}

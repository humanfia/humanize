//! The files of this machine. Every function blocks for as long as the disk takes.

use std::collections::VecDeque;
use std::ffi::{OsStr, OsString};
use std::fs::{self, File, Metadata, Permissions};
use std::io::{self, Read, Write};
use std::os::fd::{AsFd, BorrowedFd};
use std::os::unix::fs::{MetadataExt, OpenOptionsExt, PermissionsExt};
use std::path::{Component, Path, PathBuf};

use nix::errno::Errno;
use nix::fcntl::{AtFlags, OFlag, openat, renameat};
use nix::sys::stat::{Mode, SFlag, fchmod, fstatat};
use nix::unistd::{UnlinkatFlags, unlinkat};

use super::beneath::{Last, reach};
use crate::envs::{names::random, paths};
use crate::seam::env::{Entry, EntryKind};

/// The bits of a mode that `chmod` sets.
const MODE: u32 = 0o7777;

fn temporary() -> String {
    format!(".{}.hmz-tmp", random::<6>())
}

/// Removes a file unless it was kept.
struct Passing<F: Fn()>(Option<F>);

impl<F: Fn()> Drop for Passing<F> {
    fn drop(&mut self) {
        if let Some(removes) = &self.0 {
            removes();
        }
    }
}

/// Closes a file that was written, for what a network file system says only then: that there was
/// no room for what it took.
fn closed(file: File) -> io::Result<()> {
    Ok(nix::unistd::close(file)?)
}

/// Replaces a file whole: written beside it and renamed over it, with its mode kept.
pub fn write(path: &Path, data: &[u8]) -> io::Result<()> {
    replaces(path, data, closed)
}

fn replaces(path: &Path, data: &[u8], closes: fn(File) -> io::Result<()>) -> io::Result<()> {
    let path = if path.is_symlink() {
        resolved(path)?
    } else {
        path.to_owned()
    };
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)?;
    }
    let was = match fs::metadata(&path) {
        Ok(was) => Some(was.mode() & MODE),
        Err(why) if why.kind() == io::ErrorKind::NotFound => None,
        Err(why) => return Err(why),
    };
    let beside = path.with_file_name(temporary());
    let mut open = fs::OpenOptions::new();
    // Never to be read by whoever may not read what it replaces.
    let mut out = open
        .write(true)
        .create_new(true)
        .mode(was.unwrap_or(0o666))
        .open(&beside)?;
    let mut passing = Passing(Some(|| {
        let _ = fs::remove_file(&beside);
    }));
    out.write_all(data)?;
    if let Some(was) = was {
        out.set_permissions(Permissions::from_mode(was))?;
    }
    closes(out)?;
    fs::rename(&beside, &path)?;
    passing.0 = None;
    Ok(())
}

/// Where a path leads, its links followed, whether or not anything is there.
fn resolved(path: &Path) -> io::Result<PathBuf> {
    let whole = std::path::absolute(path)?;
    let words = |path: &Path| -> Vec<OsString> {
        let words = path.components().filter_map(|one| match one {
            Component::Normal(name) => Some(name.to_owned()),
            Component::ParentDir => Some(OsString::from("..")),
            _ => None,
        });
        words.collect()
    };
    let mut todo: VecDeque<OsString> = words(&whole).into();
    let mut at = PathBuf::from("/");
    let mut hops = 0;
    while let Some(name) = todo.pop_front() {
        if name == ".." {
            at.pop();
            continue;
        }
        let next = at.join(&name);
        let Ok(target) = fs::read_link(&next) else {
            at = next;
            continue;
        };
        hops += 1;
        if hops > 40 {
            return Err(Errno::ELOOP.into());
        }
        if target.is_absolute() {
            at = PathBuf::from("/");
        }
        for one in words(&target).into_iter().rev() {
            todo.push_front(one);
        }
    }
    Ok(at)
}

/// What a file under a workspace holds, reached beneath it.
pub fn read_beneath(root: &str, path: &str) -> io::Result<Vec<u8>> {
    let (at, name) = reach(root, path, Last::Read)?;
    let flags = OFlag::O_RDONLY | OFlag::O_NOFOLLOW | OFlag::O_CLOEXEC;
    let mut file = File::from(openat(&at, name.as_os_str(), flags, Mode::empty())?);
    let mut held = Vec::new();
    file.read_to_end(&mut held)?;
    Ok(held)
}

/// Replaces a file under a workspace whole, beneath it: written beside where it lands in the
/// directory held open, and renamed over it there, with its mode kept.
pub fn write_beneath(root: &str, path: &str, data: &[u8]) -> io::Result<()> {
    replaces_beneath(root, path, data, closed)
}

fn replaces_beneath(
    root: &str,
    path: &str,
    data: &[u8],
    closes: fn(File) -> io::Result<()>,
) -> io::Result<()> {
    let (at, name) = reach(root, path, Last::Land)?;
    let was = mode_of(at.as_fd(), &name)?;
    let beside = temporary();
    let flags = OFlag::O_WRONLY | OFlag::O_CREAT | OFlag::O_EXCL;
    let flags = flags | OFlag::O_NOFOLLOW | OFlag::O_CLOEXEC;
    let mode = was.unwrap_or(Mode::from_bits_truncate(0o666));
    let mut out = File::from(openat(&at, beside.as_str(), flags, mode)?);
    let mut passing = Passing(Some(|| {
        let _ = unlinkat(&at, beside.as_str(), UnlinkatFlags::NoRemoveDir);
    }));
    out.write_all(data)?;
    if let Some(was) = was {
        fchmod(&out, was)?;
    }
    closes(out)?;
    renameat(&at, beside.as_str(), &at, name.as_os_str())?;
    passing.0 = None;
    Ok(())
}

/// The mode of the file of a name, None where there is none.
fn mode_of(at: BorrowedFd<'_>, name: &OsStr) -> nix::Result<Option<Mode>> {
    let was = match fstatat(at, name, AtFlags::AT_SYMLINK_NOFOLLOW) {
        Err(Errno::ENOENT) => return Ok(None),
        was => was?.st_mode,
    };
    let is_file = SFlag::from_bits_truncate(was) & SFlag::S_IFMT == SFlag::S_IFREG;
    Ok(is_file.then(|| Mode::from_bits_truncate(was)))
}

/// Makes a directory under a workspace and those above it, beneath it.
pub fn mkdir_beneath(root: &str, path: &str) -> io::Result<()> {
    reach(root, path, Last::Make)?;
    Ok(())
}

/// Removes a tree, making writable what stands in the way. One that is not there is no matter.
pub fn remove(path: &Path) -> io::Result<()> {
    let there = match path.symlink_metadata() {
        Ok(there) => there,
        Err(why) if gone(&why) => return Ok(()),
        Err(why) => return Err(why),
    };
    if !there.is_dir() {
        return match fs::remove_file(path) {
            Err(why) if why.kind() == io::ErrorKind::NotFound => Ok(()),
            done => done,
        };
    }
    // Out of its place first, so that the name is the whole tree or nothing however this ends,
    // and under a name ending in this process's id, which the next copy made beside it sweeps.
    let mut name = path.file_name().unwrap_or_default().to_owned();
    name.push(format!(
        ".part.gone.{}.{}",
        random::<4>(),
        std::process::id()
    ));
    let aside = path.with_file_name(name);
    let mode = there.mode() & MODE;
    let moved = match fs::rename(path, &aside) {
        // macOS moves no directory its owner may not write into.
        Err(why) if why.kind() == io::ErrorKind::PermissionDenied && mode & 0o200 == 0 => {
            fs::set_permissions(path, Permissions::from_mode(mode | 0o200))?;
            let moved = fs::rename(path, &aside);
            if moved.is_err() {
                fs::set_permissions(path, Permissions::from_mode(mode))?;
            }
            moved
        }
        moved => moved,
    };
    match moved {
        Err(why) if why.kind() == io::ErrorKind::NotFound => return Ok(()),
        moved => moved?,
    }
    match fs::remove_dir_all(&aside) {
        // A directory in it nobody may write into, or list, as a read-only module cache is.
        Err(why) if why.kind() == io::ErrorKind::PermissionDenied => {
            opens_up(&aside)?;
            fs::remove_dir_all(&aside)
        }
        done => done,
    }
}

/// Whether nothing is at a path, one that runs through a file among them.
fn gone(why: &io::Error) -> bool {
    use io::ErrorKind::{NotADirectory, NotFound};
    matches!(why.kind(), NotFound | NotADirectory)
}

/// Makes every directory of a tree one its owner may list, enter and write in, each before it is
/// looked into. Never through a link, whose mode is that of what it points to.
fn opens_up(dir: &Path) -> io::Result<()> {
    let mode = dir.symlink_metadata()?.mode() & MODE;
    fs::set_permissions(dir, Permissions::from_mode(mode | 0o700))?;
    for one in fs::read_dir(dir)? {
        let one = one?;
        if one.file_type()?.is_dir() {
            opens_up(&one.path())?;
        }
    }
    Ok(())
}

/// What one path is, a final link not followed.
pub fn entry(path: &Path, name: &OsStr) -> io::Result<Entry> {
    let there = path.symlink_metadata()?;
    let of = there.file_type();
    let kind = if of.is_dir() {
        EntryKind::Dir
    } else if of.is_symlink() {
        EntryKind::Link
    } else if of.is_file() {
        EntryKind::File
    } else {
        EntryKind::Other
    };
    let target = match kind {
        EntryKind::Link => Some(paths::pure(&fs::read_link(path)?.to_string_lossy())),
        _ => None,
    };
    Ok(Entry {
        name: name.to_string_lossy().into_owned(),
        kind,
        size: there.size(),
        mtime: changed(&there),
        target,
    })
}

fn changed(there: &Metadata) -> f64 {
    let whole = i128::from(there.mtime()) * 1_000_000_000 + i128::from(there.mtime_nsec());
    whole as f64 / 1e9
}

/// What a directory holds. What goes while it is looked at is left out.
pub fn list(path: &Path) -> io::Result<Vec<Entry>> {
    let mut held = Vec::new();
    for one in fs::read_dir(path)? {
        let one = one?;
        match entry(&one.path(), &one.file_name()) {
            Err(why) if why.kind() == io::ErrorKind::NotFound => {}
            entry => held.push(entry?),
        }
    }
    Ok(held)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// What a file held is still there where what replaces it could not be kept
    /// whole, which a full network file system says no sooner than as the file is closed.
    #[test]
    fn a_file_not_kept_as_it_was_closed_replaces_nothing() {
        let root = tempfile::tempdir().unwrap();
        let at = root.path().join("file");
        fs::write(&at, "held").unwrap();
        let full: fn(File) -> io::Result<()> = |_| Err(Errno::EDQUOT.into());
        let (dir, path) = (root.path().to_str().unwrap(), at.to_str().unwrap());

        for done in [
            replaces(&at, b"new", full),
            replaces_beneath(dir, path, b"new", full),
        ] {
            let why = done.unwrap_err();
            assert_eq!(why.raw_os_error(), Some(Errno::EDQUOT as i32));
            assert_eq!(fs::read(&at).unwrap(), b"held");
            assert_eq!(fs::read_dir(root.path()).unwrap().count(), 1);
        }
        write(&at, b"new").unwrap();
        assert_eq!(fs::read(&at).unwrap(), b"new");
    }
}

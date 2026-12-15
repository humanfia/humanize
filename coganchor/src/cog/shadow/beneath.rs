//! Everything the tree does to the mirror, done beneath its root ([`crate::beneath`]).
//!
//! Entry operations leave the last link untouched. Leave the local copy unchanged from outside
//! the session while a turn runs.

use std::ffi::{OsStr, OsString};
use std::fs::File;
use std::io::{self, Read, Write};
use std::os::fd::OwnedFd;

use nix::errno::Errno;
use nix::fcntl::{AtFlags, OFlag, openat, readlinkat, renameat};
use nix::sys::stat::{Mode, fchmod, fstat, fstatat, futimens};
use nix::sys::time::TimeSpec;
use nix::unistd::{UnlinkatFlags, ftruncate, symlinkat, unlinkat};

use super::FETCH_SUFFIX;
use crate::beneath::{Last, Root, Stat, entries, passing};
use crate::proto::json::{from_os, to_os};

impl Root {
    /// The directory holding the entry `path` names, and the entry's name. `EINVAL` for a path
    /// naming a directory reached as such, the root among them.
    fn entry(&self, path: &str) -> io::Result<(OwnedFd, OsString)> {
        match self.walk(path, Last::Entry)? {
            (at, Some(name)) => Ok((at, to_os(&name))),
            (_, None) => Err(Errno::EINVAL.into()),
        }
    }

    /// Whether the root holds nothing.
    pub(super) fn is_empty(&self) -> io::Result<bool> {
        Ok(entries(self.fd())?.next().transpose()?.is_none())
    }

    /// What `path` is, a link being itself (`lstat`).
    pub(super) fn lstat(&self, path: &str) -> io::Result<Stat> {
        Ok(Stat(match self.walk(path, Last::Entry)? {
            (at, Some(name)) => {
                fstatat(&at, to_os(&name).as_os_str(), AtFlags::AT_SYMLINK_NOFOLLOW)?
            }
            (at, None) => fstat(&at)?,
        }))
    }

    /// What the link `path` says.
    pub(super) fn read_link(&self, path: &str) -> io::Result<String> {
        let (at, name) = self.entry(path)?;
        Ok(from_os(&readlinkat(&at, name.as_os_str())?))
    }

    /// Makes `path` a directory, with each one leading to it, a link there followed to the
    /// directory it names; returns it, held open.
    pub(super) fn make_dirs(&self, path: &str) -> io::Result<OwnedFd> {
        self.walk(path, Last::MakeDirs).map(|(at, _)| at)
    }

    /// Makes `path` a link saying `target`, whatever that names.
    pub(super) fn symlink(&self, target: &str, path: &str) -> io::Result<()> {
        let (at, name) = self.entry(path)?;
        symlinkat(to_os(target).as_os_str(), &at, name.as_os_str())?;
        Ok(())
    }

    /// Removes the entry `path` names, a directory with everything in it. A directory reached
    /// as such, the root among them, is emptied and kept.
    pub(super) fn remove(&self, path: &str) -> io::Result<()> {
        match self.walk(path, Last::Entry)? {
            (at, Some(name)) => remove_in(&at, to_os(&name).as_os_str()),
            (at, None) => empty(&at),
        }
    }

    /// Makes `path` a new file of `size` bytes, none of them written, with `mode` and
    /// `mtime_ns`, where nothing is: a placeholder. Returns what it is once made.
    pub(super) fn place(
        &self,
        path: &str,
        size: i64,
        mode: u32,
        mtime_ns: i64,
    ) -> io::Result<Stat> {
        let (at, name) = self.entry(path)?;
        let file = made(&at, &name)?;
        if size > 0 {
            ftruncate(&file, size)?;
        }
        settled(&file, mode, mtime_ns)
    }

    /// Replaces `path` with `data`, `mode` and `mtime_ns` in one step: written to a file of its
    /// own made beside it, never one already there, and renamed over it. Returns what it is.
    pub(super) fn replace(
        &self,
        path: &str,
        data: &[u8],
        mode: u32,
        mtime_ns: i64,
    ) -> io::Result<Stat> {
        let (at, name) = self.entry(path)?;
        let (scratch, mut file) = loop {
            let scratch = OsString::from(format!(".{:016x}{FETCH_SUFFIX}", rand::random::<u64>()));
            match made(&at, &scratch) {
                Err(why) if why.kind() == io::ErrorKind::AlreadyExists => continue,
                file => break (scratch, file?),
            }
        };
        let placed = (|| -> io::Result<Stat> {
            file.write_all(data)?;
            let info = settled(&file, mode, mtime_ns)?;
            renameat(&at, scratch.as_os_str(), &at, name.as_os_str())?;
            Ok(info)
        })();
        if placed.is_err() {
            let _ = unlinkat(&at, scratch.as_os_str(), UnlinkatFlags::NoRemoveDir);
        }
        placed
    }

    /// The whole of the regular file `path`, and what it was as it was opened.
    pub(super) fn read(&self, path: &str) -> io::Result<(Vec<u8>, Stat)> {
        let (at, name) = self.entry(path)?;
        // Open nonblocking and check the file type on the descriptor.
        let flags = OFlag::O_RDONLY | OFlag::O_NOFOLLOW | OFlag::O_NONBLOCK | OFlag::O_CLOEXEC;
        let fd = openat(&at, name.as_os_str(), flags, Mode::empty())?;
        let info = Stat(fstat(&fd)?);
        if !info.is_file() {
            return Err(Errno::EINVAL.into());
        }
        let mut data = Vec::new();
        File::from(fd).read_to_end(&mut data)?;
        Ok((data, info))
    }

    /// The names in the directory `path` names, a link there followed to it.
    pub(super) fn names(&self, path: &str) -> io::Result<Vec<String>> {
        let (at, _) = self.walk(path, Last::Directory)?;
        entries(&at)?
            .map(|name| name.map(|name| from_os(&name)))
            .collect()
    }
}

/// A new file `name` in the directory `at`, made only where nothing is, readable by this user
/// alone until it is settled.
fn made(at: &OwnedFd, name: &OsStr) -> io::Result<File> {
    let flags =
        OFlag::O_WRONLY | OFlag::O_CREAT | OFlag::O_EXCL | OFlag::O_NOFOLLOW | OFlag::O_CLOEXEC;
    let fd = openat(at, name, flags, Mode::from_bits_truncate(0o600))?;
    Ok(File::from(fd))
}

/// Gives the file open at `file` its `mode` and, as both its times, `mtime_ns`; returns what
/// it is then.
fn settled(file: &File, mode: u32, mtime_ns: i64) -> io::Result<Stat> {
    fchmod(
        file,
        Mode::from_bits_truncate((mode & 0o7777) as libc::mode_t),
    )?;
    let at = TimeSpec::new(
        mtime_ns.div_euclid(1_000_000_000) as _,
        mtime_ns.rem_euclid(1_000_000_000) as _,
    );
    futimens(file, &at, &at)?;
    Ok(Stat(fstat(file)?))
}

/// Removes the entry `name` of the directory open at `at`, a directory with everything in it,
/// never through a link.
fn remove_in(at: &OwnedFd, name: &OsStr) -> io::Result<()> {
    let info = Stat(fstatat(at, name, AtFlags::AT_SYMLINK_NOFOLLOW)?);
    if info.is_dir() {
        empty(&openat(at, name, passing(), Mode::empty())?)?;
        unlinkat(at, name, UnlinkatFlags::RemoveDir)?;
    } else {
        unlinkat(at, name, UnlinkatFlags::NoRemoveDir)?;
    }
    Ok(())
}

/// Removes everything in the directory open at `dir`.
fn empty(dir: &OwnedFd) -> io::Result<()> {
    let names: Vec<_> = entries(dir)?.collect::<io::Result<_>>()?;
    for name in names {
        remove_in(dir, &name)?;
    }
    Ok(())
}

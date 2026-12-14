//! The mirror's root, held open, and everything the tree does to the mirror done beneath it.
//!
//! Each operation walks from the held root. Links are read by name relative to an open
//! directory, and parent steps use the directories already reached. Only absolute link
//! targets beneath this root are accepted. Entry operations leave the last link untouched.
//! Leave the local copy unchanged from outside the session while a turn runs.

use std::collections::VecDeque;
use std::ffi::{CStr, OsStr, OsString};
use std::fs::File;
use std::io::{self, Read, Write};
use std::os::fd::{AsRawFd, IntoRawFd, OwnedFd};
use std::os::unix::ffi::OsStrExt;
use std::path::{Path, PathBuf};

use nix::errno::Errno;
use nix::fcntl::{AtFlags, OFlag, open, openat, readlinkat, renameat};
use nix::sys::stat::{FileStat, Mode, fchmod, fstat, fstatat, futimens, mkdirat};
use nix::sys::time::TimeSpec;
use nix::unistd::{UnlinkatFlags, ftruncate, symlinkat, unlinkat};

use super::{FETCH_SUFFIX, MAX_LINK_HOPS, dirname, join};
use crate::fence::policy::search;
use crate::proto::json::{from_os, to_os};

/// What a walk that would leave the mirror fails with.
const ESCAPES: Errno = Errno::EXDEV;

/// Whether `why` is a walk that refused to leave the mirror.
pub(super) fn escapes(why: &io::Error) -> bool {
    why.raw_os_error() == Some(ESCAPES as i32)
}

/// How a directory on the way is opened: to search it, never through a link.
fn passing() -> OFlag {
    search() | OFlag::O_DIRECTORY | OFlag::O_NOFOLLOW
}

/// Open a single directory without following its entry, optionally creating it first.
fn directory(at: &OwnedFd, name: &OsStr, make: bool) -> nix::Result<OwnedFd> {
    match openat(at, name, passing(), Mode::empty()) {
        Err(Errno::ENOENT) if make => {
            match mkdirat(at, name, Mode::from_bits_truncate(0o777)) {
                Ok(()) | Err(Errno::EEXIST) => {}
                Err(errno) => return Err(errno),
            }
            openat(at, name, passing(), Mode::empty())
        }
        opened => opened,
    }
}

/// The components of a path, `.` and empty ones left out; `..` kept, for the walk to take.
fn components(path: &str) -> impl Iterator<Item = &str> {
    path.split('/').filter(|one| !one.is_empty() && *one != ".")
}

/// What of a path's last component a walk reaches.
#[derive(Clone, Copy, PartialEq, Eq)]
pub(in crate::cog) enum Last {
    /// The entry itself, a link not followed: the directory holding it, and its name.
    Entry,
    /// Whatever the entry names, links followed: the directory holding that, and its name.
    Referent,
    /// Follow links, allowing a missing final entry in its resolved parent.
    Creatable,
    /// The directory it names, links followed.
    Directory,
    /// A directory being materialized locally, including missing ancestors at startup.
    MakeDirs,
}

/// The mirror's root, held open for as long as the tree working in it lives.
#[derive(Debug)]
pub struct Root {
    fd: OwnedFd,
    /// Its path as the turn names it.
    named: PathBuf,
    /// The components of that path, as the wire spells them.
    parts: Vec<String>,
}

impl Root {
    /// The mirror at `path`, held open: reached from `/` one component at a time, none of them
    /// a link. Missing components are created relative to the directory already open.
    pub(super) fn open(path: &Path) -> io::Result<Root> {
        let said = from_os(path.as_os_str());
        let parts: Vec<String> = components(&said).map(str::to_owned).collect();
        if !said.starts_with('/') || parts.iter().any(|one| one == "..") {
            return Err(Errno::EINVAL.into());
        }
        let mut fd = open("/", passing(), Mode::empty())?;
        for one in &parts {
            fd = directory(&fd, &to_os(one), true)?;
        }
        Ok(Root {
            fd,
            named: path.to_path_buf(),
            parts,
        })
    }

    /// The mirror's path, as the turn names it.
    pub(super) fn named(&self) -> &Path {
        &self.named
    }

    /// The components of `path` below the root, or [`ESCAPES`] for a path that is not beneath
    /// it as it is spelled.
    fn below(&self, path: &str) -> io::Result<VecDeque<String>> {
        let mut rest = components(path);
        let beneath = path.starts_with('/')
            && self
                .parts
                .iter()
                .all(|one| rest.next() == Some(one.as_str()));
        if !beneath {
            return Err(ESCAPES.into());
        }
        Ok(rest.map(str::to_owned).collect())
    }

    /// Walks `path` from the root as `last` says, and returns the directory reached and, but
    /// for [`Last::Directory`], the name of the last component in it.
    fn walk(&self, path: &str, last: Last) -> io::Result<(OwnedFd, Option<String>)> {
        self.walk_listed(path, last, |_| Ok(()))
            .map(|(at, name, _)| (at, name))
    }

    /// Before looking up a child, visit its resolved parent. The returned path contains no
    /// unresolved links in its parents and can be translated to the wire's pathname.
    pub(super) fn walk_listed(
        &self,
        path: &str,
        last: Last,
        mut list: impl FnMut(&str) -> io::Result<()>,
    ) -> io::Result<(OwnedFd, Option<String>, String)> {
        let mut todo = self.below(path)?;
        let root = from_os(self.named.as_os_str());
        let mut local = root.clone();
        let mut held = vec![self.fd.try_clone()?];
        let mut links = 0;
        while let Some(name) = todo.pop_front() {
            if name == ".." {
                if held.len() == 1 {
                    return Err(ESCAPES.into());
                }
                held.pop();
                local = dirname(&local);
                continue;
            }
            list(&local)?;
            let at = held.last().expect("the root is held");
            let os = to_os(&name);
            let leaf = todo.is_empty();
            let reached = join(&local, &name);
            if leaf && last == Last::Entry {
                return Ok((held.pop().unwrap(), Some(name), reached));
            }
            let target = if leaf && matches!(last, Last::Referent | Last::Creatable) {
                let link = match fstatat(at, os.as_os_str(), AtFlags::AT_SYMLINK_NOFOLLOW) {
                    Ok(info) => Stat(info).is_link(),
                    Err(Errno::ENOENT) if last == Last::Creatable => false,
                    Err(errno) => return Err(errno.into()),
                };
                if !link {
                    return Ok((held.pop().unwrap(), Some(name), reached));
                }
                readlinkat(at, os.as_os_str())?
            } else {
                match directory(at, &os, last == Last::MakeDirs) {
                    Ok(fd) => {
                        local = reached;
                        held.push(fd);
                        continue;
                    }
                    Err(Errno::ELOOP | Errno::ENOTDIR) => {
                        readlinkat(at, os.as_os_str()).map_err(|errno| {
                            if errno == Errno::EINVAL {
                                Errno::ENOTDIR
                            } else {
                                errno
                            }
                        })?
                    }
                    Err(errno) => return Err(errno.into()),
                }
            };
            links += 1;
            if links > MAX_LINK_HOPS {
                return Err(Errno::ELOOP.into());
            }
            let target = from_os(&target);
            let ahead = if target.starts_with('/') {
                held.truncate(1);
                local.clone_from(&root);
                self.below(&target)?
            } else {
                components(&target).map(str::to_owned).collect()
            };
            for one in ahead.into_iter().rev() {
                todo.push_front(one);
            }
        }
        Ok((held.pop().unwrap(), None, local))
    }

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
        Ok(entries(&self.fd)?.next().transpose()?.is_none())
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

/// What one entry of the mirror is, as `lstat` or `fstat` says.
#[derive(Clone, Copy)]
pub(super) struct Stat(FileStat);

// `mode_t` is narrower than `u32` on some systems, and `off_t` and `time_t` are aliases.
#[allow(clippy::unnecessary_cast)]
impl Stat {
    fn kind(&self) -> libc::mode_t {
        self.0.st_mode & libc::S_IFMT
    }

    pub(super) fn is_dir(&self) -> bool {
        self.kind() == libc::S_IFDIR
    }

    pub(super) fn is_file(&self) -> bool {
        self.kind() == libc::S_IFREG
    }

    pub(super) fn is_link(&self) -> bool {
        self.kind() == libc::S_IFLNK
    }

    pub(super) fn size(&self) -> i64 {
        self.0.st_size as i64
    }

    pub(super) fn mode(&self) -> u32 {
        self.0.st_mode as u32
    }

    pub(super) fn mtime_ns(&self) -> i64 {
        self.0.st_mtime as i64 * 1_000_000_000 + self.0.st_mtime_nsec as i64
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

/// A directory stream, closed with the descriptor it took as it is dropped.
struct Stream(*mut libc::DIR);

impl Drop for Stream {
    fn drop(&mut self) {
        // SAFETY: the stream was opened by `fdopendir` and is closed once, here.
        unsafe { libc::closedir(self.0) };
    }
}

/// The names in the directory open at `dir`, but `.` and `..`.
fn entries(dir: &OwnedFd) -> io::Result<Stream> {
    let flags = OFlag::O_RDONLY | OFlag::O_DIRECTORY | OFlag::O_CLOEXEC;
    let fd = openat(dir, ".", flags, Mode::empty())?;
    // SAFETY: `fd` is open. A stream made takes it over; where none is, `fd` still owns it.
    let stream = unsafe { libc::fdopendir(fd.as_raw_fd()) };
    if stream.is_null() {
        return Err(io::Error::last_os_error());
    }
    let _ = fd.into_raw_fd();
    Ok(Stream(stream))
}

impl Iterator for Stream {
    type Item = io::Result<OsString>;

    fn next(&mut self) -> Option<Self::Item> {
        loop {
            Errno::clear();
            // SAFETY: the stream is open, and each entry is read before the next call.
            let entry = unsafe { libc::readdir(self.0) };
            if entry.is_null() {
                return match Errno::last_raw() {
                    0 => None,
                    errno => Some(Err(io::Error::from_raw_os_error(errno))),
                };
            }
            // SAFETY: an entry's `d_name` is a name ending in NUL, within the entry.
            let name = unsafe { CStr::from_ptr((*entry).d_name.as_ptr()) }.to_bytes();
            if name != b"." && name != b".." {
                return Some(Ok(OsStr::from_bytes(name).to_owned()));
            }
        }
    }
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

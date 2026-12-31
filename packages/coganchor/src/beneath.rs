//! A directory held open as a root, and paths walked beneath it: the cog's mirror
//! ([`crate::cog::shadow`]) and each export of an anchor ([`crate::anchor::exports`]).
//!
//! Each walk starts from the held root. Links are read by name relative to an open
//! directory, and parent steps use the directories already reached. Only absolute link
//! targets beneath this root, as its path is spelled, are accepted. A walk that would leave
//! the root fails before anything is done through it: a walk that makes directories makes
//! them only once the whole path is known to stay beneath the root, and refuses a path that
//! steps back out of one it would have to make, which the system could not take either.

use std::collections::VecDeque;
use std::ffi::{CStr, OsStr, OsString};
use std::io;
use std::os::fd::{AsFd, AsRawFd, BorrowedFd, IntoRawFd, OwnedFd};
use std::os::unix::ffi::OsStrExt;
use std::path::{Path, PathBuf};

use nix::errno::Errno;
use nix::fcntl::{AtFlags, OFlag, open, openat, readlinkat, renameat};
use nix::sys::stat::{FileStat, Mode, fstatat, mkdirat};
use nix::unistd::{UnlinkatFlags, unlinkat};

use crate::cog::statepaths::{dirname, join};
use crate::fence::policy::search;
use crate::proto::json::{from_os, to_os};

/// Bound on symlink chasing, matching the kernel's own `ELOOP` limit (`_MAX_LINK_HOPS`).
const MAX_LINK_HOPS: usize = 40;

/// What a walk that would leave its root fails with.
const ESCAPES: Errno = Errno::EXDEV;

/// Whether `why` is a walk that refused to leave its root.
pub(crate) fn escapes(why: &io::Error) -> bool {
    why.raw_os_error() == Some(ESCAPES as i32)
}

/// How a directory on the way is opened: to search it, never through a link.
pub(crate) fn passing() -> OFlag {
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

/// The directory at `path`, absolute and with no `..`, reached from `/` one name at a time, none
/// of them a link. A name missing on the way is made (`mkdirat`, in the directory before it)
/// only where `make` says so, asked with the path it would have and that directory, held open.
pub(crate) fn unlinked(
    path: &Path,
    make: &dyn Fn(&str, BorrowedFd<'_>) -> bool,
) -> io::Result<OwnedFd> {
    let top = open("/", passing(), Mode::empty())?;
    descended(top, String::new(), Root::spelled(path)?, make)
}

/// The directory `names` lead to from the one `fd` holds, which is at `at`: each a directory
/// in the one before it, none of them a link, a missing one made only where `make` says so, as
/// [`unlinked`] has it.
fn descended(
    mut fd: OwnedFd,
    mut at: String,
    names: Vec<String>,
    make: &dyn Fn(&str, BorrowedFd<'_>) -> bool,
) -> io::Result<OwnedFd> {
    for one in names {
        at = format!("{at}/{one}");
        let name = to_os(&one);
        fd = match directory(&fd, &name, false) {
            Err(Errno::ENOENT) if make(&at, fd.as_fd()) => directory(&fd, &name, true)?,
            opened => opened?,
        };
    }
    Ok(fd)
}

/// Whether the cog may act outside a fence for the program in it at a path where its links
/// lead, held open by the descriptors given (the directory it is in, and a file to be read):
/// reading it, or writing it where the flag says so.
#[cfg(target_os = "linux")]
pub(crate) type May<'a> = dyn Fn(&str, &[BorrowedFd<'_>], bool) -> bool + 'a;

/// A path the cog acts on outside a fence for the program in it: judged where its links lead
/// ([`Resolved::at`]), then acted on only through descriptors reached through no link, so a
/// link put in its way after the judgement fails rather than leads elsewhere.
#[cfg(target_os = "linux")]
pub(crate) struct Resolved {
    /// Where it is: its directory with every link followed, and its last name.
    pub(crate) at: String,
    /// That directory, held open.
    pub(crate) dir: OwnedFd,
    /// Its last name, never followed.
    pub(crate) name: OsString,
}

#[cfg(target_os = "linux")]
impl Resolved {
    /// The absolute `path`, whose directory is there.
    pub(crate) fn of(path: &str) -> io::Result<Resolved> {
        let name = path.rsplit('/').next().unwrap_or_default();
        if matches!(name, "" | "." | "..") {
            return Err(Errno::EINVAL.into());
        }
        let real = std::fs::canonicalize(to_os(dirname(path)))?;
        Ok(Resolved {
            at: join(&from_os(real.as_os_str()), name),
            dir: unlinked(&real, &|_, _| false)?,
            name: to_os(name),
        })
    }

    /// What its last name is now, held open only to be looked at (`O_PATH`), never followed:
    /// read, once judged, through [`Resolved::reopened`].
    pub(crate) fn entry(&self) -> io::Result<std::fs::File> {
        let flags = OFlag::O_PATH | OFlag::O_NOFOLLOW | OFlag::O_CLOEXEC;
        let fd = openat(&self.dir, self.name.as_os_str(), flags, Mode::empty())?;
        Ok(fd.into())
    }

    /// Whether `may` lets the cog act here, reading or, where `write`, writing; `file` is its
    /// [`Resolved::entry`] where that is to be read.
    pub(crate) fn allowed(&self, may: &May, write: bool, file: Option<&std::fs::File>) -> bool {
        let mut held = vec![self.dir.as_fd()];
        held.extend(file.map(AsFd::as_fd));
        may(&self.at, &held, write)
    }

    /// Its [`Resolved::entry`] opened again by its name, to be read: refused (`ELOOP`) where
    /// that name no longer holds the same file.
    pub(crate) fn reopened(&self, entry: &std::fs::File) -> io::Result<std::fs::File> {
        use crate::fence::policy::identity;
        use nix::sys::stat::fstat;
        let flags = OFlag::O_RDONLY | OFlag::O_NOFOLLOW | OFlag::O_NONBLOCK | OFlag::O_CLOEXEC;
        let file = openat(&self.dir, self.name.as_os_str(), flags, Mode::empty())?;
        if identity(&fstat(&file)?) != identity(&fstat(entry)?) {
            return Err(Errno::ELOOP.into());
        }
        Ok(file.into())
    }
}

/// The components of a path, `.` and empty ones left out; `..` kept, for the walk to take.
fn components(path: &str) -> impl Iterator<Item = &str> {
    path.split('/').filter(|one| !one.is_empty() && *one != ".")
}

/// Whether a link's target ends in `/` or `/.`, which holds what it names to being a directory.
fn names_directory(target: &str) -> bool {
    target.ends_with('/') || target.rsplit('/').next() == Some(".")
}

/// What of a path's last component a walk reaches.
#[derive(Clone, Copy, PartialEq, Eq)]
pub(crate) enum Last {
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
    /// Where a write lands: [`Last::Creatable`], each missing directory on the way made; a
    /// directory reached as such is `EISDIR`.
    Landing,
}

/// A directory held open as a root, for as long as what works beneath it lives.
#[derive(Debug)]
pub struct Root {
    fd: OwnedFd,
    /// Its path as its owner names it.
    named: PathBuf,
    /// The components of that path, as the wire spells them.
    parts: Vec<String>,
}

impl Root {
    /// The mirror at `path`, held open: reached from `/` one component at a time, none of them
    /// a link. Missing components are created relative to the directory already open.
    pub(crate) fn open(path: &Path) -> io::Result<Root> {
        Ok(Root {
            fd: unlinked(path, &|_, _| true)?,
            named: path.to_path_buf(),
            parts: Root::spelled(path)?,
        })
    }

    /// The directory `path` was found to lead to, `lead`, held open: reached from `/` one
    /// component at a time, none of them a link, nothing made; named as `path` names it.
    pub(crate) fn led(path: &Path, lead: &Path) -> io::Result<Root> {
        Ok(Root {
            fd: unlinked(lead, &|_, _| false)?,
            named: path.to_path_buf(),
            parts: Root::spelled(path)?,
        })
    }

    /// The directory at `path`, held open as this machine reaches it: its path is this
    /// machine's own setting, so the links in it are followed (as macOS's `/var` and `/tmp`
    /// are). Nothing is made.
    pub(crate) fn reach(path: &Path) -> io::Result<Root> {
        let parts = Root::spelled(path)?;
        let fd = open(path, passing().difference(OFlag::O_NOFOLLOW), Mode::empty())?;
        Ok(Root {
            fd,
            named: path.to_path_buf(),
            parts,
        })
    }

    /// The directory `fd` holds, which its owner names `path`.
    #[cfg(target_os = "linux")]
    pub(crate) fn held(fd: OwnedFd, path: &Path) -> io::Result<Root> {
        Ok(Root {
            fd,
            named: path.to_path_buf(),
            parts: Root::spelled(path)?,
        })
    }

    /// The components of `path`, which must be absolute and have no `..`.
    fn spelled(path: &Path) -> io::Result<Vec<String>> {
        let said = from_os(path.as_os_str());
        let parts: Vec<String> = components(&said).map(str::to_owned).collect();
        if !said.starts_with('/') || parts.iter().any(|one| one == "..") {
            return Err(Errno::EINVAL.into());
        }
        Ok(parts)
    }

    /// The root's path, as its owner names it.
    pub(crate) fn named(&self) -> &Path {
        &self.named
    }

    /// The root itself, held open.
    pub(crate) fn fd(&self) -> &OwnedFd {
        &self.fd
    }

    /// The directory at `below`, a path relative to the root with no `..`, reached from the
    /// root as [`unlinked`] reaches one from `/`: one name at a time, none of them a link, a
    /// missing one made only where `make` says so.
    pub(crate) fn unlinked(
        &self,
        below: &str,
        make: &dyn Fn(&str, BorrowedFd<'_>) -> bool,
    ) -> io::Result<OwnedFd> {
        let names: Vec<String> = components(below).map(str::to_owned).collect();
        if below.starts_with('/') || names.iter().any(|one| one == "..") {
            return Err(Errno::EINVAL.into());
        }
        let at = from_os(self.named.as_os_str());
        descended(
            self.fd.try_clone()?,
            at.trim_end_matches('/').to_owned(),
            names,
            make,
        )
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
    pub(crate) fn walk(&self, path: &str, last: Last) -> io::Result<(OwnedFd, Option<String>)> {
        self.walk_listed(path, last, |_| Ok(()))
            .map(|(at, name, _)| (at, name))
    }

    /// Before looking up a child, visit its resolved parent. The returned path contains no
    /// unresolved links in its parents and can be translated to the wire's pathname.
    pub(crate) fn walk_listed(
        &self,
        path: &str,
        last: Last,
        mut list: impl FnMut(&str) -> io::Result<()>,
    ) -> io::Result<(OwnedFd, Option<String>, String)> {
        let mut todo = self.below(path)?;
        let root = from_os(self.named.as_os_str());
        let mut local = root.clone();
        let mut held = vec![self.fd.try_clone()?];
        // Directories missing below the last one held, which a walk that makes them makes only
        // once it is known to stay beneath the root: nothing is in them to look up, and nothing
        // steps back out of them (`ENOENT`, as the system answers), so all of them are made.
        let mut missing: Vec<String> = Vec::new();
        let make = matches!(last, Last::MakeDirs | Last::Landing);
        let mut links = 0;
        while let Some(name) = todo.pop_front() {
            if name == "." {
                // A link said what it names is a directory: it was opened as one.
                continue;
            }
            if name == ".." {
                if !missing.is_empty() {
                    return Err(Errno::ENOENT.into());
                }
                if held.len() == 1 {
                    return Err(ESCAPES.into());
                }
                held.pop();
                local = dirname(&local).to_owned();
                continue;
            }
            let leaf = todo.is_empty();
            let reached = join(&local, &name);
            if !missing.is_empty() {
                if leaf && last == Last::Landing {
                    made(&mut held, &mut missing)?;
                    return Ok((held.pop().unwrap(), Some(name), reached));
                }
                missing.push(name);
                local = reached;
                continue;
            }
            list(&local)?;
            let at = held.last().expect("the root is held");
            let os = to_os(&name);
            if leaf && last == Last::Entry {
                return Ok((held.pop().unwrap(), Some(name), reached));
            }
            let creatable = matches!(last, Last::Creatable | Last::Landing);
            let target = if leaf && (creatable || last == Last::Referent) {
                let link = match fstatat(at, os.as_os_str(), AtFlags::AT_SYMLINK_NOFOLLOW) {
                    Ok(info) => Stat(info).is_link(),
                    Err(Errno::ENOENT) if creatable => false,
                    Err(errno) => return Err(errno.into()),
                };
                if !link {
                    return Ok((held.pop().unwrap(), Some(name), reached));
                }
                readlinkat(at, os.as_os_str())?
            } else {
                match directory(at, &os, false) {
                    Ok(fd) => {
                        local = reached;
                        held.push(fd);
                        continue;
                    }
                    Err(Errno::ENOENT) if make => {
                        missing.push(name);
                        local = reached;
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
            let mut ahead = if target.starts_with('/') {
                held.truncate(1);
                local.clone_from(&root);
                self.below(&target)?
            } else {
                components(&target).map(str::to_owned).collect()
            };
            if names_directory(&target) {
                // Kept for the walk: what comes before it is opened as a directory.
                ahead.push_back(".".into());
            }
            for one in ahead.into_iter().rev() {
                todo.push_front(one);
            }
        }
        // A directory reached as such.
        match last {
            Last::Landing => return Err(Errno::EISDIR.into()),
            Last::MakeDirs => made(&mut held, &mut missing)?,
            _ => {}
        }
        Ok((held.pop().unwrap(), None, local))
    }
}

/// Makes each directory of `missing`, in turn, in the one before it, the first in the last
/// one `held`, and holds it: a link found where one is to be is refused, not followed.
fn made(held: &mut Vec<OwnedFd>, missing: &mut Vec<String>) -> io::Result<()> {
    for name in missing.drain(..) {
        let at = held.last().expect("the root is held");
        held.push(directory(at, &to_os(&name), true)?);
    }
    Ok(())
}

/// What one entry beneath a root is, as `lstat` or `fstat` says.
#[derive(Clone, Copy)]
pub(crate) struct Stat(pub(crate) FileStat);

// `mode_t` is narrower than `u32` on some systems, and `off_t` and `time_t` are aliases.
#[allow(clippy::unnecessary_cast)]
impl Stat {
    fn kind(&self) -> libc::mode_t {
        self.0.st_mode & libc::S_IFMT
    }

    pub(crate) fn is_dir(&self) -> bool {
        self.kind() == libc::S_IFDIR
    }

    pub(crate) fn is_file(&self) -> bool {
        self.kind() == libc::S_IFREG
    }

    pub(crate) fn is_link(&self) -> bool {
        self.kind() == libc::S_IFLNK
    }

    /// Whether it is a socket, a pipe or a device.
    pub(crate) fn is_special(&self) -> bool {
        !self.is_dir() && !self.is_file() && !self.is_link()
    }

    pub(crate) fn size(&self) -> i64 {
        self.0.st_size as i64
    }

    pub(crate) fn dev(&self) -> u64 {
        self.0.st_dev as u64
    }

    pub(crate) fn ino(&self) -> u64 {
        self.0.st_ino as u64
    }

    pub(crate) fn mode(&self) -> u32 {
        self.0.st_mode as u32
    }

    pub(crate) fn mtime_ns(&self) -> i64 {
        self.0.st_mtime as i64 * 1_000_000_000 + self.0.st_mtime_nsec as i64
    }
}

/// A directory stream, closed with the descriptor it took as it is dropped.
pub(crate) struct Stream(*mut libc::DIR);

impl Drop for Stream {
    fn drop(&mut self) {
        // SAFETY: the stream was opened by `fdopendir` and is closed once, here.
        unsafe { libc::closedir(self.0) };
    }
}

/// Removes the entry `name` of the directory open at `at`, a directory with everything in it,
/// never through a link.
pub(crate) fn remove_in(at: &OwnedFd, name: &OsStr) -> io::Result<()> {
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
pub(crate) fn empty(dir: &OwnedFd) -> io::Result<()> {
    let names: Vec<_> = entries(dir)?.collect::<io::Result<_>>()?;
    for name in names {
        remove_in(dir, &name)?;
    }
    Ok(())
}

/// Removes the entry `name` of the directory open at `at` as [`remove_in`] does, whatever modes
/// the directories in it have and however deep they are: no more is open at once than two of
/// them, each that is found being moved up to where all of them are.
///
/// For what nobody uses any more: what cannot be removed is not where it was. All else goes, and
/// what failed first is said.
pub(crate) fn raze(at: &OwnedFd, name: &OsStr) -> io::Result<()> {
    let info = Stat(fstatat(at, name, AtFlags::AT_SYMLINK_NOFOLLOW)?);
    if !info.is_dir() {
        return Ok(unlinkat(at, name, UnlinkatFlags::NoRemoveDir)?);
    }
    let top = opened_up(at, name)?;
    let mut failed = None;
    let mut failing = |why: io::Error| {
        failed.get_or_insert(why);
    };
    // The files directly in it first, and then what is in each directory.
    let mut pending: VecDeque<OsString> = cleared(&top, &mut failing).into();
    let mut next = 0_u64;
    while let Some(name) = pending.pop_front() {
        let inner = match opened_up(&top, &name) {
            Ok(inner) => inner,
            // An empty one that another was moved over.
            Err(why) if why.kind() == io::ErrorKind::NotFound => continue,
            Err(why) => {
                failing(why);
                continue;
            }
        };
        for name in cleared(&inner, &mut failing) {
            // To move a directory is to write what it says is above it.
            let _ = opened_up(&inner, &name);
            loop {
                let up = OsString::from(next.to_string());
                next += 1;
                match renameat(&inner, name.as_os_str(), &top, up.as_os_str()) {
                    Ok(()) => pending.push_back(up),
                    Err(Errno::EEXIST | Errno::ENOTEMPTY | Errno::ENOTDIR) => continue,
                    Err(why) => failing(why.into()),
                }
                break;
            }
        }
        if let Err(why) = unlinkat(&top, name.as_os_str(), UnlinkatFlags::RemoveDir) {
            failing(why.into());
        }
    }
    let gone = unlinkat(at, name, UnlinkatFlags::RemoveDir);
    match failed {
        Some(why) if gone.is_err() => Err(why),
        _ => Ok(gone?),
    }
}

/// Removes everything in the directory open at `dir` but the directories in it: which they are.
/// Each failure is told to `failing`.
fn cleared(dir: &OwnedFd, failing: &mut dyn FnMut(io::Error)) -> Vec<OsString> {
    let names: Vec<_> = match entries(dir) {
        Ok(names) => names.collect(),
        Err(why) => {
            failing(why);
            return Vec::new();
        }
    };
    let mut directories = Vec::new();
    for name in names {
        let gone = name.and_then(|name| {
            let info = Stat(fstatat(
                dir,
                name.as_os_str(),
                AtFlags::AT_SYMLINK_NOFOLLOW,
            )?);
            if info.is_dir() {
                directories.push(name);
                return Ok(());
            }
            Ok(unlinkat(dir, name.as_os_str(), UnlinkatFlags::NoRemoveDir)?)
        });
        if let Err(why) = gone {
            failing(why);
        }
    }
    directories
}

/// The directory `name` in the one open at `at`, no link, opened with every right this user can
/// have on it.
fn opened_up(at: &OwnedFd, name: &OsStr) -> io::Result<OwnedFd> {
    let how = nix::sys::stat::FchmodatFlags::NoFollowSymlink;
    // One that is not to be given them may have what it takes.
    let _ = nix::sys::stat::fchmodat(at, name, Mode::S_IRWXU, how);
    Ok(openat(at, name, passing(), Mode::empty())?)
}

/// The names in the directory open at `dir`, but `.` and `..`.
pub(crate) fn entries(dir: &OwnedFd) -> io::Result<Stream> {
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

#[cfg(test)]
mod tests {
    use std::fs;
    use std::os::unix::fs::symlink;

    use super::*;

    /// Removing a tree takes no more descriptors than its depth says, nor stops at a name one of
    /// those it moves would have, a mode or a link.
    #[test]
    fn a_tree_is_razed_however_deep_it_is() {
        let dir = tempfile::tempdir().unwrap();
        let at = fs::canonicalize(dir.path()).unwrap();
        let outer = unlinked(&at, &|_, _| false).unwrap();
        mkdirat(&outer, "t", Mode::S_IRWXU).unwrap();
        symlink(&at, at.join("l")).unwrap();
        let mut held = openat(&outer, "t", passing(), Mode::empty()).unwrap();
        for deep in 0..3000 {
            for name in ["0", "1", "d"] {
                mkdirat(&held, name, Mode::S_IRWXU).unwrap();
            }
            nix::unistd::symlinkat(&at, &held, "2").unwrap();
            let inner = openat(&held, "d", passing(), Mode::empty()).unwrap();
            if deep % 7 == 0 {
                let one = openat(&held, "1", passing(), Mode::empty()).unwrap();
                mkdirat(&one, "in", Mode::S_IRWXU).unwrap();
                let how = nix::sys::stat::FchmodatFlags::NoFollowSymlink;
                nix::sys::stat::fchmodat(&held, "1", Mode::empty(), how).unwrap();
            }
            held = inner;
        }
        raze(&outer, OsStr::new("t")).unwrap();
        assert!(!at.join("t").exists());
        assert!(at.join("l").symlink_metadata().is_ok());
        assert!(raze(&outer, OsStr::new("t")).is_err());
        raze(&outer, OsStr::new("l")).unwrap();
        assert!(at.exists());
    }

    /// The walk of `path`, below the root, as `last` says: its errno where it fails.
    fn walked(root: &Root, path: &str, last: Last) -> Result<Option<String>, i32> {
        let path = format!("{}/{path}", root.named().display());
        root.walk(&path, last)
            .map(|(_, name)| name)
            .map_err(|why| why.raw_os_error().unwrap())
    }

    /// A link's target ending in `/` or `/.` names a directory, whichever way it is spelled:
    /// what it names is opened as one, and nothing is made for a write to it.
    #[test]
    fn a_target_ending_in_a_slash_names_a_directory() {
        let dir = tempfile::tempdir().unwrap();
        let at = dir.path();
        fs::write(at.join("file"), b"f").unwrap();
        fs::create_dir(at.join("sub")).unwrap();
        symlink("file/", at.join("slash")).unwrap();
        symlink("file/.", at.join("dot")).unwrap();
        symlink(at.join("file/"), at.join("whole")).unwrap();
        symlink("sub/", at.join("into")).unwrap();
        symlink("missing/", at.join("nowhere")).unwrap();
        let root = Root::reach(at).unwrap();
        for link in ["slash", "dot", "whole"] {
            assert_eq!(
                walked(&root, link, Last::Referent),
                Err(libc::ENOTDIR),
                "{link}"
            );
        }
        assert_eq!(walked(&root, "into", Last::Referent), Ok(None));
        assert_eq!(walked(&root, "nowhere", Last::Landing), Err(libc::EISDIR));
        assert!(!at.join("missing").exists());
    }

    /// A walk that makes directories makes every one the path needs, and only once the whole
    /// path is known to stay beneath the root: one that steps back out of a directory it would
    /// have to make is refused, as the system refuses it, with nothing made.
    #[test]
    fn a_refused_walk_makes_nothing() {
        let dir = tempfile::tempdir().unwrap();
        let at = dir.path();
        symlink("made/../kept", at.join("back")).unwrap();
        let root = Root::reach(at).unwrap();
        for last in [Last::Landing, Last::MakeDirs] {
            assert_eq!(walked(&root, "back/file", last), Err(libc::ENOENT));
        }
        assert!(!at.join("made").exists() && !at.join("kept").exists());
        let landed = walked(&root, "new/er/file", Last::Landing);
        assert_eq!(landed, Ok(Some("file".into())));
        assert!(at.join("new/er").is_dir());
    }
}

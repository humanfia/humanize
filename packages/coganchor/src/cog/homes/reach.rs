//! What a virtual home takes of the user's, and what it gives back, reached for a program that
//! may be held to a fence, by the cog, which is not: a path is judged where its links lead
//! ([`Judge`]) and then acted on in the directory it is in, which is reached through no link. A
//! link put in its way after the judgement fails rather than leads elsewhere.

use std::ffi::{OsStr, OsString};
use std::fs;
use std::io::{self, Read as _, Seek as _, SeekFrom, Write as _};
use std::os::fd::{AsFd as _, AsRawFd as _, BorrowedFd, OwnedFd};
use std::path::{Path, PathBuf};

use nix::errno::Errno;
use nix::fcntl::{AtFlags, OFlag, openat, renameat};
use nix::sys::stat::{Mode, fchmod, fstat, fstatat, futimens};
use nix::sys::time::TimeSpec;
use nix::unistd::{UnlinkatFlags, linkat, unlinkat};

use super::{Options, realpath};
use crate::beneath::{Stat, entries, passing, unlinked};
use crate::fence::policy::identity;
use crate::fence::{Fence, Outside, guarded};
use crate::proto::json::{from_os, to_os};

/// What a turn's fence lets its program reach, asked by the cog outside it.
#[derive(Debug, PartialEq)]
pub struct Judge {
    outside: Outside,
    /// The fence as it was drawn, the home let through.
    drawn: Fence,
    /// The places no fence lets a program change.
    guarded: Vec<String>,
}

impl Judge {
    /// Of the fence `drawn`, which what puts it up holds as `held`.
    pub(super) fn of(drawn: Fence, held: &Fence) -> io::Result<Judge> {
        Ok(Judge {
            outside: Outside::of(held)?,
            drawn: drawn.judged()?,
            guarded: guarded()?,
        })
    }

    /// Where `path` leads through no link a program this fence holds could have made.
    pub(super) fn lead(&self, path: &Path) -> Option<PathBuf> {
        self.drawn
            .lead(&from_os(path.as_os_str()), &self.guarded)
            .map(|at| PathBuf::from(to_os(&at)))
    }
}

/// A path with every link in it followed, held by the directory it is in.
pub(super) struct Place {
    pub(super) at: PathBuf,
    pub(super) dir: OwnedFd,
    pub(super) name: OsString,
}

impl Place {
    /// `path`, whose directory is there.
    pub(super) fn of(path: &Path) -> io::Result<Place> {
        Place::making(path, &|_, _| false)
    }

    /// `path`, each directory missing on the way made where `make` says so.
    pub(super) fn making(
        path: &Path,
        make: &dyn Fn(&str, BorrowedFd<'_>) -> bool,
    ) -> io::Result<Place> {
        let at = realpath(path);
        let (Some(dir), Some(name)) = (at.parent(), at.file_name()) else {
            return Err(Errno::EISDIR.into());
        };
        Ok(Place {
            dir: unlinked(dir, make)?,
            name: name.to_owned(),
            at,
        })
    }

    /// What is there, or `None` for nothing.
    pub(super) fn seen(&self) -> io::Result<Option<Stat>> {
        seen(&self.dir, &self.name)
    }
}

/// What `name` in `dir` is, a link not followed, or `None` for nothing.
pub(super) fn seen(dir: &OwnedFd, name: &OsStr) -> io::Result<Option<Stat>> {
    match fstatat(dir, name, AtFlags::AT_SYMLINK_NOFOLLOW) {
        Ok(seen) => Ok(Some(Stat(seen))),
        Err(Errno::ENOENT) => Ok(None),
        Err(why) => Err(why.into()),
    }
}

/// The file `name` in `dir`, opened to be read: `None` where it is no regular file. Refused
/// where that name holds another by then.
pub(super) fn opened(dir: &OwnedFd, name: &OsStr) -> io::Result<Option<fs::File>> {
    let Some(before) = seen(dir, name)?.filter(Stat::is_file) else {
        return Ok(None);
    };
    let flags = OFlag::O_RDONLY | OFlag::O_NOFOLLOW | OFlag::O_NONBLOCK | OFlag::O_CLOEXEC;
    let file: fs::File = openat(dir, name, flags, Mode::empty())?.into();
    if identity(&fstat(&file)?) != identity(&before.0) {
        return Err(Errno::ELOOP.into());
    }
    Ok(Some(file))
}

/// A directory of the user's, and what is in it.
pub(super) struct Listing {
    /// Where it is, every link followed.
    pub(super) at: PathBuf,
    pub(super) dir: OwnedFd,
    /// The names in it that the program may know of, in order.
    pub(super) names: Vec<OsString>,
    /// Whether the program may list it, and so knows of all of them.
    pub(super) whole: bool,
}

/// Whether nothing is there, as `why` says it.
pub(super) fn missing(why: &io::Error) -> bool {
    matches!(
        why.kind(),
        io::ErrorKind::NotFound | io::ErrorKind::NotADirectory
    )
}

/// Whether what is there cannot be had: out of this user's reach, gone, or changed since it was
/// looked at.
pub(super) fn withheld(why: &io::Error) -> bool {
    missing(why)
        || why.kind() == io::ErrorKind::PermissionDenied
        || why.raw_os_error() == Some(libc::ELOOP)
}

impl Options {
    /// Whether the program is held to a fence.
    pub(super) fn judged(&self) -> bool {
        !self.judges.is_empty()
    }

    /// Whether the program may read `at`, or write it where `write`: a path with every link in
    /// it followed, held open by `held`, the directory it is in and what is there where that is
    /// to be read. By every fence a program of the home was held to; for one held to none, all
    /// but what is on procfs.
    pub(super) fn may(&self, at: &Path, held: &[BorrowedFd<'_>], write: bool) -> bool {
        let reaches = if write {
            &self.writable
        } else {
            &self.readable
        };
        let said = from_os(at.as_os_str());
        #[cfg(target_os = "linux")]
        if !self.judged() && !Outside::unwalled().allows(&said, held, write) {
            return false;
        }
        reaches(&at.to_string_lossy())
            && self
                .judges
                .iter()
                .all(|judge| judge.outside.allows(&said, held, write))
    }

    /// [`Options::may`], for a path named with links in it.
    pub(super) fn reaches(&self, path: &Path, write: bool) -> bool {
        Place::of(path).is_ok_and(|place| self.may(&place.at, &[place.dir.as_fd()], write))
    }

    /// Whether a directory missing at `at`, in the one held as `dir`, may be made for the
    /// program.
    fn makes(&self, at: &str, dir: BorrowedFd<'_>) -> bool {
        self.may(Path::new(&to_os(at)), &[dir], true)
    }

    /// The path a supervisor answers `path` with, or it.
    pub(super) fn answers(&self, path: PathBuf) -> PathBuf {
        match self.answered.answer(&path) {
            Some((one, _)) => PathBuf::from(to_os(&super::paths::pure(&one).to_string_lossy())),
            None => path,
        }
    }

    /// The file at `place`, to be read, where the program may read it; `None` where it may not,
    /// or there is none.
    pub(super) fn read(&self, place: &Place) -> io::Result<Option<fs::File>> {
        self.read_in(&place.dir, &place.name, &place.at)
    }

    /// [`Options::read`], of `name` in `dir`, which is at `at`.
    pub(super) fn read_in(
        &self,
        dir: &OwnedFd,
        name: &OsStr,
        at: &Path,
    ) -> io::Result<Option<fs::File>> {
        let file = opened(dir, name)?;
        Ok(file.filter(|file| self.may(at, &[dir.as_fd(), file.as_fd()], false)))
    }

    /// The directory at `path`, and the names in it that the program may know of; `None` where
    /// there is none.
    pub(super) fn listed(&self, path: &Path) -> io::Result<Option<Listing>> {
        let at = realpath(path);
        let dir = match unlinked(&at, &|_, _| false) {
            Ok(dir) => dir,
            Err(why) if missing(&why) => return Ok(None),
            Err(why) => return Err(why),
        };
        let mut whole = self.may(&at, &[dir.as_fd()], false);
        let mut names: Vec<OsString> = match entries(&dir) {
            Ok(names) => names.collect::<io::Result<_>>()?,
            Err(why) if self.judged() && withheld(&why) => {
                whole = false;
                Vec::new()
            }
            Err(why) => return Err(why),
        };
        if !whole {
            names.retain(|name| self.may(&at.join(name), &[dir.as_fd()], false));
        }
        names.sort();
        Ok(Some(Listing {
            at,
            dir,
            names,
            whole,
        }))
    }

    /// Makes the directory `path` of the user's where it is missing, with those above it: for a
    /// program held to a fence, where that lets it write, and through no link once judged.
    pub(super) fn made(&self, path: &Path) -> io::Result<()> {
        if !self.judged() {
            return fs::create_dir_all(path);
        }
        match unlinked(&realpath(path), &|at, dir| self.makes(at, dir)) {
            Err(why) if missing(&why) => {
                tracing::warn!("not making {}: the agent may not", path.display());
                Ok(())
            }
            made => made.map(drop),
        }
    }

    /// Writes the file `name` of the home, in `dir` and at `at`, to `whence`, where the user has
    /// it: whole, with its times, never over one that is newer, nor over anything where not
    /// `over`, and only where the program could have.
    pub(super) fn back(
        &self,
        dir: &OwnedFd,
        name: &OsStr,
        at: &Path,
        whence: PathBuf,
        over: bool,
    ) -> io::Result<()> {
        let there = self.answers(whence);
        let Some(file) = opened(dir, name)? else {
            return Ok(());
        };
        let kept = || {
            tracing::warn!(
                "not writing {} back to {}: the agent may not reach it",
                at.display(),
                there.display()
            );
            Ok(())
        };
        if !self.may(at, &[dir.as_fd(), file.as_fd()], false) {
            return kept();
        }
        let into = match Place::making(&there, &|at, dir| self.makes(at, dir)) {
            Err(why) if self.judged() && withheld(&why) => return kept(),
            into => into?,
        };
        if !self.may(&into.at, &[into.dir.as_fd()], true) {
            return kept();
        }
        let now = Stat(fstat(&file)?);
        let was = into.seen()?;
        if let Some(was) = &was
            && (!over || !was.is_file() || was.mtime_ns() >= now.mtime_ns())
        {
            return Ok(()); // saved there since, or not a file to write over
        }
        let mode = was.unwrap_or(now).mode() & 0o7777;
        replaced(&into.dir, &into.name, &file, mode, &now, was.is_some())
    }
}

/// When what `seen` is of was read and written.
fn times(seen: &Stat) -> (TimeSpec, TimeSpec) {
    (
        TimeSpec::new(seen.0.st_atime, seen.0.st_atime_nsec),
        TimeSpec::new(seen.0.st_mtime, seen.0.st_mtime_nsec),
    )
}

/// Gives what `file` holds open the mode and times of `like`.
pub(super) fn alike(file: &OwnedFd, mode: u32, like: Option<&Stat>) -> io::Result<()> {
    // `mode_t` is narrower than `u32` on some systems.
    #[allow(clippy::cast_possible_truncation)]
    fchmod(file, Mode::from_bits_truncate(mode as libc::mode_t))?;
    if let Some(like) = like {
        let (read, written) = times(like);
        futimens(file, &read, &written)?;
    }
    Ok(())
}

/// What a file is made to hold.
pub(super) enum From<'a> {
    /// What this one holds.
    File(&'a fs::File),
    /// These.
    Bytes(&'a [u8]),
}

/// Writes what `from` holds to `into`, which is empty: what it had as it was looked at, however it
/// grows meanwhile, and nothing for where nothing was ever written, however far that goes.
fn poured(from: &fs::File, into: &mut fs::File) -> io::Result<()> {
    let raw = from.as_raw_fd();
    let whole = from.metadata()?.len();
    if whole == 0 {
        // Some file systems do not say how much a file has.
        return io::copy(&mut { from }, into).map(drop);
    }
    let seek = |at: u64, to: libc::c_int| -> nix::Result<u64> {
        // SAFETY: `lseek` on a descriptor `from` owns.
        let at = Errno::result(unsafe { libc::lseek(raw, at as libc::off_t, to) })?;
        Ok(at as u64)
    };
    let mut at = 0;
    while at < whole {
        let (from_here, to_here) = match seek(at, libc::SEEK_DATA) {
            Ok(data) if data < whole => (data, seek(data, libc::SEEK_HOLE)?.min(whole)),
            // Nothing more.
            Ok(_) | Err(Errno::ENXIO) => break,
            // A file system that does not say.
            Err(_) => (at, whole),
        };
        (&mut { from }).seek(SeekFrom::Start(from_here))?;
        into.seek(SeekFrom::Start(from_here))?;
        io::copy(&mut from.take(to_here - from_here), into)?;
        at = to_here.max(at + 1);
    }
    // Which may have been cut short since.
    into.set_len(whole.min(from.metadata()?.len()))
}

/// Makes the file `name` in `dir`, which has nothing there, holding what `from` does, with
/// `mode`, and the times of `like`.
pub(super) fn put(
    dir: &OwnedFd,
    name: &OsStr,
    from: From<'_>,
    mode: u32,
    like: Option<&Stat>,
) -> io::Result<OwnedFd> {
    let flags =
        OFlag::O_WRONLY | OFlag::O_CREAT | OFlag::O_EXCL | OFlag::O_NOFOLLOW | OFlag::O_CLOEXEC;
    let mut file: fs::File = openat(dir, name, flags, Mode::from_bits_truncate(0o600))?.into();
    match from {
        From::File(from) => poured(from, &mut file)?,
        From::Bytes(bytes) => file.write_all(bytes)?,
    }
    let file = OwnedFd::from(file);
    alike(&file, mode, like)?;
    Ok(file)
}

/// Puts a file at `name` in `dir` as [`put`] does, whole and on disk before it is moved there
/// from a name beside it that nothing else has: over what is there only where `over`.
fn replaced(
    dir: &OwnedFd,
    name: &OsStr,
    from: &fs::File,
    mode: u32,
    like: &Stat,
    over: bool,
) -> io::Result<()> {
    let beside = loop {
        let token = hex::encode(rand::random::<[u8; 8]>());
        let beside = OsString::from(format!(".{}.{token}.new", name.to_string_lossy()));
        if seen(dir, &beside)?.is_none() {
            break beside;
        }
    };
    let written = (|| {
        fs::File::from(put(dir, &beside, From::File(from), mode, Some(like))?).sync_all()?;
        if over {
            return Ok(renameat(dir, beside.as_os_str(), dir, name)?);
        }
        match linkat(dir, beside.as_os_str(), dir, name, AtFlags::empty()) {
            // Made there meanwhile, and so newer.
            Err(Errno::EEXIST) => Ok(()),
            // A file system without links.
            Err(Errno::EPERM | Errno::ENOTSUP) => Ok(renameat(dir, beside.as_os_str(), dir, name)?),
            linked => Ok(linked?),
        }
    })();
    let _ = unlinkat(dir, beside.as_os_str(), UnlinkatFlags::NoRemoveDir);
    written
}

/// How many directories deep what a program left in its home is looked at.
pub(super) const DEEPEST: usize = 128;

/// Calls `each` with every regular file beneath `dir`, which is at `below`, by the directory it
/// is in, its name and its path: through no link, and nothing of what `skips` says to leave.
/// What cannot be listed is passed over. Each directory is reached again as its turn comes, so
/// that none is held open meanwhile.
pub(super) fn walked(
    dir: &OwnedFd,
    below: &str,
    skips: &dyn Fn(&str) -> bool,
    each: &mut dyn FnMut(&OwnedFd, &OsStr, &str),
) {
    let mut pending: Vec<Vec<OsString>> = vec![Vec::new()];
    while let Some(way) = pending.pop() {
        let mut below = below.to_owned();
        for name in &way {
            below = format!("{below}/{}", from_os(name));
        }
        let reached = way.iter().try_fold(None::<OwnedFd>, |held, name| {
            let at = held.as_ref().unwrap_or(dir);
            openat(at, name.as_os_str(), passing(), Mode::empty()).map(Some)
        });
        let held = match reached {
            Ok(held) => held,
            Err(why) => {
                tracing::warn!("{below} cannot be looked at: {why}");
                continue;
            }
        };
        let dir = held.as_ref().unwrap_or(dir);
        let mut names: Vec<OsString> = match entries(dir) {
            Ok(names) => names.flatten().collect(),
            Err(why) => {
                tracing::warn!("{below} cannot be looked at: {why}");
                continue;
            }
        };
        names.sort();
        let mut inner = Vec::new();
        for name in names {
            let at = format!("{below}/{}", from_os(&name));
            if skips(&at) {
                continue;
            }
            match seen(dir, &name) {
                Ok(Some(one)) if one.is_file() => each(dir, &name, &at),
                Ok(Some(one)) if one.is_dir() && way.len() < DEEPEST => {
                    inner.push(way.iter().cloned().chain([name]).collect());
                }
                Ok(Some(one)) if one.is_dir() => {
                    tracing::warn!("{at} is too deep to be looked at");
                }
                _ => {}
            }
        }
        pending.extend(inner.into_iter().rev());
    }
}

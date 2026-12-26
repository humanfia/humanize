//! Reaching a path from a workspace held open, never outside it, as a coganchor anchor walks one
//! beneath what it exports.

use std::collections::VecDeque;
use std::ffi::{OsStr, OsString};
use std::os::fd::OwnedFd;
use std::os::unix::ffi::{OsStrExt, OsStringExt};

use nix::errno::Errno;
use nix::fcntl::{AtFlags, OFlag, openat, readlinkat};
use nix::sys::stat::{Mode, SFlag, fstatat, mkdirat};

use crate::envs::paths;

/// How a directory on the way is opened: to search it, which it may allow without being read.
#[cfg(target_os = "linux")]
const SEARCHING: OFlag = OFlag::O_PATH;
#[cfg(target_vendor = "apple")]
const SEARCHING: OFlag = OFlag::from_bits_retain(libc::O_SEARCH);
#[cfg(not(any(target_os = "linux", target_vendor = "apple")))]
const SEARCHING: OFlag = OFlag::O_RDONLY;

/// How many links one walk may follow, as the kernel counts them.
const HOPS: u32 = 40;

/// What of the last name of a path is reached.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Last {
    /// What a link there leads to, which must be there.
    Read,
    /// Where a write lands: what a link there leads to, there or not, the directories missing
    /// above it made.
    Land,
    /// The directory it names, made with those missing above it. A link there is followed only
    /// to a directory that is there.
    Make,
}

/// What was reached: the directory holding it, open, and its name there, which is `.` for a
/// directory reached as such.
pub type Reached = (OwnedFd, OsString);

struct Walk {
    /// The directories from the workspace down to where the walk is.
    held: Vec<OwnedFd>,
    /// Below the last of them: nothing is there to look a name up in, so all are to be made.
    missing: Vec<OsString>,
}

/// Reaches a path under `root`, both absolute and with no `..`.
///
/// One name at a time, each directory opened in the one before it and never through a link. A
/// link is read where it is, and followed only while it stays beneath `root`: one with an
/// absolute target only where that names `root` as it is written, and a `..` in it steps back to
/// the directory before. The directories missing are made only once the whole path is known to
/// stay beneath. A path that would leave is `EXDEV`.
pub fn reach(root: &str, path: &str, last: Last) -> nix::Result<Reached> {
    let words = |path: &str| -> Vec<OsString> {
        let words = path.split('/').filter(|one| !one.is_empty());
        words.map(OsString::from).collect()
    };
    let spelled = words(root);
    let within = paths::relative(path, root).ok_or(Errno::EXDEV)?;
    let mut todo: VecDeque<OsString> = words(&within).into();
    let flags = SEARCHING | OFlag::O_DIRECTORY | OFlag::O_CLOEXEC;
    let mut walk = Walk {
        held: vec![nix::fcntl::open(root, flags, Mode::empty())?],
        missing: Vec::new(),
    };
    // Whether the last name of a directory to make was a link: what it leads to is not made.
    let mut linked = false;
    let mut hops = 0;
    while let Some(name) = todo.pop_front() {
        if name == "." {
            continue; // a link said it leads to a directory, which was opened as one
        }
        if name == ".." {
            if !walk.missing.is_empty() {
                return Err(Errno::ENOENT);
            }
            if walk.held.len() == 1 {
                return Err(Errno::EXDEV);
            }
            walk.held.pop();
            continue;
        }
        let leaf = todo.is_empty();
        if !walk.missing.is_empty() {
            if leaf && last == Last::Land {
                walk.makes()?;
                return walk.at(name);
            }
            walk.missing.push(name);
            continue;
        }
        let target = if leaf && last != Last::Make {
            match walk.leaf(&name) {
                Ok(Some(target)) => target,
                Ok(None) => return walk.at(name),
                Err(Errno::ENOENT) if last == Last::Land => return walk.at(name),
                Err(why) => return Err(why),
            }
        } else {
            match walk.enters(&name) {
                Ok(()) => continue,
                Err(Errno::ENOENT) if last == Last::Read => return Err(Errno::ENOENT),
                Err(Errno::ENOENT) if linked => return Err(Errno::EEXIST),
                Err(Errno::ENOENT) => {
                    walk.missing.push(name);
                    continue;
                }
                Err(Errno::ELOOP | Errno::ENOTDIR) => {}
                Err(why) => return Err(why),
            }
            let making = last == Last::Make && (leaf || linked);
            let target = readlinkat(walk.here(), name.as_os_str()).map_err(|why| match why {
                // A file: on the way, or where a directory is to be, which is taken.
                Errno::EINVAL if making => Errno::EEXIST,
                Errno::EINVAL => Errno::ENOTDIR,
                why => why,
            })?;
            linked = linked || leaf && last == Last::Make;
            target
        };
        hops += 1;
        if hops > HOPS {
            return Err(Errno::ELOOP);
        }
        for one in walk.follows(&target, &spelled)?.into_iter().rev() {
            todo.push_front(one);
        }
    }
    match last {
        Last::Land => return Err(Errno::EISDIR),
        Last::Make => walk.makes()?,
        Last::Read => {}
    }
    walk.at(OsString::from("."))
}

impl Walk {
    fn here(&self) -> &OwnedFd {
        self.held.last().expect("the workspace is held")
    }

    fn at(mut self, name: OsString) -> nix::Result<Reached> {
        Ok((self.held.pop().expect("the workspace is held"), name))
    }

    /// Where the last name of a path points, or None where it is no link.
    fn leaf(&self, name: &OsStr) -> nix::Result<Option<OsString>> {
        let seen = fstatat(self.here(), name, AtFlags::AT_SYMLINK_NOFOLLOW)?;
        if SFlag::from_bits_truncate(seen.st_mode) & SFlag::S_IFMT != SFlag::S_IFLNK {
            return Ok(None);
        }
        readlinkat(self.here(), name).map(Some)
    }

    fn enters(&mut self, name: &OsStr) -> nix::Result<()> {
        let flags = SEARCHING | OFlag::O_DIRECTORY | OFlag::O_NOFOLLOW | OFlag::O_CLOEXEC;
        let entered = openat(self.here(), name, flags, Mode::empty())?;
        self.held.push(entered);
        Ok(())
    }

    /// The names a link has the walk go through next, from the workspace where it is absolute.
    fn follows(&mut self, target: &OsStr, root: &[OsString]) -> nix::Result<Vec<OsString>> {
        let target = target.as_bytes();
        let words = target.split(|one| *one == b'/');
        let words = words.filter(|one| !matches!(*one, b"" | b"."));
        let mut ahead: Vec<OsString> = words.map(|one| OsString::from_vec(one.to_vec())).collect();
        if target.starts_with(b"/") {
            if !ahead.starts_with(root) {
                return Err(Errno::EXDEV);
            }
            ahead.drain(..root.len());
            self.held.truncate(1);
        }
        if target.ends_with(b"/") || target.ends_with(b"/.") || target == b"." {
            ahead.push(OsString::from("."));
        }
        Ok(ahead)
    }

    /// Makes each missing directory in the one before it, holding each as it is made: a link
    /// found where one is to be is refused, not followed.
    fn makes(&mut self) -> nix::Result<()> {
        for name in std::mem::take(&mut self.missing) {
            let made = mkdirat(
                self.here(),
                name.as_os_str(),
                Mode::from_bits_truncate(0o777),
            );
            if !matches!(made, Ok(()) | Err(Errno::EEXIST)) {
                return made;
            }
            self.enters(&name)?;
        }
        Ok(())
    }
}

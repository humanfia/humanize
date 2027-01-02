//! Paths as a fence holds them, and where they lead.

use std::collections::{HashSet, VecDeque};
use std::ffi::{OsStr, OsString};
use std::fs::{File, OpenOptions};
use std::io;
use std::os::fd::OwnedFd;
use std::os::unix::fs::OpenOptionsExt;
use std::path::{Component, Path, PathBuf};

use nix::errno::Errno;
use nix::fcntl::{AtFlags, OFlag, openat, readlinkat};
use nix::sys::stat::{FileStat, Mode, SFlag, fstat, fstatat, mkdirat, stat};

use super::judged::Judged;
use crate::accounts::profile::normal;
use crate::wire::Fault;
use crate::wire::harness::ErrorKind;

/// How many links one path may lead through, as Linux counts them.
const LINKS: usize = 40;

/// The names a path is looked up by, in order, from the root.
fn names(path: &Path) -> impl DoubleEndedIterator<Item = OsString> + '_ {
    path.components().filter_map(|one| match one {
        Component::Normal(name) => Some(name.to_owned()),
        Component::ParentDir => Some("..".into()),
        _ => None,
    })
}

/// Walks an absolute path name by name, each link followed, told of every link on its way.
fn walked(path: &Path, mut told: impl FnMut(&Path)) -> PathBuf {
    let mut todo: VecDeque<OsString> = names(path).collect();
    let (mut at, mut links) = (PathBuf::from("/"), 0);
    while let Some(name) = todo.pop_front() {
        if name == ".." {
            at.pop();
            continue;
        }
        let next = at.join(name);
        let to = std::fs::read_link(&next);
        let Some(to) = to.ok().filter(|_| links < LINKS) else {
            at = next;
            continue;
        };
        told(&next);
        links += 1;
        if to.is_absolute() {
            at = "/".into();
        }
        for name in names(&to).rev() {
            todo.push_front(name);
        }
    }
    at
}

/// Where a path leads, each link on its way followed, whether or not anything is there.
pub fn real(path: &Path) -> PathBuf {
    walked(path, |_| ())
}

/// Where a path leads, or None where that is through a link that is in a directory of `written`, or
/// beneath one: whoever may write there may have put it there. None is for whoever may write
/// anywhere.
pub fn reached(path: &Path, written: Option<&HashSet<Entry>>) -> Option<PathBuf> {
    let mut is_theirs = false;
    let at = walked(path, |link| {
        let above = link.parent().into_iter().flat_map(Path::ancestors);
        let mut above = above.filter_map(entry);
        is_theirs |= written.is_some_and(|all| above.any(|one| all.contains(&one)));
    });
    (!is_theirs).then_some(at)
}

/// Every link on the way to a path, the path itself among them, as each is reached.
pub fn links(path: &Path) -> Vec<PathBuf> {
    let mut found = Vec::new();
    walked(path, |link| found.push(link.to_owned()));
    found
}

/// Whether anything is at a path, a link that leads nowhere too.
pub fn is_there(path: &Path) -> bool {
    path.symlink_metadata().is_ok()
}

/// A path as the system judges it, no link of it followed.
pub(crate) fn judged(path: &Path) -> Judged {
    Judged::of(&normal(path).to_string_lossy())
}

/// Where a path leads, for that to be judged. What is named by its number is told by its path
/// first: a link there may lead back out of the directory it is in, which has no name there.
pub fn leads(path: &Path) -> PathBuf {
    match path.starts_with("/.vol") {
        true => real(Path::new(judged(path).at())),
        false => real(path),
    }
}

/// The same, as the system judges it.
pub(crate) fn led(path: &Path) -> Judged {
    judged(&leads(path))
}

/// A path as a fence holds it, which is said in text.
pub fn text(path: &Path) -> Result<String, Fault> {
    let said = normal(path).to_str().map(str::to_owned);
    said.ok_or_else(|| {
        let why = format!("{} cannot be said to the controller", path.display());
        ErrorKind::HarnessUnrecoverable.fault(why)
    })
}

/// A path a driver, or a harness's profile, says: the user's home where it begins at `~`.
pub fn said(path: &str, home: &Path) -> PathBuf {
    match path.strip_prefix('~') {
        Some("") => home.to_owned(),
        Some(rest) if rest.starts_with('/') => normal(&home.join(rest.trim_start_matches('/'))),
        _ => normal(Path::new(path)),
    }
}

/// A file or a directory as itself, whatever leads to it.
pub type Entry = (u64, u64);

#[expect(clippy::unnecessary_cast, reason = "the types differ by platform")]
fn identity(seen: &FileStat) -> Entry {
    (seen.st_dev as u64, seen.st_ino as u64)
}

/// What is at a path, where it leads, or None for nothing.
pub fn entry(path: &Path) -> Option<Entry> {
    stat(path).ok().map(|one| identity(&one))
}

/// What a file that was opened is.
pub fn held(file: &File) -> Option<Entry> {
    fstat(file).ok().map(|one| identity(&one))
}

/// The directories among these there are, each as itself, however it is named.
pub fn entries<'a>(roots: impl IntoIterator<Item = &'a str>) -> HashSet<Entry> {
    let found = roots.into_iter().filter_map(|one| stat(one).ok());
    found.map(|one| identity(&one)).collect()
}

/// How a directory on the way is opened: to be searched, which one may be that cannot be read.
fn search() -> OFlag {
    #[cfg(target_os = "linux")]
    let how = OFlag::O_PATH;
    #[cfg(not(target_os = "linux"))]
    let how = OFlag::from_bits_retain(libc::O_SEARCH);
    how | OFlag::O_DIRECTORY | OFlag::O_CLOEXEC
}

/// Makes a directory that is not there, and those above it, for its user alone: through no link
/// that is in a directory of `written`, or beneath one, as whoever may write there may have put
/// it there. None is for whoever may write anywhere.
pub fn made(path: &Path, written: Option<&HashSet<Entry>>) -> io::Result<()> {
    let opens = |at: &OwnedFd, name: &OsStr| {
        openat(at, name, search() | OFlag::O_NOFOLLOW, Mode::empty()).map_err(io::Error::from)
    };
    let root = || nix::fcntl::open("/", search(), Mode::empty()).map_err(io::Error::from);
    let mut todo: VecDeque<OsString> = names(path).collect();
    let mut chain: Vec<OwnedFd> = vec![root()?];
    let mut links = 0;
    while let Some(name) = todo.pop_front() {
        if name == ".." {
            if chain.len() > 1 {
                chain.pop();
            }
            continue;
        }
        let at = &chain[chain.len() - 1];
        let seen = match fstatat(at, name.as_os_str(), AtFlags::AT_SYMLINK_NOFOLLOW) {
            Ok(seen) => seen,
            Err(Errno::ENOENT) => {
                match mkdirat(at, name.as_os_str(), Mode::S_IRWXU) {
                    Ok(()) | Err(Errno::EEXIST) => todo.push_front(name),
                    Err(why) => return Err(why.into()),
                }
                continue;
            }
            Err(why) => return Err(why.into()),
        };
        if SFlag::from_bits_truncate(seen.st_mode) & SFlag::S_IFMT != SFlag::S_IFLNK {
            let next = opens(at, &name)?;
            chain.push(next);
            continue;
        }
        links += 1;
        let mut is_theirs = written.is_none();
        for one in &chain {
            let seen = fstat(one).map_err(io::Error::from)?;
            is_theirs |= written.is_some_and(|all| all.contains(&identity(&seen)));
        }
        if is_theirs || links > LINKS {
            return Err(Errno::ELOOP.into());
        }
        let to = PathBuf::from(readlinkat(at, name.as_os_str()).map_err(io::Error::from)?);
        if to.is_absolute() {
            chain.truncate(1);
        }
        for name in names(&to).rev() {
            todo.push_front(name);
        }
    }
    Ok(())
}

/// Whether a file is of those that the system says of its processes. One whose filesystem cannot be
/// told is taken for one.
#[cfg(target_os = "linux")]
pub fn is_of_processes(file: &File) -> bool {
    use nix::sys::statfs::{PROC_SUPER_MAGIC, fstatfs};

    fstatfs(file).map_or(true, |one| one.filesystem_type() == PROC_SUPER_MAGIC)
}

#[cfg(not(target_os = "linux"))]
pub fn is_of_processes(_: &File) -> bool {
    false
}

/// Opens a file to be read, without waiting for one that has no end, and says where it leads: the
/// two are of one thing, whatever is put in its place meanwhile. None for nothing there.
pub fn opened(path: &Path) -> io::Result<Option<(File, PathBuf)>> {
    // Changed between the two, it is looked at anew.
    for _ in 0..8 {
        let mut opening = OpenOptions::new();
        let file = match opening
            .read(true)
            .custom_flags(libc::O_NONBLOCK | libc::O_NOCTTY)
            .open(path)
        {
            Ok(file) => file,
            Err(why) => {
                return match why.kind() {
                    io::ErrorKind::NotFound | io::ErrorKind::NotADirectory => Ok(None),
                    _ => Err(why),
                };
            }
        };
        let at = leads(path);
        let seen = fstat(&file).map_err(io::Error::from)?;
        let is_it = |one: PathBuf| one == at || judged(&one) == judged(&at);
        if entry(&at) == Some(identity(&seen)) && at.canonicalize().is_ok_and(is_it) {
            return Ok(Some((file, at)));
        }
    }
    Err(io::Error::other("it does not stay what it is"))
}

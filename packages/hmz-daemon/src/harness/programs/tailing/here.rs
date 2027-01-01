//! The copies on this machine. An agent's fence may let it write where they are, so nothing there
//! is followed: neither a directory on the way to a copy that is a link, nor a copy that is one, nor
//! one that is another file's by a second name.

use std::collections::HashMap;
use std::ffi::OsStr;
use std::fs::File;
use std::io;
use std::os::fd::{AsFd, OwnedFd};
use std::os::unix::fs::{FileExt, MetadataExt};
use std::path::{Component, Path, PathBuf};
use std::sync::{LazyLock, Mutex};

use nix::errno::Errno;
use nix::fcntl::{OFlag, open, openat, renameat};
use nix::sys::stat::{Mode, mkdirat};
use nix::sys::statvfs::statvfs;
use nix::unistd::{UnlinkatFlags, unlinkat};

use crate::session::lock;

/// What says that something other than a copy is in the way of one. `EMLINK` is what a BSD says of
/// a link that is not to be followed.
const IN_THE_WAY: [Errno; 5] = [
    Errno::ELOOP,
    Errno::EMLINK,
    Errno::ENOTDIR,
    Errno::EISDIR,
    Errno::ENXIO,
];

/// What a database keeps beside it, by what its own name goes on with. One left from before is read
/// as if it were of the database there is now, which then is an older one, or none at all.
const BESIDE: [&str; 3] = ["-wal", "-shm", "-journal"];
/// How much at once is left out of a copy where it is zeros alone, which a file there is anyway
/// where nothing was written.
const HOLE: usize = 64 << 10;
/// The most that is left free for whoever else writes on this machine.
const MARGIN: u64 = 256 << 20;
/// What a file of SQLite begins with.
const SQLITE: &[u8] = b"SQLite format 3\0";

/// How much all copies that go on are yet to write, by the file system they are on: what one of
/// them has taken is no room for another.
static TAKEN: LazyLock<Mutex<HashMap<u64, u64>>> = LazyLock::new(Mutex::default);
/// The file system the tests say some copies are on, and how much is free there.
#[cfg(test)]
pub static FREE: LazyLock<Mutex<HashMap<PathBuf, (u64, u64)>>> = LazyLock::new(Mutex::default);

/// The database a file is kept beside, by its name.
pub fn database(path: &str) -> Option<&str> {
    BESIDE.iter().find_map(|one| path.strip_suffix(one))
}

/// What a database may have beside it.
pub fn beside(path: &str) -> impl Iterator<Item = String> {
    BESIDE.iter().map(move |one| format!("{path}{one}"))
}

/// The file system the copies are on, and how much more may be written there.
fn free(kept: &Path) -> io::Result<(u64, u64)> {
    #[cfg(test)]
    if let Some(said) = lock(&FREE).get(kept) {
        return Ok(*said);
    }
    let there = kept.ancestors().find(|one| one.is_dir()).unwrap_or(kept);
    let on = there.metadata()?.dev();
    let found = statvfs(there)?;
    #[allow(clippy::useless_conversion, reason = "a Mac counts them in fewer bits")]
    let (free, all) = (
        u64::from(found.blocks_available()),
        u64::from(found.blocks()),
    );
    let of = |blocks: u64| blocks.saturating_mul(found.fragment_size());
    Ok((on, of(free).saturating_sub(MARGIN.min(of(all) / 20))))
}

/// The room one copy has here.
pub struct Room {
    kept: PathBuf,
    on: u64,
    /// The most it may write in all, and how much it has.
    most: u64,
    wrote: u64,
    /// How much it is yet to write of what it took.
    held: u64,
}

impl Room {
    /// All there is, or no more than half of it, for others to go on beside it.
    pub fn of(kept: &Path, shares: bool) -> io::Result<Self> {
        let taken = lock(&TAKEN);
        let (on, free) = free(kept)?;
        let free = free.saturating_sub(taken.get(&on).copied().unwrap_or_default());
        Ok(Self {
            kept: kept.to_owned(),
            on,
            most: if shares { free / 2 } else { free },
            wrote: 0,
            held: 0,
        })
    }

    /// Takes room for so much more, and says whether there is.
    pub fn takes(&mut self, size: u64) -> io::Result<bool> {
        let mut taken = lock(&TAKEN);
        let (_, free) = free(&self.kept)?;
        let taken = taken.entry(self.on).or_default();
        let is_there = self.wrote.saturating_add(self.held).saturating_add(size) <= self.most
            && taken.saturating_add(size) <= free;
        if is_there {
            *taken += size;
            self.held += size;
        }
        Ok(is_there)
    }

    /// So much of what it took is written, which its file system knows by itself.
    pub fn writes(&mut self, size: u64) {
        let size = size.min(self.held);
        self.lets_go(size);
        self.wrote += size;
    }

    /// Whatever else it took it does not write.
    pub fn ends(&mut self) {
        self.lets_go(self.held);
    }

    pub fn wrote(&self) -> u64 {
        self.wrote
    }

    /// What it wrote since it had written so much is gone again.
    pub fn undoes(&mut self, wrote: u64) {
        self.ends();
        self.wrote = wrote;
    }

    fn lets_go(&mut self, size: u64) {
        self.held -= size;
        let mut taken = lock(&TAKEN);
        if let Some(all) = taken.get_mut(&self.on) {
            *all -= size;
        }
    }
}

impl Drop for Room {
    fn drop(&mut self) {
        self.ends();
    }
}

/// Whether a copy cannot be written for what is there in its place.
pub fn is_in_the_way(why: &io::Error) -> bool {
    let errno = why.raw_os_error().map(Errno::from_raw);
    errno.is_some_and(|one| IN_THE_WAY.contains(&one))
}

/// The directory a copy goes in, and its name there. What the directory of all copies is in is
/// taken as its links lead: no agent may write there.
fn reached<'a>(kept: &Path, path: &'a str, makes: bool) -> io::Result<(OwnedFd, &'a str)> {
    let flags = OFlag::O_DIRECTORY | OFlag::O_NOFOLLOW | OFlag::O_CLOEXEC;
    let (Some(above), Some(own)) = (kept.parent(), kept.file_name()) else {
        return Err(Errno::ELOOP.into());
    };
    if makes {
        std::fs::create_dir_all(above)?;
    }
    let mut held = open(&above.canonicalize()?, flags, Mode::empty())?;
    let mut names = Vec::new();
    for one in Path::new(path).components() {
        match one {
            Component::CurDir => {}
            Component::Normal(name) => names.push(name),
            _ => return Err(Errno::ELOOP.into()),
        }
    }
    let name = names.pop();
    let Some(name) = name.and_then(OsStr::to_str) else {
        return Err(Errno::ELOOP.into());
    };
    for one in std::iter::once(own).chain(names) {
        if makes {
            match mkdirat(held.as_fd(), one, Mode::S_IRWXU) {
                Ok(()) | Err(Errno::EEXIST) => {}
                Err(why) => return Err(why.into()),
            }
        }
        held = openat(held.as_fd(), one, flags, Mode::empty())?;
    }
    Ok((held, name))
}

/// The copy of a file, None where there is none yet.
fn opened(kept: &Path, path: &str, makes: bool) -> io::Result<Option<File>> {
    let gone = |why: &io::Error| !makes && why.kind() == io::ErrorKind::NotFound;
    let (directory, name) = match reached(kept, path, makes) {
        Err(why) if gone(&why) => return Ok(None),
        reached => reached?,
    };
    let mut flags = OFlag::O_RDWR | OFlag::O_NOFOLLOW | OFlag::O_NONBLOCK | OFlag::O_CLOEXEC;
    if makes {
        flags |= OFlag::O_CREAT;
    }
    let mode = Mode::S_IRUSR | Mode::S_IWUSR;
    let file = match openat(directory.as_fd(), name, flags, mode).map_err(io::Error::from) {
        Err(why) if gone(&why) => return Ok(None),
        file => File::from(file?),
    };
    let found = file.metadata()?;
    if !found.is_file() || found.nlink() > 1 {
        return Err(Errno::ELOOP.into());
    }
    Ok(Some(file))
}

/// How long the copy of a file is, and what its last bytes are, at most so many: 0 for none yet.
pub fn ends(kept: &Path, path: &str, most: u64) -> io::Result<(u64, Vec<u8>)> {
    let Some(file) = opened(kept, path, false)? else {
        return Ok((0, Vec::new()));
    };
    let size = file.metadata()?.len();
    let mut last = vec![0; size.min(most) as usize];
    let from = size - last.len() as u64;
    file.read_exact_at(&mut last, from)?;
    Ok((size, last))
}

/// Writes this from an offset on, after which the file has nothing yet.
fn spreads(file: &File, from: u64, data: &[u8]) -> io::Result<()> {
    let offsets = (from..).step_by(HOLE);
    for (at, some) in offsets.zip(data.chunks(HOLE)) {
        if some.iter().any(|one| *one != 0) {
            file.write_all_at(some, at)?;
        }
    }
    Ok(())
}

/// Writes the copy of a file on from an offset, which is its end from then on, all of this or
/// nothing. One that is not so long as it `was` is somebody else's by now, and left alone.
pub fn writes(kept: &Path, path: &str, was: u64, from: u64, data: &[u8]) -> io::Result<()> {
    let Some(file) = opened(kept, path, true)? else {
        return Ok(());
    };
    if file.metadata()?.len() != was {
        return Ok(());
    }
    file.set_len(from)?;
    let written = spreads(&file, from, data);
    let written = written.and_then(|()| file.set_len(from + data.len() as u64));
    if written.is_err() {
        let _ = file.set_len(from);
    }
    written
}

/// Removes something from a directory, where it is there and no directory itself.
fn removes(directory: &OwnedFd, name: &str) -> io::Result<()> {
    match unlinkat(directory.as_fd(), name, UnlinkatFlags::NoRemoveDir) {
        // A Mac says the last of a directory.
        Ok(()) | Err(Errno::ENOENT | Errno::EISDIR | Errno::EPERM) => Ok(()),
        Err(why) => Err(why.into()),
    }
}

/// Whether there is a database in the place of a copy.
pub fn is_database(kept: &Path, path: &str) -> io::Result<bool> {
    let Some(file) = opened(kept, path, false)? else {
        return Ok(false);
    };
    let mut first = [0; SQLITE.len()];
    match file.read_exact_at(&mut first, 0) {
        Err(why) if why.kind() == io::ErrorKind::UnexpectedEof => Ok(false),
        read => read.map(|()| first == SQLITE),
    }
}

/// A copy being written whole, which is there only once it is.
pub struct Whole {
    directory: OwnedFd,
    name: String,
    /// What it is written as first, beside where it goes.
    first: Option<String>,
    file: File,
    pub size: u64,
}

impl Whole {
    pub fn of(kept: &Path, path: &str) -> io::Result<Self> {
        let (directory, name) = reached(kept, path, true)?;
        let first = format!(".{}.hmz-tmp", uuid::Uuid::new_v4().simple());
        let flags =
            OFlag::O_WRONLY | OFlag::O_CREAT | OFlag::O_EXCL | OFlag::O_NOFOLLOW | OFlag::O_CLOEXEC;
        let mode = Mode::S_IRUSR | Mode::S_IWUSR;
        let file = openat(directory.as_fd(), first.as_str(), flags, mode)?.into();
        Ok(Self {
            name: name.to_owned(),
            directory,
            first: Some(first),
            file,
            size: 0,
        })
    }

    pub fn adds(&mut self, data: &[u8]) -> io::Result<()> {
        spreads(&self.file, self.size, data)?;
        self.size += data.len() as u64;
        Ok(())
    }

    /// Puts a file in place with what it has beside it, which comes after it: what the one before
    /// had there is gone first, whether or not this one has its own.
    pub fn land(all: Vec<Self>) -> io::Result<()> {
        if let Some(first) = all.first() {
            for one in beside(&first.name) {
                removes(&first.directory, &one)?;
            }
        }
        all.into_iter().try_for_each(Self::lands)
    }

    fn lands(mut self) -> io::Result<()> {
        self.file.set_len(self.size)?;
        let at = self.directory.as_fd();
        let first = self.first.as_deref().unwrap_or_default();
        renameat(at, first, at, self.name.as_str())?;
        self.first = None;
        Ok(())
    }
}

impl Drop for Whole {
    fn drop(&mut self) {
        if let Some(first) = &self.first {
            let _ = unlinkat(
                self.directory.as_fd(),
                first.as_str(),
                UnlinkatFlags::NoRemoveDir,
            );
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A copy that somebody else has written to since it was looked at is theirs, whole.
    #[test]
    fn a_copy_somebody_else_wrote_to_is_left_alone() {
        let at = tempfile::tempdir().unwrap();
        let kept = at.path().join("kept");
        let read = || std::fs::read(kept.join("a/log")).unwrap();
        writes(&kept, "a/log", 0, 0, b"one\n").unwrap();
        writes(&kept, "a/log", 4, 4, b"two\n").unwrap();
        assert_eq!(read(), b"one\ntwo\n");
        for theirs in [&b"one\ntwo\ntheirs\n"[..], b"1\n"] {
            std::fs::write(kept.join("a/log"), theirs).unwrap();
            for from in [0, 4, 8] {
                writes(&kept, "a/log", 8, from, b"three\n").unwrap();
                assert_eq!(read(), theirs, "from {from}");
            }
        }
    }
}

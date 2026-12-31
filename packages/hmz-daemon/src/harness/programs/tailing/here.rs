//! The copies on this machine. An agent's fence may let it write where they are, so nothing there
//! is followed: neither a directory on the way to a copy that is a link, nor a copy that is one, nor
//! one that is another file's by a second name.

use std::ffi::OsStr;
use std::fs::File;
use std::io;
use std::os::fd::{AsFd, OwnedFd};
use std::os::unix::fs::{FileExt, MetadataExt};
use std::path::{Component, Path};

use nix::errno::Errno;
use nix::fcntl::{OFlag, open, openat, renameat};
use nix::sys::stat::{Mode, mkdirat};
use nix::unistd::{UnlinkatFlags, unlinkat};

/// What says that something other than a copy is in the way of one. `EMLINK` is what a BSD says of
/// a link that is not to be followed.
const IN_THE_WAY: [Errno; 5] = [
    Errno::ELOOP,
    Errno::EMLINK,
    Errno::ENOTDIR,
    Errno::EISDIR,
    Errno::ENXIO,
];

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

/// Writes the copy of a file on from an offset, which is its end from then on. One that is not so
/// long as it `was` is somebody else's by now, and left alone.
pub fn writes(kept: &Path, path: &str, was: u64, from: u64, data: &[u8]) -> io::Result<()> {
    let Some(file) = opened(kept, path, true)? else {
        return Ok(());
    };
    if file.metadata()?.len() == was {
        file.write_all_at(data, from)?;
        file.set_len(from + data.len() as u64)?;
    }
    Ok(())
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
        self.file.write_all_at(data, self.size)?;
        self.size += data.len() as u64;
        Ok(())
    }

    pub fn lands(mut self) -> io::Result<()> {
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

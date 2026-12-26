//! Files opened as themselves: never through a link, on the way or at the end.

use std::fs::File;
use std::io;
use std::os::fd::{AsFd, OwnedFd};
use std::path::{Component, Path};

use nix::errno::Errno;
use nix::fcntl::{OFlag, open, openat};
use nix::sys::stat::Mode;

/// How a directory on the way is opened: to search it, which it may allow without being read.
#[cfg(target_os = "linux")]
const WAY: OFlag = OFlag::O_PATH;
#[cfg(target_vendor = "apple")]
const WAY: OFlag = OFlag::from_bits_retain(libc::O_SEARCH);
#[cfg(not(any(target_os = "linux", target_vendor = "apple")))]
const WAY: OFlag = OFlag::O_RDONLY;

/// The regular file at an absolute path, reached through no link, opened to be read.
///
/// What lies where an agent may write is read as itself, and never as what a link left there
/// leads to: a link put in the way meanwhile fails the reading.
pub fn opened(at: &Path) -> io::Result<File> {
    let mut names = Vec::new();
    for one in at.components() {
        match one {
            Component::RootDir | Component::CurDir => {}
            Component::Normal(name) => names.push(name),
            _ => return Err(Errno::ELOOP.into()),
        }
    }
    let (Some(last), true) = (names.pop(), at.is_absolute()) else {
        return Err(Errno::ELOOP.into());
    };
    let common = OFlag::O_NOFOLLOW | OFlag::O_CLOEXEC;
    let mut held: OwnedFd = open("/", WAY | OFlag::O_DIRECTORY | common, Mode::empty())?;
    for name in names {
        held = openat(
            held.as_fd(),
            name,
            WAY | OFlag::O_DIRECTORY | common,
            Mode::empty(),
        )?;
    }
    // Without waiting: a pipe left there would hold the reading up for good.
    let flags = OFlag::O_RDONLY | OFlag::O_NONBLOCK | common;
    let file = File::from(openat(held.as_fd(), last, flags, Mode::empty())?);
    if !file.metadata()?.is_file() {
        return Err(Errno::EINVAL.into());
    }
    Ok(file)
}

#[cfg(test)]
mod tests {
    use std::os::unix::fs::symlink;

    use super::*;

    #[test]
    fn no_link_is_followed() {
        let root = tempfile::tempdir().unwrap();
        let root = root.path().canonicalize().unwrap();
        std::fs::create_dir(root.join("in")).unwrap();
        std::fs::write(root.join("in/one"), "1").unwrap();
        symlink(root.join("in"), root.join("way")).unwrap();
        symlink(root.join("in/one"), root.join("in/end")).unwrap();
        nix::unistd::mkfifo(&root.join("in/pipe"), Mode::S_IRWXU).unwrap();
        assert!(opened(&root.join("in/one")).is_ok());
        assert!(opened(&root.join("in/./one")).is_ok());
        for refused in [
            "way/one",
            "in/end",
            "in/pipe",
            "in",
            "in/../in/one",
            "in/gone",
        ] {
            assert!(opened(&root.join(refused)).is_err(), "{refused}");
        }
        assert!(opened(Path::new("in/one")).is_err());
    }
}

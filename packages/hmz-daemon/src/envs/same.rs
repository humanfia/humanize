//! Whether a directory of another machine may be the one at its path on this machine: in a home
//! both have from a server, or on this very machine, reached as another. A mirror kept at that
//! path would then be made over the user's own files.
//!
//! It is told by looking alone. A directory has one number on every machine that has it, as far as
//! its file system hands on the numbers of what it serves; where that is not known, it may be.

use std::fs::{File, OpenOptions};
use std::io;
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};

use nix::errno::Errno;
use nix::sys::statfs::{fstatfs, statfs};

use super::paths;

/// Says the number of a directory there, and what file system it is on: on Linux by its magic
/// number, and elsewhere whether it is a disk of the machine's own.
pub const LOOK: &str = r#"
set -- "$1/."
number=$(ls -di "$1") || exit 1
if [ "$(uname -s)" = Linux ]; then on=$(stat -f -c %t "$1")
else on=$(find "$1" -prune -fstype local); on=${on:+local}
fi
printf '%s %s\n' "${number%%/*}" "$on"
"#;

/// What a file system says of the directories it holds.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum On {
    /// A disk of the machine, or its memory: what is there is there at once.
    Disk,
    /// A server's, which numbers them alike on each machine, where they may be seen late.
    Served,
    /// One that may number them as it likes, or that is not known.
    Unknown,
}

impl On {
    /// By the magic number `statfs(2)` gives.
    fn of(magic: u64) -> Self {
        match magic {
            // ext4, xfs, btrfs, zfs, tmpfs, ramfs, overlayfs, f2fs, jfs, reiserfs, bcachefs
            0xef53 | 0x5846_5342 | 0x9123_683e | 0x2fc1_2fc1 | 0x0102_1994 | 0x8584_58f6
            | 0x794c_7630 | 0xf2f5_2010 | 0x3153_464a | 0x5265_4973 | 0xca45_1a4e => Self::Disk,
            // nfs, ceph, lustre, gpfs, beegfs
            0x6969 | 0x00c3_6400 | 0x0bd0_0bd0 | 0x4750_4653 | 0x1983_0326 => Self::Served,
            _ => Self::Unknown,
        }
    }

    fn said(on: &str) -> Self {
        match on {
            "local" => Self::Disk,
            magic => u64::from_str_radix(magic, 16).map_or(Self::Unknown, Self::of),
        }
    }
}

/// What is at a directory's path on this machine.
#[derive(Debug, PartialEq, Eq)]
pub enum Here {
    /// Nothing the other machine could have, whatever it has there.
    Another,
    /// What cannot be told from what the other machine has.
    Unknown,
    /// A directory, which is another only if the other machine has another number at `at`: the
    /// path itself, or the last on the way to it that is here, where a server's may be seen late.
    Seen { at: String, number: u64 },
}

/// Looks at a path on this machine, which may take as long as a server does to answer.
pub fn looks(path: &str) -> Here {
    // No mirror is made on any other system.
    if !cfg!(target_os = "linux") {
        return Here::Another;
    }
    let mut at = path.to_owned();
    loop {
        let (number, on) = match held(&at) {
            Ok(held) => held,
            Err(why) if why.kind() == io::ErrorKind::NotFound && at != "/" => {
                at = paths::parent(&at);
                continue;
            }
            // A file is in the way, or on it: there is no directory of anybody's.
            Err(why) if why.raw_os_error() == Some(Errno::ENOTDIR as i32) => return Here::Another,
            Err(_) => return Here::Unknown,
        };
        return match on {
            On::Unknown => Here::Unknown,
            On::Disk if at != path => Here::Another,
            On::Disk | On::Served => Here::Seen { at, number },
        };
    }
}

/// Whether what is kept at a path on this machine, which need not be there yet, is in a directory
/// of it, whichever way each is spelled.
pub fn holds(root: &str, path: &str) -> bool {
    let is_within = |root: PathBuf| {
        let mut ways = Path::new(path).ancestors();
        let real = ways.find_map(|one| one.canonicalize().ok());
        real.is_some_and(|real| real.starts_with(root))
    };
    paths::is_under(path, root) || Path::new(root).canonicalize().is_ok_and(is_within)
}

/// The number of a directory and what it is on. It is opened, by which what a server last said of
/// it is asked again, wherever this user may.
fn held(at: &str) -> io::Result<(u64, On)> {
    let mut opening = OpenOptions::new();
    let opened: io::Result<File> = opening.read(true).custom_flags(libc::O_DIRECTORY).open(at);
    let (number, on) = match opened {
        Ok(held) => (held.metadata()?.ino(), fstatfs(&held)?),
        Err(why) if why.kind() == io::ErrorKind::PermissionDenied => {
            (std::fs::metadata(at)?.ino(), statfs(at)?)
        }
        Err(why) => return Err(why),
    };
    Ok((number, magic(&on)))
}

#[cfg(target_os = "linux")]
#[allow(clippy::unnecessary_cast, clippy::cast_sign_loss)] // its width is the machine's own
fn magic(of: &nix::sys::statfs::Statfs) -> On {
    // Of 32 bits, wherever it is held in more.
    On::of(u64::from(of.filesystem_type().0 as u32))
}

#[cfg(not(target_os = "linux"))]
fn magic(_of: &nix::sys::statfs::Statfs) -> On {
    On::Unknown
}

/// Whether [`LOOK`] said of the directory seen here that the other machine has another.
pub fn is_another(number: u64, said: &str) -> bool {
    let mut words = said.split_whitespace();
    let there = words.next().and_then(|one| one.parse::<u64>().ok());
    let on = words.next().map_or(On::Unknown, On::said);
    there.is_some_and(|there| there != number) && on != On::Unknown
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_directory_is_another_only_where_its_number_is_and_can_be_relied_on() {
        for (said, is) in [
            ("8 ef53\n", true),
            ("  8  6969\n", true),
            ("8 local\n", true),
            ("7 ef53\n", false),
            ("7 6969\n", false),
            // sshfs, cifs and 9p, and what is not known.
            ("8 65735546\n", false),
            ("8 ff534d42\n", false),
            ("8 1021997\n", false),
            ("8 \n", false),
            ("8 ?\n", false),
            ("", false),
            ("what ef53\n", false),
        ] {
            assert_eq!(is_another(7, said), is, "{said:?}");
        }
    }

    #[test]
    fn what_is_kept_in_a_directory_is_told_by_any_path_of_it() {
        let home = tempfile::tempdir().unwrap();
        let (real, link) = (home.path().join("real"), home.path().join("link"));
        std::fs::create_dir(&real).unwrap();
        std::os::unix::fs::symlink(&real, &link).unwrap();
        let [real, link] = [&real, &link].map(|one| one.to_str().unwrap());

        for (root, path) in [(real, link), (link, real), (real, real), ("/no", "/no")] {
            assert!(holds(root, &format!("{path}/state/not/yet")), "{root}");
        }
        assert!(!holds(real, home.path().to_str().unwrap()));
        assert!(!holds(real, &format!("{real}beside")));
        assert!(!holds("/no", real));
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn a_path_is_looked_at_as_far_as_it_is_there() {
        let home = tempfile::tempdir().unwrap();
        let at = home.path().to_str().unwrap();
        let (_, on) = held(at).unwrap();
        // What cannot be told by here is told by nothing.
        if on != On::Disk {
            return;
        }
        let number = std::fs::metadata(at).unwrap().ino();
        let seen = Here::Seen {
            at: at.to_owned(),
            number,
        };
        assert_eq!(looks(at), seen);

        assert_eq!(looks(&format!("{at}/none/below")), Here::Another);
        std::fs::write(home.path().join("file"), "").unwrap();
        assert_eq!(looks(&format!("{at}/file")), Here::Another);
        assert_eq!(looks(&format!("{at}/file/below")), Here::Another);
    }
}

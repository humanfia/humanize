//! What a path a redirect answers is given, by what the call naming it is about to do. Port of
//! the decisions of `hmz.coganchor.providers._trace`. [Unit 15]
//!
//! A redirect is one of two kinds. A *mapped* path is a credential: a call that only asks about
//! it or opens it to read is answered with the copy [`crate::cog::staging::Staging`] keeps,
//! and one that could change it is given the account's own file and drops the copy. A *kept*
//! path is a session's, answered with the file itself always. Which of them a call is, is
//! decided here ([`changes`], [`creates`], [`copyable`]); what a rename or a link that an
//! answer has put across two filesystems does instead of failing `EXDEV` is [`Moving`].
//!
//! Pure, and so tested without ptrace: the supervisor's dispatcher is the loop around them.

use std::io;
use std::path::Path;

use crate::cog::pathcalls::PathCall;

/// What an `open` has to ask for to be one that changes things: anything but reading
/// (`_WRITING`).
const WRITING: u64 =
    (libc::O_WRONLY | libc::O_RDWR | libc::O_CREAT | libc::O_TRUNC | libc::O_APPEND) as u64;

/// The lookups a copy answers as well as the file does (`_READS`). Said this way round on
/// purpose: a call nobody has thought about is one that changes things and reaches the
/// account's own file. `readlink` of a copy (a regular file) answers `EINVAL` as the original
/// would; `chdir` never reaches a copy, since directories are not copied. The other lookups of
/// the path table (xattrs, `statfs`, watches, handles) are given the account's own file.
const READS: &[&str] = &[
    "stat",
    "lstat",
    "access",
    "readlink",
    "chdir",
    "newfstatat",
    "statx",
    "faccessat",
    "faccessat2",
    "readlinkat",
];

/// The calls whose flags say whether they write or create.
const OPENS: &[&str] = &["open", "openat", "openat2"];

/// `RENAME_NOREPLACE`: the one flag of a `renameat2` that is carried across filesystems.
const RENAME_NOREPLACE: u64 = 1;

/// Whether `call` could change what is at the path it names (`_changes`), given the flags an
/// `open` asked for (`None` where an `openat2`'s could not be read, which is taken as a write:
/// unknown is the durable answer). Reads and lookups do not; anything else does.
pub fn changes(call: &PathCall, flags: Option<u64>) -> bool {
    if READS.contains(&call.name) || call.looks {
        return false;
    }
    if OPENS.contains(&call.name) {
        return flags.is_none_or(|flags| flags & WRITING != 0);
    }
    true
}

/// Whether a call that changes things may make something at a path it names (`_creates`):
/// one that creates, links or renames, and an `open` asking to create.
pub fn creates(call: &PathCall, flags: Option<u64>) -> bool {
    if call.makes {
        return true;
    }
    OPENS.contains(&call.name) && flags.is_some_and(|flags| flags & libc::O_CREAT as u64 != 0)
}

/// Whether a read by `call` may be answered with a copy: anything but a lookup a copy cannot
/// answer for its original (`_UNCOPIED = LOOKS - _READS`).
pub fn copyable(call: &PathCall) -> bool {
    !call.looks || READS.contains(&call.name)
}

/// How a call that moves or links one path to another treats what it names: whether the source
/// stays where it is (a link), and whether the destination may already be there (a rename
/// without `RENAME_NOREPLACE`). `None` for every other call, and for a `renameat2` asking for
/// what a copy cannot do (`RENAME_EXCHANGE`, `RENAME_WHITEOUT`).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Moving {
    pub keeps: bool,
    pub replaces: bool,
}

impl Moving {
    /// What `call`, with `flags` in its flags argument, moves (`renameat2`'s and `linkat`'s
    /// fifth argument; ignored for the rest).
    pub fn of(call: &str, flags: u64) -> Option<Self> {
        match call {
            "rename" | "renameat" => Some(Moving {
                keeps: false,
                replaces: true,
            }),
            "renameat2" if flags & !RENAME_NOREPLACE == 0 => Some(Moving {
                keeps: false,
                replaces: flags == 0,
            }),
            "link" | "linkat" => Some(Moving {
                keeps: true,
                replaces: false,
            }),
            _ => None,
        }
    }

    /// Does what the call asked from `from` to `to`, which are on different filesystems
    /// (`EXDEV` for the kernel): the file is copied into a new file beside `to`, renamed or
    /// linked onto it, and `from` unlinked unless a link keeps it. `Ok(false)` where they are
    /// on one filesystem after all, `from` is not a regular file, or either cannot be looked
    /// at: the call is then left to the kernel, which says what it would have said of it. A
    /// copy, so a link made this way is a file of its own.
    pub fn across(self, from: &str, to: &str, unique: &str) -> io::Result<bool> {
        use std::fs::{self, File, OpenOptions};
        use std::os::unix::fs::{MetadataExt, OpenOptionsExt, PermissionsExt};
        let Ok(mut source) = File::options()
            .read(true)
            .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
            .open(from)
        else {
            return Ok(false);
        };
        let Ok(was) = source.metadata() else {
            return Ok(false);
        };
        let Some(parent) = Path::new(to).parent() else {
            return Ok(false);
        };
        let Ok(there) = fs::metadata(parent) else {
            return Ok(false);
        };
        if !was.is_file() || there.dev() == was.dev() {
            return Ok(false);
        }
        // Nothing is written where `from` could not then be unlinked, as the kernel would
        // refuse such a rename before changing anything.
        if !self.keeps {
            let here = Path::new(from).parent().unwrap_or(Path::new("/"));
            nix::unistd::access(
                here,
                nix::unistd::AccessFlags::W_OK | nix::unistd::AccessFlags::X_OK,
            )?;
        }
        let beside = format!("{to}.{unique}");
        let mut copy = OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(was.permissions().mode() & 0o7777)
            .open(&beside)?;
        let placed = io::copy(&mut source, &mut copy)
            .and_then(|_| copy.sync_all())
            .and_then(|()| {
                if self.replaces {
                    fs::rename(&beside, to)
                } else {
                    fs::hard_link(&beside, to).and_then(|()| fs::remove_file(&beside))
                }
            });
        if let Err(why) = placed {
            let _ = fs::remove_file(&beside);
            return Err(why);
        }
        if !self.keeps {
            fs::remove_file(from)?;
        }
        Ok(true)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::cog::pathcalls::PathArg;

    const ARGS: &[PathArg] = &[PathArg {
        path: 0,
        dirfd: None,
    }];

    fn call(name: &'static str, looks: bool, makes: bool) -> PathCall {
        PathCall {
            name,
            args: ARGS,
            looks,
            makes,
        }
    }

    #[test]
    fn what_a_call_does_decides_between_the_copy_and_the_file() {
        let stat = call("stat", true, false);
        let getxattr = call("getxattr", true, false);
        let unlink = call("unlink", false, false);
        let rename = call("rename", false, true);
        let open = call("open", false, false);
        let openat2 = call("openat2", false, false);
        let rdonly = libc::O_RDONLY as u64;

        assert!(!changes(&stat, None) && copyable(&stat));
        assert!(!changes(&getxattr, None) && !copyable(&getxattr));
        assert!(changes(&unlink, None) && !creates(&unlink, None));
        assert!(changes(&rename, None) && creates(&rename, None));
        assert!(!changes(&open, Some(rdonly)) && copyable(&open));
        for writes in [libc::O_WRONLY, libc::O_RDWR, libc::O_TRUNC, libc::O_APPEND] {
            assert!(changes(&open, Some(writes as u64)) && !creates(&open, Some(writes as u64)));
        }
        let creat = (libc::O_CREAT | libc::O_WRONLY) as u64;
        assert!(changes(&open, Some(creat)) && creates(&open, Some(creat)));
        // An `open_how` that could not be read is a write, and not a create.
        assert!(changes(&openat2, None) && !creates(&openat2, None));
    }

    #[test]
    fn what_moves_is_read_off_the_call_and_its_flags() {
        let renamed = Some(Moving {
            keeps: false,
            replaces: true,
        });
        assert_eq!(Moving::of("rename", 0), renamed);
        assert_eq!(Moving::of("renameat2", 0), renamed);
        assert_eq!(
            Moving::of("renameat2", RENAME_NOREPLACE),
            Some(Moving {
                keeps: false,
                replaces: false,
            })
        );
        // An exchange cannot be done with a copy.
        assert_eq!(Moving::of("renameat2", 2), None);
        assert_eq!(
            Moving::of("linkat", 0x400),
            Some(Moving {
                keeps: true,
                replaces: false,
            })
        );
        assert_eq!(Moving::of("unlink", 0), None);
    }

    #[test]
    fn a_move_on_one_filesystem_is_left_to_the_kernel() {
        let dir = tempfile::tempdir().unwrap();
        let from = dir.path().join("a");
        std::fs::write(&from, b"x").unwrap();
        let to = dir.path().join("b");
        let moving = Moving::of("rename", 0).unwrap();
        assert!(
            !moving
                .across(from.to_str().unwrap(), to.to_str().unwrap(), "u")
                .unwrap()
        );
        assert!(from.exists() && !to.exists());
        // What is not there is the kernel's to say so of.
        assert!(
            !moving
                .across("/no/such/a", to.to_str().unwrap(), "u")
                .unwrap()
        );
    }
}

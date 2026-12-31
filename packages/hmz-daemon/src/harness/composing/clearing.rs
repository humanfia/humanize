//! Takes away a directory that the programs of a session wrote what they liked in: however many
//! files are in it and however deep, whatever modes they were left with.
//!
//! No directory is entered beneath another. Each that is found is moved up into the one that is
//! being emptied first, by a name of this one's, so that neither the stack nor the descriptors it
//! takes grow with what is there, and no path is ever too long. No link is followed.

use std::ffi::{CStr, CString};
use std::fs::File;
use std::io;
use std::os::fd::{AsFd, BorrowedFd, OwnedFd};
use std::path::Path;
use std::time::{Duration, Instant};

use nix::dir::Dir;
use nix::errno::Errno;
use nix::fcntl::{AtFlags, OFlag, openat, renameat};
use nix::sys::stat::{FchmodatFlags, Mode, SFlag, fchmod, fchmodat, fstatat};
use nix::unistd::{UnlinkatFlags, unlinkat};

/// How long one is worked at. Nothing makes more in it by then: whoever could is gone.
const LONGEST: Duration = Duration::from_secs(600);

/// How a directory is opened to be emptied.
fn directory() -> OFlag {
    OFlag::O_RDONLY | OFlag::O_DIRECTORY | OFlag::O_NOFOLLOW | OFlag::O_CLOEXEC
}

struct Clearing<'a> {
    root: BorrowedFd<'a>,
    /// What a directory that was moved up is named, before its number.
    mark: String,
    /// How many were, and how many of those are gone.
    moved: u64,
    done: u64,
    until: Instant,
}

impl Clearing<'_> {
    fn named(&self, number: u64) -> CString {
        let name = format!("{}{number}", self.mark);
        CString::new(name).expect("it has no zero")
    }

    /// Takes away what is in a directory, each that is one itself moved up. What cannot be is
    /// left. A directory that changes as it is read may not show all it has, so it is read again
    /// for as long as something of it went.
    fn empties(&mut self, at: BorrowedFd) {
        while Instant::now() < self.until {
            let read = openat(at, c".", directory(), Mode::empty());
            let Ok(mut read) = read.and_then(Dir::from_fd) else {
                return;
            };
            let mut went = false;
            for one in read.iter().map_while(Result::ok) {
                let name = one.file_name();
                if name == c"." || name == c".." || self.is_moved(name) {
                    continue;
                }
                went |= self.takes(at, name).is_ok();
            }
            if !went {
                return;
            }
        }
    }

    fn is_moved(&self, name: &CStr) -> bool {
        name.to_bytes().starts_with(self.mark.as_bytes())
    }

    fn takes(&mut self, at: BorrowedFd, name: &CStr) -> nix::Result<()> {
        let seen = fstatat(at, name, AtFlags::AT_SYMLINK_NOFOLLOW)?;
        let kind = SFlag::from_bits_truncate(seen.st_mode) & SFlag::S_IFMT;
        if kind != SFlag::S_IFDIR {
            return unlinkat(at, name, UnlinkatFlags::NoRemoveDir);
        }
        // To be entered, and to be moved, which changes what it holds as `..`.
        let mode = Mode::from_bits_truncate(seen.st_mode);
        if !mode.contains(Mode::S_IRWXU) {
            fchmodat(at, name, Mode::S_IRWXU, FchmodatFlags::NoFollowSymlink)?;
        }
        renameat(at, name, self.root, self.named(self.moved).as_c_str())?;
        self.moved += 1;
        Ok(())
    }

    fn all(mut self) {
        self.empties(self.root);
        while self.done < self.moved && Instant::now() < self.until {
            let name = self.named(self.done);
            self.done += 1;
            if let Ok(at) = openat(self.root, name.as_c_str(), directory(), Mode::empty()) {
                let at: OwnedFd = at;
                self.empties(at.as_fd());
            }
            let _ = unlinkat(self.root, name.as_c_str(), UnlinkatFlags::RemoveDir);
        }
    }
}

/// Takes away a directory with all in it, `held` being that directory as it was opened, whatever is
/// at its path by now. What cannot be is left there, and is told by the error.
pub fn cleared(at: &Path, held: &File) -> io::Result<()> {
    // Whoever wrote in it may have kept others from doing so.
    let _ = fchmod(held, Mode::S_IRWXU);
    let clearing = Clearing {
        root: held.as_fd(),
        mark: format!("{}-", uuid::Uuid::new_v4().simple()),
        moved: 0,
        done: 0,
        until: Instant::now() + LONGEST,
    };
    clearing.all();
    match std::fs::remove_dir(at) {
        Err(why) if why.raw_os_error() == Some(Errno::ENOENT as i32) => Ok(()),
        done => done,
    }
}

#[cfg(test)]
mod tests {
    use std::os::unix::fs::{PermissionsExt, symlink};

    use super::*;

    fn clears(at: &Path) -> io::Result<()> {
        cleared(at, &File::open(at).unwrap())
    }

    /// REQ-HRNDRV-062: nothing is left of what a session wrote, however it left that, and what a
    /// link of it leads to is as it was.
    #[test]
    fn req_hrndrv_062_whatever_was_left_in_it_is_gone() {
        let top = tempfile::tempdir().unwrap();
        let (at, kept) = (top.path().join("at"), top.path().join("kept"));
        for one in [&at, &kept] {
            std::fs::create_dir(one).unwrap();
        }
        std::fs::write(kept.join("file"), "kept").unwrap();
        symlink(&kept, at.join("linked")).unwrap();
        symlink("/nonexistent", at.join("nowhere")).unwrap();
        for mode in [0o000, 0o500, 0o300] {
            let shut = at.join(format!("shut-{mode}"));
            std::fs::create_dir_all(shut.join("a/b")).unwrap();
            std::fs::write(shut.join("a/file"), "").unwrap();
            symlink(&kept, shut.join("a/b/linked")).unwrap();
            for one in [shut.join("a"), shut] {
                std::fs::set_permissions(one, PermissionsExt::from_mode(mode)).unwrap();
            }
        }
        for one in 0..3000 {
            std::fs::write(at.join(one.to_string()), "").unwrap();
        }
        std::fs::set_permissions(&at, PermissionsExt::from_mode(0o500)).unwrap();
        clears(&at).unwrap();
        assert!(!at.exists());
        assert_eq!(std::fs::read_to_string(kept.join("file")).unwrap(), "kept");
        clears(&kept).unwrap();
    }

    /// The same of one that is deeper than any path is long, on a stack that holds no frame for
    /// each and with few descriptors.
    #[test]
    fn req_hrndrv_062_one_that_is_too_deep_for_a_path_is_gone() {
        let top = tempfile::tempdir().unwrap();
        let at = top.path().join("at");
        std::fs::create_dir(&at).unwrap();
        let mut within: OwnedFd = File::open(&at).unwrap().into();
        // Some systems have no more than what a path is long.
        for _ in 0..3000 {
            let made = nix::sys::stat::mkdirat(&within, c"d", Mode::S_IRWXU);
            let Ok(next) = made.and_then(|()| openat(&within, c"d", directory(), Mode::empty()))
            else {
                break;
            };
            within = next;
        }
        drop(within);
        let of = at.clone();
        let small = std::thread::Builder::new().stack_size(128 << 10);
        let done = small.spawn(move || clears(&of)).unwrap().join();
        done.unwrap().unwrap();
        assert!(!at.exists());
    }
}

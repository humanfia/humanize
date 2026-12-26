//! What is put in its place whole or not at all, one at a time.

use std::collections::HashMap;
use std::collections::hash_map::Entry;
use std::fs;
use std::io;
use std::os::unix::fs::{DirBuilderExt, PermissionsExt};
use std::path::{Path, PathBuf};
use std::sync::{Condvar, Mutex};
use std::time::{Duration, SystemTime};

use tokio_util::sync::CancellationToken;
use uuid::Uuid;

use super::manifest::reason;
use super::program::{GIVEN_UP, cancelled, wanted};
use super::source::{is_within, name_of};
use crate::session::lock;

/// Each place somebody has the turn at, and what gives up whoever has it for nobody who asked.
static HELD: Mutex<Option<HashMap<PathBuf, Option<CancellationToken>>>> = Mutex::new(None);
static FREED: Condvar = Condvar::new();
/// How long until one that waits looks whether its call was given up.
const LOOKING: Duration = Duration::from_millis(50);

/// The turn of whoever changes what is at a path, held by one at a time of this process.
pub struct Turn(PathBuf);

impl Turn {
    /// Waits for the turn at a path, for as long as the call it is for is not given up.
    pub fn at(place: &Path) -> Result<Self, String> {
        Self::waits(place, None, false)
    }

    /// As [`Self::at`], for work nobody asked for: the call it is for is given up once somebody
    /// asks for the turn by [`Self::ahead`].
    pub fn unasked(place: &Path) -> Result<Self, String> {
        Self::waits(place, Some(cancelled()), false)
    }

    /// As [`Self::at`], for what somebody asked for, which waits for none that nobody did.
    pub fn ahead(place: &Path) -> Result<Self, String> {
        Self::waits(place, None, true)
    }

    fn waits(
        place: &Path,
        gives_up: Option<CancellationToken>,
        ahead: bool,
    ) -> Result<Self, String> {
        let cancelled = cancelled();
        let mut held = lock(&HELD);
        while !cancelled.is_cancelled() {
            match held.get_or_insert_default().entry(place.to_owned()) {
                Entry::Vacant(free) => {
                    free.insert(gives_up);
                    return Ok(Self(place.to_owned()));
                }
                Entry::Occupied(taken) => {
                    if let Some(unasked) = taken.get().as_ref().filter(|_| ahead) {
                        unasked.cancel();
                    }
                }
            }
            let waited = FREED.wait_timeout(held, LOOKING);
            held = waited.unwrap_or_else(|gone| gone.into_inner()).0;
        }
        Err(GIVEN_UP.to_owned())
    }
}

impl Drop for Turn {
    fn drop(&mut self) {
        lock(&HELD).get_or_insert_default().remove(&self.0);
        FREED.notify_all();
    }
}

/// A hidden directory beside a place, where what goes there is made. It is gone, with all in it,
/// once it is let go of; what one that was killed left is, once it is old.
pub struct Holding(pub PathBuf);

impl Holding {
    /// Makes one beside `place`. What another of the same place left `stale` ago is taken away.
    pub fn beside(place: &Path, stale: Duration) -> Result<Self, String> {
        let (within, name) = (place.parent().unwrap_or(place), name_of(place));
        let failed = |why: io::Error| {
            format!(
                "{} could not be written: {}",
                within.display(),
                reason(&why)
            )
        };
        fs::create_dir_all(within).map_err(failed)?;
        let prefix = format!(".{name}.");
        let since = SystemTime::now().checked_sub(stale);
        for one in within.read_dir().into_iter().flatten().flatten() {
            let old = one.metadata().and_then(|of| of.modified());
            if one.file_name().to_string_lossy().starts_with(&prefix)
                && old.is_ok_and(|old| since.is_some_and(|since| old < since))
            {
                let _ = fs::remove_dir_all(one.path()).or_else(|_| fs::remove_file(one.path()));
            }
        }
        let at = within.join(format!("{prefix}{}", Uuid::new_v4().simple()));
        fs::DirBuilder::new()
            .mode(0o700)
            .create(&at)
            .map_err(failed)?;
        Ok(Self(at))
    }
}

impl Drop for Holding {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

/// Moves a finished directory to its place by one rename. What was there is where `held` was after
/// it, for whoever made that to take away. Nothing is put anywhere for a call given up.
pub fn put(held: &Path, at: &Path) -> Result<(), String> {
    wanted()?;
    let failed = |why: io::Error| {
        format!(
            "{} could not be put in place: {}",
            at.display(),
            reason(&why)
        )
    };
    // Moved onto an empty directory, one is replaced: what is there is always exchanged.
    if at.symlink_metadata().is_err() {
        return fs::rename(held, at).map_err(failed);
    }
    match exchanged(held, at) {
        Err(why)
            if matches!(
                why.raw_os_error(),
                Some(libc::EINVAL | libc::ENOSYS | libc::ENOTSUP)
            ) =>
        {
            // A file system that cannot exchange two: what was there is moved aside first, and
            // back where the other then does not go.
            let aside = held.with_file_name(format!(".was.{}", Uuid::new_v4().simple()));
            fs::rename(at, &aside).map_err(failed)?;
            fs::rename(held, at).map_err(|why| {
                let _ = fs::rename(&aside, at);
                failed(why)
            })
        }
        done => done.map_err(failed),
    }
}

#[cfg(target_os = "linux")]
fn exchanged(one: &Path, other: &Path) -> io::Result<()> {
    use std::os::unix::ffi::OsStrExt;
    let said = |at: &Path| std::ffi::CString::new(at.as_os_str().as_bytes());
    let (one, other, here) = (said(one)?, said(other)?, libc::AT_FDCWD);
    let (from, to, flags) = (one.as_ptr(), other.as_ptr(), libc::RENAME_EXCHANGE);
    // SAFETY: two paths that end in a NUL and outlive the call, which not every C library has a
    // function for.
    match unsafe { libc::syscall(libc::SYS_renameat2, here, from, here, to, flags) } {
        0 => Ok(()),
        _ => Err(io::Error::last_os_error()),
    }
}

#[cfg(target_os = "macos")]
fn exchanged(one: &Path, other: &Path) -> io::Result<()> {
    use std::os::unix::ffi::OsStrExt;
    let said = |at: &Path| std::ffi::CString::new(at.as_os_str().as_bytes());
    let (one, other) = (said(one)?, said(other)?);
    // SAFETY: two paths that end in a NUL and outlive the call.
    match unsafe { libc::renamex_np(one.as_ptr(), other.as_ptr(), libc::RENAME_SWAP) } {
        0 => Ok(()),
        _ => Err(io::Error::last_os_error()),
    }
}

/// Has nobody but its user look into a directory made here: how to sign in to a repository may be
/// said by a URL in it.
pub fn keeps_private(at: &Path) -> Result<(), String> {
    fs::set_permissions(at, fs::Permissions::from_mode(0o700)).map_err(|why| {
        format!(
            "{} could not be made private: {}",
            at.display(),
            reason(&why)
        )
    })
}

/// What is done with a link in what is copied.
#[derive(Clone, Copy)]
pub enum Links<'a> {
    /// It is copied as one.
    Kept,
    Refused,
    /// What it leads to is copied, and refused where that is outside of a directory.
    Followed(&'a Path),
}

/// The most directories one may be in another: a link may lead to where it is itself.
const DEEP: usize = 64;

/// Copies a directory whole but for what is named in `without`. What is neither a file, a link nor
/// a directory is refused.
pub fn copied(from: &Path, to: &Path, without: &[&str], links: Links) -> Result<(), String> {
    copies(from, to, without, links, 0)
}

fn copies(
    from: &Path,
    to: &Path,
    without: &[&str],
    links: Links,
    deep: usize,
) -> Result<(), String> {
    if deep > DEEP {
        return Err(format!(
            "{} holds more directories in one another than there may be",
            from.display()
        ));
    }
    let failed = |at: &Path, why: io::Error| {
        format!("{} could not be copied: {}", at.display(), reason(&why))
    };
    fs::create_dir(to).map_err(|why| failed(to, why))?;
    for one in from.read_dir().map_err(|why| failed(from, why))? {
        let one = one.map_err(|why| failed(from, why))?;
        let (at, name) = (one.path(), one.file_name());
        if without.iter().any(|skip| name == *skip) {
            continue;
        }
        let into = to.join(&name);
        let mut kind = one.file_type().map_err(|why| failed(&at, why))?;
        if kind.is_symlink() {
            match links {
                Links::Kept => {
                    let link = at.read_link().map_err(|why| failed(&at, why))?;
                    std::os::unix::fs::symlink(link, into).map_err(|why| failed(&at, why))?;
                    continue;
                }
                Links::Followed(root) if is_within(&at, root) => {
                    kind = at.metadata().map_err(|why| failed(&at, why))?.file_type();
                }
                Links::Followed(root) => {
                    let (at, root) = (at.display(), root.display());
                    return Err(format!("{at} is a link out of {root}"));
                }
                Links::Refused => {
                    let at = at.display();
                    return Err(format!("driver contains a symbolic link: {at}"));
                }
            }
        }
        if kind.is_dir() {
            copies(&at, &into, without, links, deep + 1)?;
        } else if kind.is_file() {
            fs::copy(&at, into).map_err(|why| failed(&at, why))?;
        } else {
            return Err(format!(
                "{} is neither a file nor a directory",
                at.display()
            ));
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::catalog::program::during;

    #[test]
    fn what_was_there_is_exchanged_for_what_is_put() {
        let root = tempfile::tempdir().unwrap();
        let at = root.path().join("x");
        for text in ["1", "2"] {
            let holding = Holding::beside(&at, Duration::from_secs(600)).unwrap();
            let held = holding.0.join("x");
            fs::create_dir(&held).unwrap();
            fs::write(held.join("version"), text).unwrap();
            put(&held, &at).unwrap();
            assert_eq!(fs::read_to_string(at.join("version")).unwrap(), text);
        }
        assert_eq!(root.path().read_dir().unwrap().count(), 1);
    }

    #[test]
    fn what_a_killed_one_left_is_swept_once_it_is_old() {
        let root = tempfile::tempdir().unwrap();
        let at = root.path().join("x");
        let left = root.path().join(".x.left");
        fs::create_dir(&left).unwrap();
        drop(Holding::beside(&at, Duration::from_secs(600)).unwrap());
        assert!(left.is_dir());
        std::thread::sleep(Duration::from_millis(20));
        drop(Holding::beside(&at, Duration::from_millis(1)).unwrap());
        assert!(!left.is_dir());
    }

    #[test]
    fn a_turn_is_one_at_a_time() {
        let place = Path::new("/nowhere/x");
        let held = Turn::at(place).unwrap();
        let other = std::thread::spawn(|| drop(Turn::at(Path::new("/nowhere/x")).unwrap()));
        std::thread::sleep(Duration::from_millis(20));
        assert!(!other.is_finished());
        let call = tokio_util::sync::CancellationToken::new();
        let gives_up = call.clone();
        let waits =
            std::thread::spawn(|| during(call, || Turn::at(Path::new("/nowhere/x")).is_err()));
        std::thread::sleep(Duration::from_millis(20));
        gives_up.cancel();
        assert!(waits.join().unwrap());
        drop(held);
        other.join().unwrap();
    }

    #[test]
    fn a_link_is_kept_or_refused_and_a_pipe_never_read() {
        let root = tempfile::tempdir().unwrap();
        let from = root.path().join("from");
        fs::create_dir_all(from.join(".git")).unwrap();
        std::os::unix::fs::symlink("nowhere", from.join("link")).unwrap();
        copied(&from, &root.path().join("a"), &[".git"], Links::Kept).unwrap();
        assert!(root.path().join("a/link").is_symlink());
        assert!(!root.path().join("a/.git").exists());
        let why = copied(&from, &root.path().join("b"), &[], Links::Refused).unwrap_err();
        assert!(
            why.starts_with("driver contains a symbolic link: "),
            "{why}"
        );
        let followed = Links::Followed(&from);
        copied(&from, &root.path().join("d"), &[".git"], followed).unwrap_err();
        fs::remove_file(from.join("link")).unwrap();
        fs::write(from.join("a"), "held").unwrap();
        std::os::unix::fs::symlink("a", from.join("link")).unwrap();
        copied(&from, &root.path().join("e"), &[".git"], followed).unwrap();
        assert!(
            root.path()
                .join("e/link")
                .symlink_metadata()
                .unwrap()
                .is_file()
        );
        fs::remove_file(from.join("link")).unwrap();
        std::os::unix::fs::symlink(".", from.join("link")).unwrap();
        copied(&from, &root.path().join("f"), &[".git"], followed).unwrap_err();
        fs::remove_file(from.join("link")).unwrap();
        nix::unistd::mkfifo(&from.join("pipe"), nix::sys::stat::Mode::S_IRWXU).unwrap();
        copied(&from, &root.path().join("c"), &[], Links::Kept).unwrap_err();
    }
}

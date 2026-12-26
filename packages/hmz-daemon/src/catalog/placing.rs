//! What is put in its place whole or not at all, one at a time.

use std::collections::HashMap;
use std::collections::hash_map::Entry;
use std::fs;
use std::io;
use std::os::unix::fs::{DirBuilderExt, FileTypeExt, PermissionsExt};
use std::path::{Path, PathBuf};
use std::sync::{Condvar, Mutex};
use std::time::{Duration, SystemTime};

use tokio_util::sync::CancellationToken;
use uuid::Uuid;

use super::names::quoted;
use super::program::{GIVEN_UP, cancelled, wanted};
use super::source::{is_within, name_of};
use crate::epic::whole;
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
        made(within)?;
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
        private(&at)?;
        Ok(Self(at))
    }
}

impl Drop for Holding {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

/// Makes a directory where there is none, and those it is in.
fn made(at: &Path) -> Result<(), String> {
    let mut done = fs::create_dir(at);
    if let (Err(why), Some(within)) = (&done, at.parent())
        && why.kind() == io::ErrorKind::NotFound
    {
        made(within)?;
        done = fs::create_dir(at);
    }
    match done {
        Err(why) if !at.is_dir() => Err(whole(&why, at)),
        _ => Ok(()),
    }
}

/// Makes a directory only this user can look into.
pub fn private(at: &Path) -> Result<(), String> {
    let done = fs::DirBuilder::new().mode(0o700).create(at);
    done.map_err(|why| whole(&why, at))
}

/// Why something does not go from one path to another.
pub fn unmoved(why: &io::Error, from: &Path, to: &Path) -> String {
    format!("{} -> {}", whole(why, from), quoted(&to.to_string_lossy()))
}

/// Moves a finished directory to its place by one rename. What was there is where `held` was after
/// it, for whoever made that to take away. Nothing is put anywhere for a call given up.
pub fn put(held: &Path, at: &Path) -> Result<(), String> {
    wanted()?;
    let failed = |why: io::Error| unmoved(&why, held, at);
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
    let done = fs::set_permissions(at, fs::Permissions::from_mode(0o700));
    done.map_err(|why| whole(&why, at))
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

/// Copies a directory whole but for what is named in `without`. A link that is not to be copied is
/// refused. What fails is said of each file, once what else there is has been copied.
pub fn copied(from: &Path, to: &Path, without: &[&str], links: Links) -> Result<(), String> {
    let mut copying = Copying {
        without,
        links,
        failed: Vec::new(),
    };
    match copying.copies(from, to, 0) {
        Err(Halt::Refused(why) | Halt::Failed(why)) => Err(why),
        Ok(()) if copying.failed.is_empty() => Ok(()),
        Ok(()) => Err(format!("[{}]", copying.failed.join(", "))),
    }
}

struct Copying<'a> {
    without: &'a [&'a str],
    links: Links<'a>,
    failed: Vec<String>,
}

/// Why a directory is not copied.
enum Halt {
    /// It holds what there may not be, so that nothing more is copied of it all.
    Refused(String),
    Failed(String),
}

impl Copying<'_> {
    fn copies(&mut self, from: &Path, to: &Path, deep: usize) -> Result<(), Halt> {
        if deep > DEEP {
            return Err(Halt::Refused(format!(
                "{} holds more directories in one another than there may be",
                from.display()
            )));
        }
        let failed = |at: &Path, why: io::Error| Halt::Failed(whole(&why, at));
        let all = from.read_dir().map_err(|why| failed(from, why))?;
        fs::create_dir(to).map_err(|why| failed(to, why))?;
        for one in all {
            let name = one.map_err(|why| failed(from, why))?.file_name();
            if self.without.iter().any(|skip| name == *skip) {
                continue;
            }
            let (at, into) = (from.join(&name), to.join(&name));
            match self.copies_one(&at, &into, deep) {
                Err(Halt::Failed(why)) => {
                    let paths = [&at, &into].map(|one| quoted(&one.to_string_lossy()));
                    let [at, into] = paths;
                    self.failed
                        .push(format!("({at}, {into}, {})", quoted(&why)));
                }
                done => done?,
            }
        }
        Ok(())
    }

    fn copies_one(&mut self, at: &Path, into: &Path, deep: usize) -> Result<(), Halt> {
        let failed = |why: io::Error| Halt::Failed(whole(&why, at));
        let mut kind = at.symlink_metadata().map_err(failed)?.file_type();
        if kind.is_symlink() {
            match self.links {
                Links::Kept => {
                    let link = at.read_link().map_err(failed)?;
                    return std::os::unix::fs::symlink(&link, into)
                        .map_err(|why| Halt::Failed(unmoved(&why, &link, into)));
                }
                Links::Followed(root) if is_within(at, root) => {
                    kind = at.metadata().map_err(failed)?.file_type();
                }
                Links::Followed(root) => {
                    let (at, root) = (at.display(), root.display());
                    return Err(Halt::Refused(format!("{at} is a link out of {root}")));
                }
                Links::Refused => {
                    let at = at.display();
                    return Err(Halt::Refused(format!(
                        "driver contains a symbolic link: {at}"
                    )));
                }
            }
        }
        if kind.is_dir() {
            return self.copies(at, into, deep + 1);
        }
        if !kind.is_file() {
            let what = match kind.is_fifo() {
                true => "a named pipe",
                false => "neither a file nor a directory",
            };
            return Err(Halt::Failed(format!("`{}` is {what}", at.display())));
        }
        fs::copy(at, into).map(drop).map_err(|why| {
            Halt::Failed(if fs::File::open(at).is_err() {
                whole(&why, at)
            } else if !into.exists() {
                whole(&why, into)
            } else {
                unmoved(&why, at, into)
            })
        })
    }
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

    /// Whoever may write everywhere fails at none of it.
    #[test]
    fn what_fails_is_said_of_each_file_and_the_rest_is_copied() {
        use std::os::unix::fs::PermissionsExt;
        let root = tempfile::tempdir().unwrap();
        let (from, to) = (root.path().join("from"), root.path().join("to"));
        fs::create_dir_all(from.join("in")).unwrap();
        for name in ["a", "in/b", "in/c"] {
            fs::write(from.join(name), name).unwrap();
        }
        let may = fs::Permissions::from_mode(0o000);
        fs::set_permissions(from.join("in/b"), may).unwrap();
        nix::unistd::mkfifo(&from.join("pipe"), nix::sys::stat::Mode::S_IRWXU).unwrap();
        let why = copied(&from, &to, &[], Links::Kept).unwrap_err();
        assert_eq!(fs::read_to_string(to.join("a")).unwrap(), "a");
        assert_eq!(fs::read_to_string(to.join("in/c")).unwrap(), "in/c");
        let said = |name: &str, why: String| {
            let [at, into] = [&from, &to].map(|one| one.join(name).display().to_string());
            format!("('{at}', '{into}', {})", quoted(&why))
        };
        let at = |name: &str| from.join(name).display().to_string();
        let pipe = format!("`{}` is a named pipe", at("pipe"));
        assert!(why.contains(&said("pipe", pipe)), "{why}");
        assert!(why.starts_with("[(") && why.ends_with(")]"), "{why}");
        if !nix::unistd::geteuid().is_root() {
            let denied = format!("[Errno 13] Permission denied: '{}'", at("in/b"));
            assert!(why.contains(&said("in/b", denied)), "{why}");
        }
        let gone = root.path().join("gone");
        assert_eq!(
            copied(&gone, &root.path().join("x"), &[], Links::Kept).unwrap_err(),
            format!("[Errno 2] No such file or directory: '{}'", gone.display())
        );
        let file = root.path().join("file");
        fs::write(&file, "").unwrap();
        let Err(why) = Holding::beside(&file.join("x/y"), Duration::from_secs(1)) else {
            panic!("made in a file");
        };
        let at = file.join("x");
        assert_eq!(
            why,
            format!("[Errno 20] Not a directory: '{}'", at.display())
        );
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

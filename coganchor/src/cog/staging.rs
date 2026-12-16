//! Read-only copies of credential files, for lookups the cog answers without touching the
//! account's own files. Port of `hmz.coganchor.providers._staging`.
//! [Unit 15]
//!
//! A CLI asks about its credential hundreds of times a turn (pi reads its `auth.json` six to
//! eight hundred times), and the answer is the same every time. So the file is copied once into
//! a directory of this run's own, and the reads are answered there: in the stage the fence
//! names, in the fence's scratch where it names none, and in `staged` of this machine's
//! directory for a program walled in by nothing (`machine`). A call that could change a
//! credential is not: a refreshed token has to be durable the moment it is written, so writes
//! reach the account's own file and drop the copy, and the next read makes a new one.
//!
//! A copy is held against the file it was made from once a second ([`FRESH`]), for the writer
//! this run cannot see: another agent of the same account refreshing the same token.
//!
//! It is a cache of a secret: the directory is `0700`, the copies `0600`, under a name nobody
//! can guess, and removed when the run ends ([`Staging::close`]). A cog killed outright runs
//! no teardown, so the next run sweeps what such a run left ([`swept`]) before it makes a
//! directory of its own.
//!
//! The program answered may write where the copies are kept, so that directory is held open from
//! before it starts, the copies' directory is made in it with the first copy, and both are used
//! only through descriptors; a credential is copied only within the size a credential may have,
//! and read only as its links lead, once that is judged readable for the program ([`Resolved`]).

use std::collections::HashMap;
use std::fs::{self, FileTimes};
use std::io::{self, Read, Write};
use std::os::fd::OwnedFd;
use std::os::unix::fs::{DirBuilderExt, MetadataExt};
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

use nix::errno::Errno;
use nix::fcntl::{AtFlags, OFlag, openat};
use nix::sys::stat::{Mode, fstatat, mkdirat};
use nix::unistd::{UnlinkatFlags, unlinkat};

use crate::beneath::{May, Resolved, Root, Stat, entries, passing, remove_in};

/// What a run's own directory is called before its process id (`_CALLED`); `_MINE` reads it
/// back as `hmz.<pid>-`.
const CALLED: &str = "hmz.";

/// How large a credential can be before it is left where it is (`_MOST`): a token is hundreds
/// of bytes, and something of megabytes is a CLI's history rather than its account.
pub const MOST: u64 = 1 << 20;

/// How long a copy is trusted without looking at the file it was made from (`_FRESH`).
pub const FRESH: Duration = Duration::from_secs(1);

/// What is never copied (`_LOCK`): a lock file is a rendezvous between processes, and a copy
/// of one is a lock the other process cannot see.
const LOCK: &str = ".lock";

/// What the account's own file was when a decision was made about it: inode, size, and the
/// moment it last changed in nanoseconds. `None` is `_NOTHING`, a path that was not there (or
/// could not be looked at), which no real file equals.
type Was = Option<(u64, u64, i128)>;

/// One credential as this run last found it (`_Held`).
#[derive(Debug, Clone)]
struct Held {
    /// The copy, or `None` for a path answered with itself: a directory, a link, a lock,
    /// something too large, something that could not be copied, or nothing at all.
    at: Option<PathBuf>,
    was: Was,
    looked: Instant,
}

/// The copies one redirected run answers reads from, and the directory they are in.
#[derive(Debug)]
pub struct Staging {
    /// Where this run's directories go, held open since this was made: the stage a fence names,
    /// the scratch of a fence that names none, or `staged` of the machine directory for a program
    /// walled in by nothing ([`machine`]); the temporary directory only in tests
    /// ([`Staging::new`]). `None` where it could not be.
    root: Option<Root>,
    /// This run's directory, made with the first copy, and held open.
    at: Option<(PathBuf, OwnedFd)>,
    /// What is known about each credential, by the account's own path to it.
    held: HashMap<String, Held>,
    /// How many copies have been made, which names the next: a copy is never written over,
    /// so a process holding the old one open goes on reading the token it opened.
    made: u64,
    /// Whether copying is possible here at all (a temporary directory that is full is not).
    can: bool,
}

impl Default for Staging {
    fn default() -> Self {
        Self::new()
    }
}

impl Staging {
    /// A run that has copied nothing and made no directory, copying under the temporary
    /// directory.
    pub fn new() -> Self {
        Self::under(crate::transport::road::temporary())
    }

    /// The same, copying under `root`.
    pub fn under(root: impl Into<PathBuf>) -> Self {
        Self::within(Root::reach(&root.into()).ok())
    }

    /// The same, copying under `root`, held open already; under nothing where it is `None`.
    pub(crate) fn within(root: Option<Root>) -> Self {
        Staging {
            root,
            at: None,
            held: HashMap::new(),
            made: 0,
            can: true,
        }
    }

    /// The copy to answer a read of the credential at `path` (the account's own path) with,
    /// or `None` to answer it with `path` itself: where it is not one to copy, or where `may`
    /// does not let it be read for the program.
    pub fn reading(&mut self, path: &str, may: &May) -> Option<PathBuf> {
        self.reading_at(path, Instant::now(), may)
    }

    /// [`Staging::reading`] at the moment `now`.
    pub fn reading_at(&mut self, path: &str, now: Instant, may: &May) -> Option<PathBuf> {
        if let Some(held) = self.held.get(path)
            && now.saturating_duration_since(held.looked) < FRESH
        {
            return held.at.clone();
        }
        self.copy(path, now, may)
    }

    /// Drops the copy of a credential something is about to change: the write reaches the
    /// account's own file, and a copy kept afterwards would serve the token it replaced.
    pub fn wrote(&mut self, path: &str) {
        if let Some(Held { at: Some(at), .. }) = self.held.remove(path)
            && let (Some((_, dir)), Some(name)) = (&self.at, at.file_name())
        {
            let _ = unlinkat(dir, name, UnlinkatFlags::NoRemoveDir);
        }
    }

    /// Takes this run's directory and every copy in it away; copies nothing after.
    pub fn close(&mut self) {
        self.held.clear();
        self.can = false;
        if let (Some((at, _)), Some(root)) = (self.at.take(), &self.root)
            && let Some(name) = at.file_name()
        {
            let _ = remove_in(root.fd(), name);
        }
    }

    /// The directory in which staging would create or sweep copies.
    pub(super) fn root(&self) -> Option<&Path> {
        self.root.as_ref().map(Root::named)
    }

    /// This run's directory, if one has been made.
    pub fn directory(&self) -> Option<&Path> {
        self.at.as_ref().map(|(at, _)| at.as_path())
    }

    /// Makes the copy of one credential, or decides there is not one to make (`_copy`).
    fn copy(&mut self, path: &str, now: Instant, may: &May) -> Option<PathBuf> {
        // Where its links lead, its last name not followed: what is judged and read.
        let found = Resolved::of(path).and_then(|resolved| {
            let entry = resolved.entry()?;
            let status = entry.metadata()?;
            Ok((resolved, entry, status))
        });
        let (resolved, entry, status) = match found {
            Ok(found) => found,
            Err(_) => {
                // Nothing there, or nothing this process may look at: answered with the
                // account's own path, which fails there, and held so it is not asked again.
                self.wrote(path);
                self.held.insert(
                    path.to_owned(),
                    Held {
                        at: None,
                        was: None,
                        looked: now,
                    },
                );
                return None;
            }
        };
        let was = Some((
            status.ino(),
            status.size(),
            i128::from(status.mtime()) * 1_000_000_000 + i128::from(status.mtime_nsec()),
        ));
        if let Some(held) = self.held.get_mut(path)
            && held.was == was
        {
            held.looked = now;
            return held.at.clone();
        }
        self.wrote(path);
        // A directory is listed and written into, a link is asked about rather than read, and
        // a lock is other processes' business: each is answered with the real one. So is what
        // the program's fence does not let be read for it.
        let at = if !status.file_type().is_file()
            || status.size() > MOST
            || path.ends_with(LOCK)
            || !resolved.allowed(may, false, Some(&entry))
        {
            None
        } else {
            let name = resolved.name.to_string_lossy().into_owned();
            // A credential that could not be copied is one to read where it is. What is read
            // is the file judged, or nothing.
            resolved
                .reopened(&entry)
                .and_then(|file| {
                    // No more than a credential can be, whatever it has grown to since.
                    let mut blob = Vec::new();
                    file.take(MOST + 1).read_to_end(&mut blob)?;
                    if blob.len() as u64 > MOST {
                        return Err(io::ErrorKind::FileTooLarge.into());
                    }
                    Ok(blob)
                })
                .and_then(|blob| self.planted(&name, &blob, &status))
                .ok()
                .flatten()
        };
        self.held.insert(
            path.to_owned(),
            Held {
                at: at.clone(),
                was,
                looked: now,
            },
        );
        at
    }

    /// Writes one credential into this run's directory at `0600`, named as the account names
    /// it, with the times of the file it was copied from (`_planted`): a CLI that decides
    /// whether to read a credential again by when it changed would read a copy as a rotation.
    fn planted(
        &mut self,
        name: &str,
        blob: &[u8],
        status: &fs::Metadata,
    ) -> io::Result<Option<PathBuf>> {
        self.made += 1;
        let called = format!("{}.{name}", self.made);
        let Some((at, dir)) = self.place() else {
            return Ok(None);
        };
        let flags =
            OFlag::O_WRONLY | OFlag::O_CREAT | OFlag::O_EXCL | OFlag::O_NOFOLLOW | OFlag::O_CLOEXEC;
        let mut file = fs::File::from(openat(
            dir,
            called.as_str(),
            flags,
            Mode::from_bits_truncate(0o600),
        )?);
        let mut times = FileTimes::new();
        if let Ok(accessed) = status.accessed() {
            times = times.set_accessed(accessed);
        }
        if let Ok(modified) = status.modified() {
            times = times.set_modified(modified);
        }
        match file.write_all(blob).and_then(|()| file.set_times(times)) {
            Ok(()) => Ok(Some(at.join(called))),
            Err(why) => {
                // A half-written copy of a secret is nothing this run tracks: taken away now.
                let _ = unlinkat(dir, called.as_str(), UnlinkatFlags::NoRemoveDir);
                Err(why)
            }
        }
    }

    /// This run's directory, made the first time there is something to put in it (`_where`):
    /// `hmz.<pid>-<16 hex>-<8 hex>`, `0700`, made rather than opened, so a name somebody got
    /// in first with is refused and another is taken. Made in the root held open, and held
    /// open itself: used only through that from then on.
    fn place(&mut self) -> Option<&(PathBuf, OwnedFd)> {
        if self.at.is_some() || !self.can {
            return self.at.as_ref();
        }
        if let Some(root) = &self.root {
            swept(root);
            let pid = std::process::id();
            for _ in 0..100 {
                let name = format!(
                    "{CALLED}{pid}-{}-{}",
                    hex::encode(rand::random::<[u8; 8]>()),
                    hex::encode(rand::random::<[u8; 4]>()),
                );
                match mkdirat(root.fd(), name.as_str(), Mode::from_bits_truncate(0o700)) {
                    Err(Errno::EEXIST) => continue,
                    Err(_) => break,
                    Ok(()) => {
                        self.at = openat(root.fd(), name.as_str(), passing(), Mode::empty())
                            .ok()
                            .map(|dir| (root.named().join(name), dir));
                        break;
                    }
                }
            }
        }
        self.can = self.at.is_some();
        self.at.as_ref()
    }
}

/// What a run walled in by nothing keeps its copies under: `staged` of this machine's
/// directory, which no fence reaches, made `0700` where it is not there yet and reached through
/// no link; `None` where it cannot be, which copies nothing.
pub(crate) fn machine() -> Option<Root> {
    let at = crate::transport::road::machine().ok()?.join(STAGED);
    match fs::DirBuilder::new().mode(0o700).create(&at) {
        Err(why) if why.kind() != io::ErrorKind::AlreadyExists => return None,
        _ => {}
    }
    let held = crate::beneath::unlinked(&at, &|_, _| false).ok()?;
    Root::held(held, &at).ok()
}

/// What that directory is called in this machine's directory.
const STAGED: &str = "staged";

/// The process id a directory name under the temporary directory says made it (`_MINE`:
/// `hmz.(\d+)-`).
pub fn maker(name: &str) -> Option<&str> {
    let rest = name.strip_prefix(CALLED)?;
    let digits = rest.len() - rest.trim_start_matches(|c: char| c.is_ascii_digit()).len();
    (digits > 0 && rest[digits..].starts_with('-')).then(|| &rest[..digits])
}

/// Takes away what a run killed outright left under `root` (`swept`): a directory of this
/// user's whose name says it was made by a process that is gone. A pid that has come round to
/// somebody else is left alone, which leaks one directory rather than risk taking credentials
/// from a run reading them this moment.
pub fn swept(root: &Root) {
    let Ok(names) = entries(root.fd()) else {
        return;
    };
    // SAFETY: getuid cannot fail.
    let me = unsafe { libc::getuid() };
    for name in names.flatten() {
        let Some(pid) = name.to_str().and_then(maker) else {
            continue;
        };
        let Ok(status) = fstatat(root.fd(), name.as_os_str(), AtFlags::AT_SYMLINK_NOFOLLOW) else {
            continue;
        };
        if !Stat(status).is_dir() || status.st_uid != me {
            continue;
        }
        let Ok(pid) = pid.parse::<libc::pid_t>() else {
            continue;
        };
        // SAFETY: signal 0 only asks whether the process exists.
        if unsafe { libc::kill(pid, 0) } != 0
            && io::Error::last_os_error().raw_os_error() == Some(libc::ESRCH)
        {
            let _ = remove_in(root.fd(), &name);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::fence::Fence;
    use crate::fence::policy::identity;
    use nix::sys::stat::fstat;
    use std::os::fd::BorrowedFd;
    use std::os::unix::fs::{PermissionsExt, symlink};

    /// A judge that lets everything be read and written.
    fn any(_: &str, _: &[BorrowedFd<'_>], _: bool) -> bool {
        true
    }

    fn staged() -> (tempfile::TempDir, tempfile::TempDir, Staging) {
        let shm = tempfile::tempdir().unwrap();
        let home = tempfile::tempdir().unwrap();
        let staging = Staging::under(shm.path());
        (shm, home, staging)
    }

    fn file(home: &tempfile::TempDir, name: &str, blob: &str) -> String {
        let path = home.path().join(name);
        fs::write(&path, blob).unwrap();
        path.to_str().unwrap().to_owned()
    }

    #[test]
    fn a_read_is_answered_with_a_private_copy_of_the_same_bytes_and_times() {
        let (_shm, home, mut staging) = staged();
        let path = file(&home, "auth.json", "{\"token\": 1}");

        let copy = staging.reading(&path, &any).unwrap();

        assert_eq!(fs::read_to_string(&copy).unwrap(), "{\"token\": 1}");
        assert!(
            copy.file_name()
                .unwrap()
                .to_str()
                .unwrap()
                .ends_with(".auth.json")
        );
        let meta = fs::metadata(&copy).unwrap();
        assert_eq!(meta.permissions().mode() & 0o777, 0o600);
        assert_eq!(
            meta.modified().unwrap(),
            fs::metadata(&path).unwrap().modified().unwrap()
        );
        let dir = staging.directory().unwrap();
        assert_eq!(
            fs::metadata(dir).unwrap().permissions().mode() & 0o777,
            0o700
        );
        let name = dir.file_name().unwrap().to_str().unwrap();
        assert_eq!(maker(name), Some(std::process::id().to_string().as_str()));
    }

    #[test]
    fn a_second_read_is_the_same_copy() {
        let (_shm, home, mut staging) = staged();
        let path = file(&home, "auth.json", "a");
        let now = Instant::now();

        let first = staging.reading_at(&path, now, &any).unwrap();
        // Past the freshness window but unchanged: the copy is kept.
        let again = staging.reading_at(&path, now + FRESH * 2, &any).unwrap();

        assert_eq!(first, again);
    }

    #[test]
    fn a_change_seen_after_the_window_makes_a_new_copy_and_drops_the_old() {
        let (_shm, home, mut staging) = staged();
        let path = file(&home, "auth.json", "old");
        let now = Instant::now();
        let first = staging.reading_at(&path, now, &any).unwrap();

        fs::write(&path, "newer").unwrap();
        // Within the window the copy is trusted without looking.
        assert_eq!(staging.reading_at(&path, now, &any).unwrap(), first);
        let second = staging.reading_at(&path, now + FRESH, &any).unwrap();

        assert_ne!(first, second);
        assert!(!first.exists());
        assert_eq!(fs::read_to_string(second).unwrap(), "newer");
    }

    #[test]
    fn a_write_drops_the_copy_and_the_next_read_makes_another() {
        let (_shm, home, mut staging) = staged();
        let path = file(&home, "auth.json", "a");
        let first = staging.reading(&path, &any).unwrap();

        staging.wrote(&path);

        assert!(!first.exists());
        let second = staging.reading(&path, &any).unwrap();
        assert_ne!(first, second);
    }

    #[test]
    fn what_is_not_a_small_regular_file_is_answered_with_itself() {
        let (_shm, home, mut staging) = staged();
        let lock = file(&home, "auth.json.lock", "");
        let big = file(&home, "history", &"x".repeat(MOST as usize + 1));
        let dir = home.path().join("creds");
        fs::create_dir(&dir).unwrap();
        let link = home.path().join("link");
        std::os::unix::fs::symlink(&big, &link).unwrap();
        let missing = home.path().join("missing");

        for path in [
            &lock,
            &big,
            dir.to_str().unwrap(),
            link.to_str().unwrap(),
            missing.to_str().unwrap(),
        ] {
            assert_eq!(staging.reading(path, &any), None, "{path}");
        }
        // Nothing was copied, so no directory was made.
        assert_eq!(staging.directory(), None);
    }

    #[test]
    fn a_missing_file_that_appears_is_copied_once_the_window_passes() {
        let (_shm, home, mut staging) = staged();
        let path = home.path().join("auth.json").to_str().unwrap().to_owned();
        let now = Instant::now();
        assert_eq!(staging.reading_at(&path, now, &any), None);

        fs::write(&path, "a").unwrap();

        assert_eq!(staging.reading_at(&path, now, &any), None);
        assert!(staging.reading_at(&path, now + FRESH, &any).is_some());
    }

    #[test]
    fn closing_takes_every_copy_away_and_copies_nothing_after() {
        let (_shm, home, mut staging) = staged();
        let path = file(&home, "auth.json", "a");
        staging.reading(&path, &any).unwrap();
        let dir = staging.directory().unwrap().to_owned();

        staging.close();

        assert!(!dir.exists());
        assert_eq!(staging.reading(&path, &any), None);
    }

    #[test]
    fn a_directory_left_by_a_dead_run_is_swept_and_a_live_ones_is_not() {
        let shm = tempfile::tempdir().unwrap();
        let dead = shm.path().join(format!("hmz.{}-abc-x", i32::MAX - 1));
        let live = shm.path().join(format!("hmz.{}-abc-x", std::process::id()));
        let other = shm.path().join("hmz.x-abc");
        let huge = shm.path().join("hmz.99999999999999999999-abc");
        for dir in [&dead, &live, &other, &huge] {
            fs::create_dir(dir).unwrap();
        }

        swept(&Root::reach(shm.path()).unwrap());

        assert!(!dead.exists());
        assert!(live.exists() && other.exists() && huge.exists());
    }

    #[test]
    fn the_maker_is_read_off_the_name() {
        assert_eq!(maker("hmz.123-abc"), Some("123"));
        assert_eq!(maker("hmz.123"), None);
        assert_eq!(maker("hmz.-1-"), None);
        assert_eq!(maker("xhmz.1-"), None);
    }

    /// A link the program planted in its account's directory leads the copy nowhere its fence
    /// does not let it read: nothing is staged from there. One of the user's own, leading
    /// into what the fence grants, is followed.
    #[test]
    fn a_read_is_judged_where_the_links_on_the_way_lead() {
        let (_shm, home, mut staging) = staged();
        let root = fs::canonicalize(home.path()).unwrap();
        let (account, store) = (root.join("real/account"), root.join("store"));
        fs::create_dir_all(&account).unwrap();
        fs::create_dir_all(&store).unwrap();
        fs::write(account.join("auth.json"), "own").unwrap();
        fs::write(store.join("auth.json"), "stored").unwrap();
        symlink(&store, account.join("planted")).unwrap();
        symlink(root.join("real"), root.join("home")).unwrap();
        let fence = Fence {
            write: vec![account.to_str().unwrap().into()],
            ..Fence::default()
        };
        let may = |at: &str, _: &[BorrowedFd<'_>], write: bool| fence.allows(at, write);
        let at = |path: &str| root.join(path).to_str().unwrap().to_owned();

        assert_eq!(
            staging.reading(&at("real/account/planted/auth.json"), &may),
            None
        );
        assert_eq!(staging.directory(), None);
        let copy = staging
            .reading(&at("home/account/auth.json"), &may)
            .unwrap();
        assert_eq!(fs::read_to_string(copy).unwrap(), "own");
    }

    /// What was judged is what is read: a link swapped in once the judgement is made is not
    /// followed.
    #[test]
    fn a_link_swapped_in_after_the_judgement_is_not_read_through() {
        let (_shm, home, mut staging) = staged();
        let root = fs::canonicalize(home.path()).unwrap();
        fs::create_dir_all(root.join("account")).unwrap();
        fs::create_dir_all(root.join("store")).unwrap();
        fs::write(root.join("account/auth.json"), "own").unwrap();
        fs::write(root.join("store/auth.json"), "stored").unwrap();
        let may = |_: &str, _: &[BorrowedFd<'_>], _: bool| {
            fs::rename(root.join("account"), root.join("moved")).unwrap();
            symlink(root.join("store"), root.join("account")).unwrap();
            true
        };

        let copy = staging
            .reading(root.join("account/auth.json").to_str().unwrap(), &may)
            .unwrap();

        assert_eq!(fs::read_to_string(copy).unwrap(), "own");
    }

    /// What was judged is what is read: another file put at its name once the judgement is
    /// made is not read.
    #[test]
    fn a_file_swapped_in_after_the_judgement_is_not_read() {
        let (_shm, home, mut staging) = staged();
        let path = file(&home, "auth.json", "own");
        let store = file(&home, "secrets.json", "stored");
        let may = |_: &str, _: &[BorrowedFd<'_>], _: bool| {
            fs::remove_file(&path).unwrap();
            fs::hard_link(&store, &path).unwrap();
            true
        };

        assert_eq!(staging.reading(&path, &may), None);
        assert_eq!(staging.directory(), None);
    }

    /// A file the fence grants that is a store under another name (a hard link) is judged by
    /// what it is: nothing is staged from it.
    #[test]
    fn a_hard_link_to_a_store_is_judged_by_its_device_and_inode() {
        let (_shm, home, mut staging) = staged();
        let store = home.path().join("secrets.json");
        fs::write(&store, "secret").unwrap();
        let path = home.path().join("auth.json");
        fs::hard_link(&store, &path).unwrap();
        let seen = fs::metadata(&store).unwrap();
        let stored = (seen.dev(), seen.ino());
        let may = |_: &str, held: &[BorrowedFd<'_>], _: bool| {
            !held
                .iter()
                .any(|fd| identity(&fstat(fd).unwrap()) == stored)
        };

        assert_eq!(staging.reading(path.to_str().unwrap(), &may), None);
        assert_eq!(staging.directory(), None);
    }

    /// A link into procfs stages nothing: what is there is the reading process's own.
    #[test]
    fn a_link_into_procfs_stages_nothing() {
        let (_shm, home, mut staging) = staged();
        symlink("/proc/self", home.path().join("x")).unwrap();
        let open = Fence {
            write: vec!["/".into()],
            ..Fence::default()
        };
        let outside = crate::fence::Outside::of(&open).unwrap();
        let may = |at: &str, held: &[BorrowedFd<'_>], write: bool| outside.allows(at, held, write);

        let comm = home.path().join("x/comm");
        assert_eq!(staging.reading(comm.to_str().unwrap(), &may), None);
        assert_eq!(staging.directory(), None);
    }

    /// The program may write where the copies are kept: once it has put a link where their
    /// directory was, copies are still made and dropped only in that directory itself.
    #[test]
    fn the_copies_directory_is_used_only_through_its_descriptor() {
        let (shm, home, mut staging) = staged();
        let path = file(&home, "auth.json", "a");
        let first = staging.reading(&path, &any).unwrap();
        let dir = staging.directory().unwrap().to_owned();
        let elsewhere = tempfile::tempdir().unwrap();
        let outside = elsewhere.path().join(first.file_name().unwrap());
        fs::write(&outside, "untouched").unwrap();
        let ino = fs::metadata(&outside).unwrap().ino();
        let moved = shm.path().join("moved");
        fs::rename(&dir, &moved).unwrap();
        symlink(elsewhere.path(), &dir).unwrap();

        staging.wrote(&path);
        fs::write(&path, "b").unwrap();
        let second = staging.reading(&path, &any).unwrap();

        assert_eq!(fs::read_to_string(&outside).unwrap(), "untouched");
        assert_eq!(fs::metadata(&outside).unwrap().ino(), ino);
        assert_eq!(fs::read_dir(elsewhere.path()).unwrap().count(), 1);
        assert!(!moved.join(first.file_name().unwrap()).exists());
        let landed = moved.join(second.file_name().unwrap());
        assert_eq!(fs::read_to_string(landed).unwrap(), "b");
    }
}

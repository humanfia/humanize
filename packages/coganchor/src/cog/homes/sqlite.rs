//! A database that a program may have made, opened by the cog, which is outside its fence: the
//! file that was judged and no other, and nothing that is said in it run ([`on`]).
//!
//! SQLite takes a path, and opens what is there by then; beside it, whatever has the names of its
//! journals -- a pipe, which would never open, or a link --; and, where a journal says so, a file
//! of any name, which it then removes. So what it opens and removes goes through here: only the
//! database that was judged and its own journals, by the directory held open since.

use std::cell::RefCell;
use std::ffi::{CStr, CString, OsStr, c_char, c_int};
use std::os::fd::{AsRawFd as _, RawFd};
use std::os::unix::ffi::OsStrExt as _;
use std::sync::OnceLock;
use std::time::{Duration, Instant};

use nix::errno::Errno;
use rusqlite::config::DbConfig;
use rusqlite::hooks::{AuthAction, AuthContext, Authorization};
use rusqlite::limits::Limit;
use rusqlite::{Connection, OpenFlags, ffi};

use super::reach::Place;
use crate::beneath::Stat;
use crate::fence::policy::identity;

/// How much memory SQLite takes for every database here together.
const MEMORY: i64 = 256 << 20;

/// How long a row, a text or a statement may be in what a program held to a fence may have made.
const LONGEST: i32 = 64 << 20;

/// How many steps a statement takes between two looks at the time.
const STEPS: c_int = 1000;

/// The one database this thread may open.
struct Only {
    /// Its path, as SQLite is given it.
    at: Vec<u8>,
    /// The directory it is in, which outlives this, and its name there.
    dir: RawFd,
    name: Vec<u8>,
    /// The file it was when it was judged.
    file: (u64, u64),
}

thread_local! {
    static ONLY: RefCell<Option<Only>> = const { RefCell::new(None) };
}

/// Lets go of [`ONLY`].
struct Letting;

impl Drop for Letting {
    fn drop(&mut self) {
        ONLY.with(|only| only.replace(None));
    }
}

type Opening = unsafe extern "C" fn(*const c_char, c_int, c_int) -> c_int;
type Unlinking = unsafe extern "C" fn(*const c_char) -> c_int;

/// What SQLite opened and removed files with.
static BEFORE: OnceLock<Option<(Opening, Unlinking)>> = OnceLock::new();

impl Only {
    /// The name in its directory of the file at `path` where this database has it, and whether
    /// that is the database itself.
    fn named(&self, path: &[u8]) -> Option<(CString, bool)> {
        let rest = path.strip_prefix(self.at.as_slice())?;
        if !matches!(rest, b"" | b"-journal" | b"-wal" | b"-shm") {
            return None;
        }
        let name = CString::new([self.name.as_slice(), rest].concat()).ok()?;
        Some((name, rest.is_empty()))
    }

    fn open(&self, path: &[u8], flags: c_int, mode: c_int) -> nix::Result<RawFd> {
        let parent = self.at.iter().rposition(|one| *one == b'/');
        let parent = parent.map_or(&b""[..], |end| &self.at[..end.max(1)]);
        let (name, itself) = match self.named(path) {
            Some(named) => named,
            // Written to disk with what was made in it.
            None if path == parent && flags & (libc::O_CREAT | libc::O_RDWR) == 0 => {
                let flags = libc::O_RDONLY | libc::O_DIRECTORY | libc::O_CLOEXEC;
                // SAFETY: opening a name in a directory that is held open.
                return Errno::result(unsafe { libc::openat(self.dir, c".".as_ptr(), flags) });
            }
            None => return Err(Errno::EACCES),
        };
        let flags = flags | libc::O_NOFOLLOW | libc::O_NONBLOCK | libc::O_CLOEXEC;
        // SAFETY: as above; the mode is one SQLite gives a file it makes.
        let fd = Errno::result(unsafe { libc::openat(self.dir, name.as_ptr(), flags, mode) })?;
        // SAFETY: a `stat` of zeros is one, which `fstat` fills in for the descriptor just opened.
        let mut seen = unsafe { std::mem::zeroed() };
        // SAFETY: as above.
        let found = Errno::result(unsafe { libc::fstat(fd, &raw mut seen) });
        let is = found.is_ok()
            && Stat(seen).is_file()
            && if itself {
                identity(&seen) == self.file
            } else {
                // One with another name is another's too.
                seen.st_nlink <= 1
            };
        if !is {
            // SAFETY: closing the descriptor just opened, which nobody else has.
            unsafe { libc::close(fd) };
            return Err(Errno::ELOOP);
        }
        Ok(fd)
    }
}

/// `open`, for SQLite.
unsafe extern "C" fn open(path: *const c_char, flags: c_int, mode: c_int) -> c_int {
    ONLY.with(|only| match (&*only.borrow(), BEFORE.get()) {
        (Some(only), _) => {
            // SAFETY: SQLite gives a path ending in NUL.
            let path = unsafe { CStr::from_ptr(path) };
            only.open(path.to_bytes(), flags, mode)
                .unwrap_or_else(|why| {
                    why.set();
                    -1
                })
        }
        // SAFETY: what SQLite would have called, with what it gave.
        (None, Some(Some((open, _)))) => unsafe { open(path, flags, mode) },
        // For another thread, before what SQLite had is written down.
        // SAFETY: as above.
        (None, _) => unsafe { libc::open(path, flags | libc::O_CLOEXEC, mode) },
    })
}

/// `unlink`, for SQLite.
unsafe extern "C" fn unlink(path: *const c_char) -> c_int {
    ONLY.with(|only| match (&*only.borrow(), BEFORE.get()) {
        (Some(only), _) => {
            // SAFETY: SQLite gives a path ending in NUL.
            let path = unsafe { CStr::from_ptr(path) };
            match only.named(path.to_bytes()) {
                // SAFETY: removing a name in a directory that is held open.
                Some((name, false)) => unsafe { libc::unlinkat(only.dir, name.as_ptr(), 0) },
                _ => {
                    Errno::EACCES.set();
                    -1
                }
            }
        }
        // SAFETY: what SQLite would have called, with what it gave.
        (None, Some(Some((_, unlink)))) => unsafe { unlink(path) },
        // SAFETY: as above.
        (None, _) => unsafe { libc::unlink(path) },
    })
}

/// Has SQLite open and remove files by [`open`] and [`unlink`], and take no more than [`MEMORY`]:
/// whether it does.
fn installed() -> bool {
    BEFORE
        .get_or_init(|| {
            // SAFETY: SQLite's own way to replace a system call it makes, by its name and for one
            // of the same signature; what it had is one as well.
            unsafe {
                let vfs = ffi::sqlite3_vfs_find(std::ptr::null());
                let had = vfs.as_ref()?;
                let (get, set) = (had.xGetSystemCall?, had.xSetSystemCall?);
                let before = (
                    std::mem::transmute::<ffi::sqlite3_syscall_ptr, Option<Opening>>(get(
                        vfs,
                        c"open".as_ptr(),
                    ))?,
                    std::mem::transmute::<ffi::sqlite3_syscall_ptr, Option<Unlinking>>(get(
                        vfs,
                        c"unlink".as_ptr(),
                    ))?,
                );
                let open = std::mem::transmute::<Opening, ffi::sqlite3_syscall_ptr>(open);
                let unlink = std::mem::transmute::<Unlinking, ffi::sqlite3_syscall_ptr>(unlink);
                let set = set(vfs, c"open".as_ptr(), open) == ffi::SQLITE_OK
                    && set(vfs, c"unlink".as_ptr(), unlink) == ffi::SQLITE_OK;
                ffi::sqlite3_hard_heap_limit64(MEMORY);
                set.then_some(before)
            }
        })
        .is_some()
}

/// What failed otherwise than as SQLite says it.
pub(super) fn failed(why: &str) -> rusqlite::Error {
    rusqlite::Error::SqliteFailure(ffi::Error::new(ffi::SQLITE_ERROR), Some(why.to_owned()))
}

/// Calls `each` with a connection to the database at `place`, which was `file` there as it was
/// judged, until `until` at the latest, letting it read, and write `column` of `table` alone. Where
/// `judged`, a program held to a fence may have made what is in it, and nothing its schema says is
/// run.
pub(super) fn on<T>(
    place: &Place,
    file: (u64, u64),
    (table, column): (&str, &str),
    judged: bool,
    until: Instant,
    each: impl FnOnce(&Connection) -> rusqlite::Result<T>,
) -> rusqlite::Result<T> {
    if !installed() {
        return Err(failed("SQLite cannot be kept to one file here"));
    }
    ONLY.with(|only| {
        only.replace(Some(Only {
            at: place.at.as_os_str().as_bytes().to_vec(),
            dir: place.dir.as_raw_fd(),
            name: OsStr::as_bytes(&place.name).to_vec(),
            file,
        }))
    });
    // Let go of after the connection, which removes its journal as it is closed.
    let _letting = Letting;
    let flags = OpenFlags::SQLITE_OPEN_READ_WRITE
        | OpenFlags::SQLITE_OPEN_NOFOLLOW
        | OpenFlags::SQLITE_OPEN_NO_MUTEX;
    let mut connection = Connection::open_with_flags(&place.at, flags)?;
    let left = until.saturating_duration_since(Instant::now());
    connection.busy_timeout(left.max(Duration::from_millis(1)))?;
    connection.progress_handler(STEPS, Some(move || Instant::now() >= until))?;
    connection.set_limit(Limit::SQLITE_LIMIT_ATTACHED, 0)?;
    connection.set_limit(Limit::SQLITE_LIMIT_WORKER_THREADS, 0)?;
    if judged {
        for limit in [Limit::SQLITE_LIMIT_LENGTH, Limit::SQLITE_LIMIT_SQL_LENGTH] {
            connection.set_limit(limit, LONGEST)?;
        }
        for (which, on) in [
            (DbConfig::SQLITE_DBCONFIG_TRUSTED_SCHEMA, false),
            (DbConfig::SQLITE_DBCONFIG_DEFENSIVE, true),
            (DbConfig::SQLITE_DBCONFIG_ENABLE_TRIGGER, false),
            (DbConfig::SQLITE_DBCONFIG_ENABLE_VIEW, false),
            (DbConfig::SQLITE_DBCONFIG_ENABLE_FKEY, false),
        ] {
            connection.set_db_config(which, on)?;
        }
        connection.pragma_update(None, "ignore_check_constraints", true)?;
        let (table, column) = (table.to_owned(), column.to_owned());
        connection.authorizer(Some(move |asked: AuthContext<'_>| {
            allowed(&asked.action, &table, &column)
        }))?;
    }
    each(&connection)
}

/// Whether a statement of [`super::respeller`] does `action`.
fn allowed(action: &AuthAction<'_>, table: &str, column: &str) -> Authorization {
    let allowed = match action {
        AuthAction::Select | AuthAction::Read { .. } | AuthAction::Transaction { .. } => true,
        AuthAction::Update {
            table_name,
            column_name,
        } => table_name.eq_ignore_ascii_case(table) && column_name.eq_ignore_ascii_case(column),
        AuthAction::Pragma { pragma_name, .. } => matches!(
            *pragma_name,
            "table_list" | "table_xinfo" | "index_list" | "index_xinfo"
        ),
        AuthAction::Function { function_name } => {
            matches!(
                *function_name,
                "substr" | "octet_length" | "typeof" | "like"
            )
        }
        _ => false,
    };
    if allowed {
        Authorization::Allow
    } else {
        Authorization::Deny
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The rows of the database at `at`, opened as the file it was `before` whatever happened to
    /// it, or not at all.
    fn rows(at: &std::path::Path, meanwhile: impl FnOnce()) -> Option<i64> {
        let place = Place::of(at).unwrap();
        let seen = place.seen().unwrap().unwrap();
        meanwhile();
        let until = Instant::now() + Duration::from_secs(10);
        on(
            &place,
            identity(&seen.0),
            ("t", "path"),
            true,
            until,
            |database| database.query_row("select octet_length(path) from t", [], |row| row.get(0)),
        )
        .ok()
    }

    fn made(at: &std::path::Path, path: &str) {
        let database = Connection::open(at).unwrap();
        database.execute("create table t (path)", []).unwrap();
        database
            .execute("insert into t values (?)", [path])
            .unwrap();
    }

    /// A database put in the place of the one that was judged is not opened, whether by its own
    /// name or by that of the directory it is in.
    #[test]
    fn only_the_database_that_was_judged_is_opened() {
        let dir = tempfile::tempdir().unwrap();
        let root = super::super::realpath(dir.path());
        for name in ["ours", "theirs"] {
            std::fs::create_dir(root.join(name)).unwrap();
            made(&root.join(name).join("a.db"), name);
        }
        let (ours, theirs) = (root.join("ours"), root.join("theirs"));
        let at = ours.join("a.db");
        assert_eq!(rows(&at, || {}), Some(4));
        let moved = root.join("moved");
        let led = rows(&at, || {
            std::fs::rename(&ours, &moved).unwrap();
            std::os::unix::fs::symlink(&theirs, &ours).unwrap();
        });
        assert_ne!(led, Some(6));
        std::fs::remove_file(&ours).unwrap();
        std::fs::rename(&moved, &ours).unwrap();
        let replaced = rows(&at, || {
            std::fs::rename(theirs.join("a.db"), &at).unwrap();
        });
        assert_eq!(replaced, None);
        // And any other database is opened as ever.
        made(&root.join("other.db"), "other");
    }

    /// What is run is what the cog says and nothing that a schema or a statement may ask for.
    #[test]
    fn nothing_but_the_column_is_written() {
        let dir = tempfile::tempdir().unwrap();
        let at = super::super::realpath(dir.path()).join("a.db");
        made(&at, "one");
        let place = Place::of(&at).unwrap();
        let seen = place.seen().unwrap().unwrap();
        let until = Instant::now() + Duration::from_secs(1);
        on(
            &place,
            identity(&seen.0),
            ("t", "path"),
            true,
            until,
            |database| {
                assert_eq!(database.execute("update t set path = 'two'", [])?, 1);
                for refused in [
                    "delete from t",
                    "insert into t values (1)",
                    "create table u (n)",
                    "attach ':memory:' as other",
                    "select randomblob(1000)",
                    "with recursive r(n) as (select 1 union all select n + 1 from r) \
                 select count(*) from r",
                ] {
                    let said = database.prepare(refused).and_then(|mut one| {
                        one.query([])?.next()?;
                        Ok(())
                    });
                    assert!(said.is_err(), "{refused}");
                }
                Ok(())
            },
        )
        .unwrap();
        assert!(Instant::now() < until + Duration::from_secs(2));
    }
}

//! The process that says the paths of one database again: `coganchor internal records`, which the
//! cog starts for each ([`respelled`]) and which ends with it ([`main`]).
//!
//! SQLite maps a file beside a database that another program may cut short meanwhile, and whoever
//! reads there is then killed. So it is read in a process of its own, which whatever becomes of it
//! takes neither the cog nor any other turn along. That process is told the database and what of
//! it to read, over its standard input, and starts in the directory the cog holds open; it has no
//! environment. Where a path leads is the cog's to say, by what the program may reach: each batch
//! of paths is asked of it.

use std::io::{self, Read as _, Write as _};
use std::net::Shutdown;
use std::os::fd::{AsFd as _, AsRawFd as _, OwnedFd};
use std::os::unix::net::UnixStream;
use std::os::unix::process::{CommandExt as _, ExitStatusExt as _};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

use nix::errno::Errno;
use nix::fcntl::{OFlag, open};
use nix::sys::stat::Mode;
use rusqlite::{Connection, ErrorCode, params};
use serde_json::{Value, json};

use super::reach::Place;
use super::sqlite;
use crate::proto::json::{from_os, to_os};

/// How many rows are held at once, and about how long their paths may be together.
const BATCH: usize = 256;
const LONG: usize = 1 << 20;

/// How long a path may be that is followed.
const LONGEST: i64 = 1 << 15;

/// The longest message either says: a batch, every character of it escaped.
const MESSAGE: usize = 8 << 20;

/// How long after its time the process is waited for: it is to stop by itself.
const GRACE: Duration = Duration::from_millis(500);

/// What of a database is said again.
pub(super) struct Asked<'a> {
    pub(super) table: &'a str,
    pub(super) column: &'a str,
    /// The directory whose paths are, or `None` for those of any home.
    pub(super) under: Option<&'a str>,
    /// Whether a program held to a fence may have made what is in it.
    pub(super) judged: bool,
}

/// Has each path that `asked` names in the database at `place`, which was `file` there as it was
/// judged, said as `followed` says it, by a process running `program`, until `until` at the latest:
/// how many rows were too big to be.
pub(super) fn respelled(
    program: &Path,
    place: &Place,
    file: (u64, u64),
    asked: &Asked<'_>,
    until: Instant,
    followed: &dyn Fn(&str) -> Option<String>,
) -> io::Result<u64> {
    let (ours, theirs) = UnixStream::pair()?;
    let mut command = Command::new(program);
    command
        .args(["internal", "records"])
        .env_clear()
        // What is typed at a terminal is not for it.
        .process_group(0)
        .stdin(OwnedFd::from(theirs))
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    let dir = place.dir.as_raw_fd();
    // SAFETY: one system call between fork and exec, on a descriptor that outlives both.
    unsafe {
        command.pre_exec(move || Ok(Errno::result(libc::fchdir(dir)).map(drop)?));
    }
    let child = command.spawn()?;
    // With it goes this process's own end of what it hears by.
    drop(command);
    let mut started = Started(Some(child));
    let mut talk = Talk {
        with: ours,
        until: until + GRACE,
    };
    let said = talked(&mut talk, place, file, asked, until, followed);
    let _ = talk.with.shutdown(Shutdown::Both);
    let ended = started.ended(talk.until);
    match (said, ended) {
        (Err(why), Some(status)) if why.kind() == io::ErrorKind::UnexpectedEof => {
            let how = match (status.signal(), status.code()) {
                (Some(signal), _) => format!("was killed by signal {signal}"),
                (_, code) => format!("ended with status {}", code.unwrap_or(-1)),
            };
            Err(io::Error::other(format!("what read it {how}")))
        }
        (said, _) => said,
    }
}

fn talked(
    talk: &mut Talk,
    place: &Place,
    file: (u64, u64),
    asked: &Asked<'_>,
    until: Instant,
    followed: &dyn Fn(&str) -> Option<String>,
) -> io::Result<u64> {
    let left = until.saturating_duration_since(Instant::now());
    talk.say(&json!({
        "at": from_os(place.at.as_os_str()),
        "file": [file.0, file.1],
        "table": asked.table,
        "column": asked.column,
        "under": asked.under,
        "judged": asked.judged,
        "milliseconds": left.as_millis() as u64,
    }))?;
    loop {
        let said = talk.hear()?;
        if let Some(why) = said["failed"].as_str() {
            return Err(io::Error::other(why.to_owned()));
        }
        if let Some(left) = said["done"].as_u64() {
            return Ok(left);
        }
        let paths = said["paths"].as_array().ok_or_else(unheard)?;
        let mut all = Vec::with_capacity(paths.len());
        for path in paths {
            if Instant::now() >= until {
                return Err(late());
            }
            all.push(path.as_str().and_then(followed));
        }
        talk.say(&json!(all))?;
    }
}

/// The process, which goes with this.
struct Started(Option<Child>);

impl Started {
    /// How it ended, by itself or, once it is `until`, killed: `None` where not even that ends it
    /// soon.
    fn ended(&mut self, until: Instant) -> Option<std::process::ExitStatus> {
        let mut child = self.0.take()?;
        let mut killed = false;
        let mut until = until;
        loop {
            match child.try_wait() {
                Ok(None) => {}
                Ok(ended) => return ended,
                Err(_) => return None,
            }
            if Instant::now() >= until {
                if killed {
                    // In a system call that nothing ends: it is waited for once that is over.
                    std::thread::spawn(move || child.wait());
                    return None;
                }
                let _ = child.kill();
                (killed, until) = (true, Instant::now() + GRACE);
            }
            std::thread::sleep(Duration::from_millis(1));
        }
    }
}

impl Drop for Started {
    fn drop(&mut self) {
        self.ended(Instant::now());
    }
}

/// Messages, each its length and then JSON, to and from the other, until `until`.
struct Talk {
    with: UnixStream,
    until: Instant,
}

impl Talk {
    fn left(&self) -> io::Result<Option<Duration>> {
        let left = self.until.saturating_duration_since(Instant::now());
        if left.is_zero() {
            return Err(late());
        }
        Ok(Some(left.max(Duration::from_millis(1))))
    }

    fn say(&mut self, what: &Value) -> io::Result<()> {
        let body = what.to_string();
        let mut bytes = (body.len() as u32).to_le_bytes().to_vec();
        bytes.extend(body.as_bytes());
        let mut rest = &bytes[..];
        while !rest.is_empty() {
            self.with.set_write_timeout(self.left()?)?;
            match self.with.write(rest) {
                Ok(wrote) => rest = &rest[wrote..],
                Err(why) if again(&why) => {}
                // It is gone, which hearing it says better.
                Err(why) if why.kind() == io::ErrorKind::BrokenPipe => {
                    return Err(io::ErrorKind::UnexpectedEof.into());
                }
                Err(why) => return Err(why),
            }
        }
        Ok(())
    }

    fn hear(&mut self) -> io::Result<Value> {
        let mut long = [0; 4];
        self.filled(&mut long)?;
        let long = u32::from_le_bytes(long) as usize;
        if long > MESSAGE {
            return Err(unheard());
        }
        let mut body = vec![0; long];
        self.filled(&mut body)?;
        serde_json::from_slice(&body).map_err(|_| unheard())
    }

    fn filled(&mut self, into: &mut [u8]) -> io::Result<()> {
        let mut at = 0;
        while at < into.len() {
            self.with.set_read_timeout(self.left()?)?;
            match self.with.read(&mut into[at..]) {
                Ok(0) => return Err(io::ErrorKind::UnexpectedEof.into()),
                Ok(read) => at += read,
                Err(why) if again(&why) => {}
                Err(why) if why.kind() == io::ErrorKind::ConnectionReset => {
                    return Err(io::ErrorKind::UnexpectedEof.into());
                }
                Err(why) => return Err(why),
            }
        }
        Ok(())
    }
}

/// Whether nothing was moved yet: the time is looked at before the next try.
fn again(why: &io::Error) -> bool {
    matches!(
        why.kind(),
        io::ErrorKind::Interrupted | io::ErrorKind::WouldBlock | io::ErrorKind::TimedOut
    )
}

fn late() -> io::Error {
    io::Error::new(io::ErrorKind::TimedOut, "it takes too long")
}

fn unheard() -> io::Error {
    io::Error::new(
        io::ErrorKind::InvalidData,
        "what read it said nothing known",
    )
}

/// `coganchor internal records`: says the paths of the database it is told of again.
pub fn main() -> i32 {
    let heard = || -> io::Result<Talk> {
        let with = UnixStream::from(io::stdin().as_fd().try_clone_to_owned()?);
        // Until it is told how long.
        let until = Instant::now() + Duration::from_secs(10);
        Ok(Talk { with, until })
    };
    let Ok(mut talk) = heard() else { return 1 };
    let said = match read(&mut talk) {
        Ok(left) => json!({"done": left}),
        Err(why) => json!({"failed": why.to_string().chars().take(1000).collect::<String>()}),
    };
    talk.until = Instant::now() + GRACE;
    i32::from(talk.say(&said).is_err())
}

fn read(talk: &mut Talk) -> rusqlite::Result<u64> {
    let of = |why: io::Error| sqlite::failed(&why.to_string());
    let asked = talk.hear().map_err(of)?;
    let word = |key: &str| asked[key].as_str().ok_or_else(|| of(unheard()));
    let number = |value: &Value| value.as_u64().ok_or_else(|| of(unheard()));
    let until = Instant::now() + Duration::from_millis(number(&asked["milliseconds"])?);
    talk.until = until + GRACE;
    let at = PathBuf::from(to_os(word("at")?));
    let flags = OFlag::O_RDONLY | OFlag::O_DIRECTORY | OFlag::O_CLOEXEC;
    let place = Place {
        dir: open(".", flags, Mode::empty()).map_err(|why| of(why.into()))?,
        name: at.file_name().ok_or_else(|| of(unheard()))?.to_owned(),
        at,
    };
    let file = (number(&asked["file"][0])?, number(&asked["file"][1])?);
    let (table, column) = (word("table")?, word("column")?);
    let (judged, under) = (asked["judged"] != false, asked["under"].as_str());
    let mut left = 0;
    sqlite::on(&place, file, (table, column), judged, until, |database| {
        real(database, table, column, judged)?;
        let mut from = Some(i64::MIN);
        while let Some(at) = from {
            let (rows, next) = rows(database, table, column, under, at)?;
            from = next;
            if rows.is_empty() {
                continue;
            }
            let paths: Vec<&str> = rows.iter().map(|(_, path)| path.as_str()).collect();
            talk.say(&json!({"paths": paths})).map_err(of)?;
            let Value::Array(all) = talk.hear().map_err(of)? else {
                return Err(of(unheard()));
            };
            let changes = rows
                .into_iter()
                .zip(all)
                .filter_map(|((row, path), one)| Some((one.as_str()?.to_owned(), row, path)))
                .filter(|(one, _, path)| one != path);
            left += changed(database, table, column, &changes.collect::<Vec<_>>())?;
        }
        Ok(())
    })?;
    Ok(left)
}

/// Rows, each with its path.
type Rows = Vec<(i64, String)>;

/// The first rows from `from` on that name a path to say again, and where to go on from.
fn rows(
    database: &Connection,
    table: &str,
    column: &str,
    under: Option<&str>,
    from: i64,
) -> rusqlite::Result<(Rows, Option<i64>)> {
    let (table, column) = (quoted(table), quoted(column));
    let which = match under {
        None => format!("{column} like '%/hmz.%' and ?2 >= 0 and ?3 = ''"),
        Some(_) => format!("substr({column}, 1, ?2) = ?3"),
    };
    let mut said = database.prepare(&format!(
        "select rowid, {column} from {table} not indexed where rowid >= ?1 \
         and typeof({column}) = 'text' and octet_length({column}) <= {LONGEST} and {which} \
         order by rowid"
    ))?;
    let under = under.unwrap_or_default();
    let mut found = said.query(params![from, under.chars().count() as i64, under])?;
    let (mut rows, mut long) = (Rows::new(), 0);
    while let Some(row) = found.next()? {
        let at: i64 = row.get(0)?;
        // What is no UTF-8 is no path of ours.
        if let Ok(path) = row.get::<_, String>(1) {
            long += path.len();
            rows.push((at, path));
        }
        if rows.len() == BATCH || long >= LONG {
            return Ok((rows, at.checked_add(1)));
        }
    }
    Ok((rows, None))
}

/// Says each path of `changes`, `(as it is to be, its row, as it was)`, again, in one transaction:
/// how many rows were too big for that.
fn changed(
    database: &Connection,
    table: &str,
    column: &str,
    changes: &[(String, i64, String)],
) -> rusqlite::Result<u64> {
    if changes.is_empty() {
        return Ok(0);
    }
    let (table, column) = (quoted(table), quoted(column));
    let said = |one: &(String, i64, String)| {
        // Not over one the CLI wrote since it was read.
        database
            .prepare_cached(&format!(
                "update {table} set {column} = ? where rowid = ? and {column} = ?"
            ))?
            .execute(params![one.0, one.1, one.2])
            .map(drop)
    };
    let too_big = |why: &rusqlite::Error| why.sqlite_error_code() == Some(ErrorCode::TooBig);
    let transaction = database.unchecked_transaction()?;
    match changes.iter().try_for_each(said) {
        Ok(()) => return transaction.commit().map(|()| 0),
        Err(why) if too_big(&why) => {}
        Err(why) => return Err(why),
    }
    // With the row that is too big went the rest: each by itself, then.
    drop(transaction);
    let mut left = 0;
    for one in changes {
        match said(one) {
            Err(why) if too_big(&why) => left += 1,
            said => said?,
        }
    }
    Ok(left)
}

/// Refuses a `table` that is none whose rows are its own -- a view, or what a module answers --
/// or has no `column`; and, where `judged`, one that has something computed when a row of it is
/// written: a column, or an index of an expression.
fn real(database: &Connection, table: &str, column: &str, judged: bool) -> rusqlite::Result<()> {
    fn all<T>(
        database: &Connection,
        pragma: &str,
        of: &str,
        read: impl FnMut(&rusqlite::Row) -> rusqlite::Result<T>,
    ) -> rusqlite::Result<Vec<T>> {
        database
            .prepare(&format!("pragma main.{pragma}({})", quoted(of)))?
            .query_map([], read)?
            .collect()
    }

    let kinds: Vec<(String, bool)> = all(database, "table_list", table, |row| {
        Ok((row.get(2)?, row.get(4)?))
    })?;
    if !matches!(&kinds[..], [(kind, false)] if kind == "table") {
        return Err(sqlite::failed("it has no such table with rows of its own"));
    }
    let columns: Vec<(String, i64)> = all(database, "table_xinfo", table, |row| {
        Ok((row.get(1)?, row.get(6)?))
    })?;
    let ours = |(name, hidden): &(String, i64)| *hidden == 0 && name.eq_ignore_ascii_case(column);
    if !columns.iter().any(ours) {
        return Err(sqlite::failed("the table has no such column"));
    }
    if !judged {
        return Ok(());
    }
    let mut computed = columns.iter().any(|(_, hidden)| *hidden != 0);
    let indexes: Vec<String> = all(database, "index_list", table, |row| row.get(1))?;
    for index in indexes {
        let of: Vec<i64> = all(database, "index_xinfo", &index, |row| row.get(1))?;
        // -1 is the row's own number, and -2 an expression.
        computed = computed || of.contains(&-2);
    }
    if computed {
        return Err(sqlite::failed("writing the table computes something"));
    }
    Ok(())
}

/// A name, as SQL says one.
fn quoted(name: &str) -> String {
    format!("\"{}\"", name.replace('"', "\"\""))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::fence::policy::identity;

    /// Has `script` stand in for the program that reads a database: what is said of it, and what it
    /// left in `heard`.
    fn stood_in(script: &str, seconds: u64) -> (io::Result<u64>, String) {
        let dir = tempfile::tempdir().unwrap();
        let at = super::super::realpath(dir.path()).join("a.db");
        std::fs::write(&at, "").unwrap();
        // The shell is started where the database is, as `sh internal records`.
        std::fs::write(at.with_file_name("internal"), script).unwrap();
        let place = Place::of(&at).unwrap();
        let file = identity(&place.seen().unwrap().unwrap().0);
        let asked = Asked {
            table: "t",
            column: "path",
            under: None,
            judged: true,
        };
        let until = Instant::now() + Duration::from_secs(seconds);
        let said = respelled(Path::new("/bin/sh"), &place, file, &asked, until, &|_| None);
        let heard = std::fs::read_to_string(at.with_file_name("heard")).unwrap_or_default();
        (said, heard)
    }

    #[test]
    fn what_becomes_of_the_process_is_told_and_waited_for_no_longer_than_its_time() {
        for (script, seconds, wanted) in [
            ("kill -BUS $$", 20, format!("signal {}", libc::SIGBUS)),
            ("exit 3", 20, "status 3".to_owned()),
            ("exec sleep 60", 1, "too long".to_owned()),
            ("exec <&-; exec sleep 60", 1, "signal 9".to_owned()),
            (
                "printf '\\377\\377\\377\\377' >&0",
                20,
                "nothing known".to_owned(),
            ),
        ] {
            let from = Instant::now();
            let why = stood_in(script, seconds).0.unwrap_err().to_string();
            assert!(why.contains(&wanted), "{script}: {why}");
            assert!(from.elapsed() < Duration::from_secs(10), "{script}");
        }
    }

    /// It is given nothing of the cog's environment, nor is any of what it is told in its arguments.
    #[test]
    fn the_process_has_the_database_and_nothing_else() {
        let kept = crate::alone::KEPT;
        assert!(std::env::var_os(kept).is_some());
        let (_, heard) = stood_in("{ export -p; echo \"$0 $*\"; } > heard", 20);
        assert!(heard.ends_with("internal records\n"), "{heard}");
        assert!(!heard.contains(kept) && !heard.contains("HOME"), "{heard}");
    }
}

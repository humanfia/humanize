//! The paths of a virtual home a CLI's databases hold, said again with its links followed as
//! it is dropped -- and those of an earlier home never dropped, as the next is built. Port of
//! `hmz.coganchor.homes._respelled`.

use std::os::fd::AsFd as _;
use std::path::{Component, Path, PathBuf};
use std::time::{Duration, Instant};

use nix::fcntl::{OFlag, openat};
use nix::sys::stat::Mode;
use rusqlite::{Connection, ErrorCode, params};

use super::paths::{glob, realpath};
use super::reach::Place;
use super::{Options, sqlite};
use crate::proto::json::from_os;

/// How long one database may take, and all that a home has.
const EACH: Duration = Duration::from_secs(10);
const ALL: Duration = Duration::from_secs(30);

/// How many rows are held at once.
const BATCH: i64 = 256;

/// How long a path may be that is followed.
const LONGEST: i64 = 1 << 15;

/// The databases of a home and the paths in them that are said again.
pub(super) struct Respelling<'a> {
    /// The home.
    pub(super) at: &'a Path,
    /// The databases, `(glob, table, column)`.
    pub(super) records: &'a [(String, String, String)],
    pub(super) options: &'a Options,
    /// Where the user has a path of the home.
    pub(super) theirs: &'a dyn Fn(&str) -> PathBuf,
    /// Whether a database is looked at, by its path in the home and whether it is a link there: one
    /// that is not is the home's own, and goes with it unless it leaves it as it is dropped.
    pub(super) which: &'a dyn Fn(&str, bool) -> bool,
    /// As `at` is built rather than dropped (`_respelled(..., left=True)`): the paths of every
    /// *other* virtual home instead that is gone without having been dropped -- its process killed
    /// -- followed through this one's links ([`elsewhere`]).
    pub(super) left: bool,
}

impl Respelling<'_> {
    /// Says each path under the home that a CLI's databases hold with the home's links followed.
    ///
    /// Only through a database that is a link, which is the user's, or what answers it, or one of
    /// the home's own that leaves it (`which`): any other goes with it. And only one the agent may
    /// write (`options`) where its links lead, opened there and nowhere else ([`sqlite::on`]). A
    /// path in a directory of the home's own is said as where the user has it (`theirs`), once it
    /// is there. A path whose file is not there to follow to is left as it was, and so is all of a
    /// database that cannot be read, or not in time. Never fails: what cannot be read is logged.
    pub(super) fn said(&self) {
        let all = Instant::now() + ALL;
        for (pattern, table, column) in self.records {
            for database in glob(self.at, pattern) {
                let below = database.strip_prefix(self.at).unwrap_or(&database);
                let below = from_os(below.as_os_str());
                let linked = super::is_link(&database);
                if !(self.which)(&below, linked) {
                    continue;
                }
                let answered = || self.options.answered.answer(&(self.theirs)(&below));
                let leads = match linked.then(answered).flatten() {
                    Some(_) => self.options.answers((self.theirs)(&below)),
                    None => database.clone(),
                };
                let until = all.min(Instant::now() + EACH);
                if let Err(why) = self.respell(&leads, table, column, until) {
                    tracing::warn!(
                        "could not respell {column} in {}: {why}",
                        database.display()
                    );
                }
            }
        }
    }

    /// One table's column of the database that `leads` leads to.
    fn respell(
        &self,
        leads: &Path,
        table: &str,
        column: &str,
        until: Instant,
    ) -> rusqlite::Result<()> {
        let of = |why: std::io::Error| sqlite::failed(&why.to_string());
        let place = Place::of(leads).map_err(of)?;
        let Some(seen) = place.seen().map_err(of)? else {
            // One the home links to and nothing made yet is made empty, as `sqlite3.connect` does:
            // never for a program held to a fence.
            if !self.options.judged() && leads.starts_with(self.at) {
                let flags = OFlag::O_WRONLY | OFlag::O_CREAT | OFlag::O_EXCL | OFlag::O_CLOEXEC;
                let mode = Mode::from_bits_truncate(0o644);
                openat(&place.dir, place.name.as_os_str(), flags, mode)
                    .map_err(|why| of(why.into()))?;
            }
            return Ok(());
        };
        if !seen.is_file() {
            return Err(sqlite::failed("it is no file"));
        }
        if !self.options.may(&place.at, &[place.dir.as_fd()], true) {
            return Err(sqlite::failed("the agent may not write it"));
        }
        let judged = self.options.judged();
        sqlite::on(&place, &seen, (table, column), judged, until, |database| {
            real(database, table, column, judged)?;
            let mut from = Some(i64::MIN);
            while let Some(at) = from {
                let rows = self.rows(database, table, column, at)?;
                from = match rows.last() {
                    Some((last, _)) if rows.len() as i64 == BATCH => last.checked_add(1),
                    _ => None,
                };
                self.changed(database, table, column, rows, until)?;
            }
            Ok(())
        })
    }

    /// The first rows from `from` on that name a path to say again, and those paths.
    fn rows(
        &self,
        database: &Connection,
        table: &str,
        column: &str,
        from: i64,
    ) -> rusqlite::Result<Vec<(i64, Option<String>)>> {
        let root = format!("{}/", self.at.display());
        let (table, column) = (quoted(table), quoted(column));
        let which = if self.left {
            format!("{column} like '%/hmz.%'")
        } else {
            format!("substr({column}, 1, ?2) = ?3")
        };
        let mut said = database.prepare(&format!(
            "select rowid, {column} from {table} not indexed where rowid >= ?1 \
             and typeof({column}) = 'text' and octet_length({column}) <= {LONGEST} and {which} \
             order by rowid limit {BATCH}"
        ))?;
        let read = |row: &rusqlite::Row| Ok((row.get(0)?, row.get::<_, String>(1).ok()));
        if self.left {
            said.query_map(params![from], read)?.collect()
        } else {
            let long = root.chars().count() as i64;
            said.query_map(params![from, long, root], read)?.collect()
        }
    }

    /// Says each of `rows` again that has a path whose links lead to a file that is there, in one
    /// transaction.
    fn changed(
        &self,
        database: &Connection,
        table: &str,
        column: &str,
        rows: Vec<(i64, Option<String>)>,
        until: Instant,
    ) -> rusqlite::Result<()> {
        let mut changes = Vec::new();
        for (row, path) in rows {
            if Instant::now() >= until {
                return Err(sqlite::failed("it takes too long"));
            }
            let Some(path) = path else { continue };
            if let Some(followed) = self.followed(&path)
                && followed != path
            {
                changes.push((followed, row, path));
            }
        }
        if changes.is_empty() {
            return Ok(());
        }
        let said = |one: &(String, i64, String)| {
            let (table, column) = (quoted(table), quoted(column));
            // Not over one the CLI wrote since it was read.
            database
                .prepare_cached(&format!(
                    "update {table} set {column} = ? where rowid = ? and {column} = ?"
                ))?
                .execute(params![one.0, one.1, one.2])
                .map(drop)
        };
        let transaction = database.unchecked_transaction()?;
        match changes.iter().try_for_each(said) {
            Ok(()) => return transaction.commit(),
            Err(why) if too_big(&why) => {}
            Err(why) => return Err(why),
        }
        // With the row that is too big went the rest: each by itself, then.
        drop(transaction);
        for one in &changes {
            match said(one) {
                Err(why) if too_big(&why) => {
                    tracing::warn!("could not respell {column} in row {}: {why}", one.1);
                }
                said => said?,
            }
        }
        Ok(())
    }

    /// Where `path` leads, if to something that is there, or is answered there, and that the
    /// program may read.
    fn followed(&self, path: &str) -> Option<String> {
        let followed = if self.left {
            elsewhere(self.at, path)?
        } else {
            let followed = realpath(Path::new(path));
            match followed.strip_prefix(self.at) {
                Ok(below) => realpath(&(self.theirs)(&from_os(below.as_os_str()))),
                Err(_) => followed,
            }
        };
        let there =
            |at: &Path| at.exists() && (!self.options.judged() || self.options.reaches(at, false));
        let there = there(&followed) || {
            let answered = self.options.answers(followed.clone());
            answered != followed && there(&answered)
        };
        there.then(|| followed.to_string_lossy().into_owned())
    }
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

/// Whether a row holds more than SQLite is let take.
fn too_big(why: &rusqlite::Error) -> bool {
    why.sqlite_error_code() == Some(ErrorCode::TooBig)
}

/// A name, as SQL says one.
fn quoted(name: &str) -> String {
    format!("\"{}\"", name.replace('"', "\"\""))
}

/// Where a path written down in a virtual home since gone is, followed (`homes._left`): the
/// same name under `at`, through `at`'s links to somewhere outside it, which outlives it.
/// `None` for none, and for a path still there: another home's, still in use.
fn elsewhere(at: &Path, path: &str) -> Option<PathBuf> {
    let parts: Vec<Component> = Path::new(path).components().collect();
    let last = parts
        .iter()
        .rposition(|one| matches!(one, Component::Normal(name) if super::homed(name)))?;
    let under: PathBuf = parts[last + 1..].iter().collect();
    if under.as_os_str().is_empty() || std::fs::symlink_metadata(path).is_ok() {
        return None;
    }
    let followed = realpath(&at.join(under));
    (!followed.starts_with(at) && followed.exists()).then_some(followed)
}

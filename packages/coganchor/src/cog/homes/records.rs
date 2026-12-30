//! The paths of a virtual home a CLI's databases hold, said again with its links followed as
//! it is dropped -- and those of an earlier home never dropped, as the next is built. Port of
//! `hmz.coganchor.homes._respelled`.

use std::path::{Component, Path, PathBuf};
use std::time::Duration;

use rusqlite::config::DbConfig;
use rusqlite::{Connection, OpenFlags, params};

use super::Options;
use super::paths::{fnmatch, glob, realpath};

/// Says each path under `at` that a CLI's databases hold with the home's links followed.
///
/// Only through a database that is a link, which is the user's, or one of the home's own that
/// is moved out of it as it is dropped (`moved`, globs of its names): any other goes with it.
/// And only one the agent may write (`options`) where its links lead, opened there through none.
/// A path in a directory of the home's own is said as where the user has it (`theirs`), once it
/// is there. A path whose file is not there to follow to is left as it was. Never fails: what cannot be read is logged.
///
/// With `left`, as `at` is built rather than dropped (`_respelled(..., left=True)`): the paths
/// of every *other* virtual home instead that is gone without having been dropped -- its
/// process killed -- followed through this one's links ([`elsewhere`]).
pub fn respelled(
    at: &Path,
    records: &[(String, String, String)],
    moved: &[String],
    options: &Options,
    theirs: &dyn Fn(&Path) -> Option<PathBuf>,
    left: bool,
) {
    for (pattern, table, column) in records {
        for database in glob(at, pattern) {
            let linked =
                std::fs::symlink_metadata(&database).is_ok_and(|one| one.file_type().is_symlink());
            let name = database
                .file_name()
                .map(|one| one.to_string_lossy().into_owned())
                .unwrap_or_default();
            if !linked && !moved.iter().any(|one| fnmatch(&name, one)) {
                continue;
            }
            let leads = realpath(&database);
            if !options.reaches(&database, true) {
                tracing::warn!(
                    "not respelling {}: the agent may not write it",
                    database.display()
                );
                continue;
            }
            let connection = match opened(&database, &leads, options.judged()) {
                Ok(one) => one,
                Err(why) => {
                    tracing::warn!("could not read {}: {why}", database.display());
                    continue;
                }
            };
            if let Err(why) = respell(&connection, at, table, column, theirs, left) {
                tracing::warn!(
                    "could not respell {column} in {}: {why}",
                    database.display()
                );
            }
        }
    }
}

/// The database at `database`, which leads to `leads`: opened there, through no link, for an agent
/// held to a fence, which may have made what is in it.
fn opened(database: &Path, leads: &Path, judged: bool) -> rusqlite::Result<Connection> {
    if !judged {
        return Connection::open(database);
    }
    let flags = OpenFlags::SQLITE_OPEN_READ_WRITE
        | OpenFlags::SQLITE_OPEN_NOFOLLOW
        | OpenFlags::SQLITE_OPEN_NO_MUTEX;
    let connection = Connection::open_with_flags(leads, flags)?;
    // Nothing its schema calls is run for it, and nothing it says writes another file.
    connection.set_db_config(DbConfig::SQLITE_DBCONFIG_TRUSTED_SCHEMA, false)?;
    connection.set_db_config(DbConfig::SQLITE_DBCONFIG_DEFENSIVE, true)?;
    Ok(connection)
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

/// One table's column of one database: each row naming a path under `at` (or, with `left`, of
/// another home) whose links lead to a file that is there is said again as where they lead, in
/// one transaction.
fn respell(
    connection: &Connection,
    at: &Path,
    table: &str,
    column: &str,
    theirs: &dyn Fn(&Path) -> Option<PathBuf>,
    left: bool,
) -> rusqlite::Result<()> {
    connection.busy_timeout(Duration::from_secs(10))?;
    let root = format!("{}/", at.display());
    let read = |row: &rusqlite::Row| Ok((row.get(0)?, row.get::<_, String>(1).ok()));
    // Names of ours, quoted as Python quotes them.
    let rows: Vec<(i64, Option<String>)> = if left {
        connection
            .prepare(&format!(
                "select rowid, \"{column}\" from \"{table}\" where \"{column}\" like '%/hmz.%'"
            ))?
            .query_map([], read)?
            .collect::<Result<_, _>>()?
    } else {
        connection
            .prepare(&format!(
                "select rowid, \"{column}\" from \"{table}\" where substr(\"{column}\", 1, ?) = ?"
            ))?
            .query_map(params![root.chars().count() as i64, root], read)?
            .collect::<Result<_, _>>()?
    };
    let mut changes = Vec::new();
    for (row, path) in rows {
        let Some(path) = path else { continue };
        let followed = if left {
            elsewhere(at, &path).unwrap_or_else(|| PathBuf::from(&path))
        } else {
            let followed = realpath(Path::new(&path));
            match followed.strip_prefix(at) {
                Ok(below) => theirs(below).map_or(followed.clone(), |one| realpath(&one)),
                Err(_) => followed,
            }
        };
        let there = followed.exists();
        let followed = followed.to_string_lossy().into_owned();
        if followed != path && there {
            changes.push((followed, row, path));
        }
    }
    if changes.is_empty() {
        return Ok(());
    }
    let transaction = connection.unchecked_transaction()?;
    for (followed, row, path) in changes {
        // Not over one the CLI wrote since it was read.
        transaction.execute(
            &format!(
                "update \"{table}\" set \"{column}\" = ? where rowid = ? and \"{column}\" = ?"
            ),
            params![followed, row, path],
        )?;
    }
    transaction.commit()
}

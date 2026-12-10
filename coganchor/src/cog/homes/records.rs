//! The paths of a virtual home a CLI's databases hold, said again with its links followed as
//! it is dropped -- and those of an earlier home never dropped, as the next is built. Port of
//! `hmz.coganchor.homes._respelled`.

use std::path::{Component, Path, PathBuf};
use std::time::Duration;

use rusqlite::{Connection, params};

use super::paths::{fnmatch, glob, realpath};

/// Says each path under `at` that a CLI's databases hold with the home's links followed.
///
/// Only through a database that is a link, which is the user's, or one of the home's own that
/// is moved out of it as it is dropped (`moved`, globs of its names): any other goes with it.
/// And only one the agent may write (`writable`) where its links lead. A path whose file is
/// not there to follow to is left as it was. Never fails: what cannot be read is logged.
///
/// With `left`, as `at` is built rather than dropped (`_respelled(..., left=True)`): the paths
/// of every *other* virtual home instead that is gone without having been dropped -- its
/// process killed -- followed through this one's links ([`elsewhere`]).
pub fn respelled(
    at: &Path,
    records: &[(String, String, String)],
    moved: &[String],
    writable: &dyn Fn(&str) -> bool,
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
            if !writable(&realpath(&database).to_string_lossy()) {
                tracing::warn!(
                    "not respelling {}: the agent may not write it",
                    database.display()
                );
                continue;
            }
            let connection = match Connection::open(&database) {
                Ok(one) => one,
                Err(why) => {
                    tracing::warn!("could not read {}: {why}", database.display());
                    continue;
                }
            };
            if let Err(why) = respell(&connection, at, table, column, left) {
                tracing::warn!(
                    "could not respell {column} in {}: {why}",
                    database.display()
                );
            }
        }
    }
}

/// Whether a directory's name is a virtual home's own, as `mkdtemp` makes it: `hmz.` and eight
/// of `[a-z0-9_]` (`homes._HOMED`).
fn homed(name: &str) -> bool {
    name.strip_prefix("hmz.").is_some_and(|rest| {
        rest.len() == 8
            && rest
                .bytes()
                .all(|one| one.is_ascii_lowercase() || one.is_ascii_digit() || one == b'_')
    })
}

/// Where a path written down in a virtual home since gone is, followed (`homes._left`): the
/// same name under `at`, through `at`'s links to somewhere outside it, which outlives it.
/// `None` for none, and for a path still there: another home's, still in use.
fn elsewhere(at: &Path, path: &str) -> Option<PathBuf> {
    let parts: Vec<Component> = Path::new(path).components().collect();
    let last = parts.iter().rposition(
        |one| matches!(one, Component::Normal(name) if homed(&name.to_string_lossy())),
    )?;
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
            realpath(Path::new(&path))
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

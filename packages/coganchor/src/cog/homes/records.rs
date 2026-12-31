//! The paths of a virtual home a CLI's databases hold, said again with its links followed as
//! it is dropped -- and those of an earlier home never dropped, as the next is built. Port of
//! `hmz.coganchor.homes._respelled`.

use std::io;
use std::os::fd::AsFd as _;
use std::path::{Component, Path, PathBuf};
use std::time::{Duration, Instant};

use nix::fcntl::{OFlag, openat};
use nix::sys::stat::Mode;

use super::Options;
use super::paths::{glob, realpath};
use super::reach::Place;
use super::respeller::{Asked, respelled};
use crate::fence::policy::identity;
use crate::proto::json::from_os;

/// How long one database may take, and all that a home has.
const EACH: Duration = Duration::from_secs(10);
const ALL: Duration = Duration::from_secs(30);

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
    /// write (`options`) where its links lead, opened there and nowhere else, by a process of its
    /// own ([`super::respeller`]). A path in a directory of the home's own is said as where the
    /// user has it (`theirs`), once it is there. A path whose file is not there to follow to is
    /// left as it was, and so is all of a database that cannot be read, or not in time. Never
    /// fails: what cannot be read is logged.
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
    fn respell(&self, leads: &Path, table: &str, column: &str, until: Instant) -> io::Result<()> {
        let place = Place::of(leads)?;
        let Some(seen) = place.seen()? else {
            // One the home links to and nothing made yet is made empty, as `sqlite3.connect` does:
            // never for a program held to a fence.
            if !self.options.judged() && leads.starts_with(self.at) {
                let flags = OFlag::O_WRONLY | OFlag::O_CREAT | OFlag::O_EXCL | OFlag::O_CLOEXEC;
                let mode = Mode::from_bits_truncate(0o644);
                openat(&place.dir, place.name.as_os_str(), flags, mode)?;
            }
            return Ok(());
        };
        if !seen.is_file() {
            return Err(io::Error::other("it is no file"));
        }
        if !self.options.may(&place.at, &[place.dir.as_fd()], true) {
            return Err(io::Error::other("the agent may not write it"));
        }
        let root = format!("{}/", from_os(self.at.as_os_str()));
        let asked = Asked {
            table,
            column,
            under: (!self.left).then_some(&root),
            judged: self.options.judged(),
        };
        let program = match &self.options.program {
            Some(program) => program.clone(),
            None => crate::transport::ship::myself()?,
        };
        let file = identity(&seen.0);
        let followed = |path: &str| self.followed(path);
        let left = respelled(&program, &place, file, &asked, until, &followed)?;
        if left > 0 {
            tracing::warn!("could not respell {column} in {left} rows, which are too big");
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

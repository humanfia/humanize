//! Sessions people had of a harness outside Humanize: found in the harness's own home, and carried
//! on in a chat made from a copy of one.

use std::ffi::OsStr;
use std::path::{Component, Path, PathBuf};
use std::sync::Arc;
use std::time::Duration;

use futures_util::future::join_all;
use hmz_wire::harness::{DriverInfo, SessionsAdoptListParams, SessionsAdoptListResult, method};
use time::OffsetDateTime;

use super::{ASSISTANT, assistant};
use crate::accounts::Accounts;
use crate::accounts::known::{Harness, Source};
use crate::api::harnesses::is_installed;
use crate::api::{DaemonApp, Part};
use crate::epic::adopted;
use crate::harness::known;
use crate::lifecycle::logs;
use crate::places::Places;
use crate::plugins::drivers::Drivers;
use crate::seam::Failure;

/// How long one harness is given to say what it has, once its driver has come up.
const SAYING: Duration = Duration::from_mins(1);

/// Asks the harnesses of this machine what sessions they had of their own.
pub struct Asked {
    places: Places,
    accounts: Arc<Accounts>,
    drivers: Drivers,
}

impl Part for Asked {
    fn new(app: &DaemonApp) -> Self {
        Self {
            places: app.places.clone(),
            accounts: app.part(),
            drivers: (*app.part::<Drivers>()).clone(),
        }
    }
}

/// One session a harness had of its own.
#[derive(Debug, Clone, PartialEq)]
pub struct Found {
    pub harness: String,
    pub ident: String,
    pub title: String,
    pub model: String,
    pub began: String,
    pub updated: String,
    /// Whether a chat can carry it on.
    pub continuable: bool,
    /// Its log, or the database it is in.
    log: PathBuf,
    /// The harness's home, and what of it sessions are kept in.
    home: PathBuf,
    sessions: Vec<String>,
}

/// A moment as Python writes one of UTC.
fn moment(at: f64) -> String {
    let nanos = (at * 1e6).round() * 1e3;
    let at = OffsetDateTime::from_unix_timestamp_nanos(nanos as i128);
    let at = at.unwrap_or(OffsetDateTime::UNIX_EPOCH);
    let whole = time::macros::format_description!("[year]-[month]-[day]T[hour]:[minute]:[second]");
    let whole = at.format(whole).unwrap_or_default();
    match at.microsecond() {
        0 => format!("{whole}+00:00"),
        micro => format!("{whole}.{micro:06}+00:00"),
    }
}

/// Where a harness keeps its state here, wherever its own variable has moved it.
fn home(info: &DriverInfo) -> Option<PathBuf> {
    let profile = &info.profile;
    let within = profile.home_in.as_deref().unwrap_or("");
    let moved = Some(&profile.home_var).filter(|one| !one.is_empty());
    let moved = moved.and_then(std::env::var_os).map(PathBuf::from);
    // A home that follows the XDG specification has a relative one ignored.
    let moved = moved.filter(|one| {
        !one.as_os_str().is_empty() && (one.is_absolute() || !within.starts_with("hmz/"))
    });
    match moved {
        Some(moved) => Some(moved.join(within)),
        None => Some(crate::places::home()?.join(&profile.home_dir)),
    }
}

impl Asked {
    async fn of(&self, harness: &Harness, workspace: &str) -> Result<Vec<Found>, Failure> {
        let told = self.accounts.drivers.tell(harness).await?;
        let (Source::Driver(driver), Some(info)) = (&told.harness.source, &told.info) else {
            return Ok(Vec::new());
        };
        let Some(adoption) = &info.adoption else {
            return Ok(Vec::new());
        };
        let install = self.accounts.drivers.install(&told, Path::new(workspace));
        if install.await.is_some_and(|one| !one.installed) {
            return Ok(Vec::new());
        }
        // One of a package, or that runs no program, is looked for by its driver alone.
        let programless = info.install.as_ref().is_some_and(|one| one.programless);
        let packaged = programless || !adoption.package.is_empty();
        if !packaged && !is_installed(&info.profile.name) {
            return Ok(Vec::new());
        }
        let Some(home) = home(info).filter(|one| one.is_absolute()) else {
            return Ok(Vec::new());
        };
        if !home.is_dir() || home.starts_with(&self.places.data) {
            return Ok(Vec::new());
        }
        let asked = SessionsAdoptListParams {
            home: home.to_string_lossy().into_owned(),
            workspace: workspace.to_owned(),
        };
        let listing = method::SESSIONS_ADOPT_LIST;
        let said = self.drivers.call(&driver.plugin, listing, &asked, SAYING);
        let said: SessionsAdoptListResult = said.await?;
        let sessions = info.profile.sessions.clone().unwrap_or_default();
        let forks = info.profile.forks == Some(true);
        let found = said.sessions.into_iter().map(|one| Found {
            harness: harness.id.clone(),
            ident: one.ident,
            title: super::rows::cut(&one.title, super::rows::TITLE),
            model: one.model,
            began: moment(one.began),
            updated: moment(one.updated),
            continuable: adoption.carried && forks,
            log: one.log.into(),
            home: home.clone(),
            sessions: sessions.clone(),
        });
        Ok(found.collect())
    }

    /// The sessions each harness installed here had of its own in a workspace, last written first,
    /// but for those `owned` by a chat or an epic. A harness that cannot say lists nothing.
    pub async fn listed(&self, workspace: &str, owned: impl Fn(&str, &str) -> bool) -> Vec<Found> {
        let known = self.accounts.known();
        let asked = known.iter().map(|harness| async move {
            // Each thing asked of its driver has a time of its own, and its coming up has too.
            self.of(harness, workspace).await.unwrap_or_else(|why| {
                let id = &harness.id;
                logs(format_args!("the sessions of {id} cannot be listed: {why}"));
                Vec::new()
            })
        });
        let mut found: Vec<Found> = join_all(asked).await.into_iter().flatten().collect();
        found.retain(|one| !owned(&one.harness, &one.ident));
        found.sort_by(|one, other| other.updated.cmp(&one.updated));
        found
    }

    /// Whether a chat can carry a session of a harness on, as its driver says.
    pub async fn carries(&self, harness: &str) -> bool {
        let known = self.accounts.known();
        let Some(harness) = known.named(harness) else {
            return false;
        };
        let told = self.accounts.drivers.tell(harness).await;
        let info = told.ok().and_then(|one| one.info);
        info.is_some_and(|info| {
            info.adoption.as_ref().is_some_and(|one| one.carried)
                && info.profile.forks == Some(true)
        })
    }
}

/// Makes a chat of a workspace that goes on from a copy of a session, by `agent`, or by its own
/// harness at the model it last ran on.
pub fn adopt(
    places: &Places,
    one: &Found,
    workspace: &Path,
    agent: &str,
) -> Result<String, String> {
    let (harness, ident) = (&one.harness, &one.ident);
    if !one.continuable {
        return Err(format!(
            "{harness} cannot carry a session of its own on in a chat"
        ));
    }
    if agent.is_empty() && one.model.is_empty() {
        return Err(format!(
            "{ident} does not say the model it ran on: name an agent for the chat"
        ));
    }
    let said = match agent {
        "" => format!("{harness}/{}", one.model),
        said => said.to_owned(),
    };
    let other = || format!("{ident} is a session of {harness}, not of {agent}");
    let named = said.split(['/', '@']).next().unwrap_or("").trim();
    if said.contains('/') && !known(places, named)? {
        return Err(other());
    }
    let read = assistant(places, &said)?;
    if read.harness != *harness {
        return Err(other());
    }
    let files = files(&one.home, &one.sessions, ident);
    if files.is_empty() {
        return Err(format!("{ident} cannot be continued: its files are gone"));
    }
    if !files.iter().any(|file| one.home.join(file) == one.log) {
        // Its log is what carrying it on reads: a chat of the rest would go on from nothing.
        return Err(format!(
            "{ident} cannot be continued: its log is not a regular file of its CLI's home \
             reached through no link"
        ));
    }
    let files = files.into_iter().map(|file| {
        let at = one.home.join(&file);
        (file.to_string_lossy().into_owned(), at)
    });
    let files: Vec<_> = files.collect();
    let title = if one.title.is_empty() {
        ident
    } else {
        &one.title
    };
    let agent = read.recorded(ASSISTANT, ASSISTANT);
    let at = adopted(places, workspace, &agent, ident, &files, title)?;
    let name = at.file_name().unwrap_or_default();
    Ok(name.to_string_lossy().into_owned())
}

/// Every regular file of one session under a harness's home, from there: those under what it keeps
/// sessions in whose path names the session, nothing reached through a link there.
fn files(home: &Path, sessions: &[String], ident: &str) -> Vec<PathBuf> {
    let mut found = Vec::new();
    for at in sessions.iter().flat_map(|one| globbed(home, one)) {
        let held = walkdir::WalkDir::new(&at)
            .follow_root_links(false)
            .into_iter()
            .flatten();
        for one in held.filter(|one| one.file_type().is_file()) {
            let Ok(file) = one.path().strip_prefix(home) else {
                continue;
            };
            if names(&file.to_string_lossy(), ident) {
                found.push(file.to_owned());
            }
        }
    }
    found.sort();
    found.dedup();
    found
}

/// Whether a path is named for a session: its id as a whole word of the path, so that a short one
/// is not found inside the name of a project's directory.
fn names(path: &str, ident: &str) -> bool {
    if ident.is_empty() {
        return false;
    }
    let mut from = 0;
    while let Some(at) = path[from..].find(ident).map(|at| from + at) {
        let before = path[..at].chars().next_back();
        let after = path[at + ident.len()..].chars().next();
        if !before.is_some_and(char::is_alphanumeric) && !after.is_some_and(char::is_alphanumeric) {
            return true;
        }
        from = at + path[at..].chars().next().map_or(1, char::len_utf8);
    }
    false
}

/// What is there of a pattern of a home, each of its names one that may hold `*` and `?`.
fn globbed(home: &Path, pattern: &str) -> Vec<PathBuf> {
    let mut found = vec![home.to_owned()];
    for name in Path::new(pattern).components() {
        let Component::Normal(name) = name else {
            return Vec::new();
        };
        let name = name.to_string_lossy();
        found = if name.contains(['*', '?']) {
            let within = found.iter().flat_map(std::fs::read_dir);
            let within = within.flatten().flatten();
            let matching = within.filter(|one| matches(&name, &one.file_name()));
            matching.map(|one| one.path()).collect()
        } else {
            let within = found.iter().map(|at| at.join(&*name));
            within.filter(|at| at.symlink_metadata().is_ok()).collect()
        };
    }
    found
}

fn matches(pattern: &str, name: &OsStr) -> bool {
    let pattern: String = pattern
        .chars()
        .map(|one| match one {
            '*' => ".*".to_owned(),
            '?' => ".".to_owned(),
            one => regex::escape(&one.to_string()),
        })
        .collect();
    let pattern = regex::Regex::new(&format!("(?s)^{pattern}$"));
    pattern.is_ok_and(|one| one.is_match(&name.to_string_lossy()))
}

#[cfg(test)]
mod tests {
    use hmz_wire::harness::Adoption;
    use serde_json::json;

    use super::*;
    use crate::accounts::profile::added;

    #[test]
    fn a_session_is_every_file_its_harness_named_for_it() {
        let root = tempfile::tempdir().unwrap();
        let home = root.path();
        for file in [
            "projects/-w-ab1/ab1/sub/agent.jsonl",
            "projects/-w-ab1/ab1.jsonl",
            "projects/-w-ab1/ab12.jsonl",
            "projects/other/x-ab1.log",
            "elsewhere/ab1.jsonl",
        ] {
            std::fs::create_dir_all(home.join(file).parent().unwrap()).unwrap();
            std::fs::write(home.join(file), "").unwrap();
        }
        std::os::unix::fs::symlink(home, home.join("projects/other/ab1")).unwrap();
        let globs = ["projects/*/*".to_owned(), "none/*".to_owned()];
        let found = files(home, &globs, "ab1");
        let found: Vec<_> = found.iter().map(|one| one.to_str().unwrap()).collect();
        let own = [
            "projects/-w-ab1/ab1/sub/agent.jsonl",
            "projects/-w-ab1/ab1.jsonl",
            // Its directory is named for it, as its workspace's path is spelled.
            "projects/-w-ab1/ab12.jsonl",
            "projects/other/x-ab1.log",
        ];
        assert_eq!(found, own);
        assert!(files(home, &globs, "").is_empty());
    }

    /// REQ-DAEMON-001: the sessions of a harness are listed however long its driver takes to come up,
    /// as long as it does: they are not said to be none.
    #[tokio::test]
    async fn a_driver_that_is_long_in_coming_up_is_waited_for() {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        let at = places.data.join("harnessdrivers/one");
        let own = root.path().join("own");
        for at in [&at, &own] {
            std::fs::create_dir_all(at).unwrap();
        }
        let program = "harness_driver.py";
        let double = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/doubles/told");
        std::fs::copy(double.join(program), at.join(program)).unwrap();
        let manifest = "format = \"1\"\ntype = \"harness-driver\"\nid = \"one\"\nname = \"one\"\n\n\
                        [exec]\ncommand = [\"python3\", \"harness_driver.py\"]\n";
        std::fs::write(at.join("hmz.toml"), manifest).unwrap();
        let mut info = added("one");
        info.profile.home_dir = own.to_string_lossy().into_owned();
        // Of a package, so that no program of its name has to be here.
        info.adoption = Some(Adoption {
            carried: true,
            package: "one".to_owned(),
        });
        let sessions = json!([{
            "ident": "own-1", "title": "", "began": 0.0, "updated": 0.0, "cwd": "/w", "model": "",
            "log": own.join("own-1.jsonl"),
        }]);
        for (name, said) in [("info.json", json!(info)), ("sessions.json", sessions)] {
            std::fs::write(at.join(name), said.to_string()).unwrap();
        }
        std::fs::write(at.join("info.wait"), "").unwrap();
        let drivers = Drivers::own();
        let accounts = Arc::new(Accounts::over(places.clone(), drivers.clone()));
        let asked = Asked {
            places,
            accounts,
            drivers: drivers.clone(),
        };

        let comes_up = async {
            while !at.join("heard.jsonl").exists() {
                tokio::time::sleep(Duration::from_millis(10)).await;
            }
            // Its process is up before whoever waits for it may have begun to: that comes first.
            tokio::task::yield_now().await;
            tokio::time::pause();
            tokio::time::advance(Duration::from_secs(45)).await;
            tokio::time::resume();
            std::fs::remove_file(at.join("info.wait")).unwrap();
        };
        let (found, ()) = tokio::join!(asked.listed("/w", |_, _| false), comes_up);
        let found: Vec<_> = found.iter().map(|one| one.ident.as_str()).collect();
        assert_eq!(found, ["own-1"]);
        drivers.close().await;
    }

    #[test]
    fn an_id_is_a_whole_word_of_a_path() {
        assert!(names("a/é1/b", "é1"));
        assert!(!names("a/xé1/b", "é1"));
        assert!(names("a/11 1/b", "1"));
        assert!(!names("a/11/b", "1"));
    }

    #[test]
    fn a_moment_is_said_as_the_records_of_before_say_it() {
        assert_eq!(moment(0.0), "1970-01-01T00:00:00+00:00");
        assert_eq!(moment(1.5), "1970-01-01T00:00:01.500000+00:00");
        assert_eq!(moment(f64::NAN), "1970-01-01T00:00:00+00:00");
    }
}

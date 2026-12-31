//! Where the CLI of a harness keeps its conversations.

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use crate::wire::harness::{Placement, Profile};
use serde_json::json;

use super::plan::Plan;
use super::{Harnesses, kept};
use crate::accounts::profile::directory;
use crate::coganchor::running::Status;
use crate::coganchor::turns::{Taking, Turn};
use crate::seam::Failure;
use crate::seam::reach::Controller;
use crate::session::lock;
use crate::store::settings::{read, switched};

/// The setting without which every CLI keeps its conversations in its own home.
const SETTING: &str = "sessions_in_epic";

/// How long a no of the machine holds: a supervisor that could not start once under its load does
/// not say that none can.
const AGAIN: Duration = Duration::from_secs(60);
/// How long the machine is given to answer.
const PATIENCE: Duration = Duration::from_secs(60);

/// Whether this machine can supervise a CLI, which answers the paths it names with others: Linux,
/// with a `coganchor` for it, and a kernel that lets one process trace another.
pub(super) struct Supervising {
    controller: Option<Arc<dyn Controller>>,
    said: Mutex<Option<(bool, Instant)>>,
    asking: tokio::sync::Mutex<()>,
}

impl Supervising {
    pub(super) fn new(controller: Option<Arc<dyn Controller>>) -> Self {
        Self {
            controller,
            said: Mutex::default(),
            asking: tokio::sync::Mutex::default(),
        }
    }

    /// What it said last. Until it is asked, Linux can.
    fn is_able(&self) -> bool {
        lock(&self.said).map_or(cfg!(target_os = "linux"), |(said, _)| said)
    }

    /// Asks it, where what it said does not hold any more. A yes holds for good.
    async fn asks(&self) {
        let controller = self.controller.as_ref();
        let Some(controller) = controller.filter(|_| cfg!(target_os = "linux")) else {
            return;
        };
        let _asking = self.asking.lock().await;
        let said = *lock(&self.said);
        if said.is_some_and(|(said, at)| said || at.elapsed() < AGAIN) {
            return;
        }
        let tried = tokio::time::timeout(PATIENCE, supervises(controller)).await;
        let is_able = matches!(tried, Ok(Ok(true)));
        *lock(&self.said) = Some((is_able, Instant::now()));
    }
}

/// Supervises a program that does nothing, which alone says whether one can be.
async fn supervises(controller: &Arc<dyn Controller>) -> Result<bool, Failure> {
    let session = controller.open().await?;
    let map = [["/nonexistent/hmz-probe", "/nonexistent/hmz-probed"]];
    let taking = Taking {
        argv: vec!["true".to_owned()],
        cwd: Some("/".to_owned()),
        cred: Some(json!({ "map": map, "keep": [] })),
        ..Taking::default()
    };
    let turn = Turn::start(&session, taking).await?;
    Ok(turn.running.wait().await == Status::Exited(0))
}

/// Whether a CLI that ran where a record says so (`ran_at`), for work here or `is_away`, keeps its
/// conversations with those of its run: by being told to, by having the paths of its home
/// answered, which a machine that `supervises` does, or linked, or by having what it logs on
/// another machine copied.
fn is_kept(profile: &Profile, (is_away, ran): (bool, &str), supervises: bool) -> bool {
    let sessions = profile.sessions.as_deref().unwrap_or_default();
    // One whose process is here, whether its work is or not.
    let is_here = matches!(ran, "" | "local");
    if sessions.is_empty() {
        return !is_here && !profile.logs.is_empty();
    }
    profile.told == Some(true)
        || match ran {
            // Where it runs is not known yet: it has nothing written down anywhere else.
            "" if is_away => true,
            "" => supervises || is_linked(profile, sessions),
            "local" => true,
            _ => !profile.logs.is_empty(),
        }
}

/// Whether a virtual home of the CLI can link each of its session paths to one elsewhere.
fn is_linked(profile: &Profile, sessions: &[String]) -> bool {
    let says = |one: &Option<String>| one.as_ref().is_some_and(|one| !one.is_empty());
    let is_made = profile.rewrites.iter().flatten().next().is_some() || says(&profile.lodges);
    let is_moved = !profile.home_var.is_empty() || says(&profile.home_flag);
    let is_flat = !sessions.iter().any(|one| one.contains('/'));
    is_made && is_moved && !says(&profile.home_in) && is_flat
}

/// The variables the CLI of a route is started with beside those of this process, None for one
/// that is taken away: those of its account, and over them those its placement has for it.
fn variables(plan: &Plan, placement: &Placement) -> BTreeMap<String, Option<String>> {
    let account = plan.account.as_ref().and_then(|one| one.env.as_ref());
    let account = account.into_iter().flatten();
    let placed = placement.harness.as_ref();
    let placed = placed.and_then(|one| one.env_vars.as_ref());
    let placed = placed.into_iter().flatten();
    let account = account.map(|(name, said)| (name.clone(), Some(said.clone())));
    account
        .chain(placed.map(|(name, said)| (name.clone(), said.clone())))
        .collect()
}

/// The own home of the CLI of a route, placed so.
pub(super) fn own(plan: &Plan, profile: &Profile, placement: &Placement) -> PathBuf {
    directory(profile, &variables(plan, placement))
}

/// Where a driver is to look for the conversations a CLI keeps in its own home: where that leads,
/// as nobody else made it a link. But one in what an agent works in, or in what its run keeps, an
/// agent may have made, so it is left for the driver to refuse.
pub(super) fn found(home: &Path, placement: &Placement, sessions: &Path) -> PathBuf {
    let home = std::path::absolute(home).unwrap_or_else(|_| home.to_owned());
    let real = |at: &Path| at.canonicalize().unwrap_or_else(|_| at.to_owned());
    let is_at = match (home.parent(), home.file_name()) {
        (Some(parent), Some(name)) => real(parent).join(name),
        _ => home.clone(),
    };
    let written = [Path::new(&placement.workdir), sessions];
    let mut written = written.into_iter().filter(|one| one.is_absolute());
    if written.any(|one| is_at.starts_with(real(one))) {
        return home;
    }
    real(&home)
}

impl Harnesses {
    /// Whether what a program of this machine opens can be answered from elsewhere, asked of it.
    pub(super) async fn answers(&self) -> bool {
        self.supervising.asks().await;
        self.supervising.is_able()
    }

    /// Whether the conversations of a session are to be kept with those of its run, where its CLI
    /// can be had to.
    fn keeps(&self, sessions: &Path) -> bool {
        let settings = read(&self.places.settings_toml());
        kept(sessions).is_some() && switched(&settings, &[SETTING], true).0
    }

    /// Has [`Self::homes`] know of this machine what it goes by for a CLI that runs so.
    pub(super) async fn looks(
        &self,
        profile: &Profile,
        sessions: &Path,
        (placement, ran): (&Placement, &str),
    ) {
        let at = (placement.anchor.is_some(), ran);
        let is_told = [true, false].map(|able| is_kept(profile, at, able));
        if is_told[0] != is_told[1] && self.keeps(sessions) {
            self.supervising.asks().await;
        }
    }

    /// The own home of the CLI of a route, where that keeps the conversations of a session itself;
    /// None where they are kept with those of its run, as they are of one that is not known.
    pub(super) fn homes(
        &self,
        plan: &Plan,
        profile: Option<&Profile>,
        sessions: &Path,
        (placement, ran): (&Placement, &str),
    ) -> Option<PathBuf> {
        // A harness somebody added is the protocol's, which says nothing of where it keeps any.
        let profile = profile.filter(|_| plan.command.is_none())?;
        let is_able = self.supervising.is_able();
        let at = (placement.anchor.is_some(), ran);
        if is_kept(profile, at, is_able) && self.keeps(sessions) {
            return None;
        }
        Some(own(plan, profile, placement))
    }
}

#[cfg(test)]
mod tests {
    use serde_json::{Value, json};

    use super::*;

    /// What of a CLI, and of where it ran, has its conversations kept with those of its run.
    #[test]
    fn a_cli_keeps_its_conversations_with_a_run_where_it_can_be_had_to() {
        let of = |more: Value| {
            let mut said = json!({
                "name": "x", "aliases": ["x"], "home_var": "X_HOME", "home_dir": ".x",
                "logs": [], "efforts": [],
            });
            let more = more.as_object().unwrap().clone();
            said.as_object_mut().unwrap().extend(more);
            serde_json::from_value::<Profile>(said).unwrap()
        };
        let logs = json!(["sessions/*.jsonl"]);
        // Here, for work here, on a machine that supervises and on one that does not; for work
        // elsewhere, where it is not known yet where it runs, here, and on the machine of its work.
        for (more, kept) in [
            (json!({}), [false; 5]),
            (json!({"logs": logs}), [false, false, false, false, true]),
            (
                json!({"sessions": ["sessions"]}),
                [true, false, true, true, false],
            ),
            (
                json!({"sessions": ["sessions"], "logs": logs}),
                [true, false, true, true, true],
            ),
            (json!({"sessions": ["sessions"], "told": true}), [true; 5]),
            (
                json!({"sessions": ["sessions"], "lodges": "skills"}),
                [true, true, true, true, false],
            ),
            (
                json!({"sessions": ["own/sessions"], "lodges": "skills"}),
                [true, false, true, true, false],
            ),
        ] {
            let profile = of(more.clone());
            let found = [
                is_kept(&profile, (false, ""), true),
                is_kept(&profile, (false, ""), false),
                is_kept(&profile, (true, ""), false),
                is_kept(&profile, (true, "local"), false),
                is_kept(&profile, (true, "env"), false),
            ];
            assert_eq!(found, kept, "{more}");
        }
    }
}

//! What the harness drivers say of their CLIs, and what is asked of them that is of no session.

use std::collections::{HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use futures_util::future::join_all;
use hmz_wire::harness::{
    Account, AccountCheckParams, AccountCheckResult, DriverInfo, ErrorKind, InstallCheckParams,
    InstallCheckResult, Model, ModelsListParams, ModelsListResult, Profile, method,
};
use tokio::sync::Mutex as Slot;
use tokio::time::Instant;

use super::known::{Harness, Known, Source};
use super::profile::{UNSAID, program};
use crate::lifecycle::logs;
use crate::places::Places;
use crate::plugins::drivers::{Drivers as Pool, Stamp};
use crate::plugins::python;
use crate::seam::Failure;
use crate::session::lock;

/// How long what a driver says is installed is taken as so.
const INSTALLED: Duration = Duration::from_secs(10);
/// How long a CLI is given to say what it runs: a coding agent starts up for it.
const LISTING: Duration = Duration::from_secs(200);
/// How long a driver is given for what it answers out of itself.
const ANSWERING: Duration = Duration::from_secs(60);

/// A harness, and what its driver says it is: None for one whose driver cannot be used.
#[derive(Debug, Clone)]
pub struct Told {
    pub harness: Harness,
    pub info: Option<Arc<DriverInfo>>,
}

impl Told {
    pub fn id(&self) -> &str {
        &self.harness.id
    }

    pub fn profile(&self) -> Option<&Profile> {
        self.info.as_ref().map(|one| &one.profile)
    }
}

/// What the driver of a package said is installed, by the workspace it was asked of, and when.
type Checked = Option<(Stamp, HashMap<String, (Instant, InstallCheckResult)>)>;

pub struct Drivers {
    places: Places,
    pool: Pool,
    installed: Mutex<HashMap<PathBuf, Arc<Slot<Checked>>>>,
    logged: Mutex<HashSet<String>>,
}

impl Drivers {
    /// Asks in the processes of `pool`, which whoever else asks of them shares.
    pub fn new(places: Places, pool: Pool) -> Arc<Self> {
        Arc::new(Self {
            places,
            pool,
            installed: Mutex::default(),
            logged: Mutex::default(),
        })
    }

    /// Says a line in the log, once.
    fn logs(&self, line: String) {
        let mut logged = lock(&self.logged);
        if !logged.contains(&line) {
            logs(&line);
            logged.insert(line);
        }
    }

    /// A harness as the package it is driven by says it is.
    pub async fn tell(&self, harness: &Harness) -> Result<Told, Failure> {
        let nearest = match &harness.source {
            Source::Driver(nearest) => nearest,
            Source::Added(_) => {
                return Ok(Told {
                    harness: harness.clone(),
                    info: Some(Arc::new(added(&harness.id))),
                });
            }
        };
        let python = tokio::task::spawn_blocking(python).await;
        let python = python.unwrap_or_else(|why| Err(why.to_string()));
        let driven = self
            .pool
            .first(&self.places, nearest, &harness.behind, &python);
        let (one, said) = driven.await;
        let info = said.map_err(|why| {
            let id = &harness.id;
            self.logs(format!("the harness driver {id} cannot be used: {why}"));
            Failure::new(ErrorKind::HarnessUnrecoverable.as_str(), why.to_string())
        })?;
        Ok(Told {
            harness: Harness {
                id: harness.id.clone(),
                source: Source::Driver(Box::new(one.clone())),
                behind: Vec::new(),
            },
            info: Some(info),
        })
    }

    /// Every harness, with what its driver says of it, in order.
    pub async fn told(&self, known: &Known) -> Vec<Told> {
        let all = known.iter().map(async |one| {
            let told = self.tell(one).await;
            told.unwrap_or_else(|_| Told {
                harness: one.clone(),
                info: None,
            })
        });
        join_all(all).await
    }

    /// Whether the program of a harness is on this machine, or it starts none.
    pub fn is_here(&self, one: &Told) -> bool {
        match (&one.harness.source, &one.info) {
            (Source::Added(command), _) => command.first().is_some_and(|one| here(one)),
            (Source::Driver(_), None) => false,
            (Source::Driver(_), Some(info)) => {
                info.install.as_ref().is_some_and(|one| one.programless) || here(one.id())
            }
        }
    }

    /// Whether the program of a harness is on this machine, and all its driver needs with it.
    pub async fn installed(&self, one: &Told) -> bool {
        self.is_here(one)
            && self
                .install(one, Path::new("/"))
                .await
                .is_none_or(|one| one.installed)
    }

    /// What the driver of a harness says there is of what it needs beside its program, and
    /// whether it may be chosen in a workspace by nobody. None for one that needs nothing more. One
    /// that fails to say, twice, is as it last said, and has nothing where it never did.
    pub async fn install(&self, one: &Told, workspace: &Path) -> Option<InstallCheckResult> {
        self.install_within(one, workspace, ANSWERING).await
    }

    async fn install_within(
        &self,
        one: &Told,
        workspace: &Path,
        patience: Duration,
    ) -> Option<InstallCheckResult> {
        let Source::Driver(driver) = &one.harness.source else {
            return None;
        };
        one.info.as_ref()?.install.as_ref()?;
        let plugin = &driver.plugin;
        let workspace = workspace.to_string_lossy().into_owned();
        let slot = lock(&self.installed)
            .entry(plugin.root.clone())
            .or_default()
            .clone();
        let mut held = slot.lock().await;
        let now = Stamp::of(&plugin.root);
        let (_, held) = match &mut *held {
            Some(held) if held.0 == now => held,
            held => held.insert((now, HashMap::new())),
        };
        if let Some((at, said)) = held.get(&workspace)
            && at.elapsed() < INSTALLED
        {
            return Some(said.clone());
        }
        let params = InstallCheckParams {
            workspace: workspace.clone(),
        };
        let asks = || {
            self.pool
                .call::<InstallCheckResult>(plugin, method::INSTALL_CHECK, &params, patience)
        };
        let mut said = asks().await;
        if let Err(why) = &said {
            let id = one.id();
            self.logs(format!(
                "the harness driver {id} did not say what is installed: {why}"
            ));
            self.pool.renews(plugin).await;
            said = asks().await;
        }
        if let Ok(said) = said {
            held.insert(workspace, (Instant::now(), said.clone()));
            return Some(said);
        }
        if let Some((_, said)) = held.get(&workspace) {
            return Some(said.clone());
        }
        // Of another workspace, it says nothing of this one.
        let last = held.values().max_by_key(|(at, _)| *at);
        let (installed, missing) = last.map_or((false, String::new()), |(_, said)| {
            (said.installed, said.missing.clone())
        });
        Some(InstallCheckResult {
            installed,
            missing,
            ready: false,
        })
    }

    /// Whether a turn runs under an account, as the driver says: false where it cannot say.
    pub async fn usable(&self, one: &Told, account: Account) -> bool {
        let Some(info) = &one.info else { return false };
        let (Source::Driver(driver), Some(_)) = (&one.harness.source, &info.accounts) else {
            return true;
        };
        let params = AccountCheckParams { account };
        let said = self.pool.call::<AccountCheckResult>(
            &driver.plugin,
            method::ACCOUNT_CHECK,
            &params,
            ANSWERING,
        );
        said.await.is_ok_and(|one| one.usable)
    }

    /// The models a harness runs as an account, or the machine's own for None. None for an
    /// endpoint that did not answer, where there is an answer of it `kept` already.
    pub async fn models(
        &self,
        one: &Told,
        account: Option<Account>,
        kept: bool,
    ) -> Result<Option<Vec<Model>>, Failure> {
        let listed = one.info.as_ref().and_then(|info| info.models.as_ref());
        let (Source::Driver(driver), Some(_)) = (&one.harness.source, listed) else {
            let why = format!("{} has no way of being asked what it runs", one.id());
            return Err(Failure::new("UnsupportedOperation", why));
        };
        let params = ModelsListParams {
            account,
            kept: kept.then_some(true),
        };
        let said = self.pool.call::<ModelsListResult>(
            &driver.plugin,
            method::MODELS_LIST,
            &params,
            LISTING,
        );
        Ok(said.await?.models)
    }
}

fn here(command: &str) -> bool {
    program(command).is_some()
}

/// What is known of a CLI added by hand: the protocol it speaks, and nothing of its models,
/// its accounts or its efforts.
fn added(name: &str) -> DriverInfo {
    DriverInfo {
        profile: Profile {
            name: name.to_owned(),
            aliases: vec![name.to_owned()],
            efforts: vec![UNSAID.to_owned()],
            resumes: Some(true),
            forks: Some(true),
            ..Profile::default()
        },
        models: None,
        accounts: None,
        mirror: None,
        adoption: None,
        tally: None,
        install: None,
        traces: false,
        skills: false,
    }
}

#[cfg(test)]
mod tests {
    use hmz_wire::harness::Installing;

    use super::*;

    fn answers(installed: bool, ready: bool) -> Option<InstallCheckResult> {
        let missing = if installed { "" } else { "it" };
        Some(InstallCheckResult {
            installed,
            missing: missing.to_owned(),
            ready,
        })
    }

    /// REQ-DAEMON-016 (A driver that does not answer): a driver that fails to say what it needs is
    /// asked once more in a fresh process, and that it failed is no answer to keep.
    #[tokio::test]
    async fn a_driver_that_fails_to_say_what_it_needs_is_asked_again() {
        let home = tempfile::tempdir().unwrap();
        let places = Places::under(home.path());
        let at = places.data.join("harnessdrivers/one");
        std::fs::create_dir_all(&at).unwrap();
        let double = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/doubles/told");
        let program = "harness_driver.py";
        std::fs::copy(double.join(program), at.join(program)).unwrap();
        let manifest = "format = \"1\"\ntype = \"harness-driver\"\nid = \"one\"\nname = \"one\"\n\n\
                        [exec]\ncommand = [\"python3\", \"harness_driver.py\"]\n";
        std::fs::write(at.join("hmz.toml"), manifest).unwrap();
        let install = Some(Installing {
            requirement: "it".to_owned(),
            programless: true,
        });
        let info = DriverInfo {
            install,
            ..added("one")
        };
        std::fs::write(at.join("info.json"), serde_json::to_string(&info).unwrap()).unwrap();
        let fails = |all: &str| std::fs::write(at.join("fails.json"), all).unwrap();
        let asked = || {
            let heard = std::fs::read_to_string(at.join("heard.jsonl")).unwrap();
            ["driver.hello", "install.check"].map(|one| heard.matches(one).count())
        };
        let drivers = Drivers::new(places.clone(), Pool::own());
        let known = Known::read(&places);
        let one = &drivers.told(&known).await[0];
        let (mine, other) = (Path::new("/mine"), Path::new("/other"));
        let soon = Duration::from_secs(5);

        // One no answer was ever had of is not installed, which is not kept.
        fails(r#"["die", "refuse"]"#);
        let none = drivers.install(one, mine).await.unwrap();
        assert!(!none.installed && !none.ready);
        assert_eq!(asked(), [2, 2]);
        fails(r#"["refuse"]"#);
        assert_eq!(drivers.install(one, mine).await, answers(true, true));
        assert_eq!(asked(), [3, 4]);

        // What it said last holds where it fails twice, and is asked again all the same.
        tokio::time::pause();
        tokio::time::advance(INSTALLED).await;
        tokio::time::resume();
        std::fs::write(at.join("missing"), "").unwrap();
        fails(r#"["hang", "die"]"#);
        let said = drivers.install_within(one, mine, soon).await;
        assert_eq!(said, answers(true, true));
        fails(r#"["die", "die"]"#);
        assert_eq!(drivers.install(one, other).await, answers(true, false));
        for of in [mine, other] {
            assert_eq!(drivers.install(one, of).await, answers(false, false));
        }
        drivers.pool.close().await;
    }
}

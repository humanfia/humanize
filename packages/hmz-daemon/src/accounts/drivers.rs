//! What the harness drivers say of their CLIs, and what is asked of them that is of no session.

use std::collections::{HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use crate::wire::harness::{
    Account, AccountCheckParams, AccountCheckResult, DriverInfo, ErrorKind, InstallCheckParams,
    InstallCheckResult, Model, ModelsListParams, ModelsListResult, Profile, method,
};
use futures_util::future::join_all;
use tokio::sync::Mutex as Slot;
use tokio::time::Instant;

use super::known::{Harness, Known, Source};
use super::profile::{added, program};
use crate::lifecycle::logs;
use crate::places::Places;
use crate::plugins::drivers::{Drivers as Pool, Stamp};
use crate::plugins::{Unusable, Wanted, python};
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
    /// Whether there is none only because the driver is still getting ready.
    pub pending: bool,
    /// Whether there may be one the next time it is asked: it is getting ready, what it depends on
    /// is to be installed first, or its process went, where one that will not load never says.
    pub passing: bool,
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

    /// A harness as the package it is driven by, and what that says it is.
    async fn asked(&self, harness: &Harness) -> (Harness, Result<Arc<DriverInfo>, Unusable>) {
        let nearest = match &harness.source {
            Source::Driver(nearest) => nearest,
            Source::Added(_) => return (harness.clone(), Ok(Arc::new(added(&harness.id)))),
        };
        let python = tokio::task::spawn_blocking(python).await;
        let python = python.unwrap_or_else(|why| Err(why.to_string()));
        let driven = self.pool.first(
            &self.places,
            nearest,
            &harness.behind,
            &python,
            Wanted::Known,
        );
        let (one, said) = driven.await;
        if let Err(why) = &said {
            let id = &harness.id;
            self.logs(format!("the harness driver {id} cannot be used: {why}"));
            return (harness.clone(), said);
        }
        let harness = Harness {
            id: harness.id.clone(),
            source: Source::Driver(Box::new(one.clone())),
            behind: Vec::new(),
        };
        (harness, said)
    }

    /// A harness as the package it is driven by says it is, or why that does not say.
    pub async fn tell(&self, harness: &Harness) -> Result<Told, Failure> {
        let (harness, said) = self.asked(harness).await;
        let info = said.map_err(|why| match why {
            Unusable::Pending(_) => unready(&harness.id),
            why => {
                let kind = if why.passes() {
                    ErrorKind::HarnessDropped
                } else {
                    ErrorKind::HarnessUnrecoverable
                };
                Failure::new(kind.as_str(), why.to_string())
            }
        })?;
        Ok(Told {
            harness,
            info: Some(info),
            pending: false,
            passing: false,
        })
    }

    /// Every harness, with what its driver says of it, in order.
    pub async fn told(&self, known: &Known) -> Vec<Told> {
        let all = known.iter().map(async |one| {
            let (harness, said) = self.asked(one).await;
            let why = said.as_ref().err();
            Told {
                harness,
                pending: matches!(why, Some(Unusable::Pending(_))),
                passing: why.is_some_and(Unusable::passes),
                info: said.ok(),
            }
        });
        join_all(all).await
    }

    /// Whether the program of a harness is on this machine, or it starts none. Of one whose driver
    /// is still getting ready, that it starts none is not known yet.
    pub fn is_here(&self, one: &Told) -> bool {
        match (&one.harness.source, &one.info) {
            (Source::Added(command), _) => command.first().is_some_and(|one| here(one)),
            (Source::Driver(_), None) => one.pending && here(one.id()),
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

    /// Whether a turn runs under an account, as the driver says: nothing is against one whose
    /// driver has not said what it is.
    pub async fn usable(&self, one: &Told, account: Account) -> bool {
        let Some(info) = &one.info else { return true };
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
        if one.pending {
            return Err(unready(one.id()));
        }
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

fn unready(id: &str) -> Failure {
    let why = format!("The driver {id} is still getting ready.");
    Failure::new(ErrorKind::HarnessDropped.as_str(), why)
}

fn here(command: &str) -> bool {
    program(command).is_some()
}

#[cfg(test)]
mod tests;

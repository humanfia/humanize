//! What the harness drivers say of their CLIs, and what is asked of them that is of no session.
//!
//! Each driver's process is started the first time it is asked anything, and all are let go of
//! once nothing has been asked for a while.

use std::collections::{HashMap, HashSet};
use std::os::unix::fs::MetadataExt;
use std::path::Path;
use std::sync::{Arc, Mutex, OnceLock, Weak};
use std::time::{Duration, SystemTime};

use futures_util::future::join_all;
use hmz_wire::harness::{
    Account, AccountCheckParams, AccountCheckResult, DriverInfo, ErrorKind, InstallCheckParams,
    InstallCheckResult, Model, ModelsListParams, ModelsListResult, Nothing, Owner, Profile, method,
};
use serde::Serialize;
use serde::de::DeserializeOwned;
use tokio::sync::{Mutex as Slot, OwnedRwLockReadGuard, RwLock, Semaphore, watch};
use tokio::time::Instant;

use super::known::{Harness, Known, Source};
use super::profile::{added, program};
use crate::harness::{Harnesses, Means};
use crate::lifecycle::logs;
use crate::places::Places;
use crate::plugins::site::is_uninstalled;
use crate::plugins::{DiscoveredPlugin, Python, python};
use crate::seam::Failure;
use crate::seam::reach::Clock;
use crate::session::lock;
use crate::store::secrets::utc_stamp;

/// How many drivers are started at once: until each has said hello.
const AT_ONCE: usize = 4;
/// How long the processes are kept after the last question.
const IDLE: Duration = Duration::from_secs(60);
/// How long one that could not say what it is is not asked again.
const FAILED: Duration = Duration::from_secs(10);
/// How long what a driver says is installed is taken as so.
const INSTALLED: Duration = Duration::from_secs(10);
/// How long a CLI is given to say what it runs: a coding agent starts up for it.
const LISTING: Duration = Duration::from_secs(200);
/// How long a driver is given to say what it is, which may install what it depends on first: wheels
/// of a few hundred megabytes over a slow link.
const PREPARING: Duration = Duration::from_secs(900);
/// How long a driver is given for what it answers out of itself, and whoever asks what one is waits
/// for it to say so.
const ANSWERING: Duration = Duration::from_secs(60);

/// A harness, and what its driver says it is: None for one whose driver cannot be used.
#[derive(Debug, Clone)]
pub struct Told {
    pub harness: Harness,
    pub info: Option<Arc<DriverInfo>>,
    /// Whether there is none only because the driver is still getting ready.
    pub pending: bool,
    /// Whether there may be one the next time it is asked: it is getting ready, or failed in a way
    /// that passes, where one that will not load never says.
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

/// What a package was as it was asked: another is asked anew.
type Stamp = (std::path::PathBuf, Option<u64>, Option<SystemTime>);

/// What a driver said it is, and when: None while it has not.
type Said = Option<(std::time::Instant, Result<Arc<DriverInfo>, Unsaid>)>;

/// Why a driver did not say what it is, and whether it may the next time.
#[derive(Debug, Clone)]
struct Unsaid {
    why: Failure,
    passes: bool,
}

/// The asking of a driver what it is.
#[derive(Clone)]
struct Telling {
    /// Since when it is started, once it was its turn.
    began: watch::Receiver<Option<std::time::Instant>>,
    said: watch::Receiver<Said>,
}

#[derive(Default)]
struct Held {
    /// Of which package it was asked, and where what it says is put once it does.
    said: Option<(Stamp, Telling)>,
    /// What it needs beside its program, by the workspace it was asked of.
    installs: HashMap<String, (Instant, InstallCheckResult)>,
}

/// The processes questions are asked of now.
struct Processes {
    held: Arc<Harnesses>,
    /// Read by each question for as long as it takes, so that they do not end under one. Only
    /// those let go of are waited for to be written, so that one of these is read at once.
    used: Arc<RwLock<()>>,
}

impl Processes {
    fn new(places: &Places, owner: &Owner) -> Self {
        Self {
            held: Harnesses::new(places.clone(), owner.clone(), Means::default()),
            used: Arc::default(),
        }
    }

    fn uses(&self) -> (Arc<Harnesses>, OwnedRwLockReadGuard<()>) {
        let used = self.used.clone().try_read_owned();
        (self.held.clone(), used.expect("none waits to end these"))
    }
}

/// Finds the Python that drivers run on.
type Pythons = fn() -> Result<Python, String>;

pub struct Drivers {
    places: Places,
    owner: Owner,
    processes: Mutex<Processes>,
    /// The processes turns are taken in, where this one takes any: asked in place of its own.
    lent: OnceLock<Weak<Harnesses>>,
    held: Mutex<HashMap<String, Arc<Slot<Held>>>>,
    asked: Mutex<Instant>,
    /// Whether something waits to let the processes go.
    reaping: Mutex<bool>,
    logged: Mutex<HashSet<String>>,
    /// Held while a driver is started to say what it is.
    starting: Semaphore,
    /// What a driver is given to say what it is, and to be asked again, is told by.
    clock: Arc<dyn Clock>,
    python: Pythons,
    own: Weak<Self>,
}

impl Drivers {
    pub fn over(places: Places, clock: Arc<dyn Clock>) -> Arc<Self> {
        Self::on(places, clock, python)
    }

    fn on(places: Places, clock: Arc<dyn Clock>, python: Pythons) -> Arc<Self> {
        let owner = Owner {
            pid: std::process::id().into(),
            started: utc_stamp(),
            run: None,
        };
        Arc::new_cyclic(|own| Self {
            processes: Mutex::new(Processes::new(&places, &owner)),
            lent: OnceLock::new(),
            places,
            owner,
            held: Mutex::default(),
            asked: Mutex::new(Instant::now()),
            reaping: Mutex::default(),
            logged: Mutex::default(),
            starting: Semaphore::new(AT_ONCE),
            clock,
            python,
            own: own.clone(),
        })
    }

    /// Has all that is asked from now on asked in the processes that take turns here, so that there
    /// is one of each driver.
    pub fn lent(&self, by: &Arc<Harnesses>) {
        let _ = self.lent.set(Arc::downgrade(by));
    }

    /// The processes to ask in, and what keeps those of its own from ending meanwhile.
    fn processes(&self) -> (Arc<Harnesses>, Option<OwnedRwLockReadGuard<()>>) {
        if let Some(lent) = self.lent.get().and_then(Weak::upgrade) {
            return (lent, None);
        }
        let (processes, used) = lock(&self.processes).uses();
        self.reaps();
        (processes, Some(used))
    }

    async fn ask<T: DeserializeOwned>(
        &self,
        plugin: &DiscoveredPlugin,
        method: &'static str,
        params: &impl Serialize,
        patience: Duration,
    ) -> Result<T, Failure> {
        let (processes, used) = self.processes();
        let asking = processes.ask(plugin, method, params);
        let answer = within(&*self.clock, patience, asking).await;
        if used.is_some() {
            *lock(&self.asked) = Instant::now();
        }
        drop(used);
        answer.unwrap_or_else(|| {
            let why = format!("it did not answer in {}s", patience.as_secs());
            Err(Failure::new("HarnessDropped", why))
        })
    }

    /// Sees that the processes are let go of once nothing has been asked for a while.
    fn reaps(&self) {
        if std::mem::replace(&mut *lock(&self.reaping), true) {
            return;
        }
        let own = self.own.clone();
        tokio::spawn(async move {
            loop {
                tokio::time::sleep(IDLE).await;
                let Some(this) = own.upgrade() else { return };
                let mut processes = lock(&this.processes);
                let idle = processes.used.try_write().is_ok();
                if idle && lock(&this.asked).elapsed() >= IDLE {
                    *lock(&this.reaping) = false;
                    return this.renews(&mut processes);
                }
            }
        });
    }

    /// Lets go of the processes, each ending once what it was asked is answered.
    fn renews(&self, processes: &mut Processes) {
        let fresh = Processes::new(&self.places, &self.owner);
        let old = std::mem::replace(processes, fresh);
        tokio::spawn(async move {
            let _all = old.used.write().await;
            old.held.close().await;
        });
    }

    fn slot(&self, id: &str) -> Arc<Slot<Held>> {
        lock(&self.held).entry(id.to_owned()).or_default().clone()
    }

    /// What the driver of a harness says it is. Kept for as long as its package is as it was. One
    /// that is not ready to say is let get ready, and whoever asks next waits for the same answer.
    pub async fn info(&self, harness: &Harness) -> Result<Arc<DriverInfo>, Failure> {
        let said = self.said(harness).await.map_err(|one| one.why)?;
        said.ok_or_else(|| unready(&harness.id))
    }

    /// The same, or None for one that is still getting ready.
    async fn said(&self, harness: &Harness) -> Result<Option<Arc<DriverInfo>>, Unsaid> {
        let since = self.clock.now();
        let plugin = match &harness.source {
            Source::Driver(plugin) => plugin,
            Source::Added(_) => return Ok(Some(Arc::new(added(&harness.id)))),
        };
        // Not when its directory changed: a driver that keeps a file there changes it itself.
        let which = plugin.root.metadata().map(|one| one.ino()).ok();
        let manifest = plugin.root.join("hmz.toml").metadata();
        let written = manifest.and_then(|one| one.modified()).ok();
        let stamp = (plugin.root.clone(), which, written);
        let slot = self.slot(&harness.id);
        let Telling {
            mut began,
            mut said,
        } = {
            let mut held = slot.lock().await;
            let kept = held.said.as_ref().filter(|(was, _)| *was == stamp);
            match kept.filter(|(_, telling)| !self.failed(&telling.said)) {
                Some((_, telling)) => telling.clone(),
                None => {
                    // The process that runs is of the package as it was.
                    if held.said.as_ref().is_some_and(|(was, _)| *was != stamp) {
                        self.renews(&mut lock(&self.processes));
                        held.installs.clear();
                    }
                    let telling = self.tells(plugin, &harness.id);
                    held.said = Some((stamp, telling.clone()));
                    telling
                }
            }
        };
        // One is given its time from when it was its turn to be started.
        let patience = async {
            let turn = began.wait_for(Option::is_some).await;
            let turn = turn.ok().and_then(|at| *at);
            let until = turn.map_or(since, |at| at.max(since)) + ANSWERING;
            let left = until.saturating_duration_since(self.clock.now());
            self.clock.sleep(left).await;
        };
        tokio::select! {
            biased;
            said = said.wait_for(Option::is_some) => match said {
                Ok(said) => said.as_ref().expect("waited for").1.clone().map(Some),
                Err(_) => Ok(None),
            },
            () = patience => Ok(None),
        }
    }

    /// Whether a driver is to be asked again what it is, as it could not say a while ago.
    fn failed(&self, said: &watch::Receiver<Said>) -> bool {
        match &*said.borrow() {
            Some((at, said)) => said.is_err() && self.clock.now() >= *at + FAILED,
            None => said.has_changed().is_err(),
        }
    }

    /// Whether a driver has what it depends on to install first.
    async fn installs(&self, plugin: &DiscoveredPlugin) -> bool {
        if plugin.manifest.dependencies.is_empty() {
            return false;
        }
        let (places, plugin, python) = (self.places.clone(), plugin.clone(), self.python);
        let installs = tokio::task::spawn_blocking(move || {
            python().is_ok_and(|python| is_uninstalled(&places, &plugin, &python))
        });
        installs.await.unwrap_or(false)
    }

    /// Has a driver say what it is, whoever waits for that.
    fn tells(&self, plugin: &DiscoveredPlugin, id: &str) -> Telling {
        let (tells, said) = watch::channel(None);
        let (begins, began) = watch::channel(None);
        let own = self.own.upgrade().expect("held by whoever asks");
        let (plugin, id) = (plugin.clone(), id.to_owned());
        tokio::spawn(async move {
            // Before it is started, which may install that: where it could not, whoever else
            // installs the same may have by then.
            let installs = own.installs(&plugin).await;
            let started = {
                let _turn = own.starting.acquire().await;
                begins.send_replace(Some(own.clock.now()));
                let (processes, _used) = own.processes();
                processes.starts(&plugin).await
            };
            let said = async {
                started?;
                let params = Nothing {};
                own.ask::<DriverInfo>(&plugin, method::DRIVER_INFO, &params, PREPARING)
                    .await
            };
            let said = said.await.and_then(|info| {
                let name = &info.profile.name;
                if *name == id {
                    return Ok(Arc::new(info));
                }
                let why = format!("The driver {id} says it is {name}.");
                Err(Failure::new("HarnessUnrecoverable", why))
            });
            if let Err(why) = &said {
                let line = format!("the harness driver {id} cannot be used: {why}");
                if lock(&own.logged).insert(line.clone()) {
                    logs(&line);
                }
            }
            let said = said.map_err(|why| {
                let passes = installs || why.kind != ErrorKind::HarnessUnrecoverable.as_str();
                Unsaid { why, passes }
            });
            tells.send_replace(Some((own.clock.now(), said)));
        });
        Telling { began, said }
    }

    /// Every harness, with what its driver says of it, in order. All are waited for together, so
    /// that one that is not ready takes no time of another's.
    pub async fn told(&self, known: &Known) -> Vec<Told> {
        let own = self.own.upgrade().expect("held by whoever asks");
        join_all(known.iter().cloned().map(|one| told(own.clone(), one))).await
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
    /// whether it may be chosen in a workspace by nobody. None for one that needs nothing more;
    /// one that cannot say has nothing.
    pub async fn install(&self, one: &Told, workspace: &Path) -> Option<InstallCheckResult> {
        let Source::Driver(plugin) = &one.harness.source else {
            return None;
        };
        one.info.as_ref()?.install.as_ref()?;
        let workspace = workspace.to_string_lossy().into_owned();
        let slot = self.slot(one.id());
        let mut held = slot.lock().await;
        held.installs.retain(|_, (at, _)| at.elapsed() < INSTALLED);
        if let Some((_, said)) = held.installs.get(&workspace) {
            return Some(said.clone());
        }
        let params = InstallCheckParams {
            workspace: workspace.clone(),
        };
        let said = self.ask(plugin, method::INSTALL_CHECK, &params, ANSWERING);
        let said = said.await.unwrap_or_else(|_| InstallCheckResult {
            installed: false,
            missing: String::new(),
            ready: false,
        });
        held.installs
            .insert(workspace, (Instant::now(), said.clone()));
        Some(said)
    }

    /// Whether a turn runs under an account, as the driver says: nothing is against one whose
    /// driver has not said what it is.
    pub async fn usable(&self, one: &Told, account: Account) -> bool {
        let Some(info) = &one.info else { return true };
        let (Source::Driver(plugin), Some(_)) = (&one.harness.source, &info.accounts) else {
            return true;
        };
        let params = AccountCheckParams { account };
        let said =
            self.ask::<AccountCheckResult>(plugin, method::ACCOUNT_CHECK, &params, ANSWERING);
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
        let (Source::Driver(plugin), Some(_)) = (&one.harness.source, listed) else {
            let why = format!("{} has no way of being asked what it runs", one.id());
            return Err(Failure::new("UnsupportedOperation", why));
        };
        let params = ModelsListParams {
            account,
            kept: kept.then_some(true),
        };
        let said = self.ask::<ModelsListResult>(plugin, method::MODELS_LIST, &params, LISTING);
        Ok(said.await?.models)
    }
}

async fn told(drivers: Arc<Drivers>, harness: Harness) -> Told {
    let said = drivers.said(&harness).await;
    let passing = match &said {
        Ok(said) => said.is_none(),
        Err(one) => one.passes,
    };
    Told {
        harness,
        pending: matches!(said, Ok(None)),
        passing,
        info: said.ok().flatten(),
    }
}

fn unready(id: &str) -> Failure {
    let why = format!("The driver {id} is still getting ready.");
    Failure::new("HarnessDropped", why)
}

/// What comes of something in the time it is given, or None where that is over first.
async fn within<T>(
    clock: &dyn Clock,
    patience: Duration,
    waited: impl Future<Output = T>,
) -> Option<T> {
    tokio::select! {
        biased;
        came = waited => Some(came),
        () = clock.sleep(patience) => None,
    }
}

fn here(command: &str) -> bool {
    program(command).is_some()
}

#[cfg(test)]
mod tests;

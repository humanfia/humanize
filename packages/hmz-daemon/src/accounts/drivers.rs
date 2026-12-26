//! What the harness drivers say of their CLIs, and what is asked of them that is of no session.
//!
//! Each driver's process is started the first time it is asked anything, and all are let go of
//! once nothing has been asked for a while.

use std::collections::{HashMap, HashSet};
use std::os::unix::fs::MetadataExt;
use std::path::Path;
use std::sync::{Arc, Mutex, Weak};
use std::time::{Duration, SystemTime};

use futures_util::{StreamExt, stream};
use hmz_wire::harness::{
    Account, AccountCheckParams, AccountCheckResult, DriverInfo, InstallCheckParams,
    InstallCheckResult, Model, ModelsListParams, ModelsListResult, Nothing, Owner, Profile, method,
};
use serde::Serialize;
use serde::de::DeserializeOwned;
use tokio::sync::{Mutex as Slot, OwnedRwLockReadGuard, RwLock};
use tokio::time::Instant;

use super::known::{Harness, Known, Source};
use super::profile::{UNSAID, program};
use crate::harness::{Harnesses, Means};
use crate::lifecycle::logs;
use crate::places::Places;
use crate::plugins::DiscoveredPlugin;
use crate::seam::Failure;
use crate::session::lock;
use crate::store::secrets::utc_stamp;

/// How many drivers are started at once.
const AT_ONCE: usize = 4;
/// How long the processes are kept after the last question.
const IDLE: Duration = Duration::from_secs(60);
/// How long one that could not say what it is is not asked again.
const FAILED: Duration = Duration::from_secs(10);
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

/// What a package was as it was asked: another is asked anew.
type Stamp = (std::path::PathBuf, Option<u64>, Option<SystemTime>);

#[derive(Default)]
struct Held {
    said: Option<(Stamp, Instant, Result<Arc<DriverInfo>, Failure>)>,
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

pub struct Drivers {
    places: Places,
    owner: Owner,
    processes: Mutex<Processes>,
    held: Mutex<HashMap<String, Arc<Slot<Held>>>>,
    asked: Mutex<Instant>,
    /// Whether something waits to let the processes go.
    reaping: Mutex<bool>,
    logged: Mutex<HashSet<String>>,
    own: Weak<Self>,
}

impl Drivers {
    pub fn new(places: Places) -> Arc<Self> {
        let owner = Owner {
            pid: std::process::id().into(),
            started: utc_stamp(),
            run: None,
        };
        Arc::new_cyclic(|own| Self {
            processes: Mutex::new(Processes::new(&places, &owner)),
            places,
            owner,
            held: Mutex::default(),
            asked: Mutex::new(Instant::now()),
            reaping: Mutex::default(),
            logged: Mutex::default(),
            own: own.clone(),
        })
    }

    async fn ask<T: DeserializeOwned>(
        &self,
        plugin: &DiscoveredPlugin,
        method: &'static str,
        params: &impl Serialize,
        patience: Duration,
    ) -> Result<T, Failure> {
        let (processes, used) = lock(&self.processes).uses();
        self.reaps();
        let asking = processes.ask(plugin, method, params);
        let answer = tokio::time::timeout(patience, asking).await;
        *lock(&self.asked) = Instant::now();
        drop(used);
        answer.unwrap_or_else(|_| {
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

    /// What the driver of a harness says it is. Kept for as long as its package is as it was.
    pub async fn info(&self, harness: &Harness) -> Result<Arc<DriverInfo>, Failure> {
        let plugin = match &harness.source {
            Source::Driver(plugin) => plugin,
            Source::Added(_) => return Ok(Arc::new(added(&harness.id))),
        };
        // Not when its directory changed: a driver that keeps a file there changes it itself.
        let which = plugin.root.metadata().map(|one| one.ino()).ok();
        let manifest = plugin.root.join("hmz.toml").metadata();
        let written = manifest.and_then(|one| one.modified()).ok();
        let stamp = (plugin.root.clone(), which, written);
        let slot = self.slot(&harness.id);
        let mut held = slot.lock().await;
        if let Some((was, at, said)) = &held.said
            && *was == stamp
            && (said.is_ok() || at.elapsed() < FAILED)
        {
            return said.clone();
        }
        // The process that runs is of the package as it was.
        if held.said.as_ref().is_some_and(|(was, ..)| *was != stamp) {
            self.renews(&mut lock(&self.processes));
            held.installs.clear();
        }
        let params = Nothing {};
        let said = self.ask::<DriverInfo>(plugin, method::DRIVER_INFO, &params, ANSWERING);
        let said = said.await.and_then(|info| {
            let name = &info.profile.name;
            if *name == harness.id {
                return Ok(Arc::new(info));
            }
            let why = format!("The driver {} says it is {name}.", harness.id);
            Err(Failure::new("HarnessUnrecoverable", why))
        });
        if let Err(why) = &said {
            let line = format!("the harness driver {} cannot be used: {why}", harness.id);
            if lock(&self.logged).insert(line.clone()) {
                logs(format_args!("{line}"));
            }
        }
        held.said = Some((stamp, Instant::now(), said.clone()));
        said
    }

    /// Every harness, with what its driver says of it, in order.
    pub async fn told(&self, known: &Known) -> Vec<Told> {
        let own = self.own.upgrade().expect("held by whoever asks");
        let all: Vec<_> = known
            .iter()
            .cloned()
            .map(|one| tells(own.clone(), one))
            .collect();
        stream::iter(all).buffered(AT_ONCE).collect().await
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

    /// Whether a turn runs under an account, as the driver says: false where it cannot say.
    pub async fn usable(&self, one: &Told, account: Account) -> bool {
        let Some(info) = &one.info else { return false };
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

async fn tells(drivers: Arc<Drivers>, harness: Harness) -> Told {
    let info = drivers.info(&harness).await.ok();
    Told { harness, info }
}

fn here(command: &str) -> bool {
    program(command).is_some()
}

/// What is known of a CLI added by hand: the protocol it speaks, and nothing of its models,
/// its accounts or its efforts.
pub fn added(name: &str) -> DriverInfo {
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

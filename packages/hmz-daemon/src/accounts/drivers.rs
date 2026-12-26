//! What the harness drivers say of their CLIs, and what is asked of them that is of no session.
//!
//! Each driver's process is started the first time it is asked anything, and all are let go of
//! once nothing has been asked for a while.

use std::collections::{HashMap, HashSet};
use std::os::unix::fs::MetadataExt;
use std::path::Path;
use std::sync::{Arc, Mutex, OnceLock, Weak};
use std::time::{Duration, SystemTime};

use futures_util::{StreamExt, stream};
use hmz_wire::harness::{
    Account, AccountCheckParams, AccountCheckResult, DriverInfo, InstallCheckParams,
    InstallCheckResult, Model, ModelsListParams, ModelsListResult, Nothing, Owner, Profile, method,
};
use serde::Serialize;
use serde::de::DeserializeOwned;
use tokio::sync::{Mutex as Slot, OwnedRwLockReadGuard, RwLock, watch};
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
type Said = Option<(Instant, Result<Arc<DriverInfo>, Failure>)>;

#[derive(Default)]
struct Held {
    /// Of which package it was asked, and where what it says is put once it does.
    said: Option<(Stamp, watch::Receiver<Said>)>,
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
    /// The processes turns are taken in, where this one takes any: asked in place of its own.
    lent: OnceLock<Weak<Harnesses>>,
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
            lent: OnceLock::new(),
            places,
            owner,
            held: Mutex::default(),
            asked: Mutex::new(Instant::now()),
            reaping: Mutex::default(),
            logged: Mutex::default(),
            own: own.clone(),
        })
    }

    /// Has all that is asked from now on asked in the processes that take turns here, so that there
    /// is one of each driver.
    pub fn lent(&self, by: &Arc<Harnesses>) {
        let _ = self.lent.set(Arc::downgrade(by));
    }

    async fn ask<T: DeserializeOwned>(
        &self,
        plugin: &DiscoveredPlugin,
        method: &'static str,
        params: &impl Serialize,
        patience: Duration,
    ) -> Result<T, Failure> {
        let asked = async |of: &Harnesses| {
            let asking = of.ask(plugin, method, params);
            tokio::time::timeout(patience, asking).await
        };
        let answer = if let Some(lent) = self.lent.get().and_then(Weak::upgrade) {
            asked(&lent).await
        } else {
            let (processes, used) = lock(&self.processes).uses();
            self.reaps();
            let answer = asked(&processes).await;
            *lock(&self.asked) = Instant::now();
            drop(used);
            answer
        };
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

    /// What the driver of a harness says it is. Kept for as long as its package is as it was. One
    /// that is not ready to say is let get ready, and whoever asks next waits for the same answer.
    pub async fn info(&self, harness: &Harness) -> Result<Arc<DriverInfo>, Failure> {
        self.info_within(harness, ANSWERING).await
    }

    async fn info_within(
        &self,
        harness: &Harness,
        patience: Duration,
    ) -> Result<Arc<DriverInfo>, Failure> {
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
        let mut said = {
            let mut held = slot.lock().await;
            let kept = held.said.as_ref().filter(|(was, _)| *was == stamp);
            match kept.filter(|(_, said)| !failed(said)) {
                Some((_, said)) => said.clone(),
                None => {
                    // The process that runs is of the package as it was.
                    if held.said.as_ref().is_some_and(|(was, _)| *was != stamp) {
                        self.renews(&mut lock(&self.processes));
                        held.installs.clear();
                    }
                    let said = self.tells(plugin, &harness.id);
                    held.said = Some((stamp, said.clone()));
                    said
                }
            }
        };
        let waited = tokio::time::timeout(patience, said.wait_for(Option::is_some)).await;
        let not_yet = || {
            let why = format!("The driver {} is still getting ready.", harness.id);
            Failure::new("HarnessDropped", why)
        };
        match waited {
            Ok(Ok(said)) => said.as_ref().expect("waited for").1.clone(),
            Ok(Err(_)) | Err(_) => Err(not_yet()),
        }
    }

    /// Has a driver say what it is, whoever waits for that.
    fn tells(&self, plugin: &DiscoveredPlugin, id: &str) -> watch::Receiver<Said> {
        let (tells, said) = watch::channel(None);
        let own = self.own.upgrade().expect("held by whoever asks");
        let (plugin, id) = (plugin.clone(), id.to_owned());
        tokio::spawn(async move {
            let params = Nothing {};
            let said = own.ask::<DriverInfo>(&plugin, method::DRIVER_INFO, &params, PREPARING);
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
            tells.send_replace(Some((Instant::now(), said)));
        });
        said
    }

    /// Every harness, with what its driver says of it, in order.
    pub async fn told(&self, known: &Known) -> Vec<Told> {
        let own = self.own.upgrade().expect("held by whoever asks");
        let all: Vec<_> = known
            .iter()
            .cloned()
            .map(|one| told(own.clone(), one))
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

/// Whether a driver is to be asked again what it is, as it could not say a while ago.
fn failed(said: &watch::Receiver<Said>) -> bool {
    match &*said.borrow() {
        Some((at, said)) => said.is_err() && at.elapsed() >= FAILED,
        None => said.has_changed().is_err(),
    }
}

async fn told(drivers: Arc<Drivers>, harness: Harness) -> Told {
    let info = drivers.info(&harness).await.ok();
    Told { harness, info }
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
    use super::*;

    const WITHIN: Duration = Duration::from_secs(30);

    /// One that installs what it needs first is not ready meanwhile, and is not asked twice.
    #[tokio::test]
    async fn a_driver_that_takes_its_time_is_waited_for() {
        let home = tempfile::tempdir().unwrap();
        let places = Places::under(home.path());
        let at = places.data.join("harnessdrivers/slow");
        std::fs::create_dir_all(&at).unwrap();
        let double = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/doubles/told");
        std::fs::copy(
            double.join("harness_driver.py"),
            at.join("harness_driver.py"),
        )
        .unwrap();
        let manifest = "format = \"1\"\ntype = \"harness-driver\"\nid = \"slow\"\nname = \"slow\"\n\n\
                        [exec]\ncommand = [\"python3\", \"harness_driver.py\"]\n";
        std::fs::write(at.join("hmz.toml"), manifest).unwrap();
        let info = serde_json::to_string(&added("slow")).unwrap();
        std::fs::write(at.join("info.json"), info).unwrap();
        std::fs::write(at.join("info.wait"), "").unwrap();

        let drivers = Drivers::new(places.clone());
        let known = Known::read(&places);
        let slow = known.named("slow").unwrap();
        let soon = Duration::from_millis(300);
        for _ in 0..2 {
            let why = drivers.info_within(slow, soon).await.unwrap_err();
            assert_eq!(why.message, "The driver slow is still getting ready.");
        }
        std::fs::remove_file(at.join("info.wait")).unwrap();
        let said = drivers.info_within(slow, WITHIN).await.unwrap();
        assert_eq!(said.profile.name, "slow");
        let heard = std::fs::read_to_string(at.join("heard.jsonl")).unwrap();
        assert_eq!(heard.matches("driver.info").count(), 1);
    }
}

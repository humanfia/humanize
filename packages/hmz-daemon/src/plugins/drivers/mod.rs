//! The driver processes this daemon asks things of, one to a package, whoever asks.

mod files;
mod telling;
#[cfg(test)]
mod tests;

use std::collections::{HashMap, HashSet};
use std::ops::Deref;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicU64, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex, OnceLock};
use std::time::{Duration, SystemTime};

use crate::wire::harness::{DriverInfo, ErrorKind, Owner, method};
use crate::wire::peer::CallError;
use crate::wire::{Call, Fault, Serve};
use serde::Serialize;
use serde::de::DeserializeOwned;
use serde_json::{Value, json};
use tokio::runtime::Handle;
use tokio::sync::Semaphore;
use tokio_util::sync::CancellationToken;

pub(crate) use files::{Files, files, stamp};
use telling::{Answer, Telling};

use super::finding::Driver;
use super::{DiscoveredPlugin, Kind, Process};
use crate::api::{DaemonApp, Part};
use crate::catalog::manifest::FILE;
use crate::catalog::program::{ENDING, GIVEN_UP};
use crate::coganchor::{CogAnchorClient, Kind as Asker};
use crate::harness::{Driving, Owning};
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::reach::Controller;
use crate::session::lock;
use crate::store::secrets::utc_stamp;

/// How long a process is given to say hello to an install.
const HELLO: Duration = Duration::from_secs(60);
/// How long installing what a driver depends on is given: wheels of a few hundred megabytes over
/// a slow link. One asked what it is may install that first.
pub(super) const PREPARING: Duration = Duration::from_secs(900);
/// How long one that was told to give a call up is given to answer it.
const GIVING_UP: Duration = Duration::from_secs(5);
/// How long a process nobody uses any more is kept: whoever goes on with an agent mostly does within
/// that, and finds it running.
pub(crate) const IDLE: Duration = Duration::from_secs(60);
/// How long one that was only asked what it is is kept. What it said is known from then on, so only
/// what a page asks next of the harness it shows, its accounts and models, finds it running: a list
/// of all of them would otherwise keep a process of each for as long as one in use.
const KNOWN: Duration = Duration::from_secs(5);
/// How many drivers are loaded at once: as many as there are cores, within these, as each is a
/// process with memory of its own.
const LOADING: (usize, usize) = (4, 8);

/// What the process that prepares an env driver asks of its owner: nothing.
struct Nothing;

impl Serve for Nothing {
    fn serve(&self, call: Call) {
        if call.id.is_some() {
            let why = format!("There is no method {}.", call.method);
            call.fail(Fault::of(-32601, "MethodNotFound", why));
        }
    }
}

/// The processes of the harness drivers in use, one to a package, whoever in this process asks.
#[derive(Clone)]
pub struct Drivers(Arc<Pool>);

struct Pool {
    places: Places,
    owner: Owner,
    /// What the programs of a driver that has its owner start them are started by.
    controller: OnceLock<Arc<dyn Controller>>,
    held: Mutex<HashMap<PathBuf, Arc<Slot>>>,
    /// Every process of a harness driver that was started and may not have ended, held in a slot
    /// or not.
    started: Mutex<Vec<Arc<Process>>>,
    /// What each driver says it is, or is still asked.
    told: Mutex<HashMap<PathBuf, Telling>>,
    /// What each that was usable said it is, whatever became of its package since.
    kept: Mutex<HashMap<PathBuf, Arc<DriverInfo>>>,
    /// What those edited where they are say they are.
    edited: Mutex<HashMap<PathBuf, Arc<Edited>>>,
    /// The packages another was driven in place of, and why.
    passed: Mutex<HashSet<(PathBuf, String)>>,
    loading: Semaphore,
    /// How long a process nobody uses is kept, or None for as long as this one runs.
    idle: Option<Duration>,
    /// The same of one that was last only asked what it is.
    known: Option<Duration>,
    /// Whether they were closed: none is started any more, and one that starts is given up.
    over: CancellationToken,
}

impl Pool {
    /// Starts the process of a driver.
    async fn starts(&self, plugin: &DiscoveredPlugin) -> Result<Driving, Failure> {
        let controller = self.controller.get().cloned();
        let follows = |one| self.follows(one);
        Driving::start(&self.places, plugin, &self.owner, controller, follows).await
    }

    /// Has a process that was just started be seen to its end. Once they were closed it is ended
    /// here: nobody would later.
    fn follows(&self, process: Arc<Process>) -> Result<(), Failure> {
        let mut started = lock(&self.started);
        if self.over.is_cancelled() {
            process.kill();
            return Err(is_over());
        }
        started.retain(|one| !one.has_ended());
        started.push(process);
        Ok(())
    }

    /// Has none be started from now on, and gives those that were.
    fn ends(&self) -> Vec<Arc<Process>> {
        let mut started = lock(&self.started);
        self.over.cancel();
        std::mem::take(&mut *started)
    }
}

fn is_over() -> Failure {
    let why = "The process that asks the drivers is ending.";
    Failure::new(ErrorKind::Cancelled.as_str(), why)
}

/// What tells a package from itself as it was: which directory is there, and when its manifest was
/// written. Not when the directory changed, as a driver that keeps a file there changes it itself.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Stamp(Option<u64>, Option<SystemTime>);

impl Stamp {
    pub fn of(root: &Path) -> Self {
        let manifest = root.join(FILE).metadata();
        Self(
            root.metadata().map(|one| one.ino()).ok(),
            manifest.and_then(|one| one.modified()).ok(),
        )
    }
}

/// What one edited where it is says it is, as the package it was asked of, which whoever needs that
/// asked waits at.
type Edited = tokio::sync::Mutex<Option<(Stamp, Arc<Answer>)>>;

/// Where the process of one package is held, which whoever needs it started waits at.
#[derive(Default)]
struct Slot {
    process: tokio::sync::Mutex<Option<(Stamp, Arc<Driving>)>>,
    /// Held while one that nobody used is ending.
    ending: tokio::sync::Mutex<()>,
    /// How many use it, and how many did before.
    using: AtomicUsize,
    used: AtomicU64,
    /// Whether it is ended as soon as nobody uses it. Whoever does anew has it kept.
    rests: AtomicBool,
}

impl Part for Drivers {
    fn new(app: &DaemonApp) -> Self {
        let controller = CogAnchorClient::of(app.places.clone(), Asker::Daemon);
        Self::keeping(&app.places, owner(&app.places), Some(IDLE), Some(KNOWN))
            .reaching(Arc::new(controller))
    }
}

/// This process, as `daemon.json` says it.
fn owner(places: &Places) -> Owner {
    let kept = std::fs::read(places.daemon_json()).ok();
    let kept = kept.and_then(|text| serde_json::from_slice::<Value>(&text).ok());
    let kept = kept.filter(|one| one["pid"] == std::process::id());
    let started = kept.and_then(|one| one["started"].as_str().map(str::to_owned));
    Owner {
        pid: std::process::id().into(),
        started: started.unwrap_or_else(utc_stamp),
        run: None,
    }
}

/// A process of one caller's own, ended with all it started where that does not wait for its end.
struct Own<'a> {
    process: &'a Process,
    /// Whether it said hello.
    greeted: bool,
}

impl Drop for Own<'_> {
    fn drop(&mut self) {
        if self.greeted {
            // One of a harness is ended where it is long in going; one of an env never is.
            self.process.peer.flush_then_close();
        } else {
            self.process.kill();
        }
    }
}

/// Asks one thing of a process of one caller's own.
async fn asks(
    process: &Process,
    method: &str,
    params: Value,
    patience: Duration,
) -> Result<Value, String> {
    let fails = async |why: CallError| match process.lost(why).await {
        Err(fault) => fault.message,
        Ok(why) => why,
    };
    let mut pending = match process.peer.request(method, params) {
        Ok(pending) => pending,
        Err(why) => return Err(fails(why).await),
    };
    match tokio::time::timeout(patience, pending.wait()).await {
        Ok(Ok(said)) => Ok(said),
        Ok(Err(why)) => Err(fails(why).await),
        Err(_) => Err(unanswered(&process.id, method, patience)),
    }
}

fn unanswered(id: &str, method: &str, patience: Duration) -> String {
    let waited = patience.as_secs();
    format!("The driver {id} did not answer {method} in {waited} s.")
}

/// The process of a package, kept for as long as this is held.
#[derive(Clone)]
pub struct Using {
    process: Arc<Driving>,
    _used: Arc<Used>,
}

impl Deref for Using {
    type Target = Driving;

    fn deref(&self) -> &Driving {
        &self.process
    }
}

impl Using {
    /// Whether both are one process.
    pub fn is(&self, other: &Self) -> bool {
        Arc::ptr_eq(&self.process, &other.process)
    }
}

/// One use of a package's process, which ends once there has been none for a while.
struct Used(Arc<Slot>, Option<Duration>);

impl Used {
    fn new(slot: Arc<Slot>, idle: Option<Duration>) -> Self {
        slot.using.fetch_add(1, Ordering::SeqCst);
        slot.rests.store(false, Ordering::SeqCst);
        Self(slot, idle)
    }
}

impl Drop for Used {
    fn drop(&mut self) {
        let used = self.0.used.fetch_add(1, Ordering::SeqCst) + 1;
        self.0.using.fetch_sub(1, Ordering::SeqCst);
        let rests = self
            .0
            .rests
            .load(Ordering::SeqCst)
            .then_some(Duration::ZERO);
        // Without a runtime this process is ending, and its drivers with it.
        let (Some(idle), Ok(runtime)) = (rests.or(self.1), Handle::try_current()) else {
            return;
        };
        let slot = self.0.clone();
        runtime.spawn(async move {
            tokio::time::sleep(idle).await;
            if slot.used.load(Ordering::SeqCst) != used {
                return;
            }
            let mut held = slot.process.lock().await;
            if slot.using.load(Ordering::SeqCst) == 0 {
                let process = held.take();
                let _ending = slot.ending.lock().await;
                drop(held);
                ends(process).await;
            }
        });
    }
}

/// Lets a process go, and waits for its end where nobody uses it: it ends with the last who does.
async fn ends(process: Option<(Stamp, Arc<Driving>)>) {
    if let Some(Ok(process)) = process.map(|one| Arc::try_unwrap(one.1)) {
        process.close().await;
    }
}

/// Asks one thing of the process of the driver `id`, and has it give up what it does not answer in
/// time.
async fn calls<T: DeserializeOwned>(
    process: &Driving,
    id: &str,
    method: &'static str,
    params: &impl Serialize,
    patience: Duration,
) -> Result<T, Failure> {
    let mut asked = process.ask(method, params).await?;
    let answer = tokio::time::timeout(patience, process.answer(&mut asked)).await;
    if let Ok(answer) = answer {
        return answer;
    }
    asked.cancel();
    let ended = process.answer::<Value>(&mut asked);
    let _ = tokio::time::timeout(GIVING_UP, ended).await;
    let why = unanswered(id, method, patience);
    Err(Failure::new(ErrorKind::HarnessDropped.as_str(), why))
}

impl Drivers {
    /// Those of one process of Humanize's, which is their `owner`.
    pub fn of(places: &Places, owner: Owner, idle: Option<Duration>) -> Self {
        Self::keeping(places, owner, idle, idle)
    }

    /// The same, what a driver has its owner start being started by this controller. The first
    /// said is the one.
    pub fn reaching(self, controller: Arc<dyn Controller>) -> Self {
        let _ = self.0.controller.set(controller);
        self
    }

    /// As [`Self::of`] does, `known` being how long one that was only asked what it is is kept.
    fn keeping(
        places: &Places,
        owner: Owner,
        idle: Option<Duration>,
        known: Option<Duration>,
    ) -> Self {
        Self(Arc::new(Pool {
            places: places.clone(),
            owner,
            controller: OnceLock::new(),
            held: Mutex::default(),
            started: Mutex::default(),
            told: Mutex::default(),
            kept: Mutex::default(),
            edited: Mutex::default(),
            passed: Mutex::default(),
            // Loading one keeps a core busy, and waits for nothing else.
            loading: Semaphore::new(
                std::thread::available_parallelism()
                    .map_or(LOADING.0, |cores| cores.get().clamp(LOADING.0, LOADING.1)),
            ),
            idle,
            known,
            over: CancellationToken::new(),
        }))
    }

    /// Those of the process a test runs in, none of which is hosted.
    #[cfg(test)]
    pub fn own() -> Self {
        let owner = Owner {
            pid: std::process::id().into(),
            started: "20260101000000000000".into(),
            run: None,
        };
        Self::of(&Places::nowhere(), owner, None)
    }

    /// The process of a package: the one there is, or a new one where there is none, it ended, or
    /// its package changed.
    pub async fn using(&self, plugin: &DiscoveredPlugin) -> Result<Using, Failure> {
        self.using_for(plugin, self.0.idle).await
    }

    /// As [`Self::using`] does, the process being kept for `idle` where this is its last use.
    async fn using_for(
        &self,
        plugin: &DiscoveredPlugin,
        idle: Option<Duration>,
    ) -> Result<Using, Failure> {
        let slot = lock(&self.0.held)
            .entry(plugin.root.clone())
            .or_default()
            .clone();
        let used = Arc::new(Used::new(slot.clone(), idle));
        let mut held = slot.process.lock().await;
        let now = Stamp::of(&plugin.root);
        let usable = held
            .as_ref()
            .filter(|(then, one)| *then == now && !one.is_closed());
        let process = match usable {
            Some((_, process)) => process.clone(),
            None => {
                // Never beside one that is still ending, whose sessions go on in the new one.
                drop(slot.ending.lock().await);
                if let Some((_, ending)) = held.as_ref().filter(|(_, one)| one.is_closed()) {
                    ending.ends().await;
                }
                // Whoever is in the middle of something there goes on with it.
                drop(held.take());
                let process = tokio::select! {
                    biased;
                    () = self.0.over.cancelled() => return Err(is_over()),
                    process = self.0.starts(plugin) => Arc::new(process?),
                };
                *held = Some((now, process.clone()));
                process
            }
        };
        Ok(Using {
            process,
            _used: used,
        })
    }

    /// Whether there is a process of a package, or one is being started or ended.
    fn runs(&self, root: &Path) -> bool {
        let slot = lock(&self.0.held).get(root).cloned();
        slot.is_some_and(|slot| match slot.process.try_lock() {
            Ok(held) => held.as_ref().is_some_and(|(_, one)| !one.is_closed()),
            Err(_) => true,
        })
    }

    /// Asks something of a driver that is of no session.
    pub async fn call<T: DeserializeOwned>(
        &self,
        plugin: &DiscoveredPlugin,
        method: &'static str,
        params: &impl Serialize,
        patience: Duration,
    ) -> Result<T, Failure> {
        let process = self.using(plugin).await?;
        calls(&process, &plugin.manifest.id, method, params, patience).await
    }

    /// Has a driver install what its package depends on, in a process of its own: the package is
    /// not in its place yet. One given up is let take away what it had so far.
    pub async fn prepare(
        &self,
        plugin: &DiscoveredPlugin,
        cancelled: &CancellationToken,
    ) -> Result<(), String> {
        let is_harness = plugin.manifest.kind == Kind::Harness.as_str();
        let owning = is_harness.then(|| Arc::new(Owning::new(self.0.controller.get().cloned())));
        let places = &self.0.places;
        let process = match &owning {
            Some(owning) => {
                Process::start_until(places, plugin, owning.clone(), owning.over()).await
            }
            None => Process::start(places, plugin, Arc::new(Nothing)).await,
        };
        let process = Arc::new(process?);
        // One of an env has the time it takes, whatever becomes of who asked.
        if is_harness {
            let followed = self.0.follows(process.clone());
            followed.map_err(|_| GIVEN_UP.to_owned())?;
        }
        let mut own = Own {
            process: &process,
            greeted: false,
        };
        let owner = &self.0.owner;
        let hello = json!({ "protocol": "1", "owner": owner, "plugin": Process::plugin(plugin) });
        tokio::select! {
            said = asks(&process, method::DRIVER_HELLO, hello, HELLO) => {
                let said = said?;
                if let Some(owning) = owning {
                    let hello = said.as_object().cloned().unwrap_or_default();
                    let taken = owning.greeted(&plugin.manifest.id, hello);
                    taken.map_err(|why| why.message)?;
                }
            }
            () = cancelled.cancelled() => return Err(GIVEN_UP.to_owned()),
        }
        own.greeted = true;
        let said = tokio::select! {
            said = asks(&process, method::DRIVER_PREPARE, json!({}), PREPARING) => said,
            () = cancelled.cancelled() => {
                let _ = tokio::time::timeout(ENDING, process.close()).await;
                return Err(GIVEN_UP.to_owned());
            }
        };
        let _ = tokio::time::timeout(Process::ENDING, process.close()).await;
        said.map(drop)
    }

    /// Whether nobody was told yet that a package is passed over, for why.
    pub(super) fn fell_back(&self, root: &Path, why: &str) -> bool {
        lock(&self.0.passed).insert((root.to_owned(), why.to_owned()))
    }

    /// What the driver of a package said it is when it last was usable in this process.
    pub fn kept(&self, one: &Driver) -> Option<Arc<DriverInfo>> {
        self.known(&one.plugin)
    }

    /// As [`Self::kept`] does, of a package that was found.
    pub fn known(&self, plugin: &DiscoveredPlugin) -> Option<Arc<DriverInfo>> {
        let kept = lock(&self.0.kept).get(&plugin.root).cloned();
        kept.filter(|info| info.profile.name == plugin.manifest.id)
    }

    pub(super) fn keeps(&self, one: &Driver, info: &Arc<DriverInfo>) {
        lock(&self.0.kept).insert(one.plugin.root.clone(), info.clone());
    }

    /// Has what is asked of a package from now on asked in a fresh process. Whoever uses the one
    /// there is goes on with it.
    pub async fn renews(&self, plugin: &DiscoveredPlugin) {
        let slot = lock(&self.0.held).get(&plugin.root).cloned();
        if let Some(slot) = slot {
            tokio::spawn(ends(slot.process.lock().await.take()));
        }
    }

    /// Lets go of the process of a package put in its place or taken away.
    pub async fn forget(&self, root: &Path) {
        lock(&self.0.told).remove(root);
        lock(&self.0.edited).remove(root);
        let slot = lock(&self.0.held).remove(root);
        if let Some(slot) = slot {
            let process = slot.process.lock().await.take();
            ends(process).await;
        }
    }

    /// Ends the processes nobody uses, and the others as soon as nobody does.
    pub fn rests(&self) {
        let held: Vec<_> = lock(&self.0.held).values().cloned().collect();
        for slot in held {
            let used = Used::new(slot.clone(), None);
            slot.rests.store(true, Ordering::SeqCst);
            drop(used);
        }
    }

    /// Whether every process that was started has ended.
    pub fn have_ended(&self) -> bool {
        lock(&self.0.started).iter().all(|one| one.has_ended())
    }

    /// Ends every process, whoever uses it, and starts none after. It waits as well for those that
    /// were ending already, which nobody would kill once this process is gone.
    pub async fn close(&self) {
        self.close_within(Process::ENDING).await;
    }

    /// As [`Self::close`] does, each killed once `patience` is over since its input was closed.
    pub async fn close_within(&self, patience: Duration) {
        let started = self.0.ends();
        let ending = started.iter().map(|one| one.close_within(patience));
        futures_util::future::join_all(ending).await;
        lock(&self.0.held).clear();
    }
}

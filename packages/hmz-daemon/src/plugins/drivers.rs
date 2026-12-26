//! The driver processes this daemon asks things of, one to a package, whoever asks.

use std::collections::{HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, SystemTime};

use hmz_wire::peer::CallError;
use hmz_wire::{Call, Fault, Serve};
use serde_json::{Value, json};
use tokio::sync::Semaphore;
use tokio_util::sync::CancellationToken;

use super::process::Unstarted;
use super::{DiscoveredPlugin, Kind, Process};
use crate::api::{DaemonApp, Part};
use crate::catalog::manifest::FILE;
use crate::catalog::program::{ENDING, GIVEN_UP};
use crate::places::Places;
use crate::seam::Failure;
use crate::session::lock;
use crate::store::secrets::utc_stamp;

/// How long a process is given to say hello.
const HELLO: Duration = Duration::from_secs(60);
/// How long a driver is given to say what it is.
const DESCRIBING: Duration = Duration::from_secs(30);
/// How long installing what a driver depends on is given: wheels of a few hundred megabytes over
/// a slow link.
const PREPARING: Duration = Duration::from_secs(900);
/// How long one that was told to give a call up is given to answer it.
const GIVING_UP: Duration = Duration::from_secs(5);
/// How long a process nobody asks anything is kept.
const IDLE: Duration = Duration::from_secs(60);
/// How many drivers are loaded at once.
const LOADING: usize = 4;

/// What drivers ask of a daemon: nothing. A session or a sandbox is a runner's.
struct Nothing;

impl Serve for Nothing {
    fn serve(&self, call: Call) {
        if call.id.is_some() {
            let why = format!("There is no method {}.", call.method);
            call.fail(Fault::of(-32601, "MethodNotFound", why));
        }
    }
}

/// The processes of the drivers in use.
pub struct Drivers(Pool);

struct Pool {
    owner: Value,
    held: Mutex<HashMap<PathBuf, Arc<Slot>>>,
    /// What each driver said it is, for as long as its manifest is as it was.
    told: Mutex<HashMap<PathBuf, (Option<SystemTime>, Value)>>,
    /// The packages another was driven in place of, and why.
    passed: Mutex<HashSet<(PathBuf, String)>>,
    loading: Semaphore,
    idle: Duration,
}

/// Where the process of one package is held, which whoever needs it started waits at.
#[derive(Default)]
struct Slot {
    process: tokio::sync::Mutex<Option<(Option<SystemTime>, Arc<Process>)>>,
    /// How many are asking, and how many asked before.
    asking: AtomicUsize,
    asked: AtomicU64,
}

impl Part for Drivers {
    fn new(app: &DaemonApp) -> Self {
        Self::of(owner(&app.places))
    }
}

/// This process, as `daemon.json` says it.
fn owner(places: &Places) -> Value {
    let kept = std::fs::read(places.daemon_json()).ok();
    let kept = kept.and_then(|text| serde_json::from_slice::<Value>(&text).ok());
    let kept = kept.filter(|one| one["pid"] == std::process::id());
    let started = kept.and_then(|one| one["started"].as_str().map(str::to_owned));
    json!({ "pid": std::process::id(), "started": started.unwrap_or_else(utc_stamp) })
}

/// What tells a package from itself as it was.
fn stamp(root: &Path) -> Option<SystemTime> {
    root.join(FILE)
        .metadata()
        .and_then(|one| one.modified())
        .ok()
}

/// The kind a driver that is not there, or that went, is failed with.
fn gone(plugin: &DiscoveredPlugin, started: bool) -> &'static str {
    match (plugin.manifest.kind == Kind::Harness.as_str(), started) {
        (false, _) => "EnvUnavailable",
        (true, false) => "HarnessUnrecoverable",
        (true, true) => "HarnessDropped",
    }
}

/// A process of one caller's own, ended with all it started where that does not wait for its end.
struct Own<'a>(&'a Process);

impl Drop for Own<'_> {
    fn drop(&mut self) {
        self.0.kill();
    }
}

/// Starts the process of a driver and says hello to it.
async fn start(plugin: &DiscoveredPlugin, owner: &Value) -> Result<Process, Failure> {
    let lost = |one: Unstarted| Failure::new(gone(plugin, one.passes), one.why);
    let process = Process::start(plugin, Arc::new(Nothing)).map_err(lost)?;
    let hello = json!({ "protocol": "1", "owner": owner, "plugin": Process::plugin(plugin) });
    let own = Own(&process);
    asks(&process, plugin, "driver.hello", hello, HELLO).await?;
    std::mem::forget(own);
    Ok(process)
}

/// Asks one thing of a process, given up where it is not answered in time.
async fn asks(
    process: &Process,
    plugin: &DiscoveredPlugin,
    method: &str,
    params: Value,
    patience: Duration,
) -> Result<Value, Failure> {
    let fails = async |why: CallError| match process.lost(why).await {
        Err(fault) => fault.into(),
        Ok(why) => Failure::new(gone(plugin, true), why),
    };
    let mut pending = match process.peer.request(method, params) {
        Ok(pending) => pending,
        Err(why) => return Err(fails(why).await),
    };
    match tokio::time::timeout(patience, pending.wait()).await {
        Ok(Ok(said)) => Ok(said),
        Ok(Err(why)) => Err(fails(why).await),
        Err(_) => {
            pending.cancel();
            let _ = tokio::time::timeout(GIVING_UP, pending.wait()).await;
            let (id, waited) = (&plugin.manifest.id, patience.as_secs());
            let why = format!("The driver {id} did not answer {method} in {waited} s.");
            Err(Failure::new(gone(plugin, true), why))
        }
    }
}

/// One call to a driver in a process of its own, ended once it is answered.
pub async fn once(
    plugin: &DiscoveredPlugin,
    method: &str,
    params: Value,
) -> Result<Value, Failure> {
    let owner = json!({ "pid": std::process::id(), "started": utc_stamp() });
    let process = start(plugin, &owner).await?;
    let _own = Own(&process);
    // What it depends on is installed first, where it is not yet.
    let said = asks(&process, plugin, method, params, PREPARING).await;
    process.close().await;
    said
}

/// One of those asking a driver something, for as long as it does. Its process ends once nobody
/// has for a while.
struct Asking(Arc<Slot>, Duration);

impl Asking {
    fn new(slot: Arc<Slot>, idle: Duration) -> Self {
        slot.asking.fetch_add(1, Ordering::SeqCst);
        Self(slot, idle)
    }
}

impl Drop for Asking {
    fn drop(&mut self) {
        let (slot, idle) = (self.0.clone(), self.1);
        let asked = slot.asked.fetch_add(1, Ordering::SeqCst) + 1;
        slot.asking.fetch_sub(1, Ordering::SeqCst);
        tokio::spawn(async move {
            tokio::time::sleep(idle).await;
            if slot.asked.load(Ordering::SeqCst) == asked {
                slot.ends(true).await;
            }
        });
    }
}

impl Slot {
    /// Ends the process, but for one that is asked something where `idle`.
    async fn ends(&self, idle: bool) {
        let mut held = self.process.lock().await;
        if idle && self.asking.load(Ordering::SeqCst) > 0 {
            return;
        }
        let process = held.take();
        drop(held);
        if let Some((_, process)) = process {
            process.close().await;
        }
    }
}

impl Drivers {
    /// Those of one process of Humanize's, which is their `owner`.
    pub fn of(owner: Value) -> Self {
        Self::kept(owner, IDLE)
    }

    fn kept(owner: Value, idle: Duration) -> Self {
        Self(Pool {
            owner,
            held: Mutex::default(),
            told: Mutex::default(),
            passed: Mutex::default(),
            loading: Semaphore::new(LOADING),
            idle,
        })
    }

    /// Asks something of a driver: of the process there is, or of a new one where there is none,
    /// it ended, or its package changed.
    pub async fn call(
        &self,
        plugin: &DiscoveredPlugin,
        method: &str,
        params: Value,
        patience: Duration,
    ) -> Result<Value, Failure> {
        let slot = lock(&self.0.held)
            .entry(plugin.root.clone())
            .or_default()
            .clone();
        let _asking = Asking::new(slot.clone(), self.0.idle);
        let process = {
            let mut held = slot.process.lock().await;
            let now = stamp(&plugin.root);
            let usable = held
                .as_ref()
                .filter(|(then, one)| *then == now && !one.peer.is_closed());
            match usable {
                Some((_, process)) => process.clone(),
                None => {
                    if let Some((_, old)) = held.take() {
                        tokio::spawn(async move { old.close().await });
                    }
                    let process = Arc::new(start(plugin, &self.0.owner).await?);
                    *held = Some((now, process.clone()));
                    process
                }
            }
        };
        asks(&process, plugin, method, params, patience).await
    }

    /// What a driver says it is, its `driver.info`: kept until its manifest changes.
    pub async fn info(&self, plugin: &DiscoveredPlugin) -> Result<Value, Failure> {
        let now = stamp(&plugin.root);
        let kept = lock(&self.0.told).get(&plugin.root).cloned();
        if let Some((_, said)) = kept.filter(|(then, _)| *then == now) {
            return Ok(said);
        }
        let _turn = self.0.loading.acquire().await.expect("never closed");
        let said = self
            .call(plugin, "driver.info", json!({}), DESCRIBING)
            .await?;
        lock(&self.0.told).insert(plugin.root.clone(), (now, said.clone()));
        Ok(said)
    }

    /// Has a driver install what its package depends on, in a process of its own: the package is
    /// not in its place yet. One given up is let take away what it had so far.
    pub async fn prepare(
        &self,
        plugin: &DiscoveredPlugin,
        cancelled: &CancellationToken,
    ) -> Result<(), String> {
        let process = tokio::select! {
            started = start(plugin, &self.0.owner) => started.map_err(|why| why.message)?,
            () = cancelled.cancelled() => return Err(GIVEN_UP.to_owned()),
        };
        let _own = Own(&process);
        let said = tokio::select! {
            said = asks(&process, plugin, "driver.prepare", json!({}), PREPARING) => said,
            () = cancelled.cancelled() => {
                process.close_within(ENDING).await;
                return Err(GIVEN_UP.to_owned());
            }
        };
        process.close().await;
        said.map(|_| ()).map_err(|why| why.message)
    }

    /// Whether nobody was told yet that a package is passed over, for why.
    pub(super) fn fell_back(&self, root: &Path, why: &str) -> bool {
        lock(&self.0.passed).insert((root.to_owned(), why.to_owned()))
    }

    /// Ends the process of a package put in its place or taken away.
    pub async fn forget(&self, root: &Path) {
        lock(&self.0.told).remove(root);
        let slot = lock(&self.0.held).remove(root);
        if let Some(slot) = slot {
            slot.ends(false).await;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::plugins::load_manifest;

    /// A package whose process is the double, which writes what it hears into it.
    fn package(root: &Path, kind: &str, says: &str) -> DiscoveredPlugin {
        let program = concat!(
            env!("CARGO_MANIFEST_DIR"),
            "/tests/doubles/driver/driver.py"
        );
        let text = format!(
            "format = \"1\"\ntype = \"{kind}\"\nid = \"one\"\nname = \"One\"\n\
             [exec]\ncommand = [\"python3\", \"{program}\"]\n"
        );
        std::fs::write(root.join(FILE), text).unwrap();
        std::fs::write(root.join("says.json"), says).unwrap();
        let kind = match kind {
            "env-driver" => Kind::Env,
            _ => Kind::Harness,
        };
        DiscoveredPlugin {
            manifest: load_manifest(root, kind).unwrap(),
            origin: "user".into(),
            root: root.to_owned(),
        }
    }

    fn hellos(root: &Path) -> usize {
        let said = std::fs::read_to_string(root.join("heard")).unwrap();
        said.lines().filter(|one| one.ends_with("hello")).count()
    }

    fn pool(idle: Duration) -> Drivers {
        Drivers::kept(json!({ "pid": 1, "started": utc_stamp() }), idle)
    }

    /// REQ-DAEMON-016: one process serves whoever asks, until nobody has for a while.
    #[tokio::test]
    async fn a_process_is_shared_and_ends_once_it_is_idle() {
        let root = tempfile::tempdir().unwrap();
        let one = package(root.path(), "env-driver", "{}");
        let pool = pool(Duration::from_millis(300));
        let info = || pool.call(&one, "driver.info", json!({}), DESCRIBING);
        let (first, second) = tokio::join!(info(), info());
        assert_eq!(first.unwrap(), second.unwrap());
        assert_eq!(hellos(root.path()), 1);
        let slot = lock(&pool.0.held)[root.path()].clone();
        let until = tokio::time::Instant::now() + Duration::from_secs(20);
        while slot.process.lock().await.is_some() {
            assert!(tokio::time::Instant::now() < until, "it was kept");
            tokio::time::sleep(Duration::from_millis(20)).await;
        }
        info().await.unwrap();
        assert_eq!(hellos(root.path()), 2);
    }

    /// REQ-ENVDRV-021, REQ-HRNDRV-027: a process that ends with a call unanswered fails it by its
    /// kind and its name, and the next call starts another.
    #[tokio::test]
    async fn a_process_that_dies_fails_its_call_and_is_started_again() {
        let pool = pool(IDLE);
        for (kind, dropped, missing) in [
            ("env-driver", "EnvUnavailable", "EnvUnavailable"),
            ("harness-driver", "HarnessDropped", "HarnessUnrecoverable"),
        ] {
            let root = tempfile::tempdir().unwrap();
            let one = package(root.path(), kind, r#"{"driver.info": {"die": 3}}"#);
            for count in [1, 2] {
                let failed = pool.info(&one).await.unwrap_err();
                assert_eq!(failed.kind, dropped);
                assert_eq!(
                    failed.message,
                    "The driver process of one is gone: exit status: 3."
                );
                assert_eq!(hellos(root.path()), count);
            }
            std::fs::write(root.path().join("says.json"), "{}").unwrap();
            pool.info(&one).await.unwrap();
            // Known from then on.
            pool.info(&one).await.unwrap();
            assert_eq!(hellos(root.path()), 3);

            let mut one = one;
            one.root = root.path().join("other");
            one.manifest.exec.as_mut().unwrap().command = vec!["/nowhere/at-all".into()];
            let failed = pool.info(&one).await.unwrap_err();
            assert_eq!(failed.kind, missing);
            assert!(
                failed
                    .message
                    .starts_with("The driver one cannot be started: ")
            );
        }
    }

    /// REQ-DAEMON-022: an install given up takes with it what installs the dependencies.
    #[tokio::test]
    async fn one_no_longer_prepared_is_ended() {
        let root = tempfile::tempdir().unwrap();
        let says = r#"{"driver.prepare": {"hang": 1}}"#;
        let mut one = package(root.path(), "env-driver", says);
        let command = &mut one.manifest.exec.as_mut().unwrap().command;
        let (pid, program) = (root.path().join("pid"), command.join(" "));
        // One that goes on once its input ended.
        let script = format!("echo $$ > {}; {program}; sleep 60", pid.display());
        *command = vec!["sh".into(), "-c".into(), script];
        let pool = pool(IDLE);
        let heard = || std::fs::read_to_string(root.path().join("heard")).unwrap_or_default();
        let asked = async {
            while !heard().contains("driver.prepare") {
                tokio::time::sleep(Duration::from_millis(20)).await;
            }
        };
        let call = CancellationToken::new();
        let gives_up = async {
            asked.await;
            call.cancel();
        };
        let (prepared, ()) = tokio::join!(pool.prepare(&one, &call), gives_up);
        assert_eq!(prepared.unwrap_err(), GIVEN_UP);
        let pid: i32 = std::fs::read_to_string(pid)
            .unwrap()
            .trim()
            .parse()
            .unwrap();
        let until = tokio::time::Instant::now() + Duration::from_secs(20);
        // SAFETY: a question of a process by its number.
        while unsafe { libc::kill(pid, 0) } == 0 {
            assert!(tokio::time::Instant::now() < until, "it was left running");
            tokio::time::sleep(Duration::from_millis(20)).await;
        }
    }

    /// REQ-DAEMON-016 (A driver that does not answer): the call is given up, and says so.
    #[tokio::test]
    async fn a_driver_that_does_not_answer_is_given_up() {
        let root = tempfile::tempdir().unwrap();
        let one = package(root.path(), "env-driver", r#"{"driver.info": {"hang": 1}}"#);
        let pool = pool(IDLE);
        let patience = Duration::from_secs(1);
        let failed = pool.call(&one, "driver.info", json!({}), patience).await;
        let failed = failed.unwrap_err();
        assert_eq!(failed.kind, "EnvUnavailable");
        assert_eq!(
            failed.message,
            "The driver one did not answer driver.info in 1 s."
        );
        let heard = std::fs::read_to_string(root.path().join("heard")).unwrap();
        assert!(heard.contains("rpc.cancel"), "{heard}");
    }
}

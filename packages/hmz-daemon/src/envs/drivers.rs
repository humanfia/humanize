//! The processes of the env drivers in use, one to a package, and what is asked of them as
//! `protocol/envdriver/openrpc.json` states it.

use std::collections::HashMap;
use std::path::Path;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use crate::wire::env::{
    AddressParams, CallId, Capability, CloseParams, Config, ConfigParams, DriverInfo, ErrorKind,
    HelloParams, HelloResult, Nothing, OpenParams, OpenRequest, Owner, ProgressParams, Protocol,
    Sandbox, UnfencedResult, method,
};
use crate::wire::peer::{CallError, Pending};
use crate::wire::{Call, Fault, Serve};
use percent_encoding::{AsciiSet, NON_ALPHANUMERIC, utf8_percent_encode};
use serde::Serialize;
use serde::de::DeserializeOwned;
use serde_json::Value;
use tokio::sync::oneshot;
use tokio::task::JoinSet;
use tokio_util::sync::CancellationToken;

use super::names;
use super::trouble::{error, kind, unavailable};
use crate::lifecycle::logs;
use crate::places::Places;
use crate::plugins::{DiscoveredPlugin, Process};
use crate::seam::Failure;
use crate::session::lock;

/// How long a process is given to say hello.
const HELLO: Duration = Duration::from_secs(60);
/// How long sandboxes answered after they were given up are waited for before the processes that
/// close them are ended, which closes what they opened too.
const LATE: Duration = Duration::from_secs(20);
/// How long the processes are waited for as they close what they opened. One that takes longer goes
/// on with it for nobody.
const ENDING: Duration = Duration::from_secs(20);
/// The target of a sandbox whose driver runs commands there itself.
const BRIDGED: &str = "exec";

/// What a driver says of how bringing one sandbox up goes, a line at a time.
pub type Progress = Arc<dyn Fn(&str) + Send + Sync>;

type Opening = Arc<Mutex<HashMap<CallId, Progress>>>;

/// This end of the conversation, which a driver calls nothing of.
struct Owning(Opening);

impl Serve for Owning {
    fn serve(&self, call: Call) {
        if call.id.is_some() {
            let why = format!("There is no method {}.", call.method);
            return call.fail(ErrorKind::MethodNotFound.fault(why));
        }
        let params = Value::Object(call.params.clone());
        match serde_json::from_value::<ProgressParams>(params) {
            Ok(said) if call.method == method::ENV_PROGRESS => {
                let told = lock(&self.0).get(&said.request_id).cloned();
                if let Some(told) = told {
                    told(&said.line);
                }
            }
            _ => logs(format_args!("an env driver's {} was dropped", call.method)),
        }
    }
}

/// One process that has said hello.
struct Driving {
    process: Process,
    opening: Opening,
    info: tokio::sync::OnceCell<DriverInfo>,
}

/// A call given an answer, or that lost the process it was made of.
enum Lost {
    Refused(Fault),
    Process(CallError),
}

impl From<CallError> for Lost {
    fn from(why: CallError) -> Self {
        match why {
            CallError::Refused(fault) => Self::Refused(fault),
            why => Self::Process(why),
        }
    }
}

impl Driving {
    async fn start(
        places: &Places,
        plugin: &DiscoveredPlugin,
        owner: &Owner,
    ) -> Result<Self, Failure> {
        let opening = Opening::default();
        let process = Process::start(places, plugin, Arc::new(Owning(opening.clone()))).await;
        let driving = Self {
            process: process.map_err(|one| unavailable(one.why))?,
            opening,
            info: tokio::sync::OnceCell::new(),
        };
        let greeted = driving.greets(plugin, owner).await;
        if greeted.is_err() {
            driving.process.kill(); // which nobody else knows of
        }
        greeted.map(|()| driving)
    }

    async fn greets(&self, plugin: &DiscoveredPlugin, owner: &Owner) -> Result<(), Failure> {
        let named = serde_json::from_value(Process::plugin(plugin));
        let hello = HelloParams {
            protocol: Protocol::V1,
            owner: owner.clone(),
            plugin: named.map_err(|why| self.broken(method::DRIVER_HELLO, &why))?,
        };
        let hello = self.call::<HelloResult>(method::DRIVER_HELLO, &hello);
        match tokio::time::timeout(HELLO, hello).await {
            Ok(said) => said.map(drop),
            Err(_) => {
                let id = &self.process.id;
                Err(unavailable(format!("The driver {id} did not say hello.")))
            }
        }
    }

    fn ask(&self, method: &str, params: &impl Serialize) -> Result<Pending, Lost> {
        let params = serde_json::to_value(params);
        let params =
            params.map_err(|why| Lost::Refused(ErrorKind::InvalidParams.fault(why.to_string())))?;
        Ok(self.process.peer.request(method, params)?)
    }

    /// Makes a call and waits for its answer. Dropped before it, the call is given up.
    async fn call<T: DeserializeOwned>(
        &self,
        method: &str,
        params: &impl Serialize,
    ) -> Result<T, Failure> {
        let said = match self.ask(method, params) {
            Ok(mut pending) => pending.wait().await.map_err(Lost::from),
            Err(why) => Err(why),
        };
        self.reads(method, said).await
    }

    async fn reads<T: DeserializeOwned>(
        &self,
        method: &str,
        said: Result<Value, Lost>,
    ) -> Result<T, Failure> {
        match said {
            Ok(said) => serde_json::from_value(said).map_err(|why| self.broken(method, &why)),
            Err(Lost::Refused(fault)) => Err(refused(fault)),
            Err(Lost::Process(why)) => Err(match self.process.lost(why).await {
                Ok(why) => unavailable(why),
                Err(fault) => refused(fault),
            }),
        }
    }

    fn broken(&self, of: &str, why: &dyn std::fmt::Display) -> Failure {
        let id = &self.process.id;
        error(format!(
            "the env driver {id} answered {of} with what its contract does not have: {why}"
        ))
    }

    async fn info(&self) -> Result<&DriverInfo, Failure> {
        let asks = || self.call(method::DRIVER_INFO, &Nothing {});
        self.info.get_or_try_init(asks).await
    }
}

/// What a driver refused as a flow is raised it: an error of the flow API by its kind, and any
/// other as an `EnvError` that says it.
fn refused(fault: Fault) -> Failure {
    let kind = fault.data.as_ref().and_then(|data| data["kind"].as_str());
    let raised = [
        kind::UNAVAILABLE,
        kind::CONNECTION,
        kind::UNMET,
        "Cancelled",
    ];
    let kind = raised.into_iter().find(|one| Some(*one) == kind);
    Failure::new(kind.unwrap_or(kind::ERROR), fault.message)
}

type Slot = Arc<tokio::sync::Mutex<Option<Arc<Driving>>>>;

/// The processes of every env driver this process uses.
pub struct Drivers {
    places: Places,
    owner: Owner,
    /// By the package's id and where it is.
    held: Mutex<HashMap<(String, String), Slot>>,
    /// What goes on for nobody that waits for it: openings given up that may yet be answered with
    /// a sandbox, and sandboxes being closed.
    late: Mutex<JoinSet<()>>,
    closed: AtomicBool,
}

impl Drivers {
    pub fn new(places: &Places, owner: Owner) -> Arc<Self> {
        Arc::new(Self {
            places: places.clone(),
            owner,
            held: Mutex::default(),
            late: Mutex::default(),
            closed: AtomicBool::default(),
        })
    }

    /// The process of a package, started where none runs.
    async fn driving(
        self: &Arc<Self>,
        plugin: &Arc<DiscoveredPlugin>,
    ) -> Result<Arc<Driving>, Failure> {
        let root = plugin.root.to_string_lossy().into_owned();
        let key = (plugin.manifest.id.clone(), root);
        let slot = lock(&self.held).entry(key).or_default().clone();
        let (plugin, me) = (plugin.clone(), self.clone());
        // On a task of its own, so that a process is held by its slot whoever asked is gone.
        let started = tokio::spawn(async move {
            let mut held = slot.lock().await;
            let live = held.as_ref().filter(|one| !one.process.peer.is_closed());
            if let Some(driving) = live {
                return Ok(driving.clone());
            }
            // Read once the slot is held, which closing waits for: nobody would end another.
            if me.closed.load(Ordering::SeqCst) {
                return Err(error("the environments of this process were closed"));
            }
            let driving = Arc::new(Driving::start(&me.places, &plugin, &me.owner).await?);
            *held = Some(driving.clone());
            Ok(driving)
        });
        started
            .await
            .unwrap_or_else(|why| Err(error(why.to_string())))
    }

    /// Does what is to be done to its end though whoever waits for it is gone, and before the
    /// processes are ended.
    pub fn later(&self, does: impl Future<Output = ()> + Send + 'static) -> oneshot::Receiver<()> {
        let (tells, done) = oneshot::channel();
        let mut late = lock(&self.late);
        while late.try_join_next().is_some() {}
        late.spawn(async move {
            does.await;
            let _ = tells.send(());
        });
        done
    }

    /// Whether none was asked anything.
    pub fn is_unused(&self) -> bool {
        lock(&self.held).is_empty()
    }

    /// Ends every process, once the sandboxes given up are closed.
    pub async fn close(&self) {
        let mut late = JoinSet::new();
        let closing = async {
            // One that ends may have had another done.
            loop {
                late = std::mem::take(&mut *lock(&self.late));
                if late.is_empty() {
                    break;
                }
                while late.join_next().await.is_some() {}
            }
        };
        let _ = tokio::time::timeout(LATE, closing).await;
        late.detach_all();
        self.closed.store(true, Ordering::SeqCst);
        let held: Vec<Slot> = lock(&self.held).drain().map(|one| one.1).collect();
        let mut ending = JoinSet::new();
        for slot in held {
            ending.spawn(async move {
                if let Some(driving) = slot.lock().await.take() {
                    driving.process.close().await;
                }
            });
        }
        let ended = async { while ending.join_next().await.is_some() {} };
        if tokio::time::timeout(ENDING, ended).await.is_err() {
            logs("env drivers are still closing what they opened");
            // One that is only starting is ended once it has.
            ending.detach_all();
        }
    }
}

/// One env driver, asked through whichever process of it runs.
#[derive(Clone)]
pub struct Host {
    pub plugin: Arc<DiscoveredPlugin>,
    pub drivers: Arc<Drivers>,
}

impl Host {
    async fn call<T: DeserializeOwned>(
        &self,
        method: &str,
        params: &impl Serialize,
    ) -> Result<T, Failure> {
        let driving = self.drivers.driving(&self.plugin).await?;
        driving.call(method, params).await
    }

    pub async fn can(&self, what: Capability) -> Result<bool, Failure> {
        let driving = self.drivers.driving(&self.plugin).await?;
        Ok(driving.info().await?.capabilities.contains(&what))
    }

    /// The settings of a machine nobody saved, as the driver reads its address.
    pub async fn address(&self, address: &str) -> Result<Config, Failure> {
        let address = address.to_owned();
        self.call(method::ENV_ADDRESS, &AddressParams { address })
            .await
    }

    /// Has what runs that died left on a machine taken down.
    pub async fn sweep(&self, config: &Config) -> Result<(), Failure> {
        let config = config.clone();
        let params = ConfigParams { config };
        let done = self.call(method::ENV_SWEEP, &params).await;
        done.map(|Nothing {}| ())
    }

    /// Whether no machine of the settings can fence what runs there; None where that is not
    /// known, as it is not for a driver that cannot be asked.
    pub async fn unfenced(&self, config: &Config) -> Option<bool> {
        let config = config.clone();
        let params = ConfigParams { config };
        let said = self.call::<UnfencedResult>(method::ENV_UNFENCED, &params);
        said.await.ok()?.unfenced
    }

    /// Brings a sandbox up, until `given_up`. One answered after that is closed.
    pub async fn open(
        &self,
        config: &Config,
        request: &OpenRequest,
        told: Progress,
        given_up: &CancellationToken,
    ) -> Result<Sandbox, Failure> {
        let driving = tokio::select! {
            driving = self.drivers.driving(&self.plugin) => driving?,
            () = given_up.cancelled() => return Err(self.gave_up()),
        };
        let params = OpenParams {
            config: config.clone(),
            request: request.clone(),
        };
        let asked = {
            // Held until it is known by its id, which what the driver says of it carries.
            let mut opening = lock(&driving.opening);
            let asked = driving.ask(method::ENV_OPEN, &params);
            if let Ok(pending) = &asked {
                opening.insert(CallId::Number(pending.id()), told);
            }
            asked
        };
        let mut pending = match asked {
            Ok(pending) => pending,
            Err(why) => return driving.reads(method::ENV_OPEN, Err(why)).await,
        };
        let id = CallId::Number(pending.id());
        let said = tokio::select! {
            said = pending.wait() => Some(said),
            () = given_up.cancelled() => None,
        };
        lock(&driving.opening).remove(&id);
        let Some(said) = said else {
            pending.cancel();
            let host = self.clone();
            let closes = self.drivers.later(async move {
                let said = pending.wait().await.map_err(Lost::from);
                let said = driving.reads::<Sandbox>(method::ENV_OPEN, said).await;
                if let Ok(sandbox) = said
                    && sandbox.is_managed()
                {
                    host.closes(&sandbox).await;
                }
            });
            drop(closes); // which goes on
            return Err(self.gave_up());
        };
        driving
            .reads(method::ENV_OPEN, said.map_err(Lost::from))
            .await
    }

    fn gave_up(&self) -> Failure {
        let id = &self.plugin.manifest.id;
        let why = format!("bringing up a sandbox of the {id} driver was given up");
        Failure::new("Cancelled", why)
    }

    /// The target coganchor reaches a sandbox at, which for one whose driver runs commands there
    /// itself is the command its manifest names for that.
    pub fn target(&self, sandbox: &Sandbox) -> Result<String, Failure> {
        if sandbox.target != BRIDGED {
            return Ok(sandbox.target.clone());
        }
        let exec = self.plugin.manifest.exec.as_ref();
        let command = exec.and_then(|one| one.exec_command.as_ref());
        let Some((program, args)) = command.and_then(|one| one.split_first()) else {
            let why = format!("open answered the target {BRIDGED}, and the driver has no exec");
            return Err(error(why));
        };
        Ok(bridge(&self.plugin.root, program, args, &sandbox.handle))
    }

    /// Takes a sandbox down, through a new process where the one that opened it is gone.
    pub async fn closes(&self, sandbox: &Sandbox) {
        let params = CloseParams {
            sandbox: sandbox.clone(),
        };
        let closed = match self.drivers.driving(&self.plugin).await {
            Err(why) => Err(why),
            Ok(driving) => match driving.call(method::ENV_CLOSE, &params).await {
                // Gone since it was last heard from: closing one again does nothing more.
                Err(_) if driving.process.peer.is_closed() => {
                    self.call(method::ENV_CLOSE, &params).await
                }
                closed => closed,
            },
        };
        if let Err(why) = closed.map(|Nothing {}| ()) {
            let id = &self.plugin.manifest.id;
            logs(format_args!(
                "a sandbox of the {id} driver was not closed: {why}"
            ));
        }
    }
}

/// The `exec://` target whose every command is run behind a driver's own, which runs in the
/// package's directory as the driver does: its words may name files of the package.
fn bridge(root: &Path, program: &str, args: &[String], handle: &str) -> String {
    const KEPT: &AsciiSet = &NON_ALPHANUMERIC
        .remove(b'_')
        .remove(b'.')
        .remove(b'-')
        .remove(b'~');
    let own = root.join(program);
    let program = if own.is_file() {
        own.to_string_lossy().into_owned()
    } else {
        program.to_owned()
    };
    let within = r#"cd "$0" && exec "$@""#.to_owned();
    let root = root.to_string_lossy().into_owned();
    let name = names::digest(&format!("{root}/{handle}"));
    let words = ["/bin/sh".into(), "-c".into(), within, root, program].into_iter();
    let words = words.chain(args.iter().cloned());
    let words = words.chain([handle.to_owned(), "--".to_owned()]);
    let words = words.map(|one| format!("argv={}", utf8_percent_encode(&one, KEPT)));
    format!(
        "exec://{BRIDGED}-{name}?{}",
        words.collect::<Vec<_>>().join("&")
    )
}

/// What of a machine's saved settings is Humanize's own, and no driver's.
const OWN: [&str; 5] = ["driver", "name", "workdir", "fallback", "auto"];

/// A machine's settings, as its driver is to read them.
pub fn config(name: &str, saved: &Value) -> Config {
    let saved = saved.as_object().into_iter().flatten();
    let rest = saved.filter(|(key, _)| !OWN.contains(&key.as_str()));
    Config {
        name: name.to_owned(),
        rest: rest.map(|(key, one)| (key.clone(), one.clone())).collect(),
    }
}

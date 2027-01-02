//! What a harness-driver process and this one say to each other, as
//! `protocol/harnessdriver/openrpc.json` states it.

use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, Weak};
use std::time::Duration;

use crate::wire::blob::{Blobs, names};
use crate::wire::harness::{
    BlobCloseParams, BlobCreateParams, BlobCreateResult, BlobReadParams, BlobReadResult,
    BlobWriteParams, Charge, DriverHelloParams, DriverHelloResult, ErrorData, ErrorKind, Event,
    HookInvokeParams, Owner, Printed, Protocol, SessionRecordParams, ToolInvokeParams,
    ToolInvokeResult, ToolOffer, Verdict, method,
};
use crate::wire::line::{self, longest};
use crate::wire::peer::{CallError, Pending};
use crate::wire::shape::Contract;
use crate::wire::{Call, Fault, Serve};
use async_trait::async_trait;
use serde::Serialize;
use serde::de::DeserializeOwned;
use serde_json::{Map, Value, json};
use tokio::sync::watch;
use tokio_util::sync::CancellationToken;

use super::composing::session::Composer;
use super::programs::{self, HeldBy, Programs};
use crate::lifecycle::logs;
use crate::places::Places;
use crate::plugins::{DiscoveredPlugin, Process};
use crate::seam::Failure;
use crate::seam::reach::Controller;
use crate::session::lock;

/// The most bytes the blobs of one process may come to at once, and the most of the answers to it
/// that it has yet to read and close before it is refused another tool.
const KEPT: u64 = 1 << 30;
/// How long a driver that has that much to read is waited for while it reads none of it.
pub(super) const READING: Duration = Duration::from_secs(30);
/// What a message holds beside its params, at most.
pub(super) const AROUND: usize = 1024;
/// How long a process is given to say hello.
const HELLO: Duration = Duration::from_secs(60);

/// One session, as what its driver says and asks of it reaches it. Told in the order the driver
/// says things; what the driver waits for an answer to may take its time.
#[async_trait]
pub trait Route: Send + Sync {
    fn said(&self, event: Event);
    fn charged(&self, charge: Charge);
    fn printed(&self, line: Printed);
    fn recorded(&self, record: SessionRecordParams) -> Result<(), Fault>;
    async fn hook(&self, asked: HookInvokeParams) -> Result<Verdict, Fault>;
    async fn tool(&self, asked: ToolInvokeParams) -> Result<ToolInvokeResult, Fault>;
    /// What the programs of its CLI may call.
    fn offers(&self) -> Offers;
    /// The turn its CLI takes now in one of its driver's sessions, None between two.
    fn turning(&self, session: &str) -> Option<Turning>;
    /// Where its CLI has the conversation, where that is another machine.
    fn afar(&self) -> Option<Afar>;
    /// Refuses to start a program of it, where the project's settings would have that act on
    /// another machine than the project's.
    async fn crosses(&self) -> Result<(), Failure>;
    /// What composes its programs, None before it is opened.
    fn composes(&self) -> Option<Arc<Composer>>;
    /// Takes in what holds its CLI, as that was started for it.
    fn holds(&self, by: HeldBy);
    /// Says what the fence of its CLI takes away to hold it.
    fn warns(&self, said: Vec<String>);
}

/// What a session was opened with that a program of its CLI may call.
#[derive(Debug, Clone, Default)]
pub struct Offers {
    /// Over MCP.
    pub tools: Vec<ToolOffer>,
    /// The programs on its PATH.
    pub clis: Vec<String>,
    /// Whether a hook hangs before each tool now.
    pub gated: bool,
}

/// A turn in flight.
#[derive(Debug, Clone)]
pub struct Turning {
    pub turn_id: String,
    /// Set once it is given up, or answered.
    pub over: CancellationToken,
}

/// Where a CLI on another machine keeps the conversation, and where the copy of it here goes.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Afar {
    /// The machine, as the controller is told it.
    pub target: String,
    /// The CLI's own home there.
    pub home: String,
    pub kept: PathBuf,
    /// What the CLI calls it, once that is known.
    pub conversation: Option<String>,
}

/// The sessions of a driver's process, each until it is closed.
#[derive(Default)]
pub(super) struct Routes(Mutex<HashMap<String, Weak<dyn Route>>>);

impl Routes {
    pub fn finds(&self, session: &str) -> Option<Arc<dyn Route>> {
        lock(&self.0).get(session).and_then(Weak::upgrade)
    }

    pub fn holds(&self, session: &str, to: Weak<dyn Route>) {
        lock(&self.0).insert(session.to_owned(), to);
    }

    pub fn drops(&self, session: &str) {
        lock(&self.0).remove(session);
    }
}

/// This end of the conversation: what the driver calls, carried out.
pub(crate) struct Owning {
    blobs: Arc<Blobs>,
    pub(super) routes: Arc<Routes>,
    pub(super) programs: Arc<Programs>,
}

pub(super) fn dumps(value: &Value) -> String {
    value.to_string()
}

pub(super) fn read<T: DeserializeOwned>(params: Map<String, Value>) -> Result<T, Fault> {
    let read = serde_json::from_value(Value::Object(params));
    read.map_err(|why| ErrorKind::InvalidParams.fault(why.to_string()))
}

/// As [`read`], for what goes into the log where it does not fit: that says where, and nothing of
/// what is there, which may be a person's own words or an agent's.
fn fitting<T: DeserializeOwned>(params: Map<String, Value>) -> Result<T, Fault> {
    let params = Value::Object(params);
    T::deserialize(&params).map_err(|_| {
        let again = serde_json::from_str::<T>(&params.to_string());
        let column = again.err().map_or(0, |why| why.column());
        ErrorKind::InvalidParams.fault(format!("it does not fit its shape at column {column}"))
    })
}

impl Owning {
    /// One that has yet to say hello, whose programs are started by this controller.
    pub(crate) fn new(controller: Option<Arc<dyn Controller>>) -> Self {
        let blobs = Arc::new(Blobs::new(KEPT));
        let routes = Arc::<Routes>::default();
        Self {
            programs: Programs::new(controller, blobs.clone(), routes.clone()),
            blobs,
            routes,
        }
    }

    /// The same, its programs being of another machine, whose processes are not to be seen here.
    #[cfg(test)]
    pub(crate) fn elsewhere(controller: Arc<dyn Controller>) -> Self {
        let mut owning = Self::new(Some(controller.clone()));
        owning.programs =
            Programs::elsewhere(controller, owning.blobs.clone(), owning.routes.clone());
        owning
    }

    /// Takes in what a driver answered as it was said hello to, or refuses the driver for it: one
    /// written for another protocol is asked nothing more, and has nothing started for it.
    pub(crate) fn greeted(&self, id: &str, said: Map<String, Value>) -> Result<(), Failure> {
        let taken = takes(id, said);
        // What it asked for before it answered is done from now on, or refused.
        self.programs.greeted(taken.is_ok());
        taken
    }

    /// Set once nothing is left of what was started for the driver.
    pub(crate) fn over(&self) -> watch::Receiver<bool> {
        self.programs.over()
    }

    fn route(&self, params: &Map<String, Value>) -> Result<Arc<dyn Route>, Fault> {
        let id = params.get("session_id").and_then(Value::as_str);
        let id = id.unwrap_or("");
        let found = self.routes.finds(id);
        found.ok_or_else(|| ErrorKind::NotFound.fault(format!("There is no session {id}.")))
    }

    fn blob(&self, does: &str, params: Map<String, Value>) -> Result<Value, Fault> {
        match does {
            method::BLOB_CREATE => {
                let asked: BlobCreateParams = read(params)?;
                let id = self.blobs.create(asked.size, &asked.sha256)?;
                Ok(json!(BlobCreateResult { id }))
            }
            method::BLOB_WRITE => {
                let asked: BlobWriteParams = read(params)?;
                self.blobs.write(&asked.blob, asked.offset, &asked.data)?;
                Ok(json!({}))
            }
            method::BLOB_READ => {
                let asked: BlobReadParams = read(params)?;
                let data = self.blobs.read(&asked.blob, asked.offset, asked.length)?;
                Ok(json!(BlobReadResult { data }))
            }
            _ => {
                let asked: BlobCloseParams = read(params)?;
                self.blobs.close(&asked.blob);
                Ok(json!({}))
            }
        }
    }

    /// Reads what a message holds, putting back the blobs it names, which are gone from then on.
    fn restored(&self, call: &mut Call) -> Result<(), Fault> {
        let mut params = Value::Object(std::mem::take(&mut call.params));
        let named = names(&params);
        let shape = Contract::harness().params(&call.method);
        let read = self.blobs.restore(&mut params, shape);
        for id in named {
            self.blobs.close(&id);
        }
        if let Value::Object(params) = params {
            call.params = params;
        }
        read
    }

    /// Takes a notification, which nothing answers: one that is wrong is written down.
    fn told(&self, mut call: Call) {
        let taken = self.restored(&mut call).and_then(|()| {
            let route = self.route(&call.params)?;
            let params = std::mem::take(&mut call.params);
            match call.method.as_str() {
                method::TURN_EVENT => route.said(fitting(params)?),
                method::TURN_USAGE => route.charged(fitting(params)?),
                method::TURN_PRINTED => route.printed(fitting(params)?),
                _ => return Err(ErrorKind::MethodNotFound.fault("There is no such notification.")),
            }
            Ok(())
        });
        if let Err(why) = taken {
            logs(format_args!(
                "a driver's {} was dropped: {why}",
                call.method
            ));
        }
    }

    fn asked(&self, mut call: Call) {
        let route = match self
            .restored(&mut call)
            .and_then(|()| self.route(&call.params))
        {
            Ok(route) => route,
            Err(why) => return call.fail(why),
        };
        let params = std::mem::take(&mut call.params);
        if call.method == method::SESSION_RECORD {
            let text = |name| params.get(name).and_then(Value::as_str);
            let text = |name| text(name).unwrap_or_default().to_owned();
            let (session, conversation) = (text("session_id"), text("conversation"));
            let done = read(params).and_then(|record| route.recorded(record));
            let programs = self.programs.clone();
            if done.is_err() || !programs.names(&session, &conversation) {
                return call.settled(done.map(|()| json!({})));
            }
            tokio::spawn(async move {
                programs.catches_up(&session).await;
                call.answer(json!({}));
            });
            return;
        }
        let blobs = self.blobs.clone();
        tokio::spawn(async move {
            let hook = call.method == method::HOOK_INVOKE;
            let answering = async {
                let answer = if hook {
                    json!(route.hook(read(params)?).await?)
                } else {
                    // Before it is run: refused after, what it did would not be told. A hook always
                    // runs: the driver would go on without, and nobody would know.
                    blobs.room(READING).await?;
                    json!(route.tool(read(params)?).await?)
                };
                Ok(answer)
            };
            let answer = tokio::select! {
                answer = answering => answer,
                () = call.cancelled.cancelled() => Err(Fault::cancelled()),
            };
            call.settled(answer.map(|mut answer| {
                // Let go of by its reader, which closes what an answer names.
                let shape = Contract::harness().result(call_named(hook));
                blobs.fit(&mut answer, shape, longest::DRIVER - AROUND, dumps);
                answer
            }));
        });
    }
}

fn call_named(hook: bool) -> &'static str {
    if hook {
        method::HOOK_INVOKE
    } else {
        method::TOOL_INVOKE
    }
}

impl Serve for Owning {
    fn serve(&self, mut call: Call) {
        if call.id.is_none() {
            return self.told(call);
        }
        match call.method.as_str() {
            does @ (method::BLOB_CREATE
            | method::BLOB_WRITE
            | method::BLOB_READ
            | method::BLOB_CLOSE) => {
                let params = std::mem::take(&mut call.params);
                let done = self.blob(does, params);
                call.settled(done);
            }
            method::HOOK_INVOKE | method::TOOL_INVOKE | method::SESSION_RECORD => self.asked(call),
            does if programs::serves(does) => match self.restored(&mut call) {
                Ok(()) => self.programs.takes(call),
                Err(why) => call.fail(why),
            },
            does => {
                let why = format!("There is no method {does}.");
                call.fail(ErrorKind::MethodNotFound.fault(why));
            }
        }
    }

    fn closed(&self) {
        self.programs.ends();
    }
}

/// The blobs a call names, let go of once it is answered or given up.
struct Named(Arc<Blobs>, Vec<String>);

impl Drop for Named {
    fn drop(&mut self) {
        for id in &self.1 {
            self.0.close(id);
        }
    }
}

/// A call of this end's, waiting.
pub struct Asked {
    pending: Pending,
    method: &'static str,
    _named: Named,
}

/// One harness-driver process, serving every session this one opens of its package.
pub struct Driving {
    process: Arc<Process>,
    blobs: Arc<Blobs>,
    routes: Arc<Routes>,
    programs: Arc<Programs>,
    /// Whether it said hello.
    greeted: AtomicBool,
}

impl Drop for Driving {
    /// Ends the process with the last who used it: nobody else closes its standard input. One that
    /// said no hello has nothing to end, and nobody left to see that it goes.
    fn drop(&mut self) {
        if !self.greeted.load(Ordering::SeqCst) {
            self.process.kill();
        }
        self.process.peer.close();
    }
}

impl Driving {
    /// Starts the process of a driver, and says hello to it once `follows` has taken it.
    pub async fn start(
        places: &Places,
        plugin: &DiscoveredPlugin,
        owner: &Owner,
        controller: Option<Arc<dyn Controller>>,
        follows: impl FnOnce(Arc<Process>) -> Result<(), Failure>,
    ) -> Result<Self, Failure> {
        let owning = Arc::new(Owning::new(controller));
        let process = Process::start_until(places, plugin, owning.clone(), owning.over()).await;
        let process = process.map_err(|one| {
            let kind = if one.passes {
                ErrorKind::HarnessDropped
            } else {
                ErrorKind::HarnessUnrecoverable
            };
            Failure::new(kind.as_str(), one.why)
        })?;
        let driving = Self {
            process: Arc::new(process),
            blobs: owning.blobs.clone(),
            routes: owning.routes.clone(),
            programs: owning.programs.clone(),
            greeted: AtomicBool::new(false),
        };
        follows(driving.process.clone())?;
        let plugin = serde_json::from_value(Process::plugin(plugin));
        let hello = DriverHelloParams {
            protocol: Protocol::One,
            owner: owner.clone(),
            plugin: plugin.map_err(|why| broken(method::DRIVER_HELLO, &why))?,
        };
        let hello = driving.call::<Map<String, Value>>(method::DRIVER_HELLO, &hello);
        let id = &driving.process.id;
        let said = tokio::time::timeout(HELLO, hello)
            .await
            .unwrap_or_else(|_| {
                let why = format!("The driver {id} did not say hello.");
                Err(Failure::new(ErrorKind::HarnessDropped.as_str(), why))
            });
        owning.greeted(id, said?)?;
        driving.greeted.store(true, Ordering::SeqCst);
        Ok(driving)
    }

    pub fn is_closed(&self) -> bool {
        self.process.peer.is_closed()
    }

    pub async fn close(&self) {
        self.process.close_within(Process::ENDING).await;
    }

    /// Ends a process that does not do as it is asked, and waits for that: nothing more is asked of
    /// it. The programs it runs are each in a session of their own and outlive it where it is
    /// killed, so it is left the whole time any process is to end them itself.
    pub async fn ends(&self) {
        self.process.peer.close();
        self.process.close().await;
    }

    /// Has what the driver says of a session reach it, for as long as there is anybody to.
    pub fn routes(&self, session: &str, to: Weak<dyn Route>) {
        self.routes.holds(session, to);
    }

    /// Ends what was started for a session, and removes the homes made for it.
    pub async fn leaves(&self, session: &str) {
        self.programs.leaves(session).await;
    }

    #[cfg(test)]
    pub fn route(&self, session: &str) -> Option<Arc<dyn Route>> {
        self.routes.finds(session)
    }

    pub fn unroutes(&self, session: &str) {
        self.routes.drops(session);
    }

    /// Makes a call, whose answer is waited for by [`Driving::answer`].
    pub async fn ask(
        &self,
        method: &'static str,
        params: &impl Serialize,
    ) -> Result<Asked, Failure> {
        let mut params = serde_json::to_value(params).map_err(|why| broken(method, &why))?;
        let shape = Contract::harness().params(method);
        let made = self
            .blobs
            .fit(&mut params, shape, longest::DRIVER - AROUND, dumps);
        let mut named = Named(self.blobs.clone(), made);
        // The one member the contract has go as a blob whatever its size.
        if method == method::SESSION_OPEN && names(&params["prices"]).is_empty() {
            params["prices"] = self.blobs.keep(dumps(&params["prices"]).into_bytes());
            named.1.extend(names(&params["prices"]));
        }
        named.1.iter().for_each(|id| self.blobs.lends(id));
        debug_assert!(line::size(&params) < longest::DRIVER);
        let asked = self.process.peer.request(method, params);
        match asked {
            Ok(pending) => Ok(Asked {
                pending,
                method,
                _named: named,
            }),
            Err(why) => Err(self.fails(why).await),
        }
    }

    /// Waits for the answer of a call. Dropped before it, the wait may be taken up again.
    pub async fn answer<T: DeserializeOwned>(&self, asked: &mut Asked) -> Result<T, Failure> {
        let mut said = match asked.pending.wait().await {
            Ok(said) => said,
            Err(why) => return Err(self.fails(why).await),
        };
        let named = Named(self.blobs.clone(), names(&said));
        let shape = Contract::harness().result(asked.method);
        self.blobs
            .restore(&mut said, shape)
            .map_err(|why| broken(asked.method, &why))?;
        drop(named);
        serde_json::from_value(said).map_err(|why| broken(asked.method, &why))
    }

    /// Makes a call and waits for its answer. Dropped before it, the call is given up.
    pub async fn call<T: DeserializeOwned>(
        &self,
        method: &'static str,
        params: &impl Serialize,
    ) -> Result<T, Failure> {
        let mut asked = self.ask(method, params).await?;
        self.answer(&mut asked).await
    }

    /// What a call that has no result failed with.
    async fn fails(&self, why: CallError) -> Failure {
        let mut fault = match self.process.lost(why).await {
            Err(fault) => fault,
            Ok(why) => return Failure::new(ErrorKind::HarnessDropped.as_str(), why),
        };
        if let Some(data) = &mut fault.data {
            let named = Named(self.blobs.clone(), names(data));
            let shape = Contract::harness().error();
            if let Err(why) = self.blobs.restore(data, shape) {
                return broken("an error", &why);
            }
            drop(named);
        }
        match ErrorData::try_from(&fault) {
            Ok(_) => fault.into(),
            Err(why) => broken("an error", &format!("{why}: {fault}")),
        }
    }
}

impl Asked {
    /// Gives the call up. It is still answered.
    pub fn cancel(&self) {
        self.pending.cancel();
    }
}

/// Refuses a driver written for another protocol than this speaks, by its answer to
/// `driver.hello`.
fn takes(id: &str, said: Map<String, Value>) -> Result<(), Failure> {
    let refused = |why: &str| {
        let why = format!("The harness driver {id} {why}");
        Err(Failure::new(ErrorKind::HarnessUnrecoverable.as_str(), why))
    };
    let own = Protocol::One.as_str();
    let other = said.get("protocol").and_then(Value::as_str);
    if let Some(other) = other.filter(|one| *one != own) {
        return refused(&format!(
            "speaks protocol {other:?} and this Humanize {own:?}: its author is to write it for \
             protocol {own:?} (protocol/harnessdriver/openrpc.json), or to say which Humanize it \
             is for."
        ));
    }
    if !said.contains_key("starts") {
        return refused(
            "is written for an earlier protocol: it does not say `starts` as it answers \
             driver.hello. Its author is to have it answer `starts` `owner`, take `runs` of \
             session.open and session.move, and start its CLI by process.start and process.run \
             (protocol/harnessdriver/openrpc.json 2.0.0).",
        );
    }
    let said = serde_json::from_value::<DriverHelloResult>(said.into());
    said.map(drop)
        .map_err(|why| broken(method::DRIVER_HELLO, &why))
}

fn broken(of: &str, why: &dyn std::fmt::Display) -> Failure {
    let why = format!("The driver's {of} is not as its contract states: {why}.");
    Failure::new(ErrorKind::HarnessUnrecoverable.as_str(), why)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// What a driver tells is a person's own words and an agent's: where it does not fit, what
    /// is wrong with it is said by its place, and none of it.
    #[test]
    fn what_does_not_fit_is_not_said() {
        let said = json!({"session_id": "s", "seq": "the secret prompt"});
        let Value::Object(said) = said else {
            unreachable!()
        };
        let Err(why) = fitting::<Charge>(said) else {
            panic!("it fits");
        };
        let why = why.to_string();
        assert!(!why.contains("secret") && why.contains("column"), "{why}");
    }
}

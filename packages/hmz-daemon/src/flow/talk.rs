//! The conversation with one flow worker, over whatever carries its lines: what it asks, answered,
//! and what is asked of it, handed out as it takes it.

use std::collections::{HashMap, HashSet, VecDeque};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use async_trait::async_trait;
use hmz_wire::blob::Blobs;
use hmz_wire::flow::{
    BlobCloseParams, BlobCreateParams, BlobReadParams, BlobWriteParams, ErrorKind, HandedOut,
    LONGEST_WAIT, PIECE, PROTOCOL, RequestId, RpcCancelParams, WAIT, WorkerCall, WorkerDoneParams,
    WorkerTakeParams, method,
};
use hmz_wire::shape::Contract;
use hmz_wire::{Fault, line};
use serde_json::{Value, json};
use tokio::sync::{Notify, oneshot, watch};
use tokio_util::sync::CancellationToken;

use super::failing::fault;
use super::rpc::{Request, read, refusal};
use crate::seam::Failure;
use crate::session::lock;

/// The most bytes of blobs kept for one worker at once.
const KEPT: u64 = 1 << 30;
/// What of a line is left to what goes around a call, a result or an error.
const AROUND: usize = 1024;

/// What carries out what a worker asks.
#[async_trait]
pub trait Dispatch: Send + Sync {
    /// Carries one call out. Dropped before it answers, it was given up.
    async fn call(&self, id: &RequestId, method: &str, params: Value) -> Result<Value, Fault>;
}

/// How far a worker is.
#[derive(Debug, Clone, PartialEq)]
pub enum Fate {
    /// Started, and yet to take a call.
    Awaited,
    Taking,
    /// Told to stop.
    Stopped,
    /// Refused, or gone before it was told to stop.
    Gone(Failure),
}

/// What one connection was used for.
#[derive(Default)]
pub struct Speaker(AtomicBool);

struct Asked {
    method: &'static str,
    /// Whoever waits for the answer; None once they gave the call up.
    answers: Option<oneshot::Sender<Result<Value, Fault>>>,
}

#[derive(Default)]
struct State {
    /// What is yet to be handed out: its id, and the message.
    queue: VecDeque<(Option<String>, Value)>,
    /// Every call not answered yet, handed out or not.
    asked: HashMap<String, Asked>,
    /// What the worker asked and has no answer to yet.
    working: HashMap<RequestId, CancellationToken>,
    /// What it gave up before it was read here.
    given_up: HashSet<RequestId>,
    count: u64,
    taking: bool,
    stopping: bool,
}

pub struct Talk {
    blobs: Blobs,
    state: Mutex<State>,
    woken: Notify,
    fate: watch::Sender<Fate>,
}

/// A call made of the worker, whose answer is waited for.
pub struct Waiting {
    pub id: String,
    answer: oneshot::Receiver<Result<Value, Fault>>,
}

fn dumps(value: &Value) -> String {
    value.to_string()
}

/// Lets a call the worker made be asked no more, however its carrying out ends.
struct Working<'a>(&'a Talk, RequestId);

impl Drop for Working<'_> {
    fn drop(&mut self) {
        lock(&self.0.state).working.remove(&self.1);
    }
}

/// Lets the next `worker.take` in, however this one ends.
struct Taking<'a>(&'a Talk);

impl Drop for Taking<'_> {
    fn drop(&mut self) {
        lock(&self.0.state).taking = false;
    }
}

/// Gives a call of the worker up unless it was answered.
struct GivesUp<'a>(&'a Talk, Option<String>);

impl Drop for GivesUp<'_> {
    fn drop(&mut self) {
        if let Some(id) = self.1.take() {
            self.0.gives_up(&id);
        }
    }
}

impl Talk {
    pub fn new() -> Arc<Self> {
        Arc::new(Self {
            blobs: Blobs::new(KEPT),
            state: Mutex::default(),
            woken: Notify::new(),
            fate: watch::channel(Fate::Awaited).0,
        })
    }

    pub fn fate(&self) -> watch::Receiver<Fate> {
        self.fate.subscribe()
    }

    /// Whether the worker has gone, or is not to be asked anything more.
    pub fn is_over(&self) -> bool {
        matches!(*self.fate.borrow(), Fate::Stopped | Fate::Gone(_))
    }

    /// The worker is gone, or refused: what it asked is given up, and what was asked of it has
    /// no answer. Told to stop already, it went as it should.
    pub fn gone(&self, why: Failure) {
        let changed = self.fate.send_if_modified(|fate| {
            let going = matches!(fate, Fate::Awaited | Fate::Taking);
            if going {
                *fate = Fate::Gone(why);
            }
            going
        });
        if changed {
            self.lets_go();
        }
    }

    fn lets_go(&self) {
        let mut state = lock(&self.state);
        state.queue.clear();
        state.asked.clear();
        for one in state.working.values() {
            one.cancel();
        }
    }

    /// Has the worker told to stop, once it answered everything it was handed.
    pub fn stops(&self) {
        lock(&self.state).stopping = true;
        self.woken.notify_waiters();
    }

    /// Tells the worker something it answers nothing to.
    pub fn tells(&self, call: WorkerCall) {
        self.queues(None, call);
    }

    /// Makes a call of the worker.
    pub fn starts(&self, call: WorkerCall) -> Waiting {
        let (answers, answer) = oneshot::channel();
        let id = {
            let mut state = lock(&self.state);
            state.count += 1;
            let id = format!("d{}", state.count);
            if !self.is_over() {
                let method = call.method();
                let answers = Some(answers);
                state.asked.insert(id.clone(), Asked { method, answers });
            }
            id
        };
        self.queues(Some(id.clone()), call);
        Waiting { id, answer }
    }

    fn queues(&self, id: Option<String>, call: WorkerCall) {
        if self.is_over() {
            return;
        }
        let method = call.method();
        let request = id.clone().map(RequestId::Text);
        let mut said = match serde_json::to_value(HandedOut::new(request, call)) {
            Ok(said) => said,
            Err(why) => {
                self.answers(id.as_deref(), Err(unsaid(&why.to_string())));
                return;
            }
        };
        let room = line::longest::FLOW - 2 * AROUND;
        let shape = Contract::flow().params(method);
        self.blobs.fit(&mut said["params"], shape, room, dumps);
        if line::size(&said["params"]) > room {
            let why = unsaid(&format!("What {method} says is too long for a line."));
            self.answers(id.as_deref(), Err(why));
            return;
        }
        lock(&self.state).queue.push_back((id, said));
        self.woken.notify_waiters();
    }

    fn answers(&self, id: Option<&str>, said: Result<Value, Fault>) -> bool {
        let Some(id) = id else { return false };
        let asked = lock(&self.state).asked.remove(id);
        // One that is to stop waits for this.
        self.woken.notify_waiters();
        if let Some(answers) = asked.and_then(|one| one.answers) {
            let _ = answers.send(said);
        }
        true
    }

    /// Waits for the answer to a call. Dropped before it has one, the call is given up.
    pub async fn waits(&self, waiting: Waiting) -> Result<Value, Fault> {
        let mut giving_up = GivesUp(self, Some(waiting.id));
        let said = waiting.answer.await;
        giving_up.1 = None;
        said.unwrap_or_else(|_| {
            Err(match &*self.fate.borrow() {
                Fate::Gone(why) => fault(why.clone()),
                _ => ErrorKind::FlowRuntimeError.fault("The worker of the flow is gone."),
            })
        })
    }

    pub async fn asks(&self, call: WorkerCall) -> Result<Value, Fault> {
        self.waits(self.starts(call)).await
    }

    /// Gives a call up: one not handed out yet never is.
    pub fn gives_up(&self, id: &str) {
        let mut state = lock(&self.state);
        let queued = state
            .queue
            .iter()
            .position(|one| one.0.as_deref() == Some(id));
        if let Some(at) = queued {
            state.queue.remove(at);
            state.asked.remove(id);
            return;
        }
        if let Some(asked) = state.asked.get_mut(id) {
            asked.answers = None;
            drop(state);
            self.cancels(id);
        }
    }

    /// Asks for a call to be given up, whose answer goes on being waited for.
    pub fn cancels(&self, id: &str) {
        let id = RequestId::Text(id.to_owned());
        self.tells(WorkerCall::RpcCancel(RpcCancelParams { id }));
    }

    /// Answers one line, a `callback.hello` past; None where it takes no answer.
    pub async fn answer(
        &self,
        text: &[u8],
        speaker: &Speaker,
        dispatch: &dyn Dispatch,
    ) -> Option<Vec<u8>> {
        let bad = |why: &str| ErrorKind::InvalidRequest.fault(why);
        let said = match serde_json::from_slice(text) {
            Ok(Value::Object(said)) => said,
            Ok(_) => return Some(refusal(&Value::Null, &bad("A call is an object."))),
            Err(why) => return Some(refusal(&Value::Null, &bad(&why.to_string()))),
        };
        let read = Request::read(said);
        let (id, method, params) = match read {
            Ok(Request { id, method, params }) => (id, method, params),
            Err((id, why)) => return Some(refusal(&id, &bad(why))),
        };
        let Some(id) = id else {
            if method == method::RPC_CANCEL
                && let Ok(said) = serde_json::from_value::<RpcCancelParams>(params)
            {
                self.cancelled(said.id);
            }
            return None;
        };
        let given_up = CancellationToken::new();
        {
            let mut state = lock(&self.state);
            if state.given_up.remove(&id) || matches!(*self.fate.borrow(), Fate::Gone(_)) {
                drop(state);
                return Some(self.line(&id, &method, Err(Fault::cancelled())));
            }
            if state.working.contains_key(&id) {
                drop(state);
                let why = "A call with this id is under way.";
                return Some(self.line(&id, &method, Err(bad(why))));
            }
            state.working.insert(id.clone(), given_up.clone());
        }
        let _working = Working(self, id.clone());
        let answered = tokio::select! {
            biased;
            said = self.carries(&id, &method, params, (speaker, dispatch)) => said,
            () = given_up.cancelled() => Err(Fault::cancelled()),
        };
        Some(self.line(&id, &method, answered))
    }

    /// A connection closed: the worker is gone where it is the one it takes its calls over.
    pub fn hung_up(&self, speaker: &Speaker) {
        if speaker.0.load(Ordering::Relaxed) {
            let why = "The worker of the flow closed its connection before the flow was over.";
            self.gone(Failure::new("FlowRuntimeError", why));
        }
    }

    fn cancelled(&self, id: RequestId) {
        let mut state = lock(&self.state);
        match state.working.get(&id) {
            Some(work) => work.cancel(),
            None => {
                state.given_up.insert(id);
            }
        }
    }

    async fn carries(
        &self,
        id: &RequestId,
        method: &str,
        mut params: Value,
        (speaker, dispatch): (&Speaker, &dyn Dispatch),
    ) -> Result<Value, Fault> {
        match method {
            method::WORKER_TAKE => return self.takes(read(params)?, speaker).await,
            method::WORKER_DONE => return self.done(params),
            method::BLOB_CREATE => {
                let said: BlobCreateParams = read(params)?;
                let id = self.blobs.create(said.size, &said.sha256)?;
                return Ok(json!({ "id": id }));
            }
            method::BLOB_WRITE => {
                let said: BlobWriteParams = read(params)?;
                self.blobs.write(&said.blob, said.offset, &said.data.0)?;
                return Ok(json!({}));
            }
            method::BLOB_READ => {
                let said: BlobReadParams = read(params)?;
                if !(1..=PIECE).contains(&said.length) {
                    let why = format!("A piece is 1 to {PIECE} bytes, not {}.", said.length);
                    return Err(ErrorKind::InvalidParams.fault(why));
                }
                let data = self.blobs.read(&said.blob, said.offset, said.length)?;
                return Ok(json!({ "data": data }));
            }
            method::BLOB_CLOSE => {
                let said: BlobCloseParams = read(params)?;
                self.blobs.close(&said.blob);
                return Ok(json!({}));
            }
            _ => {}
        }
        self.blobs
            .restore(&mut params, Contract::flow().params(method))?;
        dispatch.call(id, method, params).await
    }

    async fn takes(&self, said: WorkerTakeParams, speaker: &Speaker) -> Result<Value, Fault> {
        if *self.fate.borrow() == Fate::Awaited && said.protocol != PROTOCOL {
            let why = format!(
                "The worker speaks protocol {}, and this hmz speaks {PROTOCOL}.",
                hmz_wire::pyjson::quoted(&said.protocol)
            );
            self.gone(Failure::new("ProtocolMismatch", why.clone()));
            return Err(ErrorKind::ProtocolMismatch.fault(why));
        }
        let wait = said.wait.unwrap_or(WAIT);
        if wait > LONGEST_WAIT {
            let why = format!("A worker.take waits {LONGEST_WAIT} seconds at most.");
            return Err(ErrorKind::InvalidParams.fault(why));
        }
        if std::mem::replace(&mut lock(&self.state).taking, true) {
            let why = "A worker.take is under way.";
            return Err(ErrorKind::InvalidRequest.fault(why));
        }
        let _taking = Taking(self);
        speaker.0.store(true, Ordering::Relaxed);
        self.fate.send_if_modified(|fate| {
            let first = *fate == Fate::Awaited;
            if first {
                *fate = Fate::Taking;
            }
            first
        });
        let until = tokio::time::Instant::now() + Duration::from_secs(wait);
        loop {
            let woken = self.woken.notified();
            tokio::pin!(woken);
            woken.as_mut().enable();
            if let Some(said) = self.hands_out() {
                return Ok(said);
            }
            tokio::select! {
                () = woken => {}
                () = tokio::time::sleep_until(until) => {
                    return Ok(json!({"calls": [], "stop": false}));
                }
            }
        }
    }

    /// What there is to answer a `worker.take` with now: as many calls as a line carries.
    fn hands_out(&self) -> Option<Value> {
        let mut state = lock(&self.state);
        let mut room = line::longest::FLOW - AROUND;
        let mut calls = Vec::new();
        while let Some((_, next)) = state.queue.front() {
            let size = line::size(next) + 1;
            if size > room {
                break;
            }
            room -= size;
            calls.extend(state.queue.pop_front().map(|one| one.1));
        }
        if !calls.is_empty() {
            return Some(json!({"calls": calls, "stop": false}));
        }
        if state.stopping && state.asked.is_empty() {
            drop(state);
            self.fate.send_replace(Fate::Stopped);
            return Some(json!({"calls": [], "stop": true}));
        }
        None
    }

    fn done(&self, mut params: Value) -> Result<Value, Fault> {
        let id = match params.get("id") {
            Some(Value::String(id)) => id.clone(),
            _ => String::new(),
        };
        let method = {
            let state = lock(&self.state);
            let handed = !state.queue.iter().any(|one| one.0.as_ref() == Some(&id));
            state
                .asked
                .get(&id)
                .filter(|_| handed)
                .map(|one| one.method)
        };
        let Some(method) = method else {
            let why = format!("No call {id} waits for an answer.");
            return Err(ErrorKind::NotFound.fault(why));
        };
        if let Some(result) = params.get_mut("result") {
            self.blobs
                .restore(result, Contract::flow().result(method))?;
        }
        if let Some(data) = params.pointer_mut("/error/data") {
            self.blobs.restore(data, Contract::flow().error())?;
        }
        let said: WorkerDoneParams = read(params)?;
        self.answers(Some(&id), said.outcome.map_err(Fault::from));
        Ok(json!({}))
    }

    /// An answer as its line.
    fn line(&self, id: &RequestId, method: &str, answered: Result<Value, Fault>) -> Vec<u8> {
        let id = json!(id);
        let room = (line::longest::FLOW - AROUND).saturating_sub(line::size(&id));
        let answered = answered.and_then(|mut result| {
            self.blobs
                .fit(&mut result, Contract::flow().result(method), room, dumps);
            if line::size(&result) > room {
                let why = format!("What {method} answers is too long for a line.");
                return Err(ErrorKind::TooLarge.fault(why));
            }
            Ok(result)
        });
        let mut why = match answered {
            Ok(result) => {
                let said = json!({"jsonrpc": "2.0", "id": id, "result": result});
                return line::encode(&said, line::longest::FLOW).unwrap_or_default();
            }
            Err(why) => why,
        };
        if why.kind().is_empty() {
            why = why.with("kind", "InternalError".into());
        }
        if let Some(data) = &mut why.data {
            // A message is at most 8192 characters, which are four times the bytes and, each a
            // control character, twelve times those.
            let room = room.saturating_sub(line::size(&json!(why.message)));
            self.blobs.fit(data, Contract::flow().error(), room, dumps);
        }
        refusal(&id, &why)
    }
}

fn unsaid(why: &str) -> Fault {
    ErrorKind::InternalError.fault(why)
}

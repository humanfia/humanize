//! The conversation with one flow worker, over whatever carries its lines: what it asks, answered,
//! and what is asked of it, handed out as it takes it.

use std::collections::{HashMap, VecDeque};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use crate::wire::blob::{Blobs, names};
use crate::wire::flow::{
    ErrorKind, HandedOut, LONGEST_WAIT, PROTOCOL, RequestId, RpcCancelParams, WAIT, WorkerCall,
    WorkerDoneParams, WorkerTakeParams, method,
};
use crate::wire::shape::Contract;
use crate::wire::{Fault, line};
use async_trait::async_trait;
use serde_json::{Value, json};
use tokio::sync::{Notify, oneshot, watch};
use tokio_util::sync::CancellationToken;

use super::failing::fault;
use super::rpc::{AROUND, Request, answer, dumps, read, refusal};
pub use super::speaker::Speaker;
use super::speaker::{READING, Unread};
use crate::seam::Failure;
use crate::session::lock;

/// The most bytes of blobs one worker may have kept at once, and the most of the answers to it that
/// it has yet to read and close before it is refused what may bring more.
const KEPT: u64 = 1 << 30;
/// How many calls given up before they were read here are remembered, the newest: a call that was
/// answered already may be among them, and never comes.
const GIVEN_UP: usize = 1024;

/// How long the process of a worker that hung up is given to have ended: more than what it printed
/// last is waited for, after which it is said how it did.
const GOING: Duration = Duration::from_secs(2);

/// What carries out what a worker asks.
#[async_trait]
pub trait Dispatch: Send + Sync {
    /// Carries one call out. Dropped before it answers, it was given up.
    /// `speaker` holds what goes on until the answer is written.
    async fn call(
        &self,
        id: &RequestId,
        method: &str,
        params: Value,
        speaker: &Speaker,
    ) -> Result<Value, Fault>;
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

struct Asked {
    method: &'static str,
    /// Whoever waits for the answer; None once they gave the call up.
    answers: Option<oneshot::Sender<Result<Value, Fault>>>,
    /// Told to give it up: told so again, it would give up what it does to end.
    cancelled: bool,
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
    given_up: VecDeque<RequestId>,
    count: u64,
    taking: bool,
    stopping: bool,
}

pub struct Talk {
    pub(super) blobs: Blobs,
    state: Mutex<State>,
    pub(super) unread: Arc<Unread>,
    woken: Notify,
    fate: watch::Sender<Fate>,
}

/// A call made of the worker, whose answer is waited for.
pub struct Waiting {
    pub id: String,
    answer: oneshot::Receiver<Result<Value, Fault>>,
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
        Self::keeping(KEPT)
    }

    /// One that keeps so many bytes of blobs at most.
    pub(super) fn keeping(most: u64) -> Arc<Self> {
        Arc::new(Self {
            blobs: Blobs::new(most),
            state: Mutex::default(),
            unread: Arc::default(),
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

    /// Whether the worker is over, or is told to stop once it has answered what it was asked.
    pub fn is_ending(&self) -> bool {
        lock(&self.state).stopping || self.is_over()
    }

    /// Whether the worker went before it was told to.
    pub fn is_lost(&self) -> bool {
        matches!(*self.fate.borrow(), Fate::Gone(_))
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
        self.unread.clear();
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
                let asked = Asked {
                    method,
                    answers,
                    cancelled: false,
                };
                state.asked.insert(id.clone(), asked);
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
        let made = self.blobs.fit(&mut said["params"], shape, room, dumps);
        if line::size(&said["params"]) > room {
            made.iter().for_each(|one| self.blobs.close(one));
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
            let given_up = state.queue.remove(at);
            state.asked.remove(id);
            drop(state);
            // The worker never hears of its blobs, and so would not close them.
            for blob in given_up.iter().flat_map(|one| names(&one.1["params"])) {
                self.blobs.close(&blob);
            }
            return;
        }
        if let Some(asked) = state.asked.get_mut(id) {
            asked.answers = None;
            drop(state);
            self.cancels(id);
        }
    }

    /// Asks for a call to be given up, whose answer goes on being waited for. Only the first
    /// time is the worker told, and never of one it answered.
    pub fn cancels(&self, id: &str) {
        let first = {
            let mut state = lock(&self.state);
            let asked = state.asked.get_mut(id);
            asked.is_some_and(|one| !std::mem::replace(&mut one.cancelled, true))
        };
        if !first {
            return;
        }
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
            let given_up_before = state.given_up.iter().position(|one| *one == id);
            let given_up_before = given_up_before.and_then(|at| state.given_up.remove(at));
            if given_up_before.is_some() || matches!(*self.fate.borrow(), Fate::Gone(_)) {
                drop(state);
                return Some(answer(&self.blobs, &id, &method, Err(Fault::cancelled())).0);
            }
            if state.working.contains_key(&id) {
                drop(state);
                let why = "A call with this id is under way.";
                return Some(answer(&self.blobs, &id, &method, Err(bad(why))).0);
            }
            state.working.insert(id.clone(), given_up.clone());
        }
        let _working = Working(self, id.clone());
        let answered = tokio::select! {
            biased;
            said = self.carries(&id, &method, params, (speaker, dispatch)) => said,
            () = given_up.cancelled() => Err(Fault::cancelled()),
        };
        let (line, made) = answer(&self.blobs, &id, &method, answered);
        if !made.is_empty() {
            self.unread.keeps(speaker, made);
        }
        Some(line)
    }

    /// Lets go of the blobs an answer names that could not be written: nobody else would.
    pub fn unheard(&self, line: &[u8]) {
        let said = serde_json::from_slice(line).unwrap_or(Value::Null);
        names(&said).iter().for_each(|id| self.blobs.close(id));
    }

    /// A connection closed: the worker is gone where it is the one it takes its calls over, for
    /// how its process ended where it did.
    pub async fn hung_up(&self, speaker: &Speaker) {
        if !speaker.is_taking() {
            return;
        }
        let mut fate = self.fate();
        let over = fate.wait_for(|one| matches!(one, Fate::Stopped | Fate::Gone(_)));
        let is_left = tokio::time::timeout(GOING, over).await.is_err();
        if is_left {
            let why = "The worker of the flow closed its connection before the flow was over.";
            self.gone(Failure::new("FlowRuntimeError", why));
        }
    }

    fn cancelled(&self, id: RequestId) {
        let mut state = lock(&self.state);
        match state.working.get(&id) {
            Some(work) => work.cancel(),
            None => {
                state.given_up.push_back(id);
                if state.given_up.len() > GIVEN_UP {
                    state.given_up.pop_front();
                }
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
            method::WORKER_TAKE => return self.takes(id, read(params)?, speaker).await,
            method::WORKER_DONE => return self.done(params),
            method::BLOB_CREATE | method::BLOB_WRITE | method::BLOB_READ | method::BLOB_CLOSE => {
                return self.of_blobs(method, params);
            }
            _ => {}
        }
        let flow = Contract::flow();
        // Before anything is done: refused after, what it brought would be lost. What gives back or
        // only counts is never refused, nor what the worker reads nothing during: that names
        // things, and holds nothing of theirs.
        if !flow.result(method).is_short() && !flow.is_sync(method) {
            self.blobs.room(READING).await?;
        }
        self.blobs.restore(&mut params, flow.params(method))?;
        dispatch.call(id, method, params, speaker).await
    }

    async fn takes(
        &self,
        id: &RequestId,
        said: WorkerTakeParams,
        speaker: &Speaker,
    ) -> Result<Value, Fault> {
        if *self.fate.borrow() == Fate::Awaited && said.protocol != PROTOCOL {
            let why = format!(
                "The worker speaks protocol {}, and this hmz speaks {PROTOCOL}.",
                crate::wire::pyjson::quoted(&said.protocol)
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
        speaker.takes_here();
        self.fate.send_if_modified(|fate| {
            let first = *fate == Fate::Awaited;
            if first {
                *fate = Fate::Taking;
            }
            first
        });
        let around = json!({"calls": [], "stop": false});
        let around = AROUND + line::size(&json!(id)) + line::size(&around);
        let room = line::longest::FLOW.saturating_sub(around);
        let until = tokio::time::Instant::now() + Duration::from_secs(wait);
        loop {
            let woken = self.woken.notified();
            tokio::pin!(woken);
            woken.as_mut().enable();
            if let Some(said) = self.hands_out(room)? {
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

    /// What there is to answer a `worker.take` with now: as many calls as there is room for, as
    /// one taken out of the queue is never handed out again. Refused where there is none for the
    /// first, which any `worker.take` has whose own id is not long.
    fn hands_out(&self, mut room: usize) -> Result<Option<Value>, Fault> {
        let mut state = lock(&self.state);
        let mut calls = Vec::new();
        while let Some((_, next)) = state.queue.front() {
            let size = line::size(next) + 1;
            if size > room && calls.is_empty() {
                let why = "The next call does not fit a line beside an id as long as this one.";
                return Err(ErrorKind::TooLarge.fault(why));
            }
            if size > room {
                break;
            }
            room -= size;
            calls.extend(state.queue.pop_front().map(|one| one.1));
        }
        if !calls.is_empty() {
            return Ok(Some(json!({"calls": calls, "stop": false})));
        }
        if state.stopping && state.asked.is_empty() {
            drop(state);
            self.fate.send_replace(Fate::Stopped);
            return Ok(Some(json!({"calls": [], "stop": true})));
        }
        Ok(None)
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
}

fn unsaid(why: &str) -> Fault {
    ErrorKind::InternalError.fault(why)
}

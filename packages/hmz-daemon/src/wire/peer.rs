//! One end of a two-way JSON-RPC 2.0 conversation.
//!
//! Either end makes calls and sends notifications, and either answers what the other makes. A
//! [`Peer`] reads on a task of its own and hands each call and notification to its [`Serve`] on
//! that task, in the order they arrived; what takes time is `Serve`'s to spawn. Whatever is sent
//! is queued and written by a second task, so nothing that sends ever waits on the other end.
//!
//! A call given up on is said so to the other end: dropping the future of [`Peer::call`], or a
//! [`Pending`], before its answer sends the wire's cancel notification. The other end's call is
//! marked in [`Call::cancelled`], and is still answered once.

use std::collections::{HashMap, VecDeque};
use std::io;
use std::sync::atomic::{AtomicBool, AtomicI64, Ordering};
use std::sync::{Arc, Mutex, MutexGuard, OnceLock, PoisonError, Weak};
use std::time::Duration;

use serde_json::{Map, Value, json};
use tokio::io::{AsyncRead, AsyncWrite, AsyncWriteExt, BufReader};
use tokio::sync::{Notify, oneshot};
use tokio_util::sync::CancellationToken;

use crate::wire::fault::{Fault, code};
use crate::wire::{line, whole};

/// How long what the other end said last is still read, where it can be written to no more. All of
/// one that has gone is there to be read already: only one that goes on, taking nothing, is waited
/// on for this long, and so is a call it had taken.
const LAST: Duration = Duration::from_secs(1);

/// How one wire differs from another.
#[derive(Debug, Clone)]
pub struct PeerConfig {
    /// The longest line, its line feed included ([`line::longest`]).
    pub longest: usize,
    /// The notification that gives a call up: `session.cancel` or `rpc.cancel`.
    pub cancel: &'static str,
    /// Whether errors carry `data.kind`, as the plugin wires' do.
    pub kinds: bool,
    /// Whether a line too long is read past and answered 413, rather than ending the session.
    pub reads_past: bool,
    /// How much may wait to be written before the notifications waiting are dropped and
    /// [`Serve::behind`] is told. None for as much as there is.
    pub behind: Option<usize>,
    /// How much but notifications may wait to be written while more is read: what the other end
    /// asks on without reading its answers is left where it is. None for as much as there is.
    pub unread: Option<usize>,
}

impl PeerConfig {
    /// A client's session, a runner's link, or the coganchor controller's socket.
    pub const SESSION: Self = Self {
        longest: line::longest::SESSION,
        cancel: "session.cancel",
        kinds: false,
        reads_past: false,
        behind: None,
        unread: None,
    };
    /// A harness-driver or env-driver process.
    pub const DRIVER: Self = Self {
        longest: line::longest::DRIVER,
        cancel: "rpc.cancel",
        kinds: true,
        reads_past: true,
        behind: None,
        unread: None,
    };
}

/// What carries out what the other end asks. Every method runs on the reading task or the one
/// that closes the session, and returns at once.
pub trait Serve: Send + Sync + 'static {
    /// Takes a call, to be answered through it now or later, or a notification.
    fn serve(&self, call: Call);

    /// More than [`PeerConfig::behind`] waited: `dropped` are the notifications let go of.
    fn behind(&self, _peer: &Peer, _dropped: Vec<Vec<u8>>) {}

    /// The session has closed: every call waiting has failed, every one served is cancelled.
    fn closed(&self) {}
}

/// An end that serves nothing.
pub struct Nothing;

impl Serve for Nothing {
    fn serve(&self, call: Call) {
        let method = call.method.clone();
        call.fail(Fault::new(
            code::METHOD_NOT_FOUND,
            format!("There is no method {method}."),
        ));
    }
}

/// Why a call has no answer.
#[derive(Debug, Clone, PartialEq)]
pub enum CallError {
    /// It was answered with an error, or was too long to send.
    Refused(Fault),
    /// The session had closed before it was sent: it was never carried out.
    Unsent,
    /// The session closed before it was answered, so it may have been carried out.
    Closed,
}

impl std::fmt::Display for CallError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Refused(fault) => fault.fmt(f),
            Self::Unsent => f.write_str("the session has closed"),
            Self::Closed => f.write_str("the session closed"),
        }
    }
}

impl std::error::Error for CallError {}

/// The session has closed.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Closed;

/// A call or a notification of the other end's. Answered once: the first answer is sent, and one
/// dropped with none is answered as an internal error.
pub struct Call {
    pub peer: Peer,
    pub method: String,
    pub params: Map<String, Value>,
    /// Whether every whole number sent is in `params` as itself: one past 64 bits is there as the
    /// float nearest to it.
    pub exact: bool,
    /// None for a notification, which nothing answers.
    pub id: Option<Value>,
    /// Set once the other end gives the call up, or the session closes.
    pub cancelled: CancellationToken,
    answered: bool,
}

impl Call {
    pub fn answer(mut self, result: Value) {
        self.settle(Ok(result));
    }

    pub fn fail(mut self, fault: Fault) {
        self.settle(Err(fault));
    }

    pub fn settled(self, outcome: Result<Value, Fault>) {
        match outcome {
            Ok(result) => self.answer(result),
            Err(fault) => self.fail(fault),
        }
    }

    fn settle(&mut self, outcome: Result<Value, Fault>) {
        if std::mem::replace(&mut self.answered, true) {
            return;
        }
        if let Some(id) = self.id.take() {
            let key = id.to_string();
            if self.peer.0.lock().serving.remove(&key).is_some() {
                self.peer.respond(id, outcome);
            }
        }
    }
}

impl Drop for Call {
    fn drop(&mut self) {
        self.settle(Err(Fault::new(
            code::INTERNAL,
            format!("{} was not carried out.", self.method),
        )));
    }
}

/// A call of this end's, waiting. Dropped before its answer, it is given up.
pub struct Pending {
    peer: Weak<Inner>,
    id: i64,
    answer: oneshot::Receiver<Result<Value, CallError>>,
    done: bool,
}

impl Pending {
    pub fn id(&self) -> i64 {
        self.id
    }

    /// Asks the other end to give the call up. It is still answered, and still waited for.
    pub fn cancel(&self) {
        if let Some(inner) = self.peer.upgrade() {
            Peer(inner).cancels(self.id);
        }
    }

    /// The answer. May be waited for again where the wait was dropped.
    pub async fn wait(&mut self) -> Result<Value, CallError> {
        let said = (&mut self.answer).await.unwrap_or(Err(CallError::Closed));
        self.done = true;
        said
    }
}

impl Drop for Pending {
    fn drop(&mut self) {
        let Some(inner) = self.peer.upgrade().filter(|_| !self.done) else {
            return;
        };
        if inner.lock().pending.remove(&self.id).is_some() {
            Peer(inner).cancels(self.id);
        }
    }
}

/// One end of a conversation. Cloned, it is the same end; it closes when either end closes, or
/// by [`Peer::close`], and not by being dropped.
#[derive(Clone)]
pub struct Peer(Arc<Inner>);

struct Inner {
    config: PeerConfig,
    /// Let go of once the session has closed: what serves it may hold this end itself.
    serve: Mutex<Option<Arc<dyn Serve>>>,
    ids: AtomicI64,
    state: Mutex<State>,
    /// Something is waiting to be written, or nothing more will be.
    writes: Notify,
    /// Less than [`PeerConfig::unread`] is waiting by now.
    reads: Notify,
    closed: CancellationToken,
    /// Why the other end can be written to no more, which is read for what it said last.
    unwritable: OnceLock<String>,
    /// Everything of this end is done: `Serve::closed` has returned.
    ended: AtomicBool,
}

#[derive(Default)]
struct State {
    pending: HashMap<i64, oneshot::Sender<Result<Value, CallError>>>,
    serving: HashMap<String, CancellationToken>,
    waiting: VecDeque<(Vec<u8>, bool)>,
    size: usize,
    /// How much of that is no notification.
    unread: usize,
    /// How many bytes were ever queued, and how many of them were written.
    queued: u64,
    written: u64,
    /// How often the notifications waiting were dropped.
    falls: u64,
    /// Written out, then closed: nothing queued after this was set is sent.
    flushing: bool,
    why: Option<String>,
}

impl Inner {
    fn lock(&self) -> MutexGuard<'_, State> {
        self.state.lock().unwrap_or_else(PoisonError::into_inner)
    }

    /// What serves this end, until all of it is done.
    fn serve(&self) -> Option<Arc<dyn Serve>> {
        let serve = self.serve.lock().unwrap_or_else(PoisonError::into_inner);
        serve.clone()
    }
}

impl Peer {
    /// Starts a conversation over a pair of pipes, on the runtime this is called in.
    pub fn new<R, W>(from: R, to: W, config: PeerConfig, serve: Arc<dyn Serve>) -> Self
    where
        R: AsyncRead + Send + Unpin + 'static,
        W: AsyncWrite + Send + Unpin + 'static,
    {
        let peer = Self(Arc::new(Inner {
            config,
            serve: Mutex::new(Some(serve)),
            ids: AtomicI64::new(1),
            state: Mutex::default(),
            writes: Notify::new(),
            reads: Notify::new(),
            closed: CancellationToken::new(),
            unwritable: OnceLock::new(),
            ended: AtomicBool::new(false),
        }));
        tokio::spawn(peer.clone().reads(BufReader::with_capacity(1 << 16, from)));
        tokio::spawn(peer.clone().written(to));
        peer
    }

    /// Whether two are the same end.
    pub fn is(&self, other: &Self) -> bool {
        Arc::ptr_eq(&self.0, &other.0)
    }

    /// Whether nothing can be sent any more, as the session has closed or the other end cannot be
    /// written to: what that said last may still be read, which [`Self::closed`] waits for.
    pub fn is_closed(&self) -> bool {
        self.0.closed.is_cancelled() || self.0.unwritable.get().is_some()
    }

    /// Waits for the session to close, when all the other end said was taken or let go of.
    pub async fn closed(&self) {
        self.0.closed.cancelled().await;
    }

    /// How many bytes this end was ever given to send, and how many of them went.
    pub fn traffic(&self) -> (u64, u64) {
        let state = self.0.lock();
        (state.queued, state.written)
    }

    /// How often more than [`PeerConfig::behind`] waited, for [`Self::notify_since`].
    pub fn falls(&self) -> u64 {
        self.0.lock().falls
    }

    /// What the pipe said as it failed, where that is what closed the session.
    pub fn why(&self) -> Option<String> {
        self.0.lock().why.clone()
    }

    /// Makes a call.
    pub fn request(&self, method: &str, params: Value) -> Result<Pending, CallError> {
        let id = self.0.ids.fetch_add(1, Ordering::Relaxed);
        let message = json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params});
        let Some(line) = line::encode(&message, self.0.config.longest) else {
            return Err(CallError::Refused(self.fault(
                code::TOO_LARGE,
                "That is more than a call here may carry.",
            )));
        };
        let (settles, answer) = oneshot::channel();
        {
            // Registered under the lock `close` takes, so that it is answered either way.
            let mut state = self.0.lock();
            if self.is_closed() || state.flushing {
                return Err(CallError::Unsent);
            }
            state.pending.insert(id, settles);
        }
        self.queue(line, false, None);
        Ok(Pending {
            peer: Arc::downgrade(&self.0),
            id,
            answer,
            done: false,
        })
    }

    /// Makes a call and waits for its answer. Dropped before it, the call is given up.
    pub async fn call(&self, method: &str, params: Value) -> Result<Value, CallError> {
        self.request(method, params)?.wait().await
    }

    /// Sends a notification. One too long for a line is dropped.
    pub fn notify(&self, method: &str, params: Value) -> Result<(), Closed> {
        self.notifies(method, params, None)
    }

    /// Sends a notification that follows on others, or drops it too where any were dropped since
    /// there were so many [`Self::falls`]: what is sent is then no more than the first of them.
    pub fn notify_since(&self, falls: u64, method: &str, params: Value) -> Result<(), Closed> {
        self.notifies(method, params, Some(falls))
    }

    fn notifies(&self, method: &str, params: Value, since: Option<u64>) -> Result<(), Closed> {
        if self.is_closed() {
            return Err(Closed);
        }
        let message = json!({"jsonrpc": "2.0", "method": method, "params": params});
        if let Some(line) = line::encode(&message, self.0.config.longest) {
            self.queue(line, true, since);
        }
        Ok(())
    }

    /// Closes the session now, whatever still waits to be written. Once.
    pub fn close(&self) {
        self.closes(None);
    }

    /// Writes what is queued now, then closes the session; nothing queued after this is sent.
    pub fn flush_then_close(&self) {
        self.0.lock().flushing = true;
        self.0.writes.notify_one();
    }

    fn closes(&self, why: Option<String>) {
        let (pending, serving) = {
            let mut state = self.0.lock();
            if self.0.closed.is_cancelled() {
                return;
            }
            self.0.closed.cancel();
            state.why = self.0.unwritable.get().cloned().or(why);
            state.waiting.clear();
            state.size = 0;
            state.unread = 0;
            (
                std::mem::take(&mut state.pending),
                std::mem::take(&mut state.serving),
            )
        };
        self.0.writes.notify_one();
        for settles in pending.into_values() {
            let _ = settles.send(Err(CallError::Closed));
        }
        for cancelled in serving.into_values() {
            cancelled.cancel();
        }
        if !self.0.ended.swap(true, Ordering::AcqRel) {
            if let Some(serve) = self.0.serve() {
                serve.closed();
            }
            // Dropped once the lock is let go of, as it may hold what holds this end.
            let mut held = self.0.serve.lock().unwrap_or_else(PoisonError::into_inner);
            let done = held.take();
            drop(held);
            drop(done);
        }
    }

    /// Sends nothing more, and asks for nothing more: what the other end said is still taken, but
    /// for its calls, which nobody could be answered.
    fn cannot_write(&self, why: String) {
        let mut state = self.0.lock();
        state.flushing = true;
        let _ = self.0.unwritable.set(why);
        state.waiting.clear();
        state.size = 0;
        state.unread = 0;
        drop(state);
        self.0.reads.notify_one();
    }

    fn cancels(&self, id: i64) {
        let _ = self.notify(self.0.config.cancel, json!({ "id": id }));
    }

    fn fault(&self, code: i64, message: &str) -> Fault {
        if !self.0.config.kinds {
            return Fault::new(code, message);
        }
        let kind = match code {
            code::PARSE => "ParseError",
            code::INVALID_REQUEST => "InvalidRequest",
            code::METHOD_NOT_FOUND => "MethodNotFound",
            code::INVALID_PARAMS => "InvalidParams",
            code::TOO_LARGE => "TooLarge",
            _ => "InternalError",
        };
        Fault::of(code, kind, message)
    }

    fn respond(&self, id: Value, outcome: Result<Value, Fault>) {
        let longest = self.0.config.longest;
        let line = |outcome: Result<Value, Fault>| {
            let message = match outcome {
                Ok(result) => json!({"jsonrpc": "2.0", "id": id, "result": result}),
                Err(fault) => json!({"jsonrpc": "2.0", "id": id, "error": fault.to_json()}),
            };
            line::encode(&message, longest)
        };
        let outcome = outcome.map_err(|fault| {
            if self.0.config.kinds && fault.kind().is_empty() {
                self.fault(fault.code, &fault.message)
            } else {
                fault
            }
        });
        let said = line(outcome).or_else(|| {
            line(Err(self.fault(
                code::TOO_LARGE,
                "That is more than an answer here may carry.",
            )))
        });
        if let Some(said) = said {
            self.queue(said, false, None);
        }
    }

    fn queue(&self, line: Vec<u8>, told: bool, since: Option<u64>) {
        let dropped = {
            let mut state = self.0.lock();
            let fell = since.is_some_and(|falls| falls != state.falls);
            if self.is_closed() || state.flushing || fell {
                return;
            }
            state.size += line.len();
            state.unread += if told { 0 } else { line.len() };
            state.queued += line.len() as u64;
            state.waiting.push_back((line, told));
            let over = self.0.config.behind.is_some_and(|most| state.size > most);
            over.then(|| {
                state.falls += 1;
                let (told, kept): (VecDeque<_>, VecDeque<_>) = std::mem::take(&mut state.waiting)
                    .into_iter()
                    .partition(|one| one.1);
                state.size = kept.iter().map(|one| one.0.len()).sum();
                state.waiting = kept;
                told.into_iter().map(|one| one.0).collect::<Vec<_>>()
            })
        };
        self.0.writes.notify_one();
        if let Some(dropped) = dropped {
            let peer = self.clone();
            // Off this caller, which may hold what ending a subscription waits on.
            tokio::spawn(async move {
                if let Some(serve) = peer.0.serve() {
                    serve.behind(&peer, dropped);
                }
            });
        }
    }

    async fn written<W>(self, mut to: W)
    where
        W: AsyncWrite + Send + Unpin,
    {
        loop {
            let next = {
                let mut state = self.0.lock();
                let next = state.waiting.pop_front();
                if let Some((line, told)) = &next {
                    state.size -= line.len();
                    state.unread -= if *told { 0 } else { line.len() };
                    self.0.reads.notify_one();
                }
                (next, state.flushing)
            };
            match next {
                (Some((line, _)), _) => {
                    let wrote = async {
                        to.write_all(&line).await?;
                        to.flush().await
                    };
                    let wrote: io::Result<()> = tokio::select! {
                        wrote = wrote => wrote,
                        () = self.closed() => break,
                    };
                    if let Err(why) = wrote {
                        self.cannot_write(why.to_string());
                        // Read to its end meanwhile, which closes this.
                        let _ = tokio::time::timeout(LAST, self.closed()).await;
                        self.close();
                        break;
                    }
                    self.0.lock().written += line.len() as u64;
                }
                (None, true) => {
                    self.closes(None);
                    break;
                }
                (None, false) if self.is_closed() => break,
                (None, false) => self.0.writes.notified().await,
            }
        }
        let _ = to.shutdown().await;
    }

    async fn reads<R>(self, mut from: BufReader<R>)
    where
        R: AsyncRead + Send + Unpin,
    {
        let config = &self.0.config;
        let why = loop {
            while config
                .unread
                .is_some_and(|most| self.0.lock().unread > most)
            {
                tokio::select! {
                    () = self.0.reads.notified() => {}
                    () = self.closed() => return,
                }
            }
            let read = tokio::select! {
                read = line::next(&mut from, config.longest, config.reads_past) => read,
                () = self.closed() => return,
            };
            match read {
                Ok(line::Read::Line(line)) => self.takes(&line),
                Ok(line::Read::TooLong) if config.reads_past => {
                    let said = "That is longer than a line may be.";
                    self.respond(Value::Null, Err(self.fault(code::TOO_LARGE, said)));
                }
                Ok(line::Read::TooLong | line::Read::End) => break None,
                Err(why) => break Some(why.to_string()),
            }
        };
        self.closes(why);
    }

    fn refuse(&self, id: Value, code: i64, message: &str) {
        self.respond(id, Err(self.fault(code, message)));
    }

    fn takes(&self, line: &[u8]) {
        const NONE: &str = "That is not a JSON-RPC 2.0 request.";
        let said: Value = match serde_json::from_slice(line) {
            Ok(said) => said,
            Err(_) => return self.refuse(Value::Null, code::PARSE, "Send JSON."),
        };
        let mut said = match said {
            Value::Object(said) => said,
            Value::Array(_) => {
                let one = "Send one request a line.";
                return self.refuse(Value::Null, code::INVALID_REQUEST, one);
            }
            _ => return self.refuse(Value::Null, code::INVALID_REQUEST, NONE),
        };
        if said.get("jsonrpc").and_then(Value::as_str) != Some("2.0") {
            return self.refuse(Value::Null, code::INVALID_REQUEST, NONE);
        }
        if said.contains_key("method") {
            self.called(said, whole::is_exact(line));
        } else if said.contains_key("id")
            && (said.contains_key("result") || said.contains_key("error"))
        {
            let id = said["id"].as_i64();
            let settles = id.and_then(|id| self.0.lock().pending.remove(&id));
            if let Some(settles) = settles {
                let _ = settles.send(match said.get("error") {
                    None | Some(Value::Null) => Ok(said.remove("result").unwrap_or(Value::Null)),
                    Some(error) => Err(CallError::Refused(Fault::from_json(error))),
                });
            }
        } else {
            self.refuse(Value::Null, code::INVALID_REQUEST, NONE);
        }
    }

    fn called(&self, mut said: Map<String, Value>, exact: bool) {
        const NONE: &str = "That is not a JSON-RPC 2.0 request.";
        let id = said.remove("id");
        let named = match said.remove("method") {
            Some(Value::String(method)) => Some(method),
            _ => None,
        };
        let params = match said.remove("params") {
            None => Some(Map::new()),
            Some(Value::Object(params)) => Some(params),
            Some(_) => None,
        };
        if id
            .as_ref()
            .is_some_and(|id| !(id.is_string() || id.is_i64() || id.is_u64()))
        {
            return self.refuse(Value::Null, code::INVALID_REQUEST, NONE);
        }
        let (Some(method), Some(params)) = (named, params) else {
            if let Some(id) = id {
                self.refuse(id, code::INVALID_REQUEST, NONE);
            }
            return;
        };
        if id.is_none() && method == self.0.config.cancel {
            let key = params.get("id").map(Value::to_string).unwrap_or_default();
            if let Some(cancelled) = self.0.lock().serving.get(&key) {
                cancelled.cancel();
            }
            return;
        }
        let cancelled = CancellationToken::new();
        if let Some(id) = &id {
            let mut state = self.0.lock();
            if self.is_closed() {
                return;
            }
            if state.serving.contains_key(&id.to_string()) {
                drop(state);
                let busy = "That id is in use by another call.";
                return self.refuse(Value::Null, code::INVALID_REQUEST, busy);
            }
            state.serving.insert(id.to_string(), cancelled.clone());
        }
        let Some(serve) = self.0.serve() else {
            return;
        };
        serve.serve(Call {
            peer: self.clone(),
            method,
            params,
            exact,
            id,
            cancelled,
            answered: false,
        });
    }
}

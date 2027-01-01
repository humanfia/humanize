//! A node's control channel.
//!
//! The controller speaks JSON-RPC 2.0 to the node, one object a line, as its client; the node
//! answers calls and sends notifications, and makes one call of its own: a cog's
//! `turn.callback`, which hands the controller a line a turn's callback connection sent
//! ([`Caller`]). `coganchor anchor --control stdio`
//! serves one channel on standard input and output, a carrier the controller trusts;
//! `coganchor anchor --control tcp:…` serves one per TCP connection, inside TLS-PSK under the
//! secret of its first line ([`serve_tcp`]), and `coganchor anchor|cog --listen unix:…` one per
//! connection to its Unix-domain socket ([`crate::node::daemon`]): all through [`Many`], each
//! channel with operations, edges and scopes of its own.
//!
//! One channel carries many turns and sessions at once: every call names the turn, the scope
//! or the edge it is of, and ending one ends nothing else of the channel's. A **scope** of an
//! anchor's channel ([`Scopes`]) is the exports one turn or session is served from, by the
//! channel's calls that give it as `scope` and by the requests on the channel's edges that
//! give it as their authority.
//!
//! This module serves `node.hello`, `node.configure`, `link.listen`, `link.dial`,
//! `link.signal`, `link.splice` and `link.close`, and sends `node.status` and `link.signal`.
//! The operations an anchor serves on its channel (`scope.*`, `fs.*`, `exec.*`, `tunnel.*`) and
//! the turns a cog runs (`turn.*`, `state.*`) go to the [`Ops`] of the channel.

use std::collections::HashMap;
use std::io;
use std::os::fd::OwnedFd;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicU8, Ordering};
use std::sync::{Arc, Mutex, MutexGuard};
use std::time::Duration;

use futures_util::{SinkExt, StreamExt};
use serde_json::{Map, Value, json};
use sha2::{Digest, Sha256};
use tokio::io::{AsyncRead, AsyncWrite};
use tokio::net::{TcpListener, TcpStream, UnixListener, UnixStream};
use tokio::sync::{mpsc, oneshot};
use tokio::time::timeout;
use tokio_util::codec::{FramedRead, FramedWrite, LinesCodec};

use crate::anchor::ExportTable;
use crate::node::edges::{
    BoxFuture, Carrier, Delivered, Edge, Edges, Lookup, Role, Scopes, Side, Signals, State, Way,
    Wiring, claim_socket, is_edge_name, release_socket,
};
use crate::node::queue::{Line, Queue};
use crate::node::relay;

/// The node protocol.
pub const PROTOCOL: &str = "3.9.0";

/// The node protocol this build says it speaks where it calls a node: the oldest whose nodes
/// serve it, since a node refuses a client newer than itself. What a later one added, a node says
/// it has by its own version ([`says_taken`]).
pub const SPOKEN: &str = "3.8.0";

/// The minor version from which on a controller has what a call hands on answered once it is
/// taken. One of before hands a turn one call after another, each once the last is answered: to it
/// each is answered as it is read, for a signal not to wait behind input nobody reads.
const WAITING: u64 = 8;

/// The minor version from which on a node says how much of its standard input a command's pipe
/// took (`ExecOut.taken`).
const TAKING: u64 = 9;

/// Whether a node of `protocol` says that.
pub fn says_taken(protocol: &str) -> bool {
    version(protocol).is_some_and(|(_, minor)| minor >= TAKING)
}

/// The longest line read, and so the longest written.
const MAX_LINE: usize = 32 * 1024 * 1024;

/// How long one TCP address is given to connect.
const CONNECTING: Duration = Duration::from_secs(10);
/// How long TLS-PSK is given to complete, and then HTTP/2 to start.
const HANDSHAKE: Duration = Duration::from_secs(30);
/// How long a p2p data channel is given to open.
const P2P: Duration = Duration::from_secs(60);

/// The longest path of an edge socket.
const SOCKET_PATH: usize = 103;

/// A refusal, as a JSON-RPC error.
#[derive(Debug, Clone)]
pub struct Refusal {
    pub code: i64,
    pub message: String,
    pub data: Option<Value>,
}

pub fn refuse(code: i64, message: impl Into<String>) -> Refusal {
    Refusal {
        code,
        message: message.into(),
        data: None,
    }
}

pub(crate) type Answer = Result<Value, Refusal>;

/// Sends one notification on the control channel: its method and params.
pub type Notify = Arc<dyn Fn(&str, Value) + Send + Sync>;

/// Calls the controller on the control channel: its method and params, answered with the
/// controller's result or its refusal; a channel that has ended is 503.
pub type Caller = Arc<dyn Fn(&str, Value) -> Asked + Send + Sync>;

/// A call made of the controller: awaited, its answer.
pub struct Asked {
    /// What the call is known by on the channel, as `session.cancel` names it.
    pub id: u64,
    answer: BoxFuture<Answer>,
}

impl Future for Asked {
    type Output = Answer;

    fn poll(
        mut self: std::pin::Pin<&mut Self>,
        cx: &mut std::task::Context<'_>,
    ) -> std::task::Poll<Answer> {
        self.answer.as_mut().poll(cx)
    }
}

/// What an operation is carried out against: the scopes of the channel it came on.
#[derive(Clone, Default)]
pub struct Context {
    pub scopes: Scopes,
    /// What calls the controller on the channel the operation came on.
    pub call: Option<Caller>,
    /// The lines that channel has still to write.
    pub(crate) queue: Arc<Queue>,
}

/// What became of a call that hands something on to a running command, tunnel or turn, which is
/// carried out in the order sent whenever it is answered.
pub enum Handed {
    /// Its answer.
    Now(Answer),
    /// What its answer is waited for with, apart from every other call.
    Later(BoxFuture<Answer>),
    /// The same of one that takes a while to carry out, whose answer every controller waits for.
    Soon(BoxFuture<Answer>),
}

/// The operations served on a control channel beside the node's own methods: an anchor's
/// `fs.*`, `exec.*` and `tunnel.*`, a cog's `turn.*`.
pub trait Ops: Send + Sync {
    /// Answers one call; `notify` sends the notifications it gives rise to.
    fn call(
        &self,
        method: &str,
        params: Map<String, Value>,
        notify: Notify,
        context: Context,
    ) -> BoxFuture<Answer>;
    /// Carries out at once, as it is read, a call that hands something on to a running command,
    /// tunnel or turn, so that those are carried out in the order sent; `None` for any other.
    fn at_once(&self, _method: &str, _params: &Map<String, Value>) -> Option<Handed> {
        None
    }
    /// The control channel has ended: end every program and tunnel it started.
    fn end(&self) {}
}

/// What a node is started as.
#[derive(Clone)]
pub struct Start {
    /// `Cog` or `Anchor`: the program it runs as.
    pub kind: Role,
    /// The exports given as `--export`, which then are all it serves.
    pub exports: Option<Arc<ExportTable>>,
    /// What it says of itself in `node.hello` beside its version, pid and role.
    pub about: Value,
    pub ops: Option<Arc<dyn Ops>>,
}

/// How far the channel has come: `node.hello` and `node.configure` come first.
const NEW: u8 = 0;
const GREETED: u8 = 1;
const CONFIGURED: u8 = 2;

/// A node, serving one control channel.
pub struct Node {
    start: Start,
    wiring: Wiring,
    out: mpsc::UnboundedSender<Line>,
    queue: Arc<Queue>,
    edges: Edges,
    /// The scopes open on this channel.
    scopes: Scopes,
    stage: AtomicU8,
    /// Whether the controller has what is handed on answered once it is taken ([`WAITING`]).
    waiting: AtomicBool,
    /// Set once the control channel has ended: nothing more is begun or brought up.
    over: AtomicBool,
    inner: Mutex<Inner>,
    /// The calls this node made of the controller and has not had answered, by id.
    calls: Mutex<HashMap<u64, oneshot::Sender<Answer>>>,
    ids: std::sync::atomic::AtomicU64,
}

#[derive(Default)]
struct Inner {
    role: Option<Role>,
    capabilities: Option<Vec<String>>,
    ice_servers: Vec<String>,
    /// Pairs carried as one: a hop and the edge riding it, or two spliced hops.
    rides: HashMap<String, String>,
}

/// Runs a node on the control channel `channel` (what were standard input and output), with
/// one runtime thread or many, returning its exit status once the channel ends.
pub fn main(start: Start, wiring: Wiring, channel: (OwnedFd, OwnedFd), threads: bool) -> i32 {
    let runtime = match runtime(threads) {
        Ok(runtime) => runtime,
        Err(error) => return crate::exit::failed(error),
    };
    let (reader, writer) = channel;
    runtime.block_on(serve(
        start,
        wiring,
        tokio::fs::File::from_std(std::fs::File::from(reader)),
        tokio::fs::File::from_std(std::fs::File::from(writer)),
    ));
    // Whatever still serves an edge goes with the runtime.
    runtime.shutdown_background();
    0
}

pub(crate) fn runtime(threads: bool) -> io::Result<tokio::runtime::Runtime> {
    if threads {
        tokio::runtime::Builder::new_multi_thread()
            .enable_all()
            .build()
    } else {
        tokio::runtime::Builder::new_current_thread()
            .enable_all()
            .build()
    }
}

/// Makes the operations of one more control channel.
pub type Fresh = Arc<dyn Fn() -> Arc<dyn Ops> + Send + Sync>;

/// Makes the operations of one more control channel and its wiring, from the node's wiring:
/// what a channel whose edges are delivered to its own operations is made with.
pub type Wired = Arc<dyn Fn(&Wiring) -> (Arc<dyn Ops>, Wiring) + Send + Sync>;

/// A node serving many control channels at once, each with operations ([`Fresh`]), edges and
/// exports of its own, and counting those still open.
#[derive(Clone)]
pub struct Many {
    start: Start,
    wiring: Wiring,
    fresh: Wired,
    open: Arc<tokio::sync::watch::Sender<usize>>,
    /// The operations of every channel made, while they last.
    made: Arc<Mutex<Vec<std::sync::Weak<dyn Ops>>>>,
}

/// Counts one channel as open for as long as it is held.
struct Open(Arc<tokio::sync::watch::Sender<usize>>);

impl Drop for Open {
    fn drop(&mut self) {
        self.0.send_modify(|open| *open -= 1);
    }
}

impl Many {
    pub fn new(start: Start, wiring: Wiring, fresh: Fresh) -> Many {
        Many::wired(
            start,
            wiring,
            Arc::new(move |wiring: &Wiring| (fresh(), wiring.clone())),
        )
    }

    /// A node each of whose channels is wired by `fresh` as it is made.
    pub fn wired(start: Start, wiring: Wiring, fresh: Wired) -> Many {
        Many {
            start,
            wiring,
            fresh,
            open: Arc::new(tokio::sync::watch::channel(0).0),
            made: Arc::default(),
        }
    }

    /// Ends the work of every channel still open: its programs and tunnels.
    pub fn end_all(&self) {
        let made: Vec<_> =
            std::mem::take(&mut *self.made.lock().unwrap_or_else(|e| e.into_inner()));
        for ops in made.iter().filter_map(std::sync::Weak::upgrade) {
            ops.end();
        }
    }

    /// How many channels are open, and word of every change.
    pub fn open(&self) -> tokio::sync::watch::Receiver<usize> {
        self.open.subscribe()
    }

    /// Serves one control channel on `reader` and `writer` until it ends, with operations of
    /// its own. It counts as open from this call on, before the future is first polled.
    pub fn serve<R, W>(
        &self,
        reader: R,
        writer: W,
    ) -> impl Future<Output = ()> + Send + 'static + use<R, W>
    where
        R: AsyncRead + Unpin + Send + 'static,
        W: AsyncWrite + Unpin + Send + 'static,
    {
        self.open.send_modify(|open| *open += 1);
        let open = Open(Arc::clone(&self.open));
        let mut start = self.start.clone();
        let (ops, wiring) = (self.fresh)(&self.wiring);
        {
            let mut made = self.made.lock().unwrap_or_else(|e| e.into_inner());
            made.retain(|ops| ops.strong_count() > 0);
            made.push(Arc::downgrade(&ops));
        }
        start.ops = Some(ops);
        async move {
            let _open = open;
            serve(start, wiring, reader, writer).await;
        }
    }

    /// [`Many::serve`] a connection whose first line is its `node.hello` call, served on as the
    /// channel's first; anything else -- no line within 30 seconds, one too long, or one that
    /// is no such call, a turn's `callback.hello` among them -- closes the connection.
    pub fn serve_greeted<R, W>(
        &self,
        reader: R,
        writer: W,
    ) -> impl Future<Output = ()> + Send + 'static + use<R, W>
    where
        R: AsyncRead + Unpin + Send + 'static,
        W: AsyncWrite + Unpin + Send + 'static,
    {
        use tokio::io::{AsyncBufReadExt as _, AsyncReadExt as _};
        // Counted as open from now on, as a channel is, while its first line is waited for.
        self.open.send_modify(|open| *open += 1);
        let open = Open(Arc::clone(&self.open));
        let many = self.clone();
        async move {
            let mut reader = tokio::io::BufReader::new(reader);
            let mut first = Vec::new();
            // A connection that says nothing for a while is no channel, and holds nothing open.
            let read = timeout(
                HANDSHAKE,
                (&mut reader)
                    .take(MAX_LINE as u64 + 1)
                    .read_until(b'\n', &mut first),
            )
            .await;
            let said = (matches!(read, Ok(Ok(_))) && first.ends_with(b"\n"))
                .then(|| serde_json::from_slice::<Value>(&first).ok())
                .flatten();
            let method = said.as_ref().and_then(|said| said.get("method"));
            if method.and_then(Value::as_str) != Some("node.hello") {
                return;
            }
            let channel = many.serve(std::io::Cursor::new(first).chain(reader), writer);
            drop(open);
            channel.await;
        }
    }
}

/// `coganchor anchor --control tcp:…`: serves a control channel on every connection to
/// `listener`, each inside TLS-PSK under `secret` and with operations and edges of its own,
/// until interrupted.
pub fn serve_tcp(many: Many, listener: std::net::TcpListener, secret: String) -> i32 {
    let runtime = match runtime(true) {
        Ok(runtime) => runtime,
        Err(error) => return crate::exit::failed(error),
    };
    let identity = match many.wiring.psk.identity(&secret) {
        Ok(identity) => identity,
        Err(error) => return crate::exit::failed(error),
    };
    runtime.block_on(async move {
        let _ = listener.set_nonblocking(true);
        let listener = match TcpListener::from_std(listener) {
            Ok(listener) => listener,
            Err(error) => return crate::exit::failed(error),
        };
        loop {
            let Ok((stream, peer)) = listener.accept().await else {
                tokio::time::sleep(Duration::from_millis(100)).await;
                continue;
            };
            let many = many.clone();
            let (secret, identity) = (secret.clone(), identity.clone());
            tokio::spawn(async move {
                let _ = stream.set_nodelay(true);
                let lookup: Lookup =
                    Arc::new(move |offered: &str| (offered == identity).then(|| secret.clone()));
                let secured =
                    within(HANDSHAKE, many.wiring.psk.answer(Box::new(stream), lookup)).await;
                match secured {
                    Ok((_, carrier)) => {
                        let (reader, writer) = tokio::io::split(carrier);
                        many.serve(reader, writer).await;
                    }
                    Err(error) => tracing::warn!("control connection from {peer}: {error}"),
                }
            });
        }
    })
}

/// Serves the control channel on `reader` and `writer` until it ends, then ends every edge,
/// program and tunnel of it.
pub async fn serve<R, W>(start: Start, wiring: Wiring, reader: R, writer: W)
where
    R: AsyncRead + Unpin + Send + 'static,
    W: AsyncWrite + Unpin + Send + 'static,
{
    let (out, mut outgoing) = mpsc::unbounded_channel::<Line>();
    let writing = tokio::spawn(async move {
        let mut lines = FramedWrite::new(writer, LinesCodec::new());
        while let Some(line) = outgoing.recv().await {
            if lines.send(&line).await.is_err() {
                break;
            }
        }
    });
    let scopes = Scopes::new(start.exports.clone());
    let node = Arc::new(Node {
        start,
        wiring,
        out,
        queue: Arc::default(),
        edges: Edges::default(),
        scopes,
        stage: AtomicU8::new(NEW),
        waiting: AtomicBool::new(false),
        over: AtomicBool::new(false),
        inner: Mutex::default(),
        calls: Mutex::default(),
        ids: std::sync::atomic::AtomicU64::new(1),
    });
    let mut lines = FramedRead::new(reader, LinesCodec::new_with_max_length(MAX_LINE));
    // A line too long, not UTF-8, not JSON or a batch ends the channel as its end does.
    while let Some(Ok(line)) = lines.next().await {
        if !node.take(&line) {
            break;
        }
    }
    {
        // Under the edges' lock, so that a call still under way begins and brings up nothing
        // once the edges are closed.
        let _edges = node.edges.lock();
        node.over.store(true, Ordering::SeqCst);
    }
    node.edges.close_all();
    // Every call still waiting is answered as the channel's end.
    node.calls
        .lock()
        .unwrap_or_else(std::sync::PoisonError::into_inner)
        .clear();
    if let Some(ops) = node.start.ops.clone() {
        ended(ops).await;
    }
    drop(node);
    // What is answered already still goes out, for as long as the other side takes it.
    let aborting = writing.abort_handle();
    if timeout(Duration::from_secs(1), writing).await.is_err() {
        aborting.abort();
    }
}

/// Ends the work of `ops`, which looks at every process of this machine: on a thread of its own,
/// so that no other channel waits for that, nor it for a thread others have.
async fn ended(ops: Arc<dyn Ops>) {
    let runtime = tokio::runtime::Handle::current();
    let (done, told) = oneshot::channel::<()>();
    let ending = Arc::clone(&ops);
    let began = std::thread::Builder::new()
        .name("channel-end".into())
        .spawn(move || {
            let _within = runtime.enter();
            ending.end();
            drop(done);
        });
    match began {
        Ok(_) => drop(told.await),
        Err(_) => ops.end(),
    }
}

/// Carries out `work`, which may wait for a file system, apart from the runtime's threads.
pub(crate) fn apart(work: impl FnOnce() -> Answer + Send + 'static) -> BoxFuture<Answer> {
    Box::pin(async move {
        tokio::task::spawn_blocking(work)
            .await
            .unwrap_or_else(|e| Err(refuse(-32603, format!("Something went wrong here: {e}"))))
    })
}

impl Node {
    fn inner(&self) -> MutexGuard<'_, Inner> {
        self.inner
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
    }

    fn notify(&self, method: &str, params: Value) {
        self.say(json!({"jsonrpc": "2.0", "method": method, "params": params}));
    }

    fn say(&self, line: Value) {
        let _ = self.out.send(self.queue.line(&line));
    }

    /// Answers the call `id`: with a refusal, where its answer is longer than a line may be.
    fn answer(&self, id: Value, answer: Answer) {
        let line = self.queue.line(&Self::answering(&id, answer));
        if line.as_ref().len() <= MAX_LINE {
            let _ = self.out.send(line);
            return;
        }
        drop(line);
        let refused = refuse(413, "That is more than an answer here may carry.");
        self.say(Self::answering(&id, Err(refused)));
    }

    fn answering(id: &Value, answer: Answer) -> Value {
        match answer {
            Ok(result) => json!({"jsonrpc": "2.0", "id": id, "result": result}),
            Err(refusal) => {
                let mut error = json!({"code": refusal.code, "message": refusal.message});
                if let Some(data) = refusal.data {
                    error["data"] = data;
                }
                json!({"jsonrpc": "2.0", "id": id, "error": error})
            }
        }
    }

    fn up(&self, edge: &str, way: Way) {
        self.notify(
            "node.status",
            json!({"edge": edge, "state": "up", "carrier": way.name()}),
        );
    }

    fn role(&self) -> Role {
        self.inner().role.unwrap_or(self.start.kind)
    }

    /// Takes one line from the controller; false where it ends the channel.
    fn take(self: &Arc<Self>, line: &str) -> bool {
        let Ok(message) = serde_json::from_str::<Value>(line) else {
            return false;
        };
        let not_rpc = || refuse(-32600, "That is not a JSON-RPC 2.0 request.");
        let Value::Object(message) = message else {
            // A batch, or no object at all.
            return false;
        };
        let id = message.get("id").cloned();
        let callable = match &id {
            Some(Value::String(_)) => true,
            Some(Value::Number(n)) => n.is_i64() || n.is_u64(),
            _ => false,
        };
        let reply_to = id.clone().filter(|_| callable).unwrap_or(Value::Null);
        if message.get("jsonrpc") != Some(&Value::from("2.0")) {
            self.answer(reply_to.clone(), Err(not_rpc()));
            return true;
        }
        let Some(method) = message.get("method") else {
            if message.contains_key("result") || message.contains_key("error") {
                self.answered(&message);
            } else {
                self.answer(reply_to.clone(), Err(not_rpc()));
            }
            return true;
        };
        let params = match message.get("params") {
            None => Some(Map::new()),
            Some(Value::Object(params)) => Some(params.clone()),
            Some(_) => None,
        };
        let Some(id) = id else {
            if let (Some(method), Some(params)) = (method.as_str(), params) {
                self.notified(method, &params);
            }
            return true;
        };
        let (true, Some(method)) = (callable, method.as_str().map(str::to_owned)) else {
            self.answer(reply_to.clone(), Err(not_rpc()));
            return true;
        };
        let Some(params) = params else {
            self.answer(id, Err(typed(&method, "params", "object")));
            return true;
        };
        match (method.as_str(), self.stage.load(Ordering::SeqCst)) {
            ("node.hello", _) => self.answer(id, self.hello(&params)),
            ("node.configure", GREETED | CONFIGURED) => {
                let configured = self.configure(&params);
                if configured.is_ok() {
                    self.stage.store(CONFIGURED, Ordering::SeqCst);
                }
                self.answer(id, configured);
            }
            (_, CONFIGURED) => {
                if self.served(&method)
                    && let Some(ops) = &self.start.ops
                    && let Some(handed) = ops.at_once(&method, &params)
                {
                    match handed {
                        Handed::Now(answer) => self.answer(id, answer),
                        Handed::Later(_) if !self.waiting.load(Ordering::SeqCst) => {
                            self.answer(id, Ok(json!({})));
                        }
                        Handed::Later(answer) | Handed::Soon(answer) => {
                            let node = self.clone();
                            tokio::spawn(async move { node.answer(id, answer.await) });
                        }
                    }
                    return true;
                }
                let node = self.clone();
                tokio::spawn(async move {
                    let answer = node.call(&method, params).await;
                    node.answer(id, answer);
                });
            }
            _ => self.answer(
                id,
                Err(refuse(
                    -32600,
                    "The controller says node.hello and node.configure first.",
                )),
            ),
        }
        true
    }

    /// Takes the controller's answer to a call this node made; one to no call is ignored.
    fn answered(&self, message: &Map<String, Value>) {
        let Some(id) = message.get("id").and_then(Value::as_u64) else {
            return;
        };
        let waiting = self
            .calls
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
            .remove(&id);
        let Some(waiting) = waiting else {
            return;
        };
        let answer = match (message.get("result"), message.get("error")) {
            (Some(result), _) => Ok(result.clone()),
            (None, Some(error)) => Err(Refusal {
                code: error.get("code").and_then(Value::as_i64).unwrap_or(-32603),
                message: error
                    .get("message")
                    .and_then(Value::as_str)
                    .unwrap_or("The controller refused.")
                    .to_owned(),
                data: error.get("data").cloned(),
            }),
            (None, None) => return,
        };
        let _ = waiting.send(answer);
    }

    /// What calls the controller on this channel, holding the node only weakly.
    fn caller(self: &Arc<Self>) -> Caller {
        let node = Arc::downgrade(self);
        Arc::new(move |method: &str, params: Value| {
            let gone = || refuse(503, "The control channel has ended.");
            let refused = |id, why| Asked {
                id,
                answer: Box::pin(async move { Err(why) }),
            };
            let Some(node) = node.upgrade() else {
                return refused(0, gone());
            };
            let id = node.ids.fetch_add(1, Ordering::Relaxed);
            let asked = json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params});
            let line = node.queue.line(&asked);
            if line.as_ref().len() > MAX_LINE {
                tracing::warn!("refused a {method} longer than a line");
                let why = "That is more than a call here may carry.";
                return refused(id, refuse(413, why));
            }
            let (told, answer) = oneshot::channel();
            {
                let mut calls = node
                    .calls
                    .lock()
                    .unwrap_or_else(std::sync::PoisonError::into_inner);
                if node.over.load(Ordering::SeqCst) {
                    return refused(id, gone());
                }
                calls.insert(id, told);
            }
            let _ = node.out.send(line);
            drop(node);
            Asked {
                id,
                answer: Box::pin(async move { answer.await.unwrap_or_else(|_| Err(gone())) }),
            }
        })
    }

    async fn call(self: &Arc<Self>, method: &str, params: Map<String, Value>) -> Answer {
        match method {
            "link.listen" => self.listen(&params).await,
            "link.dial" => self.dial(&params).await,
            "link.splice" => self.splice(&params),
            "link.close" => self.close(&params),
            _ => {
                let served = self.served(method);
                match (&self.start.ops, served) {
                    (Some(ops), true) => {
                        let (out, queue) = (self.out.clone(), Arc::clone(&self.queue));
                        let notify: Notify = Arc::new(move |method: &str, params: Value| {
                            let said =
                                json!({"jsonrpc": "2.0", "method": method, "params": params});
                            let _ = out.send(queue.line(&said));
                        });
                        let context = Context {
                            scopes: self.scopes.clone(),
                            call: Some(self.caller()),
                            queue: Arc::clone(&self.queue),
                        };
                        ops.call(method, params, notify, context).await
                    }
                    _ => Err(refuse(-32601, format!("There is no method {method}."))),
                }
            }
        }
    }

    /// Whether this node's configured capabilities or role serve `method` on its operations.
    fn served(&self, method: &str) -> bool {
        if let Some(caps) = self.inner().capabilities.as_ref() {
            if ["scope.", "fs.", "exec.", "tunnel."]
                .iter()
                .any(|prefix| method.starts_with(prefix))
            {
                return caps.iter().any(|c| c == "work");
            }
            if ["turn.", "state.", "home."]
                .iter()
                .any(|one| method.starts_with(one))
            {
                return caps.iter().any(|c| c == "harness");
            }
            if method.starts_with("flow.") {
                return caps.iter().any(|c| c == "flow");
            }
            return false;
        }
        match self.role() {
            Role::Anchor => ["scope.", "fs.", "exec.", "tunnel."]
                .iter()
                .any(|prefix| method.starts_with(prefix)),
            Role::Cog => ["turn.", "state.", "home."]
                .iter()
                .any(|one| method.starts_with(one)),
            Role::Relay => false,
        }
    }

    /// Capabilities advertised by this node in `node.hello`.
    fn advertised_capabilities(&self) -> Vec<String> {
        if let Some(arr) = self
            .start
            .about
            .get("capabilities")
            .and_then(Value::as_array)
        {
            let caps: Vec<String> = arr
                .iter()
                .filter_map(Value::as_str)
                .map(str::to_owned)
                .collect();
            if !caps.is_empty() {
                return caps;
            }
        }
        match self.start.kind {
            Role::Anchor => vec!["work".to_owned()],
            Role::Cog => vec!["harness".to_owned()],
            Role::Relay => Vec::new(),
        }
    }

    fn notified(self: &Arc<Self>, method: &str, params: &Map<String, Value>) {
        // A notification whose method this node does not know is ignored.
        if method == "link.signal" && self.stage.load(Ordering::SeqCst) == CONFIGURED {
            self.signalled(params);
        }
    }

    fn hello(&self, params: &Map<String, Value>) -> Answer {
        let protocol = text("node.hello", params, "protocol")?;
        let Some((major, minor)) = version(&protocol) else {
            return Err(refuse(-32602, "node.hello takes protocol as a version."));
        };
        let (own_major, own_minor) = version(PROTOCOL).unwrap_or_default();
        if major != own_major || minor > own_minor {
            return Err(Refusal {
                code: 426,
                message: format!(
                    "the target speaks protocol {PROTOCOL}, this Humanize speaks {protocol}"
                ),
                data: Some(json!({"protocol": PROTOCOL})),
            });
        }
        self.waiting.store(minor >= WAITING, Ordering::SeqCst);
        let _ = self
            .stage
            .compare_exchange(NEW, GREETED, Ordering::SeqCst, Ordering::SeqCst);
        let exports = self
            .scopes
            .given()
            .map_or_else(|| json!([]), |table| table.hello());
        let mut said = json!({
            "version": concat!("coganchor ", env!("CARGO_PKG_VERSION")),
            "protocol": PROTOCOL,
            "pid": std::process::id(),
            "role": self.role().name(),
            "capabilities": self.advertised_capabilities(),
            "exports": exports,
            "machine_id": machine_id(),
            "uid": nix::unistd::geteuid().as_raw(),
        });
        if let (Value::Object(said), Value::Object(about)) = (&mut said, &self.start.about) {
            for (key, value) in about {
                said.entry(key.clone()).or_insert_with(|| value.clone());
            }
        }
        Ok(said)
    }

    fn configure(&self, params: &Map<String, Value>) -> Answer {
        const METHOD: &str = "node.configure";
        takes(
            METHOD,
            params,
            &["role", "capabilities", "edge_secrets", "ice_servers"],
        )?;
        let advertised = self.advertised_capabilities();
        let is_unified = self
            .start
            .about
            .get("capabilities")
            .and_then(Value::as_array)
            .is_some();

        let parsed_caps: Option<Vec<String>> = match params.get("capabilities") {
            None | Some(Value::Null) => None,
            Some(Value::Array(arr)) => {
                if arr.is_empty() {
                    return Err(refuse(
                        -32602,
                        "node.configure takes capabilities as a non-empty array.",
                    ));
                }
                let mut caps = Vec::with_capacity(arr.len());
                for item in arr {
                    let Some(cap) = item.as_str() else {
                        return Err(typed(
                            METHOD,
                            "capabilities",
                            "an array of capability names",
                        ));
                    };
                    if !matches!(cap, "work" | "harness" | "flow") {
                        return Err(refuse(400, format!("Unknown capability {cap:?}.")));
                    }
                    if caps.iter().any(|existing: &String| existing == cap) {
                        return Err(refuse(
                            -32602,
                            format!("Duplicate capability {cap:?} in node.configure."),
                        ));
                    }
                    if !advertised.iter().any(|allowed| allowed == cap) {
                        return Err(refuse(
                            400,
                            format!("This node does not support capability {cap:?}."),
                        ));
                    }
                    caps.push(cap.to_owned());
                }
                Some(caps)
            }
            Some(_) => return Err(typed(METHOD, "capabilities", "array")),
        };

        let parsed_role: Option<Role> = match params.get("role") {
            None | Some(Value::Null) => None,
            Some(Value::String(said)) => {
                let role = Role::named(said)
                    .filter(|role| {
                        if is_unified {
                            match role {
                                Role::Anchor => advertised.iter().any(|c| c == "work"),
                                Role::Cog => advertised.iter().any(|c| c == "harness"),
                                Role::Relay => true,
                            }
                        } else {
                            match self.start.kind {
                                Role::Cog => *role == Role::Cog,
                                _ => *role != Role::Cog,
                            }
                        }
                    })
                    .ok_or_else(|| refuse(400, format!("This node cannot be a {said}.")))?;
                Some(role)
            }
            Some(_) => return Err(typed(METHOD, "role", "text")),
        };

        if parsed_caps.is_none() && parsed_role.is_none() {
            return Err(refuse(-32602, "node.configure needs capabilities or role."));
        }

        let effective_caps: Vec<String> = match parsed_caps {
            Some(caps) => caps,
            None => match parsed_role.unwrap() {
                Role::Anchor => vec!["work".to_owned()],
                Role::Cog => vec!["harness".to_owned()],
                Role::Relay => Vec::new(),
            },
        };
        let effective_role: Role = match parsed_role {
            Some(role) => role,
            None => {
                if effective_caps.iter().any(|c| c == "work") {
                    Role::Anchor
                } else {
                    Role::Cog
                }
            }
        };

        {
            let inner = self.inner();
            if let Some(first_caps) = inner.capabilities.as_ref() {
                let mut a = first_caps.clone();
                let mut b = effective_caps.clone();
                a.sort();
                b.sort();
                if a != b {
                    return Err(refuse(409, "A node keeps its role."));
                }
            }
            if inner.role.is_some_and(|first| first != effective_role) {
                return Err(refuse(409, "A node keeps its role."));
            }
        }
        let role = effective_role;
        let mut secrets = Vec::new();
        match params.get("edge_secrets") {
            None | Some(Value::Null) => {}
            Some(Value::Object(given)) => {
                for (edge, secret) in given {
                    if !is_edge_name(edge) {
                        return Err(refuse(400, format!("{edge:?} is not an edge name.")));
                    }
                    let keyed = match secret {
                        Value::Null => None,
                        Value::String(secret) => {
                            let identity = self.wiring.psk.identity(secret).map_err(|_| {
                                refuse(400, format!("The secret of {edge} is not a secret."))
                            })?;
                            Some((secret.clone(), identity))
                        }
                        _ => return Err(typed(METHOD, "edge_secrets", "an object of texts")),
                    };
                    secrets.push((edge.clone(), keyed));
                }
            }
            Some(_) => return Err(typed(METHOD, "edge_secrets", "object")),
        }
        let ice_servers = match params.get("ice_servers") {
            None | Some(Value::Null) => None,
            Some(Value::Array(all)) => Some(
                all.iter()
                    // A URL, or a server `{urls, username?, credential?}` kept as its JSON.
                    .map(|one| match one {
                        Value::String(url) => Some(url.clone()),
                        Value::Object(said) if said.contains_key("urls") => Some(one.to_string()),
                        _ => None,
                    })
                    .collect::<Option<Vec<_>>>()
                    .ok_or_else(|| typed(METHOD, "ice_servers", "an array of URLs and servers"))?,
            ),
            Some(_) => return Err(typed(METHOD, "ice_servers", "array")),
        };
        let mut forgotten = Vec::new();
        {
            let mut edges = self.edges.lock();
            for (name, keyed) in secrets {
                match (keyed, edges.get_mut(&name)) {
                    (Some((secret, identity)), Some(known)) => {
                        known.secret = secret;
                        known.identity = identity;
                    }
                    (Some((secret, identity)), None) => {
                        edges.insert(name, Edge::new(secret, identity));
                    }
                    (None, Some(known)) => {
                        if known.close() {
                            forgotten.push(name.clone());
                        }
                        edges.remove(&name);
                    }
                    (None, None) => {}
                }
            }
        }
        {
            let mut inner = self.inner();
            inner.role = Some(role);
            inner.capabilities = Some(effective_caps);
            if let Some(ice_servers) = ice_servers {
                inner.ice_servers = ice_servers;
            }
        }
        for name in forgotten {
            self.closed(&name, "The controller forgot its secret.");
        }
        Ok(json!({}))
    }

    /// The edge named `edge` in `params`, which must be keyed, with its side.
    fn edge(&self, method: &str, params: &Map<String, Value>) -> Result<(String, Side), Refusal> {
        let edge = text(method, params, "edge")?;
        let side = text(method, params, "side")?;
        let side = Side::named(&side).ok_or_else(|| typed(method, "side", "client or server"))?;
        if !self.edges.lock().contains_key(&edge) {
            return Err(refuse(404, format!("There is no edge {edge}.")));
        }
        Ok((edge, side))
    }

    /// Starts `way` on `edge` as `side`.
    fn begin(&self, edge: &str, way: Way, side: Side, hop: bool) -> Result<(), Refusal> {
        let relay = self.role() == Role::Relay;
        let mut edges = self.edges.lock();
        if self.over.load(Ordering::SeqCst) {
            return Err(refuse(503, "The control channel has ended."));
        }
        let Some(known) = edges.get_mut(edge) else {
            return Err(refuse(404, format!("There is no edge {edge}.")));
        };
        known.begin(way).map_err(|why| refuse(409, why))?;
        known.side = side;
        known.hop = hop || relay;
        Ok(())
    }

    fn failed(&self, edge: &str, way: Way) {
        if let Some(known) = self.edges.lock().get_mut(edge) {
            known.fail(way);
        }
        // A hop an attempt took went with it.
        let hops: Vec<String> = {
            let mut inner = self.inner();
            let mut hops = Vec::new();
            inner.rides.retain(|hop, rider| {
                let under = rider == edge;
                if under {
                    hops.push(hop.clone());
                }
                !under
            });
            hops
        };
        for hop in hops {
            let was_up = self
                .edges
                .lock()
                .get_mut(&hop)
                .is_some_and(|known| known.close());
            if was_up {
                self.closed(&hop, "The edge it carried could not be opened.");
            }
        }
    }

    /// Runs TLS-PSK on `carrier` as `edge`'s side: the client side as TLS client, the server
    /// side as TLS server admitting the edge's identity alone.
    async fn secure(&self, edge: &str, carrier: Carrier) -> io::Result<Carrier> {
        let found = self
            .edges
            .lock()
            .get(edge)
            .map(|known| (known.side, known.secret.clone(), known.identity.clone()));
        let (side, secret, identity) =
            found.ok_or_else(|| io::Error::new(io::ErrorKind::NotFound, "the edge is gone"))?;
        match side {
            Side::Client => within(HANDSHAKE, self.wiring.psk.offer(carrier, secret)).await,
            Side::Server => {
                let lookup: Lookup =
                    Arc::new(move |offered: &str| (offered == identity).then(|| secret.clone()));
                within(HANDSHAKE, self.wiring.psk.answer(carrier, lookup))
                    .await
                    .map(|(_, carrier)| carrier)
            }
        }
    }

    /// Secures `carrier` and makes `edge` up on it.
    async fn carry(self: &Arc<Self>, edge: &str, way: Way, carrier: Carrier) -> io::Result<()> {
        let secured = self.secure(edge, carrier).await?;
        self.arrive(edge, way, secured).await
    }

    /// An edge has its carrier, TLS-PSK up: a hop is held, a direct edge handed on and up once
    /// its HTTP/2 connection is.
    async fn arrive(self: &Arc<Self>, edge: &str, way: Way, carrier: Carrier) -> io::Result<()> {
        let moved_on =
            || io::Error::new(io::ErrorKind::ConnectionAborted, "it was closed meanwhile");
        let scopes = self.scopes.clone();
        let role = self.role();
        let ready = {
            let mut edges = self.edges.lock();
            let Some(known) = edges.get_mut(edge) else {
                return Err(moved_on());
            };
            if self.over.load(Ordering::SeqCst) || !known.establish(way) {
                return Err(moved_on());
            }
            if known.hop {
                known.held = Some(carrier);
                known.said_up = true;
                None
            } else {
                let (ready, readied) = oneshot::channel();
                let serving = (self.wiring.deliver)(Delivered {
                    edge: edge.to_owned(),
                    role,
                    side: known.side,
                    way,
                    carrier,
                    scopes,
                    ready,
                });
                let node = self.clone();
                let name = edge.to_owned();
                let task = tokio::spawn(async move {
                    serving.await;
                    node.ended(&name);
                });
                known.task = Some(task.abort_handle());
                Some(readied)
            }
        };
        if let Some(readied) = ready {
            if !matches!(timeout(HANDSHAKE, readied).await, Ok(Ok(()))) {
                // Still being tried: another connection of the attempt may yet carry it.
                if let Some(known) = self.edges.lock().get_mut(edge) {
                    known.unready();
                }
                return Err(io::Error::new(
                    io::ErrorKind::ConnectionAborted,
                    "its HTTP/2 connection did not start",
                ));
            }
            let mut edges = self.edges.lock();
            match edges.get_mut(edge) {
                Some(known) if matches!(known.state, State::Up(_)) => known.said_up = true,
                _ => return Err(moved_on()),
            }
        }
        self.up(edge, way);
        Ok(())
    }

    /// An up edge's connection has ended.
    fn ended(&self, edge: &str) {
        let was_up = match self.edges.lock().get_mut(edge) {
            // Its own task is the one ending: nothing to abort. One that ends before it is up
            // is left to `arrive`, which then finds it not ready.
            Some(known) if known.said_up => {
                known.task = None;
                known.close()
            }
            Some(known) => {
                known.task = None;
                false
            }
            None => false,
        };
        if was_up {
            self.closed(edge, "Its connection ended.");
        }
    }

    /// Says `edge` closed, and closes what is carried as one with it: the edge riding a hop,
    /// the hop an edge rides, the hop spliced to a hop.
    fn closed(&self, edge: &str, why: &str) {
        let linked = {
            let mut inner = self.inner();
            let mut linked: Vec<String> = inner.rides.remove(edge).into_iter().collect();
            inner.rides.retain(|hop, rider| {
                let under = rider == edge;
                if under {
                    linked.push(hop.clone());
                }
                !under
            });
            linked
        };
        self.notify(
            "node.status",
            json!({"edge": edge, "state": "closed", "why": why}),
        );
        for other in linked {
            let was_up = self
                .edges
                .lock()
                .get_mut(&other)
                .is_some_and(|known| known.close());
            if was_up {
                self.closed(
                    &other,
                    &format!("{edge} closed, which it was carried with."),
                );
            }
        }
    }

    async fn listen(self: &Arc<Self>, params: &Map<String, Value>) -> Answer {
        const METHOD: &str = "link.listen";
        takes(
            METHOD,
            params,
            &["edge", "side", "tcp", "p2p", "unix", "hop"],
        )?;
        let (edge, side) = self.edge(METHOD, params)?;
        let tcp = flag(METHOD, params, "tcp")?.unwrap_or(true);
        let p2p = flag(METHOD, params, "p2p")?.unwrap_or(false);
        let unix = flag(METHOD, params, "unix")?.unwrap_or(false);
        let hop = flag(METHOD, params, "hop")?.unwrap_or(false);
        let way = match (unix, tcp, p2p) {
            (true, _, _) => Way::Unix,
            (_, true, _) => Way::Tcp,
            (_, _, true) => Way::P2p,
            _ => {
                return Err(refuse(
                    -32602,
                    "link.listen needs one of tcp, p2p and unix.",
                ));
            }
        };
        if p2p && self.wiring.p2p.is_none() {
            return Err(refuse(503, "This node has no p2p carrier."));
        }
        let path = if unix {
            let path = socket_path(&edge)
                .map_err(|why| refuse(503, format!("No edge socket can be made here: {why}")))?;
            if path.as_os_str().len() > SOCKET_PATH {
                return Err(refuse(
                    409,
                    "The edge socket path is longer than 103 bytes.",
                ));
            }
            Some(path)
        } else {
            None
        };
        self.begin(&edge, way, side, hop)?;
        if p2p && let Some(known) = self.edges.lock().get_mut(&edge) {
            known.answering = true;
        }
        let listened = async {
            let mut tcp_said = Value::Null;
            let mut unix_said = Value::Null;
            if let Some(path) = &path {
                if !claim_socket(path) {
                    return Err(io::Error::new(
                        io::ErrorKind::AddrInUse,
                        "another edge of this process has its socket",
                    ));
                }
                let _ = std::fs::remove_file(path);
                let listener = match UnixListener::bind(path) {
                    Ok(listener) => listener,
                    Err(error) => {
                        release_socket(path);
                        return Err(error);
                    }
                };
                std::fs::set_permissions(path, std::fs::Permissions::from_mode(0o600))?;
                match self.edges.lock().get_mut(&edge) {
                    Some(known) if known.state == State::Trying => {
                        known.socket = Some(path.clone());
                    }
                    _ => release_socket(path),
                }
                self.accept(&edge, Listening::Unix(listener));
                unix_said = Value::from(path.to_string_lossy().into_owned());
            }
            if tcp {
                let listener = TcpListener::bind(("0.0.0.0", 0)).await?;
                let port = listener.local_addr()?.port();
                self.accept(&edge, Listening::Tcp(listener));
                tcp_said = json!(addresses(port));
            }
            io::Result::Ok(json!({"tcp": tcp_said, "unix": unix_said}))
        };
        match listened.await {
            Ok(said) => Ok(said),
            Err(why) => {
                self.failed(&edge, way);
                Err(refuse(
                    503,
                    format!("The edge {edge} cannot be listened for: {why}"),
                ))
            }
        }
    }

    /// Accepts on a listener of `edge` until the edge is up or closed, which aborts it: each
    /// connection is secured as the edge's side, and the first to succeed carries the edge.
    fn accept(self: &Arc<Self>, edge: &str, listening: Listening) {
        let way = listening.way();
        let node = Arc::downgrade(self);
        let name = edge.to_owned();
        let task = tokio::spawn(async move {
            loop {
                let Ok(carrier) = listening.next().await else {
                    tokio::time::sleep(Duration::from_millis(100)).await;
                    continue;
                };
                let Some(node) = node.upgrade() else { return };
                let name = name.clone();
                // Not aborted with the listener: the connection that makes the edge up is the
                // one whose arrival stops the listener.
                tokio::spawn(async move {
                    if let Err(why) = node.carry(&name, way, carrier).await {
                        tracing::info!("a connection for edge {name} was not admitted: {why}");
                    }
                });
            }
        });
        let mut edges = self.edges.lock();
        match edges.get_mut(edge) {
            Some(known) if known.state == State::Trying => {
                known.listeners.push(task.abort_handle());
            }
            _ => task.abort(),
        }
    }

    async fn dial(self: &Arc<Self>, params: &Map<String, Value>) -> Answer {
        const METHOD: &str = "link.dial";
        takes(
            METHOD,
            params,
            &["edge", "side", "tcp", "p2p", "unix", "via", "hop"],
        )?;
        let (edge, side) = self.edge(METHOD, params)?;
        let hop = flag(METHOD, params, "hop")?.unwrap_or(false);
        let given: Vec<&str> = ["tcp", "p2p", "unix", "via"]
            .into_iter()
            .filter(|way| params.contains_key(*way))
            .collect();
        let [given] = given[..] else {
            return Err(refuse(
                -32602,
                "link.dial needs exactly one of tcp, p2p, unix and via.",
            ));
        };
        let (way, opened) = match given {
            "tcp" => {
                let Some(tcp) = params["tcp"].as_array().and_then(|all| {
                    all.iter()
                        .map(|one| one.as_str().map(str::to_owned))
                        .collect::<Option<Vec<_>>>()
                }) else {
                    return Err(typed(METHOD, "tcp", "an array of texts"));
                };
                self.begin(&edge, Way::Tcp, side, hop)?;
                (Way::Tcp, self.dial_tcp(&edge, tcp).await)
            }
            "unix" => {
                let path = text(METHOD, params, "unix")?;
                self.begin(&edge, Way::Unix, side, hop)?;
                let opened = async {
                    let stream = within(CONNECTING, UnixStream::connect(&path)).await?;
                    self.carry(&edge, Way::Unix, Box::new(stream)).await
                };
                (Way::Unix, opened.await)
            }
            "p2p" => {
                if params["p2p"] != Value::Bool(true) {
                    return Err(typed(METHOD, "p2p", "true"));
                }
                let Some(p2p) = self.wiring.p2p.clone() else {
                    return Err(refuse(503, "This node has no p2p carrier."));
                };
                self.begin(&edge, Way::P2p, side, hop)?;
                let signals = self.signals(&edge);
                let ice = self.inner().ice_servers.clone();
                let opened = async {
                    let carrier = within(P2P, p2p.offer(signals, ice)).await?;
                    self.carry(&edge, Way::P2p, carrier).await
                };
                (Way::P2p, opened.await)
            }
            _ => {
                let via = text(METHOD, params, "via")?;
                self.begin(&edge, Way::Via, side, hop)?;
                let carrier = match self.take_hop(&via) {
                    Ok(carrier) => carrier,
                    Err(refusal) => {
                        self.failed(&edge, Way::Via);
                        return Err(refusal);
                    }
                };
                self.inner().rides.insert(via, edge.clone());
                (Way::Via, self.carry(&edge, Way::Via, carrier).await)
            }
        };
        match opened {
            Ok(()) => Ok(json!({})),
            Err(why) => {
                self.failed(&edge, way);
                Err(refuse(
                    503,
                    format!("The edge {edge} cannot be opened: {why}"),
                ))
            }
        }
    }

    async fn dial_tcp(self: &Arc<Self>, edge: &str, tcp: Vec<String>) -> io::Result<()> {
        let mut last = io::Error::new(io::ErrorKind::InvalidInput, "no address was given");
        for address in tcp {
            let opened = async {
                let stream = within(CONNECTING, TcpStream::connect(address.as_str())).await?;
                let _ = stream.set_nodelay(true);
                self.carry(edge, Way::Tcp, Box::new(stream)).await
            };
            match opened.await {
                Ok(()) => return Ok(()),
                Err(why) => last = io::Error::new(why.kind(), format!("{address}: {why}")),
            }
        }
        Err(last)
    }

    /// The carrier of an up hop, taken for a splice or for the edge riding it.
    fn take_hop(&self, hop: &str) -> Result<Carrier, Refusal> {
        let mut edges = self.edges.lock();
        let held = edges.get_mut(hop).and_then(|known| match known.state {
            State::Up(_) => known.held.take(),
            _ => None,
        });
        held.ok_or_else(|| refuse(409, format!("The edge {hop} is not up here.")))
    }

    /// The signals of a p2p attempt on `edge`: what the controller relays goes to `recv`,
    /// what is sent goes out as `link.signal`.
    fn signals(&self, edge: &str) -> Signals {
        let (inbox, recv) = mpsc::unbounded_channel();
        if let Some(known) = self.edges.lock().get_mut(edge) {
            known.signals = Some(inbox);
        }
        let (send, mut outgoing) = mpsc::unbounded_channel::<Value>();
        let (out, queue) = (self.out.clone(), Arc::clone(&self.queue));
        let name = edge.to_owned();
        tokio::spawn(async move {
            while let Some(signal) = outgoing.recv().await {
                let line = json!({"jsonrpc": "2.0", "method": "link.signal",
                    "params": {"edge": name, "signal": signal}});
                if out.send(queue.line(&line)).is_err() {
                    break;
                }
            }
        });
        Signals { send, recv }
    }

    /// `link.signal`: a signal for an attempt under way, or an offer for an edge listening by
    /// p2p, answered once. Anything else is dropped.
    fn signalled(self: &Arc<Self>, params: &Map<String, Value>) {
        let (Some(edge), Some(signal)) = (
            params.get("edge").and_then(Value::as_str),
            params.get("signal"),
        ) else {
            return;
        };
        let answering = {
            let mut edges = self.edges.lock();
            let Some(known) = edges.get_mut(edge) else {
                return;
            };
            if let Some(inbox) = &known.signals {
                let _ = inbox.send(signal.clone());
                return;
            }
            let offer = signal.get("type").and_then(Value::as_str) == Some("offer");
            std::mem::take(&mut known.answering) && offer
        };
        let Some(p2p) = self.wiring.p2p.clone().filter(|_| answering) else {
            return;
        };
        let signals = self.signals(edge);
        let ice = self.inner().ice_servers.clone();
        let node = self.clone();
        let edge = edge.to_owned();
        let offer = signal.clone();
        tokio::spawn(async move {
            let answered = async {
                let carrier = within(P2P, p2p.answer(offer, signals, ice)).await?;
                node.carry(&edge, Way::P2p, carrier).await
            };
            if let Err(why) = answered.await {
                tracing::info!("the p2p offer for edge {edge} failed: {why}");
                node.failed(&edge, Way::P2p);
                // Still listening by p2p, the edge answers the next offer.
                if let Some(known) = node.edges.lock().get_mut(&edge)
                    && known.state == State::Trying
                {
                    known.signals = None;
                    known.answering = true;
                }
            }
        });
    }

    fn splice(self: &Arc<Self>, params: &Map<String, Value>) -> Answer {
        const METHOD: &str = "link.splice";
        takes(METHOD, params, &["edge_a", "edge_b"])?;
        let a = text(METHOD, params, "edge_a")?;
        let b = text(METHOD, params, "edge_b")?;
        if a == b {
            return Err(refuse(400, "A hop cannot be spliced to itself."));
        }
        let first = self.take_hop(&a)?;
        let second = match self.take_hop(&b) {
            Ok(second) => second,
            Err(refusal) => {
                if let Some(known) = self.edges.lock().get_mut(&a) {
                    known.held = Some(first);
                }
                return Err(refusal);
            }
        };
        // The two hops are one carrier now: closing either closes the other.
        self.inner().rides.insert(a.clone(), b.clone());
        let node = self.clone();
        let (left, right) = (a.clone(), b.clone());
        let task = tokio::spawn(async move {
            relay::splice(first, second).await;
            node.ended(&left);
            node.ended(&right);
        });
        let mut edges = self.edges.lock();
        for hop in [&a, &b] {
            if let Some(known) = edges.get_mut(hop) {
                known.task = Some(task.abort_handle());
            }
        }
        Ok(json!({}))
    }

    fn close(&self, params: &Map<String, Value>) -> Answer {
        takes("link.close", params, &["edge"])?;
        let edge = text("link.close", params, "edge")?;
        let was_up = self
            .edges
            .lock()
            .get_mut(&edge)
            .is_some_and(|known| known.close());
        if was_up {
            self.closed(&edge, "The controller closed it.");
        }
        Ok(json!({}))
    }
}

/// A listener of one edge.
enum Listening {
    Tcp(TcpListener),
    Unix(UnixListener),
}

impl Listening {
    fn way(&self) -> Way {
        match self {
            Listening::Tcp(_) => Way::Tcp,
            Listening::Unix(_) => Way::Unix,
        }
    }

    async fn next(&self) -> io::Result<Carrier> {
        Ok(match self {
            Listening::Tcp(listener) => {
                let (stream, _) = listener.accept().await?;
                let _ = stream.set_nodelay(true);
                Box::new(stream)
            }
            Listening::Unix(listener) => Box::new(listener.accept().await?.0),
        })
    }
}

/// `value` within `limit`, a timeout being an error of its own.
async fn within<T>(limit: Duration, value: impl Future<Output = io::Result<T>>) -> io::Result<T> {
    timeout(limit, value)
        .await
        .unwrap_or_else(|_| Err(io::Error::new(io::ErrorKind::TimedOut, "timed out")))
}

/// `MAJOR.MINOR` of a `MAJOR.MINOR.PATCH[-pre][+build]` version.
fn version(text: &str) -> Option<(u64, u64)> {
    let core = text.split(['-', '+']).next()?;
    let numbers: Vec<u64> = core
        .split('.')
        .map(|part| {
            let digits = !part.is_empty() && part.bytes().all(|b| b.is_ascii_digit());
            (digits && (part == "0" || !part.starts_with('0')))
                .then(|| part.parse().ok())
                .flatten()
        })
        .collect::<Option<_>>()?;
    match numbers[..] {
        [major, minor, _] => Some((major, minor)),
        _ => None,
    }
}

fn takes(method: &str, params: &Map<String, Value>, known: &[&str]) -> Result<(), Refusal> {
    let unknown: Vec<&str> = params
        .keys()
        .map(String::as_str)
        .filter(|name| !known.contains(name))
        .collect();
    if unknown.is_empty() {
        Ok(())
    } else {
        Err(refuse(
            -32602,
            format!("{method} takes no {}.", unknown.join(", ")),
        ))
    }
}

fn typed(method: &str, name: &str, kind: &str) -> Refusal {
    refuse(-32602, format!("{method} takes {name} as {kind}."))
}

fn text(method: &str, params: &Map<String, Value>, name: &str) -> Result<String, Refusal> {
    match params.get(name) {
        None => Err(refuse(-32602, format!("{method} needs {name}."))),
        Some(Value::String(text)) => Ok(text.clone()),
        Some(_) => Err(typed(method, name, "text")),
    }
}

fn flag(method: &str, params: &Map<String, Value>, name: &str) -> Result<Option<bool>, Refusal> {
    match params.get(name) {
        None => Ok(None),
        Some(Value::Bool(flag)) => Ok(Some(*flag)),
        Some(_) => Err(typed(method, name, "boolean")),
    }
}

/// The export table of `[{virtual, real}]`, as `method` takes them.
pub(crate) fn export_table(method: &str, exports: &[Value]) -> Result<ExportTable, Refusal> {
    let specs = exports
        .iter()
        .map(|export| {
            let virtual_path = export.get("virtual").and_then(Value::as_str);
            let real = export.get("real").and_then(Value::as_str);
            match (virtual_path, real) {
                (Some(virtual_path), Some(real)) if !virtual_path.contains(':') => {
                    Ok(format!("{virtual_path}:{real}"))
                }
                _ => Err(typed(method, "exports", "[{virtual, real}]")),
            }
        })
        .collect::<Result<Vec<_>, _>>()?;
    ExportTable::parse(&specs).map_err(|why| refuse(400, why))
}

/// `<mdir>/edge-<16 hex>.sock`, the digits the first of the SHA-256 of the edge name, this
/// process's id and how many edge sockets it made before: the
/// control channels of one process never share one.
fn socket_path(edge: &str) -> io::Result<PathBuf> {
    static MADE: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
    let made = MADE.fetch_add(1, Ordering::Relaxed);
    let digest = Sha256::digest(format!("{edge}{}/{made}", std::process::id()));
    let digits: String = hex::encode(digest).chars().take(16).collect();
    Ok(crate::transport::road::machine()?.join(format!("edge-{digits}.sock")))
}

/// Where a listener on `port` of every IPv4 address is reached: this machine's addresses that
/// are up, loopback last.
fn addresses(port: u16) -> Vec<String> {
    let mut found: Vec<(bool, String)> = Vec::new();
    if let Ok(interfaces) = nix::ifaddrs::getifaddrs() {
        for interface in interfaces {
            if !interface
                .flags
                .contains(nix::net::if_::InterfaceFlags::IFF_UP)
            {
                continue;
            }
            let Some(ip) = interface
                .address
                .as_ref()
                .and_then(|address| address.as_sockaddr_in())
                .map(|address| address.ip())
            else {
                continue;
            };
            let said = format!("{ip}:{port}");
            if !found.iter().any(|(_, known)| *known == said) {
                found.push((ip.is_loopback(), said));
            }
        }
    }
    found.sort_by_key(|(loopback, _)| *loopback);
    let mut addresses: Vec<String> = found.into_iter().map(|(_, said)| said).collect();
    if addresses.is_empty() {
        addresses.push(format!("127.0.0.1:{port}"));
    }
    addresses
}

/// Canonical runtime machine instance identifier combining a persisted per-user node instance
/// UUID with the OS hostname/platform/user fingerprint so cloned images never collide.
pub fn machine_id() -> &'static str {
    static ID: std::sync::OnceLock<String> = std::sync::OnceLock::new();
    ID.get_or_init(compute_machine_id)
}

fn compute_machine_id() -> String {
    let uid = nix::unistd::geteuid().as_raw();
    let uuid = persisted_machine_uuid().unwrap_or_else(generate_uuid_v4);
    let hostname = nix::unistd::gethostname()
        .map(|h| h.to_string_lossy().into_owned())
        .unwrap_or_default();
    let platform = crate::proto::this_platform();
    let mut hasher = Sha256::new();
    hasher.update(hostname.as_bytes());
    hasher.update(b"\0");
    hasher.update(platform.as_bytes());
    hasher.update(b"\0");
    hasher.update(uid.to_string().as_bytes());
    let fp = hex::encode(&hasher.finalize()[..8]);
    format!("{uuid}-{fp}")
}

fn generate_uuid_v4() -> String {
    let mut bytes = rand::random::<[u8; 16]>();
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    format!(
        "{}-{}-{}-{}-{}",
        hex::encode(&bytes[0..4]),
        hex::encode(&bytes[4..6]),
        hex::encode(&bytes[6..8]),
        hex::encode(&bytes[8..10]),
        hex::encode(&bytes[10..16]),
    )
}

fn valid_uuid(raw: &str) -> Option<String> {
    let trimmed = raw.trim();
    if trimmed.len() == 36 && trimmed.bytes().all(|b| b.is_ascii_hexdigit() || b == b'-') {
        Some(trimmed.to_ascii_lowercase())
    } else {
        None
    }
}

fn primary_machine_id_dir() -> Option<PathBuf> {
    if let Some(state) =
        std::env::var_os("XDG_STATE_HOME").filter(|s| std::path::Path::new(s).is_absolute())
    {
        Some(PathBuf::from(state).join("hmz"))
    } else {
        std::env::var_os("HOME")
            .filter(|h| std::path::Path::new(h).is_absolute())
            .map(|home| PathBuf::from(home).join(".local/state/hmz"))
    }
}

fn read_or_write_machine_uuid(dir: &Path, candidate: &str) -> Option<String> {
    use std::io::Write as _;
    use std::os::unix::fs::{DirBuilderExt as _, OpenOptionsExt as _};

    let path = dir.join("machine-id");
    if let Some(uuid) = read_machine_uuid(&path) {
        return Some(uuid);
    }
    if std::fs::DirBuilder::new()
        .recursive(true)
        .mode(0o700)
        .create(dir)
        .is_err()
    {
        return None;
    }
    let tmp = dir.join(format!(
        "machine-id.{}.{:08x}.tmp",
        std::process::id(),
        rand::random::<u32>()
    ));
    let mut file = std::fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(&tmp)
        .ok()?;
    if file.write_all(format!("{candidate}\n").as_bytes()).is_err() || file.flush().is_err() {
        let _ = std::fs::remove_file(&tmp);
        return None;
    }
    drop(file);
    let settled = settled_machine_uuid(&tmp, &path, candidate);
    let _ = std::fs::remove_file(&tmp);
    settled
}

/// The one identity at `path` for every node starting here at once: `candidate`, which `tmp`
/// holds, where this is the first to put one there, and otherwise what the first put there.
fn settled_machine_uuid(tmp: &Path, path: &Path, candidate: &str) -> Option<String> {
    use std::os::unix::fs::MetadataExt as _;
    let replaced = || {
        std::fs::rename(tmp, path)
            .is_ok()
            .then(|| candidate.to_owned())
    };
    loop {
        match std::fs::hard_link(tmp, path) {
            Ok(()) => return Some(candidate.to_owned()),
            Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => {}
            // A file system without hard links.
            Err(_) => return replaced(),
        }
        if let Some(uuid) = read_machine_uuid(path) {
            return Some(uuid);
        }
        // Something is there that is no identity. Whoever holds it locked replaces it, and the
        // others, who then find another file there, take what that one says.
        let broken = std::fs::File::open(path).ok().and_then(|file| {
            nix::fcntl::Flock::lock(file, nix::fcntl::FlockArg::LockExclusive).ok()
        });
        let Some(broken) = broken else {
            return replaced();
        };
        let same = |there: std::fs::Metadata| {
            broken
                .metadata()
                .is_ok_and(|held| (held.dev(), held.ino()) == (there.dev(), there.ino()))
        };
        // Looked at again: what was opened may be what another put there since.
        if std::fs::metadata(path).is_ok_and(same) && read_machine_uuid(path).is_none() {
            return replaced();
        }
    }
}

fn read_machine_uuid(path: &Path) -> Option<String> {
    valid_uuid(&std::fs::read_to_string(path).ok()?)
}

fn persisted_machine_uuid() -> Option<String> {
    let candidate = generate_uuid_v4();
    if let Some(dir) = primary_machine_id_dir()
        && let Some(uuid) = read_or_write_machine_uuid(&dir, &candidate)
    {
        return Some(uuid);
    }
    if let Ok(runtime) = crate::transport::road::machine()
        && let Some(uuid) = read_or_write_machine_uuid(&runtime, &candidate)
    {
        return Some(uuid);
    }
    None
}

/// What a node says of itself beside its version: its machine, and what it can fence. Asked
/// before any thread starts (see `anchor::server::fences`).
pub fn about() -> Value {
    let able = crate::anchor::server::fences();
    json!({
        "hostname": nix::unistd::gethostname()
            .map(|h| h.to_string_lossy().into_owned())
            .unwrap_or_default(),
        "platform": crate::proto::this_platform(),
        "fence": {"fs": able.fs, "net": able.net},
        "machine_id": machine_id(),
        "uid": nix::unistd::geteuid().as_raw(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn versions() {
        assert_eq!(version("1.0.0"), Some((1, 0)));
        assert_eq!(version("1.2.3-rc.1"), Some((1, 2)));
        assert_eq!(version("1.0"), None);
        assert_eq!(version("1.0.0.0"), None);
        assert_eq!(version("01.0.0"), None);
        assert_eq!(version("x"), None);
    }

    #[test]
    fn listening_addresses_end_with_loopback() {
        let all = addresses(7);
        assert!(all.iter().all(|one| one.ends_with(":7")));
        assert!(all.last().unwrap().starts_with("127."));
    }

    #[test]
    fn edge_sockets_are_named_by_edge_and_process() {
        let one = socket_path("e").unwrap();
        let name = one.file_name().unwrap().to_str().unwrap();
        assert!(name.starts_with("edge-") && name.ends_with(".sock") && name.len() == 26);
        assert_ne!(one, socket_path("f").unwrap());
    }
}

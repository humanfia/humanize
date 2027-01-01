//! The controller's sessions: JSON-RPC 2.0 over NDJSON lines on a Unix socket.
//!
//! Each line is one compact JSON object of at most [`MAX_LINE`] bytes. The first call of a
//! session is `session.hello`; errors carry the codes of the daemon's RPC, and
//! an anchor's operating-system error carries its `errno` in `data`. Calls that only hand
//! something on to a running turn, command or tunnel are carried out in the order they come;
//! every other call is carried out apart, so that no call waits on another. The controller
//! makes one call of a client, `callbacks.call`, for a callbacks handle it opened
//! ([`Session::call`]).

use std::collections::{HashMap, HashSet};
use std::sync::atomic::{AtomicBool, AtomicU64, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex, MutexGuard, Weak};
use std::time::{Duration, Instant};

use base64::Engine as _;
use futures_util::{SinkExt, StreamExt};
use jsonrpsee_types::{ErrorObjectOwned, Id, Notification, Request, Response, ResponsePayload};
use serde_json::{Map, Value};
use tokio::net::{UnixListener, UnixStream};
use tokio::signal::unix::{SignalKind, signal};
use tokio::sync::{mpsc, watch};
use tokio_util::codec::{FramedRead, FramedWrite, LinesCodec};
use tokio_util::sync::CancellationToken;

use super::{PROTOCOL, flows, homes, nodes, proxy, turns};
use crate::net::lines::CANCEL;
use crate::proto::RemoteError;

/// The longest line read or written, before its line feed: 32 MiB.
pub const MAX_LINE: usize = 32 * 1024 * 1024;

/// How many bytes may wait for a client before its notifications are dropped: 64 MiB.
pub const MAX_QUEUED: usize = 64 * 1024 * 1024;

/// How many bytes may wait for a client before the commands it reads are held, and how many still
/// do as they are let go of: 8 MiB, and 4.
const BEHIND: usize = 8 * 1024 * 1024;
const CAUGHT_UP: usize = BEHIND / 2;

/// How long an ending controller gives the nodes it started to go of themselves.
const CLOSING: Duration = Duration::from_millis(500);

/// How long an ending controller waits for the virtual homes its sessions had: a turn that does
/// not end is given up on before that, and then its home is taken away.
const LEAVING: Duration = Duration::from_secs(8);

/// The kinds of client `session.hello` accepts.
pub const KINDS: [&str; 3] = ["daemon", "worker", "cli"];

/// Locks a mutex, a poisoned one included: what it guards is a table, consistent between calls.
pub(crate) fn locked<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex
        .lock()
        .unwrap_or_else(std::sync::PoisonError::into_inner)
}

/// The base64 every byte string crosses a session in.
pub(crate) fn b64(data: &[u8]) -> String {
    base64::engine::general_purpose::STANDARD.encode(data)
}

/// What every session of one controller shares.
pub struct Controller {
    idle: Duration,
    ids: AtomicU64,
    /// Random, and this controller's alone: what its callbacks handles carry, so that a handle a
    /// client still holds from a controller that has ended names none of a later one's.
    instance: String,
    activity: Mutex<Activity>,
    sessions: Mutex<Vec<Weak<Session>>>,
    ice_servers: Vec<Value>,
    /// The session each open callbacks handle is of.
    callbacks: Mutex<HashMap<String, Weak<Session>>>,
    /// The control channels it keeps to shared cogs and anchors, each kept for the idle time
    /// once no turn or session holds it.
    pub pool: nodes::Pool,
    /// The edges between them, each kept for the idle time once no turn holds it.
    pub edges: super::edges::Shared,
    /// What goes on once the session it is for has closed: its virtual homes being closed.
    leaving: Mutex<Vec<tokio::task::JoinHandle<()>>>,
}

/// How many connections are open, and when the last session ended: a connection whose hello was
/// taken.
struct Activity {
    open: usize,
    since: Instant,
}

impl Controller {
    /// A controller that ends `idle` after its last session closed, handing `ice_servers` to
    /// the nodes it configures.
    pub fn new(idle: Duration, ice_servers: Vec<Value>) -> Arc<Controller> {
        Arc::new(Controller {
            idle,
            ice_servers,
            ids: AtomicU64::new(1),
            instance: hex::encode(rand::random::<[u8; 8]>()),
            activity: Mutex::new(Activity {
                open: 0,
                since: Instant::now(),
            }),
            sessions: Mutex::new(Vec::new()),
            callbacks: Mutex::new(HashMap::new()),
            pool: nodes::Pool::new(idle),
            edges: super::edges::Shared::new(idle),
            leaving: Mutex::new(Vec::new()),
        })
    }

    /// The session the callbacks handle `handle` is of, while both are open.
    pub fn callbacks(&self, handle: &str) -> Option<Arc<Session>> {
        locked(&self.callbacks)
            .get(handle)
            .and_then(Weak::upgrade)
            .filter(|session| !session.is_closed())
    }

    /// A name never given before by this controller: `<kind>-<n>`.
    pub fn next(&self, kind: &str) -> String {
        format!("{kind}-{}", self.ids.fetch_add(1, Ordering::Relaxed))
    }

    /// The ICE servers the controller was started with, for `node.configure`.
    pub fn ice_servers(&self) -> &[Value] {
        &self.ice_servers
    }

    /// Runs `work`, which goes on once its session has closed: this controller ends no sooner.
    pub fn leaving(&self, work: impl Future<Output = ()> + Send + 'static) {
        let mut leaving = locked(&self.leaving);
        leaving.retain(|one| !one.is_finished());
        leaving.push(tokio::spawn(work));
    }

    /// Whether no session has been open for the idle time.
    fn idle(&self) -> bool {
        let activity = locked(&self.activity);
        activity.open == 0 && activity.since.elapsed() >= self.idle
    }

    fn opened(&self, session: &Arc<Session>) {
        let mut sessions = locked(&self.sessions);
        sessions.retain(|one| one.strong_count() > 0);
        sessions.push(Arc::downgrade(session));
    }

    fn closed(&self, session: &Session) {
        let mut activity = locked(&self.activity);
        activity.open = activity.open.saturating_sub(1);
        if session.hello.load(Ordering::SeqCst) {
            activity.since = Instant::now();
        }
    }

    /// Ends whatever every open session started, at once; the nodes it started go as their
    /// control channels close, and are killed with the runtime where they linger.
    async fn close_all(&self) {
        let sessions: Vec<_> = locked(&self.sessions).drain(..).collect();
        for session in sessions.iter().filter_map(Weak::upgrade) {
            session.close();
        }
        let leaving: Vec<_> = locked(&self.leaving).drain(..).collect();
        let left = async {
            for one in leaving {
                let _ = one.await;
            }
        };
        if tokio::time::timeout(LEAVING, left).await.is_err() {
            tracing::warn!("a virtual home was not taken away");
        }
        tokio::time::sleep(CLOSING).await;
    }
}

/// Serves `listener` until the controller is idle or told to stop; returns its exit status.
pub async fn serve(
    listener: UnixListener,
    controller: Arc<Controller>,
    touched: &[std::path::PathBuf],
) -> i32 {
    let (Ok(mut term), Ok(mut int), Ok(mut hup)) = (
        signal(SignalKind::terminate()),
        signal(SignalKind::interrupt()),
        signal(SignalKind::hangup()),
    ) else {
        tracing::error!("cannot catch signals");
        return crate::exit::FAILED;
    };
    let tick = controller
        .idle
        .clamp(Duration::from_millis(10), Duration::from_secs(1));
    // Looked at all the same while connections come faster than that.
    let mut looks = tokio::time::interval(tick);
    looks.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Delay);
    let me = nix::unistd::getuid().as_raw();
    let mut touching = Instant::now();
    loop {
        if touching.elapsed() >= crate::detach::TOUCHING {
            // So that no cleaner of temporary files takes them.
            for path in touched {
                crate::detach::touch(path);
            }
            touching = Instant::now();
        }
        tokio::select! {
            accepted = listener.accept() => match accepted {
                Ok((stream, _)) => {
                    if crate::detach::peer_uid(&stream) != Some(me) {
                        tracing::warn!("closed a connection from another user");
                        continue;
                    }
                    tokio::spawn(run(stream, Arc::clone(&controller)));
                }
                Err(e) => tracing::warn!("cannot accept a connection: {e}"),
            },
            _ = looks.tick() => {
                if controller.idle() {
                    tracing::info!("no session for {}s; ending", controller.idle.as_secs_f64());
                    break;
                }
            }
            _ = term.recv() => break,
            _ = int.recv() => break,
            _ = hup.recv() => {}
        }
    }
    controller.close_all().await;
    0
}

/// One session, from its first line to its last. It counts as open from this call on, before the
/// future is first polled: a controller idle until then does not end under it.
pub(super) fn run(
    stream: UnixStream,
    controller: Arc<Controller>,
) -> impl Future<Output = ()> + Send + 'static {
    locked(&controller.activity).open += 1;
    served(stream, controller)
}

async fn served(stream: UnixStream, controller: Arc<Controller>) {
    let (reading, writing) = stream.into_split();
    let mut lines = FramedRead::new(reading, LinesCodec::new_with_max_length(MAX_LINE));
    let (out, mut queue) = mpsc::unbounded_channel::<String>();
    let queued = Arc::new(AtomicUsize::new(0));
    let sent = Arc::clone(&queued);
    let (moves, moved) = watch::channel(());
    let writer = tokio::spawn(async move {
        let mut sink = FramedWrite::new(writing, LinesCodec::new());
        while let Some(line) = queue.recv().await {
            let size = line.len();
            if sink.send(line).await.is_err() {
                break;
            }
            sent.fetch_sub(size, Ordering::Relaxed);
            moves.send_replace(());
        }
    });
    let (writes, mut writing_calls) = mpsc::unbounded_channel::<(Id<'static>, Params)>();
    let session = Arc::new(Session {
        controller: Arc::clone(&controller),
        out,
        queued,
        moved,
        hello: AtomicBool::new(false),
        closed: AtomicBool::new(false),
        overflowed: tokio::sync::Notify::new(),
        inflight: Mutex::new(HashSet::new()),
        writes,
        turns: Mutex::new(HashMap::new()),
        flows: Mutex::new(HashMap::new()),
        procs: Mutex::new(HashSet::new()),
        homes: Mutex::new(HashMap::new()),
        anchors: Mutex::new(HashMap::new()),
        execs: Mutex::new(HashMap::new()),
        tunnels: Mutex::new(HashMap::new()),
        calls: Mutex::new(HashMap::new()),
        handles: Mutex::new(HashSet::new()),
    });
    // `fs.write`s, one after another in the order sent: each piece follows the one before.
    let held = Arc::downgrade(&session);
    tokio::spawn(async move {
        while let Some((id, params)) = writing_calls.recv().await {
            let Some(session) = held.upgrade() else {
                break;
            };
            let outcome = session.apart(&params).await;
            session.reply(id, outcome);
        }
    });
    controller.opened(&session);
    loop {
        tokio::select! {
            line = lines.next() => match line {
                Some(Ok(line)) => session.line(&line),
                Some(Err(e)) => {
                    // A line too long, or not UTF-8, or the connection lost: the session ends.
                    tracing::info!("a session ended: {e}");
                    break;
                }
                None => break,
            },
            () = session.overflowed.notified() => {
                tracing::warn!("closed a session that does not read");
                writer.abort();
                break;
            }
        }
    }
    session.close();
    controller.closed(&session);
    drop(session);
    let _ = writer.await;
}

/// An error a call is answered with.
#[derive(Debug, Clone, PartialEq)]
pub struct Fault {
    pub code: i32,
    pub message: String,
    pub data: Option<Value>,
}

impl Fault {
    pub fn new(code: i32, message: impl Into<String>) -> Fault {
        Fault {
            code,
            message: message.into(),
            data: None,
        }
    }

    /// -32600: not a request, or not one this session takes now.
    pub fn request(message: impl Into<String>) -> Fault {
        Fault::new(-32600, message)
    }

    /// -32602: parameters not as the method takes them.
    pub fn params(message: impl Into<String>) -> Fault {
        Fault::new(-32602, message)
    }

    /// -32603: a failure the method does not anticipate.
    pub fn internal(why: impl std::fmt::Display) -> Fault {
        Fault::new(-32603, format!("Something went wrong here: {why}"))
    }

    /// 400: a value the method refuses.
    pub fn refused(message: impl Into<String>) -> Fault {
        Fault::new(400, message)
    }

    /// 404: what the call names does not exist.
    pub fn missing(message: impl Into<String>) -> Fault {
        Fault::new(404, message)
    }

    /// 503: what the call needs cannot be reached now.
    pub fn unreachable(message: impl Into<String>) -> Fault {
        Fault::new(503, message)
    }

    /// An operating-system failure, on an anchor or of a program that cannot be started: 409,
    /// its errno, never translated, in `data`.
    pub fn remote(error: &RemoteError) -> Fault {
        Fault {
            code: 409,
            message: error.strerror.clone(),
            data: Some(serde_json::json!({
                "errno": error.errno,
                "strerror": error.strerror,
                "filename": error.filename,
            })),
        }
    }

    fn object(&self) -> ErrorObjectOwned {
        ErrorObjectOwned::owned(self.code, self.message.clone(), self.data.clone())
    }
}

/// The parameters of one call, read by name.
pub struct Params {
    pub method: String,
    map: Map<String, Value>,
}

impl Params {
    pub fn new(method: &str, map: Map<String, Value>) -> Params {
        Params {
            method: method.to_owned(),
            map,
        }
    }

    /// Refuses any parameter not among `names`.
    pub fn only(&self, names: &[&str]) -> Result<(), Fault> {
        let extra: Vec<&str> = self
            .map
            .keys()
            .map(String::as_str)
            .filter(|name| !names.contains(name))
            .collect();
        if extra.is_empty() {
            Ok(())
        } else {
            Err(Fault::params(format!(
                "{} takes no {}.",
                self.method,
                extra.join(", ")
            )))
        }
    }

    fn needs(&self, name: &str) -> Fault {
        Fault::params(format!("{} needs {name}.", self.method))
    }

    fn takes(&self, name: &str, kind: &str) -> Fault {
        Fault::params(format!("{} takes {name} as {kind}.", self.method))
    }

    /// A parameter, `null` being none.
    pub fn get(&self, name: &str) -> Option<&Value> {
        self.map.get(name).filter(|value| !value.is_null())
    }

    pub fn text(&self, name: &str) -> Result<String, Fault> {
        self.opt_text(name)?.ok_or_else(|| self.needs(name))
    }

    pub fn opt_text(&self, name: &str) -> Result<Option<String>, Fault> {
        match self.get(name) {
            None => Ok(None),
            Some(Value::String(text)) => Ok(Some(text.clone())),
            Some(_) => Err(self.takes(name, "a text")),
        }
    }

    pub fn opt_bool(&self, name: &str) -> Result<Option<bool>, Fault> {
        match self.get(name) {
            None => Ok(None),
            Some(Value::Bool(flag)) => Ok(Some(*flag)),
            Some(_) => Err(self.takes(name, "a boolean")),
        }
    }

    pub fn opt_int(&self, name: &str) -> Result<Option<i64>, Fault> {
        match self.get(name) {
            None => Ok(None),
            Some(value) => value
                .as_i64()
                .map(Some)
                .ok_or_else(|| self.takes(name, "an integer")),
        }
    }

    pub fn int(&self, name: &str) -> Result<i64, Fault> {
        self.opt_int(name)?.ok_or_else(|| self.needs(name))
    }

    /// A number of seconds.
    pub fn opt_seconds(&self, name: &str) -> Result<Option<Duration>, Fault> {
        match self.get(name) {
            None => Ok(None),
            Some(value) => value
                .as_f64()
                .and_then(|n| Duration::try_from_secs_f64(n).ok())
                .map(Some)
                .ok_or_else(|| self.takes(name, "a number of seconds")),
        }
    }

    pub fn opt_object(&self, name: &str) -> Result<Option<Map<String, Value>>, Fault> {
        match self.get(name) {
            None => Ok(None),
            Some(Value::Object(object)) => Ok(Some(object.clone())),
            Some(_) => Err(self.takes(name, "an object")),
        }
    }

    pub fn texts(&self, name: &str) -> Result<Vec<String>, Fault> {
        let Some(value) = self.get(name) else {
            return Err(self.needs(name));
        };
        value
            .as_array()
            .and_then(|items| {
                items
                    .iter()
                    .map(|item| item.as_str().map(str::to_owned))
                    .collect::<Option<Vec<_>>>()
            })
            .ok_or_else(|| self.takes(name, "an array of texts"))
    }

    /// An object of texts, as an environment is.
    pub fn opt_env(&self, name: &str) -> Result<Option<Vec<(String, String)>>, Fault> {
        let Some(value) = self.get(name) else {
            return Ok(None);
        };
        value
            .as_object()
            .and_then(|object| {
                object
                    .iter()
                    .map(|(k, v)| v.as_str().map(|v| (k.clone(), v.to_owned())))
                    .collect::<Option<Vec<_>>>()
            })
            .map(Some)
            .ok_or_else(|| self.takes(name, "an object of texts"))
    }

    /// Base64-decoded bytes.
    pub fn opt_bytes(&self, name: &str) -> Result<Option<Vec<u8>>, Fault> {
        match self.get(name) {
            None => Ok(None),
            Some(Value::String(text)) => base64::engine::general_purpose::STANDARD
                .decode(text)
                .map(Some)
                .map_err(|_| self.takes(name, "base64")),
            Some(_) => Err(self.takes(name, "base64")),
        }
    }

    /// A signal, by number or by name (`TERM` or `SIGTERM`).
    pub fn signal(&self, name: &str) -> Result<i32, Fault> {
        match self.get(name) {
            None => Err(self.needs(name)),
            Some(Value::Number(n)) => n
                .as_i64()
                .and_then(|n| i32::try_from(n).ok())
                .filter(|n| *n > 0)
                .ok_or_else(|| self.takes(name, "a signal")),
            Some(Value::String(said)) => {
                let spelled = if said.starts_with("SIG") {
                    said.clone()
                } else {
                    format!("SIG{said}")
                };
                spelled
                    .parse::<nix::sys::signal::Signal>()
                    .map(|signal| signal as i32)
                    .map_err(|_| self.takes(name, "a signal"))
            }
            Some(_) => Err(self.takes(name, "a signal")),
        }
    }

    /// Everything but `names`, as it came.
    pub fn without(&self, names: &[&str]) -> Map<String, Value> {
        self.map
            .iter()
            .filter(|(key, _)| !names.contains(&key.as_str()))
            .map(|(key, value)| (key.clone(), value.clone()))
            .collect()
    }
}

/// One client's session, and what it started.
pub struct Session {
    pub controller: Arc<Controller>,
    out: mpsc::UnboundedSender<String>,
    /// The bytes waiting in `out`.
    queued: Arc<AtomicUsize>,
    /// Told as each line has gone, and closed once none goes any more.
    moved: watch::Receiver<()>,
    hello: AtomicBool,
    closed: AtomicBool,
    /// Woken once more than [`MAX_QUEUED`] bytes wait for the client.
    overflowed: tokio::sync::Notify,
    inflight: Mutex<HashSet<String>>,
    writes: mpsc::UnboundedSender<(Id<'static>, Params)>,
    pub turns: Mutex<HashMap<String, Arc<turns::Turn>>>,
    pub flows: Mutex<HashMap<String, Arc<flows::RunningFlow>>>,
    /// The process groups of `procs.run`s still running.
    pub procs: Mutex<HashSet<i32>>,
    /// The home handles it opened.
    pub homes: Mutex<HashMap<String, Arc<homes::Kept>>>,
    pub anchors: Mutex<HashMap<String, Arc<proxy::Anchor>>>,
    pub execs: Mutex<HashMap<String, Arc<proxy::Flow>>>,
    pub tunnels: Mutex<HashMap<String, Arc<proxy::Flow>>>,
    /// The calls this side made of the client and has not had answered, by id.
    calls: Mutex<HashMap<String, tokio::sync::oneshot::Sender<Result<Value, Fault>>>>,
    /// The callbacks handles this session opened.
    handles: Mutex<HashSet<String>>,
}

/// Calls carried out as they are read, so that those naming one turn, command or tunnel are
/// carried out in the order sent.
const IN_ORDER: [&str; 12] = [
    "session.hello",
    "callbacks.open",
    "callbacks.close",
    "turns.stdin",
    "turns.signal",
    "turns.resize",
    "turns.hold",
    "exec.stdin",
    "exec.signal",
    "exec.resize",
    "exec.hold",
    "tunnel.send",
];

/// Every other call.
const APART: [&str; 28] = [
    "targets.check",
    "fence.able",
    "turns.start",
    "flows.start",
    "flows.stop",
    "flows.grant_scope",
    "homes.open",
    "homes.close",
    "procs.run",
    "anchors.open",
    "anchors.close",
    "fs.stat",
    "fs.listdir",
    "fs.read",
    "fs.write",
    "fs.mkdir",
    "fs.rmdir",
    "fs.unlink",
    "fs.rename",
    "fs.symlink",
    "fs.link",
    "fs.readlink",
    "fs.chmod",
    "fs.truncate",
    "fs.utime",
    "exec.start",
    "tunnel.open",
    "sessions.migrate",
];

impl Session {
    /// Whether the session has ended: what is started for it now is ended at once.
    pub fn is_closed(&self) -> bool {
        self.closed.load(Ordering::SeqCst)
    }

    fn send(&self, line: String) {
        if self.queued.fetch_add(line.len(), Ordering::Relaxed) + line.len() > MAX_QUEUED {
            // A client that does not read is not waited on: its session is closed.
            self.overflowed.notify_one();
            return;
        }
        let _ = self.out.send(line);
    }

    /// Whether the client is far behind in what it reads.
    pub fn is_behind(&self) -> bool {
        self.queued.load(Ordering::Relaxed) > BEHIND
    }

    /// Waits until the client has read most of what waits for it, or its session is over.
    pub async fn catches_up(&self) {
        let caught_up = |(): &()| self.queued.load(Ordering::Relaxed) <= CAUGHT_UP;
        let _ = self.moved.clone().wait_for(caught_up).await;
    }

    /// Sends a notification, dropping one too long for a line.
    pub fn notify(&self, method: &str, params: Value) {
        let notification = Notification::new(method.into(), params);
        match serde_json::to_string(&notification) {
            Ok(line) if line.len() <= MAX_LINE => self.send(line),
            Ok(_) => tracing::warn!("dropped a {method} longer than a line"),
            Err(e) => tracing::error!("cannot write a {method}: {e}"),
        }
    }

    /// Answers one call.
    fn reply(&self, id: Id<'static>, outcome: Result<Value, Fault>) {
        let key = serde_json::to_string(&id).unwrap_or_default();
        locked(&self.inflight).remove(&key);
        let line = |outcome: Result<Value, Fault>| {
            let payload = match outcome {
                Ok(result) => ResponsePayload::success(result),
                Err(fault) => ResponsePayload::error(fault.object()),
            };
            serde_json::to_string(&Response::new(payload, id.clone()))
        };
        let mut said = line(outcome);
        if said.as_ref().is_ok_and(|said| said.len() > MAX_LINE) {
            said = line(Err(Fault::new(
                413,
                "That is more than an answer here may carry.",
            )));
        }
        match said {
            Ok(said) => self.send(said),
            Err(e) => tracing::error!("cannot write an answer: {e}"),
        }
    }

    /// Reads one line and answers it, or starts carrying it out.
    fn line(self: &Arc<Self>, line: &str) {
        let value: Value = match serde_json::from_str(line) {
            Ok(value) => value,
            Err(_) => return self.reply(Id::Null, Err(Fault::new(-32700, "Send JSON."))),
        };
        let object = match &value {
            Value::Array(_) => {
                return self.reply(Id::Null, Err(Fault::request("Send one request a line.")));
            }
            Value::Object(object) => object,
            _ => return self.reply(Id::Null, Err(not_a_request())),
        };
        if !object.contains_key("method") {
            // A response: to a call of this side's, or to none, which is ignored.
            if object.contains_key("result") || object.contains_key("error") {
                self.answered(object);
                return;
            }
            return self.reply(id_of(object), Err(not_a_request()));
        }
        if !object.contains_key("id") {
            // A notification: `session.cancel` asks to give a call up, which may be carried
            // on, and every other is ignored.
            return;
        }
        let request: Request<'_> = match serde_json::from_str(line) {
            Ok(request) => request,
            Err(_) => return self.reply(id_of(object), Err(not_a_request())),
        };
        let id = request.id.into_owned();
        let method = request.method.into_owned();
        let params = match request.params.as_deref().map(|raw| raw.get()) {
            None => Map::new(),
            Some(raw) => match serde_json::from_str::<Value>(raw) {
                Ok(Value::Object(map)) => map,
                Ok(Value::Null) => Map::new(),
                _ => {
                    return self.reply(
                        id,
                        Err(Fault::params(format!(
                            "{method} takes params as an object."
                        ))),
                    );
                }
            },
        };
        let key = serde_json::to_string(&id).unwrap_or_default();
        if !locked(&self.inflight).insert(key) {
            return self.reply(
                Id::Null,
                Err(Fault::request("That id is in use by another call.")),
            );
        }
        let said_hello = self.hello.load(Ordering::SeqCst);
        if method == "session.hello" && said_hello {
            return self.reply(
                id,
                Err(Fault::request("This session has already said hello.")),
            );
        }
        if method != "session.hello" && !said_hello {
            return self.reply(
                id,
                Err(Fault::request("A client says session.hello first.")),
            );
        }
        let params = Params::new(&method, params);
        let handed_on = match method.as_str() {
            "turns.hold" => Some(turns::hold(self, &params)),
            "turns.stdin" => Some(turns::stdin(self, &params)),
            _ => None,
        };
        if let Some(handed_on) = handed_on {
            // Carried out in order, and answered once the cog has done it.
            match handed_on {
                Err(fault) => self.reply(id, Err(fault)),
                Ok(done) => {
                    let session = Arc::clone(self);
                    tokio::spawn(async move {
                        let _ = done.await;
                        session.reply(id, Ok(Value::Object(Map::new())));
                    });
                }
            }
            return;
        }
        if IN_ORDER.contains(&method.as_str()) {
            let outcome = self.in_order(&params);
            return self.reply(id, outcome);
        }
        if !APART.contains(&method.as_str()) {
            return self.reply(
                id,
                Err(Fault::new(-32601, format!("There is no method {method}."))),
            );
        }
        if method == "fs.write" {
            let _ = self.writes.send((id, params));
            return;
        }
        let session = Arc::clone(self);
        tokio::spawn(async move {
            let outcome = session.apart(&params).await;
            session.reply(id, outcome);
        });
    }

    /// Calls `method` of the client, answered with its result or its error; a session that
    /// closes first is 502, and a call longer than a line may be is made of nobody, and 413. The client is told once `given_up` is cancelled before that, and
    /// answers all the same.
    pub async fn call(
        &self,
        method: &str,
        params: Value,
        given_up: CancellationToken,
    ) -> Result<Value, Fault> {
        let gone = || Fault::new(502, "The client's session ended.");
        let id = self.controller.next("call");
        let line =
            serde_json::json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params})
                .to_string();
        if line.len() > MAX_LINE {
            tracing::warn!("refused a {method} longer than a line");
            return Err(Fault::new(413, "That is more than a call here may carry."));
        }
        let (told, mut answer) = tokio::sync::oneshot::channel();
        {
            let mut calls = locked(&self.calls);
            if self.is_closed() {
                return Err(gone());
            }
            calls.insert(id.clone(), told);
        }
        self.send(line);
        let answered = tokio::select! {
            biased;
            answered = &mut answer => answered,
            () = given_up.cancelled() => {
                let line = serde_json::json!({
                    "jsonrpc": "2.0", "method": CANCEL, "params": {"id": id},
                });
                self.send(line.to_string());
                answer.await
            }
        };
        answered.unwrap_or_else(|_| Err(gone()))
    }

    /// Takes the client's answer to a call this side made.
    fn answered(&self, object: &Map<String, Value>) {
        let Some(id) = object.get("id").and_then(Value::as_str) else {
            return;
        };
        let Some(waiting) = locked(&self.calls).remove(id) else {
            return;
        };
        let answer = match (object.get("result"), object.get("error")) {
            (Some(result), _) => Ok(result.clone()),
            (None, Some(error)) => Err(Fault {
                code: error
                    .get("code")
                    .and_then(Value::as_i64)
                    .and_then(|code| i32::try_from(code).ok())
                    .unwrap_or(-32603),
                message: error
                    .get("message")
                    .and_then(Value::as_str)
                    .unwrap_or("The client refused.")
                    .to_owned(),
                data: error.get("data").cloned(),
            }),
            (None, None) => return,
        };
        let _ = waiting.send(answer);
    }

    /// `callbacks.open {}` -> `{callbacks}`, and `callbacks.close {callbacks}` -> `{}`.
    fn callbacks(self: &Arc<Self>, p: &Params) -> Result<Value, Fault> {
        if p.method == "callbacks.open" {
            p.only(&[])?;
            let handle = self
                .controller
                .next(&format!("callbacks-{}", self.controller.instance));
            locked(&self.handles).insert(handle.clone());
            locked(&self.controller.callbacks).insert(handle.clone(), Arc::downgrade(self));
            return Ok(serde_json::json!({"callbacks": handle}));
        }
        p.only(&["callbacks"])?;
        let handle = p.text("callbacks")?;
        if !locked(&self.handles).remove(&handle) {
            return Err(Fault::missing(format!("There is no callbacks {handle}.")));
        }
        locked(&self.controller.callbacks).remove(&handle);
        Ok(Value::Object(Map::new()))
    }

    /// A call carried out as it is read.
    fn in_order(self: &Arc<Self>, p: &Params) -> Result<Value, Fault> {
        match p.method.as_str() {
            "session.hello" => self.hello(p),
            "callbacks.open" | "callbacks.close" => self.callbacks(p),
            "turns.signal" | "turns.resize" => turns::control(self, p),
            _ => proxy::control(self, p),
        }
    }

    /// A call carried out apart from the others.
    async fn apart(self: &Arc<Self>, p: &Params) -> Result<Value, Fault> {
        match p.method.as_str() {
            "targets.check" => nodes::check(self, p).await,
            "anchors.open" => nodes::open(self, p).await,
            "anchors.close" => nodes::close(self, p).await,
            "fence.able" => turns::able(p).await,
            "turns.start" => turns::start(self, p).await,
            "homes.open" => homes::open(self, p).await,
            "homes.close" => homes::close(self, p).await,
            "flows.start" => flows::start(self, p).await,
            "flows.stop" => flows::stop(self, p).await,
            "flows.grant_scope" => flows::grant_scope(self, p).await,
            "procs.run" => turns::run(self, p).await,
            "exec.start" => proxy::exec(self, p).await,
            "tunnel.open" => proxy::tunnel(self, p).await,
            "sessions.migrate" => turns::migrate(self, p).await,
            _ => proxy::fs(self, p).await,
        }
    }

    /// `session.hello`.
    fn hello(&self, p: &Params) -> Result<Value, Fault> {
        p.only(&["protocol", "client"])?;
        let said = p.text("protocol")?;
        let Ok(theirs) = semver::Version::parse(&said) else {
            return Err(Fault::params("session.hello takes protocol as a version."));
        };
        let client = p
            .opt_object("client")?
            .ok_or_else(|| Fault::params("session.hello needs client."))?;
        let name = client.get("name").and_then(Value::as_str);
        let kind = client.get("kind").and_then(Value::as_str);
        if name.is_none() || !kind.is_some_and(|kind| KINDS.contains(&kind)) {
            return Err(Fault::params(format!(
                "session.hello takes client as {{name, kind}}, kind one of {}.",
                KINDS.join(", ")
            )));
        }
        let ours = semver::Version::parse(PROTOCOL).expect("a version");
        if theirs.major != ours.major || theirs.minor > ours.minor {
            return Err(Fault {
                code: 426,
                message: format!("The controller speaks protocol {PROTOCOL}."),
                data: Some(serde_json::json!({"protocol": PROTOCOL})),
            });
        }
        self.hello.store(true, Ordering::SeqCst);
        Ok(serde_json::json!({
            "version": super::VERSION,
            "protocol": PROTOCOL,
            "pid": std::process::id(),
        }))
    }

    /// Ends what this session started, at once: its turns, commands, tunnels and anchors.
    pub fn close(&self) {
        self.closed.store(true, Ordering::SeqCst);
        let turns: Vec<_> = locked(&self.turns).drain().map(|(_, t)| t).collect();
        for turn in turns {
            turn.stop_with(self);
        }
        homes::close_all(self);
        let running_flows: Vec<_> = locked(&self.flows).drain().map(|(_, f)| f).collect();
        for flow in running_flows {
            flow.stop();
        }
        for group in locked(&self.procs).drain() {
            crate::killing::kill_group(group);
        }
        locked(&self.execs).clear();
        locked(&self.tunnels).clear();
        // Every call of the client's still waiting fails as the session's end.
        locked(&self.calls).clear();
        let handles: Vec<String> = locked(&self.handles).drain().collect();
        let mut callbacks = locked(&self.controller.callbacks);
        for handle in handles {
            callbacks.remove(&handle);
        }
        drop(callbacks);
        // Each scope closed on its anchor, which the session's other channels' turns go on
        // sharing.
        let anchors: Vec<_> = locked(&self.anchors).drain().collect();
        drop(anchors);
    }
}

fn not_a_request() -> Fault {
    Fault::request("That is not a JSON-RPC 2.0 request.")
}

/// The `id` of a call that could not be read, where it is a text or an integer.
fn id_of(object: &Map<String, Value>) -> Id<'static> {
    match object.get("id") {
        Some(Value::String(text)) => Id::Str(text.clone().into()),
        Some(Value::Number(n)) if n.as_u64().is_some() => Id::Number(n.as_u64().unwrap()),
        _ => Id::Null,
    }
}

/// Runs blocking work off the runtime's thread.
pub(crate) async fn blocking<T: Send + 'static>(
    work: impl FnOnce() -> Result<T, Fault> + Send + 'static,
) -> Result<T, Fault> {
    tokio::task::spawn_blocking(work)
        .await
        .unwrap_or_else(|e| Err(Fault::internal(e)))
}

//! What an anchor serves on its control channel: `scope.open` and `scope.close`, and `fs.*`,
//! `exec.*` and `tunnel.*`, with the params and results of the controller's methods of the same
//! names, less `anchor` and with the `scope` they are of. Closing a scope ends the commands,
//! tunnels and pending writes started in it, and nothing else of the channel's.
//!
//! The work is the anchor's own: [`fsops`] for the metadata operations and, by a `Landing`, a
//! file being written; [`sessions::exec`] for a command and [`tunnel::connect`] for a tunnel,
//! each a [`Sink`] fed in order from a thread of its own, whose output comes back as
//! notifications.

use std::collections::HashMap;
use std::ffi::OsString;
use std::fs::File;
use std::io::{Read as _, Seek as _, SeekFrom, Write as _};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::mpsc;
use std::sync::{Arc, Mutex, MutexGuard};
use std::time::{Duration, Instant};

use base64::Engine as _;
use serde_json::{Map, Value, json};

use crate::anchor::fsops::{self, Landing};
use crate::anchor::{ExportTable, Outbox, Sink, sessions, tunnel};
use crate::beneath::Last;
use crate::node::control::{Context, Handed, Notify, Ops, Refusal, apart, refuse};
use crate::node::edges::{BoxFuture, Scopes, is_edge_name};
use crate::node::queue::Queue;
use crate::proto::{Frame, Kind, Op, ProtocolError, RemoteError, Stream};

/// The most bytes one `fs.read` or `fs.write` carries.
pub const MOST: usize = 1 << 20;

/// How long a pending write is kept unused.
const PENDING: Duration = Duration::from_secs(600);

type Answer = Result<Value, Refusal>;

fn b64(data: &[u8]) -> String {
    base64::engine::general_purpose::STANDARD.encode(data)
}

fn locked<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex
        .lock()
        .unwrap_or_else(std::sync::PoisonError::into_inner)
}

/// An operating-system failure as the control channel answers it: 409, its
/// `strerror`, and `data {errno, strerror, filename}`.
pub fn failed(error: &RemoteError) -> Refusal {
    Refusal {
        code: 409,
        message: error.strerror.clone(),
        data: Some(json!({
            "errno": error.errno,
            "strerror": error.strerror,
            "filename": error.filename,
        })),
    }
}

fn params_refused(method: &str, why: impl std::fmt::Display) -> Refusal {
    refuse(-32602, format!("{method} takes {why}."))
}

/// What a running command or tunnel is told, in the order it is told.
enum Order {
    Feed(Stream, Vec<u8>),
    End(Stream),
    Signal(i32),
    Resize(u16, u16),
    Hold(bool),
    Shut,
}

/// A command or tunnel: its orders go to a thread of its own, which feeds its sink.
struct Exchange {
    orders: mpsc::Sender<Order>,
    /// Set as it is to end ([`Sink::leaving`]).
    leaving: Option<Arc<AtomicBool>>,
}

impl Exchange {
    fn start(name: String, mut sink: Box<dyn Sink>) -> Arc<Exchange> {
        let (orders, taken) = mpsc::channel::<Order>();
        let leaving = sink.leaving();
        let _ = std::thread::Builder::new()
            .name(format!("exchange-{name}"))
            .spawn(move || {
                for order in taken {
                    let applied = match order {
                        Order::Feed(stream, data) => sink.feed(stream, &data),
                        Order::End(stream) => sink.end(stream),
                        Order::Signal(signal) => {
                            sink.signal(signal);
                            Ok(())
                        }
                        Order::Resize(rows, cols) => {
                            sink.resize(rows, cols);
                            Ok(())
                        }
                        Order::Hold(held) => {
                            sink.hold(held);
                            Ok(())
                        }
                        Order::Shut => break,
                    };
                    if let Err(error) = applied {
                        tracing::info!("exchange {name}: {error}");
                        break;
                    }
                }
                sink.shutdown();
            });
        Arc::new(Exchange { orders, leaving })
    }

    fn tell(&self, order: Order) {
        let _ = self.orders.send(order);
    }
}

impl Drop for Exchange {
    /// Ends it once it has done what it was told before, as far as the other side has it do that.
    fn drop(&mut self) {
        if let Some(leaving) = &self.leaving {
            leaving.store(true, Ordering::SeqCst);
        }
        let _ = self.orders.send(Order::Shut);
    }
}

/// Where a command's or tunnel's frames go: notifications on the control channel.
struct Notified {
    notify: Notify,
    queue: Arc<Queue>,
    name: String,
    exec: bool,
    over: Arc<dyn Fn() + Send + Sync>,
}

impl Outbox for Notified {
    fn send(&self, frame: Frame) -> Result<(), ProtocolError> {
        if frame.kind == Kind::Chunk {
            self.queue.room();
        }
        match (frame.kind, self.exec) {
            (Kind::Chunk, true) => (self.notify)(
                "exec.output",
                json!({"exec": self.name, "stream": frame.stream() as u8, "data": b64(&frame.body)}),
            ),
            (Kind::Chunk, false) => (self.notify)(
                "tunnel.data",
                json!({"tunnel": self.name, "data": b64(&frame.body)}),
            ),
            (Kind::Rsp | Kind::Err, true) => {
                let mut said = Map::new();
                said.insert("exec".into(), Value::from(self.name.clone()));
                let number = |key: &str| frame.meta.get(key).and_then(Value::as_i64);
                match (number("exit_code"), number("signal")) {
                    (Some(code), _) => {
                        said.insert("exit_code".into(), Value::from(code));
                    }
                    (None, Some(signal)) => {
                        said.insert("signal".into(), Value::from(signal));
                    }
                    (None, None) => {
                        // It could not be run to its end: said as a shell says a failure.
                        let error = RemoteError::from_meta(&frame.meta);
                        said.insert("exit_code".into(), Value::from(255));
                        said.insert(
                            "error".into(),
                            json!({"errno": error.errno, "strerror": error.strerror}),
                        );
                    }
                }
                (self.notify)("exec.exited", Value::Object(said));
                (self.over)();
            }
            (Kind::Rsp | Kind::Err, false) => {
                (self.notify)(
                    "tunnel.data",
                    json!({"tunnel": self.name, "data": "", "eof": true}),
                );
                (self.over)();
            }
            // What fenced a command is said to a turn's cog alone (`ExecOut.fenced`): no
            // notification of `exec.start` carries it.
            (Kind::Fenced, _) => {}
            // Nor how much of its input its pipe took (`ExecOut.taken`).
            (Kind::Taken, _) => {}
            _ => {}
        }
        Ok(())
    }
}

/// A file being written in pieces (`fs.write`), not yet landed: a temporary file beside
/// where it lands, removed unless it lands.
struct Pending {
    landing: Landing,
    temp: OsString,
    /// The temporary, open to write; `None` once it has landed, or failed to.
    file: Option<File>,
    mode: Option<u32>,
    size: usize,
    touched: Instant,
}

impl Drop for Pending {
    fn drop(&mut self) {
        if self.file.take().is_some() {
            self.landing.discard(&self.temp);
        }
    }
}

/// The commands or tunnels of a channel, by name: each with the scope it was started in.
type Exchanges = Mutex<HashMap<String, (String, Arc<Exchange>)>>;

/// An anchor's operations on its control channel.
#[derive(Default)]
pub struct AnchorOps {
    ids: AtomicU64,
    execs: Exchanges,
    tunnels: Exchanges,
    /// Files being written, by scope and path.
    pending: Mutex<HashMap<(String, String), Pending>>,
}

impl AnchorOps {
    pub fn new() -> Arc<AnchorOps> {
        Arc::new(AnchorOps::default())
    }

    fn next(&self, kind: &str) -> String {
        format!("{kind}-{}", self.ids.fetch_add(1, Ordering::Relaxed) + 1)
    }

    fn exchange(
        &self,
        table: &Exchanges,
        method: &str,
        key: &str,
        params: &Map<String, Value>,
    ) -> Result<Arc<Exchange>, Refusal> {
        let named = params
            .get(key)
            .and_then(Value::as_str)
            .ok_or_else(|| params_refused(method, format!("{key} as a text")))?;
        locked(table)
            .get(named)
            .map(|(_, exchange)| Arc::clone(exchange))
            .ok_or_else(|| refuse(404, format!("There is no {key} {named}.")))
    }

    /// The calls carried out as they are read, in the order sent: what is handed on to a
    /// command or a tunnel.
    fn handed_on(&self, method: &str, params: &Map<String, Value>) -> Option<Answer> {
        let answer = (|| {
            match method {
                "exec.stdin" | "tunnel.send" => {
                    let (table, key) = if method == "exec.stdin" {
                        (&self.execs, "exec")
                    } else {
                        (&self.tunnels, "tunnel")
                    };
                    let exchange = self.exchange(table, method, key, params)?;
                    let data = data(method, params)?;
                    let stream = if method == "exec.stdin" {
                        Stream::Stdin
                    } else {
                        Stream::Data
                    };
                    if !data.is_empty() {
                        exchange.tell(Order::Feed(stream, data));
                    }
                    if params.get("eof").and_then(Value::as_bool) == Some(true) {
                        exchange.tell(Order::End(stream));
                    }
                }
                "exec.signal" => {
                    let exchange = self.exchange(&self.execs, method, "exec", params)?;
                    let sig = params
                        .get("sig")
                        .and_then(Value::as_i64)
                        .and_then(|sig| i32::try_from(sig).ok())
                        .ok_or_else(|| params_refused(method, "sig as a signal"))?;
                    exchange.tell(Order::Signal(sig));
                }
                "exec.resize" => {
                    let exchange = self.exchange(&self.execs, method, "exec", params)?;
                    let size = |key: &str| {
                        params
                            .get(key)
                            .and_then(Value::as_u64)
                            .and_then(|n| u16::try_from(n).ok())
                            .ok_or_else(|| params_refused(method, format!("{key} as a size")))
                    };
                    exchange.tell(Order::Resize(size("rows")?, size("cols")?));
                }
                "exec.hold" => {
                    let exchange = self.exchange(&self.execs, method, "exec", params)?;
                    let held = params
                        .get("held")
                        .and_then(Value::as_bool)
                        .ok_or_else(|| params_refused(method, "held as a boolean"))?;
                    exchange.tell(Order::Hold(held));
                }
                _ => return Ok(None),
            }
            Ok(Some(json!({})))
        })();
        answer.transpose()
    }

    fn exec(
        self: &Arc<Self>,
        scope: String,
        params: &Map<String, Value>,
        notify: Notify,
        queue: Arc<Queue>,
        exports: Arc<ExportTable>,
    ) -> Answer {
        let name = self.next("exec");
        let id = self.ids.fetch_add(1, Ordering::Relaxed);
        let ops = Arc::downgrade(self);
        let forgotten = name.clone();
        let outbox = Arc::new(Notified {
            notify,
            queue,
            name: name.clone(),
            exec: true,
            over: Arc::new(move || {
                if let Some(ops) = ops.upgrade() {
                    locked(&ops.execs).remove(&forgotten);
                }
            }),
        });
        let sink = sessions::exec(id, params, None, exports, outbox).map_err(|e| failed(&e))?;
        locked(&self.execs).insert(name.clone(), (scope, Exchange::start(name.clone(), sink)));
        Ok(json!({"exec": name}))
    }

    /// `tunnel.open {host, port}` -> `{tunnel}`, answered once the connection is made
    /// or with the errno it failed with.
    async fn tunnel(
        self: &Arc<Self>,
        scope: String,
        params: &Map<String, Value>,
        notify: Notify,
        queue: Arc<Queue>,
    ) -> Answer {
        let name = self.next("tunnel");
        let id = self.ids.fetch_add(1, Ordering::Relaxed);
        let ops = Arc::downgrade(self);
        let forgotten = name.clone();
        let outbox = Arc::new(Notified {
            notify,
            queue,
            name: name.clone(),
            exec: false,
            over: Arc::new(move || {
                if let Some(ops) = ops.upgrade() {
                    locked(&ops.tunnels).remove(&forgotten);
                }
            }),
        });
        let (tell, told) = tokio::sync::oneshot::channel();
        let opened: tunnel::Opened = Box::new(move |outcome| {
            let _ = tell.send(outcome);
        });
        let sink =
            tunnel::connect_telling(id, params, outbox, Some(opened)).map_err(|e| failed(&e))?;
        match told.await {
            Ok(Ok(())) => {}
            Ok(Err(error)) => return Err(failed(&error)),
            Err(_) => {
                return Err(failed(&RemoteError::new(
                    libc::ECONNABORTED,
                    "the tunnel ended before it connected",
                )));
            }
        }
        locked(&self.tunnels).insert(name.clone(), (scope, Exchange::start(name.clone(), sink)));
        Ok(json!({"tunnel": name}))
    }

    /// `scope.open {scope, exports?, fence?}`: the scope opened on the channel, its
    /// exports as `node.hello` says them.
    fn open(&self, params: &Map<String, Value>, scopes: &Scopes) -> Answer {
        const METHOD: &str = "scope.open";
        if let Some(other) = params
            .keys()
            .find(|key| *key != "scope" && *key != "exports" && *key != "fence")
        {
            return Err(refuse(-32602, format!("{METHOD} takes no {other}.")));
        }
        let scope = scope_of(METHOD, params)?;
        let fence = match params.get("fence") {
            None => None,
            Some(Value::Object(policy)) => Some(policy),
            Some(_) => return Err(params_refused(METHOD, "fence as an object")),
        };
        let exports = match params.get("exports") {
            None | Some(Value::Null) => None,
            Some(Value::Array(given)) if given.is_empty() => None,
            Some(Value::Array(_)) if scopes.given().is_some() => {
                return Err(refuse(
                    403,
                    "This anchor serves the exports it was started with.",
                ));
            }
            Some(Value::Array(given)) => {
                Some(Arc::new(crate::node::control::export_table(METHOD, given)?))
            }
            Some(_) => return Err(params_refused(METHOD, "exports as an array")),
        };
        if !scopes.open(&scope, exports) {
            return Err(refuse(409, format!("There is a scope {scope} already.")));
        }
        let served = scopes.get(&scope).flatten();
        let mut answer = Map::new();
        answer.insert(
            "exports".into(),
            served
                .as_ref()
                .map_or_else(|| json!([]), |table| table.hello()),
        );
        if let (Some(table), Some(policy)) = (served, fence) {
            answer.extend(crate::fence::abroad::forecast(policy, &table));
        }
        Ok(Value::Object(answer))
    }

    /// `scope.close {scope}` -> `{}`: the scope closed, and what was started in it ended.
    fn close(&self, params: &Map<String, Value>, scopes: &Scopes) -> Answer {
        const METHOD: &str = "scope.close";
        if let Some(other) = params.keys().find(|key| *key != "scope") {
            return Err(refuse(-32602, format!("{METHOD} takes no {other}.")));
        }
        let scope = scope_of(METHOD, params)?;
        scopes.close(&scope);
        self.forget(&scope);
        Ok(json!({}))
    }

    /// Ends the commands, tunnels and pending writes of `scope`.
    fn forget(&self, scope: &str) {
        locked(&self.execs).retain(|_, (of, _)| of != scope);
        locked(&self.tunnels).retain(|_, (of, _)| of != scope);
        locked(&self.pending).retain(|(of, _), _| of != scope);
    }

    /// `fs.write {path, data, offset?, mode?, mtime_ns?, eof?}` -> `{size}`.
    fn write(&self, scope: &str, params: &Map<String, Value>, exports: &ExportTable) -> Answer {
        const METHOD: &str = "fs.write";
        let path = params
            .get("path")
            .and_then(Value::as_str)
            .ok_or_else(|| params_refused(METHOD, "path as a text"))?
            .to_owned();
        let data = data(METHOD, params)?;
        if data.len() > MOST {
            return Err(refuse(413, "That is more than a call here may carry."));
        }
        let offset = match params.get("offset") {
            None | Some(Value::Null) => 0,
            Some(said) => said
                .as_u64()
                .ok_or_else(|| params_refused(METHOD, "offset as a size"))?
                as usize,
        };
        let eof = params.get("eof").and_then(Value::as_bool).unwrap_or(true);
        let mtime_ns = params.get("mtime_ns").and_then(Value::as_i64);
        let path = (scope.to_owned(), path);
        let mut pending = locked(&self.pending);
        pending.retain(|_, one| one.touched.elapsed() < PENDING);
        if offset == 0 {
            // Any integer, masked to 0o7777 as it lands.
            let mode = match params.get("mode") {
                None | Some(Value::Null) => None,
                Some(said) => Some(
                    said.as_i64()
                        .ok_or_else(|| params_refused(METHOD, "mode as an integer"))?
                        as u32,
                ),
            };
            let landing = exports
                .walk(&path.1, Last::Landing)
                .map_err(|e| failed(&e))?;
            let landing = Landing::at(landing);
            let (temp, file) = landing.spare(mode).map_err(|e| failed(&e))?;
            pending.insert(
                path.clone(),
                Pending {
                    landing,
                    temp,
                    file: Some(file),
                    mode,
                    size: 0,
                    touched: Instant::now(),
                },
            );
        }
        let one = pending.get_mut(&path).filter(|one| one.size == offset);
        let Some(one) = one else {
            let had = pending.get(&path).map_or(0, |one| one.size);
            return Err(refuse(409, format!("Write at {had}.")));
        };
        if !data.is_empty() {
            let written = one.file.as_mut().map(|file| file.write_all(&data));
            if let Some(Err(error)) = written {
                let error = RemoteError::from_io(&error, Some(&one.landing.beside(&one.temp)));
                pending.remove(&path);
                return Err(failed(&error));
            }
            one.size += data.len();
        }
        one.touched = Instant::now();
        let size = one.size;
        if !eof {
            return Ok(json!({"size": size}));
        }
        let mut one = pending.remove(&path).expect("pending");
        drop(pending);
        let file = one
            .file
            .take()
            .expect("a pending write holds its file until it lands");
        one.landing
            .commit(&one.temp, file, one.mode, mtime_ns)
            .map_err(|e| failed(&e))?;
        Ok(json!({"size": size}))
    }
}

/// The `scope` a call names: a name of one.
fn scope_of(method: &str, params: &Map<String, Value>) -> Result<String, Refusal> {
    match params.get("scope") {
        Some(Value::String(scope)) if is_edge_name(scope) => Ok(scope.clone()),
        Some(_) => Err(params_refused(method, "scope as a scope name")),
        None => Err(refuse(-32602, format!("{method} needs scope."))),
    }
}

/// `data`, base64, decoded; none where absent.
fn data(method: &str, params: &Map<String, Value>) -> Result<Vec<u8>, Refusal> {
    match params.get("data") {
        None | Some(Value::Null) => Ok(Vec::new()),
        Some(Value::String(text)) => base64::engine::general_purpose::STANDARD
            .decode(text)
            .map_err(|_| params_refused(method, "data as base64")),
        Some(_) => Err(params_refused(method, "data as base64")),
    }
}

/// `fs.read {path, offset?, length?}` -> `{data, eof, size, mode, mtime_ns}`.
fn read(params: &Map<String, Value>, exports: &ExportTable) -> Answer {
    const METHOD: &str = "fs.read";
    let path = params
        .get("path")
        .and_then(Value::as_str)
        .ok_or_else(|| params_refused(METHOD, "path as a text"))?;
    let number = |key: &str, default: u64| match params.get(key) {
        None | Some(Value::Null) => Ok(default),
        Some(said) => said
            .as_u64()
            .ok_or_else(|| params_refused(METHOD, format!("{key} as a size"))),
    };
    let offset = number("offset", 0)?;
    let length = number("length", MOST as u64)?.min(MOST as u64);
    let (mut file, info, real) = exports
        .walk(path, Last::Referent)
        .and_then(fsops::open_read)
        .map_err(|e| failed(&e))?;
    let os = |error: std::io::Error| failed(&RemoteError::from_io(&error, Some(&real)));
    file.seek(SeekFrom::Start(offset)).map_err(os)?;
    let size = info.size() as u64;
    let mut held = Vec::with_capacity(length.min(size) as usize);
    file.take(length).read_to_end(&mut held).map_err(os)?;
    Ok(json!({
        "data": b64(&held),
        "eof": offset + held.len() as u64 >= size,
        "size": size,
        "mode": info.mode(),
        "mtime_ns": info.mtime_ns(),
    }))
}

/// The metadata operation an `fs.<op>` is.
fn op_of(method: &str) -> Option<Op> {
    let op = Op::parse(method.strip_prefix("fs.")?)?;
    matches!(
        op,
        Op::Stat
            | Op::Listdir
            | Op::Mkdir
            | Op::Rmdir
            | Op::Unlink
            | Op::Rename
            | Op::Symlink
            | Op::Link
            | Op::Readlink
            | Op::Chmod
            | Op::Truncate
            | Op::Utime
    )
    .then_some(op)
}

impl Ops for Arc<AnchorOps> {
    fn call(
        &self,
        method: &str,
        params: Map<String, Value>,
        notify: Notify,
        context: Context,
    ) -> BoxFuture<Answer> {
        if let Some(answer) = self.handed_on(method, &params) {
            return Box::pin(async move { answer });
        }
        match method {
            "scope.open" => {
                // What is exported is looked at where it is, which takes as long as that does.
                let (ops, scopes) = (Arc::clone(self), context.scopes);
                return apart(move || ops.open(&params, &scopes));
            }
            "scope.close" => {
                let answer = self.close(&params, &context.scopes);
                return Box::pin(async move { answer });
            }
            _ => {}
        }
        let known = ["fs.read", "fs.write", "exec.start", "tunnel.open"].contains(&method)
            || op_of(method).is_some();
        if !known {
            let refused = refuse(-32601, format!("There is no method {method}."));
            return Box::pin(async move { Err(refused) });
        }
        let ops = Arc::clone(self);
        let method = method.to_owned();
        Box::pin(async move {
            let mut params = params;
            let scope = scope_of(&method, &params)?;
            params.remove("scope");
            let exports = context
                .scopes
                .get(&scope)
                .ok_or_else(|| refuse(404, format!("There is no scope {scope}.")))?;
            let queue = context.queue;
            let answer = if method == "tunnel.open" {
                ops.tunnel(scope.clone(), &params, notify, queue).await
            } else {
                let exports = exports.ok_or_else(|| {
                    failed(&RemoteError::new(
                        libc::EACCES,
                        "path is outside every export",
                    ))
                })?;
                let (working, named) = (Arc::clone(&ops), scope.clone());
                let work = move || match method.as_str() {
                    "fs.read" => read(&params, &exports),
                    "fs.write" => working.write(&named, &params, &exports),
                    "exec.start" => working.exec(named, &params, notify, queue, exports),
                    _ => match op_of(&method) {
                        Some(op) => fsops::run(op, &params, &exports)
                            .map(Value::Object)
                            .map_err(|e| failed(&e)),
                        None => Err(refuse(-32601, format!("There is no method {method}."))),
                    },
                };
                tokio::task::spawn_blocking(work).await.unwrap_or_else(|e| {
                    Err(refuse(-32603, format!("Something went wrong here: {e}")))
                })
            };
            // Closed meanwhile: what this call started in it ends as the close ended the rest.
            if context.scopes.get(&scope).is_none() {
                ops.forget(&scope);
            }
            answer
        })
    }

    fn at_once(&self, method: &str, params: &Map<String, Value>) -> Option<Handed> {
        self.handed_on(method, params).map(Handed::Now)
    }

    fn end(&self) {
        locked(&self.execs).clear();
        locked(&self.tunnels).clear();
        locked(&self.pending).clear();
    }
}

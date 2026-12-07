//! What an anchor serves on its control channel: `fs.*`, `exec.*` and
//! `tunnel.*`, with the params and results of the controller's methods of the same names, less
//! `anchor`.
//!
//! The work is the anchor's own: [`fsops`] for the metadata operations and for a file being
//! written, [`sessions::exec`] for a command, [`tunnel::connect`] for a tunnel and
//! [`forwards`] for a connection made to a socket it listens on, each a [`Sink`] fed in order
//! from a thread of its own, whose output comes back as notifications.

use std::collections::HashMap;
use std::fs::File;
use std::io::{Read as _, Seek as _, SeekFrom};
use std::os::unix::fs::MetadataExt as _;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::mpsc;
use std::sync::{Arc, Mutex, MutexGuard};
use std::time::{Duration, Instant};

use base64::Engine as _;
use serde_json::{Map, Value, json};

use crate::anchor::{ExportTable, Outbox, Sink, fsops, sessions, tunnel};
use crate::node::control::{Context, Notify, Ops, Refusal, refuse};
use crate::node::edges::BoxFuture;
use crate::node::forwards::{self, Forwards};
use crate::proto::{Frame, Kind, Meta, Op, ProtocolError, RemoteError, Stream};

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
}

impl Exchange {
    fn start(name: String, mut sink: Box<dyn Sink>) -> Arc<Exchange> {
        let (orders, taken) = mpsc::channel::<Order>();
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
        Arc::new(Exchange { orders })
    }

    fn tell(&self, order: Order) {
        let _ = self.orders.send(order);
    }
}

impl Drop for Exchange {
    fn drop(&mut self) {
        let _ = self.orders.send(Order::Shut);
    }
}

/// Where a command's or tunnel's frames go: notifications on the control channel.
struct Notified {
    notify: Notify,
    name: String,
    exec: bool,
    over: Arc<dyn Fn() + Send + Sync>,
}

impl Outbox for Notified {
    fn send(&self, frame: Frame) -> Result<(), ProtocolError> {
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
            _ => {}
        }
        Ok(())
    }
}

/// A file being written in pieces (`fs.write`), not yet landed.
struct Pending {
    writer: Box<dyn Sink>,
    size: usize,
    touched: Instant,
}

/// What the file a pending write landed as says of itself.
struct Landed(Mutex<Option<Meta>>);

impl Outbox for Landed {
    fn send(&self, frame: Frame) -> Result<(), ProtocolError> {
        if frame.kind == Kind::Rsp {
            *locked(&self.0) = Some(frame.meta);
        }
        Ok(())
    }
}

/// An anchor's operations on its control channel.
#[derive(Default)]
pub struct AnchorOps {
    ids: AtomicU64,
    execs: Mutex<HashMap<String, Arc<Exchange>>>,
    tunnels: Mutex<HashMap<String, Arc<Exchange>>>,
    pending: Mutex<HashMap<String, Pending>>,
    forwards: Mutex<Forwards>,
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
        table: &Mutex<HashMap<String, Arc<Exchange>>>,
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
            .cloned()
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
        params: &Map<String, Value>,
        notify: Notify,
        exports: Arc<ExportTable>,
    ) -> Answer {
        let name = self.next("exec");
        let id = self.ids.fetch_add(1, Ordering::Relaxed);
        let ops = Arc::downgrade(self);
        let forgotten = name.clone();
        let outbox = Arc::new(Notified {
            notify,
            name: name.clone(),
            exec: true,
            over: Arc::new(move || {
                if let Some(ops) = ops.upgrade() {
                    locked(&ops.execs).remove(&forgotten);
                }
            }),
        });
        let sink = sessions::exec(id, params, exports, outbox).map_err(|e| failed(&e))?;
        locked(&self.execs).insert(name.clone(), Exchange::start(name.clone(), sink));
        Ok(json!({"exec": name}))
    }

    /// `tunnel.open {host, port}` -> `{tunnel}`, answered once the connection is made
    /// or with the errno it failed with.
    async fn tunnel(self: &Arc<Self>, params: &Map<String, Value>, notify: Notify) -> Answer {
        let name = self.next("tunnel");
        let id = self.ids.fetch_add(1, Ordering::Relaxed);
        let ops = Arc::downgrade(self);
        let forgotten = name.clone();
        let outbox = Arc::new(Notified {
            notify,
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
        locked(&self.tunnels).insert(name.clone(), Exchange::start(name.clone(), sink));
        Ok(json!({"tunnel": name}))
    }

    /// `tunnel.listen {name}` -> `{listen, path, dir, exe}`: a socket called `name` in the
    /// anchor's own directory, each connection to which is announced as `tunnel.accepted` and
    /// carried as a tunnel.
    fn listen(self: &Arc<Self>, params: &Map<String, Value>, notify: Notify) -> Answer {
        const METHOD: &str = "tunnel.listen";
        let name = params
            .get("name")
            .and_then(Value::as_str)
            .filter(|name| forwards::plain(name))
            .ok_or_else(|| params_refused(METHOD, "name as a plain file name"))?
            .to_owned();
        let mut held = locked(&self.forwards);
        if held.taken(&name) {
            return Err(refuse(409, format!("{name} is in use.")));
        }
        let os = |error: std::io::Error| failed(&RemoteError::from_io(&error, None));
        let dir = held.dir().map_err(os)?;
        let path = dir.join(&name);
        // Waited on through the runtime, but accepted as a plain socket that the runtime's
        // reactor never holds: on macOS a Unix-domain stream registered with kqueue may have
        // its `shutdown` of writing never reach the peer (see `controller::proxy`).
        let listener = std::os::unix::net::UnixListener::bind(&path)
            .and_then(|listener| listener.set_nonblocking(true).map(|()| listener))
            .and_then(|listener| {
                // SAFETY: the listener is owned by the `AsyncFd`, so its descriptor stays open
                // and the same for as long as it is registered.
                unsafe { tokio::io::unix::AsyncFd::register(listener) }
                    .map_err(|refused| refused.into_parts().1)
            })
            .map_err(os)?;
        let listen = self.next("listen");
        let ops = Arc::downgrade(self);
        let named = listen.clone();
        let accepting = tokio::spawn(async move {
            loop {
                let Ok(mut ready) = listener.readable().await else {
                    return;
                };
                let accepted = match ready.try_io(|listener| listener.get_ref().accept()) {
                    Ok(accepted) => accepted,
                    Err(_would_block) => continue,
                };
                let Some(ops) = ops.upgrade() else {
                    return;
                };
                let Ok((stream, _)) = accepted else {
                    drop(ops);
                    tokio::time::sleep(Duration::from_millis(100)).await;
                    continue;
                };
                if let Err(error) = ops.accepted(&named, stream, Arc::clone(&notify)) {
                    tracing::info!("listen {named}: {}", error.strerror);
                }
            }
        });
        held.listened(name, listen.clone(), accepting.abort_handle());
        Ok(forwards::answer(&listen, &path, &dir))
    }

    /// One connection made to a socket listened on: announced, then carried as a tunnel.
    fn accepted(
        self: &Arc<Self>,
        listen: &str,
        stream: std::os::unix::net::UnixStream,
        notify: Notify,
    ) -> Result<(), RemoteError> {
        stream
            .set_nonblocking(false)
            .map_err(|e| RemoteError::from_io(&e, None))?;
        let name = self.next("tunnel");
        let ops = Arc::downgrade(self);
        let forgotten = name.clone();
        let over: Arc<dyn Fn() + Send + Sync> = Arc::new(move || {
            if let Some(ops) = ops.upgrade() {
                locked(&ops.tunnels).remove(&forgotten);
            }
        });
        // Held from before it is announced until it is in the table: what the controller
        // sends it once it has heard of it waits for it there, and so does its own end.
        let mut tunnels = locked(&self.tunnels);
        // Said before anything it carries is: what it carries is the tunnel's, which the
        // controller has to have heard of first.
        notify("tunnel.accepted", json!({"listen": listen, "tunnel": name}));
        let sink = forwards::carried(name.clone(), stream, notify, over)?;
        tunnels.insert(name.clone(), Exchange::start(name, sink));
        Ok(())
    }

    /// `tunnel.programs {programs: [{name, argv}]}` -> `{dir}`: a program in the anchor's own
    /// directory for each, which runs its `argv` with the words it is run with after it; every
    /// program written before that is not among them is taken away.
    fn programs(&self, params: &Map<String, Value>) -> Answer {
        const METHOD: &str = "tunnel.programs";
        let wrong = || params_refused(METHOD, "programs as a list of {name, argv}");
        let listed = params
            .get("programs")
            .and_then(Value::as_array)
            .ok_or_else(wrong)?;
        let mut programs: Vec<(String, Vec<String>)> = Vec::with_capacity(listed.len());
        for one in listed {
            let one = one.as_object().ok_or_else(wrong)?;
            let name = one
                .get("name")
                .and_then(Value::as_str)
                .filter(|name| forwards::plain(name) && !name.starts_with('.'))
                .ok_or_else(wrong)?;
            let argv: Vec<String> = one
                .get("argv")
                .and_then(Value::as_array)
                .and_then(|argv| {
                    argv.iter()
                        .map(|word| word.as_str().map(str::to_owned))
                        .collect::<Option<Vec<_>>>()
                })
                .filter(|argv| !argv.is_empty())
                .ok_or_else(wrong)?;
            if one.len() != 2 || programs.iter().any(|(had, _)| had == name) {
                return Err(wrong());
            }
            programs.push((name.to_owned(), argv));
        }
        let mut held = locked(&self.forwards);
        if let Some((name, _)) = programs.iter().find(|(name, _)| held.listening(name)) {
            return Err(refuse(409, format!("{name} is in use.")));
        }
        let dir = held
            .stock(&programs)
            .map_err(|e| failed(&RemoteError::from_io(&e, None)))?;
        Ok(json!({"dir": dir.to_string_lossy()}))
    }

    /// `fs.write {path, data, offset?, mode?, mtime_ns?, eof?}` -> `{size}`.
    fn write(&self, params: &Map<String, Value>, exports: &ExportTable) -> Answer {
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
        let mut pending = locked(&self.pending);
        pending.retain(|_, one| one.touched.elapsed() < PENDING);
        if offset == 0 {
            let mut request = Meta::new();
            request.insert("path".into(), Value::from(path.clone()));
            if let Some(mode) = params.get("mode").filter(|mode| !mode.is_null()) {
                request.insert("mode".into(), mode.clone());
            }
            let landed = Arc::new(Landed(Mutex::new(None)));
            let writer = fsops::write(0, &request, &[], exports, landed).map_err(|e| failed(&e))?;
            pending.insert(
                path.clone(),
                Pending {
                    writer,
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
            if let Err(error) = one.writer.feed(Stream::Data, &data) {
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
        one.writer.end(Stream::Data).map_err(|e| failed(&e))?;
        if let Some(mtime_ns) = mtime_ns {
            let mut request = Meta::new();
            request.insert("path".into(), Value::from(path));
            request.insert("mtime_ns".into(), Value::from(mtime_ns));
            fsops::run(Op::Utime, &request, exports).map_err(|e| failed(&e))?;
        }
        Ok(json!({"size": size}))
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
    let real = exports.resolve(path).map_err(|e| failed(&e))?;
    let named = crate::proto::json::from_os(real.as_os_str());
    let os = |error: std::io::Error| failed(&RemoteError::from_io(&error, Some(&named)));
    let mut file = File::open(&real).map_err(os)?;
    let info = file.metadata().map_err(os)?;
    if info.is_dir() {
        return Err(os(std::io::Error::from_raw_os_error(libc::EISDIR)));
    }
    file.seek(SeekFrom::Start(offset)).map_err(os)?;
    let mut held = Vec::with_capacity(length.min(info.size()) as usize);
    file.take(length).read_to_end(&mut held).map_err(os)?;
    let size = info.size();
    Ok(json!({
        "data": b64(&held),
        "eof": offset + held.len() as u64 >= size,
        "size": size,
        "mode": info.mode(),
        "mtime_ns": info.mtime() * 1_000_000_000 + info.mtime_nsec(),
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
        let ops = Arc::clone(self);
        let method = method.to_owned();
        Box::pin(async move {
            match method.as_str() {
                "tunnel.open" => return ops.tunnel(&params, notify).await,
                "tunnel.listen" => return ops.listen(&params, notify),
                "tunnel.programs" => return ops.programs(&params),
                _ => {}
            }
            let exports = context.exports.ok_or_else(|| {
                failed(&RemoteError::new(
                    libc::EACCES,
                    "path is outside every export",
                ))
            })?;
            let work = move || match method.as_str() {
                "fs.read" => read(&params, &exports),
                "fs.write" => ops.write(&params, &exports),
                "exec.start" => ops.exec(&params, notify, exports),
                _ => match op_of(&method) {
                    Some(op) => fsops::run(op, &params, &exports)
                        .map(Value::Object)
                        .map_err(|e| failed(&e)),
                    None => Err(refuse(-32601, format!("There is no method {method}."))),
                },
            };
            tokio::task::spawn_blocking(work)
                .await
                .unwrap_or_else(|e| Err(refuse(-32603, format!("Something went wrong here: {e}"))))
        })
    }

    fn at_once(&self, method: &str, params: &Map<String, Value>) -> Option<Answer> {
        self.handed_on(method, params)
    }

    fn end(&self) {
        locked(&self.execs).clear();
        locked(&self.tunnels).clear();
        locked(&self.pending).clear();
        locked(&self.forwards).end();
    }
}

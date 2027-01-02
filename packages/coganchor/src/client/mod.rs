//! The cog's client of an anchor: one HTTP/2 connection per edge ([`Edge`]) carrying gRPC
//! `coganchor.v1` for metadata, commands and tunnels, and S3 ([`s3::Objects`]) for file
//! content, behind the blocking [`RemoteClient`] the cog's threads call.
//!
//! Filesystem calls block (the traced process is stopped anyway); commands and tunnels are
//! asynchronous: what they bring arrives as [`Event`]s on a channel, so a command running for
//! minutes never stalls the supervisor.
//!
//! A cog's client rides the edge its node brought up ([`RemoteClient::over`]), on the node's
//! runtime. A client over a carrier of its own ([`RemoteClient::new`]) runs nothing before
//! [`RemoteClient::start`], where its runtime and threads are made.

pub mod edge;
pub mod s3;

use std::io;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::mpsc::{self, Receiver};
use std::sync::{Arc, Mutex, MutexGuard, OnceLock, RwLock};
use std::time::Duration;

use bytes::Bytes;
use serde_json::Value;
use tokio::runtime::{Handle, Runtime};
use tokio::sync::watch;
use tokio_stream::wrappers::ReceiverStream;

pub use edge::{Carrier, Edge, status_error};

use std::os::unix::ffi::{OsStrExt, OsStringExt as _};

use crate::anchor::fsops::Landing;
use crate::pb;
use crate::proto::{CASE_INSENSITIVE, Meta, Op, RemoteError, Stream};

/// How long a call may take before the target is presumed dead.
pub const DEFAULT_TIMEOUT: Duration = Duration::from_secs(120);

/// How many messages a command's or tunnel's input holds before a sender waits.
const QUEUED: usize = 64;

/// What arrives on a long-lived exchange.
#[derive(Debug)]
pub enum Event {
    /// A piece of one of the exchange's streams.
    Chunk(Stream, Vec<u8>),
    /// The end of one of its streams.
    End(Stream),
    /// What a command's fence was put up with on the target, said before anything of its
    /// output: `landlock`, `bwrap` or `seatbelt`, or `open` where the fence drawn there holds
    /// nothing. Never said of a command run with no fence.
    Fenced(String),
    /// The exchange closed: `{exit_code}` or `{signal}` for a command, `{}` for a tunnel; or
    /// the error that ended it, an `EPIPE` when the connection is lost.
    Done(Result<Meta, RemoteError>),
}

/// Makes the carrier, inside the runtime, once the client starts.
type Opener = Box<dyn FnOnce() -> io::Result<Box<dyn Carrier>> + Send>;

/// Where a client's edge comes from: a carrier it shakes HTTP/2 over on a runtime of its own,
/// or an edge already up on a runtime that is not its.
enum Source {
    Carrier(Opener),
    Edge(Handle, Edge, Option<Follow>),
}

/// The newest connection of an edge that is brought up again once it closes, if there is one.
pub type Follow = Box<dyn Fn() -> Option<Edge> + Send + Sync>;

/// How often a client whose edge closed looks for the edge brought up again.
const FOLLOWING: Duration = Duration::from_millis(50);

/// The connection a started client calls over, and the buckets on it.
#[derive(Clone)]
struct Linked {
    edge: Edge,
    objects: Arc<s3::Objects>,
}

/// What a started client runs on.
struct Live {
    handle: Handle,
    linked: RwLock<Linked>,
    /// Where a newer connection of the edge is found once this one closes.
    follow: Option<Follow>,
    /// The exports' roots and buckets, and whether the anchor folds case: what the buckets of
    /// a newer connection are made from.
    roots: Vec<(String, String)>,
    fold_case: bool,
}

/// What a handshake over an edge learnt: the edge, the buckets on it and what they are made
/// from, and the `Node.Hello` reply.
struct Shaken {
    edge: Edge,
    objects: s3::Objects,
    roots: Vec<(String, String)>,
    fold_case: bool,
    info: Meta,
}

/// A connection to an anchor.
pub struct RemoteClient {
    source: Mutex<Option<Source>>,
    runtime: Mutex<Option<Runtime>>,
    live: OnceLock<Live>,
    info: Mutex<Meta>,
    timeout: Duration,
    closed: AtomicBool,
    /// Tells calls in flight that the client is closing, so they return rather than wait.
    closing: watch::Sender<bool>,
    /// Held shared by every call on the runtime and exclusively by the close, which so never
    /// shuts the runtime down under a call still waiting on it.
    gate: RwLock<()>,
    ids: AtomicU64,
}

fn locked<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

fn closed() -> RemoteError {
    RemoteError::new(libc::EPIPE, "the connection to the target is closed")
}

impl RemoteClient {
    /// A client over the carrier `open` makes when it starts. Nothing runs until then.
    pub fn new<C, F>(open: F) -> RemoteClient
    where
        C: Carrier,
        F: FnOnce() -> io::Result<C> + Send + 'static,
    {
        RemoteClient::with_timeout(open, DEFAULT_TIMEOUT)
    }

    /// A client whose calls wait at most `timeout` for their replies.
    pub fn with_timeout<C, F>(open: F, timeout: Duration) -> RemoteClient
    where
        C: Carrier,
        F: FnOnce() -> io::Result<C> + Send + 'static,
    {
        let open: Opener = Box::new(move || open().map(|c| Box::new(c) as Box<dyn Carrier>));
        RemoteClient::of(Source::Carrier(open), timeout)
    }

    /// A client of the edge `edge`, already up, driven by the runtime `handle` names.
    pub fn over(handle: Handle, edge: Edge) -> RemoteClient {
        RemoteClient::of(Source::Edge(handle, edge, None), DEFAULT_TIMEOUT)
    }

    /// A client of the edge `edge`, as [`RemoteClient::over`], that calls over the connection
    /// `follow` finds once `edge`'s has closed: the edge brought up again.
    pub fn following(handle: Handle, edge: Edge, follow: Follow) -> RemoteClient {
        RemoteClient::of(Source::Edge(handle, edge, Some(follow)), DEFAULT_TIMEOUT)
    }

    fn of(source: Source, timeout: Duration) -> RemoteClient {
        RemoteClient {
            source: Mutex::new(Some(source)),
            runtime: Mutex::new(None),
            live: OnceLock::new(),
            info: Mutex::new(Meta::new()),
            timeout,
            closed: AtomicBool::new(false),
            closing: watch::channel(false).0,
            gate: RwLock::new(()),
            ids: AtomicU64::new(1),
        }
    }

    /// Asks the anchor who it is (`Node.Hello`), having first, for a client over a carrier of
    /// its own, started its runtime and shaken hands with HTTP/2 over it; returns that. Never
    /// call before a fork whose child must not inherit threads.
    pub fn start(&self) -> Result<Meta, RemoteError> {
        let _held = self.gate.read().unwrap_or_else(|p| p.into_inner());
        if self.live.get().is_some() {
            return Ok(self.info());
        }
        if self.closed.load(Ordering::SeqCst) {
            return Err(closed());
        }
        // Taken once: a start that failed leaves nothing to start again.
        let source = locked(&self.source).take().ok_or_else(|| {
            RemoteError::new(libc::ENOTCONN, "the connection to the target did not start")
        })?;
        let timeout = self.timeout;
        let (handle, edge, follow) = match source {
            Source::Edge(handle, edge, follow) => (handle, Ok(edge), follow),
            Source::Carrier(open) => {
                let runtime = tokio::runtime::Builder::new_multi_thread()
                    .worker_threads(2)
                    .thread_name("edge")
                    .enable_all()
                    .build()
                    .map_err(|error| RemoteError::from_io(&error, None))?;
                let handle = runtime.handle().clone();
                *locked(&self.runtime) = Some(runtime);
                let edge = handle.block_on(async move {
                    let carrier = open().map_err(|error| RemoteError::from_io(&error, None))?;
                    tokio::time::timeout(timeout, Edge::connect(carrier))
                        .await
                        .map_err(|_| unanswered(timeout))?
                        .map_err(|error| RemoteError::new(libc::EPROTO, error.to_string()))
                });
                (handle, edge, None)
            }
        };
        match edge.and_then(|edge| self.handshake(&handle, edge)) {
            Ok(Shaken {
                edge,
                objects,
                roots,
                fold_case,
                info,
            }) => {
                *locked(&self.info) = info.clone();
                let _ = self.live.set(Live {
                    handle,
                    linked: RwLock::new(Linked {
                        edge,
                        objects: Arc::new(objects),
                    }),
                    follow,
                    roots,
                    fold_case,
                });
                Ok(info)
            }
            Err(error) => {
                // Nothing is left running on a start that failed.
                if let Some(runtime) = locked(&self.runtime).take() {
                    runtime.shutdown_timeout(Duration::from_secs(1));
                }
                Err(error)
            }
        }
    }

    /// The edge, its buckets, and the `Node.Hello` reply.
    fn handshake(&self, handle: &Handle, edge: Edge) -> Result<Shaken, RemoteError> {
        let timeout = self.timeout;
        let (edge, hello) = handle.block_on(async move {
            let request = pb::HelloRequest {
                protocol: crate::node::control::SPOKEN.to_owned(),
            };
            let hello = tokio::time::timeout(timeout, edge.node().hello(request))
                .await
                .map_err(|_| unanswered(timeout))?
                .map_err(|status| status_error(&status))?
                .into_inner();
            Ok::<_, RemoteError>((edge, hello))
        })?;
        let roots: Vec<(String, String)> = hello
            .exports
            .iter()
            .map(|e| (text(&e.r#virtual), e.bucket.clone()))
            .collect();
        let fold_case = CASE_INSENSITIVE.contains(&hello.platform.as_str());
        let objects = s3::Objects::new(edge.h2().clone(), edge.origin(), &roots, fold_case)?;
        Ok(Shaken {
            edge,
            objects,
            roots,
            fold_case,
            info: hello_meta(hello),
        })
    }

    /// The `HELLO` reply, once started.
    pub fn info(&self) -> Meta {
        locked(&self.info).clone()
    }

    /// The running edge, or `EPIPE` before the start or after the close.
    fn live(&self) -> Result<&Live, RemoteError> {
        if self.closed.load(Ordering::SeqCst) {
            return Err(closed());
        }
        self.live.get().ok_or_else(|| {
            RemoteError::new(
                libc::ENOTCONN,
                "the connection to the target is not started",
            )
        })
    }

    /// The connection to call over: the one the client started on, or, once that has closed,
    /// the newer one its edge was brought up again on, waited for up to the timeout.
    fn linked(&self) -> Result<Linked, RemoteError> {
        let live = self.live()?;
        let now = live
            .linked
            .read()
            .unwrap_or_else(|p| p.into_inner())
            .clone();
        let Some(follow) = &live.follow else {
            return Ok(now);
        };
        if !now.edge.is_closed() {
            return Ok(now);
        }
        let until = std::time::Instant::now() + self.timeout;
        while std::time::Instant::now() < until && !self.closed.load(Ordering::SeqCst) {
            if let Some(newer) = follow().filter(|newer| !newer.is_closed()) {
                let objects = s3::Objects::new(
                    newer.h2().clone(),
                    newer.origin(),
                    &live.roots,
                    live.fold_case,
                )?;
                let linked = Linked {
                    edge: newer,
                    objects: Arc::new(objects),
                };
                *live.linked.write().unwrap_or_else(|p| p.into_inner()) = linked.clone();
                return Ok(linked);
            }
            std::thread::sleep(FOLLOWING);
        }
        Ok(now)
    }

    /// Runs `work` on the edge's runtime, for at most the timeout.
    fn wait<T>(
        &self,
        work: impl Future<Output = Result<T, RemoteError>>,
    ) -> Result<T, RemoteError> {
        let _held = self.gate.read().unwrap_or_else(|p| p.into_inner());
        let live = self.live()?;
        let timeout = self.timeout;
        let mut closing = self.closing.subscribe();
        live.handle.block_on(async move {
            tokio::select! {
                done = tokio::time::timeout(timeout, work) => {
                    done.map_err(|_| unanswered(timeout))?
                }
                _ = closing.wait_for(|closing| *closing) => Err(closed()),
            }
        })
    }

    /// One short filesystem request, waiting for its reply: `request` and the reply are the
    /// metadata the session wire spelled them with.
    pub fn call(&self, op: Op, request: Meta) -> Result<Meta, RemoteError> {
        let fs = self.linked()?.edge.fs();
        self.wait(fs_call(fs, op, request))
    }

    /// A whole file's content and its `{size, mode, mtime_ns}`.
    pub fn read_file(&self, path: &str) -> Result<(Vec<u8>, Meta), RemoteError> {
        let objects = self.linked()?.objects;
        self.wait(objects.get(path))
    }

    /// The inode of a file on the target.
    pub fn number(&self, path: &str) -> Result<u64, RemoteError> {
        let objects = self.linked()?.objects;
        self.wait(objects.number(path))
    }

    /// Writes a whole file, returning its `{kind, mode, size, mtime_ns}` as it now is.
    pub fn write_file(
        &self,
        path: &str,
        data: &[u8],
        mode: Option<u32>,
    ) -> Result<Meta, RemoteError> {
        let objects = self.linked()?.objects;
        let data = Bytes::copy_from_slice(data);
        self.wait(async move {
            objects.put(path, data, mode).await?;
            objects.head(path).await
        })
    }

    /// Starts a command; `request` is the `EXEC` metadata the session wire spelled:
    /// `{argv, program, cwd, env, tty, winsize, fence}`.
    pub fn start_exec(&self, request: Meta) -> Result<Exchange, RemoteError> {
        let start = exec_start(&request)?;
        let linked = self.linked()?;
        let live = self.live()?;
        let (input, queued) = tokio::sync::mpsc::channel(QUEUED);
        input
            .try_send(pb::ExecIn {
                msg: Some(pb::exec_in::Msg::Start(start)),
            })
            .map_err(|_| closed())?;
        let (count, taken) = watch::channel(0);
        let (events, received) = mpsc::channel();
        let mut client = linked.edge.exec();
        let mut events = Ending(Some(events));
        live.handle.spawn(async move {
            let outcome = match client.run(ReceiverStream::new(queued)).await {
                Ok(answer) => exec_events(answer.into_inner(), events.sender(), &count).await,
                Err(status) => Err(status_error(&status)),
            };
            events.done(outcome);
        });
        Ok(self.exchange(Outlet::Exec(input), received, taken))
    }

    /// Opens a TCP tunnel out of the anchor's machine.
    pub fn open_tunnel(&self, host: &str, port: u16) -> Result<Exchange, RemoteError> {
        let linked = self.linked()?;
        let live = self.live()?;
        let (input, queued) = tokio::sync::mpsc::channel(QUEUED);
        input
            .try_send(pb::TunnelIn {
                msg: Some(pb::tunnel_in::Msg::Open(pb::TunnelOpen {
                    host: host.to_owned(),
                    port: u32::from(port),
                })),
            })
            .map_err(|_| closed())?;
        let (events, received) = mpsc::channel();
        let mut client = linked.edge.tunnel();
        let mut events = Ending(Some(events));
        live.handle.spawn(async move {
            let outcome = match client.open(ReceiverStream::new(queued)).await {
                Ok(answer) => tunnel_events(answer.into_inner(), events.sender()).await,
                Err(status) => Err(status_error(&status)),
            };
            events.done(outcome);
        });
        let outlet = Outlet::Tunnel(Mutex::new(Some(input)));
        Ok(self.exchange(outlet, received, watch::channel(u64::MAX).1))
    }

    fn exchange(
        &self,
        outlet: Outlet,
        events: Receiver<Event>,
        taken: watch::Receiver<u64>,
    ) -> Exchange {
        let protocol = self
            .info()
            .get("protocol")
            .and_then(Value::as_str)
            .map(str::to_owned);
        Exchange {
            id: self.ids.fetch_add(1, Ordering::SeqCst),
            events,
            taken,
            outlet,
            unreads: protocol
                .as_deref()
                .is_some_and(crate::node::control::hears_unread),
        }
    }

    /// Closes the connection: every open exchange receives `Event::Done(Err(..))`.
    pub fn close(&self) {
        self.closed.store(true, Ordering::SeqCst);
        self.closing.send_replace(true);
        drop(locked(&self.source).take());
        {
            // Every call in flight has seen `closing` and let go of the gate.
            let _quiet = self.gate.write().unwrap_or_else(|p| p.into_inner());
            if let Some(runtime) = locked(&self.runtime).take() {
                // Its tasks are dropped with it, the connection's among them, which closes the
                // carrier: an anchor on a pipe sees its input end and goes.
                runtime.shutdown_timeout(Duration::from_secs(1));
            }
        }
    }
}

impl Drop for RemoteClient {
    fn drop(&mut self) {
        self.close();
    }
}

fn unanswered(timeout: Duration) -> RemoteError {
    RemoteError::new(
        libc::ETIMEDOUT,
        format!("the target did not reply within {}s", timeout.as_secs_f64()),
    )
}

/// An exchange's events, ended with `Event::Done` once and for all: by its outcome, or by an
/// `EPIPE` when the task carrying it is dropped with the runtime.
struct Ending(Option<mpsc::Sender<Event>>);

impl Ending {
    fn sender(&self) -> &mpsc::Sender<Event> {
        self.0.as_ref().expect("not yet done")
    }

    fn done(&mut self, outcome: Result<Meta, RemoteError>) {
        if let Some(events) = self.0.take() {
            let _ = events.send(Event::Done(outcome));
        }
    }
}

impl Drop for Ending {
    fn drop(&mut self) {
        self.done(Err(closed()));
    }
}

/// Where an exchange's input goes. A tunnel's input ends by its stream ending, so its sender
/// is let go of then.
enum Outlet {
    Exec(tokio::sync::mpsc::Sender<pb::ExecIn>),
    Tunnel(Mutex<Option<tokio::sync::mpsc::Sender<pb::TunnelIn>>>),
}

/// A command or tunnel in progress.
pub struct Exchange {
    /// Its number on this client.
    pub id: u64,
    /// What arrives on it, ending with `Event::Done`.
    pub events: Receiver<Event>,
    /// How many bytes of a command's standard input its pipe took so far, heard however long its
    /// events wait; the most there can be where nothing says it. Closed once the command is over.
    pub taken: watch::Receiver<u64>,
    outlet: Outlet,
    /// Whether the node takes `ExecIn.unread`.
    unreads: bool,
}

impl Exchange {
    fn exec(&self, msg: pb::exec_in::Msg) -> Result<(), RemoteError> {
        match &self.outlet {
            Outlet::Exec(sender) => sender
                .blocking_send(pb::ExecIn { msg: Some(msg) })
                .map_err(|_| closed()),
            Outlet::Tunnel(_) => Err(RemoteError::new(libc::EINVAL, "a tunnel runs no command")),
        }
    }

    /// Sends bytes on `stream` (`Stdin` for a command, `Data` for a tunnel). Blocks while the
    /// connection is behind; never call from inside the edge's runtime.
    pub fn send(&self, stream: Stream, body: &[u8]) -> Result<(), RemoteError> {
        match (stream, &self.outlet) {
            (Stream::Stdin, _) => self.exec(pb::exec_in::Msg::Stdin(pb::ExecStdin {
                data: body.to_vec(),
                eof: false,
            })),
            (Stream::Data, Outlet::Tunnel(sender)) => {
                let sender = locked(sender).clone().ok_or_else(closed)?;
                sender
                    .blocking_send(pb::TunnelIn {
                        msg: Some(pb::tunnel_in::Msg::Data(body.to_vec())),
                    })
                    .map_err(|_| closed())
            }
            (Stream::Data, Outlet::Exec(_)) => {
                Err(RemoteError::new(libc::EINVAL, "a command is no tunnel"))
            }
            _ => Err(RemoteError::new(libc::EINVAL, "nothing is sent on output")),
        }
    }

    /// Ends `stream`: a command's standard input is closed; a tunnel's writing half is shut,
    /// which its call's request stream ending says.
    pub fn end(&self, stream: Stream) -> Result<(), RemoteError> {
        match (stream, &self.outlet) {
            (Stream::Stdin, _) => self.exec(pb::exec_in::Msg::Stdin(pb::ExecStdin {
                data: Vec::new(),
                eof: true,
            })),
            (Stream::Data, Outlet::Tunnel(sender)) => {
                locked(sender).take();
                Ok(())
            }
            (Stream::Data, Outlet::Exec(_)) => {
                Err(RemoteError::new(libc::EINVAL, "a command is no tunnel"))
            }
            _ => Err(RemoteError::new(libc::EINVAL, "nothing is sent on output")),
        }
    }

    /// Sends the command's process group `signal`.
    pub fn signal(&self, signal: i32) -> Result<(), RemoteError> {
        self.exec(pb::exec_in::Msg::Signal(pb::ExecSignal { sig: signal }))
    }

    /// Resizes the terminal the command runs under.
    pub fn resize(&self, rows: u16, cols: u16) -> Result<(), RemoteError> {
        self.exec(pb::exec_in::Msg::Resize(pb::Winsize {
            rows: u32::from(rows),
            cols: u32::from(cols),
        }))
    }

    /// Stops (or resumes) passing the command's terminal output on.
    pub fn hold(&self, held: bool) -> Result<(), RemoteError> {
        self.exec(pb::exec_in::Msg::Hold(pb::ExecHold { held }))
    }

    /// Says that nobody reads the command's output `stream` (`Stdout` or `Stderr`) any more. A
    /// node of before 4.1, which has no such message, is not told: it reads the output on.
    pub fn unread(&self, stream: Stream) -> Result<(), RemoteError> {
        if !self.unreads {
            return Ok(());
        }
        let stream = match stream {
            Stream::Stdout => 1,
            Stream::Stderr => 2,
            Stream::Stdin | Stream::Data => {
                return Err(RemoteError::new(libc::EINVAL, "only an output is read"));
            }
        };
        self.exec(pb::exec_in::Msg::Unread(pb::ExecUnread { stream }))
    }
}

/// Hands a command's output on as events, and what its pipe took as `count`; its outcome is how
/// it exited.
async fn exec_events(
    mut output: tonic::Streaming<pb::ExecOut>,
    events: &mpsc::Sender<Event>,
    count: &watch::Sender<u64>,
) -> Result<Meta, RemoteError> {
    let mut exited = None;
    while let Some(said) = output.message().await.map_err(|s| status_error(&s))? {
        match said.msg {
            Some(pb::exec_out::Msg::Output(out)) => {
                let stream = match out.stream {
                    2 => Stream::Stderr,
                    _ => Stream::Stdout,
                };
                let _ = events.send(Event::Chunk(stream, out.data));
            }
            Some(pb::exec_out::Msg::Fenced(said)) => {
                let _ = events.send(Event::Fenced(said.backend));
            }
            Some(pb::exec_out::Msg::Taken(said)) => {
                count.send_if_modified(|count| {
                    let more = said.count > *count;
                    *count = said.count.max(*count);
                    more
                });
            }
            Some(pb::exec_out::Msg::Exited(how)) => {
                exited = Some(match how.how {
                    Some(pb::exec_exited::How::Signal(signal)) => crate::meta! {"signal" => signal},
                    Some(pb::exec_exited::How::ExitCode(code)) => {
                        crate::meta! {"exit_code" => code}
                    }
                    None => {
                        return Err(RemoteError::new(
                            libc::EPROTO,
                            "the command exited without saying how",
                        ));
                    }
                });
            }
            None => {}
        }
    }
    exited.ok_or_else(|| RemoteError::new(libc::EPROTO, "the command ended without exiting"))
}

/// Hands a tunnel's bytes on as events; the call's end is the end of the remote side's.
async fn tunnel_events(
    mut output: tonic::Streaming<pb::TunnelOut>,
    events: &mpsc::Sender<Event>,
) -> Result<Meta, RemoteError> {
    while let Some(said) = output.message().await.map_err(|s| status_error(&s))? {
        let _ = events.send(Event::Chunk(Stream::Data, said.data));
    }
    let _ = events.send(Event::End(Stream::Data));
    Ok(Meta::new())
}

/// Bytes the node wire carries for a path, as this side's text spells them.
fn text(bytes: &[u8]) -> String {
    crate::proto::json::from_os(std::ffi::OsStr::from_bytes(bytes))
}

/// A path as the node wire carries it: its bytes.
fn bytes(text: &str) -> Vec<u8> {
    crate::proto::json::to_os(text).into_vec()
}

/// The `Node.Hello` reply, as the cog's code reads it.
fn hello_meta(hello: pb::HelloReply) -> Meta {
    let exports: Vec<Value> = hello
        .exports
        .iter()
        .map(|e| serde_json::json!({"virtual": text(&e.r#virtual), "real": text(&e.real)}))
        .collect();
    let fence = hello.fence.unwrap_or_default();
    crate::meta! {
        "version" => hello.version,
        "protocol" => hello.protocol,
        "hostname" => hello.hostname,
        "platform" => hello.platform,
        "pid" => hello.pid,
        "capability" => hello.capability,
        "exports" => exports,
        "fence" => serde_json::json!({"fs": fence.fs, "net": fence.net}),
        "exe" => hello.exe,
    }
}

/// A request's fields, read as the anchor read them off the session wire.
struct Fields<'a> {
    op: Op,
    meta: &'a Meta,
}

impl Fields<'_> {
    fn malformed(&self, why: impl std::fmt::Display) -> RemoteError {
        RemoteError::new(
            libc::EINVAL,
            format!("malformed {} request: {why}", self.op.as_str()),
        )
    }

    fn str(&self, key: &str) -> Result<String, RemoteError> {
        match self.meta.get(key) {
            Some(Value::String(said)) => Ok(said.clone()),
            Some(_) => Err(self.malformed(format!("{key} must be a string"))),
            None => Err(self.malformed(format!("'{key}'"))),
        }
    }

    fn maybe_int(&self, key: &str) -> Result<Option<i64>, RemoteError> {
        match self.meta.get(key) {
            None | Some(Value::Null) => Ok(None),
            Some(Value::Bool(said)) => Ok(Some(i64::from(*said))),
            Some(said) => said
                .as_i64()
                .map(Some)
                .ok_or_else(|| self.malformed(format!("{key} must be an integer"))),
        }
    }

    fn int(&self, key: &str) -> Result<i64, RemoteError> {
        self.maybe_int(key)?
            .ok_or_else(|| self.malformed(format!("'{key}'")))
    }

    /// A flag, read for its truth as Python reads it.
    fn flag(&self, key: &str) -> bool {
        match self.meta.get(key) {
            None | Some(Value::Null) => false,
            Some(Value::Bool(b)) => *b,
            Some(Value::Number(n)) => n.as_f64() != Some(0.0),
            Some(Value::String(s)) => !s.is_empty(),
            Some(Value::Array(a)) => !a.is_empty(),
            Some(Value::Object(o)) => !o.is_empty(),
        }
    }

    /// A mode, which no bit outside 32 can be part of.
    fn mode(&self, said: i64) -> Result<u32, RemoteError> {
        u32::try_from(said).map_err(|_| self.malformed("mode out of range"))
    }

    fn bytes(&self, key: &str) -> Result<Vec<u8>, RemoteError> {
        self.str(key).map(|said| bytes(&said))
    }

    fn path(&self) -> Result<pb::PathRequest, RemoteError> {
        Ok(pb::PathRequest {
            path: self.bytes("path")?,
        })
    }
}

/// One `Fs` call, its request and reply in the session wire's metadata.
async fn fs_call(
    mut fs: pb::fs_client::FsClient<edge::H2>,
    op: Op,
    request: Meta,
) -> Result<Meta, RemoteError> {
    let f = Fields { op, meta: &request };
    let done = |_: tonic::Response<pb::Empty>| Meta::new();
    let failed = |status: tonic::Status| status_error(&status);
    match op {
        Op::Stat => {
            let entry = fs.stat(f.path()?).await.map_err(failed)?.into_inner();
            Ok(entry_meta(entry, None))
        }
        Op::Listdir => {
            let listing = fs.list_dir(f.path()?).await.map_err(failed)?.into_inner();
            let entries: Vec<Value> = listing
                .entries
                .into_iter()
                .map(|entry| {
                    Value::Object(entry_meta(
                        entry.stat.unwrap_or_default(),
                        Some(&entry.name),
                    ))
                })
                .collect();
            Ok(crate::meta! {
                "entries" => entries,
                "mode" => listing.mode,
                "mtime_ns" => listing.mtime_ns,
            })
        }
        Op::Mkdir => {
            let request = pb::MkdirRequest {
                path: f.bytes("path")?,
                mode: f.maybe_int("mode")?.map(|mode| f.mode(mode)).transpose()?,
                parents: f.flag("parents"),
            };
            fs.mkdir(request).await.map(done).map_err(failed)
        }
        Op::Rmdir => fs.rmdir(f.path()?).await.map(done).map_err(failed),
        Op::Unlink => fs.unlink(f.path()?).await.map(done).map_err(failed),
        Op::Rename => {
            let request = pb::RenameRequest {
                src: f.bytes("src")?,
                dst: f.bytes("dst")?,
                replace: request.contains_key("replace").then(|| f.flag("replace")),
            };
            fs.rename(request).await.map(done).map_err(failed)
        }
        Op::Symlink => {
            let request = pb::SymlinkRequest {
                path: f.bytes("path")?,
                target: f.bytes("target")?,
            };
            fs.symlink(request).await.map(done).map_err(failed)
        }
        Op::Link => {
            let request = pb::LinkRequest {
                src: f.bytes("src")?,
                dst: f.bytes("dst")?,
            };
            fs.link(request).await.map(done).map_err(failed)
        }
        Op::Readlink => {
            let said = fs.readlink(f.path()?).await.map_err(failed)?.into_inner();
            Ok(crate::meta! {"target" => text(&said.target)})
        }
        Op::Chmod => {
            let request = pb::ChmodRequest {
                path: f.bytes("path")?,
                mode: f.mode(f.int("mode")?)? & 0o7777,
            };
            fs.chmod(request).await.map(done).map_err(failed)
        }
        Op::Truncate => {
            let request = pb::TruncateRequest {
                path: f.bytes("path")?,
                size: u64::try_from(f.int("size")?)
                    .map_err(|_| f.malformed("size out of range"))?,
            };
            fs.truncate(request).await.map(done).map_err(failed)
        }
        Op::Utime => {
            let request = pb::UtimeRequest {
                path: f.bytes("path")?,
                atime_ns: f.maybe_int("atime_ns")?,
                mtime_ns: f.maybe_int("mtime_ns")?,
            };
            fs.utime(request).await.map(done).map_err(failed)
        }
        _ => Err(RemoteError::new(
            libc::ENOSYS,
            format!("unsupported op {}", op.as_str()),
        )),
    }
}

/// An entry as the cog's code reads one: `{kind, mode, size, mtime_ns}`, with `name` in a
/// listing and `target` for a link.
fn entry_meta(entry: pb::StatReply, name: Option<&[u8]>) -> Meta {
    let kind = match pb::Kind::try_from(entry.kind).unwrap_or(pb::Kind::Other) {
        pb::Kind::File => "file",
        pb::Kind::Dir => "dir",
        pb::Kind::Link => "link",
        pb::Kind::Other | pb::Kind::Unspecified => "other",
    };
    let mut said = crate::meta! {
        "kind" => kind,
        "mode" => entry.mode,
        "size" => entry.size,
        "mtime_ns" => entry.mtime_ns,
    };
    if let Some(name) = name {
        said.insert("name".into(), Value::from(text(name)));
    }
    if kind == "link" {
        said.insert("target".into(), Value::from(text(&entry.target)));
    }
    said
}

/// A command's `ExecStart` from its metadata `{argv, program, cwd, env, tty, winsize, fence,
/// sandbox}`, checked as the anchor checks it.
fn exec_start(meta: &Meta) -> Result<pb::ExecStart, RemoteError> {
    let invalid = |what: &str| RemoteError::new(libc::EINVAL, what.to_owned());
    let argv: Vec<Vec<u8>> = match meta.get("argv") {
        Some(Value::Array(items)) => items
            .iter()
            .map(|item| item.as_str().map(bytes))
            .collect::<Option<Vec<_>>>()
            .ok_or_else(|| invalid("argv must be a list of strings"))?,
        _ => return Err(invalid("argv must be a list of strings")),
    };
    let program = match meta.get("program") {
        None | Some(Value::Null) => Vec::new(),
        Some(Value::String(said)) => bytes(said),
        Some(_) => return Err(invalid("program must be a string")),
    };
    let cwd = meta
        .get("cwd")
        .and_then(Value::as_str)
        .map(bytes)
        .ok_or_else(|| invalid("cwd must be a string"))?;
    let env = match meta.get("env") {
        None | Some(Value::Null) => Default::default(),
        Some(Value::Object(said)) => said
            .iter()
            .map(|(name, value)| {
                value
                    .as_str()
                    .map(|value| (name.clone(), bytes(value)))
                    .ok_or_else(|| invalid("env values must be strings"))
            })
            .collect::<Result<_, _>>()?,
        Some(_) => return Err(invalid("env must be an object")),
    };
    let tty = match meta.get("tty") {
        None | Some(Value::Null) => false,
        Some(Value::Bool(said)) => *said,
        Some(_) => return Err(invalid("tty must be a boolean")),
    };
    // As the anchor reads one: what fits a terminal's `u16`.
    let size = |said: &Value| {
        said.as_u64()
            .and_then(|n| u16::try_from(n).ok())
            .map(u32::from)
    };
    let winsize = match meta.get("winsize") {
        None | Some(Value::Null) => None,
        Some(Value::Array(said)) if said.is_empty() => None,
        Some(Value::Array(said)) => match (
            said.len(),
            said.first().and_then(size),
            said.get(1).and_then(size),
        ) {
            (2, Some(rows), Some(cols)) => Some(pb::Winsize { rows, cols }),
            _ => return Err(invalid("winsize must be [rows, cols]")),
        },
        Some(_) => return Err(invalid("winsize must be [rows, cols]")),
    };
    let fence = match meta.get("fence") {
        None | Some(Value::Null) => String::new(),
        Some(said) => said.to_string(),
    };
    let sandbox = meta
        .get("sandbox")
        .and_then(Value::as_str)
        .unwrap_or_default()
        .to_owned();
    let callback_socket = meta
        .get("callback")
        .and_then(Value::as_str)
        .map(bytes)
        .unwrap_or_default();
    Ok(pb::ExecStart {
        argv,
        program,
        cwd,
        env,
        tty,
        winsize,
        fence,
        sandbox,
        callback_socket,
    })
}

/// Copies every file a cog serves its state in on `edge` into `into`,
/// the directory of the same index here: each key of bucket `e<i>` lands at that path below
/// `into[i]`, written whole beside it and renamed over it, with the mode and modification
/// time the server gives it. Answers how many files were copied.
pub async fn pull_state(edge: &Edge, into: &[std::path::PathBuf]) -> Result<u64, RemoteError> {
    let request = pb::HelloRequest {
        protocol: crate::node::control::SPOKEN.to_owned(),
    };
    let hello = edge
        .node()
        .hello(request)
        .await
        .map_err(|status| status_error(&status))?
        .into_inner();
    let mut roots: Vec<(String, String)> = hello
        .exports
        .iter()
        .map(|e| (text(&e.r#virtual), e.bucket.clone()))
        .collect();
    // Bucket `e<i>` is the server's `i`th directory, whatever order `Hello` lists them in.
    roots.sort_by_key(|(_, bucket)| bucket[1..].parse::<usize>().unwrap_or(usize::MAX));
    let fold_case = CASE_INSENSITIVE.contains(&hello.platform.as_str());
    let objects = s3::Objects::new(edge.h2().clone(), edge.origin(), &roots, fold_case)?;
    let mut copied = 0;
    for index in 0..objects.len() {
        let Some(dir) = into.get(index) else {
            return Err(RemoteError::new(
                libc::ENOENT,
                format!("this cog keeps no state directory {index}"),
            ));
        };
        for key in objects.keys(index).await? {
            if key.split('/').any(|part| part == ".." || part.is_empty()) {
                return Err(RemoteError::new(
                    libc::EINVAL,
                    format!("refused key {key:?}"),
                ));
            }
            let (data, said) = objects.get_key(index, &key).await?;
            let at = dir.join(&key);
            landed(&at, &data, &said)?;
            copied += 1;
        }
    }
    Ok(copied)
}

/// Writes `data` whole at `at`, landed as an anchor's `PutObject` lands a file: by a temporary
/// of its own beside it, renamed over it with `said`'s mode and mtime.
fn landed(at: &std::path::Path, data: &[u8], said: &Meta) -> Result<(), RemoteError> {
    use std::io::Write as _;
    let failed = |error: io::Error| RemoteError::from_io(&error, None);
    std::fs::create_dir_all(at.parent().unwrap_or(std::path::Path::new("/"))).map_err(failed)?;
    let landing = Landing::in_place(at).map_err(failed)?;
    let mode = (said.get("mode").and_then(Value::as_u64)).map(|mode| mode as u32);
    let (temp, mut file) = landing.spare(mode)?;
    if let Err(error) = file.write_all(data) {
        landing.discard(&temp);
        return Err(failed(error));
    }
    let mtime = said.get("mtime_ns").and_then(Value::as_i64);
    landing.commit(&temp, file, mode, mtime).map(|_| ())
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A pulled file lands by a name nothing else has, through no link, and what cannot land
    /// leaves nothing beside it.
    #[test]
    fn a_pulled_file_lands_as_an_object_put_does() {
        use std::os::unix::fs::{MetadataExt as _, PermissionsExt as _, symlink};
        let dir = tempfile::tempdir().unwrap();
        let (deep, other) = (dir.path().join("deep"), dir.path().join("other"));
        std::fs::create_dir(&deep).unwrap();
        std::fs::write(&other, "other").unwrap();
        // A link laid where a name made of the process alone would land.
        let pid = std::process::id();
        for name in [format!(".log.hmz-{pid}.tmp"), format!("log.hmz-{pid}.tmp")] {
            symlink(&other, deep.join(name)).unwrap();
        }
        let said = crate::meta! {"mode" => 0o640, "mtime_ns" => 1_500_000_000_i64 * 1_000_000_000};
        landed(&deep.join("log"), b"kept", &said).unwrap();
        assert_eq!(std::fs::read(deep.join("log")).unwrap(), b"kept");
        assert_eq!(std::fs::read(&other).unwrap(), b"other");
        let info = std::fs::symlink_metadata(deep.join("log")).unwrap();
        assert!(info.is_file());
        assert_eq!((info.mode() & 0o7777, info.mtime()), (0o640, 1_500_000_000));

        std::fs::create_dir_all(deep.join("taken/by")).unwrap();
        let before = std::fs::read_dir(&deep).unwrap().count();
        landed(&deep.join("taken"), b"lost", &said).unwrap_err();
        assert_eq!(std::fs::read_dir(&deep).unwrap().count(), before);
        assert!(landed(&deep.join("new/log"), b"kept", &said).is_ok());

        // A directory that may be written but not listed is one to land in all the same.
        let listed = |mode| std::fs::Permissions::from_mode(mode);
        std::fs::set_permissions(deep.join("new"), listed(0o300)).unwrap();
        let unlisted = landed(&deep.join("new/other"), b"kept", &said);
        std::fs::set_permissions(deep.join("new"), listed(0o700)).unwrap();
        unlisted.unwrap();
    }

    #[test]
    fn exec_metadata_becomes_a_start() {
        let start = exec_start(&crate::meta! {
            "argv" => serde_json::json!(["sh", "-c", "true"]),
            "program" => "",
            "cwd" => "/w",
            "env" => serde_json::json!({"B": "2", "A": "1"}),
            "tty" => true,
            "winsize" => serde_json::json!([24, 80]),
            "fence" => serde_json::json!({"online": false}),
        })
        .unwrap();
        assert!(start.program.is_empty());
        assert_eq!(start.env.get("A").map(Vec::as_slice), Some(&b"1"[..]));
        assert_eq!(start.winsize, Some(pb::Winsize { rows: 24, cols: 80 }));
        assert_eq!(start.fence, r#"{"online":false}"#);
        let bad = exec_start(&crate::meta! {"argv" => serde_json::json!([]), "cwd" => 1});
        assert_eq!(bad.unwrap_err().errno, libc::EINVAL);
    }

    #[test]
    fn a_status_carries_the_targets_errno() {
        let mut status = tonic::Status::not_found("No such file or directory");
        status
            .metadata_mut()
            .insert("x-errno", "35".parse().unwrap());
        status.metadata_mut().insert_bin(
            "x-filename-bin",
            tonic::metadata::MetadataValue::from_bytes(b"/w/f"),
        );
        let error = status_error(&status);
        assert_eq!(error.errno, 35);
        assert_eq!(error.filename.as_deref(), Some("/w/f"));
        assert_eq!(
            status_error(&tonic::Status::unavailable("gone")).errno,
            libc::EPIPE
        );
    }
}

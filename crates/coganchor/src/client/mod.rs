//! The cog's client of an anchor: one HTTP/2 connection per edge ([`Edge`]) carrying gRPC
//! `coganchor.v1` for metadata, commands and tunnels, and S3 ([`s3::Objects`]) for file
//! content, behind the blocking [`RemoteClient`] the cog's threads call.
//!
//! Filesystem calls block (the traced process is stopped anyway); commands and tunnels are
//! asynchronous: what they bring arrives as [`Event`]s on a channel, so a command running for
//! minutes never stalls the supervisor.
//!
//! Nothing runs before [`RemoteClient::start`]: the tokio runtime and its threads are made
//! there, so a client may be made before the supervisor forks the agent and started after.

pub mod edge;
pub mod s3;

use std::ffi::OsString;
use std::io;
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::mpsc::{self, Receiver};
use std::sync::{Mutex, MutexGuard, OnceLock, RwLock};
use std::time::{Duration, Instant};

use bytes::Bytes;
use serde_json::Value;
use tokio::runtime::{Handle, Runtime};
use tokio::sync::watch;
use tokio_stream::wrappers::ReceiverStream;

pub use edge::{Carrier, Edge, status_error};

use crate::pb;
use crate::proto::{CASE_INSENSITIVE, Meta, Op, PROTOCOL_VERSION, RemoteError, Stream};
use crate::transport::{self, Target};

/// How long a call may take before the target is presumed dead.
pub const DEFAULT_TIMEOUT: Duration = Duration::from_secs(120);

/// How many messages a command's or tunnel's input holds before a sender waits.
const QUEUED: usize = 64;

/// How long a started anchor has to end once its connection is gone, before it is killed.
const ENDING: Duration = Duration::from_secs(5);

/// What arrives on a long-lived exchange.
#[derive(Debug)]
pub enum Event {
    /// A piece of one of the exchange's streams.
    Chunk(Stream, Vec<u8>),
    /// The end of one of its streams.
    End(Stream),
    /// The exchange closed: `{exit_code}` or `{signal}` for a command, `{}` for a tunnel; or
    /// the error that ended it, an `EPIPE` when the connection is lost.
    Done(Result<Meta, RemoteError>),
}

/// Makes the carrier, inside the runtime, once the client starts.
type Opener = Box<dyn FnOnce() -> io::Result<Box<dyn Carrier>> + Send>;

/// What a started client runs on.
struct Live {
    handle: Handle,
    edge: Edge,
    objects: s3::Objects,
}

/// A connection to an anchor.
pub struct RemoteClient {
    opener: Mutex<Option<Opener>>,
    runtime: Mutex<Option<Runtime>>,
    live: OnceLock<Live>,
    info: Mutex<Meta>,
    /// The anchor this client started, where it did.
    child: Mutex<Option<Child>>,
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
        RemoteClient {
            opener: Mutex::new(Some(open)),
            runtime: Mutex::new(None),
            live: OnceLock::new(),
            info: Mutex::new(Meta::new()),
            child: Mutex::new(None),
            timeout,
            closed: AtomicBool::new(false),
            closing: watch::channel(false).0,
            gate: RwLock::new(()),
            ids: AtomicU64::new(1),
        }
    }

    /// Starts the runtime, shakes hands with HTTP/2 over the carrier and asks the anchor who it
    /// is; returns that, as the `HELLO` reply was spelled. `token` is not presented: the
    /// carrier is trusted (a pipe) or already authenticated. Never call before a fork whose
    /// child must not inherit threads.
    pub fn start(&self, token: Option<&str>) -> Result<Meta, RemoteError> {
        let _ = token;
        let _held = self.gate.read().unwrap_or_else(|p| p.into_inner());
        if self.live.get().is_some() {
            return Ok(self.info());
        }
        if self.closed.load(Ordering::SeqCst) {
            return Err(closed());
        }
        // Taken once: a start that failed leaves nothing to start again.
        let open = locked(&self.opener).take().ok_or_else(|| {
            RemoteError::new(libc::ENOTCONN, "the connection to the target did not start")
        })?;
        let runtime = tokio::runtime::Builder::new_multi_thread()
            .worker_threads(2)
            .thread_name("edge")
            .enable_all()
            .build()
            .map_err(|error| RemoteError::from_io(&error, None))?;
        let handle = runtime.handle().clone();
        *locked(&self.runtime) = Some(runtime);
        match self.handshake(&handle, open) {
            Ok((edge, objects, info)) => {
                *locked(&self.info) = info.clone();
                let _ = self.live.set(Live {
                    handle,
                    edge,
                    objects,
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

    /// The edge over the carrier `open` makes, its buckets, and the `HELLO` metadata.
    fn handshake(
        &self,
        handle: &Handle,
        open: Opener,
    ) -> Result<(Edge, s3::Objects, Meta), RemoteError> {
        let timeout = self.timeout;
        let (edge, hello) = handle.block_on(async move {
            let carrier = open().map_err(|error| RemoteError::from_io(&error, None))?;
            let edge = tokio::time::timeout(timeout, Edge::connect(carrier))
                .await
                .map_err(|_| unanswered(timeout))?
                .map_err(|error| RemoteError::new(libc::EPROTO, error.to_string()))?;
            let request = pb::HelloRequest {
                version: PROTOCOL_VERSION as u32,
            };
            let hello = tokio::time::timeout(timeout, edge.node().hello(request))
                .await
                .map_err(|_| unanswered(timeout))?
                .map_err(|status| status_error(&status))?
                .into_inner();
            Ok::<_, RemoteError>((edge, hello))
        })?;
        if u64::from(hello.version) != PROTOCOL_VERSION {
            return Err(RemoteError::new(
                libc::EPROTO,
                format!(
                    "the target speaks protocol {}, this Humanize speaks {PROTOCOL_VERSION}",
                    hello.version
                ),
            ));
        }
        let roots: Vec<String> = hello
            .exports
            .iter()
            .map(|e| e.virtual_path.clone())
            .collect();
        let fold_case = CASE_INSENSITIVE.contains(&hello.platform.as_str());
        let objects = s3::Objects::new(edge.h2().clone(), &roots, fold_case)?;
        Ok((edge, objects, hello_meta(hello)))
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
        let fs = self.live()?.edge.fs();
        self.wait(fs_call(fs, op, request))
    }

    /// A whole file's content and its `{size, mode, mtime_ns}`.
    pub fn read_file(&self, path: &str) -> Result<(Vec<u8>, Meta), RemoteError> {
        let objects = &self.live()?.objects;
        self.wait(objects.get(path))
    }

    /// Writes a whole file, returning its `{kind, mode, size, mtime_ns}` as it now is.
    pub fn write_file(
        &self,
        path: &str,
        data: &[u8],
        mode: Option<u32>,
    ) -> Result<Meta, RemoteError> {
        let objects = &self.live()?.objects;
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
        let live = self.live()?;
        let (input, queued) = tokio::sync::mpsc::channel(QUEUED);
        input
            .try_send(pb::ExecInput {
                input: Some(pb::exec_input::Input::Start(start)),
            })
            .map_err(|_| closed())?;
        let (events, received) = mpsc::channel();
        let mut client = live.edge.exec();
        let mut events = Ending(Some(events));
        live.handle.spawn(async move {
            let outcome = match client.run(ReceiverStream::new(queued)).await {
                Ok(answer) => exec_events(answer.into_inner(), events.sender()).await,
                Err(status) => Err(status_error(&status)),
            };
            events.done(outcome);
        });
        Ok(self.exchange(Outlet::Exec(input), received))
    }

    /// Opens a TCP tunnel out of the anchor's machine.
    pub fn open_tunnel(&self, host: &str, port: u16) -> Result<Exchange, RemoteError> {
        let live = self.live()?;
        let (input, queued) = tokio::sync::mpsc::channel(QUEUED);
        input
            .try_send(pb::TunnelInput {
                input: Some(pb::tunnel_input::Input::Open(pb::Destination {
                    host: host.to_owned(),
                    port: u32::from(port),
                })),
            })
            .map_err(|_| closed())?;
        let (events, received) = mpsc::channel();
        let mut client = live.edge.tunnel();
        let mut events = Ending(Some(events));
        live.handle.spawn(async move {
            let outcome = match client.open(ReceiverStream::new(queued)).await {
                Ok(answer) => tunnel_events(answer.into_inner(), events.sender()).await,
                Err(status) => Err(status_error(&status)),
            };
            events.done(outcome);
        });
        Ok(self.exchange(Outlet::Tunnel(input), received))
    }

    fn exchange(&self, outlet: Outlet, events: Receiver<Event>) -> Exchange {
        Exchange {
            id: self.ids.fetch_add(1, Ordering::SeqCst),
            events,
            outlet,
        }
    }

    /// Closes the connection, then ends the anchor this client started: every open exchange
    /// receives `Event::Done(Err(..))`.
    pub fn close(&self) {
        self.closed.store(true, Ordering::SeqCst);
        self.closing.send_replace(true);
        drop(locked(&self.opener).take());
        {
            // Every call in flight has seen `closing` and let go of the gate.
            let _quiet = self.gate.write().unwrap_or_else(|p| p.into_inner());
            if let Some(runtime) = locked(&self.runtime).take() {
                // Its tasks are dropped with it, the connection's among them, which closes the
                // carrier: an anchor on a pipe sees its input end and goes.
                runtime.shutdown_timeout(Duration::from_secs(1));
            }
        }
        if let Some(child) = locked(&self.child).take() {
            end(child);
        }
    }
}

impl Drop for RemoteClient {
    fn drop(&mut self) {
        self.close();
    }
}

/// Ends a started anchor: a little time to go of itself, then terminate, then kill; reaped.
fn end(mut child: Child) {
    let started = Instant::now();
    let pid = nix::unistd::Pid::from_raw(child.id() as i32);
    let mut termed = false;
    loop {
        if matches!(child.try_wait(), Ok(Some(_))) {
            return;
        }
        if started.elapsed() >= ENDING {
            break;
        }
        if !termed && started.elapsed() >= Duration::from_millis(200) {
            let _ = nix::sys::signal::kill(pid, nix::sys::signal::Signal::SIGTERM);
            termed = true;
        }
        std::thread::sleep(Duration::from_millis(20));
    }
    let _ = child.kill();
    let _ = child.wait();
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

/// Where an exchange's input goes.
enum Outlet {
    Exec(tokio::sync::mpsc::Sender<pb::ExecInput>),
    Tunnel(tokio::sync::mpsc::Sender<pb::TunnelInput>),
}

/// A command or tunnel in progress.
pub struct Exchange {
    /// Its number on this client.
    pub id: u64,
    /// What arrives on it, ending with `Event::Done`.
    pub events: Receiver<Event>,
    outlet: Outlet,
}

impl Exchange {
    fn exec(&self, input: pb::exec_input::Input) -> Result<(), RemoteError> {
        match &self.outlet {
            Outlet::Exec(sender) => sender
                .blocking_send(pb::ExecInput { input: Some(input) })
                .map_err(|_| closed()),
            Outlet::Tunnel(_) => Err(RemoteError::new(libc::EINVAL, "a tunnel runs no command")),
        }
    }

    fn tunnel(&self, input: pb::tunnel_input::Input) -> Result<(), RemoteError> {
        match &self.outlet {
            Outlet::Tunnel(sender) => sender
                .blocking_send(pb::TunnelInput { input: Some(input) })
                .map_err(|_| closed()),
            Outlet::Exec(_) => Err(RemoteError::new(libc::EINVAL, "a command is no tunnel")),
        }
    }

    /// Sends bytes on `stream` (`Stdin` for a command, `Data` for a tunnel). Blocks while the
    /// connection is behind; never call from inside the edge's runtime.
    pub fn send(&self, stream: Stream, body: &[u8]) -> Result<(), RemoteError> {
        match stream {
            Stream::Stdin => self.exec(pb::exec_input::Input::Stdin(body.to_vec())),
            Stream::Data => self.tunnel(pb::tunnel_input::Input::Data(body.to_vec())),
            _ => Err(RemoteError::new(libc::EINVAL, "nothing is sent on output")),
        }
    }

    /// Ends `stream`.
    pub fn end(&self, stream: Stream) -> Result<(), RemoteError> {
        match stream {
            Stream::Stdin => self.exec(pb::exec_input::Input::StdinEof(true)),
            Stream::Data => self.tunnel(pb::tunnel_input::Input::Eof(true)),
            _ => Err(RemoteError::new(libc::EINVAL, "nothing is sent on output")),
        }
    }

    /// Sends the command's process group `signal`.
    pub fn signal(&self, signal: i32) -> Result<(), RemoteError> {
        self.exec(pb::exec_input::Input::Signal(signal))
    }

    /// Resizes the terminal the command runs under.
    pub fn resize(&self, rows: u16, cols: u16) -> Result<(), RemoteError> {
        self.exec(pb::exec_input::Input::Resize(pb::Winsize {
            rows: u32::from(rows),
            cols: u32::from(cols),
        }))
    }

    /// Stops (or resumes) passing the command's terminal output on.
    pub fn hold(&self, held: bool) -> Result<(), RemoteError> {
        self.exec(pb::exec_input::Input::Hold(held))
    }
}

/// Hands a command's output on as events; its outcome is how it exited.
async fn exec_events(
    mut output: tonic::Streaming<pb::ExecOutput>,
    events: &mpsc::Sender<Event>,
) -> Result<Meta, RemoteError> {
    let mut exited = None;
    while let Some(said) = output.message().await.map_err(|s| status_error(&s))? {
        match said.event {
            Some(pb::exec_output::Event::Output(out)) => {
                let stream = match out.stream {
                    2 => Stream::Stderr,
                    _ => Stream::Stdout,
                };
                let _ = events.send(Event::Chunk(stream, out.data));
            }
            Some(pb::exec_output::Event::Exited(how)) => {
                exited = Some(match how.status {
                    Some(pb::exited::Status::Signal(signal)) => crate::meta! {"signal" => signal},
                    Some(pb::exited::Status::ExitCode(code)) => crate::meta! {"exit_code" => code},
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

/// Hands a tunnel's bytes on as events; it ends with `{}` once the anchor finishes it.
async fn tunnel_events(
    mut output: tonic::Streaming<pb::TunnelOutput>,
    events: &mpsc::Sender<Event>,
) -> Result<Meta, RemoteError> {
    while let Some(said) = output.message().await.map_err(|s| status_error(&s))? {
        match said.event {
            Some(pb::tunnel_output::Event::Data(data)) => {
                let _ = events.send(Event::Chunk(Stream::Data, data));
            }
            Some(pb::tunnel_output::Event::Eof(_)) => {
                let _ = events.send(Event::End(Stream::Data));
            }
            None => {}
        }
    }
    Ok(Meta::new())
}

/// The `HELLO` reply's metadata, as the session wire spelled it.
fn hello_meta(hello: pb::HelloReply) -> Meta {
    let exports: Vec<Value> = hello
        .exports
        .into_iter()
        .map(|e| serde_json::json!({"virtual": e.virtual_path, "real": e.real_path}))
        .collect();
    let fence = hello.fence.unwrap_or_default();
    crate::meta! {
        "version" => hello.version,
        "hostname" => hello.hostname,
        "platform" => hello.platform,
        "python" => hello.build,
        "pid" => hello.pid,
        "exports" => exports,
        "fence" => serde_json::json!({"fs": fence.fs, "net": fence.net}),
        // `Exec` always takes `resize` and `hold`.
        "resize" => true,
        "hold" => true,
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

    fn path(&self) -> Result<pb::PathRequest, RemoteError> {
        Ok(pb::PathRequest {
            path: self.str("path")?,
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
            Ok(entry_meta(entry, false))
        }
        Op::Listdir => {
            let listing = fs.list_dir(f.path()?).await.map_err(failed)?.into_inner();
            let entries: Vec<Value> = listing
                .entries
                .into_iter()
                .map(|entry| Value::Object(entry_meta(entry, true)))
                .collect();
            Ok(crate::meta! {
                "entries" => entries,
                "mode" => listing.mode,
                "mtime_ns" => listing.mtime_ns,
            })
        }
        Op::Mkdir => {
            let request = pb::MkdirRequest {
                path: f.str("path")?,
                mode: f.maybe_int("mode")?.map(|mode| f.mode(mode)).transpose()?,
                parents: f.flag("parents"),
            };
            fs.mkdir(request).await.map(done).map_err(failed)
        }
        Op::Rmdir => fs.rmdir(f.path()?).await.map(done).map_err(failed),
        Op::Unlink => fs.unlink(f.path()?).await.map(done).map_err(failed),
        Op::Rename => {
            let request = pb::RenameRequest {
                src: f.str("src")?,
                dst: f.str("dst")?,
                replace: request.contains_key("replace").then(|| f.flag("replace")),
            };
            fs.rename(request).await.map(done).map_err(failed)
        }
        Op::Symlink => {
            let request = pb::SymlinkRequest {
                path: f.str("path")?,
                target: f.str("target")?,
            };
            fs.symlink(request).await.map(done).map_err(failed)
        }
        Op::Link => {
            let request = pb::LinkRequest {
                src: f.str("src")?,
                dst: f.str("dst")?,
            };
            fs.link(request).await.map(done).map_err(failed)
        }
        Op::Readlink => {
            let said = fs.readlink(f.path()?).await.map_err(failed)?.into_inner();
            Ok(crate::meta! {"target" => said.target})
        }
        Op::Chmod => {
            let request = pb::ChmodRequest {
                path: f.str("path")?,
                mode: f.mode(f.int("mode")?)? & 0o7777,
            };
            fs.chmod(request).await.map(done).map_err(failed)
        }
        Op::Truncate => {
            let request = pb::TruncateRequest {
                path: f.str("path")?,
                size: f.int("size")?,
            };
            fs.truncate(request).await.map(done).map_err(failed)
        }
        Op::Utime => {
            let request = pb::UtimeRequest {
                path: f.str("path")?,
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

/// An entry as the session wire described one: `{kind, mode, size, mtime_ns}`, with `name`
/// in a listing and `target` for a link.
fn entry_meta(entry: pb::Entry, named: bool) -> Meta {
    let mut said = crate::meta! {
        "kind" => entry.kind,
        "mode" => entry.mode,
        "size" => entry.size,
        "mtime_ns" => entry.mtime_ns,
    };
    if named {
        said.insert("name".into(), Value::from(entry.name));
    }
    if let Some(target) = entry.target {
        said.insert("target".into(), Value::from(target));
    }
    said
}

/// A command's `Start` from the `EXEC` metadata, checked as the anchor checked it.
fn exec_start(meta: &Meta) -> Result<pb::Start, RemoteError> {
    let invalid = |what: &str| RemoteError::new(libc::EINVAL, what.to_owned());
    let argv = match meta.get("argv") {
        Some(Value::Array(items)) => items
            .iter()
            .map(|item| item.as_str().map(str::to_owned))
            .collect::<Option<Vec<_>>>()
            .ok_or_else(|| invalid("argv must be a list of strings"))?,
        _ => return Err(invalid("argv must be a list of strings")),
    };
    let program = match meta.get("program") {
        None | Some(Value::Null) => None,
        Some(Value::String(said)) if said.is_empty() => None,
        Some(Value::String(said)) => Some(said.clone()),
        Some(_) => return Err(invalid("program must be a string")),
    };
    let cwd = meta
        .get("cwd")
        .and_then(Value::as_str)
        .ok_or_else(|| invalid("cwd must be a string"))?
        .to_owned();
    let env = match meta.get("env") {
        None | Some(Value::Null) => Vec::new(),
        Some(Value::Object(said)) => said
            .iter()
            .map(|(name, value)| {
                value
                    .as_str()
                    .map(|value| pb::EnvVar {
                        name: name.clone(),
                        value: value.to_owned(),
                    })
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
    let fence_json = match meta.get("fence") {
        None | Some(Value::Null) => None,
        Some(said) => Some(said.to_string()),
    };
    Ok(pb::Start {
        argv,
        program,
        cwd,
        env,
        tty,
        winsize,
        fence_json,
    })
}

/// Reaches an anchor serving `exports` on `target`: starts `coganchor anchor --stdio` there
/// (shipped first where it is not this machine) and makes a client over its pipes, not yet
/// started.
///
/// The seam the node control channel replaces: once the controller plans edges, the carrier
/// for a target comes from it, and `tcp://` targets with it.
pub fn reach(target: &Target, exports: &[String]) -> io::Result<RemoteClient> {
    if matches!(target.scheme.as_str(), "tcp" | "peer") {
        return Err(io::Error::new(
            io::ErrorKind::Unsupported,
            format!(
                "{} is reached through the coganchor controller, not by a cog alone",
                target.describe()
            ),
        ));
    }
    let line = transport::serve_line(target, exports)?;
    let (child, stdout, stdin) = spawn(&line)?;
    let client = RemoteClient::new(move || piped(stdout, stdin));
    *locked(&client.child) = Some(child);
    Ok(client)
}

/// Starts a child serving over its own stdin and stdout.
fn spawn(command: &[OsString]) -> io::Result<(Child, ChildStdout, ChildStdin)> {
    let (program, args) = command
        .split_first()
        .ok_or_else(|| io::Error::new(io::ErrorKind::InvalidInput, "nothing to run"))?;
    tracing::debug!(
        "starting the target: {}",
        command
            .iter()
            .map(|word| word.to_string_lossy())
            .collect::<Vec<_>>()
            .join(" ")
    );
    let mut child = Command::new(program)
        .args(args)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::inherit())
        .spawn()?;
    let stdin = child.stdin.take().expect("piped");
    let stdout = child.stdout.take().expect("piped");
    Ok((child, stdout, stdin))
}

/// A child's pipes as one carrier; inside the runtime, which registers them with its reactor.
fn piped(stdout: ChildStdout, stdin: ChildStdin) -> io::Result<impl Carrier> {
    let reading = tokio::process::ChildStdout::from_std(stdout)?;
    let writing = tokio::process::ChildStdin::from_std(stdin)?;
    Ok(tokio::io::join(reading, writing))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_tcp_target_waits_for_the_controller() {
        let target = Target::parse("tcp://127.0.0.1:1").unwrap();
        let refused = reach(&target, &[]).err().unwrap();
        assert_eq!(refused.kind(), io::ErrorKind::Unsupported);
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
        assert_eq!(start.program, None);
        assert_eq!(
            start
                .env
                .iter()
                .map(|v| v.name.as_str())
                .collect::<Vec<_>>(),
            ["B", "A"]
        );
        assert_eq!(start.winsize, Some(pb::Winsize { rows: 24, cols: 80 }));
        assert_eq!(start.fence_json.as_deref(), Some(r#"{"online":false}"#));
        let bad = exec_start(&crate::meta! {"argv" => serde_json::json!([]), "cwd" => 1});
        assert_eq!(bad.unwrap_err().errno, libc::EINVAL);
    }

    #[test]
    fn a_status_carries_the_targets_errno() {
        let mut status = tonic::Status::not_found("No such file or directory");
        status
            .metadata_mut()
            .insert("x-errno", "35".parse().unwrap());
        status
            .metadata_mut()
            .insert("x-filename", "/w/f".parse().unwrap());
        let error = status_error(&status);
        assert_eq!(error.errno, 35);
        assert_eq!(error.filename.as_deref(), Some("/w/f"));
        assert_eq!(
            status_error(&tonic::Status::unavailable("gone")).errno,
            libc::EPIPE
        );
    }
}

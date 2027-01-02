//! The anchor's gRPC services, `coganchor.v1` in `proto/node.proto`: `Node.Hello`, the `Fs`
//! metadata operations, `Exec.Run` and `Tunnel.Open`, over an [`ExportTable`].
//!
//! The work itself is what the frame server did: [`fsops::run`] for the metadata operations,
//! [`sessions::exec`] for commands and [`tunnel::connect`] for tunnels, each given the request
//! as the metadata it reads and run off the async threads. A command or tunnel streams its
//! frames through a bounded channel ([`Pipe`]), so a reader that stops reading holds the
//! command's output back; what the client sends is applied in order by a thread of the
//! call's own, since feeding a tunnel may block on its socket. The call going away (its
//! reply stream dropped) shuts the exchange down, killing what it started.
//!
//! A failure is a gRPC status carrying the errno in `x-errno` ([`status`]); [`remote_error`]
//! reads one back.

use std::collections::HashMap;
use std::ffi::OsStr;
use std::os::unix::ffi::OsStrExt;
use std::pin::Pin;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex, MutexGuard};
use std::task::{Context, Poll};

use serde_json::Value;
use tokio::io::{AsyncRead, AsyncWrite};
use tokio::sync::mpsc;
use tokio_stream::Stream as AsyncStream;
use tonic::metadata::{MetadataMap, MetadataValue};
use tonic::service::Routes;
use tonic::{Code, Request, Response, Status, Streaming};

use crate::anchor::{ExportTable, Outbox, Sink, fsops, sessions, tunnel};
use crate::fence::Able;
use crate::meta;
use crate::proto::json::{from_os, to_os};
use crate::proto::{Frame, Kind, Meta, Op, ProtocolError, RemoteError, Stream};

pub use crate::pb;

use pb::exec_server::{Exec, ExecServer};
use pb::fs_server::{Fs, FsServer};
use pb::node_server::{Node, NodeServer};
use pb::tunnel_server::{Tunnel, TunnelServer};

use crate::node::Capability;

/// The metadata entry carrying an error's errno, in decimal.
pub const ERRNO_KEY: &str = "x-errno";
/// The binary metadata entry carrying the path an error concerns.
pub const FILENAME_KEY: &str = "x-filename-bin";

/// The node protocol this build speaks, which `Node.Hello` checks.
pub const PROTOCOL: &str = crate::node::control::PROTOCOL;

/// How many frames of one exchange wait for the client to take them before its producer
/// waits in turn.
const DEPTH: usize = 16;

/// The four services of an anchor over `exports`, for an HTTP/2 server to route
/// `application/grpc` to; `able` is what this machine can fence, as the hello reports it.
pub fn services(exports: Arc<ExportTable>, able: Able) -> Routes {
    let anchor = Anchor {
        exports: Some(exports),
        able,
        capability: Capability::Work,
    };
    Routes::new(NodeServer::new(anchor.clone()))
        .add_service(FsServer::new(anchor.clone()))
        .add_service(ExecServer::new(anchor.clone()))
        .add_service(TunnelServer::new(anchor))
}

/// What an anchor serves in a scope without exports: `Node` alone, which names none.
pub fn bare_services(able: Able) -> Routes {
    Routes::new(NodeServer::new(Anchor {
        exports: None,
        able,
        capability: Capability::Work,
    }))
}

/// What a cog serves on an edge whose server side it is: `Node` alone,
/// beside S3 on its state directories, which `exports` names where it has any.
pub fn cog_services(exports: Option<Arc<ExportTable>>, able: Able) -> Routes {
    Routes::new(NodeServer::new(Anchor {
        exports,
        able,
        capability: Capability::Harness,
    }))
}

/// Serves `routes` as HTTP/2 without TLS (h2c) on one connection until it closes.
pub async fn serve_connection<IO>(io: IO, routes: Routes) -> Result<(), hyper::Error>
where
    IO: AsyncRead + AsyncWrite + Unpin + Send + 'static,
{
    let service = hyper_util::service::TowerToHyperService::new(routes.prepare());
    hyper::server::conn::http2::Builder::new(hyper_util::rt::TokioExecutor::new())
        .serve_connection(hyper_util::rt::TokioIo::new(io), service)
        .await
}

/// `error` as a gRPC status: its message the error's text, its errno in
/// `x-errno`, and the path it concerns, if any, in `x-filename-bin`.
pub fn status(error: &RemoteError) -> Status {
    let code = match error.errno {
        libc::ENOENT => Code::NotFound,
        libc::EEXIST => Code::AlreadyExists,
        libc::EACCES | libc::EPERM => Code::PermissionDenied,
        libc::EINVAL => Code::InvalidArgument,
        libc::ENOSYS => Code::Unimplemented,
        _ => Code::FailedPrecondition,
    };
    let mut metadata = MetadataMap::new();
    metadata.insert(ERRNO_KEY, MetadataValue::from(error.errno));
    if let Some(filename) = &error.filename {
        metadata.insert_bin(
            FILENAME_KEY,
            MetadataValue::from_bytes(to_os(filename).as_bytes()),
        );
    }
    Status::with_metadata(code, error.strerror.clone(), metadata)
}

/// The error a status carries: the errno in `x-errno`, or `EIO` for a status that names
/// none (the connection failing, say).
pub fn remote_error(status: &Status) -> RemoteError {
    let metadata = status.metadata();
    let errno = metadata
        .get(ERRNO_KEY)
        .and_then(|value| value.to_str().ok())
        .and_then(|value| value.parse().ok());
    let mut error = match errno {
        Some(errno) => RemoteError::new(errno, status.message()),
        None => RemoteError::new(libc::EIO, format!("{}", status)),
    };
    if let Some(filename) = metadata
        .get_bin(FILENAME_KEY)
        .and_then(|value| value.to_bytes().ok())
    {
        error.filename = Some(from_os(OsStr::from_bytes(&filename)));
    }
    error
}

/// A path's bytes as the operations' metadata spells them.
fn spelled(bytes: &[u8]) -> Value {
    Value::from(from_os(OsStr::from_bytes(bytes)))
}

/// A path the operations' metadata spells, as bytes.
fn bytes_of(value: &Value) -> Vec<u8> {
    value
        .as_str()
        .map(|said| to_os(said).as_bytes().to_vec())
        .unwrap_or_default()
}

fn malformed(method: &str, why: impl std::fmt::Display) -> Status {
    status(&RemoteError::new(
        libc::EINVAL,
        format!("malformed {method} request: {why}"),
    ))
}

/// Whether a client speaking `theirs` may be served by this node: the
/// same major version, a minor version no greater than ours.
pub fn admits(theirs: &str) -> bool {
    let parsed = |text: &str| semver::Version::parse(text).ok();
    match (parsed(theirs), parsed(PROTOCOL)) {
        (Some(theirs), Some(ours)) => theirs.major == ours.major && theirs.minor <= ours.minor,
        _ => false,
    }
}

/// What serves every call: the export table, what this machine can fence, and the
/// capability the node has.
#[derive(Clone)]
struct Anchor {
    exports: Option<Arc<ExportTable>>,
    able: Able,
    capability: Capability,
}

impl Anchor {
    fn exports(&self) -> Result<Arc<ExportTable>, Status> {
        self.exports.clone().ok_or_else(|| {
            status(&RemoteError::new(
                libc::EACCES,
                "path is outside every export",
            ))
        })
    }

    /// One metadata operation, carried out off the async threads.
    async fn short(&self, op: Op, request: Meta) -> Result<Meta, Status> {
        let exports = self.exports()?;
        tokio::task::spawn_blocking(move || fsops::run(op, &request, &exports))
            .await
            .map_err(|error| status(&RemoteError::new(libc::EIO, error.to_string())))?
            .map_err(|error| status(&error))
    }

    async fn done(&self, op: Op, request: Meta) -> Result<Response<pb::Empty>, Status> {
        self.short(op, request).await?;
        Ok(Response::new(pb::Empty {}))
    }
}

/// The exports of `table` as `Node.Hello` lists them: longest virtual path first, each with
/// its bucket.
pub fn hello_exports(table: &ExportTable) -> Vec<pb::Export> {
    table
        .exports()
        .iter()
        .map(|export| pb::Export {
            r#virtual: to_os(&export.virtual_path).as_bytes().to_vec(),
            real: export.real.as_os_str().as_bytes().to_vec(),
            bucket: export.bucket_name(),
        })
        .collect()
}

fn stat_reply(said: &Meta) -> pb::StatReply {
    let number = |key: &str| said.get(key).and_then(Value::as_i64).unwrap_or(0);
    let kind = match said.get("kind").and_then(Value::as_str) {
        Some("file") => pb::Kind::File,
        Some("dir") => pb::Kind::Dir,
        Some("link") => pb::Kind::Link,
        _ => pb::Kind::Other,
    };
    pb::StatReply {
        kind: kind as i32,
        mode: number("mode") as u32,
        size: said.get("size").and_then(Value::as_u64).unwrap_or(0),
        mtime_ns: number("mtime_ns"),
        target: said.get("target").map(bytes_of).unwrap_or_default(),
    }
}

#[tonic::async_trait]
impl Node for Anchor {
    async fn hello(
        &self,
        request: Request<pb::HelloRequest>,
    ) -> Result<Response<pb::HelloReply>, Status> {
        let theirs = request.into_inner().protocol;
        if !admits(&theirs) {
            return Err(Status::failed_precondition(format!(
                "the target speaks protocol {PROTOCOL}, this Humanize speaks {theirs}"
            )));
        }
        Ok(Response::new(pb::HelloReply {
            version: concat!("coganchor ", env!("CARGO_PKG_VERSION")).to_owned(),
            protocol: PROTOCOL.to_owned(),
            hostname: nix::unistd::gethostname()
                .map(|h| h.to_string_lossy().into_owned())
                .unwrap_or_default(),
            platform: crate::proto::this_platform().to_owned(),
            pid: i64::from(std::process::id()),
            capability: self.capability.name().to_owned(),
            exports: self
                .exports
                .as_deref()
                .map(hello_exports)
                .unwrap_or_default(),
            fence: Some(pb::FenceAbility {
                fs: self.able.fs,
                net: self.able.net,
            }),
            exe: crate::transport::ship::my_path()
                .map(|exe| exe.to_string_lossy().into_owned())
                .unwrap_or_default(),
        }))
    }
}

#[tonic::async_trait]
impl Fs for Anchor {
    async fn stat(
        &self,
        request: Request<pb::PathRequest>,
    ) -> Result<Response<pb::StatReply>, Status> {
        let path = spelled(&request.into_inner().path);
        let said = self.short(Op::Stat, meta! {"path" => path}).await?;
        Ok(Response::new(stat_reply(&said)))
    }

    async fn list_dir(
        &self,
        request: Request<pb::PathRequest>,
    ) -> Result<Response<pb::ListDirReply>, Status> {
        let path = spelled(&request.into_inner().path);
        let said = self.short(Op::Listdir, meta! {"path" => path}).await?;
        let entries = said
            .get("entries")
            .and_then(Value::as_array)
            .map(|entries| {
                entries
                    .iter()
                    .filter_map(Value::as_object)
                    .map(|entry| pb::Entry {
                        name: entry.get("name").map(bytes_of).unwrap_or_default(),
                        stat: Some(stat_reply(entry)),
                    })
                    .collect()
            })
            .unwrap_or_default();
        Ok(Response::new(pb::ListDirReply {
            entries,
            mode: said.get("mode").and_then(Value::as_u64).unwrap_or(0) as u32,
            mtime_ns: said.get("mtime_ns").and_then(Value::as_i64).unwrap_or(0),
        }))
    }

    async fn mkdir(
        &self,
        request: Request<pb::MkdirRequest>,
    ) -> Result<Response<pb::Empty>, Status> {
        let said = request.into_inner();
        let mut request = meta! {"path" => spelled(&said.path), "parents" => said.parents};
        if let Some(mode) = said.mode {
            request.insert("mode".into(), Value::from(mode));
        }
        self.done(Op::Mkdir, request).await
    }

    async fn rmdir(
        &self,
        request: Request<pb::PathRequest>,
    ) -> Result<Response<pb::Empty>, Status> {
        let path = spelled(&request.into_inner().path);
        self.done(Op::Rmdir, meta! {"path" => path}).await
    }

    async fn unlink(
        &self,
        request: Request<pb::PathRequest>,
    ) -> Result<Response<pb::Empty>, Status> {
        let path = spelled(&request.into_inner().path);
        self.done(Op::Unlink, meta! {"path" => path}).await
    }

    async fn rename(
        &self,
        request: Request<pb::RenameRequest>,
    ) -> Result<Response<pb::Empty>, Status> {
        let said = request.into_inner();
        let mut request = meta! {"src" => spelled(&said.src), "dst" => spelled(&said.dst)};
        if let Some(replace) = said.replace {
            request.insert("replace".into(), Value::from(replace));
        }
        self.done(Op::Rename, request).await
    }

    async fn symlink(
        &self,
        request: Request<pb::SymlinkRequest>,
    ) -> Result<Response<pb::Empty>, Status> {
        let said = request.into_inner();
        let request = meta! {"target" => spelled(&said.target), "path" => spelled(&said.path)};
        self.done(Op::Symlink, request).await
    }

    async fn link(&self, request: Request<pb::LinkRequest>) -> Result<Response<pb::Empty>, Status> {
        let said = request.into_inner();
        let request = meta! {"src" => spelled(&said.src), "dst" => spelled(&said.dst)};
        self.done(Op::Link, request).await
    }

    async fn readlink(
        &self,
        request: Request<pb::PathRequest>,
    ) -> Result<Response<pb::ReadlinkReply>, Status> {
        let path = spelled(&request.into_inner().path);
        let said = self.short(Op::Readlink, meta! {"path" => path}).await?;
        Ok(Response::new(pb::ReadlinkReply {
            target: said.get("target").map(bytes_of).unwrap_or_default(),
        }))
    }

    async fn chmod(
        &self,
        request: Request<pb::ChmodRequest>,
    ) -> Result<Response<pb::Empty>, Status> {
        let said = request.into_inner();
        let request = meta! {"path" => spelled(&said.path), "mode" => said.mode & 0o7777};
        self.done(Op::Chmod, request).await
    }

    async fn truncate(
        &self,
        request: Request<pb::TruncateRequest>,
    ) -> Result<Response<pb::Empty>, Status> {
        let said = request.into_inner();
        let size =
            i64::try_from(said.size).map_err(|_| malformed("truncate", "size out of range"))?;
        let request = meta! {"path" => spelled(&said.path), "size" => size};
        self.done(Op::Truncate, request).await
    }

    async fn utime(
        &self,
        request: Request<pb::UtimeRequest>,
    ) -> Result<Response<pb::Empty>, Status> {
        let said = request.into_inner();
        let request = meta! {
            "path" => spelled(&said.path),
            "atime_ns" => said.atime_ns.map_or(Value::Null, Value::from),
            "mtime_ns" => said.mtime_ns.map_or(Value::Null, Value::from),
        };
        self.done(Op::Utime, request).await
    }
}

/// The metadata of a command an `ExecStart` stands for, as [`sessions::exec`] reads it.
fn start_meta(start: pb::ExecStart) -> Result<Meta, Status> {
    if start.argv.is_empty() {
        return Err(malformed("exec", "argv must not be empty"));
    }
    let fence = if start.fence.is_empty() {
        Value::Null
    } else {
        serde_json::from_str(&start.fence)
            .map_err(|error| malformed("exec", format!("fence must be a JSON object: {error}")))?
    };
    let env: serde_json::Map<String, Value> = start
        .env
        .into_iter()
        .map(|(name, value)| (name, spelled(&value)))
        .collect();
    let winsize = match start.winsize {
        Some(size) => Value::from(vec![size.rows, size.cols]),
        None => Value::Null,
    };
    let program = if start.program.is_empty() {
        Value::Null
    } else {
        spelled(&start.program)
    };
    let mut said = meta! {
        "argv" => start.argv.iter().map(|item| spelled(item)).collect::<Vec<_>>(),
        "program" => program,
        "cwd" => spelled(&start.cwd),
        "env" => env,
        "tty" => start.tty,
        "winsize" => winsize,
        "fence" => fence,
    };
    if !start.sandbox.is_empty() {
        said.insert("sandbox".into(), Value::from(start.sandbox));
    }
    Ok(said)
}

/// What the client asks of a running exchange, in the order it asked.
enum Control {
    Feed(Stream, Vec<u8>),
    End(Stream),
    Signal(i32),
    Resize(u16, u16),
    Hold(bool),
    Unread(Stream),
}

/// One exchange's sink, shared by the thread feeding it, the guard that shuts it down and
/// [`close_all`].
///
/// The feeding thread takes the sink out of its slot while it feeds it, since feeding may
/// block (a tunnel whose remote side does not read), and the slot must stay free meanwhile
/// for whoever shuts the exchange down: finding it empty, they leave `shut` for the feeding
/// thread to act on once it has the sink back.
struct Slot {
    sink: Mutex<Option<Box<dyn Sink>>>,
    /// Set as it is shut down ([`Sink::leaving`]).
    leaving: Option<Arc<AtomicBool>>,
    shut: AtomicBool,
}

impl Slot {
    /// Shuts the exchange down now, or has the thread feeding it do so once it is done.
    fn shut_down(&self) {
        self.shut.store(true, Ordering::SeqCst);
        if let Some(leaving) = &self.leaving {
            leaving.store(true, Ordering::SeqCst);
        }
        let taken = locked(&self.sink).take();
        if let Some(mut sink) = taken {
            sink.shutdown();
        }
    }

    /// Applies one order to the sink, unless it has been shut down; `false` once it has.
    fn apply(&self, order: Control) -> Result<bool, RemoteError> {
        let Some(mut sink) = locked(&self.sink).take() else {
            return Ok(false);
        };
        let applied = match order {
            Control::Feed(stream, data) => sink.feed(stream, &data),
            Control::End(stream) => sink.end(stream),
            Control::Signal(signal) => {
                sink.signal(signal);
                Ok(())
            }
            Control::Resize(rows, cols) => {
                sink.resize(rows, cols);
                Ok(())
            }
            Control::Hold(held) => {
                sink.hold(held);
                Ok(())
            }
            Control::Unread(stream) => {
                sink.unread(stream);
                Ok(())
            }
        };
        if applied.is_err() || self.shut.load(Ordering::SeqCst) {
            sink.shutdown();
            return applied.map(|()| false);
        }
        *locked(&self.sink) = Some(sink);
        // Shut down while it was being fed, after `shut_down` found the slot empty.
        if self.shut.load(Ordering::SeqCst) {
            self.shut_down();
            return Ok(false);
        }
        Ok(true)
    }
}

/// Every exchange being served in this process, so that an interrupted anchor can stop what
/// each started on its way out.
static LIVE: Mutex<Option<HashMap<u64, Arc<Slot>>>> = Mutex::new(None);
static EXCHANGES: AtomicU64 = AtomicU64::new(1);

fn locked<T: ?Sized>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

/// Shuts down every exchange this process serves, killing the commands they started.
pub fn close_all() {
    let live: Vec<Arc<Slot>> = locked(&LIVE)
        .as_ref()
        .map(|live| live.values().cloned().collect())
        .unwrap_or_default();
    for slot in live {
        slot.shut_down();
    }
}

/// Where an exchange's sink sends its frames: the reply stream, through a bounded channel the
/// sink's threads wait on while it is full.
struct Pipe(mpsc::Sender<Frame>);

impl Outbox for Pipe {
    fn send(&self, frame: Frame) -> Result<(), ProtocolError> {
        self.0
            .blocking_send(frame)
            .map_err(|_| ProtocolError("the call has gone".into()))
    }
}

/// Shuts its exchange down once the reply stream is dropped, however the call ended.
struct Guard {
    key: u64,
    slot: Arc<Slot>,
}

impl Drop for Guard {
    fn drop(&mut self) {
        if let Some(live) = locked(&LIVE).as_mut() {
            live.remove(&self.key);
        }
        self.slot.shut_down();
    }
}

/// Starts an exchange: `open` (blocking) makes its sink with a [`Pipe`] to send through; the
/// client's further requests, read from `inbound` and turned into [`Control`]s by `control`,
/// are applied in order by a thread of the exchange's own. A request the sink fails ends the
/// call with that failure.
async fn exchange<Q, F>(
    mut inbound: Streaming<Q>,
    open: impl FnOnce(u64, Arc<dyn Outbox>) -> Result<Box<dyn Sink>, RemoteError> + Send + 'static,
    control: F,
) -> Result<(Guard, mpsc::Receiver<Frame>), Status>
where
    Q: Send + 'static,
    F: Fn(Option<Q>) -> Vec<Control> + Send + 'static,
{
    let key = EXCHANGES.fetch_add(1, Ordering::Relaxed);
    let (frames, replies) = mpsc::channel(DEPTH);
    let failures = Pipe(frames.clone());
    let outbox: Arc<dyn Outbox> = Arc::new(Pipe(frames));
    let sink = tokio::task::spawn_blocking(move || open(key, outbox))
        .await
        .map_err(|error| status(&RemoteError::new(libc::EIO, error.to_string())))?
        .map_err(|error| status(&error))?;
    let slot = Arc::new(Slot {
        leaving: sink.leaving(),
        sink: Mutex::new(Some(sink)),
        shut: AtomicBool::new(false),
    });
    locked(&LIVE)
        .get_or_insert_with(HashMap::new)
        .insert(key, slot.clone());
    let guard = Guard {
        key,
        slot: slot.clone(),
    };

    let (orders, mut orders_in) = mpsc::channel::<Control>(DEPTH);
    std::thread::Builder::new()
        .name(format!("exchange-{key}"))
        .spawn(move || {
            while let Some(order) = orders_in.blocking_recv() {
                match slot.apply(order) {
                    Ok(true) => {}
                    Ok(false) => break,
                    Err(error) => {
                        slot.shut_down();
                        let _ = failures.send(Frame::error(0, &error));
                        break;
                    }
                }
            }
        })
        .map_err(|error| status(&RemoteError::from_io(&error, None)))?;
    tokio::spawn(async move {
        // Ends with the client's requests, or with the call; the guard shuts the exchange
        // down when the call goes, not when the client is done asking.
        loop {
            let (said, last) = match inbound.message().await {
                Ok(Some(request)) => (Some(request), false),
                // The client's end of its stream: a tunnel's writing half is shut.
                Ok(None) => (None, true),
                Err(_) => break,
            };
            for order in control(said) {
                if orders.send(order).await.is_err() {
                    return;
                }
            }
            if last {
                break;
            }
        }
    });
    Ok((guard, replies))
}

/// An exchange's frames as the replies of its call: `CHUNK`s, and a command's `FENCED` and
/// `TAKEN`s, through `chunk`, the closing `RSP` through `close` (given `None` where the exchange went without
/// one; answering `None` ends the stream without a last reply), the closing `ERR` as the call's
/// status.
pub struct Replies<T> {
    frames: mpsc::Receiver<Frame>,
    chunk: fn(Frame) -> T,
    close: fn(Option<Meta>) -> Option<Result<T, Status>>,
    finished: bool,
    _guard: Guard,
}

impl<T> AsyncStream for Replies<T> {
    type Item = Result<T, Status>;

    fn poll_next(self: Pin<&mut Self>, context: &mut Context<'_>) -> Poll<Option<Self::Item>> {
        let this = self.get_mut();
        if this.finished {
            return Poll::Ready(None);
        }
        loop {
            let frame = match this.frames.poll_recv(context) {
                Poll::Pending => return Poll::Pending,
                Poll::Ready(None) => {
                    this.finished = true;
                    return Poll::Ready((this.close)(None));
                }
                Poll::Ready(Some(frame)) => frame,
            };
            match frame.kind {
                Kind::Chunk | Kind::Fenced | Kind::Taken => {
                    return Poll::Ready(Some(Ok((this.chunk)(frame))));
                }
                Kind::Rsp => {
                    this.finished = true;
                    return Poll::Ready((this.close)(Some(frame.meta)));
                }
                Kind::Err => {
                    this.finished = true;
                    let error = RemoteError::from_meta(&frame.meta);
                    return Poll::Ready(Some(Err(status(&error))));
                }
                Kind::Req | Kind::End => continue,
            }
        }
    }
}

impl<T> Unpin for Replies<T> {}

/// A piece of a command's output, what its fence was put up with, or how much of its standard
/// input its pipe took.
fn exec_output(frame: Frame) -> pb::ExecOut {
    let msg = match frame.kind {
        Kind::Fenced => pb::exec_out::Msg::Fenced(pb::ExecFenced {
            backend: frame.backend().to_owned(),
        }),
        Kind::Taken => pb::exec_out::Msg::Taken(pb::ExecTaken {
            count: frame.count(),
        }),
        _ => pb::exec_out::Msg::Output(pb::ExecOutput {
            stream: frame.stream() as u32,
            data: frame.body,
        }),
    };
    pb::ExecOut { msg: Some(msg) }
}

/// The one `exited` a command's call closes with; one that cannot say how the command ended
/// closes with `EIO` instead.
fn exec_exited(said: Option<Meta>) -> Option<Result<pb::ExecOut, Status>> {
    let said = said.unwrap_or_default();
    let number = |key: &str| said.get(key).and_then(Value::as_i64).map(|n| n as i32);
    let status = match (number("exit_code"), number("signal")) {
        (Some(code), _) => pb::exec_exited::How::ExitCode(code),
        (None, Some(signal)) => pb::exec_exited::How::Signal(signal),
        (None, None) => {
            return Some(Err(status(&RemoteError::new(
                libc::EIO,
                "the command ended without an exit status",
            ))));
        }
    };
    Some(Ok(pb::ExecOut {
        msg: Some(pb::exec_out::Msg::Exited(pb::ExecExited {
            how: Some(status),
        })),
    }))
}

fn exec_control(request: Option<pb::ExecIn>) -> Vec<Control> {
    use pb::exec_in::Msg;
    match request.and_then(|request| request.msg) {
        // A later `start` is not one this call takes; it is dropped here, the command
        // running on.
        None | Some(Msg::Start(_)) => Vec::new(),
        Some(Msg::Stdin(stdin)) => {
            let mut orders = Vec::new();
            if !stdin.data.is_empty() {
                orders.push(Control::Feed(Stream::Stdin, stdin.data));
            }
            if stdin.eof {
                orders.push(Control::End(Stream::Stdin));
            }
            orders
        }
        Some(Msg::Signal(signal)) => vec![Control::Signal(signal.sig)],
        // A window too wide for a terminal is no window: left as it is, the command running on.
        Some(Msg::Resize(size)) => match (u16::try_from(size.rows), u16::try_from(size.cols)) {
            (Ok(rows), Ok(cols)) => vec![Control::Resize(rows, cols)],
            _ => Vec::new(),
        },
        Some(Msg::Hold(hold)) => vec![Control::Hold(hold.held)],
        // Another stream than an output is nothing that is read.
        Some(Msg::Unread(unread)) => match unread.stream {
            1 => vec![Control::Unread(Stream::Stdout)],
            2 => vec![Control::Unread(Stream::Stderr)],
            _ => Vec::new(),
        },
    }
}

#[tonic::async_trait]
impl Exec for Anchor {
    type RunStream = Replies<pb::ExecOut>;

    async fn run(
        &self,
        request: Request<Streaming<pb::ExecIn>>,
    ) -> Result<Response<Self::RunStream>, Status> {
        let exports = self.exports()?;
        let mut inbound = request.into_inner();
        let start = match inbound.message().await?.and_then(|first| first.msg) {
            Some(pb::exec_in::Msg::Start(start)) => start,
            _ => return Err(malformed("exec", "the first message must be start")),
        };
        // The callback socket a native turn's relay allocated, given only here, by the cog.
        let callback = (!start.callback_socket.is_empty())
            .then(|| from_os(OsStr::from_bytes(&start.callback_socket)));
        let request = start_meta(start)?;
        let (guard, frames) = exchange(
            inbound,
            move |id, outbox| sessions::exec(id, &request, callback, exports, outbox),
            exec_control,
        )
        .await?;
        Ok(Response::new(Replies {
            frames,
            chunk: exec_output,
            close: exec_exited,
            finished: false,
            _guard: guard,
        }))
    }
}

fn tunnel_data(frame: Frame) -> pb::TunnelOut {
    pb::TunnelOut { data: frame.body }
}

fn tunnel_closed(_: Option<Meta>) -> Option<Result<pb::TunnelOut, Status>> {
    None
}

fn tunnel_control(request: Option<pb::TunnelIn>) -> Vec<Control> {
    use pb::tunnel_in::Msg;
    match request {
        None => vec![Control::End(Stream::Data)],
        Some(request) => match request.msg {
            Some(Msg::Data(data)) if !data.is_empty() => vec![Control::Feed(Stream::Data, data)],
            _ => Vec::new(),
        },
    }
}

#[tonic::async_trait]
impl Tunnel for Anchor {
    type OpenStream = Replies<pb::TunnelOut>;

    async fn open(
        &self,
        request: Request<Streaming<pb::TunnelIn>>,
    ) -> Result<Response<Self::OpenStream>, Status> {
        self.exports()?;
        let mut inbound = request.into_inner();
        let open = match inbound.message().await?.and_then(|first| first.msg) {
            Some(pb::tunnel_in::Msg::Open(open)) => open,
            _ => return Err(malformed("tunnel", "the first message must be open")),
        };
        let request = meta! {"host" => open.host, "port" => open.port};
        let (guard, frames) = exchange(
            inbound,
            move |id, outbox| tunnel::connect(id, &request, outbox),
            tunnel_control,
        )
        .await?;
        Ok(Response::new(Replies {
            frames,
            chunk: tunnel_data,
            close: tunnel_closed,
            finished: false,
            _guard: guard,
        }))
    }
}

#[cfg(test)]
mod tests {
    use std::time::{Duration, Instant};

    use super::*;

    struct Nowhere;

    impl Outbox for Nowhere {
        fn send(&self, _: Frame) -> Result<(), ProtocolError> {
            Ok(())
        }
    }

    /// A call that has gone ends its tunnel though the far side takes nothing more of what it is
    /// being sent.
    #[test]
    fn a_tunnel_nobody_reads_is_shut_down_while_it_is_fed() {
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let asked = meta! {"host" => "127.0.0.1", "port" => port};
        let sink = tunnel::connect(1, &asked, Arc::new(Nowhere)).unwrap();
        let slot = Arc::new(Slot {
            leaving: sink.leaving(),
            sink: Mutex::new(Some(sink)),
            shut: AtomicBool::new(false),
        });
        let (mut unread, _) = listener.accept().unwrap();
        // Until it is open, what it is fed waits in memory.
        let first = Control::Feed(Stream::Data, vec![0]);
        assert!(slot.apply(first).unwrap());
        std::io::Read::read_exact(&mut unread, &mut [0]).unwrap();
        std::thread::sleep(Duration::from_millis(300));
        let feeding = {
            let slot = Arc::clone(&slot);
            let piece = || Control::Feed(Stream::Data, vec![0; 1 << 20]);
            std::thread::spawn(move || (0..64).all(|_| slot.apply(piece()).unwrap()))
        };
        let waits = |long, done: &dyn Fn() -> bool| {
            let until = Instant::now() + long;
            while !done() && Instant::now() < until {
                std::thread::sleep(Duration::from_millis(10));
            }
            done()
        };
        // Fed for longer than a write waits at a time.
        let fed = || locked(&slot.sink).is_none();
        assert!(waits(Duration::from_secs(20), &fed));
        std::thread::sleep(Duration::from_secs(1));
        assert!(!feeding.is_finished());
        slot.shut_down();
        assert!(waits(Duration::from_secs(20), &|| feeding.is_finished()));
    }
}

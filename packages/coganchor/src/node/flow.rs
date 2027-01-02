//! Unified `coganchor node --cap work,harness[,flow]` runtime and `--cap flow` worker supervision.
//!
//! Under `--cap flow`, each `flow.start` launches a fenced flow worker process in its own process
//! group with a mode `0700` per-flow directory under `<machine>/tmp/<flow-dir>` holding Unix-domain
//! socket `s` (mode `0600`) and an ephemeral 128-bit lowercase hex token exported via
//! `HMZ_FLOW_CALLBACK=<token>:<socket>`.
//!
//! Control callbacks sent over `HMZ_FLOW_CALLBACK` are strictly bounded to
//! [`FLOW_CALLBACK_MAX_BYTES`] (`65536` bytes per JSON line). Any line exceeding `65536` bytes is
//! rejected with error code `413` at the node boundary without forwarding a single byte onto the
//! control channel.
//!
//! Data-plane operations (`env.exec`, `env.read`, `env.write`, and bulk transfers) are authorized
//! via `flow.grant_scope`, which binds a controller-brokered `NodeFlow <-> NodeWork` TLS 1.3 PSK
//! gRPC (`coganchor.v1`) + S3 data edge.

use std::collections::HashMap;
use std::ffi::OsString;
use std::os::fd::AsRawFd as _;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use rand::RngExt;
use serde_json::{Map, Value, json};
use tokio::io::{AsyncRead, AsyncReadExt as _};
use tokio::net::UnixListener;
use tokio::net::unix::pipe::Receiver;
use tokio::process::{Child, Command};
use tokio::sync::watch;

use crate::anchor::{ExportTable, server as anchor_server};
use crate::cli::{NodeArgs, parse_capabilities};
use crate::cog::callbacks::{Dir, SOCKET};
use crate::exit;
use crate::fence::seat::{self, UNHIDDEN};
use crate::fence::wrap::Scratch;
use crate::node::control::{Context, Handed, Many, Notify, Ops, Refusal, Start, refuse};
use crate::node::daemon::{Daemon, Hosted, idle_of, socket_of};
use crate::node::edges::{BoxFuture, Delivered, Role, Wiring};
use crate::node::ops::AnchorOps;
use crate::node::queue::Queue;
use crate::node::wiring;
use crate::node::{flow_callback, flow_fence, flow_report};
use crate::processes::Tree;
use crate::transport::road;

/// Strict maximum payload size in bytes for `flow.callback` control messages.
pub const FLOW_CALLBACK_MAX_BYTES: usize = 65536;

/// The variable a worker finds its callback socket by.
const CALLBACK: &str = "HMZ_FLOW_CALLBACK";

/// How long a flow's callback socket waits after a connection it could not accept.
const ACCEPTING: Duration = Duration::from_millis(100);

/// How long the processes of a stopped flow are waited for once they were killed.
const LEAVING: Duration = Duration::from_secs(5);

/// How long whatever still holds a worker's output open is waited for to write more once the
/// worker has ended.
const LINGERING: Duration = Duration::from_millis(300);

/// How long what it writes is read at most, the time until the channel has room for it included:
/// well within what a controller gives a flow to stop.
const DRAINING: Duration = Duration::from_secs(3);

/// How long the end of a flow waits for its directories to be taken away.
const TAKING_AWAY: Duration = Duration::from_millis(300);

/// A granted `NodeFlow <-> NodeWork` data-edge scope bound to a running flow worker.
#[derive(Clone, Debug)]
pub struct ScopeGrant {
    pub grant: String,
    pub edge: String,
    pub scope: String,
    pub authority: String,
    pub exports: Value,
}

struct RunningFlow {
    /// What is killed as it is stopped.
    tree: Tree,
    /// Held for as long as the worker runs: a sweep of what killed processes left behind takes
    /// away a directory that nothing holds.
    dir: Dir,
    /// The temporary directory of the worker's fence, where it has one. It is removed here:
    /// what put the fence up is killed with the worker as the flow is stopped.
    scratch: Option<Scratch>,
    grants: HashMap<String, ScopeGrant>,
    stop_tx: Option<tokio::sync::oneshot::Sender<()>>,
    /// How far its end has come.
    ending: Arc<Ending>,
}

impl RunningFlow {
    /// Takes away its callback socket and its grants.
    fn revoke(&mut self) {
        self.grants.clear();
        if let Some(tx) = self.stop_tx.take() {
            let _ = tx.send(());
        }
    }
}

/// How the end of a flow is come to, by what stops it and what tells of its end.
#[derive(Default)]
struct Ending {
    /// Set by the first that stops it.
    stopping: AtomicBool,
    /// Told once its worker is waited for no longer.
    given_up: tokio::sync::Notify,
    /// How many of its processes were still there once they were given up on, when that is
    /// known.
    left: watch::Sender<Option<usize>>,
    /// Set to true once `flow.exited` was sent.
    told: watch::Sender<bool>,
}

/// The callback socket of a flow's directory `dir`, by a name that fits an address: as `dir`
/// resolves where that does, else through the machine directory as this node was given it,
/// `machine`, which may be a short link to a long path.
fn addressed(dir: &Path, machine: &Path) -> PathBuf {
    let socket = dir.join(SOCKET);
    match dir.file_name() {
        Some(own) if socket.as_os_str().len() > road::LONGEST => {
            machine.join(road::TURNS).join(own).join(SOCKET)
        }
        _ => socket,
    }
}

/// What `internal fence` says on its report that it put the worker's fence up with, and whether
/// nothing hides the machine directory from the worker; None where it ended with none up.
async fn fenced_by(report: Receiver, worker: &mut Child) -> Option<(String, bool)> {
    let said = flow_report::said(report, worker).await;
    let (backend, more) = said.split_once('\n')?;
    Some((backend.to_owned(), more.lines().any(|one| one == UNHIDDEN)))
}

/// Says once, for as long as this node runs, that the fence of its workers does not keep them from
/// a socket: that of one was put up by Landlock, which governs no connection to one, where no
/// namespace lets what the worker is kept out of be hidden from it.
fn say_unhidden() {
    static SAID: std::sync::Once = std::sync::Once::new();
    SAID.call_once(|| {
        tracing::warn!(
            "no user namespace here lets a mount be made: a flow worker's fence does not keep it \
             from connecting to a socket whose path it knows"
        );
    });
}

/// Operations for `--cap flow`: `flow.start`, `flow.stop`, and `flow.grant_scope`.
#[derive(Clone, Default)]
pub struct FlowOps {
    flows: Arc<Mutex<HashMap<String, RunningFlow>>>,
    /// Set as the control channel ends, with `flows` locked: what is started then stays with
    /// nobody who could stop it.
    ended: Arc<AtomicBool>,
}

impl FlowOps {
    pub fn new() -> Self {
        Self::default()
    }

    fn locked(&self) -> std::sync::MutexGuard<'_, HashMap<String, RunningFlow>> {
        self.flows
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
    }

    async fn start_flow(
        &self,
        params: Map<String, Value>,
        notify: Notify,
        context: Context,
    ) -> Result<Value, Refusal> {
        let flow = params
            .get("flow")
            .and_then(Value::as_str)
            .filter(|s| !s.is_empty())
            .ok_or_else(|| refuse(-32602, "flow.start needs flow as a non-empty string."))?
            .to_owned();
        let argv: Vec<String> = params
            .get("argv")
            .and_then(Value::as_array)
            .and_then(|arr| {
                arr.iter()
                    .map(|v| v.as_str().map(str::to_owned))
                    .collect::<Option<Vec<_>>>()
            })
            .filter(|a| !a.is_empty())
            .ok_or_else(|| {
                refuse(
                    -32602,
                    "flow.start needs argv as a non-empty array of strings.",
                )
            })?;
        let fence = params
            .get("fence")
            .and_then(Value::as_object)
            .ok_or_else(|| refuse(-32602, "flow.start needs fence as an object."))?
            .clone();
        let cwd = params.get("cwd").and_then(Value::as_str).map(str::to_owned);
        let env_map: Option<HashMap<String, String>> = match params.get("env") {
            None | Some(Value::Null) => None,
            Some(Value::Object(obj)) => {
                let mut parsed = HashMap::new();
                for (k, v) in obj {
                    let Some(val) = v.as_str() else {
                        return Err(refuse(
                            -32602,
                            "flow.start takes env as an object of strings.",
                        ));
                    };
                    parsed.insert(k.clone(), val.to_owned());
                }
                Some(parsed)
            }
            Some(_) => return Err(refuse(-32602, "flow.start takes env as an object.")),
        };

        if self.locked().contains_key(&flow) {
            return Err(refuse(409, format!("There is a flow {flow} already.")));
        }

        // Allocate mode 0700 per-flow directory under <machine>/tmp/<6-char-id> holding socket `s`,
        // taken away again wherever the worker is not started.
        let dir = Dir::made()
            .map_err(|e| refuse(-32603, format!("cannot create per-flow fence dir: {e}")))?;

        let machine = road::machine()
            .map_err(|e| refuse(-32603, format!("cannot locate machine directory: {e}")))?;
        let sock_path = addressed(dir.path(), &machine);
        let listener = UnixListener::bind(&sock_path)
            .map_err(|e| refuse(-32603, format!("cannot bind flow callback socket: {e}")))?;
        let _ = std::fs::set_permissions(&sock_path, std::fs::Permissions::from_mode(0o600));

        // Ephemeral 128-bit lowercase hex token exported via HMZ_FLOW_CALLBACK=<token>:<socket>.
        let token = random_hex(16);
        let callback_env = format!("{token}:{}", sock_path.display());

        // Spawn callback socket accept loop enforcing peer UID, token match, and 65536-byte cap.
        let (stop_tx, mut stop_rx) = tokio::sync::oneshot::channel::<()>();
        let cb_flow = flow.clone();
        let cb_token = token.clone();
        let cb_caller = context.call.clone();
        let cb_notify = Arc::clone(&notify);
        tokio::spawn(async move {
            loop {
                tokio::select! {
                    _ = &mut stop_rx => break,
                    accepted = listener.accept() => match accepted {
                        Ok((stream, _)) => {
                            let flow_id = cb_flow.clone();
                            let expected_token = cb_token.clone();
                            let Some(caller) = cb_caller.clone() else { continue };
                            let notify = Arc::clone(&cb_notify);
                            tokio::spawn(async move {
                                flow_callback::serve(
                                    stream,
                                    flow_id,
                                    expected_token,
                                    caller,
                                    notify,
                                )
                                .await;
                            });
                        }
                        // Too many files are open, say: the socket goes on once fewer are.
                        Err(_) => tokio::time::sleep(ACCEPTING).await,
                    }
                }
            }
        });

        // Launch the flow worker inside its own process group, using `coganchor internal fence`
        // wherever its fence holds anything.
        let own = dir.path().to_string_lossy();
        let mut env: HashMap<OsString, OsString> = match env_map {
            Some(env) => (env
                .into_iter()
                .map(|(name, value)| (name.into(), value.into())))
            .collect(),
            None => std::env::vars_os().collect(),
        };
        env.insert(CALLBACK.into(), callback_env.clone().into());
        let started = |e: std::io::Error| refuse(409, format!("cannot start flow worker: {e}"));
        let mut report = None;
        let held = flow_fence::held(&fence, &own, &sock_path, &machine, cwd.as_deref())?;
        let (mut cmd, scratch, handing) = match held {
            Some(mut fence) => {
                let scratch = Scratch::of(&fence)
                    .map_err(|e| refuse(-32603, format!("cannot create fence scratch: {e}")))?;
                fence.tmp.clone_from(&scratch.path);
                let exe = crate::transport::ship::myself()
                    .map_err(|e| refuse(-32603, format!("cannot locate coganchor binary: {e}")))?;
                let mut c = Command::new(exe);
                // Started in the worker's directory, where what is relative would lead elsewhere.
                for name in ["HOME", "HUMANIZE_HOME"] {
                    let own = std::env::var_os(name).filter(|own| !own.is_empty());
                    if let Some(own) = own.map(PathBuf::from).filter(|own| own.is_relative()) {
                        c.env(name, std::path::absolute(own).map_err(started)?);
                    }
                }
                // What puts the fence up keeps this node's own environment, by which it finds what
                // the fence keeps out, beside what the worker's names.
                let at = std::path::absolute(cwd.as_deref().unwrap_or(".")).map_err(started)?;
                let env: Vec<_> = env.into_iter().collect();
                let handing = seat::handing(&mut c, &env, &at).map_err(started)?;
                // What puts the fence up says so on a pipe of its own.
                let (says, said) = crate::fence::seat::pipe()
                    .and_then(|(read, write)| Ok((write, Receiver::from_owned_fd(read)?)))
                    .map_err(|e| refuse(-32603, format!("cannot create fence report: {e}")))?;
                c.args(["internal", "fence", "--policy", &fence.dumps()])
                    .arg(format!("--seat={}", handing.as_raw_fd()))
                    .arg(format!("--fenced-fd={}", says.as_raw_fd()))
                    .arg("--callback")
                    .arg(dir.path().join(SOCKET))
                    .arg("--")
                    .args(&argv);
                report = Some((says, said));
                (c, Some(scratch), Some(handing))
            }
            None => {
                let mut c = Command::new(&argv[0]);
                c.args(&argv[1..]).env_clear().envs(env);
                (c, None, None)
            }
        };

        if let Some(cwd) = cwd {
            cmd.current_dir(cwd);
        }
        cmd.stdin(std::process::Stdio::null());
        cmd.stdout(std::process::Stdio::piped());
        cmd.stderr(std::process::Stdio::piped());

        // Put the worker in its own process group so `flow.stop` terminates the entire group, and
        // leave it the end of the report it writes.
        let says = report.as_ref().map(|(says, _)| says.as_raw_fd());
        // SAFETY: `setpgid` and `fcntl` are async-signal-safe, and the end is open until the
        // worker is started.
        unsafe {
            cmd.pre_exec(move || {
                if libc::setpgid(0, 0) != 0
                    || says.is_some_and(|says| libc::fcntl(says, libc::F_SETFD, 0) != 0)
                {
                    return Err(std::io::Error::last_os_error());
                }
                Ok(())
            });
        }

        // Apart from another's report being made, of which no copy is to go to this worker.
        let forking = seat::forking();
        let child = cmd.spawn();
        drop(forking);
        let mut child = child.map_err(started)?;
        drop(handing);
        let pid = child.id().unwrap_or(0) as i32;
        // Closed here, the report ends with whatever is to write it.
        let report = report.map(|(_, said)| said);

        let stdout = child.stdout.take();
        let stderr = child.stderr.take();

        let tree = Tree {
            roots: vec![pid],
            group: pid,
            marked: Some((CALLBACK.into(), callback_env.into())),
            // The worker's own, which it was started in as every program here is. What goes to
            // another is meant to outlive it.
            // SAFETY: getsid takes no pointers.
            session: Some(unsafe { libc::getsid(0) }),
        };
        let ending = Arc::new(Ending::default());
        let refused = {
            let mut guard = self.locked();
            let taken = guard.contains_key(&flow);
            if !taken && !self.ended.load(Ordering::SeqCst) {
                let running = RunningFlow {
                    tree: tree.clone(),
                    dir,
                    scratch,
                    grants: HashMap::new(),
                    stop_tx: Some(stop_tx),
                    ending: Arc::clone(&ending),
                };
                guard.insert(flow.clone(), running);
                None
            } else {
                Some((dir, scratch, taken))
            }
        };
        if let Some((dir, scratch, taken)) = refused {
            killed(tree).await;
            let _ = child.wait().await;
            taken_away(dir, scratch).await;
            return Err(if taken {
                refuse(409, format!("There is a flow {flow} already."))
            } else {
                refuse(503, "The control channel has ended.")
            });
        }

        // Stream stdout/stderr and emit `flow.exited` when the worker terminates.
        let flows_ref = Arc::clone(&self.flows);
        let flow_id = flow.clone();
        let notify_out = Arc::clone(&notify);
        let queue = context.queue;
        let (tells, told) = tokio::sync::oneshot::channel();
        tokio::spawn(async move {
            use base64::Engine as _;

            // Before anything of its output. A fence that did not go up is told of by nothing,
            // and by how what was to put it up ends.
            let fenced = match report {
                Some(report) => fenced_by(report, &mut child).await,
                None => Some(("open".to_owned(), false)),
            };
            if fenced.as_ref().is_some_and(|(_, unhidden)| *unhidden) {
                say_unhidden();
            }
            let backend = fenced.map(|(backend, _)| backend);
            if let Some(backend) = &backend {
                notify_out("flow.fenced", json!({"flow": flow_id, "backend": backend}));
            }
            let _ = tells.send(backend);

            // How long what else holds its output open is read, once it is over.
            let over = watch::channel(None).0;
            let ends = async {
                let status = tokio::select! {
                    status = child.wait() => Some(status),
                    () = ending.given_up.notified() => None,
                };
                // Given up, it was waited for long enough.
                over.send_replace(Some(status.as_ref().map_or(Duration::ZERO, |_| LINGERING)));
                status
            };
            let says = |stream: u8, data: &[u8]| {
                let data = base64::engine::general_purpose::STANDARD.encode(data);
                notify_out(
                    "flow.output",
                    json!({"flow": flow_id, "stream": stream, "data": data}),
                );
            };
            let (_, _, status) = tokio::join!(
                pumped(stdout, over.subscribe(), &queue, |data| says(1, data)),
                pumped(stderr, over.subscribe(), &queue, |data| says(2, data)),
                ends,
            );

            // Clean up flow registration and per-flow socket directory.
            let ended = flows_ref
                .lock()
                .unwrap_or_else(std::sync::PoisonError::into_inner)
                .remove(&flow_id);
            if let Some(mut entry) = ended {
                entry.revoke();
                // What does not go may hold a directory for as long as it is there.
                let taken = tokio::spawn(taken_away(entry.dir, entry.scratch));
                if status.is_some() {
                    let _ = tokio::time::timeout(TAKING_AWAY, taken).await;
                }
            }

            let mut exited = json!({"flow": flow_id});
            match status {
                Some(Ok(st)) => {
                    if let Some(code) = st.code() {
                        exited["exit_code"] = json!(code);
                    } else {
                        use std::os::unix::process::ExitStatusExt;
                        if let Some(sig) = st.signal() {
                            exited["signal"] = json!(sig);
                        }
                    }
                }
                Some(Err(_)) => exited["exit_code"] = json!(255),
                // Killed, and still there: what ends it once it goes.
                None => exited["signal"] = json!(libc::SIGKILL),
            }
            notify_out("flow.exited", exited);
            ending.told.send_replace(true);
        });

        let mut started = json!({"pid": pid});
        if let Ok(Some(backend)) = told.await {
            started["backend"] = Value::from(backend);
        }
        Ok(started)
    }

    async fn stop_flow(&self, params: Map<String, Value>) -> Result<Value, Refusal> {
        let flow = params
            .get("flow")
            .and_then(Value::as_str)
            .ok_or_else(|| refuse(-32602, "flow.stop needs flow."))?;
        let (tree, ending, socket) = {
            let mut flows = self.locked();
            let entry = flows
                .get_mut(flow)
                .ok_or_else(|| refuse(404, format!("There is no flow {flow}.")))?;
            entry.grants.clear();
            let socket = entry.stop_tx.take();
            (entry.tree.clone(), Arc::clone(&entry.ending), socket)
        };
        let mut left = ending.left.subscribe();
        if !ending.stopping.swap(true, Ordering::SeqCst) {
            let ending = Arc::clone(&ending);
            // Apart from this call, which may be given up.
            tokio::spawn(async move {
                let killed = killed(tree).await;
                // Not before: a worker that found it closed would take its session for gone, and
                // say so, where that only stops it.
                drop(socket);
                let there = killed.gone(Instant::now() + LEAVING).await;
                if there > 0 {
                    ending.given_up.notify_one();
                }
                ending.left.send_replace(Some(there));
            });
        }
        let there = left
            .wait_for(Option::is_some)
            .await
            .map_or(0, |left| left.unwrap_or(0));
        let _ = ending.told.subscribe().wait_for(|told| *told).await;
        Ok(match there {
            0 => json!({}),
            there => json!({"left": there}),
        })
    }

    fn grant_scope(&self, params: &Map<String, Value>) -> Result<Value, Refusal> {
        let flow = params
            .get("flow")
            .and_then(Value::as_str)
            .ok_or_else(|| refuse(-32602, "flow.grant_scope needs flow."))?;
        let grant = params
            .get("grant")
            .and_then(Value::as_str)
            .ok_or_else(|| refuse(-32602, "flow.grant_scope needs grant."))?
            .to_owned();
        let edge = params
            .get("edge")
            .and_then(Value::as_str)
            .ok_or_else(|| refuse(-32602, "flow.grant_scope needs edge."))?
            .to_owned();
        let scope = params
            .get("scope")
            .and_then(Value::as_str)
            .ok_or_else(|| refuse(-32602, "flow.grant_scope needs scope."))?
            .to_owned();
        let exports = params.get("exports").cloned().unwrap_or_else(|| json!([]));
        let authority = format!("http://{scope}");

        let mut guard = self.locked();
        let entry = guard
            .get_mut(flow)
            .ok_or_else(|| refuse(404, format!("There is no flow {flow}.")))?;
        entry.grants.insert(
            grant.clone(),
            ScopeGrant {
                grant: grant.clone(),
                edge: edge.clone(),
                scope: scope.clone(),
                authority: authority.clone(),
                exports,
            },
        );
        Ok(json!({
            "grant": grant,
            "edge": edge,
            "scope": scope,
            "authority": authority,
        }))
    }
}

impl Ops for FlowOps {
    fn call(
        &self,
        method: &str,
        params: Map<String, Value>,
        notify: Notify,
        context: Context,
    ) -> BoxFuture<Result<Value, Refusal>> {
        match method {
            "flow.start" => {
                let ops = self.clone();
                Box::pin(async move { ops.start_flow(params, notify, context).await })
            }
            "flow.stop" => {
                let ops = self.clone();
                Box::pin(async move { ops.stop_flow(params).await })
            }
            "flow.grant_scope" => {
                let res = self.grant_scope(&params);
                Box::pin(async move { res })
            }
            _ => {
                let msg = format!("There is no method {method}.");
                Box::pin(async move { Err(refuse(-32601, msg)) })
            }
        }
    }

    fn end(&self) {
        let entries: Vec<RunningFlow> = {
            let mut flows = self.locked();
            self.ended.store(true, Ordering::SeqCst);
            flows.drain().map(|(_, v)| v).collect()
        };
        for mut entry in entries {
            entry.revoke();
            entry.tree.kill();
            drop((entry.dir, entry.scratch));
        }
    }
}

/// Kills every process of `tree`, apart from the runtime's threads: this machine's processes are
/// all looked at.
async fn killed(tree: Tree) -> crate::processes::Killed {
    tokio::task::spawn_blocking(move || tree.kill())
        .await
        .unwrap_or_default()
}

/// Hands what a worker writes on one of its streams to `says`, as `queue` has room, so that a
/// worker that writes more than is taken waits: to its end, or, once the worker is `over`, all
/// that was written by then, room or not, which is no more than its pipe holds, and then what
/// comes while whatever holds it open still is waited for, no longer than that says in all. The
/// time until there is room is none of that, but the whole takes no longer than [`DRAINING`], after
/// which all that is there by then is told, room or not.
async fn pumped(
    from: Option<impl AsyncRead + std::os::fd::AsRawFd + Unpin>,
    mut over: watch::Receiver<Option<Duration>>,
    queue: &Queue,
    says: impl Fn(&[u8]),
) {
    let Some(mut from) = from else { return };
    let mut data = [0u8; 8192];
    loop {
        let read = async {
            queue.comes_room().await;
            from.read(&mut data).await
        };
        let read = tokio::select! {
            read = read => read,
            _ = over.wait_for(Option::is_some) => break,
        };
        match read {
            Ok(read) if read > 0 => says(&data[..read]),
            _ => return,
        }
    }
    if !told(&mut from, &says).await {
        return;
    }
    let mut lingering = over.borrow().unwrap_or_default();
    if lingering.is_zero() {
        return;
    }
    let until = tokio::time::Instant::now() + DRAINING;
    loop {
        // Read before there is room for it: an end is not waited for that has come.
        let began = Instant::now();
        let read = match tokio::time::timeout(lingering, from.read(&mut data)).await {
            Ok(Ok(read)) if read > 0 => read,
            _ => return,
        };
        lingering = lingering.saturating_sub(began.elapsed());
        let _ = tokio::time::timeout_at(until, queue.comes_room()).await;
        says(&data[..read]);
        if tokio::time::Instant::now() >= until {
            told(&mut from, &says).await;
            return;
        }
    }
}

/// Hands all that waits to be read on `from` by now to `says`, and says whether more may come.
async fn told(
    from: &mut (impl AsyncRead + std::os::fd::AsRawFd + Unpin),
    says: &impl Fn(&[u8]),
) -> bool {
    let mut owed: libc::c_int = 0;
    // SAFETY: FIONREAD writes one int, on a descriptor `from` holds open.
    if unsafe { libc::ioctl(from.as_raw_fd(), libc::FIONREAD, &raw mut owed) } != 0 {
        owed = 0;
    }
    let mut owed = usize::try_from(owed).unwrap_or(0);
    let mut data = [0u8; 8192];
    while owed > 0 {
        // It is there, and waited for by nobody.
        match from.read(&mut data).await {
            Ok(read) if read > 0 => {
                owed = owed.saturating_sub(read);
                says(&data[..read]);
            }
            _ => return false,
        }
    }
    true
}

/// Takes away a flow's directories, which waits where it must for what ends with the flow.
async fn taken_away(dir: Dir, scratch: Option<Scratch>) {
    let _ = tokio::task::spawn_blocking(move || drop((dir, scratch))).await;
}

fn random_hex(bytes: usize) -> String {
    let mut rng = rand::rng();
    let mut out = vec![0u8; bytes];
    rng.fill(&mut out[..]);
    hex::encode(out)
}

/// Composed operations for a unified `coganchor node` serving `work`, `harness`, and `flow`
/// capabilities concurrently on a single control channel.
pub struct UnifiedOps {
    work: Arc<AnchorOps>,
    harness: Arc<crate::cog::turn::CogOps>,
    flow: Arc<FlowOps>,
}

impl UnifiedOps {
    pub fn new(harness: Arc<crate::cog::turn::CogOps>) -> Self {
        Self {
            work: AnchorOps::new(),
            harness,
            flow: Arc::new(FlowOps::new()),
        }
    }
}

/// Whether `method` is one of a cog's own.
fn of_harness(method: &str) -> bool {
    ["turn.", "state.", "home."]
        .iter()
        .any(|kind| method.starts_with(kind))
}

impl Ops for UnifiedOps {
    fn call(
        &self,
        method: &str,
        params: Map<String, Value>,
        notify: Notify,
        context: Context,
    ) -> BoxFuture<Result<Value, Refusal>> {
        if method.starts_with("flow.") {
            self.flow.call(method, params, notify, context)
        } else if of_harness(method) {
            self.harness.call(method, params, notify, context)
        } else {
            self.work.call(method, params, notify, context)
        }
    }

    fn at_once(&self, method: &str, params: &Map<String, Value>) -> Option<Handed> {
        if of_harness(method) {
            self.harness.at_once(method, params)
        } else if method.starts_with("flow.") {
            self.flow.at_once(method, params)
        } else {
            self.work.at_once(method, params)
        }
    }

    fn end(&self) {
        self.flow.end();
        self.harness.end();
        self.work.end();
    }
}

/// Entrypoint for `coganchor node --cap work,harness[,flow] --listen unix:PATH --record PATH`.
pub fn main(args: NodeArgs) -> i32 {
    crate::log::init(args.log_level.as_deref(), "warning");
    let capabilities = match parse_capabilities(&args.cap) {
        Ok(caps) => caps,
        Err(why) => {
            eprintln!("hmz: {why}");
            return exit::USAGE;
        }
    };
    let socket = match socket_of(&args.listen) {
        Ok(socket) => socket,
        Err(status) => return status,
    };
    let idle = match idle_of(args.idle) {
        Ok(idle) => idle,
        Err(status) => return status,
    };
    let exports = if args.exports.is_empty() {
        None
    } else {
        match ExportTable::parse(&args.exports) {
            Ok(table) => Some(Arc::new(table)),
            Err(why) => {
                crate::log::say(why);
                return exit::USAGE;
            }
        }
    };

    let has_harness = capabilities.iter().any(|c| c == "harness");
    let has_work = capabilities.iter().any(|c| c == "work");
    let caps_for_record = capabilities.clone();
    let daemon = Daemon {
        socket,
        record: args.record,
        idle,
    };

    daemon.run_with_capabilities(Some(caps_for_record), move || {
        #[cfg(target_os = "linux")]
        if has_harness {
            // SAFETY: prctl with integer arguments.
            if unsafe { libc::prctl(libc::PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) } != 0 {
                return Err(format!(
                    "cannot collect what turns leave behind: {}",
                    std::io::Error::last_os_error()
                ));
            }
        }
        let able = anchor_server::fences();
        let mut about = crate::anchor::listen::anchor_about();
        about["capabilities"] = json!(capabilities);
        let default_kind = if has_work { Role::Anchor } else { Role::Cog };
        let start = Start {
            kind: default_kind,
            exports,
            about,
            ops: None,
        };
        let base_wiring = Wiring {
            psk: wiring::psk(),
            p2p: Some(wiring::p2p()),
            deliver: Arc::new(|_| Box::pin(async {})),
        };
        let wired = Arc::new(move |wiring: &Wiring| {
            let cog_ops = crate::cog::turn::CogOps::new();
            let ops: Arc<dyn Ops> = Arc::new(UnifiedOps::new(Arc::clone(&cog_ops)));
            let deliver = {
                let cog_ops = Arc::clone(&cog_ops);
                Arc::new(move |edge: Delivered| -> BoxFuture<()> {
                    // Server-side edges serve anchor work scopes; client-side edges serve cog/flow.
                    if edge.side == crate::node::edges::Side::Server && has_work {
                        let work_wiring = crate::anchor::listen::anchor_wiring(able);
                        (work_wiring.deliver)(edge)
                    } else {
                        cog_ops.deliver(edge)
                    }
                })
            };
            let wiring = Wiring {
                deliver,
                ..wiring.clone()
            };
            (ops, wiring)
        });
        Ok(Hosted {
            many: Many::wired(start, base_wiring, wired),
            stop: Box::new(|many: &Many| {
                many.end_all();
                anchor_server::close_all();
            }),
            reaps: has_harness,
            greeted: true,
        })
    })
}

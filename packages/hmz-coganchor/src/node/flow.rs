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
use std::os::fd::AsRawFd;
use std::os::unix::fs::{DirBuilderExt, PermissionsExt};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};

use rand::RngExt;
use serde_json::{Map, Value, json};
use tokio::io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader};
use tokio::net::unix::pipe::Receiver;
use tokio::net::{UnixListener, UnixStream};
use tokio::process::Command;

use crate::anchor::{ExportTable, server as anchor_server};
use crate::cli::{NodeArgs, parse_capabilities};
use crate::exit;
use crate::node::control::{Context, Many, Notify, Ops, Refusal, Start, refuse};
use crate::node::daemon::{Daemon, Hosted, idle_of, socket_of};
use crate::node::edges::{BoxFuture, Delivered, Role, Wiring};
use crate::node::ops::AnchorOps;
use crate::node::wiring;

/// Strict maximum payload size in bytes for `flow.callback` control messages (`REQ-COGANCHOR-013`).
pub const FLOW_CALLBACK_MAX_BYTES: usize = 65536;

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
    pid: i32,
    dir: PathBuf,
    grants: HashMap<String, ScopeGrant>,
    stop_tx: Option<tokio::sync::oneshot::Sender<()>>,
}

/// Says once, for as long as this node runs, that the fence of its workers does not keep them from
/// a socket: where `report`, `internal fence`'s, names Landlock, which governs no connection to
/// one, and no namespace lets what they are kept out of be hidden from them.
async fn say_unhidden(report: Receiver) {
    let mut backend = String::new();
    let _ = (BufReader::new(report.take(64)).read_line(&mut backend)).await;
    #[cfg(target_os = "linux")]
    if backend == "landlock\n" {
        use crate::fence::{Terminals, landlock};
        static SAID: std::sync::Once = std::sync::Once::new();

        // Asked of a child that is waited for.
        let offered = tokio::task::spawn_blocking(landlock::offered).await;
        if !matches!(offered, Ok(Terminals::Own)) {
            SAID.call_once(|| {
                tracing::warn!(
                    "no user namespace here lets a mount be made: a flow worker's fence does not \
                     keep it from connecting to a socket whose path it knows"
                );
            });
        }
    }
}

/// Operations for `--cap flow`: `flow.start`, `flow.stop`, and `flow.grant_scope`.
pub struct FlowOps {
    flows: Arc<Mutex<HashMap<String, RunningFlow>>>,
}

impl Default for FlowOps {
    fn default() -> Self {
        Self::new()
    }
}

impl FlowOps {
    pub fn new() -> Self {
        Self {
            flows: Arc::new(Mutex::new(HashMap::new())),
        }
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
            .filter(|v| v.is_object())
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

        // Allocate mode 0700 per-flow directory under <machine>/tmp/<6-char-id> holding socket `s`.
        let machine = crate::transport::road::machine()
            .and_then(std::fs::canonicalize)
            .map_err(|e| refuse(-32603, format!("cannot locate machine directory: {e}")))?;
        let tmp_root = machine.join("tmp");
        std::fs::DirBuilder::new()
            .recursive(true)
            .mode(0o700)
            .create(&tmp_root)
            .map_err(|e| refuse(-32603, format!("cannot create flow tmp directory: {e}")))?;

        let suffix = random_hex(3);
        let flow_dir = tmp_root.join(format!("fl{suffix}"));
        std::fs::DirBuilder::new()
            .mode(0o700)
            .create(&flow_dir)
            .map_err(|e| refuse(-32603, format!("cannot create per-flow fence dir: {e}")))?;

        let sock_path = flow_dir.join("s");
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
        tokio::spawn(async move {
            loop {
                tokio::select! {
                    _ = &mut stop_rx => break,
                    accepted = listener.accept() => match accepted {
                        Ok((stream, _)) => {
                            let flow_id = cb_flow.clone();
                            let expected_token = cb_token.clone();
                            let caller = cb_caller.clone();
                            tokio::spawn(async move {
                                serve_flow_callback(stream, flow_id, expected_token, caller).await;
                            });
                        }
                        Err(_) => break,
                    }
                }
            }
        });

        // Launch the flow worker inside its own process group, using `coganchor internal fence`
        // whenever a non-open fence is specified.
        let fence_rules_empty = fence
            .get("rules")
            .and_then(Value::as_array)
            .is_none_or(Vec::is_empty);
        let online = fence.get("online").and_then(Value::as_bool).unwrap_or(true);
        let use_fence = !fence_rules_empty || !online;

        let mut report = None;
        let mut cmd = if use_fence {
            let policy_json = compile_flow_fence(&fence, &machine, &flow_dir, cwd.as_deref())?;
            let exe = crate::transport::ship::myself()
                .map_err(|e| refuse(-32603, format!("cannot locate coganchor binary: {e}")))?;
            let mut c = Command::new(exe);
            // What puts the fence up says what it is held by on a pipe of its own.
            let (says, said) = crate::detach::pipe(false)
                .and_then(|(read, write)| Ok((write, Receiver::from_owned_fd(read)?)))
                .map_err(|e| refuse(-32603, format!("cannot create fence report: {e}")))?;
            c.args(["internal", "fence", "--policy", &policy_json]);
            c.arg("--hide").arg(&machine);
            c.arg(format!("--fenced-fd={}", says.as_raw_fd()));
            c.arg("--").args(&argv);
            report = Some((says, said));
            c
        } else {
            let mut c = Command::new(&argv[0]);
            c.args(&argv[1..]);
            c
        };

        if let Some(dir) = cwd {
            cmd.current_dir(dir);
        }
        if let Some(env) = env_map {
            cmd.env_clear();
            cmd.envs(env);
        }
        cmd.env("HMZ_FLOW_CALLBACK", &callback_env);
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

        let mut child = cmd
            .spawn()
            .map_err(|e| refuse(409, format!("cannot start flow worker: {e}")))?;
        // Closed here, the report ends with whatever is to write it.
        let report = report.map(|(_, said)| said);
        let pid = child.id().unwrap_or(0) as i32;
        let backend = if use_fence {
            if cfg!(target_os = "macos") {
                "seatbelt"
            } else {
                "landlock"
            }
        } else {
            "open"
        };

        notify("flow.fenced", json!({"flow": flow, "backend": backend}));

        let stdout = child.stdout.take();
        let stderr = child.stderr.take();

        {
            let mut guard = self.locked();
            guard.insert(
                flow.clone(),
                RunningFlow {
                    pid,
                    dir: flow_dir.clone(),
                    grants: HashMap::new(),
                    stop_tx: Some(stop_tx),
                },
            );
        }

        // Stream stdout/stderr and emit `flow.exited` when the worker terminates.
        let flows_ref = Arc::clone(&self.flows);
        let flow_id = flow.clone();
        let notify_out = Arc::clone(&notify);
        tokio::spawn(async move {
            use base64::Engine as _;

            // Before anything of its output.
            if let Some(report) = report {
                say_unhidden(report).await;
            }

            let pump = |stream_no: u8,
                        reader: Option<tokio::process::ChildStdout>,
                        notify: Notify,
                        flow: String| async move {
                let Some(mut reader) = reader else { return };
                let mut buf = [0u8; 8192];
                while let Ok(n) = reader.read(&mut buf).await {
                    if n == 0 {
                        break;
                    }
                    let encoded = base64::engine::general_purpose::STANDARD.encode(&buf[..n]);
                    notify(
                        "flow.output",
                        json!({"flow": flow, "stream": stream_no, "data": encoded}),
                    );
                }
            };
            let pump_err = |reader: Option<tokio::process::ChildStderr>,
                            notify: Notify,
                            flow: String| async move {
                let Some(mut reader) = reader else { return };
                let mut buf = [0u8; 8192];
                while let Ok(n) = reader.read(&mut buf).await {
                    if n == 0 {
                        break;
                    }
                    let encoded = base64::engine::general_purpose::STANDARD.encode(&buf[..n]);
                    notify(
                        "flow.output",
                        json!({"flow": flow, "stream": 2, "data": encoded}),
                    );
                }
            };

            let (_, _, status) = tokio::join!(
                pump(1, stdout, Arc::clone(&notify_out), flow_id.clone()),
                pump_err(stderr, Arc::clone(&notify_out), flow_id.clone()),
                child.wait(),
            );

            // Clean up flow registration and per-flow socket directory.
            if let Some(mut entry) = flows_ref
                .lock()
                .unwrap_or_else(std::sync::PoisonError::into_inner)
                .remove(&flow_id)
            {
                if let Some(tx) = entry.stop_tx.take() {
                    let _ = tx.send(());
                }
                let _ = std::fs::remove_dir_all(&entry.dir);
            }

            let mut exited = json!({"flow": flow_id});
            if let Ok(st) = status {
                if let Some(code) = st.code() {
                    exited["exit_code"] = json!(code);
                } else {
                    use std::os::unix::process::ExitStatusExt;
                    if let Some(sig) = st.signal() {
                        exited["signal"] = json!(sig);
                    }
                }
            } else {
                exited["exit_code"] = json!(255);
            }
            notify_out("flow.exited", exited);
        });

        Ok(json!({
            "pid": pid,
            "backend": backend,
        }))
    }

    fn stop_flow(&self, params: &Map<String, Value>) -> Result<Value, Refusal> {
        let flow = params
            .get("flow")
            .and_then(Value::as_str)
            .ok_or_else(|| refuse(-32602, "flow.stop needs flow."))?;
        let mut entry = self
            .locked()
            .remove(flow)
            .ok_or_else(|| refuse(404, format!("There is no flow {flow}.")))?;
        // Revoke all granted scopes immediately.
        entry.grants.clear();
        if let Some(tx) = entry.stop_tx.take() {
            let _ = tx.send(());
        }
        if entry.pid > 1 {
            let _ = nix::sys::signal::killpg(
                nix::unistd::Pid::from_raw(entry.pid),
                nix::sys::signal::Signal::SIGKILL,
            );
        }
        let _ = std::fs::remove_dir_all(&entry.dir);
        Ok(json!({}))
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
                let flows = Arc::clone(&self.flows);
                Box::pin(async move {
                    let ops = FlowOps { flows };
                    ops.start_flow(params, notify, context).await
                })
            }
            "flow.stop" => {
                let res = self.stop_flow(&params);
                Box::pin(async move { res })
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
        let entries: Vec<RunningFlow> = self.locked().drain().map(|(_, v)| v).collect();
        for mut entry in entries {
            entry.grants.clear();
            if let Some(tx) = entry.stop_tx.take() {
                let _ = tx.send(());
            }
            if entry.pid > 1 {
                let _ = nix::sys::signal::killpg(
                    nix::unistd::Pid::from_raw(entry.pid),
                    nix::sys::signal::Signal::SIGKILL,
                );
            }
            let _ = std::fs::remove_dir_all(&entry.dir);
        }
    }
}

/// Serve one connection to a flow worker's isolated callback socket `s`.
///
/// Enforces:
/// 1. Peer UID matches this node process's effective UID (`REQ-COGANCHOR-011`).
/// 2. First line is `callback.hello` with exact ephemeral 128-bit token; otherwise closes with
///    zero bytes written (`REQ-COGANCHOR-011`).
/// 3. Every subsequent line is <= [`FLOW_CALLBACK_MAX_BYTES`] (`65536` bytes); oversized lines
///    are rejected with JSON-RPC error `413` and never forwarded onto the control channel
///    (`REQ-COGANCHOR-013`, `INV-COGANCHOR-005`).
async fn serve_flow_callback(
    stream: UnixStream,
    flow: String,
    expected_token: String,
    caller: Option<crate::node::control::Caller>,
) {
    if crate::detach::peer_uid(&stream) != Some(nix::unistd::getuid().as_raw()) {
        return;
    }
    let Some(caller) = caller else {
        return;
    };
    let (read_half, mut write_half) = stream.into_split();
    let mut reader = BufReader::new(read_half);

    // 1. Authenticate with `callback.hello` and ephemeral token.
    let mut hello_line = Vec::new();
    match tokio::time::timeout(
        std::time::Duration::from_secs(30),
        reader.read_until(b'\n', &mut hello_line),
    )
    .await
    {
        Ok(Ok(n)) if n > 0 && hello_line.len() <= FLOW_CALLBACK_MAX_BYTES => {}
        _ => return,
    }
    let Ok(hello) = serde_json::from_slice::<Value>(&hello_line) else {
        return;
    };
    let method_ok = hello.get("method").and_then(Value::as_str) == Some("callback.hello");
    let token_ok = hello
        .get("params")
        .and_then(|p| p.get("token"))
        .and_then(Value::as_str)
        == Some(expected_token.as_str());
    if !method_ok || !token_ok {
        return;
    }

    // 2. Relay bounded control lines as `flow.callback` over the existing control channel.
    loop {
        let mut buf = Vec::new();
        let Ok(n) = reader.read_until(b'\n', &mut buf).await else {
            break;
        };
        if n == 0 {
            break;
        }
        while matches!(buf.last(), Some(b'\n' | b'\r')) {
            buf.pop();
        }
        if buf.len() > FLOW_CALLBACK_MAX_BYTES {
            let err_line = json!({
                "jsonrpc": "2.0",
                "error": {
                    "code": 413,
                    "message": "flow.callback payload exceeds 65536 bytes."
                }
            });
            let _ = write_half
                .write_all(format!("{err_line}\n").as_bytes())
                .await;
            let _ = write_half.flush().await;
            break;
        }
        let Ok(line) = String::from_utf8(buf) else {
            break;
        };
        match caller("flow.callback", json!({"flow": flow, "line": line})).await {
            Ok(answered) => {
                if let Some(reply) = answered.get("line").and_then(Value::as_str) {
                    if reply.len() > FLOW_CALLBACK_MAX_BYTES {
                        break;
                    }
                    if write_half
                        .write_all(format!("{reply}\n").as_bytes())
                        .await
                        .is_err()
                    {
                        break;
                    }
                    let _ = write_half.flush().await;
                }
            }
            Err(_) => break,
        }
    }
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
        } else if method.starts_with("turn.") || method.starts_with("state.") {
            self.harness.call(method, params, notify, context)
        } else {
            self.work.call(method, params, notify, context)
        }
    }

    fn at_once(&self, method: &str, params: &Map<String, Value>) -> Option<Result<Value, Refusal>> {
        if method.starts_with("turn.") || method.starts_with("state.") {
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

fn compile_flow_fence(
    fence: &Value,
    machine: &Path,
    flow_dir: &Path,
    cwd: Option<&str>,
) -> Result<String, Refusal> {
    let flow_dir_str = flow_dir.to_string_lossy().into_owned();
    let mut compiled = if let Ok(parsed) = crate::fence::Fence::loads(&fence.to_string()) {
        parsed.granting(&[], &[flow_dir_str], &[], &[])
    } else {
        let mut rules: Vec<(String, String)> = Vec::new();
        if let Some(arr) = fence.get("rules").and_then(Value::as_array) {
            for item in arr {
                let Some(pair) = item.as_array() else {
                    return Err(refuse(-32602, "fence.rules entries must be [path, level]."));
                };
                let (Some(path), Some(level)) = (
                    pair.first().and_then(Value::as_str),
                    pair.get(1).and_then(Value::as_str),
                ) else {
                    return Err(refuse(-32602, "fence.rules entries must be [path, level]."));
                };
                rules.push((path.to_owned(), level.to_owned()));
            }
        }
        let online = fence.get("online").and_then(Value::as_bool).unwrap_or(true);
        let hosts: Vec<String> = fence
            .get("hosts")
            .and_then(Value::as_array)
            .map(|arr| {
                arr.iter()
                    .filter_map(Value::as_str)
                    .map(str::to_owned)
                    .collect()
            })
            .unwrap_or_default();
        let workdir = cwd.unwrap_or(&flow_dir_str);
        crate::fence::Fence::of(
            &rules,
            online,
            workdir,
            "",
            "",
            &hosts,
            &[],
            std::slice::from_ref(&flow_dir_str),
        )
        .map_err(|why| refuse(409, format!("invalid flow fence: {why}")))?
    };
    // The worker's environment, by which the helper finds what else to keep it out of, need not
    // name this one. Nor is anything in it granted but the worker's own: a grant opens what is
    // kept out above it, and one of a directory the worker is started in comes with a write
    // around it.
    if !compiled.open() {
        let granted = |one: &String| {
            let one = PathBuf::from(crate::fence::seatbelt::realpath(one));
            !one.starts_with(machine) || one.starts_with(flow_dir)
        };
        compiled.read.retain(granted);
        compiled.write.retain(granted);
        compiled.deny.push(machine.to_string_lossy().into_owned());
    }
    serde_json::to_string(&compiled)
        .map_err(|why| refuse(-32603, format!("cannot serialize flow fence: {why}")))
}

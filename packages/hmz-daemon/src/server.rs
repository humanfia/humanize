//! Unix socket listeners (`daemon.sock`, `ingress.sock`, `ai-*.sock`), lifecycle locking,
//! `daemon.json` publication, double-fork daemonization, and `runner` entrypoint.

use std::fs;
use std::io::Write;
use std::os::unix::fs::PermissionsExt;
use std::os::unix::io::FromRawFd;
use std::path::Path;
use std::sync::Arc;
use std::time::Duration;

use serde_json::{Value, json};
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::net::{UnixListener, UnixStream};
use tokio::sync::Semaphore;

use crate::api::DaemonApp;
use crate::places::{FileLock, Places, atomic_write, ensure_private_dir};
use crate::rpc::{IngressPreamble, PROTOCOL_VERSION, RpcError, SessionIdentity, format_response};
use crate::store::secrets::is_valid_device_secret;

const MAX_INGRESS_CONNS: usize = 64;
const INGRESS_PREAMBLE_TIMEOUT: Duration = Duration::from_secs(30);
const MAX_LINE_BYTES: usize = 4 * 1024 * 1024;

/// Run the daemon in the foreground (`hmz-daemon run`), optionally signaling a ready FD.
pub async fn run_foreground(ready_fd: Option<i32>) -> anyhow::Result<()> {
    let places = Places::resolve();
    ensure_private_dir(&places.machine)?;
    ensure_private_dir(&places.config)?;
    ensure_private_dir(&places.data)?;
    ensure_private_dir(&places.state)?;
    ensure_private_dir(&places.cache)?;

    let _lock = FileLock::exclusive(&places.daemon_lock())?;

    let daemon_sock = places.daemon_sock();
    let ingress_sock = places.ingress_sock();
    let _ = fs::remove_file(&daemon_sock);
    let _ = fs::remove_file(&ingress_sock);

    let daemon_listener = UnixListener::bind(&daemon_sock)?;
    fs::set_permissions(&daemon_sock, fs::Permissions::from_mode(0o600))?;

    let ingress_listener = UnixListener::bind(&ingress_sock)?;
    fs::set_permissions(&ingress_sock, fs::Permissions::from_mode(0o600))?;

    // Publish schema-conformant `daemon.json` (`protocol/daemon/schemas/daemon-record.schema.json`)
    let record = json!({
        "pid": std::process::id(),
        "started": crate::store::secrets::utc_stamp(),
        "protocol": PROTOCOL_VERSION,
        "version": env!("CARGO_PKG_VERSION"),
        "socket": daemon_sock.to_string_lossy(),
        "ingress": ingress_sock.to_string_lossy(),
    });
    let rec_bytes = serde_json::to_vec_pretty(&record)?;
    atomic_write(&places.daemon_json(), &rec_bytes, 0o600)?;

    // Signal readiness to spawning parent when launched via `daemon --ready-fd N`
    if let Some(fd) = ready_fd {
        notify_ready_fd(fd);
    }

    let app = DaemonApp::new(places.clone());
    let ingress_sem = Arc::new(Semaphore::new(MAX_INGRESS_CONNS));

    let app_local = app.clone();
    let local_task = tokio::spawn(async move {
        while let Ok((stream, _)) = daemon_listener.accept().await {
            let app = app_local.clone();
            tokio::spawn(async move {
                handle_connection(app, stream, false).await;
            });
        }
    });

    let app_ingress = app.clone();
    let ingress_task = tokio::spawn(async move {
        while let Ok((stream, _)) = ingress_listener.accept().await {
            let Ok(permit) = ingress_sem.clone().try_acquire_owned() else {
                drop(stream);
                continue;
            };
            let app = app_ingress.clone();
            tokio::spawn(async move {
                let _permit = permit;
                handle_connection(app, stream, true).await;
            });
        }
    });

    wait_for_shutdown_signal().await;

    local_task.abort();
    ingress_task.abort();

    let _ = fs::remove_file(&daemon_sock);
    let _ = fs::remove_file(&ingress_sock);
    let _ = fs::remove_file(places.daemon_json());

    Ok(())
}

/// Detach into a background daemon via POSIX double-fork (`hmz-daemon daemon --ready-fd N`).
pub fn run_detached(ready_fd: Option<i32>) -> anyhow::Result<()> {
    #[cfg(unix)]
    {
        // Safety: standard POSIX double-fork before starting Tokio runtime (single-threaded here).
        unsafe {
            let pid1 = libc::fork();
            if pid1 < 0 {
                anyhow::bail!("fork failed");
            }
            if pid1 > 0 {
                std::process::exit(0);
            }
            if libc::setsid() < 0 {
                std::process::exit(1);
            }
            let pid2 = libc::fork();
            if pid2 < 0 {
                std::process::exit(1);
            }
            if pid2 > 0 {
                std::process::exit(0);
            }
        }
    }

    let rt = tokio::runtime::Builder::new_multi_thread()
        .enable_all()
        .build()?;
    rt.block_on(run_foreground(ready_fd))
}

/// Run an isolated workspace host runner (`hmz-daemon runner --workspace P --slot S --ready-fd N`).
pub async fn run_runner(
    workspace: String,
    slot: String,
    ready_fd: Option<i32>,
) -> anyhow::Result<()> {
    let places = Places::resolve();
    ensure_private_dir(&places.machine.join("hosts"))?;
    let rec = json!({
        "workspace": workspace,
        "slot": slot,
        "pid": std::process::id(),
        "started": crate::store::secrets::utc_stamp(),
        "protocol": PROTOCOL_VERSION,
    });
    let rec_path = places.host_record(&workspace, &slot);
    atomic_write(&rec_path, &serde_json::to_vec_pretty(&rec)?, 0o600)?;

    // Register with parent daemon if reachable on daemon.sock
    if let Ok(stream) = UnixStream::connect(places.daemon_sock()).await {
        let (_r, mut w) = stream.into_split();
        let hello = json!({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "session.hello",
            "params": {
                "protocol": PROTOCOL_VERSION,
                "client": { "name": "hmz-runner", "kind": "runner" }
            }
        });
        let reg = json!({
            "jsonrpc": "2.0",
            "id": 2,
            "method": "runners.hello",
            "params": {
                "workspace": workspace,
                "slot": slot,
                "pid": std::process::id(),
                "started": crate::store::secrets::utc_stamp(),
                "protocol": PROTOCOL_VERSION,
                "version": env!("CARGO_PKG_VERSION"),
            }
        });
        let _ = w.write_all(hello.to_string().as_bytes()).await;
        let _ = w.write_all(b"\n").await;
        let _ = w.write_all(reg.to_string().as_bytes()).await;
        let _ = w.write_all(b"\n").await;
        let _ = w.flush().await;
    }

    if let Some(fd) = ready_fd {
        notify_ready_fd(fd);
    }

    wait_for_shutdown_signal().await;
    let _ = fs::remove_file(&rec_path);
    Ok(())
}

async fn handle_connection(app: Arc<DaemonApp>, stream: UnixStream, is_ingress: bool) {
    // Same-UID peercred check on Unix sockets.
    if let Ok(cred) = stream.peer_cred() {
        let my_uid = nix::unistd::geteuid().as_raw();
        if cred.uid() != my_uid {
            return;
        }
    }

    let (r, mut w) = stream.into_split();
    let mut reader = BufReader::new(r);
    let mut buf = Vec::with_capacity(4096);

    // Watched from before the secret is looked up, so one revoked in between is not missed.
    let mut rev_rx = app.secret_revocation_tx.subscribe();

    // Ingress connections MUST begin with the mandatory downgrade preamble (`REQ-DAEMON-004`).
    let session = if is_ingress {
        let read_fut = reader.read_until(b'\n', &mut buf);
        let Ok(Ok(n)) = tokio::time::timeout(INGRESS_PREAMBLE_TIMEOUT, read_fut).await else {
            return;
        };
        if n == 0 || buf.len() > MAX_LINE_BYTES {
            return;
        }
        let Ok(preamble) = serde_json::from_slice::<IngressPreamble>(&buf) else {
            return;
        };
        if preamble.trusted || !is_valid_device_secret(&app.places.secrets_json(), &preamble.device)
        {
            return;
        }
        SessionIdentity::downgraded(preamble.device)
    } else {
        SessionIdentity::trusted_local()
    };

    loop {
        buf.clear();
        let read_res = tokio::select! {
            res = reader.read_until(b'\n', &mut buf) => res,
            rev = rev_rx.recv(), if !session.trusted => {
                match rev {
                    Ok(name) if name != session.device => continue,
                    // Its own, or some were missed and it may have been among them.
                    _ => break,
                }
            }
        };
        let Ok(n) = read_res else {
            break;
        };
        if n == 0 {
            break;
        }
        if buf.len() > MAX_LINE_BYTES {
            let line = format!(
                "{}\n",
                format_response(
                    Value::Null,
                    Err(RpcError::new(413, "Request line too large."))
                )
            );
            let _ = w.write_all(line.as_bytes()).await;
            let _ = w.flush().await;
            break;
        }
        let trimmed = std::str::from_utf8(&buf).unwrap_or("").trim();
        if trimmed.is_empty() {
            continue;
        }
        let req: Value = match serde_json::from_str(trimmed) {
            Ok(v) => v,
            Err(_) => {
                let line = format!(
                    "{}\n",
                    format_response(Value::Null, Err(RpcError::parse_error()))
                );
                if w.write_all(line.as_bytes()).await.is_err() {
                    break;
                }
                let _ = w.flush().await;
                continue;
            }
        };

        let id = req.get("id").cloned();
        let jsonrpc = req.get("jsonrpc").and_then(Value::as_str);
        let method = req.get("method").and_then(Value::as_str);
        if jsonrpc != Some("2.0") || method.is_none() {
            if let Some(req_id) = id {
                let line = format!(
                    "{}\n",
                    format_response(
                        req_id,
                        Err(RpcError::invalid_request("Invalid JSON-RPC 2.0 request."))
                    )
                );
                if w.write_all(line.as_bytes()).await.is_err() {
                    break;
                }
                let _ = w.flush().await;
            }
            continue;
        }

        let method = method.unwrap();
        let params = req.get("params").cloned().unwrap_or_else(|| json!({}));
        let outcome = app.dispatch(&session, method, &params).await;

        if let Some(req_id) = id {
            let reply = format!("{}\n", format_response(req_id, outcome));
            if w.write_all(reply.as_bytes()).await.is_err() {
                break;
            }
            if w.flush().await.is_err() {
                break;
            }
        }
    }
}

fn notify_ready_fd(fd: i32) {
    #[cfg(unix)]
    unsafe {
        let mut f = fs::File::from_raw_fd(fd);
        let _ = writeln!(f, "listening");
        let _ = f.flush();
    }
}

async fn wait_for_shutdown_signal() {
    #[cfg(unix)]
    {
        use tokio::signal::unix::{SignalKind, signal};
        let mut sigterm = signal(SignalKind::terminate()).ok();
        let mut sigint = signal(SignalKind::interrupt()).ok();
        tokio::select! {
            _ = async {
                if let Some(ref mut s) = sigterm {
                    s.recv().await;
                } else {
                    std::future::pending::<()>().await;
                }
            } => {}
            _ = async {
                if let Some(ref mut s) = sigint {
                    s.recv().await;
                } else {
                    std::future::pending::<()>().await;
                }
            } => {}
        }
    }
    #[cfg(not(unix))]
    {
        let _ = tokio::signal::ctrl_c().await;
    }
}

pub fn ensure_clean_socket(path: &Path) {
    let _ = fs::remove_file(path);
}

//! Stdio connector (`hmz-connector stdio [--route ROUTE]`).

use std::os::fd::IntoRawFd;
use std::path::Path;
use std::process::Stdio;
use std::sync::Arc;
use std::sync::atomic::{AtomicI32, Ordering};
use std::time::Duration;

use anyhow::{Context, anyhow, bail};
use nix::errno::Errno;
use nix::sys::signal::{SaFlags, SigAction, SigHandler, SigSet, Signal, sigaction};
use serde::Deserialize;
use tokio::io::{AsyncRead, AsyncReadExt, AsyncWrite, AsyncWriteExt};
use tokio::net::{TcpStream, UnixStream};
use tokio::process::Command;

use crate::net::p2p::IceServers;
use crate::net::psk;
use crate::net::secret::Secret;
use crate::p2p::media::{Medium, default_media};
use crate::p2p::racing as p2p_racing;
use crate::paths;
use crate::route::{self, Route};
use crate::settings;

const BANNER: &[u8] = b"{\"hmz\":\"stdio/1\"}\n";
const MAX_SECRET_LINE: usize = 4096;
const HANDSHAKE_TIMEOUT: Duration = Duration::from_secs(30);
/// How long the last of a session has to go out, and the other side to hear that it ended. A client
/// kills a connector it told to end after five seconds.
const CLOSE_TIMEOUT: Duration = Duration::from_secs(4);
/// How long after SIGTERM the standard input is read to its end.
const LAST_WORDS: Duration = Duration::from_millis(500);
const DAEMON_START_TIMEOUT: Duration = Duration::from_secs(10);

#[derive(Deserialize)]
struct SecretLine {
    secret: String,
}

async fn read_secret_line<R: AsyncRead + Unpin>(reader: &mut R) -> anyhow::Result<Secret> {
    let mut buf = Vec::with_capacity(128);
    let mut byte = [0u8; 1];
    loop {
        let n = reader.read(&mut byte).await?;
        if n == 0 {
            bail!("unexpected EOF before secret handshake line");
        }
        if byte[0] == b'\n' {
            break;
        }
        buf.push(byte[0]);
        if buf.len() > MAX_SECRET_LINE {
            bail!("secret handshake line exceeded {MAX_SECRET_LINE} bytes");
        }
    }
    let line = std::str::from_utf8(&buf).context("secret line was not valid UTF-8")?;
    let parsed: SecretLine =
        serde_json::from_str(line.trim()).context("invalid JSON secret handshake line")?;
    Secret::read(&parsed.secret).map_err(|e| anyhow!("invalid secret: {e}"))
}

async fn connect_unix(path: &Path) -> anyhow::Result<UnixStream> {
    paths::connect_verified_unix(path)
        .await
        .with_context(|| format!("connecting to {}", path.display()))
}

/// Marks all file descriptors >= 3 as `FD_CLOEXEC` so the detached daemon cannot inherit any
/// caller-owned descriptors (such as saved shell redirection duplicates of `stdin`/`stdout`).
///
/// Using `FD_CLOEXEC` instead of `close(2)` preserves `std::process::Command`'s internal
/// CLOEXEC exec-error pipe until `execve` succeeds, while ensuring the kernel atomically closes
/// every inherited descriptor >= 3 upon `execve`.
///
/// SAFETY: Must only use async-signal-safe operations because it is invoked inside `pre_exec`.
fn set_cloexec_inherited_fds() {
    #[cfg(target_os = "linux")]
    {
        const CLOSE_RANGE_CLOEXEC: nix::libc::c_uint = 1 << 2;
        // SAFETY: `close_range` with `CLOSE_RANGE_CLOEXEC` is a single async-signal-safe
        // Linux syscall (5.11+) that only sets `FD_CLOEXEC` on open descriptors >= 3.
        let rc = unsafe {
            nix::libc::syscall(
                nix::libc::SYS_close_range,
                3 as nix::libc::c_uint,
                nix::libc::c_uint::MAX,
                CLOSE_RANGE_CLOEXEC,
            )
        };
        if rc == 0 {
            return;
        }
    }

    // SAFETY: `getrlimit` and `fcntl(F_SETFD, FD_CLOEXEC)` are async-signal-safe (POSIX.1-2008).
    unsafe {
        let mut rl = nix::libc::rlimit {
            rlim_cur: 0,
            rlim_max: 0,
        };
        let limit = if nix::libc::getrlimit(nix::libc::RLIMIT_NOFILE, &mut rl) == 0
            && rl.rlim_cur != nix::libc::RLIM_INFINITY
            && rl.rlim_cur > 0
        {
            rl.rlim_cur.clamp(1024, 65536) as nix::libc::c_int
        } else {
            4096
        };
        for fd in 3..limit {
            let _ = nix::libc::fcntl(fd, nix::libc::F_SETFD, nix::libc::FD_CLOEXEC);
        }
    }
}

async fn ensure_local_daemon() -> anyhow::Result<UnixStream> {
    let sock = paths::daemon_socket_path();
    if let Ok(stream) = connect_unix(&sock).await {
        return Ok(stream);
    }

    // Attempt detached local daemon start via HMZ_PYTHON or `hmz` on PATH.
    let mut cmd = if let Ok(py) = std::env::var("HMZ_PYTHON")
        && !py.is_empty()
    {
        let mut c = Command::new(py);
        c.args(["-m", "hmz", "ctl", "run"]);
        c
    } else {
        let mut c = Command::new("hmz");
        c.args(["ctl", "run"]);
        c
    };
    cmd.stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    // Detach the local daemon into its own session and mark all inherited FDs >= 3 close-on-exec
    // so it outlives this stdio connector without keeping stdio pipes open.
    // SAFETY: `setsid` and `set_cloexec_inherited_fds` are async-signal-safe (POSIX.1-2008).
    unsafe {
        cmd.pre_exec(|| {
            if nix::libc::setsid() == -1 {
                return Err(std::io::Error::last_os_error());
            }
            set_cloexec_inherited_fds();
            Ok(())
        });
    }
    let _child = cmd.spawn();

    let deadline = tokio::time::Instant::now() + DAEMON_START_TIMEOUT;
    loop {
        if let Ok(stream) = connect_unix(&sock).await {
            return Ok(stream);
        }
        if tokio::time::Instant::now() >= deadline {
            bail!(
                "local daemon socket {} did not become ready within {}s",
                sock.display(),
                DAEMON_START_TIMEOUT.as_secs()
            );
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
}

async fn splice_stdio<S>(stream: S) -> anyhow::Result<()>
where
    S: AsyncRead + AsyncWrite + Unpin + Send + 'static,
{
    let mut stdout = tokio::io::stdout();
    stdout.write_all(BANNER).await?;
    stdout.flush().await?;

    let (mut sr, mut sw) = tokio::io::split(stream);
    let mut stdin = tokio::io::stdin();

    let in_to_remote = async {
        let mut buf = [0u8; 16 * 1024];
        loop {
            let n = stdin.read(&mut buf).await?;
            if n == 0 {
                break;
            }
            sw.write_all(&buf[..n]).await?;
            sw.flush().await?;
        }
        Ok::<(), std::io::Error>(())
    };

    let remote_to_out = async {
        let mut buf = [0u8; 16 * 1024];
        loop {
            let n = sr.read(&mut buf).await?;
            if n == 0 {
                break;
            }
            stdout.write_all(&buf[..n]).await?;
            stdout.flush().await?;
        }
        Ok::<(), std::io::Error>(())
    };

    tokio::select! {
        res = in_to_remote => {
            if let Err(e) = res {
                tracing::debug!("stdio stdin->remote ended: {e}");
            }
        }
        res = remote_to_out => {
            if let Err(e) = res {
                tracing::debug!("stdio remote->stdout ended: {e}");
            }
        }
    }
    Ok(())
}

async fn run_child_proxy(mut cmd: Command) -> anyhow::Result<i32> {
    let mut child = cmd
        .stdin(Stdio::inherit())
        .stdout(Stdio::inherit())
        .stderr(Stdio::inherit())
        .spawn()?;
    let status = child.wait().await?;
    Ok(status.code().unwrap_or(1))
}

async fn run_inner(
    route: Route,
    raw: &str,
    meets: impl FnOnce() -> (Vec<Arc<dyn Medium>>, IceServers),
) -> anyhow::Result<i32> {
    match route {
        Route::Unix { path: Some(p) } => {
            let stream = connect_unix(Path::new(&p)).await?;
            splice_stdio(stream).await?;
            Ok(0)
        }
        Route::Unix { path: None } => {
            let stream = ensure_local_daemon().await?;
            splice_stdio(stream).await?;
            Ok(0)
        }
        Route::Tcp { host, port } => {
            let mut stdin = tokio::io::stdin();
            let secret = read_secret_line(&mut stdin).await?;
            let tls = tokio::time::timeout(HANDSHAKE_TIMEOUT, async {
                let tcp = TcpStream::connect((host.as_str(), port))
                    .await
                    .with_context(|| format!("connecting to tcp://{host}:{port}"))?;
                let _ = tcp.set_nodelay(true);
                psk::dial(tcp, &secret).await.map_err(anyhow::Error::from)
            })
            .await
            .map_err(|_| anyhow!("TCP/TLS handshake timed out"))??;
            splice_stdio(tls).await?;
            Ok(0)
        }
        Route::P2p => {
            let mut stdin = tokio::io::stdin();
            let secret = read_secret_line(&mut stdin).await?;
            let (media, ice) = meets();
            let channel =
                p2p_racing::dial(secret.clone(), ice, Some(media), HANDSHAKE_TIMEOUT).await?;
            // The system tells a peer of tcp that this end is gone; here nothing does after it.
            let closed = channel.closed();
            let carried = async {
                let tls = tokio::time::timeout(HANDSHAKE_TIMEOUT, psk::dial(channel, &secret))
                    .await
                    .map_err(|_| anyhow!("P2P TLS-PSK handshake timed out"))??;
                splice_stdio(tls).await
            };
            let carried = until_told(carried).await;
            let _ = tokio::time::timeout(CLOSE_TIMEOUT, closed).await;
            carried?;
            Ok(0)
        }
        Route::Ssh {
            user,
            host,
            port,
            options,
        } => {
            let target = route::destination(user.as_deref(), &host)
                .ok_or_else(|| anyhow!("{raw} cannot be reached from here."))?;
            let mut cmd = Command::new("ssh");
            cmd.args([
                "-o",
                "BatchMode=yes",
                "-o",
                "ServerAliveInterval=15",
                "-o",
                "ServerAliveCountMax=3",
                "-T",
            ]);
            for (k, v) in options {
                cmd.args(["-o", &format!("{k}={v}")]);
            }
            if let Some(p) = port {
                cmd.args(["-p", &p.to_string()]);
            }
            cmd.arg(target);
            cmd.arg("hmz connector stdio");
            run_child_proxy(cmd).await
        }
        Route::Wsl { distro } => {
            let mut cmd = Command::new("wsl.exe");
            if let Some(d) = distro {
                cmd.args(["-d", &d]);
            }
            cmd.args(["--", "hmz", "connector", "stdio"]);
            run_child_proxy(cmd).await
        }
    }
}

extern "C" fn handle_sigint(_: nix::libc::c_int) {
    // SAFETY: `_exit` is async-signal-safe (POSIX.1-2008).
    unsafe {
        nix::libc::_exit(130);
    }
}

/// Where a byte is written on SIGTERM for this process to end by itself, or -1 to end it there.
static TOLD: AtomicI32 = AtomicI32::new(-1);

extern "C" fn handle_sigterm(_: nix::libc::c_int) {
    let told = TOLD.load(Ordering::Relaxed);
    let before = Errno::last_raw();
    // SAFETY: `_exit` and `write` are async-signal-safe (POSIX.1-2008); the descriptor is never
    // closed once it is there.
    unsafe {
        if told < 0 {
            nix::libc::_exit(0);
        }
        nix::libc::write(told, [0_u8].as_ptr().cast(), 1);
    }
    Errno::set_raw(before);
}

/// Carries a session until it ends, or a little longer than SIGTERM: a client closes the standard
/// input and sends one, and what it said last may be still in between.
async fn until_told(carried: impl Future<Output = anyhow::Result<()>>) -> anyhow::Result<()> {
    let (mut told, tells) = UnixStream::pair()?;
    TOLD.store(tells.into_std()?.into_raw_fd(), Ordering::Relaxed);
    tokio::pin!(carried);
    tokio::select! {
        carried = &mut carried => carried,
        _ = told.read_u8() => tokio::time::timeout(LAST_WORDS, carried).await.unwrap_or(Ok(())),
    }
}

fn install_signal_handlers() -> nix::Result<()> {
    // Preserve inherited SIG_IGN on SIGINT without opening any window where SIGINT is caught.
    let mut old: nix::libc::sigaction = unsafe { std::mem::zeroed() };
    // SAFETY: Querying SIGINT with a null new-action pointer does not alter signal disposition.
    let queried = unsafe { nix::libc::sigaction(nix::libc::SIGINT, std::ptr::null(), &mut old) };
    if queried != 0 || old.sa_sigaction != nix::libc::SIG_IGN {
        let sigint_action = SigAction::new(
            SigHandler::Handler(handle_sigint),
            SaFlags::empty(),
            SigSet::empty(),
        );
        // SAFETY: `handle_sigint` only invokes async-signal-safe `_exit(130)`.
        unsafe {
            sigaction(Signal::SIGINT, &sigint_action)?;
        }
    }

    let sigterm_action = SigAction::new(
        SigHandler::Handler(handle_sigterm),
        SaFlags::empty(),
        SigSet::empty(),
    );
    // SAFETY: `handle_sigterm` only invokes async-signal-safe `_exit(0)`.
    unsafe {
        sigaction(Signal::SIGTERM, &sigterm_action)?;
    }
    Ok(())
}

pub async fn run(route_arg: Option<&str>) -> i32 {
    run_meeting(route_arg, || {
        let ice = IceServers::with_setting(settings::read_ice_servers());
        (default_media(), ice)
    })
    .await
}

/// Runs over a route, a `p2p:` one by the media and the ICE servers it is given.
pub async fn run_meeting(
    route_arg: Option<&str>,
    meets: impl FnOnce() -> (Vec<Arc<dyn Medium>>, IceServers),
) -> i32 {
    let route = match route_arg {
        Some(raw) => match Route::parse(raw) {
            Ok(r) => r,
            Err(why) => {
                eprintln!("error: {why}");
                return 2;
            }
        },
        None => Route::Unix { path: None },
    };

    if let Err(why) = install_signal_handlers() {
        eprintln!("hmz: failed to install signal handlers: {why}");
        return 1;
    }

    match run_inner(route, route_arg.unwrap_or("unix:"), meets).await {
        Ok(code) => code,
        Err(why) => {
            eprintln!("hmz: the daemon cannot be reached: {why:#}");
            1
        }
    }
}

//! `coganchor anchor`: the ways a connection reaches this machine. Port of the `serve` half
//! of `hmz.cli.anchor` and of `hmz.coganchor.serve.listener`.
//!
//! Each connection is HTTP/2 without TLS (h2c) carrying the `coganchor.v1` gRPC services
//! ([`crate::anchor::grpc`]). `--stdio` serves one on standard input and output (which are
//! then pointed at `/dev/null`): a pipe whoever started this already trusts. `--listen`
//! serves many on a loopback port, writing `hmz internal anchor serve listening HOST PORT` to
//! standard error once bound; a port another machine may reach, and a token guarding one,
//! wait on the TLS-PSK edges of the node control, as `--peer`'s broker gave way to them.
//!
//! Interrupted from the keyboard, any of them stops what its sessions started and exits 0, as
//! the Python half's `KeyboardInterrupt` did.

use std::fs::File;
use std::io::{self, Write};
use std::net::{SocketAddr, TcpListener, ToSocketAddrs};
use std::os::fd::{AsFd, FromRawFd, IntoRawFd, OwnedFd};
use std::sync::Arc;
use std::sync::atomic::{AtomicI32, Ordering};
use std::time::Duration;

use tonic::service::Routes;

use crate::anchor::exports::py_repr;
use crate::anchor::server;
use crate::anchor::{ExportTable, grpc};
use crate::cli::{self, AnchorArgs};
use crate::exit;
use crate::log;
use crate::node::control::Start;
use crate::node::edges::{self, BoxFuture, Delivered, Wiring};

/// The hosts a listener may take: this machine alone can reach them.
const LOOPBACK_HOSTS: [&str; 3] = ["127.0.0.1", "::1", "localhost"];

/// Runs `coganchor anchor`, returning its exit status.
pub fn main(args: AnchorArgs) -> i32 {
    log::init(args.log_level.as_deref(), "warning");
    if let Some(channel) = &args.control {
        return control(&args, channel);
    }
    let token = match cli::secret(args.token.as_deref(), args.token_file.as_deref()) {
        Ok(token) => token.filter(|token| !token.is_empty()),
        Err(error) => return exit::failed(format!("cannot read the token file: {error}")),
    };
    // On standard input and output the pipe is the trust, so a token given there (as a
    // `local` target's road gives one) asks nothing more; a listener cannot check one
    // without the TLS-PSK the node control brings.
    if token.is_some() && !args.stdio {
        log::say("--token is not served on --listen: its connections are loopback alone");
        return exit::USAGE;
    }
    let exports = match ExportTable::parse(&args.exports) {
        Ok(table) => Arc::new(table),
        Err(message) => {
            log::say(message);
            return exit::USAGE;
        }
    };
    // Asked now, while this is the only thread (see `server::fences`).
    let routes = grpc::services(exports, server::fences());
    stop_on_interrupt();
    let runtime = match tokio::runtime::Builder::new_multi_thread()
        .enable_all()
        .build()
    {
        Ok(runtime) => runtime,
        Err(error) => return exit::failed(error),
    };

    if args.stdio {
        let (reader, writer) = match stdio() {
            Ok(pair) => pair,
            Err(error) => return exit::failed(error),
        };
        let wire = tokio::io::join(
            tokio::fs::File::from_std(reader),
            tokio::fs::File::from_std(writer),
        );
        if let Err(error) = runtime.block_on(grpc::serve_connection(wire, routes)) {
            tracing::warn!("connection dropped: {error}");
        }
        // Before this process goes: nothing it started outlives the connection.
        server::close_all();
        return 0;
    }

    let said = args.listen.as_deref().unwrap_or_default();
    let Some((host, port)) = listen_on(said, "127.0.0.1") else {
        log::say(format!(
            "malformed listen address {}; expected [HOST:]PORT",
            py_repr(said)
        ));
        return exit::USAGE;
    };
    if !LOOPBACK_HOSTS.contains(&host.as_str()) {
        log::say("cannot listen on a non-loopback address");
        return exit::USAGE;
    }
    let listener = match bind(&host, port) {
        Ok(listener) => listener,
        Err(error) => {
            return exit::failed(format!(
                "cannot listen on {host}:{port}: {}",
                strerror(&error)
            ));
        }
    };
    runtime.block_on(serve_forever(listener, routes))
}

/// The connection's two halves on what were standard input and output. Both are duplicated away
/// and fds 0 and 1 pointed at `/dev/null`, so a stray write from this process or a child it
/// starts cannot corrupt the protocol stream; fd 2 keeps carrying the log.
fn stdio() -> io::Result<(File, File)> {
    let (reader, writer) = stdio_fds()?;
    Ok((File::from(reader), File::from(writer)))
}

/// What were standard input and output, duplicated away, fds 0 and 1 then pointing at
/// `/dev/null`.
pub(crate) fn stdio_fds() -> io::Result<(OwnedFd, OwnedFd)> {
    // Close-on-exec, as Python's `os.dup` makes them: a command started here must not hold
    // the protocol pipe open, or the client would never see it end.
    let reader = dup_cloexec(&io::stdin())?;
    let writer = dup_cloexec(&io::stdout())?;
    let null = File::options().read(true).write(true).open("/dev/null")?;
    let null = OwnedFd::from(null);
    nix::unistd::dup2_stdin(&null)?;
    nix::unistd::dup2_stdout(&null)?;
    Ok((reader, writer))
}

/// `coganchor anchor --control stdio|tcp:[HOST:]PORT`: a node the controller drives
/// (protocol/coganchor/coganchor.md §3.4), serving the exports it is started with or, without
/// any, those its control channel names.
fn control(args: &AnchorArgs, control: &str) -> i32 {
    let exports = if args.exports.is_empty() {
        None
    } else {
        match ExportTable::parse(&args.exports) {
            Ok(table) => Some(Arc::new(table)),
            Err(message) => {
                log::say(message);
                return exit::USAGE;
            }
        }
    };
    let tcp = match control {
        "stdio" => None,
        spec => match spec
            .strip_prefix("tcp:")
            .and_then(|at| listen_on(at, "127.0.0.1"))
        {
            Some(at) => Some(at),
            None => {
                log::say(format!(
                    "malformed --control {}; expected stdio or tcp:[HOST:]PORT",
                    py_repr(spec)
                ));
                return exit::USAGE;
            }
        },
    };
    let wiring = Wiring {
        psk: edges::unbuilt_psk(),
        p2p: None,
        deliver: Arc::new(serve_edge),
    };
    let Some((host, port)) = tcp else {
        let channel = match stdio_fds() {
            Ok(channel) => channel,
            Err(error) => return exit::failed(error),
        };
        // Asked now, while this is the only thread (see `server::fences`).
        let start = Start {
            kind: edges::Role::Anchor,
            exports,
            about: crate::node::control::about(),
            ops: None,
        };
        stop_on_interrupt();
        return crate::node::control::main(start, wiring, channel, true);
    };
    let Some(secret) = first_line_secret() else {
        return exit::failed("the first line of standard input is not {\"secret\": <text>}");
    };
    let listener = match bind(&host, port) {
        Ok(listener) => listener,
        Err(error) => {
            return exit::failed(format!(
                "cannot listen on {host}:{port}: {}",
                strerror(&error)
            ));
        }
    };
    let start = Start {
        kind: edges::Role::Anchor,
        exports,
        about: crate::node::control::about(),
        ops: None,
    };
    if let Ok(bound) = listener.local_addr() {
        let mut err = io::stderr().lock();
        let _ = writeln!(
            err,
            "hmz internal anchor serve listening {} {}",
            bound.ip(),
            bound.port()
        );
        let _ = err.flush();
    }
    stop_on_interrupt();
    crate::node::control::serve_tcp(start, wiring, listener, secret)
}

/// The text of the first line of standard input where it is `{"secret": <text>}`, standard
/// input then closed (pointed at `/dev/null`).
fn first_line_secret() -> Option<String> {
    let mut line = Vec::new();
    let mut byte = [0u8; 1];
    let mut stdin = io::stdin().lock();
    while io::Read::read(&mut stdin, &mut byte).ok()? == 1 && byte[0] != b'\n' {
        line.push(byte[0]);
    }
    drop(stdin);
    if let Ok(null) = File::open("/dev/null") {
        let _ = nix::unistd::dup2_stdin(OwnedFd::from(null));
    }
    match serde_json::from_slice::<serde_json::Value>(&line).ok()? {
        serde_json::Value::Object(said) if said.len() == 1 => {
            said.get("secret")?.as_str().map(str::to_owned)
        }
        _ => None,
    }
}

/// Serves one established edge: HTTP/2, gRPC and S3 over its carrier (`node::http::serve_h2`).
/// Until it is wired in, the edge's `ready` is dropped unsent, so no edge comes up.
fn serve_edge(edge: Delivered) -> BoxFuture<()> {
    Box::pin(async move {
        tracing::warn!(
            "edge {} established by {}, but this build has no HTTP/2 router to serve it",
            edge.edge,
            edge.way.name()
        );
    })
}

fn dup_cloexec(fd: &impl AsFd) -> io::Result<OwnedFd> {
    Ok(
        nix::fcntl::fcntl(fd, nix::fcntl::FcntlArg::F_DUPFD_CLOEXEC(3))
            .map(|raw| unsafe { OwnedFd::from_raw_fd(raw) })?,
    )
}

/// Reads `[HOST:]PORT`: split at the last `:`, brackets stripped, `default` where no host is
/// named. `None` unless the port is digits within range.
pub(crate) fn listen_on(spec: &str, default: &str) -> Option<(String, u16)> {
    let (host, port) = spec.rsplit_once(':').unwrap_or((default, spec));
    let host = host.trim_matches(|c| c == '[' || c == ']');
    let host = if host.is_empty() { default } else { host };
    if port.is_empty() || !port.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    let port: u16 = port.parse().ok()?;
    Some((host.to_owned(), port))
}

/// A listening socket on `host:port`, IPv6 where the host has a `:` in it, IPv4 otherwise;
/// the address is reused (the standard library sets `SO_REUSEADDR` on Unix).
fn bind(host: &str, port: u16) -> io::Result<TcpListener> {
    let six = host.contains(':');
    let mut last = None;
    for address in (host, port).to_socket_addrs()? {
        if address.is_ipv6() != six {
            continue;
        }
        match TcpListener::bind(address) {
            Ok(listener) => return Ok(listener),
            Err(error) => last = Some(error),
        }
    }
    Err(last.unwrap_or_else(|| io::Error::from_raw_os_error(libc::EADDRNOTAVAIL)))
}

/// An error's message as `OSError.strerror` gives it, without Rust's decorations.
fn strerror(error: &io::Error) -> String {
    let full = error.to_string();
    let full = full
        .strip_prefix("failed to lookup address information: ")
        .unwrap_or(&full);
    match full.rfind(" (os error ") {
        Some(cut) => full[..cut].to_owned(),
        None => full.to_owned(),
    }
}

/// Serves every connection to the listener, each on a task of its own, until interrupted.
async fn serve_forever(listener: TcpListener, routes: Routes) -> i32 {
    let bound: SocketAddr = match listener.local_addr() {
        Ok(bound) => bound,
        Err(error) => return exit::failed(error),
    };
    let listener = match listener
        .set_nonblocking(true)
        .and_then(|()| tokio::net::TcpListener::from_std(listener))
    {
        Ok(listener) => listener,
        Err(error) => return exit::failed(error),
    };
    // Not a message but a handshake: whoever started this reads the port it landed on off
    // this line, a port of 0 having been the way to ask for any free one.
    {
        let mut err = io::stderr().lock();
        let _ = writeln!(
            err,
            "hmz internal anchor serve listening {} {}",
            bound.ip(),
            bound.port()
        );
        let _ = err.flush();
    }
    loop {
        let (stream, peer) = match listener.accept().await {
            Ok(accepted) => accepted,
            Err(error) => {
                // Out of descriptors, say, which accepting again at once would only spin on.
                tracing::warn!("accept failed: {error}");
                tokio::time::sleep(Duration::from_millis(100)).await;
                continue;
            }
        };
        let routes = routes.clone();
        tokio::spawn(async move {
            tracing::info!("connection from {peer}");
            if let Err(error) = grpc::serve_connection(stream, routes).await {
                tracing::warn!("connection from {peer} dropped: {error}");
            }
            tracing::info!("connection from {peer} closed");
        });
    }
}

/// The write end of the pipe the `SIGINT` handler wakes [`stop_on_interrupt`]'s thread with.
static INTERRUPTED: AtomicI32 = AtomicI32::new(-1);

extern "C" fn interrupted(_: libc::c_int) {
    let fd = INTERRUPTED.load(Ordering::Relaxed);
    if fd >= 0 {
        // Only async-signal-safe calls here: one byte down a pipe.
        unsafe { libc::write(fd, b"!".as_ptr().cast(), 1) };
    }
}

/// On `SIGINT`, shuts down every session's sinks (killing the commands they started) and
/// exits 0. A handler rather than a blocked signal, so that children do not inherit a mask.
fn stop_on_interrupt() {
    let Ok((read, write)) = nix::unistd::pipe() else {
        return;
    };
    for fd in [&read, &write] {
        let _ = nix::fcntl::fcntl(
            fd,
            nix::fcntl::FcntlArg::F_SETFD(nix::fcntl::FdFlag::FD_CLOEXEC),
        );
    }
    // The pipe outlives the handler: neither end is ever closed.
    INTERRUPTED.store(write.into_raw_fd(), Ordering::Relaxed);
    let action = nix::sys::signal::SigAction::new(
        nix::sys::signal::SigHandler::Handler(interrupted),
        nix::sys::signal::SaFlags::SA_RESTART,
        nix::sys::signal::SigSet::empty(),
    );
    let _ = unsafe { nix::sys::signal::sigaction(nix::sys::signal::Signal::SIGINT, &action) };
    std::thread::spawn(move || {
        let mut byte = [0u8; 1];
        let mut file = File::from(read);
        if io::Read::read(&mut file, &mut byte).is_ok_and(|n| n == 1) {
            server::close_all();
            crate::node::edges::release_all_sockets();
            std::process::exit(0);
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn listen_addresses() {
        assert_eq!(
            listen_on("8080", "127.0.0.1"),
            Some(("127.0.0.1".into(), 8080))
        );
        assert_eq!(
            listen_on("0.0.0.0:0", "127.0.0.1"),
            Some(("0.0.0.0".into(), 0))
        );
        assert_eq!(listen_on("[::1]:22", "127.0.0.1"), Some(("::1".into(), 22)));
        assert_eq!(listen_on(":9", "127.0.0.1"), Some(("127.0.0.1".into(), 9)));
        assert_eq!(listen_on("h:65536", "x"), None);
        assert_eq!(listen_on("h:", "x"), None);
        assert_eq!(listen_on("h:-1", "x"), None);
        assert_eq!(listen_on("h:+1", "x"), None);
    }

    #[test]
    fn binds_loopback_by_family() {
        let four = bind("localhost", 0).unwrap();
        assert!(four.local_addr().unwrap().is_ipv4());
        assert!(bind("no-such-host.invalid", 0).is_err());
    }
}

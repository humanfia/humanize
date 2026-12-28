//! `coganchor anchor --control stdio|tcp:[HOST:]PORT`: a node of role `anchor` (or `relay`)
//! the controller drives.
//!
//! `stdio` serves one control channel on standard input and output (which are then pointed at
//! `/dev/null`): a pipe whoever started this already trusts. `tcp:` serves one per connection,
//! inside TLS-PSK under the secret of the first line of standard input. `--listen unix:PATH` is
//! the user's shared anchor of this machine, held apart from its starter
//! ([`crate::node::daemon`]). The operations of each channel are an [`AnchorOps`] of its own;
//! every edge whose server side this anchor is carries HTTP/2, gRPC ([`crate::anchor::grpc`])
//! beside S3 ([`crate::anchor::s3`]), over the exports of the scope each request names.
//!
//! Interrupted from the keyboard, it stops what its channels and edges started and exits 0.

use std::fs::File;
use std::io::{self, Write};
use std::net::{TcpListener, ToSocketAddrs};
use std::os::fd::{AsFd, FromRawFd, IntoRawFd, OwnedFd};
use std::sync::Arc;
use std::sync::atomic::{AtomicI32, Ordering};

use crate::anchor::exports::py_repr;
use crate::anchor::{ExportTable, grpc, s3, server};
use crate::cli::AnchorArgs;
use crate::exit;
use crate::fence::Able;
use crate::log;
use crate::node::control::{Many, Ops, Start};
use crate::node::edges::{self, BoxFuture, Delivered, Side, Wiring};
use crate::node::ops::AnchorOps;
use crate::node::wiring;

/// Runs `coganchor anchor`, returning its exit status.
pub fn main(args: AnchorArgs) -> i32 {
    log::init(args.log_level.as_deref(), "warning");
    match (&args.control, &args.listen) {
        (Some(spec), None) => control(&args, spec),
        (None, Some(listen)) => shared(&args, listen),
        // clap holds to exactly one of the two.
        _ => exit::USAGE,
    }
}

/// `coganchor anchor --listen unix:PATH`: the user's shared anchor of this machine.
fn shared(args: &AnchorArgs, listen: &str) -> i32 {
    let socket = match crate::node::daemon::socket_of(listen) {
        Ok(socket) => socket,
        Err(status) => return status,
    };
    let idle = match crate::node::daemon::idle_of(args.idle) {
        Ok(idle) => idle,
        Err(status) => return status,
    };
    let Some(record) = args.record.clone() else {
        // clap holds --listen to a --record.
        return exit::USAGE;
    };
    let exports = match given_exports(args) {
        Ok(exports) => exports,
        Err(status) => return status,
    };
    let daemon = crate::node::daemon::Daemon {
        socket,
        record,
        idle,
    };
    daemon.run(move || {
        // Asked now, while this is the only thread (see `server::fences`).
        let able = server::fences();
        let start = Start {
            kind: edges::Role::Anchor,
            exports,
            about: anchor_about(),
            ops: None,
        };
        Ok(crate::node::daemon::Hosted {
            many: Many::new(start, anchor_wiring(able), Arc::new(fresh_ops)),
            stop: Box::new(|many: &Many| {
                many.end_all();
                server::close_all();
            }),
            reaps: false,
            greeted: false,
        })
    })
}

/// The exports given as `--export`, which then are all every channel serves; `None` where
/// none are, and `Err` with the exit status where they are malformed.
pub(crate) fn given_exports(args: &AnchorArgs) -> Result<Option<Arc<ExportTable>>, i32> {
    if args.exports.is_empty() {
        return Ok(None);
    }
    match ExportTable::parse(&args.exports) {
        Ok(table) => Ok(Some(Arc::new(table))),
        Err(message) => {
            log::say(message);
            Err(exit::USAGE)
        }
    }
}

/// What an anchor is wired with: TLS-PSK, p2p, and its edges served over its exports. `able`
/// is asked while this is the only thread (see `server::fences`).
pub(crate) fn anchor_wiring(able: Able) -> Wiring {
    Wiring {
        psk: wiring::psk(),
        p2p: Some(wiring::p2p()),
        deliver: Arc::new(move |edge| serve_edge(edge, able)),
    }
}

/// What an anchor or the shared cog says of itself in `node.hello`:
/// [`crate::node::control::about`] and the digest of the build it runs
/// ([`crate::transport::ship::own`]).
pub(crate) fn anchor_about() -> serde_json::Value {
    let mut about = crate::node::control::about();
    if let Ok(digest) = crate::transport::ship::own() {
        about["digest"] = serde_json::Value::from(digest);
    }
    about
}

/// The operations of one more control channel.
pub(crate) fn fresh_ops() -> Arc<dyn Ops> {
    Arc::new(AnchorOps::new())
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

/// `coganchor anchor --control stdio|tcp:[HOST:]PORT`: a node the controller drives, serving the
/// exports it is started with or, without
/// any, those each scope its control channels open names.
fn control(args: &AnchorArgs, control: &str) -> i32 {
    let exports = match given_exports(args) {
        Ok(exports) => exports,
        Err(status) => return status,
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
    // Asked now, while this is the only thread (see `server::fences`).
    let able = server::fences();
    let wiring = anchor_wiring(able);
    let Some((host, port)) = tcp else {
        let channel = match stdio_fds() {
            Ok(channel) => channel,
            Err(error) => return exit::failed(error),
        };
        let start = Start {
            kind: edges::Role::Anchor,
            exports,
            about: anchor_about(),
            ops: Some(fresh_ops()),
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
        about: anchor_about(),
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
    let many = Many::new(start, wiring, Arc::new(fresh_ops));
    crate::node::control::serve_tcp(many, listener, secret)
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

/// Serves one established edge whose server side this anchor is: HTTP/2, each request by
/// gRPC and S3 over the exports of the scope its authority names
/// (`node::http::serve_scoped`), `ready` sent as it starts. An anchor is never an edge's
/// client side: such an edge is closed at once.
fn serve_edge(edge: Delivered, able: Able) -> BoxFuture<()> {
    Box::pin(async move {
        if edge.side != Side::Server {
            tracing::warn!("edge {}: an anchor serves edges, it opens none", edge.edge);
            return;
        }
        let _ = edge.ready.send(());
        let served = crate::node::http::serve_scoped(
            edge.carrier,
            edge.scopes,
            move |exports: Option<Arc<ExportTable>>| match exports {
                Some(exports) => (
                    grpc::services(Arc::clone(&exports), able).prepare(),
                    Some(s3::service(ExportTable::clone(&exports))),
                ),
                None => (grpc::cog_services(None, able).prepare(), None),
            },
        )
        .await;
        if let Err(error) = served {
            tracing::info!("edge {} ended: {error}", edge.edge);
        }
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
            crate::killing::finish();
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

//! `coganchor anchor`: the three ways a session reaches this machine. Port of the `serve`
//! half of `hmz.cli.anchor` and of `hmz.coganchor.serve.listener`. [Unit 1]
//!
//! `--stdio` serves one session on standard input and output (which are then pointed at
//! `/dev/null`); `--listen` serves many, writing `hmz internal anchor serve listening HOST
//! PORT` to standard error once bound, and refusing a non-loopback address without a token;
//! `--peer` meets one through a broker. Standard input and output are a pipe whoever started
//! this already trusts, and carry the token as it is.
//!
//! TODO(coganchor controller, unit 10): `--listen` and `--peer` are refused for now. The
//! certificate-and-HMAC TLS they were served in is gone, and a node's network edges are
//! TLS-PSK ([`crate::net::psk`]) carrying HTTP/2, which `node::edges` sets up.
//!
//! Interrupted from the keyboard, any of them stops what its sessions started and exits 0, as
//! the Python half's `KeyboardInterrupt` did.

use std::fs::File;
use std::io;
use std::os::fd::{AsFd, FromRawFd, IntoRawFd, OwnedFd};
use std::sync::Arc;
use std::sync::atomic::{AtomicI32, Ordering};

use crate::anchor::ExportTable;
use crate::anchor::exports::py_repr;
use crate::anchor::server::{self, Server};
use crate::broker::Meeting;
use crate::cli::{self, AnchorArgs};
use crate::exit;
use crate::log;
use crate::proto::Channel;

/// The hosts a listener may take without a token: this machine alone can reach them.
const LOOPBACK_HOSTS: [&str; 3] = ["127.0.0.1", "::1", "localhost"];

/// Runs `coganchor anchor`, returning its exit status.
pub fn main(args: AnchorArgs) -> i32 {
    log::init(args.log_level.as_deref(), "warning");
    if args.peer.is_some() && (args.token.is_some() || args.token_file.is_some()) {
        log::say("--token cannot be given with --peer, whose ticket is the secret");
        return exit::USAGE;
    }
    let token = match cli::secret(args.token.as_deref(), args.token_file.as_deref()) {
        // An empty one is none: a non-loopback listener refuses it below, and a loopback one
        // asks nobody for anything.
        Ok(token) => token.filter(|token| !token.is_empty()),
        Err(error) => return exit::failed(format!("cannot read the token file: {error}")),
    };
    let exports = match ExportTable::parse(&args.exports) {
        Ok(table) => Arc::new(table),
        Err(message) => {
            log::say(message);
            return exit::USAGE;
        }
    };
    // Asked now, while this is the only thread (see `server::fences`).
    server::fences();
    stop_on_interrupt();

    if let Some(peer) = &args.peer {
        if let Err(message) = Meeting::parse(peer) {
            log::say(message);
            return exit::USAGE;
        }
        // TODO(unit 10): a node meets another over its edges, in TLS-PSK.
        return exit::failed("--peer is not served any more: a node's edges carry its links");
    }

    if args.stdio {
        let channel = match stdio() {
            Ok(channel) => Arc::new(channel),
            Err(error) => return exit::failed(error),
        };
        Server::new(channel, exports, token).run();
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
    if !LOOPBACK_HOSTS.contains(&host.as_str()) && token.is_none() {
        log::say("cannot listen on a non-loopback address without --token");
        return exit::USAGE;
    }
    // TODO(unit 10): a node listens for its edges, in TLS-PSK.
    exit::failed(format!(
        "cannot listen on {host}:{port}: a node's edges carry its links now"
    ))
}

/// The session's channel on what were standard input and output. Both are duplicated away
/// and fds 0 and 1 pointed at `/dev/null`, so a stray write from this process or a child it
/// starts cannot corrupt the protocol stream; fd 2 keeps carrying the log.
fn stdio() -> io::Result<Channel> {
    // Close-on-exec, as Python's `os.dup` makes them: a command started here must not hold
    // the protocol pipe open, or the client would never see it end.
    let reader = dup_cloexec(&io::stdin())?;
    let writer = dup_cloexec(&io::stdout())?;
    let null = File::options().read(true).write(true).open("/dev/null")?;
    let null = OwnedFd::from(null);
    nix::unistd::dup2_stdin(&null)?;
    nix::unistd::dup2_stdout(&null)?;
    Ok(Channel::new(
        Box::new(File::from(reader)),
        Box::new(File::from(writer)),
    ))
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
}

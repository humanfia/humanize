//! The daemon itself: its sockets, its record, and how it comes and goes.

use std::fs;
use std::io::ErrorKind;
use std::os::unix::fs::PermissionsExt;
use std::path::Path;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};

use anyhow::{Context, bail};
use futures_util::future::join_all;
use serde_json::json;
use tokio::net::{UnixListener, UnixSocket, UnixStream};
use tokio::signal::unix::{Signal, SignalKind, signal};

use crate::api::{BEGUN, DaemonApp};
use crate::flow::Workers;
use crate::going::Going;
use crate::hosts;
use crate::ingress;
use crate::lifecycle::{self, Idle, Log, signals};
use crate::places::{FileLock, Places, atomic_write, reached};
use crate::plugins::drivers::Drivers;
use crate::rpc::PROTOCOL_VERSION;
use crate::run::asked;
use crate::session::{Carried, Sessions};
use crate::store::secrets;

/// How long a socket that gives no connection, as for want of descriptors, is let be.
pub const TICK: Duration = Duration::from_millis(100);

/// How many may wait to be taken in: as many as the system lets.
const WAITING: u32 = i32::MAX as u32;

/// How long the calls still being carried out as the daemon stops are given to be given up, and the
/// drivers it asked to end. An env driver that takes longer goes on with that for nobody; one of a
/// harness is killed.
pub const STOPPING: Duration = Duration::from_secs(5);

/// How long the hosts that were to close are given to take that in. One that hears nothing is left
/// to run, as is one that heeds nothing.
const TELLING: Duration = Duration::from_secs(2);

/// How long the lock of a daemon that has gone may stay held, and how often it is tried.
const LEFT: Duration = Duration::from_secs(2);
const LOOKED: Duration = Duration::from_millis(10);

/// How long a daemon that is there and serves nobody is waited for: one about to, or one that is
/// going, which may give the worker of a flow a while first. Elsewhere than on Linux another
/// program may have its number by now, and be waited for in its place.
const GOING: Duration = Duration::from_secs(if cfg!(target_os = "linux") { 30 } else { 8 });

/// Serves this machine until it is told to stop, or, where not `kept`, until nobody is left, and
/// gives the status to end with. `ready` is called once it listens and has taken on the runners
/// left running.
pub async fn serves(kept: bool, ready: impl FnOnce(&Places)) -> anyhow::Result<u8> {
    let mut terminated = Some(signal(SignalKind::terminate())?);
    let interrupts = !signals::ignores_interrupts();
    let mut interrupted = interrupts
        .then(|| signal(SignalKind::interrupt()))
        .transpose()?;
    // Taken and let be, rather than ignored: what this starts would be left ignoring them too.
    let _hangups = signal(SignalKind::hangup())?;
    if let Some(how) = signals::told() {
        return Ok(signals::status(how));
    }

    let places = Places::resolve()?;
    places.ensure_dirs()?;
    let _lock = tokio::select! {
        biased;
        () = comes(&mut terminated) => return Ok(0),
        () = comes(&mut interrupted) => return Ok(signals::status(libc::SIGINT)),
        lock = alone(&places) => lock?,
    };
    let bound = Bound::new(&places);
    // Those of the flow workers of an earlier release that was killed: this has none.
    for one in hosts::sockets_left(&places.machine, hosts::DAEMON) {
        let _ = fs::remove_file(one);
    }
    let own = bound.binds(&places.daemon_sock())?;
    let untrusted = bound.binds(&places.ingress_sock())?;
    let record = json!({
        "pid": std::process::id(), "started": secrets::utc_stamp(),
        "kind": "daemon", "protocol": PROTOCOL_VERSION,
    });
    let record = serde_json::to_string_pretty(&record)? + "\n";
    atomic_write(&places.daemon_json(), record.as_bytes(), 0o600)?;
    // Only now can anyone connect: whoever does finds the record. A record with nobody to connect
    // to, of a daemon killed here, is of none that runs, and the next one clears it away.
    let (untrusted, own) = (untrusted.listen(WAITING)?, own.listen(WAITING)?);

    let app = DaemonApp::new(places.clone());
    crate::plugins::own::ahead(&places);
    for begins in BEGUN {
        begins(&app);
    }
    tokio::spawn(lifecycle::retouches(vec![
        places.machine.clone(),
        places.daemon_sock(),
        places.ingress_sock(),
        places.daemon_json(),
        places.daemon_lock(),
        places.daemon_log(),
    ]));
    let served = AtomicBool::new(false);
    let (mut cut_short, mut patience) = (false, STOPPING);
    let status = {
        let adopts = async {
            app.hosts.adopted().await;
            served.store(true, Ordering::Relaxed);
            ready(&places);
        };
        let idle = (!kept).then(Idle::default);
        tokio::select! {
            ((), ()) = async { tokio::join!(adopts, takes(&app, own, idle)) } => {
                // What there was to wait for has been, with a client served all the while.
                patience = Duration::ZERO;
                0
            }
            () = ingress::takes(app.clone(), untrusted) => 0,
            () = comes(&mut terminated) => 0,
            () = comes(&mut interrupted) => {
                cut_short = true;
                match served.load(Ordering::Relaxed) {
                    true => 0,
                    false => signals::status(libc::SIGINT),
                }
            }
        }
    };
    if cut_short {
        // Another is somebody at a terminal cutting the stopping short. One after a terminate is
        // let be: the files are to go with the daemon.
        tokio::spawn(async move {
            comes(&mut interrupted).await;
            std::process::exit(0);
        });
    }
    // The sessions first: a client is to lose its connection, and come back to what it was
    // attached to, not to hear that its host has gone.
    app.sessions.closes();
    app.part::<crate::aichan::Links>().closes();
    let closing = app.hosts.release_all();
    // What a call runs ends with it, and what it was making is taken away. The worker of a flow is
    // given longer, which nothing would end once this is gone.
    let (workers, going) = (app.part::<Workers>(), app.part::<Going>());
    going.stops();
    let harnesses = app.part::<Drivers>();
    let gone = async { tokio::join!(going.ended(), asked::closes(&app)) };
    let told = closing.iter().map(|one| one.hears_to_close());
    let told = tokio::time::timeout(TELLING, join_all(told));
    let _ = tokio::join!(
        workers.end(),
        harnesses.close_within(STOPPING),
        tokio::time::timeout(patience, gone),
        told
    );
    let _ = tokio::task::spawn_blocking(move || app.part::<Log>().closes()).await;
    Ok(status)
}

/// Takes the one daemon of this machine, refused at once where another serves and its record says
/// so. One that is there and does not yet, or no longer, is waited for, as whoever had this one
/// started has nobody else to ask, and finds that one by its record. The lock of
/// one that has gone is held by what it was starting, until that is exec'd: waited for a while
/// from when somebody last said it was theirs.
async fn alone(places: &Places) -> anyhow::Result<FileLock> {
    let since = Instant::now();
    let mut owned = since;
    let at = places.daemon_lock();
    loop {
        if let Some(lock) = FileLock::try_exclusive(&at)? {
            lock.owns();
            return Ok(lock);
        }
        // Elsewhere than on Linux its record is all there is.
        let pid = match cfg!(target_os = "linux") {
            true => FileLock::owner(&at),
            false => recorded(places)
                .map(|one| one.pid)
                .filter(|pid| is_there(*pid)),
        };
        let is_over = match pid {
            Some(one) => {
                owned = Instant::now();
                let is_it = recorded(places).is_some_and(|who| who.pid == one);
                let serves = is_it && is_served(places).await;
                serves || since.elapsed() > GOING
            }
            None => owned.elapsed() > LEFT,
        };
        if is_over {
            let pid = pid.map_or("None".to_owned(), |pid| pid.to_string());
            bail!("a daemon is already running (pid {pid})");
        }
        tokio::time::sleep(LOOKED).await;
    }
}

/// A daemon as its record has it. One given the pid of another before it started at another time.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Recorded {
    pub pid: i32,
    started: String,
}

/// Who the last daemon that wrote its record was.
pub fn recorded(places: &Places) -> Option<Recorded> {
    let said = hosts::recorded(&places.daemon_json());
    let pid = i32::try_from(said["pid"].as_i64()?).ok();
    Some(Recorded {
        pid: pid.filter(|pid| *pid > 0)?,
        started: said["started"].as_str().unwrap_or("").to_owned(),
    })
}

fn is_there(pid: i32) -> bool {
    let asked = nix::sys::signal::kill(nix::unistd::Pid::from_raw(pid), None);
    asked != Err(nix::errno::Errno::ESRCH)
}

/// Connects to whoever listens where a client looks for the daemon.
pub async fn connects(places: &Places) -> std::io::Result<UnixStream> {
    let at = reached(&places.daemon_sock())?;
    UnixStream::connect(&at.at).await
}

/// Whether anybody listens there.
async fn is_served(places: &Places) -> bool {
    match connects(places).await {
        Ok(_) => true,
        // One with more clients than it has taken in yet refuses in another way.
        Err(why) => !matches!(
            why.kind(),
            ErrorKind::NotFound | ErrorKind::ConnectionRefused
        ),
    }
}

/// Waits for a signal: for ever where it is not listened for.
async fn comes(signal: &mut Option<Signal>) {
    match signal {
        Some(signal) => {
            signal.recv().await;
        }
        None => std::future::pending().await,
    }
}

/// The files a daemon that runs has, taken away as it goes.
struct Bound(Places);

impl Bound {
    fn new(places: &Places) -> Self {
        let bound = Self(places.clone());
        bound.clears();
        bound
    }

    /// A socket at its path, which refuses whoever connects until it listens.
    fn binds(&self, at: &Path) -> anyhow::Result<UnixSocket> {
        let bind = || {
            let socket = UnixSocket::new_stream()?;
            socket.bind(&reached(at)?.at)?;
            std::io::Result::Ok(socket)
        };
        let socket = bind().with_context(|| format!("bind {}", at.display()))?;
        fs::set_permissions(at, fs::Permissions::from_mode(0o600))?;
        Ok(socket)
    }

    fn clears(&self) {
        for one in [
            self.0.daemon_sock(),
            self.0.ingress_sock(),
            self.0.daemon_json(),
        ] {
            let _ = fs::remove_file(one);
        }
    }
}

impl Drop for Bound {
    fn drop(&mut self) {
        self.clears();
    }
}

/// Whose process is at the other end of a connection.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Whose {
    Ours,
    Others,
    /// Nobody can tell any more: macOS does not say it of one that has closed its end.
    Gone,
}

/// Whether this user's own process is at the other end of a socket.
pub fn is_own(stream: &UnixStream) -> std::io::Result<bool> {
    let peer = stream.peer_cred()?.uid();
    #[cfg(test)]
    let peer = strangers::OTHER.get().unwrap_or(peer);
    Ok(peer == nix::unistd::getuid().as_raw())
}

/// Whose a connection is, as the system says it.
pub fn whose(stream: &UnixStream) -> Whose {
    match is_own(stream) {
        Ok(true) => Whose::Ours,
        Err(why) if why.raw_os_error() == Some(libc::ENOTCONN) => Whose::Gone,
        _ => Whose::Others,
    }
}

/// Whether a connection is of this user's own process. One of another's is logged.
pub fn is_ours(stream: &UnixStream, log: &Log) -> bool {
    let whose = whose(stream);
    if whose == Whose::Others {
        log.turns_away();
    }
    whose == Whose::Ours
}

/// Takes the clients of this machine, until the daemon has nothing left to stay for.
async fn takes(app: &Arc<DaemonApp>, listener: UnixListener, mut idle: Option<Idle>) {
    let log = app.part::<Log>();
    let admits = |stream: UnixStream| {
        if is_ours(&stream, &log) {
            Sessions::admit(app, stream.into_split(), Carried::local(), || true);
        }
    };
    loop {
        let goes = async {
            match &mut idle {
                Some(idle) => idle.comes(app, lifecycle::later_installed).await,
                None => std::future::pending().await,
            }
        };
        tokio::select! {
            biased;
            taken = listener.accept() => match taken {
                Ok((stream, _)) => admits(stream),
                Err(_) => tokio::time::sleep(TICK).await,
            },
            // A client that came as it looked is served, rather than dropped with the socket.
            () = goes => match waiting(&listener) {
                Some(stream) => admits(stream),
                None => return,
            },
        }
    }
}

/// A client whose connection is there already, if any: asked of the system itself, which knows
/// of one before the runtime does.
fn waiting(listener: &UnixListener) -> Option<UnixStream> {
    use std::os::fd::AsFd;
    let own = listener.as_fd().try_clone_to_owned().ok()?;
    let (stream, _) = std::os::unix::net::UnixListener::from(own).accept().ok()?;
    stream.set_nonblocking(true).ok()?;
    UnixStream::from_std(stream).ok()
}

/// Another user, which no test has a process of.
#[cfg(test)]
pub mod strangers {
    use std::cell::Cell;
    use std::path::Path;
    use std::time::Duration;

    use serde_json::json;
    use tokio::io::{AsyncReadExt as _, AsyncWriteExt as _};
    use tokio::net::UnixStream;

    thread_local! {
        /// Whose every process that this thread has a socket to is, where not whoever's it is.
        pub(super) static OTHER: Cell<Option<u32>> = const { Cell::new(None) };
    }

    /// Has every process this thread has a socket to be another user's, for as long as it is held.
    pub struct Strangers;

    impl Strangers {
        pub fn all() -> Self {
            OTHER.set(Some(nix::unistd::getuid().as_raw() + 1));
            Self
        }
    }

    impl Drop for Strangers {
        fn drop(&mut self) {
            OTHER.set(None);
        }
    }

    /// Whether a client that greets what listens there is answered, rather than closed.
    pub async fn is_answered(at: &Path) -> bool {
        let mut client = UnixStream::connect(at).await.unwrap();
        let hello = json!({
            "jsonrpc": "2.0", "id": 1, "method": "session.hello", "params": {
                "protocol": crate::rpc::PROTOCOL_VERSION, "client": {"name": "", "kind": "cli"},
            },
        });
        // One closed already is not written to.
        let _ = client.write_all(format!("{hello}\n").as_bytes()).await;
        let mut heard = [0; 1];
        let read = client.read(&mut heard);
        let read = tokio::time::timeout(Duration::from_secs(20), read).await;
        read.expect("it is answered or closed").unwrap_or(0) == 1
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// REQ-DAEMON-015: a connection from another user is closed, and its greeting not answered,
    /// where one of this user's is.
    #[tokio::test]
    async fn req_daemon_015_another_user_is_not_answered() {
        let root = tempfile::tempdir().unwrap();
        let at = root.path().join("s");
        let app = DaemonApp::new(Places::under(root.path()));
        let listener = UnixListener::bind(&at).unwrap();
        tokio::spawn(async move { takes(&app, listener, None).await });
        let others = strangers::Strangers::all();
        assert!(!strangers::is_answered(&at).await);
        drop(others);
        assert!(strangers::is_answered(&at).await);
    }

    /// REQ-DAEMON-027: whoever connected as the daemon looked whether to go is there to be
    /// served, before the runtime has heard of it.
    #[tokio::test]
    async fn req_daemon_027_a_client_already_there_is_found() {
        let root = tempfile::tempdir().unwrap();
        let at = root.path().join("s");
        let listener = UnixListener::bind(&at).unwrap();
        assert!(waiting(&listener).is_none());
        let client = std::os::unix::net::UnixStream::connect(&at).unwrap();
        let taken = waiting(&listener).unwrap();
        assert!(taken.peer_cred().is_ok());
        assert!(waiting(&listener).is_none());
        drop(client);
    }
}

//! `coganchor anchor --listen unix:PATH --record PATH [--idle SECONDS]`: this user's anchor on
//! this machine, shared by every controller that reaches it and held apart from its starter.
//!
//! As `coganchor controller` does, the starter takes the record's lock -- so that another
//! anchor holding it is the starter's to report -- then forks twice and waits on a pipe for
//! the grandchild, the anchor, in a session of its own, to write its record (with the digest of
//! its build, [`crate::transport::ship::own`]), bind the socket, point its standard output and
//! error at its log (the record's path with `.log` for its extension) and say
//! `listening <pid>`, which the starter prints before it exits 0.
//!
//! Each connection to the socket from a process of this user is one control channel, served
//! as `--control tcp:` serves each of its connections ([`Many`]): operations, exports and edges
//! of its own, ended with it. With no channel open for `--idle` seconds the anchor stops
//! listening; told `SIGUSR1` (an `attach anchor` of another build wants the socket) it drains.
//! Either way it removes the socket, gives up its lock, and exits 0 once its last channel has
//! ended. `SIGTERM` or `SIGINT` ends every channel and exits 0 at once; `SIGHUP` is ignored.

use std::fs::{File, OpenOptions};
use std::io::{Read, Write};
use std::os::fd::{AsRawFd, OwnedFd};
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::Duration;

use futures_util::FutureExt as _;
use nix::fcntl::Flock;
use nix::unistd::{ForkResult, fork, setsid};
use tokio::signal::unix::{SignalKind, signal};
use tokio::time::Instant;

use crate::anchor::listen::{anchor_about, anchor_wiring, fresh_ops, given_exports};
use crate::anchor::{ExportTable, server};
use crate::cli::AnchorArgs;
use crate::exit;
use crate::node::control::{Many, PROTOCOL, Start};
use crate::node::edges::{self, Role};

/// How often the anchor's files are touched, so that no cleaner of temporary files takes them.
const TOUCHING: Duration = Duration::from_secs(3600);

/// What the starter of a held process borrows from `crate::detach`, in one place: the lock of
/// a record, binding a socket nobody else may reach, and the like.
mod held {
    use std::fs::File;
    use std::io;
    use std::os::fd::{AsFd, OwnedFd};
    use std::os::unix::net::UnixListener;
    use std::path::{Path, PathBuf};

    use nix::fcntl::Flock;

    pub fn locked(record: &Path) -> Result<Flock<File>, String> {
        crate::detach::locked(record)
    }

    pub fn bound(socket: &Path) -> Result<UnixListener, String> {
        crate::detach::bound(socket)
    }

    pub fn pipe() -> io::Result<(OwnedFd, OwnedFd)> {
        crate::detach::pipe(false)
    }

    pub fn lock_of(record: &Path) -> PathBuf {
        crate::detach::lock_of(record)
    }

    pub fn absolute(path: &Path) -> PathBuf {
        crate::detach::absolute(path)
    }

    pub fn now() -> f64 {
        crate::detach::now()
    }

    pub fn touch(path: &Path) {
        crate::detach::touch(path);
    }

    pub fn peer_uid(stream: &impl AsFd) -> Option<u32> {
        crate::detach::peer_uid(stream)
    }
}

/// Runs `coganchor anchor --listen unix:PATH`.
pub fn main(args: &AnchorArgs, listen: &str) -> i32 {
    let Some(socket) = listen
        .strip_prefix("unix:")
        .filter(|path| path.starts_with('/'))
    else {
        crate::log::say(format!(
            "malformed --listen {}; expected unix:<absolute path>",
            crate::anchor::exports::py_repr(listen)
        ));
        return exit::USAGE;
    };
    let idle = match Duration::try_from_secs_f64(args.idle) {
        Ok(idle) if !idle.is_zero() => idle,
        _ => {
            eprintln!("hmz: --idle must be a positive number of seconds");
            return exit::USAGE;
        }
    };
    let Some(record) = &args.record else {
        // clap holds --listen to a --record.
        return exit::USAGE;
    };
    let exports = match given_exports(args) {
        Ok(exports) => exports,
        Err(status) => return status,
    };
    let anchor = Anchor {
        socket: held::absolute(Path::new(socket)),
        record: held::absolute(record),
        idle,
        exports,
    };
    match anchor.start() {
        Ok(status) => status,
        Err(why) => exit::failed(why),
    }
}

/// What one shared anchor holds.
struct Anchor {
    socket: PathBuf,
    record: PathBuf,
    idle: Duration,
    exports: Option<Arc<ExportTable>>,
}

/// Why the anchor stops listening.
enum Why {
    /// No channel has been open for `--idle` seconds.
    Idle,
    /// `SIGUSR1`: another build takes the socket.
    Drain,
    /// `SIGTERM` or `SIGINT`.
    Stop,
}

impl Anchor {
    /// The starter's part: lock, detach, and wait to hear that the anchor listens.
    fn start(self) -> Result<i32, String> {
        let lock = held::locked(&self.record)?;
        let (said, telling) = held::pipe().map_err(|e| e.to_string())?;
        // SAFETY: nothing here has started a thread; the child forks again and the grandchild
        // starts its runtime only once it is alone.
        match unsafe { fork() }.map_err(|e| format!("cannot fork: {e}"))? {
            ForkResult::Parent { child } => {
                drop(telling);
                // Not dropped: unlocking here would unlock the anchor's copy too.
                std::mem::forget(lock);
                let _ = nix::sys::wait::waitpid(child, None);
                let mut heard = String::new();
                let _ = File::from(said).read_to_string(&mut heard);
                match heard.strip_prefix("listening ") {
                    Some(pid) => {
                        println!("listening {}", pid.trim());
                        Ok(0)
                    }
                    // The anchor has said why on standard error itself.
                    None => Ok(exit::FAILED),
                }
            }
            ForkResult::Child => {
                drop(said);
                let _ = setsid();
                // SAFETY: as above, a single thread.
                match unsafe { fork() } {
                    Ok(ForkResult::Child) => {}
                    _ => unsafe { libc::_exit(0) },
                }
                let status = match self.serve(lock, telling) {
                    Ok(status) => status,
                    Err(why) => exit::failed(why),
                };
                std::process::exit(status);
            }
        }
    }

    /// The log: the record's path with `.log` for its extension.
    fn log(&self) -> PathBuf {
        self.record.with_extension("log")
    }

    /// The anchor's part, from the grandchild: record, bind, log, serve until idle, drained or
    /// stopped.
    fn serve(self, lock: Flock<File>, telling: OwnedFd) -> Result<i32, String> {
        let digest = crate::transport::ship::own()
            .map_err(|e| format!("cannot tell which build this is: {e}"))?;
        // Asked now, while this is the only thread (see `server::fences`).
        let able = server::fences();
        let start = Start {
            kind: Role::Anchor,
            exports: self.exports.clone(),
            about: anchor_about(),
            ops: None,
        };
        let many = Many::new(start, anchor_wiring(able), Arc::new(fresh_ops));
        let runtime = crate::node::control::runtime(true)
            .map_err(|e| format!("cannot start the runtime: {e}"))?;
        let status = runtime.block_on(self.listen(many, &digest, lock, telling))?;
        // Whatever blocking calls are still out are given up rather than waited on.
        runtime.shutdown_background();
        Ok(status)
    }

    async fn listen(
        &self,
        many: Many,
        digest: &str,
        lock: Flock<File>,
        telling: OwnedFd,
    ) -> Result<i32, String> {
        // Caught before the record names this process: an `attach` of another build that reads
        // it may tell it to drain at once.
        let caught =
            |kind: SignalKind| signal(kind).map_err(|e| format!("cannot catch signals: {e}"));
        let mut drain = caught(SignalKind::user_defined1())?;
        let mut term = caught(SignalKind::terminate())?;
        let mut interrupt = caught(SignalKind::interrupt())?;
        // Caught and never read: ignored, without children inheriting it ignored.
        let _hangup = caught(SignalKind::hangup())?;
        write_record(&self.record, &self.socket, digest)?;
        let listener = held::bound(&self.socket)?;
        let ours = Bound::of(&self.socket);
        let listener = tokio::net::UnixListener::from_std(listener)
            .map_err(|e| format!("cannot listen on {}: {e}", self.socket.display()))?;
        // Now, and not before, so that why it failed until now reaches the starter's caller;
        // but before anything is said, for that caller reads standard output to its end, and a
        // carrier program (ssh) waits for every holder of its streams to let go.
        detach_streams(&self.log());
        let mut told = File::from(telling);
        let _ = writeln!(told, "listening {}", std::process::id());
        drop(told);

        let mut open = many.open();
        let mut since = Some(Instant::now());
        let mut touched = Instant::now();
        let why = loop {
            // An idle time too long to add is never reached.
            let deadline = since.and_then(|since| since.checked_add(self.idle));
            let waiting = deadline.unwrap_or_else(|| Instant::now() + TOUCHING);
            tokio::select! {
                accepted = listener.accept() => match accepted {
                    Ok((stream, _)) => {
                        if admit(&many, stream) {
                            since = None;
                        }
                    }
                    Err(error) => {
                        tracing::warn!("cannot accept: {error}");
                        tokio::time::sleep(Duration::from_millis(100)).await;
                    }
                },
                changed = open.changed() => {
                    if changed.is_ok() {
                        since = (*open.borrow_and_update() == 0).then(Instant::now);
                    }
                }
                () = tokio::time::sleep_until(waiting), if deadline.is_some() => break Why::Idle,
                _ = drain.recv() => break Why::Drain,
                _ = term.recv() => break Why::Stop,
                _ = interrupt.recv() => break Why::Stop,
                () = tokio::time::sleep_until(touched + TOUCHING) => {
                    for path in [&self.socket, &self.record, &held::lock_of(&self.record)] {
                        held::touch(path);
                    }
                    touched = Instant::now();
                }
            }
        };
        if matches!(why, Why::Stop) {
            ours.remove();
            return Ok(stopped(&many).await);
        }
        // No connection is made any more; one already waiting is still served.
        ours.remove();
        while let Some(Ok((stream, _))) = listener.accept().now_or_never() {
            admit(&many, stream);
        }
        drop(listener);
        // Another anchor may start now; the record and the socket's path are its own.
        drop(lock);
        loop {
            if *open.borrow_and_update() == 0 {
                return Ok(0);
            }
            tokio::select! {
                changed = open.changed() => {
                    if changed.is_err() {
                        return Ok(0);
                    }
                }
                _ = term.recv() => return Ok(stopped(&many).await),
                _ = interrupt.recv() => return Ok(stopped(&many).await),
            }
        }
    }
}

/// The socket this anchor bound, by device and inode: what it removes is its own, never the
/// one another anchor bound at the same path since.
struct Bound {
    path: PathBuf,
    id: Option<(u64, u64)>,
}

impl Bound {
    fn of(path: &Path) -> Bound {
        let id = std::fs::symlink_metadata(path)
            .ok()
            .map(|found| (found.dev(), found.ino()));
        Bound {
            path: path.to_owned(),
            id,
        }
    }

    fn remove(&self) {
        let now = std::fs::symlink_metadata(&self.path)
            .ok()
            .map(|found| (found.dev(), found.ino()));
        if now.is_some() && now == self.id {
            let _ = std::fs::remove_file(&self.path);
        }
    }
}

/// Serves a connection as a control channel of its own, unless its peer is another user;
/// whether it does.
fn admit(many: &Many, stream: tokio::net::UnixStream) -> bool {
    if held::peer_uid(&stream) != Some(nix::unistd::getuid().as_raw()) {
        tracing::warn!("closed a connection from another user");
        return false;
    }
    let (reader, writer) = stream.into_split();
    tokio::spawn(many.serve(reader, writer));
    true
}

/// How long the commands and tunnels of every channel are given to go once ended.
const ENDING: Duration = Duration::from_millis(500);

/// Ends every channel's work, its commands and tunnels among it, and says the status to exit
/// with.
async fn stopped(many: &Many) -> i32 {
    many.end_all();
    server::close_all();
    edges::release_all_sockets();
    tokio::time::sleep(ENDING).await;
    0
}

/// Points descriptor 0 at `/dev/null` and descriptors 1 and 2 at `log`, mode 0600, appended
/// to (or at `/dev/null` where it cannot be): a drained anchor may still be writing to it.
fn detach_streams(log: &Path) {
    let Ok(null) = File::options().read(true).write(true).open("/dev/null") else {
        return;
    };
    let out = OpenOptions::new()
        .create(true)
        .append(true)
        .mode(0o600)
        .open(log)
        .unwrap_or_else(|_| null.try_clone().expect("/dev/null again"));
    // SAFETY: dup2 onto the standard descriptors, which nothing else here holds.
    unsafe {
        libc::dup2(null.as_raw_fd(), 0);
        libc::dup2(out.as_raw_fd(), 1);
        libc::dup2(out.as_raw_fd(), 2);
    }
}

/// Writes the anchor record by atomic replacement, mode 0600.
fn write_record(path: &Path, socket: &Path, digest: &str) -> Result<(), String> {
    let pid = std::process::id();
    let said = serde_json::json!({
        "pid": pid,
        "started": held::now(),
        "socket": socket.to_string_lossy(),
        "version": concat!("coganchor ", env!("CARGO_PKG_VERSION")),
        "protocol": PROTOCOL,
        "digest": digest,
    });
    let mut name = path.as_os_str().to_owned();
    name.push(format!(".{pid}.tmp"));
    let staged = PathBuf::from(name);
    let wrote = OpenOptions::new()
        .write(true)
        .create(true)
        .truncate(true)
        .mode(0o600)
        .open(&staged)
        .and_then(|mut file| file.write_all(format!("{said}\n").as_bytes()))
        .and_then(|()| std::fs::rename(&staged, path));
    wrote.map_err(|e| {
        let _ = std::fs::remove_file(&staged);
        format!("cannot write {}: {e}", path.display())
    })
}

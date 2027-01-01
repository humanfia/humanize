//! A shared node held apart from its starter: `coganchor anchor --listen unix:PATH` and
//! `coganchor cog --listen unix:PATH`, each with `--record PATH [--idle SECONDS]`, this user's
//! anchor or cog on this machine, shared by every controller that reaches it.
//!
//! As `coganchor controller` does, the starter takes the record's lock -- so that another
//! node holding it is the starter's to report -- then forks twice and waits on a pipe for
//! the grandchild, the node, in a session of its own, to write its record (with the digest of
//! its build, [`crate::transport::ship::own`]), bind the socket, point its standard output and
//! error at its log (the record's path with `.log` for its extension) and say
//! `listening <pid>`, which the starter prints before it exits 0.
//!
//! Each connection to the socket from a process of this user is one control channel, served
//! as `--control tcp:` serves each of its connections ([`Many`]): operations, scopes and edges
//! of its own, ended with it. With no channel open for `--idle` seconds the node stops
//! listening; told `SIGUSR1` (an `attach` of another build wants the socket) it drains.
//! Either way it removes the socket, gives up its lock, and exits 0 once its last channel has
//! ended. `SIGTERM` or `SIGINT` ends every channel and exits 0 at once; `SIGHUP` is ignored.
//!
//! What the node serves, its [`Hosted`], is made in the grandchild before any thread starts.

use std::fs::{File, OpenOptions};
use std::io::{Read, Write};
use std::os::fd::{AsRawFd, OwnedFd};
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};
use std::time::Duration;

use futures_util::FutureExt as _;
use nix::fcntl::Flock;
use nix::unistd::{ForkResult, fork, setsid};
use tokio::signal::unix::{SignalKind, signal};
use tokio::time::Instant;

use crate::exit;
use crate::node::control::{Many, PROTOCOL};

/// How often the node's files are touched, so that no cleaner of temporary files takes them.
const TOUCHING: Duration = Duration::from_secs(3600);

/// How often orphans handed to a node that collects them are collected.
const REAPING: Duration = Duration::from_secs(1);

/// How long the commands, tunnels and turns of every channel are given to go once ended.
const ENDING: Duration = Duration::from_millis(500);

/// What a shared node serves, made in the node once it is alone: its channels, and how they
/// are all ended at once.
pub struct Hosted {
    pub many: Many,
    /// Ends the work of every channel, as `SIGTERM` or `SIGINT` asks.
    pub stop: Box<dyn Fn(&Many) + Send + Sync>,
    /// Whether the orphans handed to this process are collected as it goes: a cog's, the
    /// subreaper of what its turns started.
    pub reaps: bool,
    /// Whether a connection must open with its control channel's `node.hello` call (a cog's),
    /// and is closed where its first line is anything else ([`Many::serve_greeted`]).
    pub greeted: bool,
}

/// The socket `--listen unix:PATH` names, absolute; `Err` with the exit status otherwise.
pub fn socket_of(listen: &str) -> Result<PathBuf, i32> {
    match listen
        .strip_prefix("unix:")
        .filter(|path| path.starts_with('/'))
    {
        Some(socket) => Ok(crate::detach::absolute(Path::new(socket))),
        None => {
            crate::log::say(format!(
                "malformed --listen {}; expected unix:<absolute path>",
                crate::anchor::exports::py_repr(listen)
            ));
            Err(exit::USAGE)
        }
    }
}

/// `--idle`, which must be a positive number of seconds; `Err` with the exit status otherwise.
pub fn idle_of(idle: f64) -> Result<Duration, i32> {
    match Duration::try_from_secs_f64(idle) {
        Ok(idle) if !idle.is_zero() => Ok(idle),
        _ => {
            eprintln!("hmz: --idle must be a positive number of seconds");
            Err(exit::USAGE)
        }
    }
}

/// One shared node, as its command line names it.
pub struct Daemon {
    pub socket: PathBuf,
    pub record: PathBuf,
    pub idle: Duration,
}

/// Why the node stops listening.
enum Why {
    /// No channel has been open for `--idle` seconds.
    Idle,
    /// `SIGUSR1`: another build takes the socket.
    Drain,
    /// `SIGTERM` or `SIGINT`.
    Stop,
}

impl Daemon {
    /// Runs the node, `host` making what it serves once it is alone: the starter's part (lock,
    /// detach, and wait to hear that the node listens) and then, apart, the node's.
    pub fn run(self, host: impl FnOnce() -> Result<Hosted, String>) -> i32 {
        self.run_with_capabilities(None, host)
    }

    /// Runs a unified node writing `capabilities` into its discovery record (`node.json`).
    pub fn run_with_capabilities(
        self,
        capabilities: Option<Vec<String>>,
        host: impl FnOnce() -> Result<Hosted, String>,
    ) -> i32 {
        match self.start(capabilities, host) {
            Ok(status) => status,
            Err(why) => exit::failed(why),
        }
    }

    fn start(
        self,
        capabilities: Option<Vec<String>>,
        host: impl FnOnce() -> Result<Hosted, String>,
    ) -> Result<i32, String> {
        crate::detach::of_no_turn();
        let record = crate::detach::absolute(&self.record);
        let lock = crate::detach::locked(&record)?;
        let (said, telling) = crate::detach::pipe(false).map_err(|e| e.to_string())?;
        // SAFETY: nothing here has started a thread; the child forks again and the grandchild
        // starts its runtime only once it is alone.
        match unsafe { fork() }.map_err(|e| format!("cannot fork: {e}"))? {
            ForkResult::Parent { child } => {
                drop(telling);
                // Not dropped: unlocking here would unlock the node's copy too.
                std::mem::forget(lock);
                let _ = nix::sys::wait::waitpid(child, None);
                let mut heard = String::new();
                let _ = File::from(said).read_to_string(&mut heard);
                match heard.strip_prefix("listening ") {
                    Some(pid) => {
                        println!("listening {}", pid.trim());
                        Ok(0)
                    }
                    // The node has said why on standard error itself.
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
                let daemon = Daemon { record, ..self };
                let status = match daemon.serve(capabilities, host, lock, telling) {
                    Ok(status) => status,
                    Err(why) => exit::failed(why),
                };
                crate::killing::finish();
                crate::cog::homes::finish();
                std::process::exit(status);
            }
        }
    }

    /// The log: the record's path with `.log` for its extension.
    fn log(&self) -> PathBuf {
        self.record.with_extension("log")
    }

    /// The node's part, from the grandchild: record, bind, log, serve until idle, drained or
    /// stopped.
    fn serve(
        self,
        capabilities: Option<Vec<String>>,
        host: impl FnOnce() -> Result<Hosted, String>,
        lock: Flock<File>,
        telling: OwnedFd,
    ) -> Result<i32, String> {
        let digest = crate::transport::ship::own()
            .map_err(|e| format!("cannot tell which build this is: {e}"))?;
        // Ensure the node's canonical machine_id is persisted/cached before serving channels.
        let _ = crate::node::control::machine_id();
        let hosted = host()?;
        let runtime = crate::node::control::runtime(true)
            .map_err(|e| format!("cannot start the runtime: {e}"))?;
        let status = runtime.block_on(self.listen(
            &hosted,
            &digest,
            capabilities.as_deref(),
            lock,
            telling,
        ))?;
        // Whatever blocking calls are still out are given up rather than waited on.
        runtime.shutdown_background();
        Ok(status)
    }

    async fn listen(
        &self,
        hosted: &Hosted,
        digest: &str,
        capabilities: Option<&[String]>,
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
        write_record(&self.record, &self.socket, digest, capabilities)?;
        let listener = crate::detach::bound(&self.socket)?;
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

        let many = &hosted.many;
        let mut open = many.open();
        let mut since = Some(Instant::now());
        let mut touched = Instant::now();
        let mut reaped = Instant::now();
        let why = loop {
            // An idle time too long to add is never reached.
            let deadline = since.and_then(|since| since.checked_add(self.idle));
            let waiting = deadline.unwrap_or_else(|| Instant::now() + TOUCHING);
            tokio::select! {
                accepted = listener.accept() => match accepted {
                    Ok((stream, _)) => {
                        if admit(hosted, stream) {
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
                () = tokio::time::sleep_until(reaped + REAPING), if hosted.reaps => {
                    reap_orphans();
                    reaped = Instant::now();
                }
                () = tokio::time::sleep_until(touched + TOUCHING) => {
                    let lock = crate::detach::lock_of(&self.record);
                    for path in [&self.socket, &self.record, &lock] {
                        crate::detach::touch(path);
                    }
                    touched = Instant::now();
                }
            }
        };
        if matches!(why, Why::Stop) {
            ours.remove();
            return Ok(stopped(hosted).await);
        }
        // No connection is made any more; one already waiting is still served.
        ours.remove();
        while let Some(Ok((stream, _))) = listener.accept().now_or_never() {
            admit(hosted, stream);
        }
        drop(listener);
        // Another node may start now; the record and the socket's path are its own.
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
                () = tokio::time::sleep_until(reaped + REAPING), if hosted.reaps => {
                    reap_orphans();
                    reaped = Instant::now();
                }
                _ = term.recv() => return Ok(stopped(hosted).await),
                _ = interrupt.recv() => return Ok(stopped(hosted).await),
            }
        }
    }
}

/// The socket this node bound, by device and inode: what it removes is its own, never the one
/// another node bound at the same path since.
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
fn admit(hosted: &Hosted, stream: tokio::net::UnixStream) -> bool {
    if crate::detach::peer_uid(&stream) != Some(nix::unistd::getuid().as_raw()) {
        tracing::warn!("closed a connection from another user");
        return false;
    }
    let (reader, writer) = stream.into_split();
    if hosted.greeted {
        tokio::spawn(hosted.many.serve_greeted(reader, writer));
    } else {
        tokio::spawn(hosted.many.serve(reader, writer));
    }
    true
}

/// Ends every channel's work, its commands, tunnels and turns among it, and says the status
/// to exit with.
async fn stopped(hosted: &Hosted) -> i32 {
    (hosted.stop)(&hosted.many);
    crate::node::edges::release_all_sockets();
    tokio::time::sleep(ENDING).await;
    0
}

/// Collects every orphan that has ended and was handed to this process: the children of the
/// main thread, which is the one this runs on and the one Linux hands orphans to. A child of
/// any other thread -- a turn's program, which its own thread waits for -- is never touched, for
/// as long as that thread is there: nothing that is to outlive the call that starts it is forked
/// on a thread the runtime lends, which ends, and hands its children to this one, once it has been
/// idle for a while.
#[cfg(target_os = "linux")]
fn reap_orphans() {
    loop {
        let mut status = 0;
        // SAFETY: `status` is a valid out-pointer.
        let got = unsafe {
            libc::waitpid(
                -1,
                &mut status,
                libc::WNOHANG | libc::__WALL | libc::__WNOTHREAD,
            )
        };
        if got <= 0 {
            return;
        }
    }
}

/// Elsewhere no process is handed another's orphans.
#[cfg(not(target_os = "linux"))]
fn reap_orphans() {}

/// Points descriptor 0 at `/dev/null` and descriptors 1 and 2 at `log`, mode 0600, appended
/// to (or at `/dev/null` where it cannot be): a drained node may still be writing to it.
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

/// Writes the node's record by atomic replacement, mode 0600.
fn write_record(
    path: &Path,
    socket: &Path,
    digest: &str,
    capabilities: Option<&[String]>,
) -> Result<(), String> {
    let pid = std::process::id();
    let mut said = serde_json::json!({
        "pid": pid,
        "started": crate::detach::now(),
        "socket": socket.to_string_lossy(),
        "version": concat!("coganchor ", env!("CARGO_PKG_VERSION")),
        "protocol": PROTOCOL,
        "digest": digest,
    });
    if let Some(caps) = capabilities
        && let Some(obj) = said.as_object_mut()
    {
        obj.insert("capabilities".to_owned(), serde_json::json!(caps));
    }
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

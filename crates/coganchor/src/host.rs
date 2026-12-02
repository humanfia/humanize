//! `coganchor host`: a program held apart from whatever started it, reached through a socket.
//!
//! The starter's process takes the record's lock and binds the socket, so that both failures
//! are its own to report; it then forks twice and waits on a pipe for the grandchild -- the
//! host, in a session of its own and nobody's child -- to say it has started the worker. The
//! host hands every connection made to the socket to the worker over descriptor 3, never
//! reading one itself, so it speaks no protocol of its own; it outlives the starter, stops the
//! worker by escalating signals to its process group, and, where the worker dies with a
//! status other than 0, runs it once more as its settle run, to write down what it left.

use std::ffi::OsString;
use std::fs::{File, OpenOptions};
use std::io::{self, Read, Write};
use std::os::fd::{AsFd, AsRawFd, FromRawFd, OwnedFd, RawFd};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::{MetadataExt, OpenOptionsExt, PermissionsExt};
use std::os::unix::net::{UnixListener, UnixStream};
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicI32, Ordering};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use nix::fcntl::{Flock, FlockArg, OFlag};
use nix::poll::{PollFd, PollFlags, PollTimeout, poll};
use nix::sys::signal::{SaFlags, SigAction, SigHandler, SigSet, Signal, killpg, sigaction};
use nix::sys::socket::{ControlMessage, MsgFlags, sendmsg};
use nix::sys::wait::{WaitPidFlag, WaitStatus, waitpid};
use nix::unistd::{ForkResult, Pid, fork, setsid};

use crate::cli::HostArgs;
use crate::exit;

/// The descriptor the worker finds its end of the pair on.
pub const WORKER_FD: RawFd = 3;

/// How long a settle run is given before it is killed with its process group.
pub const SETTLING: Duration = Duration::from_secs(60);

/// How often the host's files are touched, so that no cleaner of temporary files takes them.
pub const TOUCHING: Duration = Duration::from_secs(3600);

/// The byte that carries each connection handed to the worker.
const HANDED: u8 = b'c';

/// Runs `coganchor host`.
pub fn main(args: HostArgs) -> i32 {
    crate::log::init(args.log_level.as_deref(), "warning");
    let command = match args.command.split_first() {
        Some((first, rest)) if first == "--" => rest.to_vec(),
        _ => args.command.clone(),
    };
    if command.is_empty() {
        eprintln!("hmz: no program given; try `coganchor host --socket S --record R -- PROGRAM`");
        return exit::USAGE;
    }
    if !(args.stop_wait >= 0.0 && args.stop_wait.is_finite()) {
        eprintln!("hmz: --stop-wait must be a non-negative number of seconds");
        return exit::USAGE;
    }
    let held = Held {
        socket: absolute(&args.socket),
        record: absolute(&args.record),
        command,
        stop_wait: Duration::from_secs_f64(args.stop_wait),
    };
    match held.start() {
        Ok(status) => status,
        Err(why) => exit::failed(why),
    }
}

/// What one host holds.
struct Held {
    socket: PathBuf,
    record: PathBuf,
    command: Vec<OsString>,
    stop_wait: Duration,
}

impl Held {
    /// The starter's part: lock, bind, detach, and wait to hear that the host is listening.
    fn start(&self) -> Result<i32, String> {
        let lock = self.locked()?;
        let listener = self.bound()?;
        let (said, telling) = pipe(false).map_err(|e| e.to_string())?;
        // SAFETY: nothing here has started a thread; the child forks again and the grandchild
        // carries on single-threaded.
        match unsafe { fork() }.map_err(|e| format!("cannot fork: {e}"))? {
            ForkResult::Parent { child } => {
                drop(telling);
                drop(listener);
                // Not dropped: unlocking here would unlock the host's copy too.
                std::mem::forget(lock);
                let _ = waitpid(child, None);
                let mut heard = String::new();
                let _ = File::from(said).read_to_string(&mut heard);
                match heard.strip_prefix("listening ") {
                    Some(pid) => {
                        println!("listening {}", pid.trim());
                        Ok(0)
                    }
                    // The host has said why on standard error itself.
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
                let status = match self.host(lock, listener, telling) {
                    Ok(status) => status,
                    Err(why) => exit::failed(why),
                };
                std::process::exit(status);
            }
        }
    }

    /// Takes the record's lock, or says who holds it.
    fn locked(&self) -> Result<Flock<File>, String> {
        let path = lock_of(&self.record);
        let file = OpenOptions::new()
            .read(true)
            .write(true)
            .create(true)
            .truncate(false)
            .mode(0o600)
            .open(&path)
            .map_err(|e| format!("cannot open {}: {e}", path.display()))?;
        Flock::lock(file, FlockArg::LockExclusiveNonblock).map_err(|(_, errno)| {
            if errno == nix::errno::Errno::EWOULDBLOCK {
                let pid = std::fs::read(&self.record)
                    .ok()
                    .and_then(|raw| serde_json::from_slice::<serde_json::Value>(&raw).ok())
                    .and_then(|record| record.get("pid").and_then(serde_json::Value::as_i64))
                    .map_or_else(|| "?".to_owned(), |pid| pid.to_string());
                format!("{} is held by pid {pid}", self.record.display())
            } else {
                format!("cannot lock {}: {errno}", path.display())
            }
        })
    }

    /// Binds the socket, in a directory only the user can write.
    fn bound(&self) -> Result<UnixListener, String> {
        let directory = self.socket.parent().unwrap_or(Path::new("/"));
        let meta = std::fs::symlink_metadata(directory)
            .map_err(|e| format!("cannot read {}: {e}", directory.display()))?;
        if !meta.is_dir()
            || meta.uid() != nix::unistd::getuid().as_raw()
            || meta.permissions().mode() & 0o022 != 0
        {
            return Err(format!(
                "{} is not a directory of this user that nobody else can write",
                directory.display()
            ));
        }
        match std::fs::remove_file(&self.socket) {
            Ok(()) => {}
            Err(e) if e.kind() == io::ErrorKind::NotFound => {}
            Err(e) => return Err(format!("cannot remove {}: {e}", self.socket.display())),
        }
        let listener = bind_long(&self.socket)
            .map_err(|e| format!("cannot listen on {}: {e}", self.socket.display()))?;
        std::fs::set_permissions(&self.socket, std::fs::Permissions::from_mode(0o600))
            .map_err(|e| format!("cannot set the mode of {}: {e}", self.socket.display()))?;
        listener
            .set_nonblocking(true)
            .map_err(|e| format!("cannot listen on {}: {e}", self.socket.display()))?;
        Ok(listener)
    }

    /// The host's part, from the grandchild: start the worker, serve, settle, end.
    fn host(
        &self,
        lock: Flock<File>,
        listener: UnixListener,
        telling: OwnedFd,
    ) -> Result<i32, String> {
        // Before the worker starts, so that it holds none of the starter's streams either.
        detach_streams();
        let wake = Wake::install().map_err(|e| format!("cannot catch signals: {e}"))?;
        let started = now();
        let (ours, theirs) = UnixStream::pair()
            .map(|(a, b)| (OwnedFd::from(a), OwnedFd::from(b)))
            .map_err(|e| format!("cannot make the worker's pair: {e}"))?;
        let mut worker = self
            .spawn(Some(&theirs), None)
            .map_err(|e| format!("cannot run {}: {e}", self.command[0].to_string_lossy()))?;
        drop(theirs);
        let mut record = Record {
            path: &self.record,
            pid: std::process::id(),
            started,
            socket: &self.socket,
        };
        record.write("running", Some(worker.id()), None);
        let mut told = File::from(telling);
        let _ = writeln!(told, "listening {}", std::process::id());
        drop(told);

        let status = self.serve(&mut worker, &listener, &ours, &wake);
        drop(listener);
        let _ = std::fs::remove_file(&self.socket);
        let _ = killpg(Pid::from_raw(worker.id() as i32), Signal::SIGKILL);
        drop(ours);
        if status != 0 {
            match self.spawn(None, Some(status)) {
                Ok(mut settle) => {
                    record.write("settling", Some(settle.id()), Some(status));
                    self.wait(&mut settle, &wake, Some(SETTLING));
                    let _ = killpg(Pid::from_raw(settle.id() as i32), Signal::SIGKILL);
                }
                Err(e) => tracing::error!("cannot run the settle run: {e}"),
            }
        }
        record.write("ended", None, Some(status));
        drop(lock);
        Ok(status)
    }

    /// Starts the worker (with its end of the pair) or the settle run (with the status).
    fn spawn(&self, pair: Option<&OwnedFd>, settle: Option<i32>) -> io::Result<Child> {
        let mut command = Command::new(&self.command[0]);
        command
            .args(&self.command[1..])
            .stdin(Stdio::null())
            .process_group(0)
            .env_remove("COGANCHOR_HOST_FD")
            .env_remove("COGANCHOR_SETTLE");
        if let Some(status) = settle {
            command.env("COGANCHOR_SETTLE", status.to_string());
        }
        if let Some(pair) = pair {
            let fd = pair.as_raw_fd();
            command.env("COGANCHOR_HOST_FD", WORKER_FD.to_string());
            // SAFETY: dup2 and fcntl are async-signal-safe.
            unsafe {
                command.pre_exec(move || {
                    if fd == WORKER_FD {
                        let flags = libc::fcntl(fd, libc::F_GETFD);
                        if flags < 0
                            || libc::fcntl(fd, libc::F_SETFD, flags & !libc::FD_CLOEXEC) < 0
                        {
                            return Err(io::Error::last_os_error());
                        }
                    } else if libc::dup2(fd, WORKER_FD) < 0 {
                        return Err(io::Error::last_os_error());
                    }
                    Ok(())
                });
            }
        }
        command.spawn()
    }

    /// Hands connections over until the worker ends, and says its status.
    fn serve(
        &self,
        worker: &mut Child,
        listener: &UnixListener,
        pair: &OwnedFd,
        wake: &Wake,
    ) -> i32 {
        let mut stopping: Option<Instant> = None;
        let mut touched = Instant::now();
        loop {
            if let Some(status) = reaped(worker) {
                return status;
            }
            let mut wait = TOUCHING.saturating_sub(touched.elapsed());
            if let Some(since) = stopping {
                wait = wait.min(self.stop_wait.saturating_sub(since.elapsed()));
            }
            let mut fds = [
                PollFd::new(listener.as_fd(), PollFlags::POLLIN),
                PollFd::new(wake.read.as_fd(), PollFlags::POLLIN),
            ];
            let millis = u16::try_from(wait.as_millis().max(1)).unwrap_or(u16::MAX);
            let _ = poll(&mut fds, PollTimeout::from(millis));
            let accepting = fds[0].any().unwrap_or(false);
            wake.drained();
            if stopping.is_none() && Wake::terminated() {
                stopping = Some(Instant::now());
                let _ = killpg(Pid::from_raw(worker.id() as i32), Signal::SIGTERM);
            }
            if let Some(since) = stopping
                && since.elapsed() >= self.stop_wait
            {
                let _ = killpg(Pid::from_raw(worker.id() as i32), Signal::SIGKILL);
            }
            if accepting {
                while let Ok((stream, _)) = listener.accept() {
                    hand(&stream, pair);
                }
            }
            if touched.elapsed() >= TOUCHING {
                for path in [&self.socket, &self.record, &lock_of(&self.record)] {
                    touch(path);
                }
                touched = Instant::now();
            }
        }
    }

    /// Waits for a child, stopping it as `SIGTERM` asks and killing it past `limit`.
    fn wait(&self, child: &mut Child, wake: &Wake, limit: Option<Duration>) -> i32 {
        let began = Instant::now();
        let mut stopping: Option<Instant> = None;
        loop {
            if let Some(status) = reaped(child) {
                return status;
            }
            let group = Pid::from_raw(child.id() as i32);
            if limit.is_some_and(|limit| began.elapsed() >= limit)
                || stopping.is_some_and(|since| since.elapsed() >= self.stop_wait)
            {
                let _ = killpg(group, Signal::SIGKILL);
            }
            let mut fds = [PollFd::new(wake.read.as_fd(), PollFlags::POLLIN)];
            let _ = poll(&mut fds, PollTimeout::from(200u16));
            wake.drained();
            if stopping.is_none() && Wake::terminated() {
                stopping = Some(Instant::now());
                let _ = killpg(group, Signal::SIGTERM);
            }
        }
    }
}

/// The longest path a Unix socket is bound by, in bytes: macOS's, the shorter of the two.
const LONGEST: usize = 103;

/// Binds a socket however long its path: one too long for an address is bound from inside
/// its directory, which is safe here, where the process has a single thread.
fn bind_long(path: &Path) -> io::Result<UnixListener> {
    if path.as_os_str().len() <= LONGEST {
        return UnixListener::bind(path);
    }
    let (Some(directory), Some(name)) = (path.parent(), path.file_name()) else {
        return UnixListener::bind(path);
    };
    let was = std::env::current_dir()?;
    std::env::set_current_dir(directory)?;
    let bound = UnixListener::bind(name);
    std::env::set_current_dir(was)?;
    bound
}

/// Hands one accepted connection to the worker, unless its peer is another user.
fn hand(stream: &UnixStream, pair: &OwnedFd) {
    if peer_uid(stream) != Some(nix::unistd::getuid().as_raw()) {
        tracing::warn!("closed a connection from another user");
        return;
    }
    // Accepted from a non-blocking listener, which some systems pass on to what they accept.
    let _ = stream.set_nonblocking(false);
    let fds = [stream.as_raw_fd()];
    let byte = [HANDED];
    let iov = [io::IoSlice::new(&byte)];
    if let Err(e) = sendmsg::<()>(
        pair.as_raw_fd(),
        &iov,
        &[ControlMessage::ScmRights(&fds)],
        MsgFlags::empty(),
        None,
    ) {
        tracing::warn!("cannot hand a connection to the worker: {e}");
    }
}

/// The user id of the process at the other end of a Unix-domain stream.
#[cfg(any(target_os = "linux", target_os = "android"))]
fn peer_uid(stream: &UnixStream) -> Option<u32> {
    nix::sys::socket::getsockopt(stream, nix::sys::socket::sockopt::PeerCredentials)
        .ok()
        .map(|credentials| credentials.uid())
}

/// The user id of the process at the other end of a Unix-domain stream.
#[cfg(not(any(target_os = "linux", target_os = "android")))]
fn peer_uid(stream: &UnixStream) -> Option<u32> {
    nix::unistd::getpeereid(stream)
        .ok()
        .map(|(uid, _)| uid.as_raw())
}

/// The status of a child that has ended, reaping it; `None` while it runs.
fn reaped(child: &mut Child) -> Option<i32> {
    match waitpid(Pid::from_raw(child.id() as i32), Some(WaitPidFlag::WNOHANG)) {
        Ok(WaitStatus::StillAlive) => None,
        Ok(status @ (WaitStatus::Exited(..) | WaitStatus::Signaled(..))) => {
            Some(exit::of_wait(status))
        }
        Ok(_) => None,
        Err(_) => Some(exit::FAILED),
    }
}

/// Points descriptor 0 at `/dev/null` and descriptor 1 at what descriptor 2 is.
fn detach_streams() {
    if let Ok(null) = File::open("/dev/null") {
        // SAFETY: dup2 onto the standard descriptors, which nothing else here holds.
        unsafe {
            libc::dup2(null.as_raw_fd(), 0);
            libc::dup2(2, 1);
        }
    }
}

/// Sets a path's access and modification times to now, not following a link.
fn touch(path: &Path) {
    let Ok(name) = std::ffi::CString::new(path.as_os_str().as_bytes()) else {
        return;
    };
    // SAFETY: a valid C string and null times, which mean now.
    unsafe {
        libc::utimensat(
            libc::AT_FDCWD,
            name.as_ptr(),
            std::ptr::null(),
            libc::AT_SYMLINK_NOFOLLOW,
        );
    }
}

/// A close-on-exec pipe, non-blocking at both ends where asked; portable where `pipe2` is not.
fn pipe(nonblocking: bool) -> io::Result<(OwnedFd, OwnedFd)> {
    let (read, write) = nix::unistd::pipe()?;
    for fd in [&read, &write] {
        nix::fcntl::fcntl(
            fd,
            nix::fcntl::FcntlArg::F_SETFD(nix::fcntl::FdFlag::FD_CLOEXEC),
        )?;
        if nonblocking {
            nix::fcntl::fcntl(fd, nix::fcntl::FcntlArg::F_SETFL(OFlag::O_NONBLOCK))?;
        }
    }
    Ok((read, write))
}

/// `<record>.lock`.
fn lock_of(record: &Path) -> PathBuf {
    let mut name = record.as_os_str().to_owned();
    name.push(".lock");
    PathBuf::from(name)
}

fn absolute(path: &Path) -> PathBuf {
    std::path::absolute(path).unwrap_or_else(|_| path.to_owned())
}

fn now() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0.0, |since| since.as_secs_f64())
}

/// The host record, written by atomic replacement.
struct Record<'a> {
    path: &'a Path,
    pid: u32,
    started: f64,
    socket: &'a Path,
}

impl Record<'_> {
    fn write(&mut self, state: &str, worker: Option<u32>, status: Option<i32>) {
        let said = serde_json::json!({
            "pid": self.pid,
            "worker": worker,
            "started": self.started,
            "socket": self.socket.to_string_lossy(),
            "state": state,
            "status": status,
        });
        let mut name = self.path.as_os_str().to_owned();
        name.push(format!(".{}.tmp", self.pid));
        let staged = PathBuf::from(name);
        let wrote = OpenOptions::new()
            .write(true)
            .create(true)
            .truncate(true)
            .mode(0o600)
            .open(&staged)
            .and_then(|mut file| file.write_all(format!("{said}\n").as_bytes()))
            .and_then(|()| std::fs::rename(&staged, self.path));
        if let Err(e) = wrote {
            tracing::error!("cannot write {}: {e}", self.path.display());
            let _ = std::fs::remove_file(&staged);
        }
    }
}

/// The self-pipe signals wake the host through.
struct Wake {
    read: OwnedFd,
    _write: OwnedFd,
}

/// The descriptor the handler writes to, -1 while none is installed.
static WAKE_FD: AtomicI32 = AtomicI32::new(-1);
/// Set once `SIGTERM` has arrived.
static TERMINATED: AtomicI32 = AtomicI32::new(0);

extern "C" fn on_signal(signal: libc::c_int) {
    if signal == libc::SIGTERM {
        TERMINATED.store(1, Ordering::Relaxed);
    }
    let fd = WAKE_FD.load(Ordering::Relaxed);
    if fd >= 0 {
        let saved = nix::errno::Errno::last_raw();
        let byte = 1u8;
        // SAFETY: write(2) is async-signal-safe.
        unsafe { libc::write(fd, (&byte as *const u8).cast(), 1) };
        nix::errno::Errno::set_raw(saved);
    }
}

impl Wake {
    fn install() -> io::Result<Self> {
        let (read, write) = pipe(true)?;
        WAKE_FD.store(write.as_raw_fd(), Ordering::Relaxed);
        let ignore = SigAction::new(SigHandler::SigIgn, SaFlags::empty(), SigSet::empty());
        let wake = SigAction::new(
            SigHandler::Handler(on_signal),
            SaFlags::SA_RESTART,
            SigSet::empty(),
        );
        // SAFETY: the handler only stores an atomic and calls write(2).
        unsafe {
            sigaction(Signal::SIGHUP, &ignore)?;
            sigaction(Signal::SIGINT, &ignore)?;
            sigaction(Signal::SIGPIPE, &ignore)?;
            sigaction(Signal::SIGTERM, &wake)?;
            sigaction(Signal::SIGCHLD, &wake)?;
        }
        Ok(Self {
            read,
            _write: write,
        })
    }

    /// Empties the pipe.
    fn drained(&self) {
        let mut buffer = [0u8; 64];
        // SAFETY: a read into a local buffer from a descriptor this owns.
        let mut file = unsafe { File::from_raw_fd(self.read.as_raw_fd()) };
        while let Ok(n) = file.read(&mut buffer) {
            if n == 0 {
                break;
            }
        }
        std::mem::forget(file);
    }

    fn terminated() -> bool {
        TERMINATED.load(Ordering::Relaxed) != 0
    }
}

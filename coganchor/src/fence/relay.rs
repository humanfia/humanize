//! PID 1 in a bubblewrap fence. The relay closes inherited mount descriptors, refuses to
//! start the program while it holds any capability, passes signals to the program, collects
//! orphans and exits with the program. When the network is cut it also carries loopback
//! across the network namespace. Where it starts nothing it says why on a descriptor the
//! wrapper outside handed it, and the wrapper says it as whoever asked for the fence does.
//!
//! A fence that cuts the network under bubblewrap puts the program in a network namespace of
//! its own, whose loopback reaches nothing outside it. Two things still have to cross that
//! edge, and both go through Unix sockets in a directory mounted on both sides of it -- a
//! socket named by a path being the one kind a network namespace does not hold apart:
//!
//! - *Out*: the proxy that is the one way out of every fence listens on this machine's
//!   loopback, and the program is told it is at that port on its own. Inside, a listener at
//!   that port passes each connection to `out-<port>.sock`; outside, a listener there passes it
//!   on to the proxy.
//! - *In*: a CLI that serves itself to its driver at a port it was told to listen on listens on
//!   its namespace's loopback, where the driver cannot reach it. Outside, a listener at that
//!   port on this machine's loopback passes each connection to `in-<port>.sock`; inside, a
//!   listener there passes it on to the port. The file `in-<port>` is what tells the inside
//!   which ports to listen for.
//!
//! The outside is [`outside`], kept by the wrapper that stays outside the wall; the inside is
//! [`main`], which is what `coganchor internal fence --relay` runs as the program bubblewrap
//! starts, before it runs the program it was given and waits for it.

use std::ffi::OsString;
use std::io::{self, Read, Write};
use std::net::{Shutdown, TcpListener, TcpStream};
use std::os::fd::{AsRawFd, FromRawFd, OwnedFd, RawFd};
use std::os::unix::net::{UnixListener, UnixStream};
use std::path::Path;
use std::thread;
use std::time::{Duration, Instant};

use crate::exit;

/// How long a connection waits for the far side of a bridge to be listening: the inside
/// starts listening a moment after the program's namespace is made, the program a moment after
/// that, and a driver may dial the port it was promised as soon as it has asked for it.
const PATIENCE: Duration = Duration::from_secs(30);

/// Either kind of stream a bridge carries.
enum Stream {
    Tcp(TcpStream),
    Unix(UnixStream),
}

impl Stream {
    fn try_clone(&self) -> io::Result<Stream> {
        Ok(match self {
            Stream::Tcp(one) => Stream::Tcp(one.try_clone()?),
            Stream::Unix(one) => Stream::Unix(one.try_clone()?),
        })
    }

    fn shutdown(&self, how: Shutdown) {
        let _ = match self {
            Stream::Tcp(one) => one.shutdown(how),
            Stream::Unix(one) => one.shutdown(how),
        };
    }
}

impl Read for Stream {
    fn read(&mut self, buffer: &mut [u8]) -> io::Result<usize> {
        match self {
            Stream::Tcp(one) => one.read(buffer),
            Stream::Unix(one) => one.read(buffer),
        }
    }
}

impl Write for Stream {
    fn write(&mut self, buffer: &[u8]) -> io::Result<usize> {
        match self {
            Stream::Tcp(one) => one.write(buffer),
            Stream::Unix(one) => one.write(buffer),
        }
    }

    fn flush(&mut self) -> io::Result<()> {
        match self {
            Stream::Tcp(one) => one.flush(),
            Stream::Unix(one) => one.flush(),
        }
    }
}

/// Either kind of listener a bridge takes connections on.
enum Listener {
    Tcp(TcpListener),
    Unix(UnixListener),
}

impl Listener {
    fn accept(&self) -> io::Result<Stream> {
        Ok(match self {
            Listener::Tcp(one) => Stream::Tcp(one.accept()?.0),
            Listener::Unix(one) => Stream::Unix(one.accept()?.0),
        })
    }

    fn raw(&self) -> i32 {
        match self {
            Listener::Tcp(one) => one.as_raw_fd(),
            Listener::Unix(one) => one.as_raw_fd(),
        }
    }
}

/// Where a bridge passes each connection it takes.
#[derive(Clone)]
enum Far {
    Tcp(u16),
    Unix(String),
}

impl Far {
    /// Dials it, waiting for it to be listened at for as long as [`PATIENCE`]: a connection is
    /// taken on one side of the edge before anything need listen on the other, and is held as
    /// it would have waited to be answered.
    fn dial(&self) -> io::Result<Stream> {
        let until = Instant::now() + PATIENCE;
        loop {
            let tried = match self {
                Far::Tcp(port) => TcpStream::connect(("127.0.0.1", *port)).map(Stream::Tcp),
                Far::Unix(path) => UnixStream::connect(path).map(Stream::Unix),
            };
            match tried {
                Err(why)
                    if matches!(why.raw_os_error(), Some(libc::ENOENT | libc::ECONNREFUSED))
                        && Instant::now() < until =>
                {
                    thread::sleep(Duration::from_millis(50));
                }
                done => return done,
            }
        }
    }
}

/// A listener whose every connection is passed to another place, both ways.
pub struct Bridge {
    listener: std::sync::Arc<Listener>,
}

impl Bridge {
    fn start(listener: Listener, far: Far) -> Bridge {
        let listener = std::sync::Arc::new(listener);
        let taking = std::sync::Arc::clone(&listener);
        thread::spawn(move || {
            while let Ok(client) = taking.accept() {
                let far = far.clone();
                thread::spawn(move || {
                    if let Ok(dialled) = far.dial() {
                        splice(client, dialled);
                    }
                });
            }
        });
        Bridge { listener }
    }

    /// Stops taking connections; those already passed go on until either side ends.
    pub fn stop(self) {
        // SAFETY: shutting down a socket this bridge holds open, which wakes its accept.
        unsafe { libc::shutdown(self.listener.raw(), libc::SHUT_RDWR) };
    }
}

/// Carries bytes both ways between two streams until both sides have done sending: a side
/// that stops sending has the other's writing half shut, so that the far end may still answer.
fn splice(one: Stream, other: Stream) {
    let (Ok(one_back), Ok(other_back)) = (one.try_clone(), other.try_clone()) else {
        return;
    };
    let back = thread::spawn(move || pump(other_back, one_back));
    pump(one, other);
    let _ = back.join();
}

fn pump(mut source: Stream, mut sink: Stream) {
    match io::copy(&mut source, &mut sink) {
        Ok(_) => sink.shutdown(Shutdown::Write),
        Err(_) => {
            source.shutdown(Shutdown::Both);
            sink.shutdown(Shutdown::Both);
        }
    }
}

fn tcp(port: u16) -> io::Result<Listener> {
    TcpListener::bind(("127.0.0.1", port)).map(Listener::Tcp)
}

fn unix(path: &str) -> io::Result<Listener> {
    UnixListener::bind(path).map(Listener::Unix)
}

/// The bridges the wrapper outside the namespace keeps, started: the proxy's socket in
/// `directory`, passed on to the proxy at `proxy`; and each port in `listen` on this machine's
/// loopback, passed to the inside, with the file that asks the inside to listen for it.
pub fn outside(directory: &str, proxy: u16, listen: &[u16]) -> io::Result<Vec<Bridge>> {
    let mut listeners = vec![(
        unix(&format!("{directory}/out-{proxy}.sock"))?,
        Far::Tcp(proxy),
    )];
    for port in listen {
        std::fs::write(format!("{directory}/in-{port}"), b"")?;
        listeners.push((
            tcp(*port)?,
            Far::Unix(format!("{directory}/in-{port}.sock")),
        ));
    }
    Ok(listeners
        .into_iter()
        .map(|(listener, far)| Bridge::start(listener, far))
        .collect())
}

/// The bridges inside the namespace that `directory` asks for, started.
pub fn inside(directory: &str) -> io::Result<Vec<Bridge>> {
    let mut names: Vec<String> = std::fs::read_dir(directory)?
        .filter_map(Result::ok)
        .map(|entry| entry.file_name().to_string_lossy().into_owned())
        .collect();
    names.sort();
    let mut listeners = Vec::new();
    for name in names {
        let port = |said: &str| said.parse::<u16>().ok();
        if let Some(port) = name
            .strip_prefix("out-")
            .and_then(|rest| rest.strip_suffix(".sock"))
            .and_then(port)
        {
            listeners.push((tcp(port)?, Far::Unix(format!("{directory}/{name}"))));
        } else if let Some(port) = name.strip_prefix("in-").and_then(port) {
            listeners.push((unix(&format!("{directory}/{name}.sock"))?, Far::Tcp(port)));
        }
    }
    Ok(listeners
        .into_iter()
        .map(|(listener, far)| Bridge::start(listener, far))
        .collect())
}

/// Snapshot the inherited descriptors, dropping the directory iterator before closing any.
#[cfg(target_os = "linux")]
fn descriptors() -> io::Result<Vec<libc::c_int>> {
    std::fs::read_dir("/proc/self/fd")?
        .map(|entry| {
            entry?
                .file_name()
                .to_string_lossy()
                .parse()
                .map_err(|why| io::Error::new(io::ErrorKind::InvalidData, why))
        })
        .collect()
}

/// Start as PID 1, before opening any sockets or starting any threads, keeping `report`; or
/// say why the program cannot be started.
#[cfg(target_os = "linux")]
fn init(report: RawFd) -> Result<(), String> {
    let unstarted = |why: io::Error| format!("cannot start the relay: {why}");
    let inherited = |fd: libc::c_int| fd > libc::STDERR_FILENO && fd != report;
    // bubblewrap passes the descriptors it mounted from on to us. Close them before
    // anything else runs, so none is left in /proc/1/fd.
    let spans = match u32::try_from(report) {
        Ok(kept) if kept > 2 => [(3, kept - 1), (kept + 1, u32::MAX)],
        _ => [(3, u32::MAX), (1, 0)],
    };
    // SAFETY: only inherited descriptors above standard error are open at this point.
    unsafe {
        let closed = spans.iter().all(|&(low, high)| {
            low > high || libc::syscall(libc::SYS_close_range, low, high, 0u32) == 0
        });
        if !closed {
            if let Ok(open) = descriptors() {
                for fd in open.into_iter().filter(|&fd| inherited(fd)) {
                    libc::close(fd);
                }
            } else {
                // A path-by-path fence can hide /proc entirely.
                let limit = libc::sysconf(libc::_SC_OPEN_MAX);
                if limit < 0 {
                    return Err(unstarted(io::Error::last_os_error()));
                }
                for fd in (3..limit)
                    .map(|fd| fd as libc::c_int)
                    .filter(|&fd| inherited(fd))
                {
                    libc::close(fd);
                }
            }
        }
        // Changing AppArmor profiles on exec can clear bubblewrap's --die-with-parent.
        if libc::prctl(libc::PR_SET_PDEATHSIG, libc::SIGKILL, 0, 0, 0) != 0 {
            return Err(unstarted(io::Error::last_os_error()));
        }
    }
    uncapped()
}

/// Refuse to start the program while this process holds a capability. Every fence tells
/// bubblewrap to drop them all, but where dropping them is refused with EPERM, as a seccomp
/// profile can refuse it, bubblewrap goes on with a caller of uid 0's own. The kernel holds
/// the ambient set within both the permitted and the inheritable one, so it is empty with
/// them. The bounding set is not asked for: bubblewrap leaves it whole for a caller of uid 0,
/// and for anyone else drops only the capabilities it was built knowing of; `no_new_privs`,
/// which it always sets, keeps an exec from raising anything out of it.
#[cfg(target_os = "linux")]
fn uncapped() -> Result<(), String> {
    let [effective, permitted, inheritable] =
        capabilities().map_err(|why| format!("cannot read the fence's capabilities: {why}"))?;
    if effective | permitted | inheritable == 0 {
        return Ok(());
    }
    Err(format!(
        "bubblewrap did not drop the fence's capabilities (effective {effective:#x}, \
         permitted {permitted:#x}, inheritable {inheritable:#x})"
    ))
}

/// This process's effective, permitted and inheritable capabilities, as `capget` says them.
#[cfg(target_os = "linux")]
fn capabilities() -> io::Result<[u64; 3]> {
    /// `_LINUX_CAPABILITY_VERSION_3`: each set in two halves of 32 bits, the low one first.
    const VERSION: u32 = 0x2008_0522;
    #[repr(C)]
    struct Header {
        version: u32,
        pid: libc::c_int,
    }
    #[repr(C)]
    #[derive(Clone, Copy, Default)]
    struct Half {
        effective: u32,
        permitted: u32,
        inheritable: u32,
    }
    let mut header = Header {
        version: VERSION,
        pid: 0,
    };
    let mut halves = [Half::default(); 2];
    // SAFETY: this version fills two halves, and `halves` holds two.
    if unsafe { libc::syscall(libc::SYS_capget, &raw mut header, halves.as_mut_ptr()) } != 0 {
        return Err(io::Error::last_os_error());
    }
    let [low, high] = halves;
    let whole = |low: u32, high: u32| (u64::from(high) << 32) | u64::from(low);
    Ok([
        whole(low.effective, high.effective),
        whole(low.permitted, high.permitted),
        whole(low.inheritable, high.inheritable),
    ])
}

/// The pipe the wrapper handed this process to say why on, taken: one it holds above the
/// standard streams, or `None` where `report` names none.
fn reporting(report: RawFd) -> Option<OwnedFd> {
    let mut held = std::mem::MaybeUninit::<libc::stat>::uninit();
    // SAFETY: fstat only writes what it says of the descriptor into `held`.
    let piped = report > libc::STDERR_FILENO
        && unsafe { libc::fstat(report, held.as_mut_ptr()) } == 0
        // SAFETY: fstat said it, filling `held` in.
        && unsafe { held.assume_init() }.st_mode & libc::S_IFMT == libc::S_IFIFO;
    // SAFETY: an open pipe handed to this process for this alone, owned from here on.
    piped.then(|| unsafe { OwnedFd::from_raw_fd(report) })
}

/// Says on `report` why the program is not started, for the wrapper outside to say as whoever
/// asked for the fence does, and exits as a fence that cannot be put up does.
fn refused(report: OwnedFd, why: &str) -> i32 {
    let _ = std::fs::File::from(report).write_all(why.as_bytes());
    exit::UNFENCED
}

/// `coganchor internal fence --relay`: reap orphans and forward signals inside the
/// namespace. Its exit takes every remaining process with it. Where the network is cut,
/// also carry loopback across the namespace's edge through `directory`. Where the program
/// cannot be started, say why on `report` ([`refused`]).
pub fn main(directory: Option<&str>, report: RawFd, argv: &[OsString]) -> i32 {
    let Some(report) = reporting(report) else {
        eprintln!("hmz internal fence: --report {report} is not a pipe this process holds");
        return exit::USAGE;
    };
    #[cfg(target_os = "linux")]
    if let Err(why) = init(report.as_raw_fd()) {
        return refused(report, &why);
    }
    let bridges = match directory.map(inside).transpose() {
        Ok(bridges) => bridges.unwrap_or_default(),
        Err(why) => return refused(report, &format!("cannot relay loopback: {why}")),
    };
    // Set up: there is nothing to say on it, and the program is not to hold it.
    drop(report);
    let mut program = std::process::Command::new(&argv[0]);
    program.args(&argv[1..]);
    use nix::sys::signal::SigSet;
    use std::os::unix::process::CommandExt;
    // The relay keeps setup signals pending until it can forward them. The child
    // must start with them unblocked even if it inherits the relay's mask.
    // SAFETY: pthread_sigmask is async-signal-safe.
    unsafe {
        program.pre_exec(|| SigSet::empty().thread_set_mask().map_err(io::Error::from));
    }
    // A signal sent during setup missed the program's process group. Cancel
    // before starting it, while the relay still has those signals blocked.
    if let Some(signal) = crate::fence::wrap::pending_stop() {
        return crate::fence::seat::Ended::Signal(signal as i32).status();
    }
    let status = match program.spawn() {
        Ok(child) => {
            let pid = child.id() as libc::pid_t;
            crate::fence::wrap::waited_aimed(pid, pid, Some(SigSet::empty()))
        }
        Err(why) => {
            eprintln!(
                "hmz internal fence: cannot run {}: {why}",
                Path::new(&argv[0]).display()
            );
            exit::NOT_INSTALLED
        }
    };
    for bridge in bridges {
        bridge.stop();
    }
    status
}

#[cfg(test)]
mod tests {
    use super::*;

    fn echo() -> u16 {
        let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
        let port = listener.local_addr().unwrap().port();
        thread::spawn(move || {
            for mut client in listener.incoming().flatten() {
                thread::spawn(move || {
                    let mut back = client.try_clone().unwrap();
                    let _ = io::copy(&mut client, &mut back);
                });
            }
        });
        port
    }

    fn free() -> u16 {
        TcpListener::bind(("127.0.0.1", 0))
            .unwrap()
            .local_addr()
            .unwrap()
            .port()
    }

    fn echoed(mut stream: Stream) -> Vec<u8> {
        stream.write_all(b"ping").unwrap();
        stream.shutdown(Shutdown::Write);
        let mut held = Vec::new();
        stream.read_to_end(&mut held).unwrap();
        held
    }

    /// A directory short enough for a Unix socket, wherever the tests run.
    fn short() -> tempfile::TempDir {
        tempfile::Builder::new()
            .prefix("hmz.")
            .tempdir_in("/tmp")
            .unwrap()
    }

    #[test]
    fn outside_carries_the_proxy_socket_to_the_proxy() {
        let dir = short();
        let through = dir.path().to_string_lossy().into_owned();
        let port = echo();
        let bridges = outside(&through, port, &[]).unwrap();

        let dialled = UnixStream::connect(format!("{through}/out-{port}.sock")).unwrap();

        assert_eq!(echoed(Stream::Unix(dialled)), b"ping");
        bridges.into_iter().for_each(Bridge::stop);
    }

    #[test]
    fn inside_carries_a_port_one_way_and_a_socket_the_other() {
        let dir = short();
        let through = dir.path().to_string_lossy().into_owned();
        let target = echo();
        // The outside's half of the proxy, standing in: its socket, passed on to the echo.
        let out = free();
        let outer = Bridge::start(
            unix(&format!("{through}/out-{out}.sock")).unwrap(),
            Far::Tcp(target),
        );
        // A port the program inside listens on: here the echo itself.
        std::fs::write(format!("{through}/in-{target}"), b"").unwrap();
        let bridges = inside(&through).unwrap();

        let dialled = TcpStream::connect(("127.0.0.1", out)).unwrap();
        assert_eq!(echoed(Stream::Tcp(dialled)), b"ping");
        let dialled = UnixStream::connect(format!("{through}/in-{target}.sock")).unwrap();
        assert_eq!(echoed(Stream::Unix(dialled)), b"ping");
        bridges.into_iter().chain([outer]).for_each(Bridge::stop);
    }

    #[test]
    fn a_far_side_not_listening_yet_is_waited_for() {
        let dir = short();
        let path = format!("{}/late.sock", dir.path().display());
        let later = path.clone();
        let started = thread::spawn(move || {
            thread::sleep(Duration::from_millis(200));
            let listener = UnixListener::bind(later).unwrap();
            let (mut taken, _) = listener.accept().unwrap();
            taken.write_all(b"hi").unwrap();
        });

        let mut dialled = Far::Unix(path).dial().unwrap();
        let mut said = [0u8; 2];
        dialled.read_exact(&mut said).unwrap();

        assert_eq!(&said, b"hi");
        started.join().unwrap();
    }
}

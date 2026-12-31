//! PID 1 in a bubblewrap fence. The relay closes inherited mount descriptors, refuses to
//! start the program while it holds any capability, passes signals to the program, collects
//! orphans and exits with the program. When the network is cut it also carries loopback
//! across the network namespace. Where it starts nothing it says why on a descriptor the
//! wrapper outside handed it, and the wrapper says it as whoever asked for the fence does.
//!
//! A fence that cuts the network under bubblewrap puts the program in a network namespace of
//! its own, whose loopback reaches nothing outside it. Two things still have to cross that
//! edge, each over Unix sockets, the one kind a network namespace does not hold apart:
//!
//! - *Out*: the proxy that is the one way out of every fence listens on this machine's
//!   loopback, and the program is told it is at that port on its own. Inside, a listener at
//!   that port passes each connection to `out-<port>.sock`, in a directory mounted on both
//!   sides of the edge; outside, a listener there, bound before the program starts, passes it
//!   on to the proxy.
//! - *In*: a CLI that serves itself to its driver at a port it was told to listen on listens on
//!   its namespace's loopback, where the driver cannot reach it. Outside, a listener at that
//!   port on this machine's loopback takes each connection and hands the inside one end of a
//!   socket pair joined to it, over the channel the relay was started holding ([`channel`]),
//!   naming the port; inside, the relay passes it on to that port.
//!
//! Outside, nothing is ever reached by a name in the directory: the program can change every
//! name there, and a name it changed would send the wrapper -- which is outside the wall, and
//! reaches whatever this user may -- wherever the program liked. What goes inside is only one
//! end of a connected socket pair, which can be connected nowhere else; and the relay holding
//! it is not dumpable, so that the program it starts cannot take it from the relay.
//!
//! What the program said before it ended is carried on once it has, by either side, before
//! that side ends too ([`part`]): the kernel would have delivered it, had nothing been between.
//!
//! The outside is [`outside`], kept by the wrapper that stays outside the wall; the inside is
//! [`main`], which is what `coganchor internal fence --relay` runs as the program bubblewrap
//! starts, before it runs the program it was given and waits for it.
//!
//! `bwrap` is started with no environment and from `/`, and the relay is handed the program's
//! environment and directory on a pipe instead ([`crate::fence::seat::hand`]): it starts the
//! program with that environment, in that directory as bubblewrap would have gone to it
//! ([`settled`]), so that the program finds itself as it always did.

use std::ffi::OsString;
use std::io::{self, Read, Write};
use std::net::{Shutdown, TcpListener, TcpStream};
use std::os::fd::{AsRawFd, FromRawFd, OwnedFd, RawFd};
use std::os::unix::net::{UnixListener, UnixStream};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Condvar, Mutex};
use std::thread;
use std::time::{Duration, Instant};

use crate::exit;

/// How long a connection waits for the far side of a bridge to be listening: the inside
/// starts listening a moment after the program's namespace is made, the program a moment after
/// that, and a driver may dial the port it was promised as soon as it has asked for it.
const PATIENCE: Duration = Duration::from_secs(30);

/// How long each side of the edge still carries the last words of a program that has ended, one
/// side after the other: all of them were said by then, and only a caller slow to read them
/// takes any time, or a process the program left behind that still holds its connection.
const PARTING: Duration = Duration::from_secs(1);

/// The same where this process was told to stop before the program had ended: what the program
/// said to that is passed on to whoever reads it, and nobody else is waited for.
const HURRIED: Duration = Duration::from_millis(250);

/// How often a wait for the last words looks whether it is to stop: a signal handler can wake
/// no waiting thread.
const LOOKED: Duration = Duration::from_millis(20);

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
}

impl AsRawFd for Listener {
    fn as_raw_fd(&self) -> RawFd {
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
    /// Inside the fence, at this port: one end of a fresh socket pair handed to the relay over
    /// the outside's end of the [`channel`], the other end what the connection is passed to.
    Inside(Arc<OwnedFd>, u16),
}

impl Far {
    /// Dials it, waiting for it to be listened at for as long as [`PATIENCE`]: a connection is
    /// taken on one side of the edge before anything need listen on the other, and is held as
    /// it would have waited to be answered.
    fn dial(&self, carried: &Carried) -> io::Result<Stream> {
        let until = Instant::now() + PATIENCE;
        loop {
            let tried = match self {
                Far::Tcp(port) => TcpStream::connect(("127.0.0.1", *port)).map(Stream::Tcp),
                Far::Unix(path) => UnixStream::connect(path).map(Stream::Unix),
                Far::Inside(channel, port) => UnixStream::pair().and_then(|(near, far)| {
                    hand(channel, *port, &far)?;
                    Ok(Stream::Unix(near))
                }),
            };
            match tried {
                Err(why)
                    if matches!(why.raw_os_error(), Some(libc::ENOENT | libc::ECONNREFUSED))
                        && Instant::now() < until
                        && !carried.parted(Duration::from_millis(50)) => {}
                done => return done,
            }
        }
    }
}

/// What a bridge has under way.
#[derive(Default)]
pub struct Carried {
    state: Mutex<Carrying>,
    changed: Condvar,
}

#[derive(Default)]
struct Carrying {
    /// The connections to the program whose answers may not all have been passed on.
    answering: usize,
    /// Whether the program has ended: nothing more is going to listen.
    ended: bool,
}

impl Carried {
    /// Waits `pause` out, or until the program ends; answers whether it has.
    fn parted(&self, pause: Duration) -> bool {
        let state = self.state.lock().unwrap();
        let (state, _) = self
            .changed
            .wait_timeout_while(state, pause, |state| !state.ended)
            .unwrap();
        state.ended
    }

    /// Says the program has ended.
    fn part(&self) {
        self.state.lock().unwrap().ended = true;
        self.changed.notify_all();
    }

    /// Waits until every answer has been passed on, `until`, or `stopped`.
    fn passed(&self, until: Instant, stopped: impl Fn() -> bool) {
        let mut state = self.state.lock().unwrap();
        while state.answering > 0 && !stopped() {
            let left = until.saturating_duration_since(Instant::now());
            if left.is_zero() {
                return;
            }
            state = self
                .changed
                .wait_timeout(state, left.min(LOOKED))
                .unwrap()
                .0;
        }
    }
}

/// One connection to the program, from before it is dialled until its answer is passed on.
struct Answer(Arc<Carried>);

impl Answer {
    fn awaited(carried: &Arc<Carried>) -> Answer {
        carried.state.lock().unwrap().answering += 1;
        Answer(Arc::clone(carried))
    }
}

impl Drop for Answer {
    fn drop(&mut self) {
        self.0.state.lock().unwrap().answering -= 1;
        self.0.changed.notify_all();
    }
}

/// A listener whose every connection is passed to another place, both ways; or the relay's end
/// of the [`channel`], whose every connection handed over it is passed to the port it names.
pub struct Bridge {
    taken: Arc<dyn AsRawFd + Send + Sync>,
    carried: Arc<Carried>,
}

impl Bridge {
    fn start(listener: Listener, far: Far) -> Bridge {
        let listener = Arc::new(listener);
        let taking = Arc::clone(&listener);
        let carried = Arc::<Carried>::default();
        let carrying = Arc::clone(&carried);
        thread::spawn(move || {
            while let Ok(client) = taking.accept() {
                let far = far.clone();
                let carrying = Arc::clone(&carrying);
                let answer = matches!(far, Far::Inside(..)).then(|| Answer::awaited(&carrying));
                thread::spawn(move || {
                    let dialled = far.dial(&carrying);
                    // Nothing of where it was passed is held beyond the connection itself.
                    drop(far);
                    if let Ok(dialled) = dialled {
                        splice(client, dialled, answer);
                    }
                });
            }
        });
        Bridge {
            taken: listener,
            carried,
        }
    }

    /// The bridge inside for the relay's end of the [`channel`]: each connection handed over
    /// it passed on to the port on this namespace's loopback that it names.
    fn handed(channel: OwnedFd) -> Bridge {
        let channel = Arc::new(channel);
        let taking = Shut(Arc::clone(&channel));
        let carried = Arc::<Carried>::default();
        let carrying = Arc::clone(&carried);
        thread::spawn(move || {
            while let Some((client, port)) = taken(&taking.0) {
                let carrying = Arc::clone(&carrying);
                let answer = Answer::awaited(&carrying);
                // A connection no thread can be had for is dropped, and the next one taken.
                let _ = thread::Builder::new().spawn(move || {
                    if let Ok(dialled) = Far::Tcp(port).dial(&carrying) {
                        splice(Stream::Unix(client), dialled, Some(answer));
                    }
                });
            }
        });
        Bridge {
            taken: channel,
            carried,
        }
    }

    /// Stops taking connections; those already passed, which it answers, go on until either
    /// side ends.
    fn stop(self) -> Arc<Carried> {
        self.carried.part();
        // SAFETY: shutting down a socket this bridge holds open, which wakes its accept.
        unsafe { libc::shutdown(self.taken.as_raw_fd(), libc::SHUT_RDWR) };
        self.carried
    }
}

/// Ends the bridges of a program that has ended, in a process that ends with it: no connection
/// is taken any more, and what the program had answered on those it had is passed on first, for
/// no longer than [`PARTING`], or [`HURRIED`] where this process was told to stop while the
/// program ran ([`asked`](crate::fence::wrap::asked)), nor once it is told to stop now
/// ([`stopped`](crate::fence::wrap::stopped)).
pub fn part(bridges: Vec<Bridge>) {
    let hurried = crate::fence::wrap::asked();
    let until = Instant::now() + if hurried { HURRIED } else { PARTING };
    for one in stop(bridges) {
        one.passed(until, crate::fence::wrap::stopped);
    }
}

/// Stops the bridges: no connection is taken any more, and those already passed go on for as
/// long as this process does.
pub fn stop(bridges: Vec<Bridge>) -> Vec<Arc<Carried>> {
    bridges.into_iter().map(Bridge::stop).collect()
}

/// The relay's end of the [`channel`], shut once nothing takes from it any more, however that
/// came about: whatever the wrapper hands from then on is refused at once, rather than left to
/// wait on a channel nobody reads.
struct Shut(Arc<OwnedFd>);

impl Drop for Shut {
    fn drop(&mut self) {
        // SAFETY: shutting down a socket this bridge holds open.
        unsafe { libc::shutdown(self.0.as_raw_fd(), libc::SHUT_RDWR) };
    }
}

/// The channel the wrapper outside hands the relay inside each connection taken at a port the
/// program listens on: the outside's end, and the relay's. Made outside, as a socket pair that
/// keeps each message apart and can be connected to nothing else. Only where bubblewrap
/// puts fences up: on Linux.
pub fn channel() -> io::Result<(OwnedFd, OwnedFd)> {
    #[cfg(target_os = "linux")]
    {
        use nix::sys::socket::{AddressFamily, SockFlag, SockType, socketpair};
        socketpair(
            AddressFamily::Unix,
            SockType::SeqPacket,
            None,
            SockFlag::SOCK_CLOEXEC,
        )
        .map_err(io::Error::from)
    }
    #[cfg(not(target_os = "linux"))]
    {
        Err(io::ErrorKind::Unsupported.into())
    }
}

/// Gives every send on `socket` up after `patience`.
fn waiting(socket: &OwnedFd, patience: Duration) -> io::Result<()> {
    let limit = libc::timeval {
        tv_sec: patience.as_secs() as libc::time_t,
        tv_usec: patience.subsec_micros() as libc::suseconds_t,
    };
    // SAFETY: `limit` is a timeval that outlives the call, and its size is the one given.
    let set = unsafe {
        libc::setsockopt(
            socket.as_raw_fd(),
            libc::SOL_SOCKET,
            libc::SO_SNDTIMEO,
            (&raw const limit).cast(),
            std::mem::size_of::<libc::timeval>() as libc::socklen_t,
        )
    };
    if set != 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(())
}

/// Hands `end` to the relay over the outside's end of the [`channel`], naming `port`.
fn hand(channel: &OwnedFd, port: u16, end: &UnixStream) -> io::Result<()> {
    use nix::sys::socket::{ControlMessage, MsgFlags, sendmsg};
    use std::io::IoSlice;
    // A relay that has gone is an error to say, never a signal to die of.
    #[cfg(target_os = "linux")]
    let flags = MsgFlags::MSG_NOSIGNAL;
    #[cfg(not(target_os = "linux"))]
    let flags = MsgFlags::empty();
    let named = port.to_be_bytes();
    let fds = [end.as_raw_fd()];
    loop {
        match sendmsg::<()>(
            channel.as_raw_fd(),
            &[IoSlice::new(&named)],
            &[ControlMessage::ScmRights(&fds)],
            flags,
            None,
        ) {
            Err(nix::errno::Errno::EINTR) => {}
            done => return done.map(drop).map_err(io::Error::from),
        }
    }
}

/// The next connection handed over the relay's end of the [`channel`], with the port it names;
/// `None` once the outside's end is closed, or the channel is shut.
fn taken(channel: &OwnedFd) -> Option<(UnixStream, u16)> {
    use nix::sys::socket::{ControlMessageOwned, MsgFlags, recvmsg};
    use std::io::IoSliceMut;
    // Each end taken is the relay's alone, never the program's.
    #[cfg(target_os = "linux")]
    let flags = MsgFlags::MSG_CMSG_CLOEXEC;
    #[cfg(not(target_os = "linux"))]
    let flags = MsgFlags::empty();
    loop {
        let mut named = [0u8; 2];
        let mut space = nix::cmsg_space!([RawFd; 1]);
        let mut buffer = [IoSliceMut::new(&mut named)];
        let (said, fds) =
            match recvmsg::<()>(channel.as_raw_fd(), &mut buffer, Some(&mut space), flags) {
                Err(nix::errno::Errno::EINTR) => continue,
                Err(_) => return None,
                Ok(message) => {
                    let fds: Vec<OwnedFd> = message
                        .cmsgs()
                        .into_iter()
                        .flatten()
                        .flat_map(|cmsg| match cmsg {
                            ControlMessageOwned::ScmRights(fds) => fds,
                            _ => Vec::new(),
                        })
                        // SAFETY: the kernel just installed each of these for this process.
                        .map(|fd| unsafe { OwnedFd::from_raw_fd(fd) })
                        .collect();
                    (message.bytes, fds)
                }
            };
        match (said, <[OwnedFd; 1]>::try_from(fds)) {
            (0, _) => return None,
            (2, Ok([end])) => return Some((UnixStream::from(end), u16::from_be_bytes(named))),
            // Not one the outside hands: dropped, with whatever it carried.
            _ => {}
        }
    }
}

/// Carries bytes both ways between two streams until both sides have done sending: a side
/// that stops sending has the other's writing half shut, so that the far end may still answer.
/// Where `other` takes nothing more, all that it said is still passed on before `one` is shut:
/// it had said it, whatever `one` goes on sending. `answer` is let go of once it has been.
fn splice(one: Stream, other: Stream, answer: Option<Answer>) {
    let (Ok(one_back), Ok(other_back), Ok(shut)) =
        (one.try_clone(), other.try_clone(), one.try_clone())
    else {
        return;
    };
    // Set by whichever comes first: `other` taking nothing more, or having said all. The second
    // of them ends `one`.
    let over = Arc::new(AtomicBool::new(false));
    let said = Arc::clone(&over);
    let back = thread::spawn(move || {
        let (mut source, mut sink) = (other_back, one_back);
        match pump(&mut source, &mut sink) {
            Pumped::All => {
                sink.shutdown(Shutdown::Write);
                if said.swap(true, Ordering::SeqCst) {
                    sink.shutdown(Shutdown::Both);
                }
            }
            Pumped::Unread | Pumped::Unwritten => {
                source.shutdown(Shutdown::Both);
                sink.shutdown(Shutdown::Both);
            }
        }
        drop(answer);
    });
    let (mut source, mut sink) = (one, other);
    match pump(&mut source, &mut sink) {
        Pumped::All => sink.shutdown(Shutdown::Write),
        Pumped::Unread => {
            source.shutdown(Shutdown::Both);
            sink.shutdown(Shutdown::Both);
        }
        Pumped::Unwritten => {
            sink.shutdown(Shutdown::Write);
            if over.swap(true, Ordering::SeqCst) {
                shut.shutdown(Shutdown::Both);
            }
            // Read, for nobody: a socket closed with something unread drops what it has yet to
            // send.
            let _ = io::copy(&mut source, &mut io::sink());
        }
    }
    let _ = back.join();
}

/// How a direction of a connection came to its end.
enum Pumped {
    /// The source said all it had to.
    All,
    /// The source could not be read.
    Unread,
    /// The sink took no more.
    Unwritten,
}

fn pump(source: &mut Stream, sink: &mut Stream) -> Pumped {
    let mut held = vec![0u8; 8192];
    loop {
        let read = match source.read(&mut held) {
            Ok(0) => return Pumped::All,
            Ok(read) => read,
            Err(why) if why.kind() == io::ErrorKind::Interrupted => continue,
            Err(_) => return Pumped::Unread,
        };
        if sink.write_all(&held[..read]).is_err() {
            return Pumped::Unwritten;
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
/// `directory`, bound before anything inside starts and passed on to the proxy at `proxy`; and,
/// where the program listens on ports, each of them on this machine's loopback, handed to the
/// inside over the outside's end of the [`channel`] that `inward` names with them.
pub fn outside(
    directory: &str,
    proxy: u16,
    inward: Option<(&[u16], OwnedFd)>,
) -> io::Result<Vec<Bridge>> {
    // A connection waits to be handed in no longer than it would wait to be dialled: a send
    // that finds the channel full gives up after PATIENCE.
    let inward = inward
        .map(|(listen, channel)| {
            waiting(&channel, PATIENCE)?;
            Ok::<_, io::Error>((listen, Arc::new(channel)))
        })
        .transpose()?;
    let mut listeners = vec![(
        unix(&format!("{directory}/out-{proxy}.sock"))?,
        Far::Tcp(proxy),
    )];
    if let Some((listen, channel)) = &inward {
        for port in *listen {
            listeners.push((tcp(*port)?, Far::Inside(Arc::clone(channel), *port)));
        }
    }
    Ok(listeners
        .into_iter()
        .map(|(listener, far)| Bridge::start(listener, far))
        .collect())
}

/// The bridges inside the namespace for the proxy's socket that `directory` holds, started.
pub fn inside(directory: &str) -> io::Result<Vec<Bridge>> {
    let mut names: Vec<String> = std::fs::read_dir(directory)?
        .filter_map(Result::ok)
        .map(|entry| entry.file_name().to_string_lossy().into_owned())
        .collect();
    names.sort();
    let mut listeners = Vec::new();
    for name in names {
        if let Some(port) = name
            .strip_prefix("out-")
            .and_then(|rest| rest.strip_suffix(".sock"))
            .and_then(|said| said.parse::<u16>().ok())
        {
            listeners.push((tcp(port)?, Far::Unix(format!("{directory}/{name}"))));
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

/// Start as PID 1, before opening any sockets or starting any threads, keeping the descriptors
/// the wrapper handed this process (`kept`); or say why the program cannot be started.
#[cfg(target_os = "linux")]
fn init(kept: &[RawFd]) -> Result<(), String> {
    let unstarted = |why: io::Error| format!("cannot start the relay: {why}");
    let inherited = |fd: libc::c_int| fd > libc::STDERR_FILENO && !kept.contains(&fd);
    // bubblewrap passes the descriptors it mounted from on to us. Close them before
    // anything else runs, so none is left in /proc/1/fd: every span above standard error
    // between the descriptors kept.
    let mut held: Vec<u32> = kept
        .iter()
        .filter_map(|&fd| u32::try_from(fd).ok())
        .filter(|&fd| fd > 2)
        .collect();
    held.sort_unstable();
    held.dedup();
    let mut spans = Vec::with_capacity(held.len() + 1);
    let mut low = 3;
    for fd in held {
        spans.push((low, fd - 1));
        low = fd + 1;
    }
    spans.push((low, u32::MAX));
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
    let [effective, permitted, inheritable] = crate::fence::capabilities()
        .map_err(|why| format!("cannot read the fence's capabilities: {why}"))?;
    if effective | permitted | inheritable == 0 {
        return Ok(());
    }
    Err(format!(
        "bubblewrap did not drop the fence's capabilities (effective {effective:#x}, \
         permitted {permitted:#x}, inheritable {inheritable:#x})"
    ))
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

/// The relay's end of the [`channel`] the wrapper handed this process, taken and kept from the
/// program it starts; or why `inward` names none.
fn receiving(inward: RawFd) -> io::Result<OwnedFd> {
    let mut held = std::mem::MaybeUninit::<libc::stat>::uninit();
    // SAFETY: fstat only writes what it says of the descriptor into `held`.
    let socket = inward > libc::STDERR_FILENO
        && unsafe { libc::fstat(inward, held.as_mut_ptr()) } == 0
        // SAFETY: fstat said it, filling `held` in.
        && unsafe { held.assume_init() }.st_mode & libc::S_IFMT == libc::S_IFSOCK;
    if !socket {
        return Err(io::Error::other(format!(
            "--inward {inward} is not a socket this process holds"
        )));
    }
    // SAFETY: an open socket handed to this process for this alone, owned from here on.
    let channel = unsafe { OwnedFd::from_raw_fd(inward) };
    // Handed down open, and kept from the program, which is no end of it.
    // SAFETY: setting a flag of a descriptor this process owns.
    if unsafe { libc::fcntl(inward, libc::F_SETFD, libc::FD_CLOEXEC) } != 0 {
        return Err(io::Error::last_os_error());
    }
    // It, and every end handed in over it, is a socket of this machine's network namespace,
    // which nothing inside may take from the relay: a process that is not dumpable is traced,
    // and its descriptors taken, only with a capability nothing inside holds. Set before the
    // program starts, which is dumpable again once it has run.
    #[cfg(target_os = "linux")]
    {
        // SAFETY: integer arguments only.
        if unsafe { libc::prctl(libc::PR_SET_DUMPABLE, 0, 0, 0, 0) } != 0 {
            return Err(io::Error::last_os_error());
        }
    }
    Ok(channel)
}

/// The program's standard input the wrapper handed this process, taken and kept from the program
/// but as that: a descriptor it holds above the standard streams, or `None` where `input` names
/// none.
fn feeding(input: RawFd) -> Option<OwnedFd> {
    // SAFETY: setting a flag of a descriptor; on one that is not open it fails `EBADF`.
    let held = input > libc::STDERR_FILENO
        && unsafe { libc::fcntl(input, libc::F_SETFD, libc::FD_CLOEXEC) } == 0;
    // SAFETY: an open descriptor handed to this process for this alone, owned from here on.
    held.then(|| unsafe { OwnedFd::from_raw_fd(input) })
}

/// Says on `report` why the program is not started, for the wrapper outside to say as whoever
/// asked for the fence does, and exits as a fence that cannot be put up does.
fn refused(report: OwnedFd, why: &str) -> i32 {
    let _ = std::fs::File::from(report).write_all(why.as_bytes());
    exit::UNFENCED
}

/// Goes where bubblewrap itself would have started the program, once its root is in place,
/// had it been started in the program's directory: from `/`, to `named`, the directory as
/// bubblewrap names it (`bubblewrap::named`), else to the `HOME` of `env`, else stays at `/`;
/// and says where in `env`'s `PWD`, as bubblewrap says it.
fn settled(named: &Path, env: &mut Vec<(OsString, OsString)>) {
    let home = env
        .iter()
        .find(|(name, _)| name == "HOME")
        .map(|(_, home)| PathBuf::from(home));
    let _ = std::env::set_current_dir("/");
    let gone = [Some(named.to_owned()), home]
        .into_iter()
        .flatten()
        .find(|dir| std::env::set_current_dir(dir).is_ok())
        .unwrap_or_else(|| PathBuf::from("/"));
    match env.iter_mut().find(|(name, _)| name == "PWD") {
        Some(slot) => slot.1 = gone.into_os_string(),
        None => env.push(("PWD".into(), gone.into_os_string())),
    }
}

/// The descriptors the wrapper outside hands the relay.
#[derive(Debug, Default)]
pub struct Handed {
    /// `--report`: a pipe to say on why the program is not started.
    pub report: RawFd,
    /// `--inward`: the relay's end of the [`channel`].
    pub inward: Option<RawFd>,
    /// `--ready`: a pipe to say on that the fence is up.
    pub ready: Option<RawFd>,
    /// `--seat`: the pipe the program's environment and directory are handed over on.
    pub seat: Option<RawFd>,
    /// `--input`: the program's standard input, where it is not the relay's own.
    pub input: Option<RawFd>,
}

/// `coganchor internal fence --relay`: reap orphans and forward signals inside the
/// namespace. Its exit takes every remaining process with it. Where the network is cut,
/// also carry loopback across the namespace's edge: through `directory` out, and over
/// `inward`, the relay's end of the [`channel`], in. The program is started with the
/// environment and in the directory the pipe `seat` hands over, where there is one
/// ([`settled`]), and with `input` as its standard input, where that is handed over, which the
/// relay then keeps no copy of. Where the program cannot be started, say why on `report`
/// ([`refused`]); once it is set up, just before it starts the program, say so on `ready` with
/// one byte: the fence is up.
pub fn main(directory: Option<&str>, handed: &Handed, argv: &[OsString]) -> i32 {
    let &Handed {
        report,
        inward,
        ready,
        seat,
        input,
    } = handed;
    let Some(report) = reporting(report) else {
        eprintln!("hmz internal fence: --report {report} is not a pipe this process holds");
        return exit::USAGE;
    };
    let ready = match ready.map(|fd| reporting(fd).ok_or(fd)).transpose() {
        Ok(ready) => ready,
        Err(fd) => {
            eprintln!("hmz internal fence: --ready {fd} is not a pipe this process holds");
            return exit::USAGE;
        }
    };
    let input = match input.map(|fd| feeding(fd).ok_or(fd)).transpose() {
        Ok(input) => input,
        Err(fd) => {
            eprintln!("hmz internal fence: --input {fd} is not a descriptor this process holds");
            return exit::USAGE;
        }
    };
    #[cfg(target_os = "linux")]
    {
        let kept: Vec<RawFd> = std::iter::once(report.as_raw_fd())
            .chain(inward)
            .chain(ready.as_ref().map(AsRawFd::as_raw_fd))
            .chain(seat)
            .chain(input.as_ref().map(AsRawFd::as_raw_fd))
            .collect();
        if let Err(why) = init(&kept) {
            return refused(report, &why);
        }
    }
    let seated = match seat.map(crate::fence::seat::handed).transpose() {
        Ok(seated) => seated.map(|(mut env, named)| {
            settled(&named, &mut env);
            env
        }),
        Err(why) => {
            return refused(
                report,
                &format!("cannot take the program's environment: {why}"),
            );
        }
    };
    let carried = directory.map(inside).transpose().and_then(|out| {
        let handed = inward.map(receiving).transpose()?.map(Bridge::handed);
        Ok(out.into_iter().flatten().chain(handed).collect::<Vec<_>>())
    });
    let bridges = match carried {
        Ok(bridges) => bridges,
        Err(why) => return refused(report, &format!("cannot relay loopback: {why}")),
    };
    // Set up: there is nothing to say on it, and the program is not to hold it.
    drop(report);
    let mut program = std::process::Command::new(&argv[0]);
    program.args(&argv[1..]);
    if let Some(input) = input {
        program.stdin(input);
    }
    if let Some(env) = seated {
        // Its whole environment: not this process's, which bubblewrap and this one's own start
        // gave a `PWD` and a `PATH` of theirs.
        program.env_clear().envs(env);
    }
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
    // The fence is up, and nothing of its setup is left to fail: said, and the descriptor
    // closed before the program could hold it.
    if let Some(ready) = ready {
        let _ = std::fs::File::from(ready).write_all(b"!");
    }
    let spawned = program.spawn();
    // Its standard input as this process holds it for it.
    drop(program);
    match spawned {
        Ok(child) => {
            let pid = child.id() as libc::pid_t;
            let parting = || part(bridges);
            crate::fence::wrap::waited_aimed(pid, pid, Some(SigSet::empty()), || {}, parting)
        }
        Err(why) => {
            eprintln!(
                "hmz internal fence: cannot run {}: {why}",
                Path::new(&argv[0]).display()
            );
            exit::NOT_INSTALLED
        }
    }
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
        let bridges = outside(&through, port, None).unwrap();

        let dialled = UnixStream::connect(format!("{through}/out-{port}.sock")).unwrap();

        assert_eq!(echoed(Stream::Unix(dialled)), b"ping");
        part(bridges);
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn inside_carries_a_port_out_and_a_handed_connection_in() {
        let dir = short();
        let through = dir.path().to_string_lossy().into_owned();
        let target = echo();
        // The outside's half of the proxy, standing in: its socket, passed on to the echo.
        // `inside` binds the port that socket's name says, one free a moment ago: where
        // another process has taken it since, another is tried.
        let (out, outer, bridges) = (0..20)
            .find_map(|_| {
                let out = TcpListener::bind(("127.0.0.1", 0))
                    .unwrap()
                    .local_addr()
                    .unwrap()
                    .port();
                let name = format!("{through}/out-{out}.sock");
                let outer = Bridge::start(unix(&name).unwrap(), Far::Tcp(target));
                match inside(&through) {
                    Ok(bridges) => Some((out, outer, bridges)),
                    Err(why) if why.kind() == io::ErrorKind::AddrInUse => {
                        outer.stop();
                        std::fs::remove_file(name).unwrap();
                        None
                    }
                    Err(why) => panic!("{why}"),
                }
            })
            .expect("a free port");
        // The relay's end of the channel, and a connection handed over it for a port the
        // program inside listens on: here the echo itself.
        let (inward, relay) = channel().unwrap();
        let handed = Bridge::handed(relay);

        let dialled = TcpStream::connect(("127.0.0.1", out)).unwrap();
        assert_eq!(echoed(Stream::Tcp(dialled)), b"ping");
        let dialled = Far::Inside(Arc::new(inward), target)
            .dial(&Carried::default())
            .unwrap();
        assert_eq!(echoed(dialled), b"ping");
        part(bridges.into_iter().chain([outer, handed]).collect());
    }

    /// The wrapper outside ends as bubblewrap does, which is as soon as the program has.
    #[cfg(target_os = "linux")]
    #[test]
    fn what_was_answered_is_passed_on_before_the_outside_ends() {
        for _ in 0..200 {
            let (inward, relay) = channel().unwrap();
            let listener = TcpListener::bind(("127.0.0.1", 0)).unwrap();
            let port = listener.local_addr().unwrap().port();
            let bridge =
                Bridge::start(Listener::Tcp(listener), Far::Inside(Arc::new(inward), port));
            let carried = Arc::clone(&bridge.carried);
            let mut client = TcpStream::connect(("127.0.0.1", port)).unwrap();
            let (mut end, named) = taken(&relay).unwrap();
            assert_eq!(named, port);
            end.write_all(b"ping").unwrap();
            drop((end, relay));

            part(vec![bridge]);

            assert_eq!(carried.state.lock().unwrap().answering, 0);
            client
                .set_read_timeout(Some(Duration::from_secs(30)))
                .unwrap();
            let mut said = Vec::new();
            client.read_to_end(&mut said).unwrap();
            assert_eq!(said, b"ping");
        }
    }

    /// A stop cuts the wait for the last words short, however much of it is left.
    #[test]
    fn a_stop_ends_the_wait_for_the_last_words() {
        let carried = Arc::<Carried>::default();
        let _answer = Answer::awaited(&carried);
        let begun = Instant::now();
        carried.passed(begun + Duration::from_secs(60), || {
            begun.elapsed() > Duration::from_millis(100)
        });
        assert!(begun.elapsed() < Duration::from_secs(30));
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

        let mut dialled = Far::Unix(path).dial(&Carried::default()).unwrap();
        let mut said = [0u8; 2];
        dialled.read_exact(&mut said).unwrap();

        assert_eq!(&said, b"hi");
        started.join().unwrap();
    }
}

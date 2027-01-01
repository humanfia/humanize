//! TCP tunnels opened for a client. Port of the tunnel half of
//! `hmz.coganchor.serve.sessions`. [Unit 2]
//!
//! `CONNECT {host, port}` connects from this machine (30 s timeout, every address tried),
//! relays the client's `CHUNK`s out and the socket's bytes back as `CHUNK`s on `Data`, shuts
//! the socket's writing half on the client's `END`, and closes with `RSP {}` when the remote
//! side ends.
//!
//! `TunnelSession` connects on a thread of its own but has the connection's reader wait, up to
//! the same 30 s, for the socket before relaying a chunk. Here the reader does not wait on the
//! connecting: what the client sends before the socket is up is queued (in memory, unbounded)
//! and sent, in order, once it is, from a thread of its own while the answer is read. Once
//! open, a chunk is written from the reader, as `TunnelSession` writes it.
//!
//! A name that does not resolve is an `ERR` carrying `getaddrinfo`'s own code as the errno
//! (`EAI_NONAME` and the like, negative on Linux) with `gai_strerror`'s message, as Python's
//! `socket.gaierror` carries them; `EAI_SYSTEM` carries the errno behind it. A name that
//! resolves to no address is `EHOSTUNREACH`, and a connection that times out `ETIMEDOUT`.

use std::ffi::{CStr, CString};
use std::io::{self, Read, Write};
use std::net::{Ipv4Addr, Ipv6Addr, Shutdown, SocketAddr, SocketAddrV4, SocketAddrV6, TcpStream};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

use serde_json::Value;

use crate::anchor::{Outbox, Sink};
use crate::proto::{CHUNK_SIZE, Frame, Meta, RemoteError, Stream};

/// How long one address is given to accept the connection, as `create_connection` gives it.
const CONNECT_TIMEOUT: Duration = Duration::from_secs(30);

/// How long a tunnel that is to end waits until its socket takes more of what was sent before. A
/// far side that is only busy for a moment still has all of it. One that reads nothing for longer
/// does not, nor may one that reads very slowly, as its system says that there is room only once
/// there is a good deal: either is told by a reset that it has not ([`Shared::cut`]).
const STALLED: Duration = Duration::from_secs(5);

/// How long a write waits at a time, before it is asked whether the tunnel is to end.
const LOOKING: Duration = Duration::from_millis(200);

/// Told once the tunnel's connection is made, or why it could not be.
pub type Opened = Box<dyn FnOnce(Result<(), RemoteError>) + Send>;

/// Opens the tunnel `request` asks for, as exchange `id`.
pub fn connect(
    id: u64,
    request: &Meta,
    outbox: Arc<dyn Outbox>,
) -> Result<Box<dyn Sink>, RemoteError> {
    connect_telling(id, request, outbox, None)
}

/// Opens the tunnel as [`connect`] does, telling `opened` once its connection is made or has
/// failed; a failure told there is not sent to `outbox` as well.
pub fn connect_telling(
    id: u64,
    request: &Meta,
    outbox: Arc<dyn Outbox>,
    opened: Option<Opened>,
) -> Result<Box<dyn Sink>, RemoteError> {
    let invalid = |what: &str| RemoteError::new(libc::EINVAL, what.to_owned());
    let host = request
        .get("host")
        .and_then(Value::as_str)
        .ok_or_else(|| invalid("host must be a string"))?
        .to_owned();
    // `int(request["port"])` takes a number, a whole float, or its spelling.
    let port = match request.get("port") {
        Some(Value::Number(said)) => said.as_u64().or_else(|| {
            said.as_f64()
                .filter(|port| port.fract() == 0.0 && *port >= 0.0)
                .map(|port| port as u64)
        }),
        Some(Value::String(said)) => said.trim().parse::<u64>().ok(),
        _ => None,
    }
    .and_then(|port| u16::try_from(port).ok())
    .ok_or_else(|| invalid("port must be a port number"))?;

    let shared = Arc::new(Shared {
        state: Mutex::new(State::Connecting {
            queued: Vec::new(),
            ended: false,
            cancelled: false,
        }),
        done: AtomicBool::new(false),
        leaving: Arc::default(),
        cut: AtomicBool::new(false),
    });
    {
        let shared = Arc::clone(&shared);
        thread::Builder::new()
            .name(format!("tunnel-{id}"))
            .spawn(move || {
                let reply = match relay(id, &host, port, &shared, &*outbox, opened) {
                    Ok(()) => Some(Frame::reply(id, Meta::new(), Vec::new())),
                    Err(Some(error)) => Some(Frame::error(id, &error)),
                    Err(None) => None,
                };
                if let Some(reply) = reply {
                    let _ = outbox.send(reply);
                }
                shared.done.store(true, Ordering::SeqCst);
            })
            .map_err(|e| RemoteError::from_io(&e, None))?;
    }
    Ok(Box::new(TunnelSink { shared }))
}

/// Where the tunnel's socket stands.
enum State {
    /// Still connecting: what the client has sent so far, whether it has ended, and whether
    /// the connection has gone.
    Connecting {
        queued: Vec<Vec<u8>>,
        ended: bool,
        cancelled: bool,
    },
    Open(Arc<TcpStream>),
    Closed,
}

/// What the tunnel's thread shares with its sink.
struct Shared {
    state: Mutex<State>,
    /// Whether the closing `RSP` (or `ERR`) has been sent.
    done: AtomicBool,
    /// Whether the tunnel is to end: a far side that takes nothing is waited for no more.
    leaving: Arc<AtomicBool>,
    /// Whether the far side does not have all that was sent, and is told so.
    cut: AtomicBool,
}

impl Shared {
    fn state(&self) -> std::sync::MutexGuard<'_, State> {
        self.state.lock().unwrap_or_else(|e| e.into_inner())
    }

    /// Ends both halves of the tunnel's socket, unless it is [`Shared::cut`].
    fn shut(&self, socket: &TcpStream) {
        if !self.cut.load(Ordering::SeqCst) {
            let _ = socket.shutdown(Shutdown::Both);
        }
    }

    /// Closes the tunnel, of whose data some is not sent, by a reset in place of an end, which
    /// would say that what came is the whole.
    fn cut(&self, socket: &TcpStream) {
        let at_once = libc::linger {
            l_onoff: 1,
            l_linger: 0,
        };
        let _ = nix::sys::socket::setsockopt(socket, nix::sys::socket::sockopt::Linger, &at_once);
        self.cut.store(true, Ordering::SeqCst);
        *self.state() = State::Closed;
        // Its thread reads no more then, and closes it. Nothing is said to the far side before.
        let _ = socket.shutdown(Shutdown::Read);
    }

    /// Sends all of `data`, waiting for the far side to take it, or, once the tunnel is to end,
    /// no longer than [`STALLED`] for it to take any more: [`Shared::cut`] then.
    fn send(&self, mut socket: &TcpStream, mut data: &[u8]) -> io::Result<()> {
        use io::ErrorKind::{Interrupted, TimedOut, WouldBlock, WriteZero};

        // Since when it took nothing, and was to end.
        let mut stalled = None;
        while !data.is_empty() {
            match socket.write(data) {
                Ok(0) => return Err(WriteZero.into()),
                Ok(sent) => {
                    data = &data[sent..];
                    stalled = None;
                }
                Err(error) => match error.kind() {
                    Interrupted => {}
                    WouldBlock | TimedOut if !self.leaving.load(Ordering::SeqCst) => {}
                    WouldBlock | TimedOut
                        if stalled.get_or_insert_with(Instant::now).elapsed() < STALLED => {}
                    WouldBlock | TimedOut => {
                        self.cut(socket);
                        return Err(error);
                    }
                    _ => return Err(error),
                },
            }
        }
        Ok(())
    }
}

/// Connects, has what was queued meanwhile sent, and relays the remote side's bytes until it
/// ends. A failure to connect told to `opened` fails with `None`.
fn relay(
    id: u64,
    host: &str,
    port: u16,
    shared: &Arc<Shared>,
    outbox: &dyn Outbox,
    opened: Option<Opened>,
) -> Result<(), Option<RemoteError>> {
    let socket = match open(host, port, shared) {
        Ok(socket) => Arc::new(socket),
        Err(error) => {
            *shared.state() = State::Closed;
            return Err(match opened {
                Some(tell) => {
                    tell(Err(error));
                    None
                }
                None => Some(error),
            });
        }
    };
    if let Some(tell) = opened {
        tell(Ok(()));
    }
    // The queue is sent from a thread of its own, so that the remote side's answer is read
    // meanwhile: a peer that answers before it reads on would otherwise wait on this thread
    // as it waits on the peer.
    let flusher = {
        let socket = Arc::clone(&socket);
        let shared = Arc::clone(shared);
        thread::Builder::new()
            .name(format!("tunnel-out-{id}"))
            .spawn(move || flush(&socket, &shared))
    };
    if flusher.is_err() {
        flush(&socket, shared);
    }
    let mut buffer = vec![0u8; CHUNK_SIZE];
    loop {
        match (&*socket).read(&mut buffer) {
            Ok(0) => break,
            // What had come before is still read then, and more for as long as the far side writes.
            Ok(_) if shared.cut.load(Ordering::SeqCst) => break,
            Ok(n) => {
                let _ = outbox.send(Frame::chunk(id, Stream::Data, buffer[..n].to_vec()));
            }
            Err(error) if error.kind() == io::ErrorKind::Interrupted => {}
            Err(_) => break,
        }
    }
    *shared.state() = State::Closed;
    shared.shut(&socket);
    Ok(())
}

/// Sends what the client queued while connecting, batch by batch and outside the lock, so the
/// connection's reader only ever queues behind it; once the queue is empty the tunnel is open
/// and later chunks are written as they come.
fn flush(socket: &Arc<TcpStream>, shared: &Shared) {
    loop {
        let batch = {
            let mut state = shared.state();
            let State::Connecting {
                queued,
                ended,
                cancelled,
            } = &mut *state
            else {
                return;
            };
            if *cancelled {
                let whole = queued.is_empty();
                *state = State::Closed;
                drop(state);
                if !whole {
                    shared.cut(socket);
                }
                shared.shut(socket);
                return;
            }
            if queued.is_empty() {
                let ended = *ended;
                *state = State::Open(Arc::clone(socket));
                if ended {
                    let _ = socket.shutdown(Shutdown::Write);
                }
                return;
            }
            std::mem::take(queued)
        };
        for data in batch {
            if shared.send(socket, &data).is_err() {
                *shared.state() = State::Closed;
                shared.shut(socket);
                return;
            }
        }
    }
}

/// A connection to `host:port`, trying every address it resolves to, made blocking, a write for
/// [`LOOKING`] at a time. The connection going meanwhile stops the trying.
fn open(host: &str, port: u16, shared: &Shared) -> Result<TcpStream, RemoteError> {
    let mut last = None;
    for address in resolve(host, port)? {
        if matches!(
            *shared.state(),
            State::Connecting {
                cancelled: true,
                ..
            }
        ) {
            return Err(RemoteError::errno(libc::ECONNABORTED));
        }
        match TcpStream::connect_timeout(&address, CONNECT_TIMEOUT) {
            Ok(socket) => {
                socket
                    .set_nonblocking(false)
                    .and_then(|()| socket.set_read_timeout(None))
                    .and_then(|()| socket.set_write_timeout(Some(LOOKING)))
                    .map_err(|e| RemoteError::from_io(&e, None))?;
                return Ok(socket);
            }
            Err(error) if error.kind() == io::ErrorKind::TimedOut => {
                last = Some(RemoteError::errno(libc::ETIMEDOUT));
            }
            Err(error) => last = Some(RemoteError::from_io(&error, None)),
        }
    }
    Err(last.unwrap_or_else(|| {
        RemoteError::new(libc::EHOSTUNREACH, "getaddrinfo returns an empty list")
    }))
}

/// Every stream address `host` has, in `getaddrinfo`'s order; its failure carries the `EAI_*`
/// code as the errno, as `socket.gaierror` does.
fn resolve(host: &str, port: u16) -> Result<Vec<SocketAddr>, RemoteError> {
    let node =
        CString::new(host).map_err(|_| RemoteError::new(libc::EINVAL, "embedded null byte"))?;
    let service = CString::new(port.to_string()).expect("digits have no NUL");
    // SAFETY: an all-zero addrinfo is a valid set of hints.
    let mut hints: libc::addrinfo = unsafe { std::mem::zeroed() };
    hints.ai_family = libc::AF_UNSPEC;
    hints.ai_socktype = libc::SOCK_STREAM;
    let mut list = std::mem::MaybeUninit::<*mut libc::addrinfo>::uninit();
    // SAFETY: every pointer is valid for the call; the list is freed below.
    let rc =
        unsafe { libc::getaddrinfo(node.as_ptr(), service.as_ptr(), &hints, list.as_mut_ptr()) };
    if rc != 0 {
        if rc == libc::EAI_SYSTEM {
            return Err(RemoteError::from_io(&io::Error::last_os_error(), None));
        }
        // SAFETY: gai_strerror returns a static string.
        let message = unsafe { CStr::from_ptr(libc::gai_strerror(rc)) };
        return Err(RemoteError::new(rc, message.to_string_lossy()));
    }
    // SAFETY: a successful getaddrinfo wrote the list's head, possibly null.
    let found = unsafe { list.assume_init() };
    let mut addresses = Vec::new();
    let mut at = found;
    // SAFETY: `at` walks the list getaddrinfo returned, which is alive until freed below.
    while let Some(info) = unsafe { at.as_ref() } {
        // SAFETY: each non-null `ai_addr` is sized for its family.
        unsafe {
            if info.ai_addr.is_null() {
                at = info.ai_next;
                continue;
            }
            match info.ai_family {
                libc::AF_INET => {
                    let addr = &*(info.ai_addr as *const libc::sockaddr_in);
                    addresses.push(SocketAddr::V4(SocketAddrV4::new(
                        Ipv4Addr::from(u32::from_be(addr.sin_addr.s_addr)),
                        u16::from_be(addr.sin_port),
                    )));
                }
                libc::AF_INET6 => {
                    let addr = &*(info.ai_addr as *const libc::sockaddr_in6);
                    addresses.push(SocketAddr::V6(SocketAddrV6::new(
                        Ipv6Addr::from(addr.sin6_addr.s6_addr),
                        u16::from_be(addr.sin6_port),
                        addr.sin6_flowinfo,
                        addr.sin6_scope_id,
                    )));
                }
                _ => {}
            }
            at = info.ai_next;
        }
    }
    if !found.is_null() {
        // SAFETY: `found` came from getaddrinfo and is freed once.
        unsafe { libc::freeaddrinfo(found) };
    }
    Ok(addresses)
}

/// A tunnel, as the connection sees it.
struct TunnelSink {
    shared: Arc<Shared>,
}

impl Sink for TunnelSink {
    /// Sends a chunk (whatever its stream) to the remote side, or queues it while connecting.
    /// A send that fails tears the socket down, which ends the tunnel.
    fn feed(&mut self, _stream: Stream, body: &[u8]) -> Result<(), RemoteError> {
        let socket = match &mut *self.shared.state() {
            State::Connecting { queued, .. } => {
                queued.push(body.to_vec());
                return Ok(());
            }
            State::Open(socket) => Arc::clone(socket),
            State::Closed => return Ok(()),
        };
        if self.shared.send(&socket, body).is_err() {
            self.shared.shut(&socket);
        }
        Ok(())
    }

    fn end(&mut self, _stream: Stream) -> Result<(), RemoteError> {
        match &mut *self.shared.state() {
            State::Connecting { ended, .. } => *ended = true,
            State::Open(socket) => {
                let _ = socket.shutdown(Shutdown::Write);
            }
            State::Closed => {}
        }
        Ok(())
    }

    fn is_done(&self) -> bool {
        self.shared.done.load(Ordering::SeqCst)
    }

    fn leaving(&self) -> Option<Arc<AtomicBool>> {
        Some(Arc::clone(&self.shared.leaving))
    }

    fn shutdown(&mut self) {
        self.shared.leaving.store(true, Ordering::SeqCst);
        match &mut *self.shared.state() {
            State::Connecting { cancelled, .. } => *cancelled = true,
            State::Open(socket) => {
                let _ = socket.shutdown(Shutdown::Both);
            }
            State::Closed => {}
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::proto::Kind;
    use std::net::TcpListener;

    /// Held by each test binding a port: a port one test lets go of could otherwise be the
    /// next another binds, and its listener then accept a connection meant to be refused.
    static PORTS: Mutex<()> = Mutex::new(());

    fn ports() -> std::sync::MutexGuard<'static, ()> {
        PORTS.lock().unwrap_or_else(|e| e.into_inner())
    }

    #[derive(Default)]
    struct Recorder(Mutex<Vec<Frame>>);

    impl Outbox for Recorder {
        fn send(&self, frame: Frame) -> Result<(), crate::proto::ProtocolError> {
            self.0.lock().unwrap().push(frame);
            Ok(())
        }
    }

    impl Recorder {
        fn closed(&self) -> Vec<Frame> {
            let deadline = Instant::now() + Duration::from_secs(40);
            loop {
                let frames = self.0.lock().unwrap().clone();
                if frames
                    .iter()
                    .any(|f| matches!(f.kind, Kind::Rsp | Kind::Err))
                {
                    return frames;
                }
                assert!(Instant::now() < deadline, "no reply: {frames:?}");
                thread::sleep(Duration::from_millis(10));
            }
        }
    }

    fn tunnel(host: &str, port: u16) -> (Box<dyn Sink>, Arc<Recorder>) {
        let recorder = Arc::new(Recorder::default());
        let outbox: Arc<dyn Outbox> = recorder.clone();
        let meta = crate::meta! {"host" => host, "port" => port};
        (connect(3, &meta, outbox).unwrap(), recorder)
    }

    #[test]
    fn relays_both_ways() {
        let _ports = ports();
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let echo = thread::spawn(move || {
            let (mut peer, _) = listener.accept().unwrap();
            let mut said = Vec::new();
            peer.read_to_end(&mut said).unwrap();
            peer.write_all(&said).unwrap();
            said
        });
        // Fed at once, most likely while still connecting: queued, then sent in order.
        let (mut sink, out) = tunnel("localhost", port);
        sink.feed(Stream::Data, b"ping ").unwrap();
        sink.feed(Stream::Stdin, b"pong").unwrap();
        sink.end(Stream::Data).unwrap();
        assert_eq!(echo.join().unwrap(), b"ping pong");
        let frames = out.closed();
        let back: Vec<u8> = frames
            .iter()
            .filter(|f| f.kind == Kind::Chunk)
            .inspect(|f| assert_eq!(f.stream(), Stream::Data))
            .flat_map(|f| f.body.clone())
            .collect();
        assert_eq!(back, b"ping pong");
        let last = frames.last().unwrap();
        assert_eq!((last.kind, &last.meta), (Kind::Rsp, &Meta::new()));
        assert!(frames.iter().all(|f| f.kind != Kind::End));
        assert!(sink.is_done());
    }

    /// A peer echoing as it reads answers long before it has read what was queued; the queue
    /// is sent while the answer is read, or each side would wait on the other.
    #[test]
    fn a_large_queue_is_sent_while_the_answer_is_read() {
        let _ports = ports();
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let echo = thread::spawn(move || {
            let (mut peer, _) = listener.accept().unwrap();
            let mut buffer = [0u8; 4096];
            loop {
                match peer.read(&mut buffer).unwrap() {
                    0 => return,
                    n => peer.write_all(&buffer[..n]).unwrap(),
                }
            }
        });
        let (mut sink, out) = tunnel("127.0.0.1", port);
        let piece = vec![7u8; CHUNK_SIZE];
        for _ in 0..128 {
            sink.feed(Stream::Data, &piece).unwrap();
        }
        sink.end(Stream::Data).unwrap();
        echo.join().unwrap();
        let frames = out.closed();
        let back: usize = frames.iter().map(|f| f.body.len()).sum();
        assert_eq!(back, 128 * CHUNK_SIZE);
        assert_eq!(frames.last().unwrap().kind, Kind::Rsp);
    }

    #[test]
    fn relays_after_connecting() {
        let _ports = ports();
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let (mut sink, out) = tunnel("127.0.0.1", port);
        let (mut peer, _) = listener.accept().unwrap();
        // Given a moment, the socket is open and the chunk is written straight away.
        thread::sleep(Duration::from_millis(200));
        sink.feed(Stream::Data, b"x").unwrap();
        let mut one = [0u8; 1];
        peer.read_exact(&mut one).unwrap();
        assert_eq!(&one, b"x");
        drop(peer);
        assert_eq!(out.closed().last().unwrap().kind, Kind::Rsp);
    }

    #[test]
    fn a_refused_connection_is_an_error() {
        let _ports = ports();
        // A port just let go of refuses, unless a test running alongside has taken it since:
        // then the tunnel opens, and another port is tried.
        for _ in 0..10 {
            let port = {
                let listener = TcpListener::bind("127.0.0.1:0").unwrap();
                listener.local_addr().unwrap().port()
            };
            let (_sink, out) = tunnel("127.0.0.1", port);
            let frames = out.closed();
            let last = frames.last().unwrap();
            if last.kind == Kind::Err {
                assert_eq!(RemoteError::from_meta(&last.meta).errno, libc::ECONNREFUSED);
                return;
            }
        }
        panic!("every port tried was taken");
    }

    #[test]
    fn a_name_that_does_not_resolve_carries_its_eai_code() {
        let error = resolve("no-such-host.invalid", 80).unwrap_err();
        assert_ne!(error.errno, 0);
        assert!(!error.strerror.is_empty());
    }

    #[test]
    fn a_malformed_request_is_einval() {
        let outbox: Arc<dyn Outbox> = Arc::new(Recorder::default());
        for meta in [
            crate::meta! {"port" => 80},
            crate::meta! {"host" => "localhost"},
            crate::meta! {"host" => "localhost", "port" => 70000},
        ] {
            let error = connect(1, &meta, Arc::clone(&outbox)).err().unwrap();
            assert_eq!(error.errno, libc::EINVAL);
        }
    }
}

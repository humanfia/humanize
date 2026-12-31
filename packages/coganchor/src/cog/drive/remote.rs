//! Commands on the target: the short ones a turn settles itself with (`_exchanged`, `_ran`,
//! `_status`), and the CLI itself with this process's streams (`_drives`).
//!
//! Everything goes through [`Remote`], which [`RemoteClient`] answers in a session and a
//! recording fake answers in tests.

use std::io::Write;
use std::os::fd::RawFd;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::mpsc::{self, Receiver, RecvTimeoutError};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

use serde_json::Value;
use tokio::sync::watch;

use crate::client::{Event, Exchange, RemoteClient};
use crate::fence::seat::Started;
use crate::proto::{CHUNK_SIZE, Meta, RemoteError, Stream};

/// How long a short command may take (`_SETTLING`): generous, since each is a round trip to a
/// machine that may be far away, and bounded, since a target that stopped answering must read
/// as one that has rather than hang the turn.
pub(crate) const SETTLING: Duration = Duration::from_secs(120);

/// What a status has added to it to say a signal ended the command (`_SIGNALLED`).
const SIGNALLED: i64 = 128;

/// How long the thread carrying stdin waits before looking again at whether the turn is over
/// (`_LOOKING`), so that it ends when the turn does rather than holding this process's input.
const LOOKING: Duration = Duration::from_millis(200);

/// What a native turn asks of the anchor.
pub(crate) trait Remote {
    /// Shakes hands.
    fn start(&self) -> Result<(), RemoteError>;
    /// The `HELLO` reply.
    fn info(&self) -> Meta;
    /// Starts a command: `request` is the `EXEC` metadata without `op`.
    fn exec(&self, request: Meta) -> Result<Running, RemoteError>;

    /// How many times the turn was given up on from the keyboard so far.
    fn interrupts(&self) -> usize {
        0
    }

    /// Takes the signals aimed at this process for the CLI `feed` reaches, while what this
    /// answers is held.
    fn onward(&self, feed: Arc<dyn Feed>) -> std::io::Result<Option<Onward>> {
        let _ = feed;
        Ok(None)
    }

    /// The CLI's fence there was put up with `backend`, or `open` for one that holds nothing
    /// there, as the target said before the CLI wrote anything; `None` where its output, or its
    /// end, came first, so that nothing will be said.
    fn fenced(&self, backend: Option<&str>) {
        let _ = backend;
    }

    /// The CLI started: `taken` is how much of its input its pipe there took so far.
    fn takes(&self, taken: watch::Receiver<u64>) {
        let _ = taken;
    }

    /// The CLI has ended, or was given up on: nothing reads its input any more.
    fn over(&self) {}
}

/// A command started on the target.
pub(crate) struct Running {
    /// What arrives on it, ending with `Event::Done`.
    pub events: Receiver<Event>,
    /// What is sent to it, from any thread.
    pub feed: Arc<dyn Feed>,
    /// How many bytes of its standard input its pipe took so far ([`Exchange::taken`]).
    pub taken: watch::Receiver<u64>,
}

/// The sending half of a command on the target (`ExecHandle`).
pub(crate) trait Feed: Send + Sync {
    /// Sends bytes to its stdin.
    fn send(&self, body: &[u8]) -> Result<(), RemoteError>;
    /// Ends its stdin.
    fn end(&self) -> Result<(), RemoteError>;
    /// Sends its process group a signal.
    fn signal(&self, signal: i32) -> Result<(), RemoteError>;
}

/// An [`Exchange`] whose events were taken out of it, shared between the threads feeding it.
struct Fed(Mutex<Exchange>);

impl Fed {
    fn held(&self) -> std::sync::MutexGuard<'_, Exchange> {
        self.0
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
    }
}

impl Feed for Fed {
    fn send(&self, body: &[u8]) -> Result<(), RemoteError> {
        self.held().send(Stream::Stdin, body)
    }

    fn end(&self) -> Result<(), RemoteError> {
        self.held().end(Stream::Stdin)
    }

    fn signal(&self, signal: i32) -> Result<(), RemoteError> {
        self.held().signal(signal)
    }
}

impl Remote for RemoteClient {
    fn start(&self) -> Result<(), RemoteError> {
        RemoteClient::start(self).map(|_| ())
    }

    fn info(&self) -> Meta {
        RemoteClient::info(self)
    }

    fn exec(&self, request: Meta) -> Result<Running, RemoteError> {
        let mut exchange = self.start_exec(request)?;
        let events = std::mem::replace(&mut exchange.events, mpsc::channel().1);
        Ok(Running {
            events,
            taken: exchange.taken.clone(),
            feed: Arc::new(Fed(Mutex::new(exchange))),
        })
    }
}

/// The `EXEC` metadata `RemoteClient.start_exec` sends, keys in its order: no `program` of
/// its own, no terminal.
pub(super) fn request(argv: &[String], cwd: &str, env: Meta, fence: Option<&Meta>) -> Meta {
    let mut meta = Meta::new();
    meta.insert("argv".into(), Value::from(argv.to_vec()));
    meta.insert("program".into(), Value::Null);
    meta.insert("cwd".into(), Value::from(cwd));
    meta.insert("env".into(), Value::Object(env));
    meta.insert("tty".into(), Value::Bool(false));
    meta.insert("winsize".into(), Value::Null);
    meta.insert(
        "fence".into(),
        fence.map_or(Value::Null, |said| Value::Object(said.clone())),
    );
    meta
}

/// The error a connection lost mid-command reads as.
fn lost() -> RemoteError {
    RemoteError::new(libc::EPIPE, "connection to the target lost")
}

/// What a command on the target exited with, as a shell reports it (`_status`): its own
/// status, or 128 plus the signal that killed it; 1 where the target said neither.
pub(super) fn status(result: &Meta) -> i32 {
    if let Some(signal) = result.get("signal").filter(|said| !said.is_null()) {
        return (SIGNALLED + signal.as_i64().unwrap_or(0)) as i32;
    }
    result.get("exit_code").and_then(Value::as_i64).unwrap_or(1) as i32
}

/// Runs one short command on the target, held to `fence` where one is given (the CLI's as the
/// target is told it, less the ports it may listen on), and waits, at most `within`, for the
/// whole of what it wrote to stdout (`_exchanged`). One stuck past that is killed there as well
/// as given up on here.
pub(super) fn exchanged(
    remote: &dyn Remote,
    argv: &[String],
    cwd: &str,
    feeding: &[u8],
    within: Duration,
    fence: Option<&Meta>,
) -> anyhow::Result<(i32, Vec<u8>)> {
    let seen = remote.interrupts();
    let running = remote.exec(request(argv, cwd, Meta::new(), fence))?;
    // A frame apiece, at the size the protocol carries one in.
    for piece in feeding.chunks(CHUNK_SIZE) {
        running.feed.send(piece)?;
    }
    running.feed.end()?;
    let until = Instant::now() + within;
    let mut said = Vec::new();
    loop {
        if remote.interrupts() != seen {
            return Err(Interrupted.into());
        }
        let left = until.saturating_duration_since(Instant::now());
        match running.events.recv_timeout(left.min(LOOKING)) {
            Ok(Event::Chunk(Stream::Stdout, data)) => said.extend_from_slice(&data),
            Ok(Event::Chunk(..) | Event::End(_) | Event::Fenced(_)) => {}
            Err(RecvTimeoutError::Timeout) if !left.is_zero() => {}
            Ok(Event::Done(Ok(result))) => return Ok((status(&result), said)),
            Ok(Event::Done(Err(error))) => return Err(error.into()),
            Err(RecvTimeoutError::Timeout) => {
                let _ = running.feed.signal(libc::SIGKILL);
                anyhow::bail!(
                    "the target did not answer '{}' in {:.0}s",
                    argv[0],
                    within.as_secs_f64()
                );
            }
            Err(RecvTimeoutError::Disconnected) => return Err(lost().into()),
        }
    }
}

/// Runs one short command, held to nothing, and answers its status and the line it said,
/// trimmed (`_ran`).
pub(super) fn ran(
    remote: &dyn Remote,
    argv: &[String],
    cwd: &str,
    feeding: &[u8],
) -> anyhow::Result<(i32, String)> {
    let (status, said) = exchanged(remote, argv, cwd, feeding, SETTLING, None)?;
    Ok((status, String::from_utf8_lossy(&said).trim().to_owned()))
}

/// A turn given up on from the keyboard: `^C` before the CLI runs, or twice while it does.
/// What `KeyboardInterrupt` is in the Python, which exits 130 once the turn is tidied.
#[derive(Debug, thiserror::Error)]
#[error("interrupted")]
pub(super) struct Interrupted;

/// Where the CLI's streams come from and go to.
pub(crate) struct Io<'a> {
    /// What is carried to its stdin, read from the descriptor byte for byte.
    pub stdin: RawFd,
    pub stdout: &'a mut dyn Write,
    pub stderr: &'a mut dyn Write,
}

/// Runs the CLI on the target with this process's streams, and waits for it (`_drives`):
/// byte for byte and never waiting for a line, since the backends this exists for frame their
/// own protocol over these streams. Its status, or 128 plus the signal that killed it.
pub(super) fn drives(
    remote: &dyn Remote,
    argv: &[String],
    cwd: &str,
    environ: Meta,
    fence: Option<&Meta>,
    callback: Option<String>,
    io: &mut Io<'_>,
) -> anyhow::Result<i32> {
    let seen = remote.interrupts();
    let mut asked = request(argv, cwd, environ, fence);
    if let Some(callback) = callback {
        asked.insert("callback".into(), Value::from(callback));
    }
    let running = remote.exec(asked)?;
    remote.takes(running.taken.clone());
    let onward = remote.onward(running.feed.clone())?;
    let done = Arc::new(AtomicBool::new(false));
    let (over, ended) = mpsc::channel::<()>();
    {
        let (feed, done, fd) = (running.feed.clone(), done.clone(), io.stdin);
        thread::Builder::new()
            .name("hmz-anchor-stdin".into())
            .spawn(move || {
                upward(fd, &*feed, &done);
                // The far end may be gone already, which ends the input all the same.
                let _ = feed.end();
                drop(over);
            })?;
    }
    // What fenced it is said once, before anything it writes: as the target says it, or as
    // nothing where what it writes comes first.
    let mut told = false;
    let mut tell = |backend: Option<&str>| {
        if !std::mem::replace(&mut told, true) {
            remote.fenced(backend);
        }
    };
    let outcome = loop {
        if remote.interrupts() != seen {
            break Err(Interrupted.into());
        }
        match running.events.recv_timeout(LOOKING) {
            Ok(Event::Chunk(Stream::Stderr, data)) => {
                tell(None);
                let _ = io.stderr.write_all(&data);
                let _ = io.stderr.flush();
            }
            Ok(Event::Chunk(_, data)) => {
                tell(None);
                let _ = io.stdout.write_all(&data);
                let _ = io.stdout.flush();
            }
            Ok(Event::Fenced(backend)) => tell(Some(&backend)),
            Ok(Event::End(_)) | Err(RecvTimeoutError::Timeout) => {}
            Ok(Event::Done(result)) => break result.map(|said| status(&said)).map_err(Into::into),
            Err(RecvTimeoutError::Disconnected) => break Err(lost().into()),
        }
    };
    tell(None);
    done.store(true, Ordering::SeqCst);
    remote.over();
    drop(onward);
    let _ = ended.recv_timeout(LOOKING * 2);
    outcome
}

/// Carries what this process is given to the CLI until there is no more or the turn is over:
/// watched for rather than read into, so the thread ends when the turn does.
fn upward(fd: RawFd, feed: &dyn Feed, done: &AtomicBool) {
    let mut buffer = vec![0u8; CHUNK_SIZE];
    while !done.load(Ordering::SeqCst) {
        let mut watched = libc::pollfd {
            fd,
            events: libc::POLLIN,
            revents: 0,
        };
        // SAFETY: one valid pollfd.
        let ready = unsafe { libc::poll(&mut watched, 1, LOOKING.as_millis() as libc::c_int) };
        if ready < 0 {
            if nix::errno::Errno::last() == nix::errno::Errno::EINTR {
                continue;
            }
            return;
        }
        if ready == 0 {
            continue;
        }
        // SAFETY: reading into a buffer of the length given.
        let got = unsafe { libc::read(fd, buffer.as_mut_ptr().cast(), buffer.len()) };
        if got < 0 {
            if nix::errno::Errno::last() == nix::errno::Errno::EINTR {
                continue;
            }
            return; // stdin closed under us, which is the end of the input either way
        }
        if got == 0 || feed.send(&buffer[..got as usize]).is_err() {
            return;
        }
    }
}

// ---------------------------------------------------------------- signals

/// The CLI a turn's signals go on to: what queues them for the thread that sends them there,
/// and the signals sent on to it already.
type Onwards = (mpsc::Sender<i32>, Vec<i32>);

/// What a turn's signals are, and where they go.
#[derive(Default)]
struct Shared {
    /// Signals that gave the turn up rather than being sent on to the CLI.
    interrupts: AtomicUsize,
    /// While the CLI runs, what queues its signals for its thread, and the signals sent on to
    /// it already: the first of each alone, so that the queue holds one of each at most.
    cli: Mutex<Option<Onwards>>,
}

impl Shared {
    /// One signal sent to the turn (`onward` in `_drives`, and `KeyboardInterrupt`).
    ///
    /// While the CLI runs, the first of each is sent on to it, which is what stops a turn
    /// stopped by hand; a second `SIGINT` or `SIGTERM`, or one before the CLI runs or after it
    /// ended, gives the turn up. Any other signal no CLI is there to take is nothing to it.
    ///
    /// Never waits: one sent on is queued, in the order heard, for the CLI's own thread to
    /// send ([`Signals::onward`]), since sending may wait for room on the command's channel and
    /// a turn's control channel hears its signals on a thread of its runtime, which may not.
    fn heard(&self, signal: i32) {
        {
            let mut cli = self
                .cli
                .lock()
                .unwrap_or_else(|poisoned| poisoned.into_inner());
            if let Some((queue, forwarded)) = cli.as_mut()
                && !forwarded.contains(&signal)
            {
                forwarded.push(signal);
                let _ = queue.send(signal);
                return;
            }
        }
        if signal == libc::SIGINT || signal == libc::SIGTERM {
            self.interrupts.fetch_add(1, Ordering::SeqCst);
        }
    }
}

/// A turn's signals: those its control channel's `turn.signal` sends it, taken from no
/// process-wide handler -- the cog runs other turns beside it -- and the CLI they go on to
/// while it runs ([`Signals::onward`]).
#[derive(Clone, Default)]
pub struct Signals {
    shared: Arc<Shared>,
}

impl Signals {
    /// The signals of a turn about to start.
    pub fn handed() -> Signals {
        Signals::default()
    }

    /// One signal sent to the turn.
    pub fn heard(&self, signal: i32) {
        self.shared.heard(signal);
    }

    /// How many times the turn was given up on so far.
    pub fn interrupts(&self) -> usize {
        self.shared.interrupts.load(Ordering::SeqCst)
    }

    /// Gives the turn up, as a second `^C` does.
    #[cfg(test)]
    pub fn interrupt(&self) {
        self.shared.interrupts.fetch_add(1, Ordering::SeqCst);
    }

    /// Sends the turn's signals on to the CLI `feed` reaches, until what this answers is
    /// dropped: by a thread of the CLI's own, one at a time in the order they were heard.
    pub(crate) fn onward(&self, feed: Arc<dyn Feed>) -> std::io::Result<Onward> {
        let (queue, queued) = mpsc::channel::<i32>();
        thread::Builder::new()
            .name("hmz-anchor-signals".into())
            .spawn(move || {
                // Every signal heard while the CLI ran, a turn's stop too, which may give the
                // turn up before it is sent: the queue ends with the CLI, and the thread once
                // it has sent what it holds.
                for signal in queued {
                    if let Err(why) = feed.signal(signal) {
                        tracing::debug!(
                            "could not forward signal {signal} to remote command: {why}"
                        );
                    }
                }
            })?;
        *self
            .shared
            .cli
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner()) = Some((queue, Vec::new()));
        Ok(Onward {
            shared: self.shared.clone(),
        })
    }
}

/// The CLI the turn's signals go on to while it runs; none once dropped, after which nothing
/// more is queued for it: what was heard while it ran is still sent, and its thread then ends.
pub(crate) struct Onward {
    shared: Arc<Shared>,
}

impl Drop for Onward {
    fn drop(&mut self) {
        *self
            .shared
            .cli
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner()) = None;
    }
}

/// A connection with the turn's signals beside it, and whoever is told what fenced its CLI.
pub(crate) struct Watched<'a> {
    pub remote: &'a dyn Remote,
    pub signals: &'a Signals,
    pub started: Option<&'a Started>,
}

impl Remote for Watched<'_> {
    fn start(&self) -> Result<(), RemoteError> {
        self.remote.start()
    }

    fn info(&self) -> Meta {
        self.remote.info()
    }

    fn exec(&self, request: Meta) -> Result<Running, RemoteError> {
        self.remote.exec(request)
    }

    fn interrupts(&self) -> usize {
        self.signals.interrupts()
    }

    fn onward(&self, feed: Arc<dyn Feed>) -> std::io::Result<Option<Onward>> {
        self.signals.onward(feed).map(Some)
    }

    fn fenced(&self, backend: Option<&str>) {
        if let Some(started) = self.started {
            if let Some(backend) = backend {
                started.reported(backend, false);
            }
            started.release();
        }
    }

    fn takes(&self, taken: watch::Receiver<u64>) {
        if let Some(started) = self.started {
            started.takes(taken);
        }
    }

    fn over(&self) {
        if let Some(started) = self.started {
            started.over();
        }
    }
}

#[cfg(test)]
mod tests {
    use std::sync::Condvar;

    use super::*;

    /// Remembers the signals it was sent, in order; while it holds, a `SIGSTOP` waits to be let
    /// go, as a send waits for room on a command's channel.
    #[derive(Default)]
    struct Signalled {
        sent: Mutex<Vec<i32>>,
        holding: Mutex<bool>,
        let_go: Condvar,
    }

    impl Signalled {
        /// What it was sent, once that is `count` signals, or after ten seconds.
        fn sent(&self, count: usize) -> Vec<i32> {
            let until = Instant::now() + Duration::from_secs(10);
            while self.sent.lock().unwrap().len() < count && Instant::now() < until {
                thread::sleep(Duration::from_millis(5));
            }
            self.sent.lock().unwrap().clone()
        }

        fn hold(&self, holding: bool) {
            *self.holding.lock().unwrap() = holding;
            self.let_go.notify_all();
        }
    }

    impl Feed for Signalled {
        fn send(&self, _: &[u8]) -> Result<(), RemoteError> {
            Ok(())
        }

        fn end(&self) -> Result<(), RemoteError> {
            Ok(())
        }

        fn signal(&self, signal: i32) -> Result<(), RemoteError> {
            if signal == libc::SIGSTOP {
                let mut holding = self.holding.lock().unwrap();
                while *holding {
                    holding = self.let_go.wait(holding).unwrap();
                }
            }
            self.sent.lock().unwrap().push(signal);
            Ok(())
        }
    }

    /// Sends the signals it is sent on as a command's exchange does: waiting for room on a
    /// channel of the edge's runtime, which no thread of a runtime may do.
    struct Queued(tokio::sync::mpsc::Sender<i32>);

    impl Feed for Queued {
        fn send(&self, _: &[u8]) -> Result<(), RemoteError> {
            Ok(())
        }

        fn end(&self) -> Result<(), RemoteError> {
            Ok(())
        }

        fn signal(&self, signal: i32) -> Result<(), RemoteError> {
            self.0
                .blocking_send(signal)
                .map_err(|_| RemoteError::new(libc::EPIPE, "the command is gone"))
        }
    }

    #[test]
    fn the_first_signal_goes_to_the_cli_and_a_second_interrupt_gives_the_turn_up() {
        let signals = Signals::handed();
        let feed = Arc::new(Signalled::default());
        // Before the CLI runs, ^C gives the turn up.
        signals.heard(libc::SIGINT);
        assert_eq!(signals.interrupts(), 1);
        let onward = signals.onward(feed.clone()).unwrap();
        for signal in [libc::SIGINT, libc::SIGTERM, libc::SIGINT] {
            signals.heard(signal);
        }
        assert_eq!(signals.interrupts(), 2);
        assert_eq!(feed.sent(2), [libc::SIGINT, libc::SIGTERM]);
        drop(onward);
        signals.heard(libc::SIGTERM);
        assert_eq!(
            signals.interrupts(),
            3,
            "nothing goes to a CLI that is over"
        );
    }

    #[tokio::test]
    async fn signals_go_on_to_the_cli_in_the_order_heard_however_long_one_takes() {
        let signals = Signals::handed();
        let feed = Arc::new(Signalled::default());
        let onward = signals.onward(feed.clone()).unwrap();
        feed.hold(true);
        let letting_go = {
            let feed = feed.clone();
            thread::spawn(move || {
                thread::sleep(Duration::from_millis(100));
                feed.hold(false);
            })
        };
        // Heard on a thread of a runtime, as by the turn's control channel: a pause, a continue,
        // and `turn.stop`'s two SIGINTs, which give the turn up at once and end it before the
        // first is sent.
        signals.heard(libc::SIGSTOP);
        signals.heard(libc::SIGCONT);
        signals.heard(libc::SIGINT);
        signals.heard(libc::SIGINT);
        assert_eq!(signals.interrupts(), 1);
        drop(onward);
        letting_go.join().unwrap();
        assert_eq!(
            feed.sent(3),
            [libc::SIGSTOP, libc::SIGCONT, libc::SIGINT],
            "all it heard while it ran, in order"
        );
    }

    #[tokio::test]
    async fn a_signal_heard_on_a_thread_of_a_runtime_still_reaches_the_cli() {
        let signals = Signals::handed();
        let (sender, mut received) = tokio::sync::mpsc::channel(1);
        let _onward = signals.onward(Arc::new(Queued(sender))).unwrap();
        signals.heard(libc::SIGTERM);
        let got = tokio::time::timeout(Duration::from_secs(10), received.recv()).await;
        assert_eq!(got.unwrap(), Some(libc::SIGTERM));
    }
}

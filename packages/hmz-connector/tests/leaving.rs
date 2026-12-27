//! What a `p2p` listener does with its carriers: whom it lets through (REQ-CON-005, INV-CON-002),
//! and what becomes of them as it is told to end (REQ-CON-006). The listener is this program,
//! started again, and its peers meet it by files: no public host is met.

use std::io::Write as _;
use std::path::PathBuf;
use std::process::Stdio;
use std::process::{Child, Command, ExitStatus};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use async_trait::async_trait;
use hmz_connector::net::Secret;
use hmz_connector::net::p2p::{IceServer, IceServers};
use hmz_connector::net::psk;
use hmz_connector::p2p::media::{AnswerFn, Medium, OpensFn, SeedFn};
use hmz_connector::p2p::racing::dial;
use nix::sys::signal::{Signal, kill};
use nix::unistd::Pid;
use tokio::io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader};
use tokio::net::UnixListener;
use tokio::runtime::Runtime;

/// Where the listener meets its peers: set for this program alone when it is one.
const MEETS_IN: &str = "MEETS_IN";
/// Where the one that dials meets the listener, likewise.
const DIALS_IN: &str = "DIALS_IN";

/// A medium of files: an offer lies under the name of its room, and its answer beside it. It may
/// have a program told to end once that has answered, before the answer is passed on.
struct Files(PathBuf, Option<Pid>);

impl Files {
    fn put(&self, name: &str, said: &[u8]) {
        let made = self.0.join(format!("{name}.made"));
        std::fs::write(&made, said).unwrap();
        std::fs::rename(made, self.0.join(name)).unwrap();
    }
}

#[async_trait]
impl Medium for Files {
    fn name(&self) -> &'static str {
        "files"
    }

    async fn serve(&self, room: [u8; 20], answer: AnswerFn, _seed: SeedFn) {
        let served = std::fs::OpenOptions::new()
            .append(true)
            .create(true)
            .open(self.0.with_file_name("served"));
        writeln!(served.unwrap(), "{}", hex::encode(room)).unwrap();
        loop {
            // None where it has no descriptor left, as a test may have it.
            for found in std::fs::read_dir(&self.0).into_iter().flatten().flatten() {
                let name = found.file_name().into_string().unwrap();
                if name.starts_with(&hex::encode(room))
                    && name.ends_with(".offer")
                    && let Ok(offer) = std::fs::read(found.path())
                    && let Some(said) = answer(offer).await
                {
                    self.put(&name.replace(".offer", ".answer"), &said);
                }
            }
            tokio::time::sleep(Duration::from_millis(20)).await;
        }
    }

    async fn ask(
        &self,
        room: [u8; 20],
        offer: Vec<u8>,
        _seed: SeedFn,
        opens: OpensFn,
    ) -> anyhow::Result<Vec<u8>> {
        let name = format!("{}-{}", hex::encode(room), rand::random::<u64>());
        self.put(&format!("{name}.offer"), &offer);
        loop {
            if let Ok(said) = std::fs::read(self.0.join(format!("{name}.answer")))
                && opens(&said)
            {
                if let Some(program) = self.1 {
                    kill(program, Signal::SIGTERM).unwrap();
                }
                return Ok(said);
            }
            tokio::time::sleep(Duration::from_millis(20)).await;
        }
    }
}

/// The listener itself, where `begun` starts this program for it; nothing in a run of the tests.
#[test]
fn listens() {
    let Some(at) = std::env::var_os(MEETS_IN) else {
        return;
    };
    tells();
    let at = PathBuf::from(at);
    let given = at.with_file_name("given");
    let media: Vec<Arc<dyn Medium>> = vec![Arc::new(Files(at, None))];
    // What the settings name is written down, and none of it is asked.
    let servers = |set: &[IceServer]| {
        let named: Vec<_> = set.iter().flat_map(|one| one.urls.clone()).collect();
        let mut kept = std::fs::OpenOptions::new();
        let mut kept = kept.append(true).create(true).open(&given).unwrap();
        writeln!(kept, "[{}]", named.join(" ")).unwrap();
        IceServers::none()
    };
    ends(hmz_connector::p2p::listen(media, servers));
}

/// `hmz-connector stdio --route p2p`, where `Dialing` starts this program for it.
#[test]
fn dials() {
    let Some(at) = std::env::var_os(DIALS_IN) else {
        return;
    };
    tells();
    let media: Vec<Arc<dyn Medium>> = vec![Arc::new(Files(at.into(), None))];
    ends(hmz_connector::stdio::run_meeting(Some("p2p"), || {
        (media, IceServers::none())
    }));
}

/// Ends this program with what a part of it answers, from within its runtime as the program does:
/// one that is dropped waits for whoever reads the standard input.
fn ends(runs: impl Future<Output = i32>) {
    let runtime = Runtime::new().unwrap();
    runtime.block_on(async { std::process::exit(runs.await) });
}

/// Says on standard error what the program itself would.
fn tells() {
    tracing_subscriber::fmt()
        .with_writer(std::io::stderr)
        .with_max_level(tracing::Level::WARN)
        .init();
}

/// A listener in a home of its own, killed if a test ends before it does.
struct Listener {
    child: Child,
    at: tempfile::TempDir,
    secret: Secret,
    /// How many connections the daemon took.
    taken: Arc<AtomicUsize>,
    /// Each line the daemon was told, and `None` as each session ended.
    heard: Arc<Mutex<Vec<Option<String>>>>,
}

impl Drop for Listener {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

impl Listener {
    /// Begins one, and a daemon for it that says back to each peer the lines it is told.
    fn begun() -> Self {
        Self::begun_with("")
    }

    fn begun_with(settings: &str) -> Self {
        let at = tempfile::tempdir().unwrap();
        let secret = Secret::generate();
        for one in ["run/hmz", "data/hmz", "config/hmz", "meet"] {
            std::fs::create_dir_all(at.path().join(one)).unwrap();
        }
        let kept = serde_json::json!({"peer-1": {
            "secret": secret.text(), "created": "2026-01-01T00:00:00Z", "used": null,
        }});
        let secrets = at.path().join("data/hmz/secrets.json");
        std::fs::write(secrets, kept.to_string()).unwrap();

        std::fs::write(at.path().join("config/hmz/settings.toml"), settings).unwrap();

        let heard: Arc<Mutex<Vec<_>>> = Arc::default();
        let hears = Arc::clone(&heard);
        let daemon = UnixListener::bind(at.path().join("run/hmz/ingress.sock")).unwrap();
        let taken = Arc::new(AtomicUsize::new(0));
        let counts = Arc::clone(&taken);
        tokio::spawn(async move {
            while let Ok((mut peer, _)) = daemon.accept().await {
                counts.fetch_add(1, Ordering::SeqCst);
                let hears = Arc::clone(&hears);
                tokio::spawn(async move {
                    let (reads, mut writes) = peer.split();
                    let mut lines = BufReader::new(reads).lines();
                    while let Ok(Some(line)) = lines.next_line().await {
                        // It hears no more of a peer it cannot answer, as the daemon does.
                        let said = writes.write_all(format!("{line}\n").as_bytes()).await;
                        hears.lock().unwrap().push(Some(line));
                        if said.is_err() {
                            break;
                        }
                    }
                    hears.lock().unwrap().push(None);
                });
            }
        });

        let child = Command::new(std::env::current_exe().unwrap())
            .args(["listens", "--exact", "--nocapture"])
            .env(MEETS_IN, at.path().join("meet"))
            .env("HOME", at.path())
            .env("TMPDIR", at.path())
            .env("XDG_RUNTIME_DIR", at.path().join("run"))
            .env("XDG_DATA_HOME", at.path().join("data"))
            .env("XDG_CONFIG_HOME", at.path().join("config"))
            .stderr(std::fs::File::create(at.path().join("said")).unwrap())
            .spawn()
            .unwrap();
        Self {
            child,
            at,
            secret,
            taken,
            heard,
        }
    }

    fn meet(&self) -> PathBuf {
        self.at.path().join("meet")
    }

    /// What is in one of its files.
    fn kept(&self, name: &str) -> String {
        std::fs::read_to_string(self.at.path().join(name)).unwrap_or_default()
    }

    /// Puts other settings in place, as the daemon does.
    fn set(&self, settings: &str) {
        let at = self.at.path().join("config/hmz/settings.toml");
        std::fs::write(at.with_extension("new"), settings).unwrap();
        std::fs::rename(at.with_extension("new"), at).unwrap();
    }

    /// How many of its sessions with the daemon have ended.
    fn over(&self) -> usize {
        let heard = self.heard.lock().unwrap();
        heard.iter().filter(|one| one.is_none()).count()
    }

    fn pid(&self) -> Pid {
        Pid::from_raw(self.child.id().cast_signed())
    }

    fn told(&self, signal: Signal) -> Instant {
        kill(self.pid(), signal).unwrap();
        Instant::now()
    }

    /// How it ended, and how long after `since`.
    async fn ended(&mut self, since: Instant) -> (ExitStatus, Duration) {
        while since.elapsed() < Duration::from_secs(20) {
            if let Some(status) = self.child.try_wait().unwrap() {
                return (status, since.elapsed());
            }
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
        panic!("the listener did not end");
    }
}

type Peer = BufReader<psk::Secured<hmz_connector::net::p2p::P2pStream>>;

/// A peer whose carrier reaches the daemon and back.
async fn attached(at: PathBuf, secret: Secret) -> Peer {
    let media: Vec<Arc<dyn Medium>> = vec![Arc::new(Files(at, None))];
    let within = Duration::from_secs(20);
    let channel = dial(secret.clone(), IceServers::none(), Some(media), within)
        .await
        .unwrap();
    let mut peer = BufReader::new(psk::dial(channel, &secret).await.unwrap());
    peer.write_all(b"a line\n").await.unwrap();
    peer.flush().await.unwrap();
    let mut said = String::new();
    // The daemon says back its preamble first.
    for _ in 0..2 {
        peer.read_line(&mut said).await.unwrap();
    }
    let preamble = r#"{"trusted":false,"device":"peer-1"}"#;
    assert_eq!(said, format!("{preamble}\na line\n"));
    peer
}

/// REQ-CON-005, INV-CON-002: a peer that found the machine and holds none of its secrets is let go,
/// and the daemon hears nothing of it; one that does is said to be who it is before all else.
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn req_con_005_a_peer_with_another_secret_reaches_no_daemon() {
    let listener = Listener::begun();
    let media: Vec<Arc<dyn Medium>> = vec![Arc::new(Files(listener.meet(), None))];
    let within = Duration::from_secs(20);
    let channel = dial(
        listener.secret.clone(),
        IceServers::none(),
        Some(media),
        within,
    )
    .await
    .unwrap();
    let another = Secret::generate();
    let shaken = tokio::time::timeout(within, psk::dial(channel, &another));
    assert!(shaken.await.expect("it is told").is_err());
    assert_eq!(listener.taken.load(Ordering::SeqCst), 0);

    attached(listener.meet(), listener.secret.clone()).await;
    assert_eq!(listener.taken.load(Ordering::SeqCst), 1);
}

/// REQ-CON-006.
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn told_to_end_it_closes_every_carrier() {
    for signal in [Signal::SIGTERM, Signal::SIGINT] {
        let mut listener = Listener::begun();
        let (at, secret) = (listener.meet(), listener.secret.clone());
        let (one, other) = tokio::join!(
            attached(at.clone(), secret.clone()),
            attached(at, secret.clone())
        );
        let since = listener.told(signal);
        for mut peer in [one, other] {
            let mut rest = Vec::new();
            let read = tokio::time::timeout(Duration::from_secs(5), peer.read_to_end(&mut rest));
            // Ended or broken off, as TLS has it: what matters is that the peer is told.
            let _ = read.await.expect("a peer is told that its carrier ended");
            assert!(rest.is_empty(), "{rest:?}");
        }
        let (status, after) = listener.ended(since).await;
        assert_eq!(status.code(), Some(0), "{signal}");
        assert!(
            after < Duration::from_secs(4),
            "{signal}: ended after {after:?}"
        );
    }
}

/// A peer that is gone answers no close, and the listener ends all the same.
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn a_peer_that_is_gone_does_not_hold_it() {
    let mut listener = Listener::begun();
    let (at, secret) = (listener.meet(), listener.secret.clone());
    let elsewhere = Runtime::new().unwrap();
    let peer = elsewhere.spawn(attached(at, secret)).await.unwrap();
    // With all that carries it, so that nothing is left to say a word.
    elsewhere.shutdown_background();
    let since = listener.told(Signal::SIGTERM);
    let (status, after) = listener.ended(since).await;
    drop(peer);
    assert_eq!(status.code(), Some(0));
    assert!(after < Duration::from_secs(8), "ended after {after:?}");
}

/// A peer it has answered already is told as well, though its carrier is yet to open.
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn a_peer_just_answered_is_told_too() {
    let mut listener = Listener::begun();
    let files = Files(listener.meet(), Some(listener.pid()));
    let (none, within) = (IceServers::none(), Duration::from_secs(20));
    let since = Instant::now();
    let dialed = dial(
        listener.secret.clone(),
        none,
        Some(vec![Arc::new(files)]),
        within,
    );
    let mut channel = dialed.await.unwrap();
    let mut rest = Vec::new();
    let read = tokio::time::timeout(Duration::from_secs(5), channel.read_to_end(&mut rest));
    read.await.expect("the peer is told").unwrap();
    assert!(rest.is_empty(), "{rest:?}");
    let (status, _) = listener.ended(since).await;
    assert_eq!(status.code(), Some(0));
}

/// How long the session of a client that has ended may take to: it is told at once. Told nothing,
/// ICE would find it gone after half a minute.
const TOLD: Duration = Duration::from_secs(10);

/// How long a connector hears a client that leaves, however much it still says.
const HEARD: Duration = Duration::from_secs(3);

/// How long a client that leaves may say nothing before it is taken to have said all.
const PAUSED: Duration = Duration::from_millis(500);

/// Whether something comes to be within a time.
async fn comes(within: Duration, is: impl Fn() -> bool) -> bool {
    let since = Instant::now();
    while !is() {
        if since.elapsed() > within {
            return false;
        }
        tokio::time::sleep(Duration::from_millis(20)).await;
    }
    true
}

/// `hmz-connector stdio --route p2p` as a client runs it, its session open.
fn dialing(listener: &Listener) -> Child {
    let (child, mut said) = dialed(listener);
    // What the daemon says back is read to the end, as a client does.
    std::thread::spawn(move || std::io::copy(&mut said, &mut std::io::sink()));
    child
}

/// The same, with what it says from then on.
fn dialed(listener: &Listener) -> (Child, impl std::io::Read + Send + use<>) {
    let mut child = Command::new(std::env::current_exe().unwrap())
        .args(["dials", "--exact", "--nocapture"])
        .env(DIALS_IN, listener.meet())
        .env("HOME", listener.at.path())
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .unwrap();
    let stdin = child.stdin.as_mut().unwrap();
    writeln!(stdin, "{{\"secret\": \"{}\"}}", listener.secret.text()).unwrap();
    writeln!(stdin, "a line").unwrap();
    let mut said = std::io::BufReader::new(child.stdout.take().unwrap());
    let mut line = String::new();
    while line != "a line\n" {
        line.clear();
        let read = std::io::BufRead::read_line(&mut said, &mut line).unwrap();
        assert_ne!(read, 0, "it ended before its session was open");
    }
    (child, said)
}

/// asyncapi.yaml: "when either side ends, both directions close". A client closes the standard
/// input of its connector and tells it to end at once: what it said before is said all the same.
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn what_a_client_says_last_arrives_and_that_it_left() {
    let mut listener = Listener::begun();
    for (sessions, signaled) in [(1, false), (2, true), (3, true), (4, false)] {
        let mut client = dialing(&listener);
        let mut stdin = client.stdin.take().unwrap();
        for at in 0..2000 {
            writeln!(stdin, "{at:0100}").unwrap();
        }
        writeln!(stdin, "the last of {sessions}").unwrap();
        drop(stdin);
        let since = Instant::now();
        if signaled {
            let pid = Pid::from_raw(client.id().cast_signed());
            kill(pid, Signal::SIGTERM).unwrap();
        }
        let ended = tokio::task::spawn_blocking(move || client.wait());
        assert_eq!(ended.await.unwrap().unwrap().code(), Some(0));
        // A client waits five seconds, and kills it then.
        let after = since.elapsed();
        assert!(after < Duration::from_secs(5), "ended after {after:?}");
        let over = comes(TOLD, || listener.over() == sessions).await;
        let last = listener
            .heard
            .lock()
            .unwrap()
            .iter()
            .flatten()
            .last()
            .cloned();
        assert_eq!(last, Some(format!("the last of {sessions}")), "{signaled}");
        assert!(over, "the session with the daemon stands: {signaled}");
    }
    listener.child.kill().unwrap();
}

/// A client that leaves is gone as soon as the listener has closed, and not some seconds later: as
/// that was so for one in a few alone, and only while the daemon still talked to it, many leave.
/// A busy machine holds up one now and then, by which more are asked: of 60 about 12 took a second
/// where the end of the other side was not looked for, and it was but heard of.
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn a_client_that_leaves_waits_no_longer_than_it_must() {
    const LATE: Duration = Duration::from_millis(800);
    let mut listener = Listener::begun();
    let (mut left, mut late) = (0, Vec::new());
    while left < 20 || left < 60 && !late.is_empty() {
        left += 1;
        let mut client = dialing(&listener);
        let mut stdin = client.stdin.take().unwrap();
        for at in 0..2000 {
            writeln!(stdin, "{at:0100}").unwrap();
        }
        let since = Instant::now();
        drop(stdin);
        let ended = tokio::task::spawn_blocking(move || client.wait());
        assert_eq!(ended.await.unwrap().unwrap().code(), Some(0));
        let after = since.elapsed();
        // Not told that the other side closed, it would leave after four seconds, by its own limit.
        assert!(after < HEARD, "ended after {after:?}");
        late.extend(Some(after).filter(|after| *after > LATE));
        assert!(late.len() <= 4, "of {left} these took long: {late:?}");
    }
    listener.child.kill().unwrap();
}

/// The same of a client that closes both ends at once, whatever the daemon still says to it.
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn what_a_client_says_last_arrives_though_it_reads_no_more() {
    let mut listener = Listener::begun();
    let mut all: String = (0..2000).map(|at| format!("{at:0100}\n")).collect();
    all.push_str("the last\n");
    let until = Instant::now() + Duration::from_secs(60);
    for sessions in 1.. {
        let (mut client, said) = dialed(&listener);
        let mut stdin = client.stdin.take().unwrap();
        let since = Instant::now();
        drop(said);
        let told = stdin.write_all(all.as_bytes());
        drop(stdin);
        let ended = tokio::task::spawn_blocking(move || client.wait());
        assert_eq!(ended.await.unwrap().unwrap().code(), Some(0));
        let after = since.elapsed();
        assert!(comes(TOLD, || listener.over() == sessions).await);
        let heard = listener
            .heard
            .lock()
            .unwrap()
            .iter()
            .flatten()
            .last()
            .cloned();
        if told.is_ok() && heard.as_deref() == Some("the last") {
            break;
        }
        // A machine with much else to do may need longer than that to carry it all.
        let is_late = after >= HEARD && Instant::now() < until;
        assert!(is_late, "cut short after {after:?}: {told:?}, {heard:?}");
    }
    listener.child.kill().unwrap();
}

/// Nor is one taken to be silent whose connector was itself held up, as on a machine with much else
/// to do: what it said meanwhile is there to be read.
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn what_a_client_says_while_its_connector_is_held_up_arrives() {
    let mut listener = Listener::begun();
    for sessions in 1..=8 {
        let (mut client, said) = dialed(&listener);
        let pid = Pid::from_raw(client.id().cast_signed());
        let mut stdin = client.stdin.take().unwrap();
        drop(said);
        // What the daemon says back is what finds out that nobody reads it.
        writeln!(stdin, "a word").unwrap();
        tokio::time::sleep(Duration::from_millis(200)).await;
        kill(pid, Signal::SIGSTOP).unwrap();
        for at in 0..100 {
            writeln!(stdin, "{at}").unwrap();
        }
        writeln!(stdin, "the last of {sessions}").unwrap();
        tokio::time::sleep(Duration::from_millis(600)).await;
        kill(pid, Signal::SIGCONT).unwrap();
        let ended = tokio::task::spawn_blocking(move || client.wait());
        assert_eq!(ended.await.unwrap().unwrap().code(), Some(0));
        drop(stdin);
        assert!(comes(TOLD, || listener.over() == sessions).await);
        let heard = listener
            .heard
            .lock()
            .unwrap()
            .iter()
            .flatten()
            .last()
            .cloned();
        assert_eq!(heard, Some(format!("the last of {sessions}")));
    }
    listener.child.kill().unwrap();
}

/// However long it takes to say it: a client that reads no more is heard as long as it goes on.
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn a_client_that_reads_no_more_is_heard_while_it_goes_on() {
    goes_on(false).await;
}

/// And so is one that told its connector to end.
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn a_client_that_told_it_to_end_is_heard_while_it_goes_on() {
    goes_on(true).await;
}

async fn goes_on(signaled: bool) {
    let mut listener = Listener::begun();
    let until = Instant::now() + Duration::from_secs(60);
    for sessions in 1.. {
        let (mut client, mut stdin) = leaving(&listener, signaled);
        let says = tokio::task::spawn_blocking(move || {
            let (since, mut paused, mut at) = (Instant::now(), Duration::ZERO, 0);
            let mut said = Ok(());
            // By the clock: a machine at work takes longer over each pause than it is told to.
            while said.is_ok() && since.elapsed() < Duration::from_millis(1500) {
                let pause = Instant::now();
                said = writeln!(stdin, "{at}");
                std::thread::sleep(Duration::from_millis(100));
                paused = paused.max(pause.elapsed());
                at += 1;
            }
            let said = said.and_then(|()| writeln!(stdin, "the last"));
            (said, at, since.elapsed(), paused)
        });
        let said = says.await.unwrap();
        let ended = tokio::task::spawn_blocking(move || client.wait());
        assert_eq!(ended.await.unwrap().unwrap().code(), Some(0));
        assert!(comes(TOLD, || listener.over() == sessions).await);
        let last = listener
            .heard
            .lock()
            .unwrap()
            .iter()
            .flatten()
            .last()
            .cloned();
        let is_heard = said.0.is_ok() && last.as_deref() == Some("the last");
        // Held up itself, this client did not go on: that says nothing of its connector.
        let is_held_up = said.3 >= PAUSED || said.2 >= HEARD;
        if !is_heard && is_held_up && Instant::now() < until {
            continue;
        }
        assert!(
            is_heard,
            "cut short, after how many, when, and its longest pause: {said:?}, {last:?}"
        );
        break;
    }
    listener.child.kill().unwrap();
}

/// One that says nothing more holds its connector no longer than a moment, though it stays; nor does
/// one that never comes to an end, before a client would kill it.
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn a_client_that_leaves_holds_its_connector_for_so_long_only() {
    let mut listener = Listener::begun();
    for (signaled, talks, within) in [
        (false, false, Duration::from_secs(3)),
        (false, true, Duration::from_secs(5)),
        (true, true, Duration::from_secs(5)),
    ] {
        let (mut client, mut stdin) = leaving(&listener, signaled);
        let since = Instant::now();
        // What the daemon says back is what finds out that nobody reads it.
        writeln!(stdin, "a word").unwrap();
        let ended = tokio::task::spawn_blocking(move || {
            while client.try_wait().unwrap().is_none() {
                if talks {
                    let _ = writeln!(stdin, "a word more");
                }
                assert!(since.elapsed() < Duration::from_secs(20), "it stays");
                std::thread::sleep(Duration::from_millis(50));
            }
            since.elapsed()
        });
        let after = ended.await.unwrap();
        assert!(after < within, "{signaled} {talks}: ended after {after:?}");
    }
    listener.child.kill().unwrap();
}

/// A client whose session is open and that leaves, as it told its connector to end or as it reads no
/// more, and its standard input still.
fn leaving(listener: &Listener, signaled: bool) -> (Child, std::process::ChildStdin) {
    let mut client = if signaled {
        let client = dialing(listener);
        kill(Pid::from_raw(client.id().cast_signed()), Signal::SIGTERM).unwrap();
        client
    } else {
        dialed(listener).0
    };
    let stdin = client.stdin.take().unwrap();
    (client, stdin)
}

/// A program that waits for more on its standard input ends as it is told to.
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn a_client_told_to_end_ends_though_more_could_be_said() {
    let listener = Listener::begun();
    let mut client = dialing(&listener);
    let since = Instant::now();
    kill(Pid::from_raw(client.id().cast_signed()), Signal::SIGTERM).unwrap();
    let stdin = client.stdin.take();
    let ended = tokio::task::spawn_blocking(move || client.wait());
    assert_eq!(ended.await.unwrap().unwrap().code(), Some(0));
    drop(stdin);
    assert!(since.elapsed() < Duration::from_secs(5));
    assert!(comes(TOLD, || listener.over() == 1).await);
}

/// Whoever is gone without a word is found to be, by either side: ICE gives the other up within
/// 30 seconds, though nothing is said meanwhile.
#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn a_side_that_vanished_ends_the_session_of_the_other() {
    let within = Duration::from_secs(60);
    let client_gone = async {
        let listener = Listener::begun();
        let mut client = dialing(&listener);
        client.kill().unwrap();
        client.wait().unwrap();
        assert_eq!(listener.over(), 0, "it said that it left");
        let over = comes(within, || listener.over() == 1).await;
        assert!(over, "the session of a client that is gone stands");
    };
    let listener_gone = async {
        let mut listener = Listener::begun();
        let client = Mutex::new(dialing(&listener));
        listener.child.kill().unwrap();
        let ended = || client.lock().unwrap().try_wait().unwrap().is_some();
        let over = comes(within, ended).await;
        let _ = client.lock().unwrap().kill();
        assert!(over, "the client of a machine that is gone waits on");
    };
    tokio::join!(client_gone, listener_gone);
}

/// hmz-connector(1): "Settings read for ice_servers (STUN/TURN servers), reloaded as it changes".
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn a_listener_goes_by_the_servers_the_settings_name_now() {
    let listener = Listener::begun_with("[[ice_servers]]\nurls = \"stun:one.test\"\n");
    let peers = || attached(listener.meet(), listener.secret.clone());
    let within = Duration::from_secs(5);
    let is = |given: &str| listener.kept("given") == given;
    let mut before = peers().await;
    assert!(is("[stun:one.test]\n"), "{}", listener.kept("given"));

    let two = "[[ice_servers]]\nurls = [\"stun:two.test\", \"stun:three.test\"]\n";
    listener.set(two);
    let now = "[stun:one.test]\n[stun:two.test stun:three.test]\n";
    assert!(
        comes(within, || is(now)).await,
        "{}",
        listener.kept("given")
    );
    // Settings that change nothing of them change nothing.
    listener.set(&format!("other = 1\n{two}"));
    peers().await;
    // Who came before the change is carried on.
    before.write_all(b"still here\n").await.unwrap();
    before.flush().await.unwrap();
    let mut said = String::new();
    before.read_line(&mut said).await.unwrap();
    assert_eq!(said, "still here\n");
    assert!(is(now), "{}", listener.kept("given"));
    assert_eq!(listener.kept("said"), "");

    // One that is none is passed over, and a file nobody can read names none: said once each,
    // without what is in it.
    let odd = "[[ice_servers]]\nurls = \"turn:odd.test\"\npass = \"a secret\"\n";
    listener.set(&format!("{odd}{two}"));
    let warned = || listener.kept("said").lines().count();
    assert!(
        comes(within, || warned() == 1).await,
        "{}",
        listener.kept("said")
    );
    assert!(is(now), "{}", listener.kept("given"));
    listener.set(&format!("{odd}a = \"a secret\n"));
    let now = format!("{now}[]\n");
    assert!(
        comes(within, || is(&now)).await,
        "{}",
        listener.kept("given")
    );
    peers().await;
    let said = listener.kept("said");
    assert_eq!(said.lines().count(), 2, "{said}");
    assert!(
        said.contains("ice_servers") && said.contains("settings.toml"),
        "{said}"
    );
    assert!(
        !said.contains("secret") && !said.contains("odd.test"),
        "{said}"
    );
}

/// A listener with no descriptor left, as any peer may bring about, takes neither its secrets nor
/// its settings for gone: it stays where it is, and reads what changed once it can.
#[cfg(target_os = "linux")]
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn a_listener_out_of_descriptors_stays_where_it_is() {
    use nix::libc;

    let one = "[[ice_servers]]\nurls = \"stun:one.test\"\n";
    let listener = Listener::begun_with(one);
    let mut most = libc::rlimit {
        rlim_cur: 0,
        rlim_max: 0,
    };
    let pid = listener.pid().as_raw();
    // SAFETY: a plain system call on a value of its own.
    let asked = unsafe { libc::prlimit(pid, libc::RLIMIT_NOFILE, std::ptr::null(), &raw mut most) };
    assert_eq!(asked, 0);
    let limits = |many: libc::rlim_t| {
        let now = libc::rlimit {
            rlim_cur: many,
            ..most
        };
        // SAFETY: the same.
        let set = unsafe {
            libc::prlimit(
                pid,
                libc::RLIMIT_NOFILE,
                &raw const now,
                std::ptr::null_mut(),
            )
        };
        assert_eq!(set, 0);
    };
    // The room of this hour, and of the one before and after it.
    let rooms = || listener.kept("served").lines().count();
    let within = Duration::from_secs(5);
    assert!(comes(within, || rooms() == 3).await, "{}", rooms());
    let given = "[stun:one.test]\n";
    assert_eq!(listener.kept("given"), given);

    // Longer than it goes without looking which rooms there are to be.
    let looks = Duration::from_secs(6);
    limits(0);
    tokio::time::sleep(looks).await;
    limits(most.rlim_cur);
    tokio::time::sleep(looks).await;
    assert_eq!(rooms(), 3, "it left its rooms, and came back");

    limits(0);
    listener.set(&one.replace("one", "two"));
    tokio::time::sleep(Duration::from_secs(1)).await;
    assert_eq!(listener.kept("given"), given);
    limits(most.rlim_cur);
    let now = format!("{given}[stun:two.test]\n");
    let comes = comes(within, || listener.kept("given") == now).await;
    assert!(comes, "{}", listener.kept("given"));
    assert_eq!(listener.kept("said"), "");
}

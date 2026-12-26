//! What a `p2p` listener does with its carriers: whom it lets through (REQ-CON-005, INV-CON-002),
//! and what becomes of them as it is told to end (REQ-CON-006). The listener is this program,
//! started again, and its peers meet it by files: no public host is met.

use std::path::PathBuf;
use std::process::{Child, Command, ExitStatus};
use std::sync::Arc;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::{Duration, Instant};

use async_trait::async_trait;
use hmz_connector::net::Secret;
use hmz_connector::net::p2p::IceServers;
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
        loop {
            for found in std::fs::read_dir(&self.0).unwrap().flatten() {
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
    let media: Vec<Arc<dyn Medium>> = vec![Arc::new(Files(at.into(), None))];
    let ended = Runtime::new()
        .unwrap()
        .block_on(hmz_connector::p2p::listen(media, |_| IceServers::none()));
    std::process::exit(ended);
}

/// A listener in a home of its own, killed if a test ends before it does.
struct Listener {
    child: Child,
    at: tempfile::TempDir,
    secret: Secret,
    /// How many connections the daemon took.
    taken: Arc<AtomicUsize>,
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
        let at = tempfile::tempdir().unwrap();
        let secret = Secret::generate();
        for one in ["run/hmz", "data/hmz", "config", "meet"] {
            std::fs::create_dir_all(at.path().join(one)).unwrap();
        }
        let kept = serde_json::json!({"peer-1": {
            "secret": secret.text(), "created": "2026-01-01T00:00:00Z", "used": null,
        }});
        let secrets = at.path().join("data/hmz/secrets.json");
        std::fs::write(secrets, kept.to_string()).unwrap();

        let daemon = UnixListener::bind(at.path().join("run/hmz/ingress.sock")).unwrap();
        let taken = Arc::new(AtomicUsize::new(0));
        let counts = Arc::clone(&taken);
        tokio::spawn(async move {
            while let Ok((mut peer, _)) = daemon.accept().await {
                counts.fetch_add(1, Ordering::SeqCst);
                tokio::spawn(async move {
                    let (reads, mut writes) = peer.split();
                    let mut lines = BufReader::new(reads).lines();
                    while let Ok(Some(line)) = lines.next_line().await {
                        writes.write_all(format!("{line}\n").as_bytes()).await?;
                    }
                    std::io::Result::Ok(())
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
            .spawn()
            .unwrap();
        Self {
            child,
            at,
            secret,
            taken,
        }
    }

    fn meet(&self) -> PathBuf {
        self.at.path().join("meet")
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

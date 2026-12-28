//! What becomes of a session, and of what never becomes one, as `protocol/connector/` has it: a
//! real `hmz-connector tcp` before a daemon of the test's own, and `hmz-connector stdio` as a peer.

use std::io::{BufRead, BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, ChildStdout, Command, ExitStatus, Output, Stdio};
use std::sync::Arc;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::{Duration, Instant};

use hmz_connector::net::Secret;
use hmz_connector::paths::verify_peer_uid;
use nix::sys::signal::{Signal, kill};
use nix::unistd::Pid;
use serde_json::json;
use tempfile::TempDir;
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader as TokioBufReader};
use tokio::net::{TcpListener, TcpStream, UnixListener, UnixStream};

const BANNER: &str = "{\"hmz\":\"stdio/1\"}\n";
const SOON: Duration = Duration::from_secs(2);
const PATIENCE: Duration = Duration::from_secs(20);

/// Killed however the test ends.
struct Running(Child);

impl Drop for Running {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

impl Running {
    fn told(&self, signal: Signal) {
        kill(Pid::from_raw(self.0.id().cast_signed()), signal).unwrap();
    }

    async fn ended(&mut self, within: Duration) -> ExitStatus {
        let since = Instant::now();
        loop {
            if let Some(status) = self.0.try_wait().unwrap() {
                return status;
            }
            assert!(since.elapsed() < within, "it did not end in {within:?}");
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
    }
}

fn program(at: &Path) -> Command {
    let mut command = Command::new(env!("CARGO_BIN_EXE_hmz-connector"));
    command
        .env("HOME", at)
        .env("XDG_CONFIG_HOME", at)
        .env("XDG_DATA_HOME", at)
        .env("XDG_RUNTIME_DIR", at)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    command
}

/// A `tcp` connector before a daemon that says back each line, its preamble too.
struct Machine {
    at: TempDir,
    connector: Running,
    route: String,
    /// How many connections the daemon took.
    taken: Arc<AtomicUsize>,
}

impl Machine {
    fn begun(held: &[(&str, &Secret)]) -> Self {
        let at = TempDir::new().unwrap();
        std::fs::create_dir(at.path().join("hmz")).unwrap();
        let ingress = UnixListener::bind(at.path().join("hmz/ingress.sock")).unwrap();
        let taken = Arc::new(AtomicUsize::new(0));
        let counts = Arc::clone(&taken);
        tokio::spawn(async move {
            while let Ok((mut peer, _)) = ingress.accept().await {
                counts.fetch_add(1, Ordering::SeqCst);
                tokio::spawn(async move {
                    let (reads, mut writes) = peer.split();
                    let mut lines = TokioBufReader::new(reads).lines();
                    while let Ok(Some(line)) = lines.next_line().await {
                        if writes
                            .write_all(format!("{line}\n").as_bytes())
                            .await
                            .is_err()
                        {
                            break;
                        }
                    }
                });
            }
        });
        writes(at.path(), held);
        let mut child = program(at.path())
            .args(["tcp", "127.0.0.1:0"])
            .spawn()
            .unwrap();
        let mut said = BufReader::new(child.stdout.take().unwrap());
        let mut route = String::new();
        said.read_line(&mut route).unwrap();
        assert!(route.starts_with("tcp://127.0.0.1:"), "{route:?}");
        Self {
            at,
            connector: Running(child),
            route: route.trim().to_owned(),
            taken,
        }
    }

    fn holds(&self, held: &[(&str, &Secret)]) {
        writes(self.at.path(), held);
    }

    /// A session as `device`, through which a line goes and comes back.
    fn session(&self, device: &str, secret: &Secret) -> Session {
        let mut child = program(self.at.path())
            .args(["stdio", "--route", &self.route])
            .spawn()
            .unwrap();
        let (writes, reads) = (child.stdin.take().unwrap(), child.stdout.take().unwrap());
        let mut session = Session {
            child: Running(child),
            writes,
            reads: BufReader::new(reads),
        };
        session.says(&json!({"secret": secret.text()}).to_string());
        assert_eq!(session.hears(), BANNER);
        assert_eq!(
            session.hears(),
            format!("{{\"trusted\":false,\"device\":\"{device}\"}}\n")
        );
        session.goes_on();
        session
    }
}

/// Renamed over, as the daemon writes it, so that no half of it is ever read.
fn writes(at: &Path, held: &[(&str, &Secret)]) {
    let entry = |secret: &Secret| json!({"secret": secret.text(), "created": "2026-01-02T03:04:05Z", "used": null});
    let held: serde_json::Map<_, _> = held
        .iter()
        .map(|(name, secret)| ((*name).to_owned(), entry(secret)))
        .collect();
    let new = at.join("hmz/new");
    std::fs::write(&new, json!(held).to_string()).unwrap();
    std::fs::rename(new, at.join("hmz/secrets.json")).unwrap();
}

struct Session {
    child: Running,
    writes: ChildStdin,
    reads: BufReader<ChildStdout>,
}

impl Session {
    fn says(&mut self, line: &str) {
        writeln!(self.writes, "{line}").unwrap();
        self.writes.flush().unwrap();
    }

    fn hears(&mut self) -> String {
        let mut line = String::new();
        self.reads.read_line(&mut line).unwrap();
        line
    }

    /// That what is said still reaches the daemon and comes back.
    fn goes_on(&mut self) {
        let line = json!({"id": rand::random::<u32>()}).to_string();
        self.says(&line);
        assert_eq!(self.hears(), format!("{line}\n"));
    }
}

/// REQ-CON-004: a secret added is good at once, and nobody who is connected is dropped for it.
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn req_con_004_a_secret_added_is_admitted_beside_the_sessions_there_are() {
    let (one, other) = (Secret::generate(), Secret::generate());
    let machine = Machine::begun(&[("one", &one)]);
    let mut first = machine.session("one", &one);

    machine.holds(&[("one", &one), ("other", &other)]);
    machine.connector.told(Signal::SIGHUP);
    let mut second = machine.session("other", &other);
    first.goes_on();
    second.goes_on();
    assert_eq!(machine.taken.load(Ordering::SeqCst), 2);
}

/// REQ-CON-004: with its last secret gone the listener is closed.
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn req_con_004_the_listener_closes_with_the_last_secret() {
    let (one, other) = (Secret::generate(), Secret::generate());
    let mut machine = Machine::begun(&[("one", &one), ("other", &other)]);
    let addr = machine.route.strip_prefix("tcp://").unwrap().to_owned();
    machine.holds(&[("one", &one)]);
    tokio::time::sleep(SOON).await;
    TcpStream::connect(&addr).await.expect("one secret is left");

    machine.holds(&[]);
    let since = Instant::now();
    while TcpStream::connect(&addr).await.is_ok() {
        assert!(since.elapsed() < PATIENCE, "it listens with no secret");
        tokio::time::sleep(Duration::from_millis(50)).await;
    }
    assert!(machine.connector.0.try_wait().unwrap().is_none());
}

/// REQ-CON-006: either signal ends it with 0, and its sessions with it.
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn req_con_006_a_signal_closes_the_sessions_and_ends_it_with_0() {
    for signal in [Signal::SIGTERM, Signal::SIGINT] {
        let secret = Secret::generate();
        let mut machine = Machine::begun(&[("one", &secret)]);
        let mut session = machine.session("one", &secret);
        machine.connector.told(signal);
        assert_eq!(
            machine.connector.ended(SOON).await.code(),
            Some(0),
            "{signal}"
        );
        // Its standard input stays open: the other end is what closed.
        assert_eq!(session.hears(), "", "{signal}");
        session.child.ended(SOON).await;
    }
}

/// REQ-CON-001: a session ends as the daemon closes it, whoever still holds its standard input.
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn req_con_001_a_daemon_that_closes_ends_the_session() {
    let at = TempDir::new().unwrap();
    let socket = at.path().join("daemon.sock");
    let daemon = UnixListener::bind(&socket).unwrap();
    let mut child = program(at.path())
        .args(["stdio", "--route", &format!("unix:{}", socket.display())])
        .spawn()
        .unwrap();
    let _open = child.stdin.take().unwrap();
    let mut reads = child.stdout.take().unwrap();
    let mut child = Running(child);
    let (mut peer, _) = daemon.accept().await.unwrap();
    peer.write_all(b"{\"bye\":1}\n").await.unwrap();
    drop(peer);
    assert_eq!(child.ended(SOON).await.code(), Some(0));
    let mut said = String::new();
    reads.read_to_string(&mut said).unwrap();
    assert_eq!(said, format!("{BANNER}{{\"bye\":1}}\n"));
}

/// REQ-CON-001: whose a daemon is can be told of one that has closed already, all it said being there
/// to be read.
#[tokio::test]
async fn req_con_001_whose_a_daemon_is_can_be_told_once_it_has_closed() {
    let at = TempDir::new().unwrap();
    let socket = at.path().join("daemon.sock");
    let daemon = UnixListener::bind(&socket).unwrap();
    let session = UnixStream::connect(&socket).await.unwrap();
    drop(daemon.accept().await.unwrap());
    verify_peer_uid(&session, "the daemon").unwrap();
}

fn runs(at: &Path, route: &str, said: &[u8]) -> Output {
    let mut child = program(at)
        .args(["stdio", "--route", route])
        .spawn()
        .unwrap();
    // It may be gone before it reads any of it.
    let _ = child.stdin.take().unwrap().write_all(said);
    child.wait_with_output().unwrap()
}

fn refused(said: &Output, code: i32, what: &str) {
    assert_eq!(said.status.code(), Some(code), "{what}: {said:?}");
    assert!(said.stdout.is_empty(), "{what}: {said:?}");
    assert!(!said.stderr.is_empty(), "{what}");
}

/// REQ-CON-002, INV-CON-001: a first line that is no secret is refused before anybody is called,
/// though somebody listens there.
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn req_con_002_what_is_no_secret_is_refused_before_anybody_is_called() {
    let at = TempDir::new().unwrap();
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let route = format!("tcp://{}", listener.local_addr().unwrap());
    for said in [
        "",
        "\n",
        "not-json\n",
        "{}\n",
        "{\"secret\":5}\n",
        "{\"secret\":\"abcd\"}\n",
    ] {
        refused(
            &runs(at.path(), &route, said.as_bytes()),
            1,
            &format!("{said:?}"),
        );
        let called = tokio::time::timeout(Duration::from_millis(50), listener.accept()).await;
        assert!(called.is_err(), "{said:?} was taken for a secret");
    }
}

/// REQ-CON-002, REQ-CON-003, INV-CON-001: a secret the machine does not hold is refused, and
/// its daemon hears nothing of it.
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn req_con_002_003_a_secret_not_held_is_refused_and_reaches_no_daemon() {
    let machine = Machine::begun(&[("one", &Secret::generate())]);
    let line = json!({"secret": Secret::generate().text()}).to_string();
    let said = format!("{line}\n{{\"id\":1}}\n");
    refused(
        &runs(machine.at.path(), &machine.route, said.as_bytes()),
        1,
        "a stranger",
    );
    assert_eq!(machine.taken.load(Ordering::SeqCst), 0);
}

/// REQ-CON-002, INV-CON-001: a daemon that is not there, and a line that is no route.
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn req_con_002_nobody_there_ends_with_1_and_no_route_with_2() {
    let at = TempDir::new().unwrap();
    let gone: PathBuf = at.path().join("gone.sock");
    refused(
        &runs(at.path(), &format!("unix:{}", gone.display()), b""),
        1,
        "nobody",
    );
    // A socket nobody listens at any more.
    drop(UnixListener::bind(&gone).unwrap());
    refused(
        &runs(at.path(), &format!("unix:{}", gone.display()), b""),
        1,
        "left behind",
    );
    refused(&runs(at.path(), "nope://x", b""), 2, "no route");
}

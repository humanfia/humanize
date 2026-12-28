//! What a carrier does where its ends do not part as they should: one half-closed, a daemon
//! killed amid a frame, a peer that vanished, more peers than there are descriptors. Derived from
//! `protocol/daemon/asyncapi.yaml` ("never half-closed: whatever splices a carrier closes both
//! once either ends", "lines up to 33554432 bytes") and `protocol/connector/`.
#![cfg(target_os = "linux")]

use std::io::{BufRead, BufReader, Read, Write};
use std::net::SocketAddr;
use std::os::unix::process::CommandExt;
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

use hmz_connector::net::Secret;
use hmz_connector::net::psk::{self, Secured};
use nix::libc;
use nix::sys::socket::{setsockopt, sockopt};
use tempfile::TempDir;
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::{TcpListener, TcpStream, UnixListener, UnixStream};
use tokio::time::{sleep, timeout};

/// The longest line of a session, without its LF.
const LONGEST: usize = 33_554_432;

/// How long anything here may take that is to happen at all.
const LONG: Duration = Duration::from_secs(20);

/// `hmz-connector tcp` in a home of its own, and the daemon it carries to.
struct Listening {
    child: Child,
    at: TempDir,
    secret: Secret,
    daemon: UnixListener,
    to: SocketAddr,
}

impl Drop for Listening {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

impl Listening {
    /// Begins one that may hold no more than `descriptors`.
    fn begun(descriptors: u64) -> Self {
        let at = TempDir::new().unwrap();
        for one in ["run/hmz", "data/hmz"] {
            std::fs::create_dir_all(at.path().join(one)).unwrap();
        }
        let secret = Secret::generate();
        let kept = serde_json::json!({"laptop": {
            "secret": secret.text(), "created": "2026-01-01T00:00:00Z", "used": null,
        }});
        std::fs::write(at.path().join("data/hmz/secrets.json"), kept.to_string()).unwrap();
        let daemon = UnixListener::bind(at.path().join("run/hmz/ingress.sock")).unwrap();
        let said = std::fs::File::create(at.path().join("said")).unwrap();
        let mut command = Command::new(env!("CARGO_BIN_EXE_hmz-connector"));
        command
            .args(["tcp", "127.0.0.1:0"])
            .env("HOME", at.path())
            .env("XDG_RUNTIME_DIR", at.path().join("run"))
            .env("XDG_DATA_HOME", at.path().join("data"))
            .stdout(Stdio::piped())
            .stderr(said);
        // SAFETY: `setrlimit` is a single system call.
        unsafe {
            command.pre_exec(move || {
                let most = libc::rlimit {
                    rlim_cur: descriptors,
                    rlim_max: descriptors,
                };
                match libc::setrlimit(libc::RLIMIT_NOFILE, &most) {
                    0 => Ok(()),
                    _ => Err(std::io::Error::last_os_error()),
                }
            });
        }
        let mut child = command.spawn().unwrap();
        let mut route = String::new();
        BufReader::new(child.stdout.take().unwrap())
            .read_line(&mut route)
            .unwrap();
        let to = route.trim().strip_prefix("tcp://").unwrap().parse();
        Self {
            child,
            at,
            secret,
            daemon,
            to: to.unwrap(),
        }
    }

    /// A client whose carrier has reached the daemon, and the daemon's end of it.
    async fn opened(&self) -> (Secured<TcpStream>, UnixStream) {
        let opening = async {
            let tcp = TcpStream::connect(self.to).await.unwrap();
            let client = async { psk::dial(tcp, &self.secret).await.unwrap() };
            tokio::join!(client, self.reached())
        };
        timeout(LONG, opening).await.expect("a client is carried")
    }

    /// The next session the daemon is reached by, past its preamble.
    async fn reached(&self) -> UnixStream {
        let (mut stream, _) = self.daemon.accept().await.unwrap();
        while stream.read_u8().await.unwrap() != b'\n' {}
        stream
    }

    fn descriptors(&self) -> usize {
        std::fs::read_dir(format!("/proc/{}/fd", self.child.id()))
            .unwrap()
            .count()
    }

    /// The memory it holds, in KiB.
    fn held(&self) -> usize {
        let status = std::fs::read_to_string(format!("/proc/{}/status", self.child.id())).unwrap();
        let line = status.lines().find(|one| one.starts_with("VmRSS:"));
        let words = line.unwrap().split_whitespace().nth(1);
        words.unwrap().parse().unwrap()
    }

    /// The processor time it has taken.
    fn worked(&self) -> Duration {
        let stat = std::fs::read_to_string(format!("/proc/{}/stat", self.child.id())).unwrap();
        let after = stat.rsplit_once(')').unwrap().1.split_whitespace();
        let ticks: u64 = after
            .skip(11)
            .take(2)
            .map(|n| n.parse::<u64>().unwrap())
            .sum();
        // SAFETY: `sysconf` reads a number.
        let each = unsafe { libc::sysconf(libc::_SC_CLK_TCK) }.cast_unsigned();
        Duration::from_millis(ticks * 1000 / each)
    }

    /// Waits until it holds no more descriptors than `many`.
    async fn lets_go(&self, many: usize, within: Duration) {
        let since = Instant::now();
        while self.descriptors() > many {
            assert!(
                since.elapsed() < within,
                "{} descriptors, not {many}, after {within:?}",
                self.descriptors()
            );
            sleep(Duration::from_millis(20)).await;
        }
    }
}

/// `hmz-connector stdio` over `route`, past its sync line, told `secret` first where there is one.
fn stdio(route: &str, secret: Option<&Secret>) -> Child {
    let mut child = Command::new(env!("CARGO_BIN_EXE_hmz-connector"))
        .args(["stdio", "--route", route])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    if let Some(secret) = secret {
        let line = serde_json::json!({"secret": secret.text()});
        writeln!(child.stdin.as_mut().unwrap(), "{line}").unwrap();
    }
    let mut sync = [0; 18];
    let stdout = child.stdout.as_mut().unwrap();
    stdout.read_exact(&mut sync).unwrap();
    assert_eq!(&sync, b"{\"hmz\":\"stdio/1\"}\n");
    child
}

/// Waits for `child` to end by itself.
async fn ends(child: &mut Child, within: Duration) {
    let since = Instant::now();
    loop {
        if let Some(status) = child.try_wait().unwrap() {
            assert_eq!(status.code(), Some(0));
            return;
        }
        if since.elapsed() > within {
            let _ = child.kill();
            let _ = child.wait();
            panic!("it has not ended after {within:?}");
        }
        sleep(Duration::from_millis(10)).await;
    }
}

/// Bytes that show any left out or out of order.
fn pattern(many: usize) -> Vec<u8> {
    (0..many as u32).map(|n| (n % 251) as u8).collect()
}

/// REQ-CON-003: a line of the longest a session may hold goes whole each way, by both programs.
#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn req_con_003_the_longest_line_is_carried_whole_each_way() {
    let listening = Listening::begun(256);
    let route = format!("tcp://{}", listening.to);
    let secret = listening.secret.clone();
    let opening = tokio::task::spawn_blocking(move || stdio(&route, Some(&secret)));
    let mut daemon = timeout(LONG, listening.reached()).await.unwrap();
    let mut child = opening.await.unwrap();

    let mut line = pattern(LONGEST);
    line.push(b'\n');
    let (mut stdin, mut stdout) = (child.stdin.take().unwrap(), child.stdout.take().unwrap());
    let sent = line.clone();
    let writing = tokio::task::spawn_blocking(move || {
        stdin.write_all(&sent).unwrap();
        stdin
    });
    let mut heard = vec![0; line.len()];
    timeout(LONG, daemon.read_exact(&mut heard))
        .await
        .unwrap()
        .unwrap();
    assert!(heard == line, "the line came to the daemon otherwise");
    let _stdin = writing.await.unwrap();

    let reading = tokio::task::spawn_blocking(move || {
        let mut back = Vec::new();
        stdout.read_to_end(&mut back).unwrap();
        back
    });
    timeout(LONG, daemon.write_all(&line))
        .await
        .unwrap()
        .unwrap();
    drop(daemon);
    let back = timeout(LONG, reading).await.unwrap().unwrap();
    assert!(back == line, "the line came back otherwise");
    ends(&mut child, Duration::from_secs(2)).await;
}

/// REQ-CON-003: what a daemon said before its end comes to a client that was saying something
/// itself, and that reads only a while later.
#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn req_con_003_what_a_daemon_said_last_comes_to_a_client_that_is_writing() {
    let listening = Listening::begun(256);
    let (client, mut daemon) = listening.opened().await;
    let (mut reads, mut writes) = tokio::io::split(client);
    let writing =
        tokio::spawn(async move { while writes.write_all(&[b'x'; 4096]).await.is_ok() {} });
    let last = pattern(8 << 20);
    let told = last.clone();
    let telling = tokio::spawn(async move { daemon.write_all(&told).await.unwrap() });
    sleep(Duration::from_secs(1)).await;
    let mut said = Vec::new();
    let _ = timeout(LONG, reads.read_to_end(&mut said)).await.unwrap();
    assert_eq!(said.len(), last.len());
    assert!(said == last);
    telling.await.unwrap();
    writing.abort();
}

/// REQ-CON-001: likewise by standard output.
#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn req_con_001_what_a_daemon_said_last_comes_to_a_client_that_is_writing() {
    let at = TempDir::new().unwrap();
    let path = at.path().join("daemon.sock");
    let listener = UnixListener::bind(&path).unwrap();
    let mut child = stdio(&format!("unix:{}", path.display()), None);
    let (mut daemon, _) = listener.accept().await.unwrap();
    let mut stdin = child.stdin.take().unwrap();
    std::thread::spawn(move || while stdin.write_all(&[b'x'; 4096]).is_ok() {});
    let last = pattern(1 << 20);
    let told = last.clone();
    let telling = tokio::spawn(async move { daemon.write_all(&told).await.unwrap() });
    sleep(Duration::from_secs(1)).await;
    let mut stdout = child.stdout.take().unwrap();
    let reading = tokio::task::spawn_blocking(move || {
        let mut said = Vec::new();
        stdout.read_to_end(&mut said).unwrap();
        said
    });
    let said = timeout(LONG, reading).await.unwrap().unwrap();
    assert_eq!(said.len(), last.len());
    assert!(said == last);
    telling.await.unwrap();
    ends(&mut child, Duration::from_secs(2)).await;
}

/// REQ-CON-001, REQ-CON-003: what a client said last comes to a daemon that is talking, though the
/// client left what that says unread.
#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn req_con_001_what_a_client_said_last_comes_to_a_daemon_that_is_talking() {
    let listening = Listening::begun(256);
    let route = format!("tcp://{}", listening.to);
    let secret = listening.secret.clone();
    let opening = tokio::task::spawn_blocking(move || stdio(&route, Some(&secret)));
    let daemon = timeout(LONG, listening.reached()).await.unwrap();
    let mut child = opening.await.unwrap();
    let (mut hears, mut talks) = tokio::io::split(daemon);
    let mut talking =
        tokio::spawn(async move { while talks.write_all(&[b'x'; 65536]).await.is_ok() {} });
    // Until nothing of what it says is taken any more.
    sleep(Duration::from_secs(1)).await;

    let last = pattern(8 << 20);
    let (said, mut stdin) = (last.clone(), child.stdin.take().unwrap());
    let saying = tokio::task::spawn_blocking(move || stdin.write_all(&said).unwrap());
    let (mut heard, mut held) = (Vec::new(), vec![0; 65536]);
    loop {
        // It hears no more of a peer it cannot answer, as the daemon does.
        let read = tokio::select! {
            biased;
            _ = &mut talking => break,
            read = timeout(LONG, hears.read(&mut held)) => read.unwrap(),
        };
        let Ok(read @ 1..) = read else { break };
        heard.extend_from_slice(&held[..read]);
        // So that some of it always waits to be read.
        sleep(Duration::from_millis(1)).await;
    }
    talking.abort();
    drop(hears);
    saying.await.unwrap();
    assert_eq!(heard.len(), last.len());
    assert!(heard == last);
    ends(&mut child, Duration::from_secs(5)).await;
}

/// Says things for as long as they are taken, once its peer has told it that no more comes, and
/// answers how long that was. Each is so small that it never waits.
async fn talks_on(mut daemon: UnixStream) -> Duration {
    let mut rest = Vec::new();
    timeout(LONG, daemon.read_to_end(&mut rest))
        .await
        .expect("the daemon is told")
        .unwrap();
    let since = Instant::now();
    while daemon.write_all(b"late\n").await.is_ok() {
        assert!(since.elapsed() < LONG, "it is still heard");
        sleep(Duration::from_millis(10)).await;
    }
    since.elapsed()
}

/// REQ-CON-003: half-close is not used. Once a client has ended, nothing the daemon says reaches
/// it, and all is over within five seconds, though the daemon talks on and never closes.
#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn req_con_003_nothing_is_carried_to_a_client_that_ended() {
    let listening = Listening::begun(256);
    let before = listening.descriptors();
    let (mut client, daemon) = listening.opened().await;
    client.shutdown().await.unwrap();
    let talking = tokio::spawn(talks_on(daemon));
    let mut said = Vec::new();
    // Ended or broken off, as TLS has it.
    let _ = timeout(Duration::from_secs(2), client.read_to_end(&mut said))
        .await
        .expect("the client is told");
    assert!(said.is_empty(), "{said:?}");
    let after = talking.await.unwrap();
    // And one more, for a machine that is slow.
    assert!(after < Duration::from_secs(6), "over after {after:?}");
    listening.lets_go(before, Duration::from_secs(2)).await;
}

/// REQ-CON-001: likewise of standard input that has ended. A client waits five seconds for that.
#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn req_con_001_nothing_is_carried_to_standard_output_once_the_input_ended() {
    let at = TempDir::new().unwrap();
    let path = at.path().join("daemon.sock");
    let listener = UnixListener::bind(&path).unwrap();
    let mut child = stdio(&format!("unix:{}", path.display()), None);
    let (daemon, _) = listener.accept().await.unwrap();
    let mut stdout = child.stdout.take().unwrap();
    drop(child.stdin.take());
    let talking = tokio::spawn(talks_on(daemon));
    ends(&mut child, Duration::from_secs(5)).await;
    let mut said = Vec::new();
    stdout.read_to_end(&mut said).unwrap();
    assert!(said.is_empty(), "{said:?}");
    let after = talking.await.unwrap();
    assert!(after < Duration::from_secs(5), "over after {after:?}");
}

/// REQ-CON-001: a client closes the standard input of its connector and tells it to end at once: what
/// it said before comes to the daemon, over whatever route.
#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn req_con_001_what_a_client_said_last_comes_though_it_told_its_connector_to_end() {
    let at = TempDir::new().unwrap();
    let path = at.path().join("daemon.sock");
    let listener = UnixListener::bind(&path).unwrap();
    let child = stdio(&format!("unix:{}", path.display()), None);
    let (daemon, _) = listener.accept().await.unwrap();
    says_and_leaves(child, daemon).await;

    let listening = Listening::begun(256);
    let route = format!("tcp://{}", listening.to);
    let secret = listening.secret.clone();
    let opening = tokio::task::spawn_blocking(move || stdio(&route, Some(&secret)));
    let daemon = timeout(LONG, listening.reached()).await.unwrap();
    says_and_leaves(opening.await.unwrap(), daemon).await;
}

async fn says_and_leaves(mut child: Child, mut daemon: UnixStream) {
    let pid = child.id() as libc::pid_t;
    // SAFETY: plain system calls, on a process that is there until it is waited for.
    let signal = |one| assert_eq!(unsafe { libc::kill(pid, one) }, 0);
    let last = pattern(60_000);
    // It is told before it could read anything.
    signal(libc::SIGSTOP);
    let mut stdin = child.stdin.take().unwrap();
    stdin.write_all(&last).unwrap();
    drop(stdin);
    signal(libc::SIGTERM);
    signal(libc::SIGCONT);
    let mut heard = Vec::new();
    timeout(LONG, daemon.read_to_end(&mut heard))
        .await
        .unwrap()
        .unwrap();
    assert_eq!(heard.len(), last.len());
    assert!(heard == last);
    drop(daemon);
    ends(&mut child, Duration::from_secs(2)).await;
}

/// REQ-CON-001: likewise where the client leaves its standard output open and unread, and the daemon
/// hears nothing more until what it says itself is taken.
#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn req_con_001_what_a_client_said_last_comes_past_what_it_left_unread() {
    leaves_a_daemon_that_waits(1 << 20, false).await;
}

/// REQ-CON-001: one that goes on reading, however slowly, is told all of that.
#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn req_con_001_a_client_that_told_its_connector_to_end_may_read_slowly() {
    leaves_a_daemon_that_waits(160 << 10, true).await;
}

/// Has a client say more than there is room for on the way and tell its connector to end, while the
/// daemon has `answers` bytes to say and reads nothing before they are taken.
async fn leaves_a_daemon_that_waits(answers: usize, client_reads: bool) {
    let at = TempDir::new().unwrap();
    let path = at.path().join("daemon.sock");
    let listener = UnixListener::bind(&path).unwrap();
    let mut child = stdio(&format!("unix:{}", path.display()), None);
    let (mut daemon, _) = listener.accept().await.unwrap();
    setsockopt(&daemon, sockopt::SndBuf, &4096).unwrap();

    let (mut stdin, mut stdout) = (child.stdin.take().unwrap(), child.stdout.take().unwrap());
    let (read, all_read) = tokio::sync::oneshot::channel();
    let reading = tokio::task::spawn_blocking(move || {
        let mut said = vec![0; if client_reads { answers } else { 0 }];
        for some in said.chunks_mut(16 << 10) {
            std::thread::sleep(Duration::from_millis(100));
            if stdout.read_exact(some).is_err() {
                break;
            }
        }
        let _ = read.send(());
        (said, stdout)
    });
    let last = pattern(512 << 10);
    let said = last.clone();
    let saying = tokio::task::spawn_blocking(move || stdin.write_all(&said));
    // SAFETY: a plain system call, on a process that is there until it is waited for.
    assert_eq!(
        unsafe { libc::kill(child.id() as libc::pid_t, libc::SIGTERM) },
        0
    );

    let mut heard = Vec::new();
    let hearing = async {
        daemon.write_all(&pattern(answers)).await.unwrap();
        all_read.await.unwrap();
        daemon.read_to_end(&mut heard).await.unwrap();
    };
    timeout(LONG, hearing).await.unwrap();
    assert_eq!(heard.len(), last.len());
    assert!(heard == last);
    saying.await.unwrap().unwrap();
    // Open until here, though nothing more is read of it.
    let (told, _stdout) = reading.await.unwrap();
    assert!(!client_reads || told == pattern(answers));
    drop(daemon);
    ends(&mut child, Duration::from_secs(2)).await;
}

/// REQ-CON-001, REQ-CON-003: a daemon killed amid a frame ends the carrier at both programs, once
/// what there was of the frame has come.
#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn req_con_003_a_daemon_killed_amid_a_frame_ends_the_carrier() {
    let listening = Listening::begun(256);
    let before = listening.descriptors();
    let route = format!("tcp://{}", listening.to);
    let secret = listening.secret.clone();
    let opening = tokio::task::spawn_blocking(move || stdio(&route, Some(&secret)));
    let mut daemon = timeout(LONG, listening.reached()).await.unwrap();
    let mut child = opening.await.unwrap();
    let mut stdout = child.stdout.take().unwrap();
    let reading = tokio::task::spawn_blocking(move || {
        let mut said = Vec::new();
        stdout.read_to_end(&mut said).unwrap();
        said.len()
    });
    daemon.write_all(&pattern(3 << 20)).await.unwrap();
    drop(daemon);
    // Its standard input stays open all the while.
    assert_eq!(timeout(LONG, reading).await.unwrap().unwrap(), 3 << 20);
    ends(&mut child, Duration::from_secs(2)).await;
    listening.lets_go(before, Duration::from_secs(2)).await;
}

/// REQ-CON-003: an end that closes one way alone has closed both, though it goes on using the
/// other.
#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn req_con_003_a_half_closed_end_closes_the_carrier() {
    let listening = Listening::begun(256);
    let before = listening.descriptors();

    // The client says it has no more to say, and reads on.
    let (mut client, mut daemon) = listening.opened().await;
    client.shutdown().await.unwrap();
    let mut rest = Vec::new();
    let _ = timeout(Duration::from_secs(2), daemon.read_to_end(&mut rest))
        .await
        .expect("the daemon is told");
    let _ = timeout(Duration::from_secs(2), client.read_to_end(&mut rest))
        .await
        .expect("the client is told");
    listening.lets_go(before, Duration::from_secs(2)).await;

    // The daemon says so, and the client keeps its end open regardless.
    let (mut client, mut daemon) = listening.opened().await;
    daemon.shutdown().await.unwrap();
    let _ = timeout(Duration::from_secs(2), client.read_to_end(&mut rest))
        .await
        .expect("the client is told");
    let _ = timeout(Duration::from_secs(2), daemon.read_to_end(&mut rest))
        .await
        .expect("the daemon is told");
    listening.lets_go(before, Duration::from_secs(10)).await;
    drop(client);

    // The daemon reads no more, and says things on and on.
    let (mut client, daemon) = listening.opened().await;
    let daemon = daemon.into_std().unwrap();
    daemon.set_nonblocking(false).unwrap();
    daemon.shutdown(std::net::Shutdown::Read).unwrap();
    std::thread::spawn(move || {
        let mut daemon = daemon;
        while daemon.write_all(b"on and on\n").is_ok() {
            std::thread::sleep(Duration::from_millis(5));
        }
    });
    client.write_all(b"a call\n").await.unwrap();
    let _ = timeout(Duration::from_secs(12), client.read_to_end(&mut rest))
        .await
        .expect("the client is told");
    drop(client);
    listening.lets_go(before, Duration::from_secs(10)).await;
    assert!(rest.starts_with(b"on and on\n"));
}

/// REQ-CON-003: a hundred clients that come and are dropped, wherever they had got to, leave
/// nothing behind: no descriptor here, no session at the daemon, no memory.
#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn req_con_003_clients_that_are_dropped_leave_nothing() {
    let listening = Listening::begun(1024);
    let before = listening.descriptors();
    let mut held = Vec::new();
    for _ in 0..3 {
        let mut daemons = tokio::task::JoinSet::new();
        for client in 0..100 {
            if client % 5 < 2 {
                let mut tcp = TcpStream::connect(listening.to).await.unwrap();
                if client % 5 == 1 {
                    // The start of a TLS record that never comes whole.
                    tcp.write_all(&[22, 3, 1, 2, 0, 1]).await.unwrap();
                }
                continue;
            }
            let (mut client_end, mut daemon) = listening.opened().await;
            match client % 5 {
                2 => client_end.write_all(b"{\"jsonrpc\":").await.unwrap(),
                3 => {
                    // Dropped with a frame unread that the daemon is still writing.
                    daemons.spawn(async move {
                        while daemon.write_all(&[b'x'; 65536]).await.is_ok() {}
                    });
                    sleep(Duration::from_millis(5)).await;
                    continue;
                }
                _ => {}
            }
            daemons.spawn(async move {
                let mut rest = Vec::new();
                let _ = daemon.read_to_end(&mut rest).await;
            });
        }
        timeout(Duration::from_secs(5), async {
            while daemons.join_next().await.is_some() {}
        })
        .await
        .expect("every session of the daemon ends");
        listening.lets_go(before, Duration::from_secs(5)).await;
        held.push(listening.held());
    }
    println!("KiB held after each hundred clients: {held:?}");
    assert!(held[2] < held[0] + 8 * 1024, "{held:?}");
}

/// REQ-CON-003: more peers than there are descriptors for take no processor and fill no log, and
/// the next is served once they are gone.
#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn req_con_003_peers_past_the_descriptors_are_waited_out() {
    let listening = Listening::begun(24);
    let before_them = listening.descriptors();
    let mut crowd = Vec::new();
    for _ in 0..40 {
        crowd.push(TcpStream::connect(listening.to).await.unwrap());
    }
    sleep(Duration::from_millis(200)).await;
    assert!(listening.descriptors() < 40, "there was one for each");
    let before = listening.worked();
    sleep(Duration::from_secs(2)).await;
    let worked = listening.worked() - before;
    let said = std::fs::read_to_string(listening.at.path().join("said")).unwrap();
    println!("{worked:?} of 2 s, {} lines", said.lines().count());
    assert!(worked < Duration::from_millis(400), "{worked:?} of 2 s");
    assert!(said.lines().count() < 20, "{} lines", said.lines().count());
    drop(crowd);
    // Where it was, and not on a port of another number.
    listening.lets_go(before_them, LONG).await;
    sleep(Duration::from_millis(1500)).await;
    let (mut client, mut daemon) = listening.opened().await;
    client.write_all(b"a line\n").await.unwrap();
    let mut heard = [0; 7];
    daemon.read_exact(&mut heard).await.unwrap();
    assert_eq!(&heard, b"a line\n");
}

/// How long until the system asks whether the other end of the connection from `from` to `to` is
/// still there, as it does of one that is kept alive.
async fn asked_within(from: SocketAddr, to: SocketAddr) -> Duration {
    let row = |ends: [SocketAddr; 2]| {
        ends.map(|one| match one {
            SocketAddr::V4(one) => {
                let ip = u32::from_ne_bytes(one.ip().octets());
                format!("{ip:08X}:{:04X}", one.port())
            }
            SocketAddr::V6(_) => unreachable!(),
        })
    };
    let ends = row([from, to]);
    let since = Instant::now();
    loop {
        let table = std::fs::read_to_string("/proc/net/tcp").unwrap();
        let timer = table.lines().find_map(|line| {
            let words: Vec<_> = line.split_whitespace().collect();
            (words[1..3] == ends).then(|| words[5].to_owned())
        });
        // 02 is the timer of a connection with nothing under way; what follows, in ticks.
        if let Some(left) = timer.as_deref().and_then(|one| one.strip_prefix("02:")) {
            // SAFETY: `sysconf` reads a number.
            let each = unsafe { libc::sysconf(libc::_SC_CLK_TCK) }.cast_unsigned();
            return Duration::from_secs(u64::from_str_radix(left, 16).unwrap() / each);
        }
        assert!(since.elapsed() < Duration::from_secs(3), "never: {timer:?}");
        sleep(Duration::from_millis(50)).await;
    }
}

/// REQ-CON-001, REQ-CON-003: a machine that is gone without a word is found out by either end of
/// a `tcp` carrier, though nothing is said over it, as one reached by `ssh` is.
#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn req_con_003_a_peer_that_vanished_is_found_out() {
    let minute = Duration::from_secs(60);
    let listening = Listening::begun(256);
    let (client, _daemon) = listening.opened().await;
    let from = client.get_ref().local_addr().unwrap();
    assert!(asked_within(listening.to, from).await < minute);

    let far = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let to = far.local_addr().unwrap();
    let secret = Secret::generate();
    let (route, held) = (format!("tcp://{to}"), secret.clone());
    let opening = tokio::task::spawn_blocking(move || stdio(&route, Some(&held)));
    let (tcp, from) = far.accept().await.unwrap();
    let answered = psk::answer(tcp, move |_| Some(("laptop".to_owned(), secret.clone())));
    let (far_end, _) = timeout(LONG, answered).await.unwrap().unwrap();
    let mut child = opening.await.unwrap();
    assert!(asked_within(from, to).await < minute);
    drop(far_end);
    ends(&mut child, Duration::from_secs(2)).await;
}

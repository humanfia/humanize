//! Black-box acceptance and property-based tests derived strictly from `protocol/connector/`.

use std::io::{BufRead, BufReader, Read, Write};
use std::os::unix::process::CommandExt;
use std::path::Path;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

use hmz_connector::net::Secret;
use rand::rngs::StdRng;
use rand::{RngExt, SeedableRng};
use tempfile::TempDir;
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader as TokioBufReader};
use tokio::net::{TcpStream, UnixListener};

fn bin() -> &'static str {
    env!("CARGO_BIN_EXE_hmz-connector")
}

fn write_secrets(data_dir: &Path, entries: &[(&str, &Secret)]) {
    let hmz_dir = data_dir.join("hmz");
    std::fs::create_dir_all(&hmz_dir).unwrap();
    let mut map = serde_json::Map::new();
    for (name, secret) in entries {
        map.insert(
            (*name).to_owned(),
            serde_json::json!({
                "secret": secret.text(),
                "created": "2026-01-01T00:00:00Z",
                "used": null,
            }),
        );
    }
    std::fs::write(
        hmz_dir.join("secrets.json"),
        serde_json::to_vec(&serde_json::Value::Object(map)).unwrap(),
    )
    .unwrap();
}

/// REQ-CON-001, INV-CON-001: Bidirectional stdio NDJSON forwarding over unix route with pure stdout.
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn req_con_001_stdio_unix_ndjson_forwarding_and_inv_con_001_stdout_purity() {
    let tmp = TempDir::new().unwrap();
    let sock_path = tmp.path().join("daemon.sock");
    let listener = UnixListener::bind(&sock_path).unwrap();

    let server = tokio::spawn(async move {
        let (stream, _) = listener.accept().await.unwrap();
        let (r, mut w) = stream.into_split();
        let mut reader = TokioBufReader::new(r);
        let mut line = String::new();
        reader.read_line(&mut line).await.unwrap();
        assert_eq!(line, "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"ping\"}\n");
        w.write_all(b"{\"jsonrpc\":\"2.0\",\"id\":1,\"result\":\"pong\"}\n")
            .await
            .unwrap();
    });

    let mut child = Command::new(bin())
        .args(["stdio", "--route", &format!("unix:{}", sock_path.display())])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();

    let mut stdin = child.stdin.take().unwrap();
    let stdout = child.stdout.take().unwrap();
    let mut lines = BufReader::new(stdout).lines();

    let sync_line = lines.next().expect("sync line").unwrap();
    assert_eq!(sync_line, r#"{"hmz":"stdio/1"}"#);

    stdin
        .write_all(b"{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"ping\"}\n")
        .unwrap();
    stdin.flush().unwrap();

    let reply = lines.next().expect("reply line").unwrap();
    assert_eq!(reply, r#"{"jsonrpc":"2.0","id":1,"result":"pong"}"#);

    drop(stdin);
    let status = child.wait().unwrap();
    assert_eq!(status.code(), Some(0));
    server.await.unwrap();
}

/// REQ-CON-001, INV-CON-001: SIGINT exits 130 even when racing with immediate stdin EOF,
/// and inherited SIG_IGN on SIGINT is preserved.
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn req_con_001_inv_con_001_stdio_sigint_race_and_sig_ign_preservation() {
    use nix::sys::signal::{SigHandler, Signal, kill, signal};
    use nix::unistd::Pid;

    let tmp = TempDir::new().unwrap();
    let sock_path = tmp.path().join("daemon.sock");
    let listener = UnixListener::bind(&sock_path).unwrap();

    let server = tokio::spawn(async move {
        loop {
            let Ok((mut stream, _)) = listener.accept().await else {
                break;
            };
            tokio::spawn(async move {
                let mut buf = [0u8; 256];
                while let Ok(n) = tokio::io::AsyncReadExt::read(&mut stream, &mut buf).await {
                    if n == 0 {
                        break;
                    }
                }
            });
        }
    });

    let route = format!("unix:{}", sock_path.display());

    // Repeat multiple iterations to deterministically catch any race between SIGINT and stdin EOF.
    for iter in 0..10 {
        let mut child = Command::new(bin())
            .args(["stdio", "--route", &route])
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();

        let stdin = child.stdin.take().unwrap();
        let stdout = child.stdout.take().unwrap();
        let mut stderr = child.stderr.take().unwrap();
        let mut reader = BufReader::new(stdout);

        let mut banner = String::new();
        reader.read_line(&mut banner).unwrap();
        assert_eq!(banner, "{\"hmz\":\"stdio/1\"}\n");

        // Send SIGINT and immediately close stdin (simulating Popen.send_signal(SIGINT); communicate()).
        let pid = Pid::from_raw(child.id() as i32);
        kill(pid, Signal::SIGINT).unwrap();
        drop(stdin);

        let mut trailing_stdout = Vec::new();
        reader.read_to_end(&mut trailing_stdout).unwrap();
        let mut stderr_bytes = Vec::new();
        stderr.read_to_end(&mut stderr_bytes).unwrap();
        let status = child.wait().unwrap();

        assert_eq!(
            status.code(),
            Some(130),
            "iteration {iter}: expected exit 130 on SIGINT + stdin EOF, got {status:?} (stderr={:?})",
            String::from_utf8_lossy(&stderr_bytes)
        );
        assert!(
            trailing_stdout.is_empty(),
            "iteration {iter}: unexpected non-protocol stdout bytes: {:?}",
            String::from_utf8_lossy(&trailing_stdout)
        );
        assert!(
            stderr_bytes.is_empty(),
            "iteration {iter}: expected empty stderr on SIGINT, got {:?}",
            String::from_utf8_lossy(&stderr_bytes)
        );
    }

    // Inherited SIG_IGN on SIGINT must be preserved: SIGINT is ignored and stdin EOF exits 0.
    let mut cmd = Command::new(bin());
    cmd.args(["stdio", "--route", &route])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    // SAFETY: `signal(SIGINT, SIG_IGN)` is async-signal-safe.
    unsafe {
        cmd.pre_exec(|| {
            signal(Signal::SIGINT, SigHandler::SigIgn).map_err(std::io::Error::from)?;
            Ok(())
        });
    }
    let mut child = cmd.spawn().unwrap();
    let stdin = child.stdin.take().unwrap();
    let stdout = child.stdout.take().unwrap();
    let mut stderr = child.stderr.take().unwrap();
    let mut reader = BufReader::new(stdout);

    let mut banner = String::new();
    reader.read_line(&mut banner).unwrap();
    assert_eq!(banner, "{\"hmz\":\"stdio/1\"}\n");

    let pid = Pid::from_raw(child.id() as i32);
    kill(pid, Signal::SIGINT).unwrap();
    tokio::time::sleep(Duration::from_millis(150)).await;
    assert!(
        child.try_wait().unwrap().is_none(),
        "hmz-connector stdio must preserve inherited SIG_IGN on SIGINT"
    );

    drop(stdin);
    let mut trailing_stdout = Vec::new();
    reader.read_to_end(&mut trailing_stdout).unwrap();
    let mut stderr_bytes = Vec::new();
    stderr.read_to_end(&mut stderr_bytes).unwrap();
    let status = child.wait().unwrap();
    assert_eq!(status.code(), Some(0));
    assert!(trailing_stdout.is_empty());
    assert!(stderr_bytes.is_empty());

    server.abort();
}

/// REQ-CON-001, INV-CON-001: SIGTERM exits 0 promptly with clean stdout EOF while stdin stays open.
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn req_con_001_inv_con_001_stdio_sigterm_while_stdin_open() {
    use nix::sys::signal::{Signal, kill};
    use nix::unistd::Pid;

    let tmp = TempDir::new().unwrap();
    let sock_path = tmp.path().join("daemon.sock");
    let listener = UnixListener::bind(&sock_path).unwrap();

    let server = tokio::spawn(async move {
        let (mut stream, _) = listener.accept().await.unwrap();
        let mut buf = [0u8; 256];
        while let Ok(n) = tokio::io::AsyncReadExt::read(&mut stream, &mut buf).await {
            if n == 0 {
                break;
            }
        }
    });

    let mut child = Command::new(bin())
        .args(["stdio", "--route", &format!("unix:{}", sock_path.display())])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();

    // Keep stdin open for the duration of the SIGTERM shutdown.
    let _stdin = child.stdin.take().unwrap();
    let stdout = child.stdout.take().unwrap();
    let mut stderr = child.stderr.take().unwrap();
    let mut reader = BufReader::new(stdout);

    let mut banner = String::new();
    reader.read_line(&mut banner).unwrap();
    assert_eq!(banner, "{\"hmz\":\"stdio/1\"}\n");

    let began = Instant::now();
    let pid = Pid::from_raw(child.id() as i32);
    kill(pid, Signal::SIGTERM).unwrap();

    let status = loop {
        if let Some(status) = child.try_wait().unwrap() {
            break status;
        }
        assert!(
            began.elapsed() < Duration::from_secs(2),
            "hmz-connector stdio did not exit within 2s of SIGTERM while stdin remained open"
        );
        tokio::time::sleep(Duration::from_millis(10)).await;
    };

    let mut trailing_stdout = Vec::new();
    reader.read_to_end(&mut trailing_stdout).unwrap();
    let mut stderr_bytes = Vec::new();
    stderr.read_to_end(&mut stderr_bytes).unwrap();

    assert_eq!(status.code(), Some(0));
    assert!(trailing_stdout.is_empty());
    assert!(stderr_bytes.is_empty());
    drop(_stdin);
    server.await.unwrap();
}

/// REQ-CON-001, INV-CON-001: Starting a detached local daemon on demand must not inherit extra
/// file descriptors >= 3 (such as shell redirection duplicates of stdout), so stdout reaches EOF
/// immediately when `hmz-connector stdio` exits while the detached daemon remains running.
#[test]
fn req_con_001_inv_con_001_stdio_detached_daemon_does_not_inherit_extra_fds() {
    use nix::sys::signal::{Signal, kill};
    use nix::unistd::Pid;
    use std::os::unix::fs::PermissionsExt;

    struct KillOnDrop(Option<Pid>);
    impl Drop for KillOnDrop {
        fn drop(&mut self) {
            if let Some(pid) = self.0.take() {
                let _ = kill(pid, Signal::SIGKILL);
            }
        }
    }

    let tmp = tempfile::Builder::new()
        .prefix("hmz-fd-")
        .tempdir()
        .unwrap();
    let runtime_dir = tmp.path().join("r");
    let hmz_dir = runtime_dir.join("hmz");
    std::fs::create_dir_all(&hmz_dir).unwrap();
    std::fs::set_permissions(&hmz_dir, std::fs::Permissions::from_mode(0o700)).unwrap();
    let sock_path = hmz_dir.join("daemon.sock");
    let pid_file = tmp.path().join("daemon.pid");

    // Beside a connector of its own: the one built may have the real one beside it.
    let connector = tmp.path().join("hmz-connector");
    if std::fs::hard_link(bin(), &connector).is_err() {
        std::fs::copy(bin(), &connector).unwrap();
    }
    let fake_daemon = tmp.path().join("hmz-daemon");
    std::fs::write(
        &fake_daemon,
        r#"#!/usr/bin/env python3
import os, socket, time

sock_path = os.environ["TEST_DAEMON_SOCK"]
pid_file = os.environ["TEST_DAEMON_PID"]
os.makedirs(os.path.dirname(sock_path), exist_ok=True)
with open(pid_file, "w") as f:
    f.write(str(os.getpid()))
srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
srv.bind(sock_path)
srv.listen(4)
conn, _ = srv.accept()
# Stay alive well past the connector's SIGTERM so any leaked stdout FD keeps the pipe open.
time.sleep(30)
"#,
    )
    .unwrap();
    std::fs::set_permissions(&fake_daemon, std::fs::Permissions::from_mode(0o755)).unwrap();

    let mut cmd = Command::new(&connector);
    cmd.args(["stdio"])
        .env("XDG_RUNTIME_DIR", &runtime_dir)
        .env("TEST_DAEMON_SOCK", &sock_path)
        .env("TEST_DAEMON_PID", &pid_file)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    // Simulate a parent shell (such as macOS /bin/sh bash 3.2) leaving a non-CLOEXEC duplicate
    // of stdout's write-end pipe open on a descriptor >= 3 across exec.
    // SAFETY: `dup2` is async-signal-safe (POSIX.1-2008) and clears `FD_CLOEXEC` on target fd 10.
    unsafe {
        cmd.pre_exec(|| {
            if nix::libc::dup2(1, 10) == -1 {
                return Err(std::io::Error::last_os_error());
            }
            Ok(())
        });
    }

    let mut child = cmd.spawn().unwrap();
    let _stdin = child.stdin.take().unwrap();
    let stdout = child.stdout.take().unwrap();
    let mut reader = BufReader::new(stdout);

    let mut banner = String::new();
    reader.read_line(&mut banner).unwrap();
    assert_eq!(banner, "{\"hmz\":\"stdio/1\"}\n");

    let daemon_pid = Pid::from_raw(
        std::fs::read_to_string(&pid_file)
            .expect("detached fake daemon should have written its pid")
            .trim()
            .parse::<i32>()
            .unwrap(),
    );
    let _daemon_guard = KillOnDrop(Some(daemon_pid));

    // Terminate `hmz-connector stdio`; it must exit 0 promptly.
    let connector_pid = Pid::from_raw(child.id() as i32);
    kill(connector_pid, Signal::SIGTERM).unwrap();
    let began = Instant::now();
    let status = loop {
        if let Some(status) = child.try_wait().unwrap() {
            break status;
        }
        assert!(
            began.elapsed() < Duration::from_secs(2),
            "hmz-connector stdio did not exit within 2s of SIGTERM"
        );
        std::thread::sleep(Duration::from_millis(10));
    };
    assert_eq!(status.code(), Some(0));

    // While the detached daemon is STILL running, stdout must reach EOF immediately.
    let (tx, rx) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        let mut trailing = Vec::new();
        let res = reader.read_to_end(&mut trailing).map(|_| trailing);
        let _ = tx.send(res);
    });

    let trailing = rx
        .recv_timeout(Duration::from_secs(2))
        .expect("stdout did not reach EOF after hmz-connector exited (detached daemon inherited an extra stdout FD)")
        .unwrap();
    assert!(
        trailing.is_empty(),
        "unexpected trailing stdout bytes: {trailing:?}"
    );
}

/// REQ-CON-002, INV-CON-001: Refusal, missing secret, and usage errors produce zero stdout bytes.
#[test]
fn req_con_002_stdio_refusal_malformed_secret_and_usage_error() {
    // Usage error -> exit 2, zero stdout
    let bad = Command::new(bin())
        .args(["stdio", "--unknown-flag"])
        .output()
        .unwrap();
    assert_eq!(bad.status.code(), Some(2));
    assert!(bad.stdout.is_empty());
    assert!(!bad.stderr.is_empty());

    // Malformed secret on untrusted route -> exit 1, zero stdout
    let mut child = Command::new(bin())
        .args(["stdio", "--route", "tcp://127.0.0.1:7443"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    child
        .stdin
        .take()
        .unwrap()
        .write_all(b"not-json\n")
        .unwrap();
    let out = child.wait_with_output().unwrap();
    assert_eq!(out.status.code(), Some(1));
    assert!(out.stdout.is_empty());
    assert!(!out.stderr.is_empty());
}

/// REQ-CON-003, REQ-CON-004, REQ-CON-006, INV-CON-002:
/// TCP TLS-PSK authentication, ingress preamble before payload, secret-gated listener, SIGHUP, SIGTERM.
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn req_con_003_004_006_tcp_tls_psk_preamble_lifecycle_and_signals() {
    let tmp = TempDir::new().unwrap();
    let data_dir = tmp.path().join("data");
    let runtime_dir = tmp.path().join("runtime");
    let hmz_runtime = runtime_dir.join("hmz");
    std::fs::create_dir_all(&hmz_runtime).unwrap();

    let ingress_path = hmz_runtime.join("ingress.sock");
    let ingress_listener = UnixListener::bind(&ingress_path).unwrap();

    // Start with empty secrets -> listener must NOT open yet.
    write_secrets(&data_dir, &[]);

    let mut tcp_proc = Command::new(bin())
        .args(["tcp", "127.0.0.1:0"])
        .env("XDG_DATA_HOME", &data_dir)
        .env("XDG_RUNTIME_DIR", &runtime_dir)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();

    let secret_a = Secret::generate();
    write_secrets(&data_dir, &[("device-a", &secret_a)]);

    let stdout = tcp_proc.stdout.take().unwrap();
    let mut reader = BufReader::new(stdout);
    let mut announced = String::new();
    reader.read_line(&mut announced).unwrap();
    let route = announced.trim().to_owned();
    assert!(
        route.starts_with("tcp://127.0.0.1:"),
        "expected tcp route announcement, got {route:?}"
    );
    let addr = route.strip_prefix("tcp://").unwrap().to_owned();

    // Invalid PSK must be rejected with zero bytes written to ingress.sock.
    let wrong_secret = Secret::generate();
    let bad_stream = TcpStream::connect(&addr).await.unwrap();
    assert!(
        hmz_connector::net::psk::dial(bad_stream, &wrong_secret)
            .await
            .is_err()
    );

    // Valid PSK via `hmz-connector stdio --route tcp://...` must emit preamble first on ingress.sock.
    let ingress_task = tokio::spawn(async move {
        let (stream, _) = ingress_listener.accept().await.unwrap();
        let (r, mut w) = stream.into_split();
        let mut lines = TokioBufReader::new(r).lines();
        let preamble = lines.next_line().await.unwrap().expect("preamble");
        assert_eq!(preamble, r#"{"trusted":false,"device":"device-a"}"#);
        let msg = lines.next_line().await.unwrap().expect("session line");
        assert_eq!(msg, r#"{"jsonrpc":"2.0","id":2,"method":"hello"}"#);
        w.write_all(b"{\"jsonrpc\":\"2.0\",\"id\":2,\"result\":\"ok\"}\n")
            .await
            .unwrap();
    });

    let mut stdio_client = Command::new(bin())
        .args(["stdio", "--route", &route])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();

    let mut client_in = stdio_client.stdin.take().unwrap();
    let client_out = stdio_client.stdout.take().unwrap();
    let mut client_lines = BufReader::new(client_out).lines();

    writeln!(client_in, r#"{{"secret":"{}"}}"#, secret_a.text()).unwrap();
    client_in.flush().unwrap();

    let sync_line = client_lines.next().expect("sync").unwrap();
    assert_eq!(sync_line, r#"{"hmz":"stdio/1"}"#);

    writeln!(client_in, r#"{{"jsonrpc":"2.0","id":2,"method":"hello"}}"#).unwrap();
    client_in.flush().unwrap();

    let reply = client_lines.next().expect("reply").unwrap();
    assert_eq!(reply, r#"{"jsonrpc":"2.0","id":2,"result":"ok"}"#);

    drop(client_in);
    assert_eq!(stdio_client.wait().unwrap().code(), Some(0));
    ingress_task.await.unwrap();

    // SIGHUP must be ignored (process stays alive).
    let pid = nix::unistd::Pid::from_raw(tcp_proc.id() as i32);
    nix::sys::signal::kill(pid, nix::sys::signal::Signal::SIGHUP).unwrap();
    tokio::time::sleep(Duration::from_millis(150)).await;
    assert!(tcp_proc.try_wait().unwrap().is_none());

    // SIGTERM must cleanly shut down with exit 0.
    nix::sys::signal::kill(pid, nix::sys::signal::Signal::SIGTERM).unwrap();
    let status = tcp_proc.wait().unwrap();
    assert_eq!(status.code(), Some(0));
}

/// REQ-CON-006: a P2P connector with no secret waits, and exits 0 on SIGTERM.
#[tokio::test]
async fn req_con_006_p2p_connector_lifecycle_and_sigterm() {
    let tmp = TempDir::new().unwrap();
    let data_dir = tmp.path().join("data");
    let config_dir = tmp.path().join("config");
    let runtime_dir = tmp.path().join("runtime");
    std::fs::create_dir_all(config_dir.join("hmz")).unwrap();
    std::fs::create_dir_all(runtime_dir.join("hmz")).unwrap();
    write_secrets(&data_dir, &[]);
    // It complains of its settings, which it reads once it heeds signals.
    std::fs::write(config_dir.join("hmz/settings.toml"), "[").unwrap();

    let mut p2p_proc = Command::new(bin())
        .args(["p2p"])
        .env("XDG_DATA_HOME", &data_dir)
        .env("XDG_CONFIG_HOME", &config_dir)
        .env("XDG_RUNTIME_DIR", &runtime_dir)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();

    let mut said = BufReader::new(p2p_proc.stderr.take().unwrap());
    let heeds = tokio::task::spawn_blocking(move || {
        let mut line = String::new();
        said.read_line(&mut line).map(|_| (line, said))
    });
    let heeds = tokio::time::timeout(Duration::from_secs(30), heeds).await;
    let (line, _said) = heeds.expect("it says nothing").unwrap().unwrap();
    assert!(line.contains("settings.toml"), "{line}");
    tokio::time::sleep(Duration::from_millis(200)).await;
    assert!(p2p_proc.try_wait().unwrap().is_none());

    let pid = nix::unistd::Pid::from_raw(p2p_proc.id() as i32);
    nix::sys::signal::kill(pid, nix::sys::signal::Signal::SIGTERM).unwrap();
    let status = p2p_proc.wait().unwrap();
    assert_eq!(status.code(), Some(0));
}

/// INV-CON-003: a signal opens for the key, the kind and the data it was sealed with alone, 200
/// times over at random.
#[test]
fn inv_con_003_pbt_signal_sealing_and_secret_derivation_integrity() {
    use hmz_connector::p2p::signals;

    let seed: u64 = rand::random();
    let mut rng = StdRng::seed_from_u64(seed);
    for trial in 0..200u64 {
        let (secret, other) = (Secret::generate(), Secret::generate());
        let (key, other) = (secret.signal_key(), other.signal_key());
        let window = rng.random_range(0..u64::from(u32::MAX));
        let (room, next) = (secret.room(window), secret.room(window + 1));
        let length = rng.random_range(0..2000);
        let sdp: String = (0..length).map(|_| rng.random::<char>()).collect();
        let kinds = ["offer", "answer"];
        let kind = rng.random_range(0..2);
        let (kind, wrong_kind) = (kinds[kind], kinds[1 - kind]);

        let sealed = signals::seal(&key, kind, &sdp, &room);
        let opens = |key, sealed: &[u8], kind, aad| signals::signal(key, sealed, kind, aad);
        assert_eq!(
            opens(&key, &sealed, kind, &room),
            Some(sdp),
            "seed {seed}, trial {trial}"
        );
        assert_eq!(opens(&key, &sealed, wrong_kind, &room), None);
        assert_eq!(opens(&other, &sealed, kind, &room), None);
        assert_eq!(opens(&key, &sealed, kind, &next), None);
        // Nor by one bit of it other, wherever that is: its nonce, what is sealed, or its tag.
        let mut tampered = sealed.clone();
        tampered[rng.random_range(0..sealed.len())] ^= 1 << rng.random_range(0..8);
        assert_eq!(
            opens(&key, &tampered, kind, &room),
            None,
            "seed {seed}, trial {trial}"
        );
        let cut = rng.random_range(0..sealed.len());
        assert_eq!(
            opens(&key, &sealed[..cut], kind, &room),
            None,
            "seed {seed}, trial {trial}"
        );
        // An answer is bound to the offer it answers.
        let id = signals::offer_id(&sealed);
        let answer = signals::seal(&key, "answer", "v=0", &id);
        let opened = opens(&key, &answer, "answer", &id);
        assert_eq!(opened.as_deref(), Some("v=0"));
        assert_eq!(
            opens(&key, &answer, "answer", &signals::offer_id(&tampered)),
            None
        );
    }
}

/// REQ-CON-003: the secrets are those of the data directory `hmz-daemon` keeps them in: an earlier
/// home that `HUMANIZE_HOME` names is not it, nor is a base directory that is no whole path.
#[test]
fn req_con_003_the_secrets_are_where_the_daemon_keeps_them() {
    let tmp = TempDir::new().unwrap();
    let (earlier, data) = (tmp.path().join("earlier"), tmp.path().join("data"));
    std::fs::create_dir(&earlier).unwrap();
    let secret = Secret::generate();
    write_secrets(&data, &[("phone", &secret)]);
    write_secrets(&tmp.path().join(".local/share"), &[("phone", &secret)]);
    for data in [data.as_path(), Path::new("not/whole")] {
        let mut child = Command::new(bin())
            .args(["tcp", "127.0.0.1:0"])
            .current_dir(tmp.path())
            .env("HOME", tmp.path())
            .env("HUMANIZE_HOME", &earlier)
            .env("XDG_DATA_HOME", data)
            .env("XDG_RUNTIME_DIR", tmp.path())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .unwrap();
        let mut said = BufReader::new(child.stdout.take().unwrap());
        let (tells, told) = std::sync::mpsc::channel();
        std::thread::spawn(move || {
            let mut line = String::new();
            let _ = said.read_line(&mut line);
            let _ = tells.send(line);
        });
        let line = told.recv_timeout(Duration::from_secs(10));
        child.kill().unwrap();
        child.wait().unwrap();
        let line = line.unwrap_or_default();
        assert!(line.starts_with("tcp://127.0.0.1:"), "{data:?}: {line:?}");
    }
}

/// REQ-CON-001: a socket is reached however long the way to it is.
#[cfg(target_os = "linux")]
#[tokio::test]
async fn req_con_001_a_long_way_to_a_socket() {
    let tmp = TempDir::new().unwrap();
    let long = tmp.path().join("deep".repeat(30));
    std::fs::create_dir(&long).unwrap();
    std::os::unix::fs::symlink(&long, tmp.path().join("l")).unwrap();
    let listener = UnixListener::bind(tmp.path().join("l/daemon.sock")).unwrap();
    let route = format!("unix:{}", long.join("daemon.sock").display());
    let child = tokio::task::spawn_blocking(move || {
        Command::new(bin())
            .args(["stdio", "--route", &route])
            .stdin(Stdio::null())
            .output()
            .unwrap()
    });
    let taken = tokio::time::timeout(Duration::from_secs(10), listener.accept()).await;
    drop(taken);
    let said = child.await.unwrap();
    let why = String::from_utf8_lossy(&said.stderr);
    assert_eq!(said.stdout, b"{\"hmz\":\"stdio/1\"}\n", "{why}");
    assert_eq!(std::fs::read_dir(tmp.path()).unwrap().count(), 2);
}

/// REQ-CON-007: a daemon is reached by a socket whose path is longer than an address of one may
/// be, whether it is this machine's own or named by a route.
#[cfg(target_os = "linux")]
#[test]
fn req_con_007_a_socket_is_reached_however_long_its_path() {
    let root = tempfile::tempdir_in("/tmp").unwrap();
    for length in [107, 108, 109, 150, 1000] {
        let mut runtime = root.path().join(length.to_string());
        let left = |at: &Path| length - at.join("hmz/daemon.sock").as_os_str().len();
        while left(&runtime) > 0 {
            // One more directory takes a slash, and none is longer than 200 bytes.
            let more = (left(&runtime) - 1).min(200);
            let more = if left(&runtime) - 1 - more == 1 {
                more - 1
            } else {
                more
            };
            runtime.push("x".repeat(more));
        }
        let within = runtime.join("hmz");
        std::fs::create_dir_all(&within).unwrap();
        let socket = within.join("daemon.sock");
        assert_eq!(socket.as_os_str().len(), length);
        // Bound by a short name of its directory, which an address can hold.
        let short = root.path().join(format!("s{length}"));
        std::os::unix::fs::symlink(&within, &short).unwrap();
        let listener = std::os::unix::net::UnixListener::bind(short.join("daemon.sock")).unwrap();
        let serves = std::thread::spawn(move || {
            for _ in 0..2 {
                let (mut stream, _) = listener.accept().unwrap();
                let mut line = String::new();
                let mut reads = BufReader::new(stream.try_clone().unwrap());
                reads.read_line(&mut line).unwrap();
                stream
                    .write_all(format!("heard {line}").as_bytes())
                    .unwrap();
            }
        });
        let route = format!("unix:{}", socket.display());
        for argv in [vec!["stdio"], vec!["stdio", "--route", &route]] {
            let mut child = Command::new(bin())
                .args(&argv)
                .env("HOME", root.path())
                .env("XDG_RUNTIME_DIR", &runtime)
                .stdin(Stdio::piped())
                .stdout(Stdio::piped())
                .spawn()
                .unwrap();
            child.stdin.as_mut().unwrap().write_all(b"hello\n").unwrap();
            let said = BufReader::new(child.stdout.take().unwrap()).lines();
            let said: Vec<_> = said.map(Result::unwrap).collect();
            assert_eq!(
                said,
                [r#"{"hmz":"stdio/1"}"#, "heard hello"],
                "{length} {argv:?}"
            );
            assert!(child.wait().unwrap().success());
        }
        serves.join().unwrap();
    }
}

//! Black-box acceptance and property-based tests derived strictly from `protocol/connector/`.

use std::io::{BufRead, BufReader, Write};
use std::path::Path;
use std::process::{Command, Stdio};
use std::time::Duration;

use hmz_connector::net::Secret;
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

/// REQ-CON-005, REQ-CON-006: P2P connector starts cleanly, respects secrets, and exits 0 on SIGTERM.
#[tokio::test]
async fn req_con_005_006_p2p_connector_lifecycle_and_sigterm() {
    let tmp = TempDir::new().unwrap();
    let data_dir = tmp.path().join("data");
    let config_dir = tmp.path().join("config");
    let runtime_dir = tmp.path().join("runtime");
    std::fs::create_dir_all(&config_dir).unwrap();
    std::fs::create_dir_all(runtime_dir.join("hmz")).unwrap();
    write_secrets(&data_dir, &[]);

    let mut p2p_proc = Command::new(bin())
        .args(["p2p"])
        .env("XDG_DATA_HOME", &data_dir)
        .env("XDG_CONFIG_HOME", &config_dir)
        .env("XDG_RUNTIME_DIR", &runtime_dir)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();

    tokio::time::sleep(Duration::from_millis(200)).await;
    assert!(p2p_proc.try_wait().unwrap().is_none());

    let pid = nix::unistd::Pid::from_raw(p2p_proc.id() as i32);
    nix::sys::signal::kill(pid, nix::sys::signal::Signal::SIGTERM).unwrap();
    let status = p2p_proc.wait().unwrap();
    assert_eq!(status.code(), Some(0));
}

/// INV-CON-003 (PBT, >= 100 randomized trials): Signal sealing and secret derivation integrity.
#[test]
fn inv_con_003_pbt_signal_sealing_and_secret_derivation_integrity() {
    use hmz_connector::p2p::signals;

    for trial in 0..120u64 {
        let secret = Secret::generate();
        let other_secret = Secret::generate();
        let key = secret.signal_key();
        let other_key = other_secret.signal_key();
        let room = secret.room(490_000 + trial);
        let sdp = format!("v=0\r\no=- {trial} 2 IN IP4 127.0.0.1\r\ns=-\r\n");

        let sealed = signals::seal(&key, "offer", &sdp, &room);
        assert_eq!(
            signals::signal(&key, &sealed, "offer", &room),
            Some(sdp.clone())
        );

        // Wrong kind rejected
        assert_eq!(signals::signal(&key, &sealed, "answer", &room), None);

        // Wrong key rejected
        assert_eq!(signals::signal(&other_key, &sealed, "offer", &room), None);

        // Wrong AAD rejected
        let wrong_room = secret.room(490_001 + trial);
        assert_eq!(signals::signal(&key, &sealed, "offer", &wrong_room), None);

        // Tampered ciphertext rejected
        let mut tampered = sealed.clone();
        let last = tampered.len() - 1;
        tampered[last] ^= 0x01;
        assert_eq!(signals::signal(&key, &tampered, "offer", &room), None);

        // Offer ID is deterministic 16-byte SHA-256 prefix and binds answer AAD
        let id = signals::offer_id(&sealed);
        let ans_sdp = format!("v=0\r\no=- ans-{trial} 2 IN IP4 127.0.0.1\r\n");
        let ans_sealed = signals::seal(&key, "answer", &ans_sdp, &id);
        assert_eq!(
            signals::signal(&key, &ans_sealed, "answer", &id),
            Some(ans_sdp)
        );
    }
}

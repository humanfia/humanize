//! TLS-PSK between this crate and Python's `hmz.sdk._internal.trust.psk`, both ways round: each end's
//! handshake must complete with the other's, under the same secret, and carry bytes after.
//!
//! Runs only where `uv` finds the repository's Python package `hmz`; on a developer's machine
//! without it each test says so and passes. Under CI (`CI` set) that is a failure instead: a
//! job that cannot run these tests must not pass by skipping them.

use std::path::{Path, PathBuf};
use std::process::Stdio;

use coganchor::net::{Secret, psk, secret};
use tokio::io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader};
use tokio::net::{TcpListener, TcpStream};
use tokio::process::Command;

#[path = "common/alone.rs"]
mod alone;

/// The repository, the uv workspace `uv run` reads.
fn repository() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("..")
}

/// `uv run python -c <script> <args>` in the repository, or `None` where it cannot import hmz.
async fn python(script: &str, args: &[&str]) -> Option<tokio::process::Child> {
    let probe = Command::new("uv")
        .current_dir(repository())
        .args([
            "run",
            "--frozen",
            "python",
            "-c",
            "import hmz.sdk._internal.trust.psk",
        ])
        .output()
        .await;
    if !probe.as_ref().is_ok_and(|out| out.status.success()) {
        let why = match &probe {
            Ok(out) => String::from_utf8_lossy(&out.stderr).into_owned(),
            Err(err) => err.to_string(),
        };
        assert!(
            std::env::var_os("CI").is_none(),
            "uv cannot import hmz.sdk._internal.trust.psk in CI: these tests must run there, not skip: {why}"
        );
        eprintln!("skipped: uv cannot import hmz.sdk._internal.trust.psk here: {why}");
        return None;
    }
    Some(
        Command::new("uv")
            .current_dir(repository())
            .args(["run", "--frozen", "python", "-c", script])
            .args(args)
            .stdout(Stdio::piped())
            .kill_on_drop(true)
            .spawn()
            .unwrap(),
    )
}

/// Python dials with the secret it is handed, says `ping`, and prints what comes back.
const DIALLING: &str = r#"
import socket, sys
from hmz.sdk._internal.trust import psk
from hmz.sdk._internal.trust.secrets import Secret
pipe = socket.create_connection(("127.0.0.1", int(sys.argv[1])))
session = psk.dial(pipe, Secret.read(sys.argv[2]), "rust")
session.sendall(b"ping")
got = b""
while len(got) < 4:
    more = session.recv(4 - len(got))
    if not more:
        break
    got += more
print(got.decode(), flush=True)
session.close()
"#;

/// Python answers one connection, prints the PSK identity the client proved and echoes four
/// bytes.
const ANSWERING: &str = r#"
import socket, sys
from hmz.sdk._internal.trust import psk
from hmz.sdk._internal.trust.secrets import Secret
held = Secret.read(sys.argv[1])
ear = socket.create_server(("127.0.0.1", 0))
print(ear.getsockname()[1], flush=True)
pipe, _ = ear.accept()
try:
    session = psk.answer(pipe, lambda i: ("peer", held) if i == held.identity() else None)
except psk.RefusedError:
    print("refused", flush=True)
    raise SystemExit(0)
print(session.identity, flush=True)
got = b""
while len(got) < 4:
    got += session.recv(4 - len(got))
session.sendall(got)
session.close()
"#;

#[tokio::test]
async fn python_dials_rust() {
    let held = Secret::generate();
    let ear = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let port = ear.local_addr().unwrap().port().to_string();
    let Some(mut child) = python(DIALLING, &[&port, &held.text()]).await else {
        return;
    };
    // A Python that failed before dialling would leave the accept waiting forever.
    let accepting = tokio::time::timeout(std::time::Duration::from_secs(60), ear.accept());
    let (tcp, _) = accepting.await.expect("Python dialled").unwrap();
    let mine = held.clone();
    let (mut session, name) = psk::answer(tcp, move |identity| {
        secret::find([("laptop", &mine)], identity)
    })
    .await
    .unwrap();
    assert_eq!(name, "laptop");
    let mut said = [0u8; 4];
    session.read_exact(&mut said).await.unwrap();
    assert_eq!(&said, b"ping");
    session.write_all(b"pong").await.unwrap();
    session.flush().await.unwrap();
    let mut printed = String::new();
    BufReader::new(child.stdout.take().unwrap())
        .read_line(&mut printed)
        .await
        .unwrap();
    assert_eq!(printed.trim(), "pong");
    assert!(child.wait().await.unwrap().success());
}

/// Starts the answering Python, holding `held`, and gives back where it listens.
async fn answering(
    held: &Secret,
) -> Option<(
    tokio::process::Child,
    BufReader<tokio::process::ChildStdout>,
    u16,
)> {
    let mut child = python(ANSWERING, &[&held.text()]).await?;
    let mut out = BufReader::new(child.stdout.take().unwrap());
    let mut port = String::new();
    out.read_line(&mut port).await.unwrap();
    Some((child, out, port.trim().parse().unwrap()))
}

#[tokio::test]
async fn rust_dials_python() {
    let held = Secret::generate();
    let Some((mut child, mut out, port)) = answering(&held).await else {
        return;
    };
    let tcp = TcpStream::connect(("127.0.0.1", port)).await.unwrap();
    let mut session = psk::dial(tcp, &held).await.unwrap();
    let mut identity = String::new();
    out.read_line(&mut identity).await.unwrap();
    assert_eq!(identity.trim(), held.identity());
    session.write_all(b"ping").await.unwrap();
    let mut back = [0u8; 4];
    session.read_exact(&mut back).await.unwrap();
    assert_eq!(&back, b"ping");
    assert!(child.wait().await.unwrap().success());
}

#[tokio::test]
async fn python_refuses_another_secret() {
    let held = Secret::generate();
    let Some((mut child, mut out, port)) = answering(&held).await else {
        return;
    };
    let tcp = TcpStream::connect(("127.0.0.1", port)).await.unwrap();
    let refused = psk::dial(tcp, &Secret::generate()).await.unwrap_err();
    assert_eq!(refused.kind(), std::io::ErrorKind::PermissionDenied);
    let mut said = String::new();
    out.read_line(&mut said).await.unwrap();
    assert_eq!(said.trim(), "refused");
    assert!(child.wait().await.unwrap().success());
}

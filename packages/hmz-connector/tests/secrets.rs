//! Who a `secrets.json` admits, entry by entry, as `protocol/daemon/schemas/secrets.schema.json`
//! has it and `protocol/connector/` has the connector go by it.

use std::io::{BufRead, BufReader};
use std::path::Path;
use std::process::{Child, Command, Stdio};
use std::sync::mpsc::{Receiver, channel};
use std::time::Duration;

use hmz_connector::net::{Secret, psk};
use serde_json::{Value, json};
use tempfile::TempDir;
use tokio::io::{AsyncBufReadExt, BufReader as TokioBufReader};
use tokio::net::{TcpStream, UnixListener};

/// Killed however the test ends.
struct Running(Child);

impl Drop for Running {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

fn listens(at: &Path) -> (Running, Receiver<String>) {
    let mut child = Command::new(env!("CARGO_BIN_EXE_hmz-connector"))
        .args(["tcp", "127.0.0.1:0"])
        .env("HOME", at)
        .env("XDG_CONFIG_HOME", at)
        .env("XDG_DATA_HOME", at)
        .env("XDG_RUNTIME_DIR", at)
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .unwrap();
    let said = BufReader::new(child.stdout.take().unwrap());
    let (tells, told) = channel();
    std::thread::spawn(move || {
        for line in said.lines().map_while(Result::ok) {
            let _ = tells.send(line);
        }
    });
    (Running(child), told)
}

async fn dials(addr: &str, secret: &Secret) -> std::io::Result<()> {
    let tcp = TcpStream::connect(addr).await?;
    psk::dial(tcp, secret).await.map(drop)
}

fn entry(secret: &str) -> Value {
    json!({"secret": secret, "created": "2026-01-02T03:04:05Z", "used": null})
}

/// REQ-CON-003, REQ-CON-004: an entry that is not as the schema has it admits nobody, and takes
/// nobody else's way in.
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn req_con_003_004_a_bad_entry_admits_nobody_and_leaves_the_others_alone() {
    let tmp = TempDir::new().unwrap();
    let hmz = tmp.path().join("hmz");
    std::fs::create_dir(&hmz).unwrap();
    let ingress = UnixListener::bind(hmz.join("ingress.sock")).unwrap();
    let writes = |held: &Value| {
        // Renamed over, as the daemon writes it, so that no half of it is ever read.
        let new = hmz.join("new");
        std::fs::write(&new, held.to_string()).unwrap();
        std::fs::rename(new, hmz.join("secrets.json")).unwrap();
    };

    let with = |name: &str, value: Value| {
        let secret = Secret::generate();
        let mut entry = entry(&secret.text());
        entry[name] = value;
        (secret, entry)
    };
    let without = |name: &str| {
        let secret = Secret::generate();
        let mut entry = entry(&secret.text());
        entry.as_object_mut().unwrap().remove(name);
        (secret, entry)
    };
    let (caps, undashed, twice) = (Secret::generate(), Secret::generate(), Secret::generate());
    let bad = [
        ("secret-missing", without("secret")),
        ("secret-a-number", with("secret", json!(5))),
        ("secret-short", with("secret", json!("abcd"))),
        ("caps", (caps.clone(), entry(&caps.text().to_uppercase()))),
        (
            "undashed",
            (undashed.clone(), entry(&undashed.text().replace('-', ""))),
        ),
        ("created-missing", without("created")),
        (
            "created-two-lines",
            with("created", json!("2026-01-02T03:04:05Z\n")),
        ),
        (
            "created-no-day",
            with("created", json!("2026-02-30T03:04:05Z")),
        ),
        (
            "created-elsewhere",
            with("created", json!("2026-01-02T03:04:05+00:00")),
        ),
        ("used-missing", without("used")),
        ("used-no-time", with("used", json!("soon"))),
        ("used-a-number", with("used", json!(0))),
        ("one-too-many", with("note", json!("mine"))),
        ("local", with("used", Value::Null)),
        ("a_b", with("used", Value::Null)),
        ("a.b", with("used", Value::Null)),
        ("Capital", with("used", Value::Null)),
        ("-first", with("used", Value::Null)),
        ("two-lines\n", with("used", Value::Null)),
        (
            "a23456789012345678901234567890123",
            with("used", Value::Null),
        ),
        ("twice", (twice.clone(), entry(&twice.text()))),
        (
            "twice-again",
            (twice.clone(), entry(&twice.text().to_uppercase())),
        ),
    ];
    let mut held = json!({"null": null, "text": "abcd", "list": []});
    for (name, (_, entry)) in &bad {
        held[*name] = entry.clone();
    }
    writes(&held);

    let (_running, told) = listens(tmp.path());
    let early = told.recv_timeout(Duration::from_millis(1500));
    assert!(early.is_err(), "it listens with no secret: {early:?}");

    let good = [
        ("phone", with("used", json!("2026-01-02T03:04:05Z"))),
        ("2nd", with("used", Value::Null)),
        (
            "a2345678901234567890123456789012",
            with("used", Value::Null),
        ),
    ];
    for (name, (_, entry)) in &good {
        held[*name] = entry.clone();
    }
    writes(&held);
    let line = told.recv_timeout(Duration::from_secs(10)).unwrap();
    let addr = line.strip_prefix("tcp://").unwrap();

    for (name, (secret, _)) in &bad {
        assert!(dials(addr, secret).await.is_err(), "{name:?} was admitted");
    }
    for (name, (secret, _)) in &good {
        dials(addr, secret)
            .await
            .unwrap_or_else(|why| panic!("{name}: {why}"));
        let taken = tokio::time::timeout(Duration::from_secs(10), ingress.accept()).await;
        let mut lines = TokioBufReader::new(taken.unwrap().unwrap().0).lines();
        let preamble = lines.next_line().await.unwrap().unwrap();
        assert_eq!(
            preamble,
            format!(r#"{{"trusted":false,"device":"{name}"}}"#)
        );
    }
}

/// REQ-CON-003: a file that names a secret twice says two things of it, so it admits nobody.
#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn req_con_003_a_file_naming_a_secret_twice_admits_nobody() {
    let tmp = TempDir::new().unwrap();
    let hmz = tmp.path().join("hmz");
    std::fs::create_dir(&hmz).unwrap();
    let (one, other) = (Secret::generate(), Secret::generate());
    let (first, second) = (entry(&one.text()), entry(&other.text()));
    let text = format!(r#"{{"phone": {first}, "phone": {second}}}"#);
    std::fs::write(hmz.join("secrets.json"), text).unwrap();
    let (_running, told) = listens(tmp.path());
    let line = told.recv_timeout(Duration::from_millis(1500));
    assert!(line.is_err(), "it listens: {line:?}");
}

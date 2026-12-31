//! What a driver's process says of an open that is going on, and to whom.

use std::path::Path;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use crate::wire::env::{OpenRequest, Owner};
use serde_json::json;
use tempfile::TempDir;
use tokio::sync::oneshot;
use tokio_util::sync::CancellationToken;

use crate::envs::drivers::{Drivers, Host, config};
use crate::places::Places;
use crate::plugins::{DiscoveredPlugin, Kind, load_manifest};

/// The double of `tests/doubles/env`, from a copy of its own.
fn double(held: &TempDir) -> Host {
    let source = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/doubles/env");
    for one in std::fs::read_dir(source).unwrap().map(Result::unwrap) {
        std::fs::copy(one.path(), held.path().join(one.file_name())).unwrap();
    }
    let owner = Owner {
        pid: 1,
        started: "0".to_owned(),
        run: None,
    };
    Host {
        plugin: Arc::new(DiscoveredPlugin {
            manifest: load_manifest(held.path(), Kind::Env).unwrap(),
            origin: "user".to_owned(),
            root: held.path().to_owned(),
        }),
        drivers: Drivers::new(&Places::nowhere(), owner),
    }
}

fn request(name: &str) -> OpenRequest {
    let asked = json!({"name": name, "machine": name, "role": "", "workdir": "/"});
    serde_json::from_value(asked).unwrap()
}

/// REQ-ENVDRV-005, scenario "Streaming progress notifications during env.open": each open is told
/// what is said of it, and of no other, while it is going on.
#[tokio::test(flavor = "multi_thread")]
async fn each_open_hears_its_own_progress() {
    let held = TempDir::new().unwrap();
    let host = double(&held);
    let (given_up, waits) = (
        CancellationToken::new(),
        config("", &json!({"does": "wait"})),
    );
    let said: Arc<Mutex<Vec<String>>> = Arc::default();
    let (tells, told) = oneshot::channel();
    let tells = Mutex::new(Some(tells));

    let waiting = {
        let (host, given_up) = (host.clone(), given_up.clone());
        let hears = Arc::new(move |line: &str| {
            let tells = tells.lock().unwrap().take().expect("it is told once");
            tells.send(line.to_owned()).unwrap();
        });
        tokio::spawn(async move { host.open(&waits, &request("one"), hears, &given_up).await })
    };
    assert_eq!(told.await.unwrap(), "bringing up one");
    let kept = said.clone();
    let hears = Arc::new(move |line: &str| kept.lock().unwrap().push(line.to_owned()));
    let (opens, two) = (config("", &json!(null)), request("two"));
    let sandbox = host
        .open(&opens, &two, hears, &CancellationToken::new())
        .await;

    assert_eq!(sandbox.unwrap().handle, "two");
    assert_eq!(*said.lock().unwrap(), ["bringing up two"]);
    given_up.cancel();
    assert!(waiting.await.unwrap().unwrap_err().is_cancelled());
    host.drivers.close().await;
}

/// REQ-ENVDRV-021: a driver that cannot be asked does not say whether its machines can fence.
#[tokio::test(flavor = "multi_thread")]
async fn one_that_cannot_be_asked_says_nothing_of_fences() {
    let held = TempDir::new().unwrap();
    let host = double(&held);
    let fences = config("a", &json!({"unfenced": true}));
    assert_eq!(host.unfenced(&fences).await, Some(true));
    host.drivers.close().await;

    std::fs::remove_file(held.path().join("env_driver.py")).unwrap();

    assert_eq!(host.unfenced(&fences).await, None);
}

/// REQ-ENVDRV-020: one that is long in closing what it opened is waited for only for a while, and
/// is let finish.
#[tokio::test]
async fn one_that_is_long_in_closing_its_machines_is_let_finish() {
    let held = TempDir::new().unwrap();
    let host = double(&held);
    let fences = config("a", &json!({"unfenced": true}));
    assert_eq!(host.unfenced(&fences).await, Some(true));
    let closing = held.path().join("closing");
    std::fs::write(&closing, "").unwrap();

    // Whatever is waited for from here on is over as soon as nothing else is to be done.
    tokio::time::pause();
    let hour = Duration::from_secs(3600);
    let closes = tokio::time::timeout(hour, host.drivers.close()).await;
    assert!(closes.is_ok(), "whoever closes it waits for it for good");
    let until = std::time::Instant::now() + Duration::from_secs(20);
    while !held.path().join("began").exists() {
        assert!(std::time::Instant::now() < until, "it was not told to end");
        tokio::task::yield_now().await;
        std::thread::sleep(Duration::from_millis(1));
    }
    tokio::time::sleep(hour).await;

    std::fs::remove_file(closing).unwrap();
    while !held.path().join("closed").exists() {
        assert!(std::time::Instant::now() < until, "it was ended");
        std::thread::sleep(Duration::from_millis(10));
    }
}

/// REQ-ENVDRV-020, REQ-DAEMON-026: one is in a session of its own, so that what is sent to the
/// process group of whoever started it, at its terminal or by a daemon, does not reach it.
#[tokio::test]
async fn one_is_in_a_session_of_its_own() {
    let held = TempDir::new().unwrap();
    let host = double(&held);
    let fences = config("a", &json!({"unfenced": true}));
    assert_eq!(host.unfenced(&fences).await, Some(true));
    let heard = std::fs::read_to_string(held.path().join("heard.jsonl")).unwrap();
    let said: serde_json::Value = serde_json::from_str(heard.lines().next().unwrap()).unwrap();
    let pid = i32::try_from(said["pid"].as_i64().unwrap()).unwrap();
    // SAFETY: plain queries.
    let (session, own) = unsafe { (libc::getsid(pid), libc::getsid(0)) };
    assert_eq!(session, pid);
    assert_ne!(session, own);
    host.drivers.close().await;
}

/// REQ-ENVDRV-020: one that was only starting as the drivers were closed is ended once it has.
#[tokio::test]
async fn one_still_starting_as_they_are_closed_is_ended() {
    let held = TempDir::new().unwrap();
    let host = double(&held);
    for name in ["mute", "closing"] {
        std::fs::write(held.path().join(name), "").unwrap();
    }
    let until = std::time::Instant::now() + Duration::from_secs(20);
    let fences = config("a", &json!({"unfenced": true}));
    let asks = {
        let host = host.clone();
        tokio::spawn(async move { host.unfenced(&fences).await })
    };
    let heard = || std::fs::read_to_string(held.path().join("heard.jsonl")).unwrap_or_default();
    while !heard().contains("driver.hello") {
        assert!(std::time::Instant::now() < until, "it was not started");
        tokio::time::sleep(Duration::from_millis(10)).await;
    }
    asks.abort();

    tokio::time::pause();
    host.drivers.close().await;
    tokio::time::resume();
    std::fs::remove_file(held.path().join("mute")).unwrap();

    while !held.path().join("began").exists() {
        assert!(std::time::Instant::now() < until, "it was left running");
        tokio::time::sleep(Duration::from_millis(10)).await;
    }
    std::fs::remove_file(held.path().join("closing")).unwrap();
}

/// REQ-ENVDRV-020: a sandbox is taken down by a new process where the one that opened it is gone,
/// though what that one left behind holds its output open still, however many are taken down then.
#[tokio::test(flavor = "multi_thread")]
async fn every_sandbox_of_one_that_is_gone_is_closed_by_the_next() {
    let held = TempDir::new().unwrap();
    let host = double(&held);
    std::fs::write(held.path().join("leaves"), "").unwrap();
    let mut opened = Vec::new();
    for name in ["one", "two", "three"] {
        let (opens, given_up) = (config("", &json!(null)), CancellationToken::new());
        let (asked, hears) = (request(name), Arc::new(|_: &str| ()));
        let sandbox = host.open(&opens, &asked, hears, &given_up).await;
        opened.push(sandbox.unwrap());
    }
    let heard = || -> Vec<serde_json::Value> {
        let heard = std::fs::read_to_string(held.path().join("heard.jsonl")).unwrap();
        let lines = heard.lines().map(serde_json::from_str);
        lines.map(Result::unwrap).collect()
    };
    let pid = i32::try_from(heard()[0]["pid"].as_i64().unwrap()).unwrap();
    // SAFETY: a plain system call on a process this started, which nothing waited for yet.
    assert_eq!(unsafe { libc::kill(pid, libc::SIGKILL) }, 0);
    let until = std::time::Instant::now() + Duration::from_secs(20);
    // SAFETY: a plain query.
    while unsafe { libc::kill(pid, 0) } == 0 {
        assert!(std::time::Instant::now() < until, "it was not waited for");
        tokio::time::sleep(Duration::from_millis(1)).await;
    }

    // The first finds that it cannot be written to, and the others that it could not.
    let after = async |lasting: u64, at: usize| {
        tokio::time::sleep(Duration::from_millis(lasting)).await;
        host.closes(&opened[at]).await;
    };
    tokio::join!(after(0, 0), after(100, 1), after(200, 2));

    let heard = heard().into_iter();
    let closed = heard.filter(|one| one["method"] == "env.close");
    let mut closed: Vec<_> = closed
        .map(|one| {
            assert_ne!(one["pid"], pid);
            one["params"]["sandbox"]["handle"].clone()
        })
        .collect();
    closed.sort_by_key(ToString::to_string);
    assert_eq!(closed, ["one", "three", "two"]);
    host.drivers.close().await;
}

use std::path::PathBuf;

use tokio::io::{AsyncBufReadExt as _, AsyncWriteExt as _};

use super::*;
use crate::catalogue::STALE;
use crate::catalogue::testing::{READING, Server, clock};
use crate::seam::fake::FakeClock;
use crate::session::{Carried, Sessions};

struct Kept {
    root: tempfile::TempDir,
    clock: Arc<FakeClock>,
    releases: Releases,
}

fn kept() -> Kept {
    let (root, clock) = (tempfile::tempdir().unwrap(), clock());
    let places = Places::under(root.path());
    std::fs::create_dir_all(&places.config).unwrap();
    std::fs::create_dir_all(&places.machine).unwrap();
    let releases = Releases::of(places, clock.clone(), READING, "0.2.0");
    Kept {
        root,
        clock,
        releases,
    }
}

impl Kept {
    fn sets(&self, source: &str) {
        let said = format!("releases = {}\n", toml::Value::from(source));
        std::fs::write(self.releases.places.settings_toml(), said).unwrap();
    }

    fn says(&self, said: &str) -> PathBuf {
        let at = self.root.path().join("pypi.json");
        std::fs::write(&at, said).unwrap();
        self.sets(at.to_str().unwrap());
        at
    }

    fn publishes(&self, version: &str) {
        self.says(&json!({"info": {"version": version}, "releases": {}}).to_string());
    }
}

#[tokio::test]
async fn the_newest_release_is_kept_for_a_day() {
    let kept = kept();
    assert_eq!(kept.releases.latest(), None);
    kept.publishes("0.3.0");
    kept.releases.refresh().await;
    let at = kept.releases.places.releases_json();
    assert_eq!(
        std::fs::read_to_string(&at).unwrap(),
        r#"{"latest": "0.3.0"}"#
    );
    kept.publishes("0.4.0");
    kept.releases.refresh().await;
    assert_eq!(kept.releases.latest().unwrap(), "0.3.0");
    kept.clock.passes(STALE + Duration::from_secs(5));
    kept.releases.refresh().await;
    assert_eq!(kept.releases.latest().unwrap(), "0.4.0");
}

#[tokio::test]
async fn an_answer_with_no_release_keeps_nothing() {
    let kept = kept();
    for said in [
        "not json",
        "{}",
        r#"{"info": {"version": "x.y"}}"#,
        r#"{"info": {"version": 5}}"#,
    ] {
        kept.says(said);
        assert_eq!(kept.releases.fetched().await, None);
    }
    kept.sets("");
    assert_eq!(kept.releases.fetched().await, None);
    assert_eq!(kept.releases.latest(), None);
}

#[test]
fn newer_is_only_a_release_past_the_running_one() {
    for (latest, running, newer) in [
        ("0.3.0", "0.2.0", true),
        ("0.10.0", "0.9.0", true),
        ("0.2.0", "0.2.0", false),
        ("0.1.9", "0.2.0", false),
        ("0.2.0", "0.2.0-rc.1", true),
        ("0.3.0", "0.0.0", false),
        ("", "0.2.0", false),
        ("0.3.0", "unknown", false),
    ] {
        assert_eq!(is_newer(latest, running), newer, "{latest} past {running}");
    }
}

/// openrpc.json `session.hello`, `newer`; releases.schema.json.
#[tokio::test]
async fn a_newer_release_is_the_one_kept_where_it_is_later() {
    let kept = kept();
    let at = kept.releases.places.releases_json();
    for (said, newer) in [
        (r#"{"latest": "1.3.0"}"#, "1.3.0"),
        (r#"{"latest": "0.2.0"}"#, ""),
        ("", ""),
        ("[]", ""),
    ] {
        std::fs::write(&at, said).unwrap();
        assert_eq!(kept.releases.newer(false).await, newer, "{said}");
    }
}

/// Every hello that asks waits on the one asking, and for five seconds at most.
#[tokio::test]
async fn it_is_learned_once_for_the_life_of_the_daemon() {
    let kept = kept();
    let server = Server::new("404 Not Found", "", "").await;
    kept.sets(&server.url);
    for _ in 0..3 {
        assert_eq!(kept.releases.newer(true).await, "");
    }
    assert_eq!(kept.releases.newer(false).await, "");
    assert_eq!(server.heard().len(), 1);

    let kept = self::kept();
    let silent = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    kept.sets(&format!("http://{}/", silent.local_addr().unwrap()));
    let releases = kept.releases.clone();
    let hello = tokio::spawn(async move { releases.newer(true).await });
    tokio::time::sleep(Duration::from_millis(20)).await;
    assert!(!hello.is_finished());
    kept.clock.passes(LEARNING);
    assert_eq!(hello.await.unwrap(), "");
}

/// What `session.hello` answers for `newer` of a daemon of 0.2.0.
async fn hello(releases: &Releases, more: serde_json::Value) -> serde_json::Value {
    let app = DaemonApp::new(releases.places.clone());
    app.keeps(releases.clone());
    let (ours, theirs) = tokio::io::duplex(1 << 16);
    Sessions::admit(&app, tokio::io::split(theirs), Carried::local(), || true);
    let (reads, mut writes) = tokio::io::split(ours);
    let mut params = json!({
        "protocol": crate::rpc::PROTOCOL_VERSION, "client": {"name": "t", "kind": "cli"},
    });
    params["newest"] = more;
    let said = json!({"jsonrpc": "2.0", "id": 1, "method": "session.hello", "params": params});
    let said = format!("{said}\n");
    writes.write_all(said.as_bytes()).await.unwrap();
    let mut answer = String::new();
    let mut reads = tokio::io::BufReader::new(reads);
    reads.read_line(&mut answer).await.unwrap();
    let answer: serde_json::Value = serde_json::from_str(&answer).unwrap();
    answer["result"]["newer"].clone()
}

/// `session.hello`, `newer`: a newer release is said, and asked for first where the hello wants
/// it learned.
#[tokio::test]
async fn a_hello_says_a_newer_release() {
    let kept = kept();
    let body = r#"{"info": {"version": "99.1.0"}}"#;
    let server = Server::new("200 OK", "", body).await;
    kept.sets(&server.url);
    assert_eq!(hello(&kept.releases, json!(false)).await, "");
    assert!(server.heard().is_empty(), "nobody wanted it learned");
    assert_eq!(hello(&kept.releases, json!(true)).await, "99.1.0");
    assert_eq!(hello(&kept.releases, json!(false)).await, "99.1.0");
    assert_eq!(server.heard().len(), 1);

    kept.publishes("0.2.0");
    kept.clock.passes(2 * STALE);
    kept.releases.refresh().await;
    assert_eq!(hello(&kept.releases, json!(true)).await, "");
}

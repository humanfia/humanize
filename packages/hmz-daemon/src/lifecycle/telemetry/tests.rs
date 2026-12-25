//! REQ: `protocol/daemon/effects.yaml`, `observability.endpoints`: crash and halt reports, once
//! the user says yes. Sent to a server of the test's own.

use std::io::BufRead;
use std::path::Path;

use flate2::read::GzDecoder;

use super::scrub::{plainer, plainly};
use super::*;
use crate::catalogue::testing::{Server, clock};
use crate::seam::Failure;
use crate::seam::fake::FakeClock;

struct On {
    server: Server,
    clock: Arc<FakeClock>,
    reports: Arc<Reports>,
}

impl On {
    async fn new() -> Self {
        let (server, clock) = (Server::new("200 OK", "", "{}").await, clock());
        let reports = Arc::new(Reports::new(&server.url, clock.clone()));
        Self {
            server,
            clock,
            reports,
        }
    }

    /// Every report sent, as the pieces of its envelope.
    async fn sent(&self) -> Vec<Vec<Value>> {
        self.reports.flushed(Duration::from_secs(5)).await;
        let heard = self.server.heard();
        heard.iter().map(|one| pieces(one)).collect()
    }
}

/// The header of an envelope, then each item's header and what it holds.
fn pieces(request: &str) -> Vec<Value> {
    let mut rest = request.split_once("\r\n\r\n").unwrap().1;
    let (header, items) = rest.split_once('\n').unwrap();
    let mut said = vec![serde_json::from_str(header).unwrap()];
    rest = items;
    while !rest.is_empty() {
        let (header, holds) = rest.split_once('\n').unwrap();
        let header: Value = serde_json::from_str(header).unwrap();
        let length = header["length"].as_u64().unwrap() as usize;
        let (held, after) = holds.split_at(length);
        said.push(header);
        said.push(serde_json::from_str(held).unwrap_or_else(|_| held.into()));
        rest = after.strip_prefix('\n').unwrap();
    }
    said
}

fn failed(message: &str, traceback: &str) -> Failure {
    Failure::new("Raised", message)
        .with("type", json!("builtins.RuntimeError"))
        .with("traceback", json!(traceback))
}

#[tokio::test]
async fn a_crash_is_sent_whole_with_nothing_of_the_user_s() {
    let on = On::new().await;
    on.reports.about("gone", || Some(json!(1)));
    on.reports.about("gone", || None);
    on.reports.about("flow", || {
        Some(json!({
            "flow": "ralph", "at": "/Users/carol/work", "keys": ["ghp_abcdefghijklmnop", 3],
            "/home/dan": ["x".repeat(600)],
        }))
    });
    let traceback = r#"Traceback (most recent call last):
  File "/opt/x/site-packages/other/first.py", line 1, in chained
ValueError: x

During handling of the above exception, another exception occurred:

Traceback (most recent call last):
  File "/opt/v/lib/python3.12/site-packages/hmz/flows/worker.py", line 40, in runs
    return main(task)
  File "/home/eve/my-secret-project/flow.py", line 9, in secret_step
    do_secret()
  File "/opt/v/lib/python3.12/site-packages/pydantic/main.py", line 7, in check
  File "/home/eve/venv/lib/python3.12/site-packages/theirs/x.py", line 8, in theirs
  File "/opt/v/lib/python3.12/site-packages/../../secret.py", line 3, in climbs
  File "/home/eve/lib/python3.12/work.py", line 4, in work
RuntimeError: boom"#;
    let why = failed(
        "Command 'claude -p the secret' returned non-zero under /home/eve/x",
        traceback,
    );
    on.reports.crash(
        &Crash::from(&why),
        &[("doing", "a flow at /Users/alice/secret")],
    );
    let sent = on.sent().await;
    let [report] = &sent[..] else {
        panic!("{sent:?}")
    };
    let id = report[0]["event_id"].clone();
    assert_eq!(id.as_str().unwrap().len(), 32);
    assert_eq!(report[1]["type"], "event");
    let frame = |file: &str, line: u64, function: Option<&str>| {
        let mut said = json!({"filename": file, "abs_path": file, "lineno": line});
        if let Some(function) = function {
            said["function"] = json!(function);
        }
        said
    };
    let theirs = |line| frame("<not Humanize>", line, None);
    let version = env!("CARGO_PKG_VERSION");
    assert_eq!(
        report[2],
        json!({
            "event_id": id, "timestamp": report[0]["sent_at"], "platform": "native",
            "environment": "production", "release": format!("hmz@{version}"), "level": "error",
            "sdk": {"name": "hmz-daemon", "version": version},
            "tags": {"doing": "a flow at ~/secret"},
            "exception": {"values": [{
                "type": "RuntimeError",
                "value": "A command returned non-zero under ~/x",
                "mechanism": {"type": "generic", "handled": true},
                "stacktrace": {"frames": [
                    frame("hmz/flows/worker.py", 40, Some("runs")),
                    theirs(9),
                    frame("pydantic/main.py", 7, Some("check")),
                    theirs(8), theirs(3), theirs(4),
                ]},
            }]},
        })
    );
    // The one thing said of the run, and nothing for what had nothing to say.
    assert_eq!(report.len(), 5);
    assert_eq!(report[3]["filename"], "flow.yaml");
    let about: Value = serde_yaml_ng::from_str(report[4].as_str().unwrap()).unwrap();
    let cut = format!("{}…", "x".repeat(500));
    let plain = json!({"flow": "ralph", "at": "~/work", "keys": ["…", 3], "~": [cut]});
    assert_eq!(about, plain);

    let request = on.server.heard().remove(0).to_lowercase();
    assert!(request.starts_with("post /data http/1.1\r\n"));
    assert!(request.contains("content-type: application/x-sentry-envelope\r\n"));
    let auth = format!("x-sentry-auth: sentry sentry_key={KEY}, sentry_version=7, sentry_client=");
    assert!(request.contains(&auth));
}

#[tokio::test]
async fn a_crash_is_sent_once_for_its_kind_and_place() {
    let on = On::new().await;
    let at = |line: u64| format!("  File \"/a/site-packages/hmz/x.py\", line {line}, in f\n");
    let mut other = failed("four", &at(11));
    other.fields.insert("type".into(), json!("KeyError"));
    for why in [
        failed("one", &at(11)),
        failed("two", &at(11)),
        failed("three", &at(12)),
        other,
    ] {
        on.reports.crash(&Crash::from(&why), &[]);
    }
    let sent = on.sent().await;
    let mut said: Vec<_> = sent
        .iter()
        .map(|one| one[2]["exception"]["values"][0]["value"].as_str().unwrap())
        .collect();
    said.sort_unstable();
    assert_eq!(said, ["four", "one", "three"]);
}

/// One endpoint that is not there, or refuses, holds nothing up.
#[tokio::test]
async fn a_report_that_cannot_be_sent_is_let_go() {
    let nowhere = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let url = format!("http://{}/", nowhere.local_addr().unwrap());
    let reports = Reports::new(&url, clock());
    reports.crash(&Crash::from(&failed("x", "")), &[]);
    let began = Instant::now();
    reports.flushed(Duration::from_millis(50)).await;
    assert!(began.elapsed() < Duration::from_secs(5));
    drop(nowhere);
    let reports = Reports::new(&url, clock());
    reports.crash(&Crash::from(&failed("x", "")), &[]);
    reports.flushed(Duration::from_secs(5)).await;
}

/// Lets what waits on the clock hear that it moved.
async fn settles() {
    for _ in 0..50 {
        tokio::task::yield_now().await;
    }
}

#[tokio::test]
async fn a_run_that_stands_still_is_reported_once() {
    let on = On::new().await;
    let still = on.reports.still("a flow");
    settles().await;
    on.clock.passes(HALT - Duration::from_secs(1));
    settles().await;
    still.stirred();
    on.clock.passes(HALT - Duration::from_secs(1));
    settles().await;
    assert!(on.sent().await.is_empty(), "it moved meanwhile");
    on.clock.passes(Duration::from_secs(2));
    settles().await;
    on.clock.passes(3 * HALT);
    settles().await;
    let sent = on.sent().await;
    assert_eq!(sent.len(), 1);
    assert_eq!(sent[0][2]["message"], "halt: no progress");
    assert_eq!(
        sent[0][2]["tags"],
        json!({"doing": "a flow", "still": "301"})
    );
}

#[tokio::test]
async fn a_run_that_waits_on_a_person_or_ended_is_not_reported() {
    let on = On::new().await;
    let still = on.reports.still("a flow");
    settles().await;
    let (one, other) = (still.away(), still.away());
    on.clock.passes(HALT);
    settles().await;
    drop(one);
    on.clock.passes(HALT);
    settles().await;
    drop(other);
    settles().await;
    on.clock.passes(HALT / 2);
    settles().await;
    drop(still);
    on.clock.passes(3 * HALT);
    settles().await;
    assert!(on.sent().await.is_empty());
}

/// Nothing is reported by a process that did not start to, nor does one start where the answer is
/// no or nobody was asked.
#[tokio::test]
async fn nothing_starts_without_a_yes() {
    let root = tempfile::tempdir().unwrap();
    let places = Places::under(root.path());
    std::fs::create_dir_all(&places.config).unwrap();
    for said in [
        "",
        "enable_sentry = false\n",
        "enable_sentry = \"yes\"\n",
        "enable_sentry = 1\n",
        "enable_sentry",
    ] {
        std::fs::write(places.settings_toml(), said).unwrap();
        assert!(!start(&places), "{said}");
    }
    crash(&Crash::from(&failed("x", "")), &[]);
    about("x", || panic!("asked though nothing reports"));
    let still = still("a flow");
    still.stirred();
    drop(still.away());
    flushed(Duration::ZERO).await;
    assert!(REPORTS.get().is_none());
}

/// What the Python daemon's reports said of the same texts.
#[test]
fn a_text_is_made_plain_as_python_made_it() {
    let at = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/catalogue/golden.jsonl.gz");
    let lines = std::io::BufReader::new(GzDecoder::new(std::fs::File::open(at).unwrap())).lines();
    let mut seen = 0;
    for line in lines {
        let said: Value = serde_json::from_str(&line.unwrap()).unwrap();
        if said["is_"] == "text" {
            seen += 1;
            assert_eq!(
                plainer(said["said"].as_str().unwrap()),
                said["plainer"],
                "{said}"
            );
        }
    }
    assert!(seen >= 100);
    let nested = json!([{"a": "/home/x/y"}, 1, null]);
    assert_eq!(plainly(nested), json!([{"a": "~/y"}, 1, null]));
}

/// A panic names where it was in what this was built from, and is said to be caught by nobody.
#[test]
fn a_panic_is_a_crash() {
    let heard: Arc<Mutex<Vec<Crash>>> = Arc::default();
    let hears = heard.clone();
    let told = std::panic::take_hook();
    std::panic::set_hook(Box::new(move |why| lock(&hears).push(Crash::panicked(why))));
    let _ = std::thread::spawn(|| panic!("no such file: /home/eve/x")).join();
    let task = std::hint::black_box("a task of the user's");
    let _ = std::thread::spawn(move || panic!("no such task: {task}")).join();
    std::panic::set_hook(told);
    let ours = |one: &&Crash| one.to_json()["value"] == "no such file: ~/x";
    let heard = lock(&heard);
    assert!(heard.iter().any(|one| one.to_json()["value"] == ""));
    assert!(
        !heard
            .iter()
            .any(|one| one.to_json().to_string().contains("the user's"))
    );
    let said = heard.iter().find(ours).unwrap().to_json();
    assert_eq!(said["type"], "panic");
    assert_eq!(said["mechanism"]["handled"], false);
    let file = &said["stacktrace"]["frames"][0]["filename"];
    assert_eq!(file, "packages/hmz-daemon/src/lifecycle/telemetry/tests.rs");
}

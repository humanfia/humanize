//! REQ: `protocol/daemon/effects.yaml`, `observability.endpoints`: crash and halt reports, once
//! the user says yes. Sent to a server of the test's own.

mod runs;

use std::collections::BTreeMap;
use std::io::{BufRead, Read as _};
use std::path::Path;
use std::process::Stdio;

use flate2::read::GzDecoder;
use tokio::io::AsyncWriteExt as _;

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
        // However long that takes here, it is no part of what sending a report may.
        assert!(reports.sender.ready().await.is_some());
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
RuntimeError: "#;
    let message = "Command 'claude -p the secret' returned non-zero under /home/eve/x";
    let why = failed(message, &format!("{traceback}{message}\n"));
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
    let about: Value = crate::yaml::read(report[4].as_str().unwrap()).unwrap();
    let cut = format!("{}…", "x".repeat(500));
    let plain = json!({"flow": "ralph", "at": "~/work", "keys": ["…", 3], "~": [cut]});
    assert_eq!(about, plain);

    let request = on.server.heard().remove(0).to_lowercase();
    assert!(request.starts_with("post /data http/1.1\r\n"));
    assert!(request.contains("content-type: application/x-sentry-envelope\r\n"));
    let auth = format!("x-sentry-auth: sentry sentry_key={KEY}, sentry_version=7, sentry_client=");
    assert!(request.contains(&auth));
}

/// The process of a driver runs what a release fetched, or what a checkout has: that is Humanize's own,
/// what hosts drivers and each of them alike, and a driver of the user's is not.
#[tokio::test]
async fn a_crash_of_a_driver_names_the_files_of_humanizes_own() {
    for own in [
        "/home/eve/.local/share/hmz/drivers/1.2.3",
        "/home/eve/humanize/packages/hmz-drivers",
    ] {
        let on = On::new().await;
        let traceback = format!(
            "  File \"{own}/_kit/hmz/drivers/_internal/peer.py\", line 1, in answers\n  \
             File \"{own}/claude/claude_driver/driver.py\", line 2, in opens\n  \
             File \"/home/eve/.local/share/hmz/harnessdrivers/mine/mine_driver/x.py\", line 3, in y\n"
        );
        on.reports
            .crash(&Crash::from(&failed("no", &traceback)), &[]);
        let sent = on.sent().await;
        let frames = &sent[0][2]["exception"]["values"][0]["stacktrace"]["frames"];
        let named = frames.as_array().unwrap().iter();
        let named: Vec<_> = named.map(|one| one["filename"].as_str().unwrap()).collect();
        let files = [
            "hmz/drivers/_internal/peer.py",
            "claude/claude_driver/driver.py",
        ];
        assert_eq!(named, [files[0], files[1], "<not Humanize>"], "{own}");
    }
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

/// What reports are sent with reads every certificate the system trusts, which may take seconds: it
/// is made once, before there is a report to send, and holds up nothing else of this process.
#[tokio::test]
async fn what_reports_are_sent_with_is_made_once_and_holds_nothing_up() {
    let server = Server::new("200 OK", "", "{}").await;
    let (goes, go) = std::sync::mpsc::channel();
    let go = Mutex::new(go);
    let (asked, held_up) = (Arc::new(AtomicUsize::new(0)), Arc::new(AtomicUsize::new(0)));
    let (counts, waits) = (asked.clone(), held_up.clone());
    let makes = move || {
        counts.fetch_add(1, Ordering::SeqCst);
        // Told to go on by the runtime this is on, which cannot where this holds it up.
        if lock(&go).recv_timeout(Duration::from_secs(10)).is_err() {
            waits.fetch_add(1, Ordering::SeqCst);
        }
        client()
    };
    let reports = Reports::with(&server.url, clock(), Arc::new(makes));
    let ahead = tokio::time::timeout(Duration::from_secs(5), async {
        while asked.load(Ordering::SeqCst) == 0 {
            tokio::time::sleep(Duration::from_millis(1)).await;
        }
    });
    let ahead = ahead.await;
    for why in ["one", "two", "three"] {
        reports.crash(&Crash::from(&Failure::new("InternalError", why)), &[]);
    }
    settles().await;
    for _ in 0..3 {
        goes.send(()).unwrap();
    }
    reports.flushed(Duration::from_secs(40)).await;
    assert_eq!(server.heard().len(), 3);
    assert_eq!(held_up.load(Ordering::SeqCst), 0, "it held the runtime up");
    assert_eq!(asked.load(Ordering::SeqCst), 1, "it is made for each");
    assert!(ahead.is_ok(), "it is made only as there is a report");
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
    // Only crashes are held back for being the same: another run that halts is told of as well.
    let _again = on.reports.still("a flow");
    settles().await;
    on.clock.passes(HALT + Duration::from_secs(1));
    settles().await;
    let sent = on.sent().await;
    assert_eq!(sent.len(), 2);
    assert_eq!(sent[1][2]["message"], sent[0][2]["message"]);
    assert_eq!(sent[1][2]["tags"], sent[0][2]["tags"]);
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

/// A credential that stands alone in a text, with no name before it that says it is one.
#[test]
fn a_credential_standing_alone_is_struck_out() {
    for key in [
        "ghs_abcdefghijklmnop",
        "glpat-abcdefghijklmnop",
        "hf_abcdefghijklmnopqr",
        "AIzaabcdefghijklmnopqrst",
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N",
    ] {
        let said = format!("failed with {key} here");
        assert_eq!(plainer(&said), "failed with … here", "{key}");
    }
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

/// A process that does what `does` names, and what has it panic once its input is closed.
async fn begun(root: &Path, url: &str, does: &str) -> tokio::process::Child {
    let this = module_path!().split_once("::").unwrap().1;
    let mut process = tokio::process::Command::new(std::env::current_exe().unwrap());
    process
        .args(["--exact", "--ignored", &format!("{this}::a_process")])
        .env("HOME", root)
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .kill_on_drop(true);
    for (name, at) in [
        ("XDG_CONFIG_HOME", "config"),
        ("XDG_DATA_HOME", "data"),
        ("XDG_STATE_HOME", "state"),
        ("XDG_CACHE_HOME", "cache"),
        ("XDG_RUNTIME_DIR", "run"),
    ] {
        process.env(name, root.join(at));
    }
    let mut process = process.spawn().unwrap();
    let given = json!({"root": root, "url": url, "does": does});
    let stdin = process.stdin.as_mut().unwrap();
    stdin
        .write_all(format!("{given}\n").as_bytes())
        .await
        .unwrap();
    process
}

async fn unwound(mut process: tokio::process::Child) {
    let ended = tokio::time::timeout(Duration::from_secs(20), process.wait()).await;
    let ended = ended.expect("it does not hang").unwrap();
    // The harness says 101 of a test that panicked; a signal is an abort.
    assert_eq!(ended.code(), Some(101), "it panicked, and unwound: {ended}");
}

/// What a process with these settings has sent, once it did what `does` names. Reporting is one
/// to a process, and so is what is done as one panics.
async fn process(settings: &str, does: &str) -> Vec<Vec<Value>> {
    let server = Server::new("200 OK", "", "{}").await;
    let root = tempfile::tempdir().unwrap();
    let places = Places::under(root.path());
    std::fs::create_dir_all(&places.config).unwrap();
    std::fs::write(places.settings_toml(), settings).unwrap();
    let mut process = begun(root.path(), &server.url, does).await;
    drop(process.stdin.take());
    unwound(process).await;
    let heard = server.heard();
    heard.iter().map(|one| pieces(one)).collect()
}

#[test]
#[ignore = "what `process` starts"]
fn a_process() {
    let mut given = String::new();
    std::io::stdin().read_line(&mut given).unwrap();
    let given: Value = serde_json::from_str(&given).unwrap();
    let places = Places::under(Path::new(given["root"].as_str().unwrap()));
    let runtime = tokio::runtime::Builder::new_multi_thread()
        .worker_threads(1)
        .enable_all()
        .build()
        .unwrap();
    let held = Arc::new(Mutex::new("released"));
    carried(runtime, async {
        let is_on = starts(&places, given["url"].as_str().unwrap());
        // A panic has two seconds for its report, and a busy machine may take them all to make
        // what it is sent with. That is made as reporting starts, long before most panics.
        if let Some(reports) = REPORTS.get() {
            assert!(reports.sender.ready().await.is_some());
        }
        about("fine", || Some(json!("fine")));
        match given["does"].as_str().unwrap() {
            "describes" => {
                about("broken", || panic!("no description"));
                about("late", || Some(json!("late")));
                panic!("the end");
            }
            "holds" => {
                let holds = held.clone();
                about("held", move || Some(json!(*lock(&holds))));
                let _held = lock(&held);
                panic!("the end");
            }
            "runs" => {
                // Else the runner would start reporting itself, and to Humanize's own project.
                assert!(is_on);
                let over = tokio::task::spawn_blocking(|| std::io::stdin().read(&mut [0]));
                let root = Path::new(given["root"].as_str().unwrap());
                tokio::select! {
                    held = crate::runner::holds(root, "", || {}) => held.unwrap(),
                    _ = over => panic!("the end"),
                }
            }
            "crashes" => runs::crashes().await,
            "names" => {
                assert!(is_on);
                assert_eq!(runs::names().await, ["code", "docs"]);
                panic!("the end");
            }
            _ => panic!("the end"),
        }
    });
}

/// The values of the exceptions sent, and what was attached to each.
fn said(sent: &[Vec<Value>]) -> BTreeMap<String, Vec<(String, String)>> {
    let text = |one: &Value| one.as_str().unwrap().to_owned();
    let each = sent.iter().map(|report| {
        let about = report[3..].chunks(2);
        let about = about.map(|one| (text(&one[0]["filename"]), text(&one[1]).trim().to_owned()));
        (
            text(&report[2]["exception"]["values"][0]["value"]),
            about.collect(),
        )
    });
    each.collect()
}

fn attached(names: &[(&str, &str)]) -> Vec<(String, String)> {
    let each = names.iter();
    each.map(|one| (format!("{}.yaml", one.0), one.1.to_owned()))
        .collect()
}

/// A yes in the settings starts reporting, and the panic that ends the process is sent before it
/// is gone.
#[tokio::test]
async fn the_panic_that_ends_a_process_is_sent() {
    let sent = process("enable_sentry = true\n", "ends").await;
    let fine = attached(&[("fine", "fine")]);
    assert_eq!(said(&sent), [("the end".to_owned(), fine)].into());
}

/// `settings.schema.json`, `enable_sentry`: without a yes nothing at all is sent. What
/// `settings.set` calls it is no answer.
#[tokio::test]
async fn a_process_without_a_yes_sends_nothing() {
    for settings in [
        "",
        "enable_sentry = false\n",
        "reports = true\n",
        "enable_sentry = false\nreports = true\n",
    ] {
        let sent = process(settings, "ends").await;
        assert!(sent.is_empty(), "{settings}: {sent:?}");
    }
}

/// A description that panics is left out of the report, and is a crash of its own, once.
#[tokio::test]
async fn a_description_that_panics_is_left_out() {
    let sent = process("enable_sentry = true\n", "describes").await;
    let rest = attached(&[("fine", "fine"), ("late", "late")]);
    assert_eq!(
        said(&sent),
        [
            ("no description".to_owned(), rest.clone()),
            ("the end".to_owned(), rest)
        ]
        .into()
    );
}

/// What describes a run may take a lock that whatever panicked still held.
#[tokio::test]
async fn a_description_may_wait_for_what_panicked_to_let_go() {
    let sent = process("enable_sentry = true\n", "holds").await;
    let all = attached(&[("fine", "fine"), ("held", "released")]);
    assert_eq!(said(&sent), [("the end".to_owned(), all)].into());
}

/// Where a failure with a traceback is said to have been raised, by the frames of its report.
fn raised(message: &str, traceback: &str) -> Vec<u64> {
    raised_as("builtins.RuntimeError", message, traceback)
}

fn raised_as(class: &str, message: &str, traceback: &str) -> Vec<u64> {
    let mut why = failed(message, traceback);
    why.fields.insert("type".into(), json!(class));
    places_of(&why)
}

fn places_of(why: &Failure) -> Vec<u64> {
    let crash = Crash::from(why).to_json();
    let frames = crash["stacktrace"]["frames"].as_array().unwrap();
    frames
        .iter()
        .map(|one| one["lineno"].as_u64().unwrap())
        .collect()
}

/// A traceback as Python prints it may hold others: of what came before, of the members of a
/// group, and in what the exception says.
#[test]
fn a_crash_is_where_it_was_raised_itself() {
    let group = r#"  + Exception Group Traceback (most recent call last):
  |   File "/opt/flow.py", line 8, in main
  |     try: f()
  |          ~^^
  |   File "/opt/flow.py", line 5, in group
  |     raise BaseExceptionGroup(
  |     ...<2 lines>...
  |     ) from None
  | ExceptionGroup: unhandled errors in a TaskGroup (1 sub-exception)
  +-+---------------- 1 ----------------
    | Traceback (most recent call last):
    |   File "/opt/flow.py", line 3, in fails
    |     raise ValueError("in a task")
    | ValueError: in a task
    +------------------------------------
"#;
    let grouped = "unhandled errors in a TaskGroup (1 sub-exception)";
    assert_eq!(raised_as("builtins.ExceptionGroup", grouped, group), [8, 5]);

    let inner = r#"Traceback (most recent call last):
  File "/opt/flow.py", line 13, in inner
    int("x")
ValueError: x

During handling of the above exception, another exception occurred:

Traceback (most recent call last):
  File "/opt/flow.py", line 14, in inner
    {}["k"]
KeyError: 'k'
"#;
    let outer = r#"Traceback (most recent call last):
  File "/opt/flow.py", line 21, in outer
    raise RuntimeError(
    | said)
  [Previous line repeated 3 more times]
  File "/opt/flow.py", line 16, in outer
"#;
    let message = format!("worker died:\n{inner}");
    let embedded = format!("{outer}RuntimeError: {message}\n");
    assert_eq!(raised(&message, &embedded), [21, 16]);
    // A note is said after the message.
    let cause = "\nThe above exception was the direct cause of the following exception:\n\n";
    let noted = r#"Traceback (most recent call last):
  File "/opt/flow.py", line 2, in noted
RuntimeError: died
Traceback (most recent call last):
  File "/opt/flow.py", line 1, in noted
OSError: x
a note"#;
    assert_eq!(raised("died", noted), [2]);
    let noted = format!("{outer}RuntimeError: died\nit was:\n{inner}");
    assert_eq!(raised("died", &noted), [21, 16]);

    // The wire cuts the message of an error, and says the whole of it beside.
    let long = format!("{}\n{inner}", "x".repeat(9000));
    let mut cut = failed(&long[..8192], &format!("{outer}RuntimeError: {long}\n"));
    assert_eq!(places_of(&cut), [0; 0]);
    cut.fields.insert("message".into(), json!(long));
    assert_eq!(places_of(&cut), [21, 16]);

    let after = r#"Traceback (most recent call last):
  File "/opt/flow.py", line 3, in again
RuntimeError: died
"#;
    // One raised again with what it said before, and one whose note quotes such a chain: only of
    // the first is it plain where it was raised.
    let again = format!("{outer}RuntimeError: died\n{cause}{after}");
    assert_eq!(raised("died", &again), [3]);
    let chain = format!("{outer}RuntimeError: died\na note:\n{again}");
    assert_eq!(raised("died", &chain), [0; 0]);

    assert_eq!(raised_as("builtins.KeyError", "'k'", inner), [14]);
    let after = format!("{group}{cause}{outer}RuntimeError: after\n");
    assert_eq!(raised("after", &after), [21, 16]);
    let after = format!("{inner}{cause}{group}");
    assert_eq!(raised_as("ExceptionGroup", grouped, &after), [8, 5]);
    assert_eq!(raised("", &format!("{outer}RuntimeError\n")), [21, 16]);
    assert_eq!(raised("x", "RuntimeError: x"), [0; 0]);
}

/// One crash in two of the same kind is told from the other by what it says, where neither says
/// where it was; not by its numbers, which may be all that differs time after time.
#[tokio::test]
async fn crashes_from_nowhere_are_told_apart_by_what_they_say() {
    let on = On::new().await;
    for why in ["the task died", "no answer in 5 s", "no answer in 61 s"] {
        let why = Failure::new("InternalError", why);
        on.reports.crash(&Crash::from(&why), &[]);
        on.reports.crash(&Crash::from(&why), &[]);
    }
    assert_eq!(on.sent().await.len(), 2);
}

/// Answers whatever a runner says as its daemon does, and tells of each hello.
struct Hears(tokio::sync::mpsc::UnboundedSender<String>);

impl crate::wire::peer::Serve for Hears {
    fn serve(&self, call: crate::wire::peer::Call) {
        let _ = self.0.send(call.method.clone());
        call.answer(json!({}));
    }
}

/// REQ-DAEMON-005, REQ-DAEMON-025: while the panic of a runner is being sent, it serves nobody,
/// and its record is held: no daemon takes it for dead and ends it before the report is out.
#[tokio::test]
async fn a_runner_a_panic_ends_is_held_and_unreachable_until_it_is_gone() {
    let root = tempfile::tempdir().unwrap();
    let places = Places::under(root.path());
    std::fs::create_dir_all(&places.config).unwrap();
    std::fs::write(places.settings_toml(), "enable_sentry = true\n").unwrap();
    std::fs::write(places.prices_json(), "{}").unwrap();
    let daemon = tokio::net::UnixListener::bind(places.daemon_sock()).unwrap();
    let reports = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let url = format!("http://{}/", reports.local_addr().unwrap());

    let mut runner = begun(root.path(), &url, "runs").await;
    let (stream, _) = daemon.accept().await.unwrap();
    let (tells, mut told) = tokio::sync::mpsc::unbounded_channel();
    let config = crate::wire::peer::PeerConfig::SESSION;
    let (from, to) = stream.into_split();
    let link = crate::wire::peer::Peer::new(from, to, config, Arc::new(Hears(tells)));
    while told.recv().await.unwrap() != "runners.hello" {}
    link.call("status", json!({})).await.unwrap();
    let record = places.host_record(root.path().to_str().unwrap(), "");
    assert!(crate::hosts::holding(&record).unwrap().is_none());

    drop(runner.stdin.take());
    // Heard, and left unanswered: it waits for as long as it may.
    let (sending, _) = reports.accept().await.unwrap();
    let closed = tokio::time::timeout(Duration::from_millis(500), link.closed()).await;
    assert!(closed.is_ok(), "its link is still served");
    assert!(runner.try_wait().unwrap().is_none(), "it is gone already");
    assert!(
        crate::hosts::holding(&record).unwrap().is_none(),
        "nobody holds its record"
    );
    assert_eq!(crate::hosts::recorded(&record)["state"], "running");
    drop(sending);
    unwound(runner).await;
    assert!(crate::hosts::holding(&record).unwrap().is_some());
}

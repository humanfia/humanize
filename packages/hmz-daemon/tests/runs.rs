//! Black-box tests of the epics read back, their artifacts and their bundles.

mod common;
mod written;

use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::process::Command;

use proptest::prelude::*;
use serde_json::{Value, json};

use sha2::{Digest, Sha256};

use common::double;
use common::pythons::{hosting, python, script};
use written::{Home, Member, archive, bundled, carried, lines, sent, unpacked};

const ONE: &str = "20260102T000000.000Z-aaaaaa";
const TWO: &str = "20260103T000000.000Z-bbbbbb";
const THREE: &str = "20260104T000000.000Z-cccccc";
const FOUR: &str = "20260105T000000.000Z-dddddd";
const FIVE: &str = "20260106T000000.000Z-eeeeee";
/// Shaped as no known credential is, so that only an account's values say it is one.
const SECRET: &str = "correct horse battery";

/// The epics of a workspace, newest first, filtered, counted and paged.
#[test]
fn epics_are_listed_filtered_and_paged() {
    let home = Home::new();
    home.epic(ONE);
    let two = home.begun(TWO, json!({"flow": "tidy", "task": "Sweep the FLOOR"}));
    two.says(
        json!({"event": "ended", "at": "2026-01-03T00:00:09.000Z", "how": "failed",
                    "error": "FlowError"}),
    );
    home.epic_of(THREE, json!({"workspace": "/elsewhere/kept"}));
    // Ai-chan's: one marked so, and one a conversation of hers kept says is its own.
    home.epic_of(FOUR, json!({"ai": true}));
    home.epic(FIVE);
    let hers = home.env.data.join("hmz/ai/here");
    fs::create_dir_all(&hers).unwrap();
    let kept = json!([{"id": "1", "record": FIVE}]).to_string();
    fs::write(hers.join("conversations.yaml"), kept).unwrap();
    let home = home.started();
    let mut client = home.client();

    let said = client.does("runs.list", json!({"workspace": home.workspace()}));
    assert_eq!(names(&said), [TWO, ONE]);
    assert_eq!(said["total"], 2);
    assert_eq!(said["counts"], json!({"failed": 1, "done": 1}));
    assert_eq!(said["flows"], json!(["ralph", "tidy"]));
    assert_eq!(said["unreadable"], json!([]));
    let row = &said["runs"][1];
    assert_eq!(row["task"], "fix it");
    assert_eq!(row["how"], "done");
    assert_eq!(
        row["agents"],
        json!([
            {"name": "NeiKos496", "role": "builder", "runs": "logger@work/one/model:high"}
        ])
    );
    assert_eq!(row["spent"]["money"], "$0.25");
    assert_eq!(row["spent"]["tokens"], "1.2k");
    assert_eq!(row["spent"]["worked"], "1m01s");
    assert_eq!(said["runs"][0]["error"], "FlowError");
    assert_eq!(said["runs"][0]["spent"], Value::Null);

    assert_eq!(
        names(&client.does("runs.list", json!({}))),
        [THREE, TWO, ONE]
    );
    for (filter, found) in [
        (json!({"status": "failed"}), vec![TWO]),
        (json!({"flow": "ralph"}), vec![THREE, ONE]),
        (json!({"q": "floor"}), vec![TWO]),
        (json!({"q": "RALPH"}), vec![THREE, ONE]),
        (json!({"q": "AAAAAA"}), vec![ONE]),
        (json!({"offset": 1, "limit": 1}), vec![TWO]),
        (json!({"offset": 9}), vec![]),
        // A workspace that is not there any more is one its epics were run in.
        (json!({"workspace": "/elsewhere/kept"}), vec![THREE]),
    ] {
        assert_eq!(
            names(&client.does("runs.list", filter.clone())),
            found,
            "{filter}"
        );
    }
    let refused = client.call("runs.list", json!({"limit": 201}));
    assert_eq!(refused["error"]["code"], -32602);
}

fn names(said: &Value) -> Vec<&str> {
    let runs = said["runs"].as_array().unwrap().iter();
    runs.map(|one| one["name"].as_str().unwrap()).collect()
}

/// EpicRow.how: an epic goes for as long as its lock is held, though its end is written already.
#[test]
fn an_epic_whose_end_is_written_goes_until_its_lock_is_let_go() {
    let home = Home::new();
    let epic = home.epic(ONE);
    home.epic(TWO);
    let held = fs::File::create(epic.at.join(".held")).unwrap();
    held.lock().unwrap();
    let home = home.started();
    let mut client = home.client();
    let mut goes = |how: &str, liveness: &str, counts: Value| {
        let said = client.does("runs.list", json!({}));
        assert_eq!(names(&said), [TWO, ONE]);
        assert_eq!(said["runs"][1]["how"], how, "{said}");
        assert_eq!(said["counts"], counts);
        let said = client.does("runs.list", json!({"status": "running"}));
        assert_eq!(said["total"], u64::from(how == "running"), "{said}");
        let said = client.does("runs.get", json!({"name": ONE}));
        assert_eq!(said["how"], how, "{said}");
        assert_eq!(said["liveness"], liveness, "{said}");
    };

    // Asked twice, as whoever has the list open does: what was read before says nothing of now.
    for _ in 0..2 {
        goes("running", "running", json!({"running": 1, "done": 1}));
    }
    held.unlock().unwrap();
    goes("done", "stopped", json!({"done": 2}));
    held.lock().unwrap();
    goes("running", "running", json!({"running": 1, "done": 1}));
}

/// The record of an epic that ended is read once, however often the epics are listed after.
#[cfg(target_os = "linux")]
#[test]
fn the_record_of_an_epic_that_ended_is_not_read_again() {
    const LONG: usize = 1 << 20;
    let home = Home::new();
    let long = home.epic_of(ONE, json!({"task": "x".repeat(LONG)}));
    long.holds(".held", "");
    let home = home.started();
    let mut client = home.client();
    let pid = home.daemon.as_ref().unwrap().0.id();
    // Every byte it was given by a read, off a file or a socket.
    let read = || -> usize {
        let said = fs::read_to_string(format!("/proc/{pid}/io")).unwrap();
        let all = said.lines().find_map(|line| line.strip_prefix("rchar: "));
        all.unwrap().parse().unwrap()
    };

    let before = read();
    let first = client.does("runs.list", json!({}));
    assert!(read() - before > LONG, "it is read, and that is counted");
    let before = read();
    let said = client.does("runs.list", json!({}));
    let again = read() - before;
    assert!(again < LONG / 2, "{again} bytes read");
    assert_eq!(said, first);
}

/// A record that cannot be read is said to be there, and never read as none.
#[test]
fn an_epic_that_cannot_be_read_is_said() {
    let home = Home::new();
    home.epic(ONE);
    let two = home.epic(TWO);
    let mut said = fs::read(two.at.join("epic.jsonl")).unwrap();
    said.extend(b"{\"event\": \"half\n");
    two.holds("epic.jsonl", said);
    let home = home.started();
    let mut client = home.client();

    let listed = client.does("runs.list", json!({"workspace": home.workspace()}));
    assert_eq!(names(&listed), [ONE]);
    assert_eq!(listed["unreadable"], json!([TWO]));
    for method in ["runs.get", "runs.artifacts", "runs.bundle"] {
        let refused = client.call(method, json!({"name": TWO}));
        assert_eq!(refused["error"]["code"], 503, "{method}");
        assert_eq!(refused["error"]["data"], json!({"unreadable": true}));
        let refused = client.call(method, json!({"name": THREE}));
        assert_eq!(refused["error"]["code"], 404, "{method}");
        assert_eq!(
            refused["error"]["message"],
            format!("There is no epic {THREE}.")
        );
    }
}

/// Epics that cannot be listed are said to be so, and never read as none.
#[test]
fn epics_that_cannot_be_listed_are_said() {
    let home = Home::new();
    home.epic(ONE);
    let linked = home.epic(TWO);
    std::os::unix::fs::symlink("epic.jsonl", linked.at.join("epic.inner_ab12cd34.jsonl")).unwrap();
    let home = home.started();
    let mut client = home.client();

    let said = client.does("runs.get", json!({"name": TWO}));
    let why = "epic.inner_ab12cd34.jsonl is no file of a record";
    assert_eq!(said["unread"], why, "{said}");
    // Nor is its own record read through a link as if it were one.
    let whole = home.env.tmp.path().join("whole.jsonl");
    fs::rename(linked.at.join("epic.jsonl"), &whole).unwrap();
    std::os::unix::fs::symlink(&whole, linked.at.join("epic.jsonl")).unwrap();
    let said = client.does("runs.get", json!({"name": TWO}));
    assert_eq!(said["unread"], "epic.jsonl is no file of a record");
    let kept = home.kept(&home.workspace());
    let may = |mode| fs::set_permissions(&kept, fs::Permissions::from_mode(mode)).unwrap();
    may(0o300);
    if fs::read_dir(&kept).is_ok() {
        eprintln!("not asked: whoever runs this may read anywhere");
        return;
    }
    let refused = client.call("runs.list", json!({"workspace": home.workspace()}));
    may(0o755);
    assert_eq!(refused["error"]["code"], 503, "{refused}");
    assert_eq!(refused["error"]["data"], json!({"unreadable": true}));
}

/// One epic whole: what it was given, opened, called and kept.
#[test]
fn an_epic_is_shown_whole() {
    let home = Home::new();
    let epic = home.begun(ONE, json!({"resumable": true, "params": {"n": 1}}));
    epic.session("s-1", "{}\n");
    for at in ["ssh@box", "ssh:box", "local"] {
        epic.says(json!({
            "event": "opened", "at": "2026-01-02T00:00:01.000Z", "agent": "NeiKos496",
            "backend": "logger", "session": at, "name": "NeiKos496-logger@local-s",
            "where": "sessions/logger", "harness": at,
        }));
    }
    epic.says(
        json!({"event": "called", "at": "2026-01-02T00:00:02.000Z", "flow": "inner",
                     "task": "do", "epic": "epic.inner_ab12cd34.jsonl"}),
    );
    epic.says_in(
        "epic.inner_ab12cd34.jsonl",
        json!({
        "event": "began", "at": "2026-01-02T00:00:02.000Z", "flow": "inner", "task": "do",
        "workspace": home.workspace(), "resumable": false, "under": "epic.jsonl"}),
    );
    epic.says_in(
        "epic.inner_ab12cd34.jsonl",
        json!({
        "event": "ended", "at": "2026-01-02T00:00:03.000Z", "how": "done"}),
    );
    epic.says(
        json!({"event": "returned", "at": "2026-01-02T00:00:03.000Z", "flow": "inner",
                     "epic": "epic.inner_ab12cd34.jsonl", "how": "done"}),
    );
    epic.says(json!({"event": "ended", "at": "2026-01-02T00:00:09.000Z", "how": "stopped"}));
    let journal = [
        json!({"t": "journal", "v": 1}),
        json!({"t": "call", "id": 1, "parent": 0, "digest": "d", "seq": 0, "ref": "ralph"}),
        json!({"t": "set", "id": 1, "key": "seen", "value": 4}),
    ];
    epic.holds(
        "resume.jsonl",
        journal.map(|one| format!("{one}\n")).concat(),
    );
    let home = home.started();
    let mut client = home.client();

    let said = client.does("runs.get", json!({"name": ONE}));
    assert_eq!(said["task"], "fix it\nand well");
    assert_eq!(said["how"], "stopped");
    assert_eq!(said["params"], json!({"n": 1}));
    assert_eq!(said["envs"], json!(["box=local/x"]));
    assert_eq!(said["agents"][0]["provider"], "work");
    assert_eq!(said["sessions"][0]["ident"], "s-1");
    assert_eq!(said["sessions"][0]["where"], "sessions/logger");
    for (at, spelled) in ["ssh@box", "ssh:box", "local"].iter().enumerate() {
        assert_eq!(said["sessions"][at + 1]["harness"], *spelled, "{said}");
    }
    let call = &said["calls"][0];
    assert_eq!(
        (&call["flow"], &call["how"]),
        (&json!("inner"), &json!("done"))
    );
    assert_eq!(said["line"], json!([ONE]));
    assert_eq!(said["barred"], "");
    assert_eq!(said["picks_up"], true);
    assert_eq!(said["state"], json!({"seen": 4}));
    assert_eq!(said["spent_before"], json!(0.0));
    assert_eq!(said["liveness"], "stopped");
    assert_eq!(said["at"], json!(epic.at.canonicalize().unwrap()));

    // Whether it goes, what stands in its way and its line are of one moment, with the epics
    // beside it held still: read once whoever holds them has let go.
    let beside = epic.at.parent().unwrap();
    let still = hmz_daemon::epic::picking(beside).unwrap();
    std::thread::scope(|scope| {
        let reads = scope.spawn(|| client.does("runs.get", json!({"name": ONE})));
        std::thread::sleep(std::time::Duration::from_millis(200));
        assert!(!reads.is_finished());
        drop(still);
        assert_eq!(reads.join().unwrap()["picks_up"], true);
    });

    // One whose lock cannot be had is read all the same, and is not to be picked up.
    let lock = beside.join(".picking");
    fs::remove_file(&lock).unwrap();
    fs::create_dir(&lock).unwrap();
    let said = home.client().does("runs.get", json!({"name": ONE}));
    let why = said["barred"].as_str().unwrap();
    let says = format!("{ONE} cannot be resumed: ");
    assert!(why.starts_with(&says) && why.ends_with(" cannot be opened (Is a directory)"));
    assert_eq!(said["picks_up"], false);
}

/// REQ-DAEMON-036: what an epic registered is listed with what became of its bytes, and those
/// that are as registered are read.
#[test]
fn artifacts_are_checked_before_they_are_carried() {
    let home = Home::new();
    let epic = home.epic(ONE);
    let kept = epic.artifact("out/report.html", b"<p>done</p>");
    epic.artifact("again.txt", b"<p>done</p>");
    let gone = epic.artifact("gone.png", b"png");
    fs::remove_file(epic.at.join("artifacts").join(&gone)).unwrap();
    let hurt = epic.artifact("hurt.bin", b"abcd");
    epic.holds(&format!("artifacts/{hurt}"), b"abce");
    let home = home.started();
    let mut client = home.client();

    let said = client.does("runs.artifacts", json!({"name": ONE}));
    let said = said["artifacts"].as_array().unwrap();
    let stood: Vec<_> = said
        .iter()
        .map(|one| {
            (
                one["name"].as_str().unwrap(),
                one["status"].as_str().unwrap(),
            )
        })
        .collect();
    assert_eq!(
        stood,
        [
            ("out/report.html", "present"),
            ("again.txt", "present"),
            ("gone.png", "missing"),
            ("hurt.bin", "damaged"),
        ]
    );
    let said = client.does("runs.artifact", json!({"name": ONE, "digest": kept}));
    assert_eq!(said["names"], json!(["out/report.html", "again.txt"]));
    let handle = said["handle"].as_str().unwrap();
    assert_eq!(carried(&mut client, handle, 4), b"<p>done</p>");
    for (digest, code) in [
        ("../epic.jsonl", 400),
        (&"0".repeat(64), 404),
        (&gone, 404),
        (&hurt, 409),
    ] {
        let asked = json!({"name": ONE, "digest": digest});
        assert_eq!(
            client.call("runs.artifact", asked)["error"]["code"],
            code,
            "{digest}"
        );
    }
}

/// REQ-DAEMON-036: a bundle holds no credential, and the artifacts only where asked for.
#[test]
fn a_bundle_holds_no_credential() {
    let home = Home::new();
    home.account("logger", "work", json!({"LOGGER_API_KEY": SECRET}));
    let epic = home.epic(ONE);
    epic.session("s-1", &format!("{{\"said\": \"it is {SECRET}\"}}\n"));
    let digest = epic.artifact("out.txt", SECRET.as_bytes());
    // A link an agent leaves among its logs hands on nothing of what it leads to.
    let outside = home.env.tmp.path().join("outside");
    fs::create_dir(&outside).unwrap();
    fs::write(outside.join("s-1.jsonl"), "not the epic's\n").unwrap();
    let logs = epic.at.join("sessions/logger/projects");
    std::os::unix::fs::symlink(&outside, logs.join("q")).unwrap();
    fs::create_dir(logs.join("r")).unwrap();
    std::os::unix::fs::symlink(outside.join("s-1.jsonl"), logs.join("r/s-1.jsonl")).unwrap();
    let home = home.started();
    let mut client = home.client();

    let (manifest, bytes) = bundled(&mut client, ONE, false);
    assert!(!manifest.to_string().contains(SECRET));
    let held = unpacked(&bytes);
    let named: Vec<_> = held.iter().map(|(name, _)| name.as_str()).collect();
    let log = format!("{ONE}/sessions/NeiKos496-logger@work-s-1/projects/p/s-1.jsonl");
    assert!(named.contains(&log.as_str()), "{named:?}");
    assert_eq!(named.last(), Some(&&*format!("{ONE}/manifest.json")));
    for (name, one) in &held {
        let said = String::from_utf8_lossy(one);
        assert!(!said.contains(SECRET), "{name}: {said}");
        assert!(!said.contains("not the epic's"), "{name}: {said}");
        assert!(!name.contains("/artifacts/"), "{name}");
    }
    let (_, said) = held.iter().find(|(name, _)| *name == log).unwrap();
    assert_eq!(said, b"{\"said\": \"it is [redacted]\"}\n");

    let (manifest, bytes) = bundled(&mut client, ONE, true);
    assert_eq!(manifest["artifacts"]["carried"][0]["digest"], json!(digest));
    let blob = format!("{ONE}/artifacts/{digest}");
    let held = unpacked(&bytes);
    let (_, said) = held.iter().find(|(name, _)| *name == blob).unwrap();
    assert_eq!(said, SECRET.as_bytes());
}

/// REQ-DAEMON-036: what a run is read by stays as it is, though an account holds the same words.
#[test]
fn a_bundle_says_what_ran_whatever_an_account_holds() {
    let home = Home::new();
    let names = [
        "tidy-and-sweep",
        "harness-of-mine",
        "one/model-of-many",
        "highest-there-is",
        "work-of-mine",
    ];
    let [flow, harness, model, effort, account] = names;
    let held = json!({
        "A": flow, "B": harness, "C": model, "D": effort, "E": account, "F": SECRET,
    });
    home.account("logger", account, held);
    let agent = json!({
        "agent": "builder", "name": "NeiKos496", "backend": "logger",
        "model": model, "effort": effort, "provider": account,
    });
    // A harness of a name long enough to be struck, were it no name of what ran.
    let other = json!({
        "agent": "checker", "name": "Laurel07", "backend": harness,
        "model": model, "effort": effort, "provider": account,
    });
    home.epic_of(
        ONE,
        json!({"flow": flow, "task": SECRET, "agents": [agent, other]}),
    );
    let home = home.started();

    let (_, bytes) = bundled(&mut home.client(), ONE, false);
    let held = unpacked(&bytes);
    let (_, said) = held
        .iter()
        .find(|(name, _)| name.ends_with("/epic.jsonl"))
        .unwrap();
    let began: Value =
        serde_json::from_slice(said.split(|one| *one == b'\n').next().unwrap()).unwrap();
    assert_eq!(began["flow"], flow);
    assert_eq!(began["agents"], json!([agent, other]));
    assert_eq!(began["task"], "[redacted]");
}

/// REQ-DAEMON-036: where a harness logs is what its driver says as it is now, however it came to
/// be another.
#[test]
fn a_driver_that_changed_is_asked_again() {
    let home = Home::new();
    let epic = home.epic(ONE);
    epic.session("s-1", "{}\n");
    let home = home.started();
    let mut client = home.client();
    let logs = |client: &mut common::RpcClient| {
        let (manifest, _) = bundled(client, ONE, false);
        manifest["sessions"][0]["logs"].as_array().unwrap().len()
    };
    assert_eq!(logs(&mut client), 1);

    let source = home.env.tmp.path().join("logger");
    fs::create_dir(&source).unwrap();
    let kept = home.env.data.join("hmz/harnessdrivers/logger");
    let program = "logging_driver.py";
    let elsewhere = |from: &std::path::Path, to: &std::path::Path| {
        let said = fs::read_to_string(from.join(program)).unwrap();
        assert!(said.contains("\"projects/"));
        fs::write(
            to.join(program),
            said.replace("\"projects/", "\"elsewhere/"),
        )
        .unwrap();
    };
    fs::copy(kept.join("hmz.toml"), source.join("hmz.toml")).unwrap();
    elsewhere(&kept, &source);
    client.does("harnessdrivers.install", json!({"source": source}));
    assert_eq!(
        logs(&mut client),
        0,
        "the driver that was replaced was gone by"
    );

    // One edited where it is, by hand.
    let said = fs::read_to_string(kept.join(program)).unwrap();
    fs::write(
        kept.join(program),
        said.replace("\"elsewhere/", "\"projects/"),
    )
    .unwrap();
    assert_eq!(
        logs(&mut client),
        1,
        "the driver that was edited was gone by"
    );
}

/// REQ-DAEMON-036: a harness whose package was edited into what cannot be used, or into one that
/// waits for its dependencies, still logs where it did.
#[test]
fn a_driver_edited_into_what_cannot_be_used_logs_where_it_did() {
    let mut home = Home::new();
    home.epic(ONE).session("s-1", "{}\n");
    let bin = home.env.tmp.path().join("venv/bin");
    python(&bin);
    let command = hosting(&home.env, &bin.join("python3"));
    home.daemon = Some(home.env.spawns(command));
    let mut client = home.client();
    let logs = |client: &mut common::RpcClient| {
        let (manifest, _) = bundled(client, ONE, false);
        manifest["sessions"][0]["logs"].as_array().unwrap().len()
    };
    assert_eq!(logs(&mut client), 1);

    let manifest = home.env.data.join("hmz/harnessdrivers/logger/hmz.toml");
    let was = fs::read_to_string(&manifest).unwrap();
    let alone = |rest: &str| {
        format!(
            "format = \"0\"\ntype = \"harness-driver\"\nid = \"logger\"\nname = \"Logger\"\n{rest}"
        )
    };
    let object = "driver.object = \"no_such:Driver\"\n";
    for (now, why) in [
        (
            was.replace("\"python3\"", "\"/nowhere/python3\""),
            "cannot be started",
        ),
        (alone(object), "The driver process of logger"),
        (
            alone(&format!("dependencies = [\"toy\"]\n{object}")),
            "logger depends on toy, which are not installed",
        ),
    ] {
        fs::write(&manifest, now).unwrap();
        assert_eq!(logs(&mut client), 1, "{why}");
        let said = client.does("harnessdrivers.get", json!({"id": "logger"}));
        assert!(said["error"].as_str().unwrap().contains(why), "{said}");
        assert_eq!(logs(&mut client), 1, "{why}");
    }
}

/// REQ-DAEMON-036: a harness whose nearest package was edited into what cannot be used is driven by
/// the one behind it from then on: the sessions of both are in a bundle, and stay there once the
/// first is mended.
#[test]
fn a_bundle_holds_the_sessions_of_each_driver_a_harness_had() {
    let home = Home::new();
    let epic = home.epic(ONE);
    epic.session("s-1", "{}\n");
    epic.session("s-2", "{}\n");
    let logs = epic.at.join("sessions/logger");
    fs::create_dir_all(logs.join("elsewhere/p")).unwrap();
    fs::rename(
        logs.join("projects/p/s-2.jsonl"),
        logs.join("elsewhere/p/s-2.jsonl"),
    )
    .unwrap();
    let mine = home.env.data.join("hmz/harnessdrivers/logger");
    let verse = home.env.data.join("hmz/flowverses/theirs");
    let theirs = verse.join("harnessdrivers/logger");
    fs::create_dir_all(&theirs).unwrap();
    let text = "format = \"0\"\ntype = \"flowverse\"\nname = \"Theirs\"\nflows = \".\"\n";
    fs::write(verse.join("hmz.toml"), text).unwrap();
    let program = "logging_driver.py";
    let said = fs::read_to_string(mine.join(program)).unwrap();
    let said = said.replace("\"projects/", "\"elsewhere/");
    fs::write(theirs.join(program), said).unwrap();
    let manifest = fs::read_to_string(mine.join("hmz.toml")).unwrap();
    fs::write(theirs.join("hmz.toml"), &manifest).unwrap();
    let home = home.started();
    let mut client = home.client();
    let mut logs = || {
        let (manifest, _) = bundled(&mut client, ONE, false);
        let all = manifest["sessions"].as_array().unwrap().iter();
        let count = |one: &Value| one["logs"].as_array().unwrap().len();
        all.map(count).collect::<Vec<_>>()
    };
    assert_eq!(logs(), [1, 0]);
    let broken = manifest.replace("\"python3\"", "\"/nowhere/python3\"");
    fs::write(mine.join("hmz.toml"), broken).unwrap();
    assert_eq!(logs(), [1, 1], "the one behind is driven");
    fs::write(mine.join("hmz.toml"), &manifest).unwrap();
    assert_eq!(logs(), [1, 1], "the nearest is driven again");
}

/// REQ-DAEMON-036: what a bundle holds of the files registered: the bytes of each once, those of a
/// called flow too, and why any is left out, which is said of them where it is brought in.
#[test]
fn files_left_out_of_a_bundle_are_said_to_be() {
    const INNER: &str = "epic.inner_ab12cd34.jsonl";
    let home = Home::new();
    // A harness that keeps no log of a session.
    let quiet = home.env.data.join("hmz/harnessdrivers/quiet");
    fs::create_dir_all(&quiet).unwrap();
    for (file, from, to) in [
        ("hmz.toml", "\"logger\"", "\"quiet\""),
        ("hmz.toml", "\"lgr\"", ""),
        ("logging_driver.py", "\"logger\"", "\"quiet\""),
        ("logging_driver.py", ", \"lgr\"", ""),
        (
            "logging_driver.py",
            "[\"projects/*/{ident}.jsonl\", \"projects/*/{ident}/inner/**/*.jsonl\"]",
            "[]",
        ),
    ] {
        let made = quiet.join(file);
        let at = Some(&made).filter(|one| one.exists());
        let at = at.cloned().unwrap_or(double("logging").join(file));
        let said = fs::read_to_string(at).unwrap();
        assert!(said.contains(from), "{file}: {said}");
        fs::write(made, said.replace(from, to)).unwrap();
    }
    // Its program, which is on nobody's PATH.
    let program = home.env.tmp.path().join(".local/bin/quiet");
    script(&program, "echo\necho \" quiet 1.2.3\"\necho more");
    // An account that says a part of what its model is called, which is no secret.
    home.account("logger", "work", json!({"LOGGER_MODEL": "frontier-large"}));
    let agent = json!({
        "agent": "builder", "name": "NeiKos496", "backend": "logger",
        "model": "vendor/frontier-large", "effort": "high", "provider": "work",
    });
    let epic = home.begun(ONE, json!({"agents": [agent]}));
    let kept = epic.artifact("out/report.html", b"<p>done</p>");
    epic.artifact("again.txt", b"<p>done</p>");
    let gone = epic.artifact("gone.png", b"png");
    fs::remove_file(epic.at.join("artifacts").join(&gone)).unwrap();
    let hurt = epic.artifact("hurt.bin", b"abcd");
    epic.holds(&format!("artifacts/{hurt}"), b"abce");
    let at = "2026-01-02T00:00:02.000Z";
    epic.says(json!({
        "event": "called", "at": at, "flow": "inner", "task": "do", "epic": INNER,
    }));
    epic.says_in(
        INNER,
        json!({
            "event": "began", "at": at, "flow": "inner", "task": "do",
            "workspace": home.workspace(), "resumable": false, "under": "epic.jsonl",
        }),
    );
    let inner = hex::encode(Sha256::digest(b"inner"));
    epic.holds(&format!("artifacts/{inner}"), b"inner");
    let said = json!({
        "event": "artifact", "at": at, "name": "inner.txt", "size": 5, "digest": inner,
    });
    epic.says_in(INNER, said);
    epic.says_in(INNER, json!({"event": "ended", "at": at, "how": "failed"}));
    epic.says(json!({"event": "returned", "at": at, "flow": "inner", "epic": INNER}));
    for backend in ["nobody", "quiet"] {
        epic.says(json!({
            "event": "opened", "at": at, "agent": "NeiKos496", "backend": backend,
            "session": "s-2", "name": format!("NeiKos496-{backend}@local-s-2"),
            "where": format!("sessions/{backend}"),
        }));
    }
    epic.says(json!({"event": "ended", "at": at, "how": "done"}));
    let home = home.started();
    let mut client = home.client();

    let (manifest, whole) = bundled(&mut client, ONE, true);
    let said = &manifest["artifacts"];
    let carried = json!([
        {"digest": kept, "size": 11, "names": ["out/report.html", "again.txt"]},
        {"digest": inner, "size": 5, "names": ["inner.txt"]},
    ]);
    assert_eq!(said["carried"], carried);
    let omitted = json!([
        {"digest": gone, "reason": "missing", "names": ["gone.png"]},
        {"digest": hurt, "reason": "damaged", "names": ["hurt.bin"]},
    ]);
    assert_eq!(said["omitted"], omitted);
    let held = unpacked(&whole);
    let inside = format!("{ONE}/{INNER}");
    let (_, called) = held.iter().find(|(name, _)| *name == inside).unwrap();
    assert_eq!(*called, fs::read(epic.at.join(INNER)).unwrap());
    let held = held.into_iter();
    let held = held.filter(|(name, _)| name.contains("/artifacts/"));
    let held: Vec<(String, Vec<u8>)> = held.collect();
    let member = |digest: &str| format!("{ONE}/artifacts/{digest}");
    let carried = [
        (member(&kept), b"<p>done</p>".to_vec()),
        (member(&inner), b"inner".to_vec()),
    ];
    assert_eq!(held, carried);
    let called = json!([{
        "flow": "inner", "task": "do", "record": INNER, "under": "epic.jsonl", "began": at,
        "ended": at, "how": "failed",
    }]);
    assert_eq!(manifest["called"], called);
    assert_eq!(manifest["agents"][0]["model"], "vendor/frontier-large");
    let sha256 = hex::encode(Sha256::digest(fs::read(&program).unwrap()));
    let quiet = json!({
        "command": "quiet", "executable": program.canonicalize().unwrap(),
        "version": "quiet 1.2.3", "sha256": sha256, "logs": false,
    });
    assert_eq!(manifest["backends"]["quiet"], quiet);
    let none = json!({"command": "nobody", "executable": "", "version": "", "sha256": ""});
    assert_eq!(manifest["backends"]["nobody"], none);
    for (session, said) in [
        "knows no backend called 'nobody'",
        "quiet keeps its sessions to itself",
    ]
    .iter()
    .enumerate()
    {
        let because = manifest["sessions"][session]["because"].as_str().unwrap();
        assert!(because.contains(said), "{because}");
    }

    let (_, bare) = bundled(&mut client, ONE, false);
    for (bytes, stood) in [
        (
            whole,
            ["present", "present", "missing", "damaged", "present"],
        ),
        (bare, ["excluded"; 5]),
    ] {
        let other = Home::new().started();
        let mut client = other.client();
        let handle = sent(&mut client, "e.hmzepic", &bytes);
        client.does("runs.import", json!({"handle": handle}));
        let said = client.does("runs.artifacts", json!({"name": ONE}));
        let said = said["artifacts"].as_array().unwrap().iter();
        let said: Vec<&str> = said
            .map(|one| match one["status"].as_str().unwrap() {
                "omitted" => one["reason"].as_str().unwrap(),
                "present" => "present",
                other => panic!("{other} of {one}"),
            })
            .collect();
        assert_eq!(said, stood);
    }
}

/// REQ-DAEMON-036: a bundle that finds no room for what it writes fails, and leaves nothing of it
/// and the last one as it was.
#[test]
fn a_bundle_that_finds_no_room_leaves_the_last_one() {
    const ROOM: u64 = 2 << 20;
    let home = Home::new();
    let epic = home.epic(ONE);
    let log = |long: u64| "a line of what was said\n".repeat(long as usize / 24);
    // Too long to be held in memory, and short enough for the room there is.
    epic.session("s-1", &log(ROOM * 3 / 4));
    let mut daemon = home.env.cmd();
    // None of it goes where anybody's temporary files do.
    daemon.env("TMPDIR", home.env.tmp.path().join("nowhere"));
    // SAFETY: two async-signal-safe calls between the fork and the exec.
    unsafe {
        std::os::unix::process::CommandExt::pre_exec(&mut daemon, || {
            let room = libc::rlimit {
                rlim_cur: ROOM,
                rlim_max: ROOM,
            };
            // A write past it fails, as one to a full disk does, in place of ending who writes.
            libc::signal(libc::SIGXFSZ, libc::SIG_IGN);
            libc::setrlimit(libc::RLIMIT_FSIZE, &raw const room);
            Ok(())
        });
    }
    let _daemon = home.env.spawns(daemon);
    let mut client = home.client();
    let asked = json!({"name": ONE});
    let last = client.does("runs.bundle", asked.clone());
    let beside = || -> Vec<_> {
        let held = walkdir::WalkDir::new(home.env.tmp.path()).into_iter();
        let held = held.flatten().filter(|one| {
            let name = one.file_name().to_string_lossy();
            name.contains(".hmzepic") || name.ends_with(".spool")
        });
        held.map(|one| one.path().to_owned()).collect()
    };
    let before = beside();
    assert_eq!(before.len(), 1, "{before:?}");

    epic.holds("sessions/logger/projects/p/s-1.jsonl", log(ROOM * 2));
    let refused = client.call("runs.bundle", asked);
    let why = refused["error"]["message"].as_str().unwrap();
    assert!(why.ends_with(": [Errno 27] File too large"), "{refused}");
    assert_eq!(beside(), before);
    let bytes = carried(&mut client, last["handle"].as_str().unwrap(), 1 << 20);
    let held = unpacked(&bytes);
    let (_, said) = held
        .iter()
        .find(|(name, _)| name.ends_with("s-1.jsonl"))
        .unwrap();
    assert!(*said == log(ROOM * 3 / 4).into_bytes());
}

fn git(at: &str, asked: &[&str]) -> String {
    let mut git = Command::new("git");
    git.args(["-c", "user.name=a", "-c", "user.email=a@b", "-C", at]);
    let said = git.args(asked).output().unwrap();
    assert!(said.status.success(), "{said:?}");
    String::from_utf8(said.stdout).unwrap().trim().to_owned()
}

/// REQ-DAEMON-036: an epic brought in and gone on with here goes out again with the logs it came
/// with and those made here, and says the commit it was on there.
#[test]
fn an_epic_brought_in_goes_out_again_with_all_it_has() {
    let home = Home::new();
    let there = home.workspace();
    git(&there, &["init", "--quiet"]);
    git(&there, &["commit", "--quiet", "--allow-empty", "-m", "one"]);
    let head = git(&there, &["rev-parse", "HEAD"]);
    home.epic(ONE).session("s-1", "there\n");
    let home = home.started();
    let (manifest, bytes) = bundled(&mut home.client(), ONE, false);
    assert_eq!(manifest["workspace"]["head"], json!(head));

    git(&there, &["commit", "--quiet", "--allow-empty", "-m", "two"]);
    let other = Home::new().started();
    let mut client = other.client();
    let handle = sent(&mut client, "e.hmzepic", &bytes);
    client.does("runs.import", json!({"handle": handle}));
    let here = written::Written {
        at: other.kept(&there).join(ONE),
    };
    here.session("s-2", "here\n");
    // One that a harness kept in its own home, and not in the epic.
    let own = other.env.tmp.path().join("own");
    fs::create_dir_all(own.join("projects/p")).unwrap();
    fs::write(own.join("projects/p/s-3.jsonl"), "its own\n").unwrap();
    here.says(json!({
        "event": "opened", "at": "2026-01-02T00:00:03.000Z", "agent": "NeiKos496",
        "backend": "logger", "provider": "work", "session": "s-3",
        "name": "NeiKos496-logger@work-s-3", "where": own,
    }));
    let (manifest, bytes) = bundled(&mut client, ONE, false);
    assert_eq!(manifest["workspace"]["head"], json!(head));
    let held = unpacked(&bytes);
    for (ident, log) in [("s-1", "there\n"), ("s-2", "here\n"), ("s-3", "its own\n")] {
        let name = format!("{ONE}/sessions/NeiKos496-logger@work-{ident}/projects/p/{ident}.jsonl");
        let (_, said) = held.iter().find(|one| one.0 == name).expect(ident);
        assert_eq!(said, log.as_bytes(), "{ident}");
    }
}

/// REQ-DAEMON-036: a bundle imported elsewhere is the epic it was, and is refused where it is.
#[test]
fn a_bundle_is_imported_once() {
    let home = Home::new();
    let epic = home.epic(ONE);
    epic.session("s-1", "{}\n");
    let digest = epic.artifact("out.txt", b"made");
    let there = home.workspace();
    let home = home.started();
    let mut client = home.client();
    let (_, bytes) = bundled(&mut client, ONE, true);

    let before = fs::read(epic.at.join("epic.jsonl")).unwrap();
    let handle = sent(&mut client, "e.hmzepic", &bytes);
    let refused = client.call("runs.import", json!({"handle": handle}));
    assert_eq!(refused["error"]["code"], 409);
    assert_eq!(refused["error"]["data"], json!({"name": ONE}));
    assert_eq!(fs::read(epic.at.join("epic.jsonl")).unwrap(), before);

    let other = Home::new().started();
    let mut client = other.client();
    let handle = sent(&mut client, "e.hmzepic", &bytes);
    let said = client.does("runs.import", json!({"handle": handle}));
    assert_eq!(said["name"], ONE);
    assert_eq!(said["workspace"], json!(there));
    assert_eq!(said["resumable"], false);
    let landed = other.kept(&there).join(ONE);
    assert_eq!(
        fs::read(landed.join("artifacts").join(digest)).unwrap(),
        b"made"
    );
    let record = lines(&landed.join("epic.jsonl"));
    assert_eq!(record.last().unwrap()["event"], "imported");
    assert_eq!(client.does("runs.get", json!({"name": ONE}))["how"], "done");

    // And by its path, which is a whole one.
    let at = other.env.tmp.path().join("again.hmzepic");
    fs::write(&at, &bytes).unwrap();
    fs::remove_dir_all(&landed).unwrap();
    assert_eq!(client.does("runs.import", json!({"path": at}))["name"], ONE);
    let refused = client.call("runs.import", json!({"path": "again.hmzepic"}));
    assert_eq!(refused["error"]["code"], 400);
    let refused = client.call("runs.import", json!({}));
    assert_eq!(refused["error"]["code"], -32602);
}

/// REQ-DAEMON-036: what is no bundle, or a damaged one, is refused having written nothing.
#[test]
fn a_damaged_bundle_writes_nothing() {
    let home = Home::new().started();
    let mut client = home.client();
    let manifest = json!({"epic": ONE, "workspace": "/w", "humanize": "1.0.0"}).to_string();
    let manifest = manifest.as_bytes();
    let record = json!({"event": "began", "at": "2026-01-02T00:00:00.000Z", "flow": "f",
                        "task": "", "workspace": "/w"});
    let record = format!("{record}\n");
    let record = record.as_bytes();
    let within = |name: &str| format!("{ONE}/{name}");
    let (says, journal) = (within("manifest.json"), within("epic.jsonl"));
    let good = [
        Member::File(&says, manifest),
        Member::File(&journal, record),
    ];
    let mut whole = archive(&good);
    let ends = whole.len() - 6;
    whole[ends] ^= 0xff;
    let (out, up, blob) = (within("../out"), "../out", within("artifacts/00"));
    let link = within("sessions/x");
    let bad: Vec<(&str, Vec<u8>)> = vec![
        ("no archive", b"plain".to_vec()),
        ("wrong sum", whole),
        ("no manifest", archive(&[Member::File(&journal, record)])),
        ("no record", archive(&[Member::File(&says, manifest)])),
        (
            "a link",
            archive(&[
                Member::File(&says, manifest),
                Member::File(&journal, record),
                Member::Link(&link, "/etc/passwd"),
            ]),
        ),
        (
            "out of it",
            archive(&[
                Member::File(&says, manifest),
                Member::File(&journal, record),
                Member::File(&out, b"x"),
            ]),
        ),
        (
            "above it",
            archive(&[
                Member::File(&says, manifest),
                Member::File(&journal, record),
                Member::File(up, b"x"),
            ]),
        ),
        (
            "absolute",
            archive(&[
                Member::File(&says, manifest),
                Member::File(&journal, record),
                Member::File("/tmp/out-of-it", b"x"),
            ]),
        ),
        (
            "two epics",
            archive(&[
                Member::File(&says, manifest),
                Member::File(&journal, record),
                Member::File("other/epic.jsonl", record),
            ]),
        ),
        (
            "bytes nobody says",
            archive(&[
                Member::File(&says, manifest),
                Member::File(&journal, record),
                Member::File(&blob, b"x"),
            ]),
        ),
        (
            "more than an epic has",
            archive(&[
                Member::File(&says, manifest),
                Member::File(&journal, record),
                Member::Says(&link, 17 << 30),
            ]),
        ),
        (
            "a line cut off",
            archive(&[
                Member::File(&says, manifest),
                Member::File(&journal, &record[..record.len() - 1]),
            ]),
        ),
    ];
    let mut bad = bad;
    // Where it lands is what it is, however that is spelled.
    for spelled in ["./artifacts", "/artifacts", "ARTIFACTS"] {
        let blob = within(&format!("{spelled}/00"));
        let members = [
            Member::File(&says, manifest),
            Member::File(&journal, record),
            Member::File(&blob, b"x"),
        ];
        bad.push((spelled, archive(&members)));
    }
    // Each of another flow's record, which leads out of the epic as well as its own does.
    let inner = "epic.inner_ab12cd34.jsonl";
    let line = |said: Value| format!("{said}\n");
    let began = json!({"event": "began", "at": "2026-01-02T00:00:00.000Z", "flow": "inner"});
    // Which record and which field of it, that the refusal says.
    let mut said_of = vec![String::new(); bad.len()];
    let much = bad
        .iter()
        .position(|(what, _)| *what == "more than an epic has");
    said_of[much.unwrap()] = "it holds more than 16384 MiB unpacked".to_owned();
    for (key, wrong) in [
        ("where", "../../x"),
        // The epic's own directory, and in the place of its record.
        ("where", "."),
        ("where", "epic.jsonl"),
        ("where", inner),
        ("name", "a/b"),
        ("session", "../x"),
        // One that is a pattern names other sessions than its own.
        ("session", "s[12]"),
        ("backend", ".."),
        ("epic", "../epic.x_1.jsonl"),
    ] {
        let mut said = if key == "epic" {
            json!({"event": "called", "at": "", "flow": "f", "task": "", "epic": inner})
        } else {
            json!({"event": "opened", "at": "", "agent": "a", "backend": "logger",
                   "provider": "", "session": "s", "name": "a-1", "where": "sessions/logger"})
        };
        for right in [true, false] {
            if !right {
                said[key] = json!(wrong);
            }
            let own = line(json!({
                "event": "called", "at": "", "flow": "inner", "task": "", "epic": inner,
            }));
            let own = [record, own.as_bytes()].concat();
            let called = line(began.clone()) + &line(said.clone());
            let called_at = within(inner);
            let bytes = archive(&[
                Member::File(&says, manifest),
                Member::File(&journal, &own),
                Member::File(&called_at, called.as_bytes()),
            ]);
            if !right {
                said_of.push(format!(
                    "{inner}: invalid {}.{key} ",
                    said["event"].as_str().unwrap()
                ));
                bad.push((key, bytes));
                continue;
            }
            // It is that key alone which refuses it.
            let other = Home::new().started();
            let mut client = other.client();
            let handle = sent(&mut client, "e.hmzepic", &bytes);
            client.does("runs.import", json!({"handle": handle}));
        }
    }
    let epics = home.env.data.join("hmz/epics");
    for ((what, bytes), said) in bad.into_iter().zip(said_of) {
        let handle = sent(&mut client, "e.hmzepic", &bytes);
        let refused = client.call("runs.import", json!({"handle": handle}));
        assert_eq!(refused["error"]["code"], 400, "{what}: {refused}");
        let why = refused["error"]["message"].as_str().unwrap();
        assert!(why.contains(&said), "{what}: {why}");
        let left = walkdir(&epics);
        assert!(left.is_empty(), "{what}: {left:?}");
    }
    let long = "a".repeat(256);
    for name in ["", "..", "a/b", "a\\b", "a\0b", &long] {
        let handle = sent(&mut client, name, &archive(&good));
        let refused = client.call("runs.import", json!({"handle": handle}));
        assert_eq!(refused["error"]["code"], 400, "{name}: {refused}");
        assert_eq!(refused["error"]["message"], "That is not a file name.");
        let again = client.call("runs.import", json!({"handle": handle}));
        assert_eq!(again["error"]["code"], 404, "{name}: {again}");
        assert!(walkdir(&epics).is_empty(), "{name}");
    }
    let handle = sent(&mut client, "e.hmzepic", &archive(&good));
    client.does("runs.import", json!({"handle": handle}));
}

/// Every file under a directory but the locks imports take.
fn walkdir(under: &std::path::Path) -> Vec<std::path::PathBuf> {
    let mut held = Vec::new();
    for one in fs::read_dir(under).into_iter().flatten().flatten() {
        if one.file_type().unwrap().is_dir() {
            held.extend(walkdir(&one.path()));
        } else if !one.file_name().to_string_lossy().starts_with('.') {
            held.push(one.path());
        }
    }
    held
}

/// What epics spent, by day and by flow, exact only where every one is.
#[test]
fn usage_sums_what_epics_spent() {
    let home = Home::new();
    let today = time::OffsetDateTime::now_utc();
    let day = format!(
        "{:04}-{:02}-{:02}",
        today.year(),
        today.month() as u8,
        today.day()
    );
    let at = format!("{day}T00:00:00.000Z");
    let earlier = (today - time::Duration::days(9)).date();
    for (name, flow, cost) in [(ONE, "ralph", Some(0.25)), (TWO, "tidy", None)] {
        let epic = home.begun(name, json!({"at": at, "flow": flow}));
        let mut said = json!({"event": "usage", "at": at, "output_tokens": 10, "seconds": 5.0});
        if let Some(cost) = cost {
            said["cost"] = json!(cost);
        }
        epic.says(said);
        epic.says(json!({"event": "ended", "at": at, "how": "done"}));
    }
    home.epic(THREE);
    let earlier = format!("{earlier}T00:00:00.000Z");
    home.epic_of(FOUR, json!({"at": earlier, "workspace": "/elsewhere/kept"}));
    let home = home.started();
    let mut client = home.client();

    let said = client.does("runs.usage", json!({"days": 1}));
    assert_eq!(said["days_back"], 1);
    let whole = &said["whole"];
    assert_eq!(
        (&whole["runs"], &whole["output_tokens"]),
        (&json!(2), &json!(20))
    );
    assert_eq!(whole["cost_complete"], false);
    assert_eq!(whole["money"], "$0.25+");
    assert_eq!(said["days"].as_array().unwrap().len(), 1);
    assert_eq!(said["days"][0]["day"], json!(day));
    assert_eq!(said["flows"][0]["flow"], "ralph");
    assert_eq!(said["flows"][0]["money"], "$0.25");
    assert_eq!(said["ended"], json!({"done": 2}));
    for days in [0, 366] {
        let refused = client.call("runs.usage", json!({"days": days}));
        assert_eq!(refused["error"]["code"], -32602, "{days}");
    }
    let whole = client.does(
        "runs.usage",
        json!({"days": 365, "workspace": "/elsewhere/kept"}),
    );
    assert_eq!(whole["whole"]["runs"], 1, "of a workspace since removed");
}

/// A start is found by what its starter called it, or said to be nowhere.
#[test]
fn a_start_is_found_by_its_name() {
    let home = Home::new();
    home.epic_of(ONE, json!({"attempt": "attempt-one"}));
    let home = home.started();
    let mut client = home.client();
    let mut find = |named: &str| {
        let asked = json!({"workspace": home.workspace(), "attempt": named});
        client.call("runs.attempt", asked)
    };
    assert_eq!(
        find("attempt-one")["result"],
        json!({"state": "present", "epic": ONE, "why": ""})
    );
    assert_eq!(
        find("attempt-two")["result"],
        json!({"state": "absent", "epic": "", "why": ""})
    );
    let other = find("0123456789ab_elsewhere");
    assert_eq!(
        other["result"],
        json!({"state": "unknown", "epic": "",
        "why": "0123456789ab_elsewhere names another daemon (0123456789ab)"})
    );
    let refused = find("short");
    assert_eq!(refused["error"]["code"], 400);
    assert_eq!(
        refused["error"]["message"],
        "attempt is 8 to 128 letters, digits, '-' or '_'."
    );
}

proptest! {
    #![proptest_config(ProptestConfig { cases: 100, ..ProptestConfig::default() })]

    /// REQ-DAEMON-036: no secret of an account's survives, wherever in an epic it was said.
    #[test]
    fn no_planted_secret_survives(
        secrets in prop::collection::vec("[ -~é中\\\\\"]{6}[A-Za-z0-9]{8,24}", 1..4),
        around in "[ -~]{0,20}",
    ) {
        thread_local! {
            static HOME: Home = Home::new().started();
        }
        HOME.with(|home| {
            home.account("logger", "work", json!({
                "A": secrets[0], "B": secrets[secrets.len() / 2], "C": secrets[secrets.len() - 1],
            }));
            let _ = fs::remove_dir_all(home.kept(&home.workspace()).join(ONE));
            let said = secrets.join(&around);
            let epic = home.epic_of(ONE, json!({"task": said, "params": {(secrets[0].as_str()): 1}}));
            let log = json!({"text": json!({"inner": said}).to_string(), "it": said});
            epic.session("s-1", &format!("{log}\n{said}\n"));
            let (manifest, bytes) = bundled(&mut home.client(), ONE, false);
            let mut held = unpacked(&bytes);
            held.push(("said".into(), manifest.to_string().into_bytes()));
            for (name, one) in held {
                let text = String::from_utf8(one).unwrap();
                for secret in &secrets {
                    let secret = secret.trim();
                    let quoted = json!(secret).to_string();
                    let twice = json!(quoted).to_string();
                    for form in [secret, quoted.trim_matches('"'), &twice[3..twice.len() - 3]] {
                        assert!(!text.contains(form), "{name} holds {form:?}: {text}");
                    }
                }
            }
        });
    }
}

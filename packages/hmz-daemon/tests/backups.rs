//! Black-box tests of epics backed up to git repositories.

mod common;
mod written;

use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use written::{Home, Written};

const ONE: &str = "20260102T000000.000Z-aaaaaa";
const TWO: &str = "20260103T000000.000Z-bbbbbb";
const SECRET: &str = "correct horse battery";

fn git(at: &Path, asked: &[&str]) -> String {
    let said = Command::new("git")
        .arg("-C")
        .arg(at)
        .args(asked)
        .output()
        .unwrap();
    assert!(
        said.status.success(),
        "{}",
        String::from_utf8_lossy(&said.stderr)
    );
    String::from_utf8(said.stdout).unwrap()
}

/// A bare repository of a home's to back up to.
fn repository(home: &Home, name: &str) -> PathBuf {
    let at = home.env.tmp.path().join(name);
    std::fs::create_dir_all(&at).unwrap();
    git(&at, &["init", "--quiet", "--bare", "--initial-branch=main"]);
    at
}

fn target(name: &str, url: &Path) -> String {
    format!(
        "[[backup.targets]]\nname = \"{name}\"\nurl = \"{}\"\n",
        url.display()
    )
}

/// How the last backup to each target went, once `many` have.
fn backed(epic: &Written, many: usize) -> Vec<Value> {
    let until = Instant::now() + Duration::from_secs(60);
    loop {
        let mut held = epic.record();
        held.retain(|one| one["event"] == "backed");
        if held.len() >= many {
            return held;
        }
        assert!(Instant::now() < until, "backed up {held:?}");
        std::thread::sleep(Duration::from_millis(20));
    }
}

/// REQ-DAEMON-037: with no target set, there is nothing to back up to.
#[test]
fn a_backup_needs_a_target() {
    let home = Home::new();
    home.epic(ONE);
    // Started with a target that has been removed since.
    home.epic_of(TWO, json!({"backup": ["own"]}));
    let home = home.started();
    let mut client = home.client();
    let why = "There is no backup target: add one in Settings.";
    for asked in [
        json!({"name": ONE}),
        json!({"name": TWO}),
        json!({"name": ONE, "to": ["nowhere"]}),
    ] {
        let refused = client.call("runs.backup", asked.clone());
        let refused = &refused["error"];
        assert_eq!(
            (&refused["code"], &refused["message"]),
            (&json!(409), &json!(why)),
            "{asked}"
        );
    }
    let refused = client.call("backups.epics", json!({"target": "nowhere"}));
    assert_eq!(refused["error"]["code"], 400);

    home.settings(&target("other", &repository(&home, "other.git")));
    for (asked, unknown) in [
        (json!({"name": TWO}), "own"),
        (json!({"name": ONE, "to": ["nowhere"]}), "nowhere"),
    ] {
        let refused = client.call("runs.backup", asked);
        assert_eq!(refused["error"]["code"], 400, "{refused}");
        let why = refused["error"]["message"].as_str().unwrap();
        assert!(why.contains(unknown), "{why}");
    }
}

/// REQ-DAEMON-037: an epic is pushed as its bundle holds it, struck, without its artifacts, and
/// is pulled where it is not.
#[test]
fn an_epic_is_backed_up_and_pulled() {
    let home = Home::new();
    let kept = repository(&home, "kept.git");
    home.settings(&target("own", &kept));
    home.account("logger", "work", json!({"LOGGER_API_KEY": SECRET}));
    let epic = home.epic_of(ONE, json!({"task": format!("use {SECRET}")}));
    let digest = epic.artifact("out.txt", b"made");
    let home = home.started();
    let mut client = home.client();

    let said = client.does("runs.backup", json!({"name": ONE, "to": ["own"]}));
    assert_eq!(said, json!({"queued": ["own"]}));
    let went = backed(&epic, 1);
    assert_eq!(
        (&went[0]["to"], &went[0]["ok"]),
        (&json!("own"), &json!(true))
    );
    let files = git(&kept, &["ls-tree", "-r", "--name-only", "main"]);
    assert!(!files.contains(&digest), "{files}");
    let record = files
        .lines()
        .find(|one| one.ends_with("/epic.jsonl"))
        .unwrap();
    let key = record.strip_suffix("/epic.jsonl").unwrap().to_owned();
    assert_eq!(key.split('/').count(), 3);
    assert_eq!(key.split('/').next_back(), Some(ONE));
    let text = git(&kept, &["show", &format!("main:{record}")]);
    assert!(text.contains("use [redacted]") && !text.contains(SECRET));

    let said = client.does("backups.epics", json!({"target": "own"}));
    let held = &said["epics"][0];
    assert_eq!((&held["key"], &held["here"]), (&json!(key), &json!(true)));
    assert_eq!(
        (&held["how"], &held["chat"]),
        (&json!("done"), &json!(false))
    );
    std::fs::remove_dir_all(&epic.at).unwrap();
    let said = client.does("backups.epics", json!({"target": "own"}));
    assert_eq!(said["epics"][0]["here"], false);
    let pulled = client.does("backups.pull", json!({"target": "own", "key": key}));
    assert_eq!(pulled, json!({"name": ONE}));
    assert_eq!(epic.record().last().unwrap()["event"], "imported");
    let refused = client.call("backups.pull", json!({"target": "own", "key": key}));
    assert_eq!(refused["error"]["code"], 400);
    let refused = client.call("backups.pull", json!({"target": "own", "key": "a/b/../c"}));
    assert_eq!(refused["error"]["code"], 400);
}

/// REQ-DAEMON-037: one target that cannot be reached is said so, and the other is backed up to.
#[test]
fn a_target_that_cannot_be_reached_is_said() {
    let home = Home::new();
    let kept = repository(&home, "kept.git");
    let gone = home.env.tmp.path().join("gone.git");
    let said = format!("{}{}", target("own", &kept), target("lost", &gone));
    home.settings(&said);
    let epic = home.epic_of(ONE, json!({"backup": ["own", "lost"]}));
    let home = home.started();
    let mut client = home.client();
    let said = client.does("runs.backup", json!({"name": ONE}));
    assert_eq!(said, json!({"queued": ["own", "lost"]}));
    let mut went = backed(&epic, 2);
    went.sort_by_key(|one| one["to"].to_string());
    assert_eq!(
        (&went[0]["to"], &went[0]["ok"]),
        (&json!("lost"), &json!(false))
    );
    assert_ne!(went[0]["error"], "");
    assert_eq!(
        (&went[1]["to"], &went[1]["ok"]),
        (&json!("own"), &json!(true))
    );
    let row = client.does("runs.get", json!({"name": ONE}));
    assert_eq!(row["how"], "done");
    assert_eq!(row["backed"]["lost"]["ok"], false);
    let refused = client.call("backups.epics", json!({"target": "lost"}));
    assert_eq!(refused["error"]["code"], 502);
}

/// REQ-DAEMON-037: a backup is seen through by a daemon nobody is left to serve, which then goes.
#[test]
fn a_backup_outlasts_whoever_asked_for_it() {
    use std::os::unix::fs::PermissionsExt;

    let home = Home::new();
    let kept = repository(&home, "kept.git");
    home.settings(&target("own", &kept));
    let epic = home.epic(ONE);
    // A push that takes longer than a daemon lingers with nobody there.
    let slow = home.env.tmp.path().join("slow");
    std::fs::create_dir(&slow).unwrap();
    let path = std::env::var("PATH").unwrap();
    let says = format!(
        "#!/bin/sh\nPATH='{path}'\ncase \" $* \" in *' push '*) sleep 4;; esac\nexec git \"$@\"\n"
    );
    std::fs::write(slow.join("git"), says).unwrap();
    let runs = std::fs::Permissions::from_mode(0o755);
    std::fs::set_permissions(slow.join("git"), runs).unwrap();
    let mut daemon = home.env.cmd();
    daemon.env("PATH", format!("{}:{path}", slow.display()));
    assert!(daemon.arg("daemon").status().unwrap().success());
    let until = Instant::now() + Duration::from_secs(10);
    while !home.env.is_up() {
        assert!(Instant::now() < until, "no daemon came up");
        std::thread::sleep(Duration::from_millis(20));
    }
    let mut client = home.client();
    client.does("runs.backup", json!({"name": ONE, "to": ["own"]}));
    drop(client);
    let went = backed(&epic, 1);
    assert_eq!(went[0]["ok"], true, "{went:?}");
    let until = Instant::now() + Duration::from_secs(20);
    while home.env.daemon_json().exists() {
        assert!(Instant::now() < until, "the daemon stayed");
        std::thread::sleep(Duration::from_millis(20));
    }
}

/// REQ-DAEMON-037: what is signed into a target's url, however it is, is in no record and no
/// answer: of a backup that failed, of a target not reached, and of an epic pulled.
#[test]
fn nothing_signed_into_a_target_is_said() {
    const TOKEN: &str = "glpat-ABCDEFGHIJKLMNOP";
    let home = Home::new();
    // Repositories git reaches as paths, and names as it was given them where they fail.
    let kept = format!("me:hunter2@hunter2@host/kept.git?private_token={TOKEN}");
    let kept = repository(&home, &kept);
    let own = kept.to_str().unwrap().replace("/me:", "//me:");
    let gone = home.env.tmp.path().join("gone.git");
    let gone = gone.display();
    let lost = [
        ("query", format!("{gone}?private_token={TOKEN}")),
        ("minted", format!("{gone}/{TOKEN}")),
        ("named", format!("{gone}/GIT_TOKEN=hunter2hunter2")),
    ];
    let mut said = target("own", Path::new(&own));
    for (name, url) in &lost {
        said += &target(name, Path::new(url));
    }
    home.settings(&said);
    let epic = home.epic(ONE);
    let home = home.started();
    let mut client = home.client();
    let plain = |said: &Value| {
        let said = said.to_string();
        assert!(!said.contains(TOKEN) && !said.contains("hunter2"), "{said}");
        said
    };
    let names = ["own", "query", "minted", "named"];
    client.does("runs.backup", json!({"name": ONE, "to": names}));
    let went = backed(&epic, 4);
    for one in &went {
        let said = plain(one);
        assert_eq!(one["ok"], one["to"] == "own", "{said}");
        assert_eq!(said.contains("[redacted]"), one["to"] != "own", "{said}");
    }
    plain(&client.does("runs.get", json!({"name": ONE})));
    plain(&client.does("runs.list", json!({})));
    for (name, _) in &lost {
        for (method, also) in [("backups.epics", None), ("backups.pull", Some("m/w/e"))] {
            let mut asked = json!({"target": name});
            if let Some(key) = also {
                asked["key"] = json!(key);
            }
            let refused = client.call(method, asked);
            assert_eq!(refused["error"]["code"], 502, "{refused}");
            assert!(plain(&refused).contains("[redacted]"), "{refused}");
        }
    }
    let held = client.does("backups.epics", json!({"target": "own"}));
    let key = held["epics"][0]["key"].clone();
    std::fs::remove_dir_all(&epic.at).unwrap();
    client.does("backups.pull", json!({"target": "own", "key": key}));
    let record = epic.record();
    let last = record.last().unwrap();
    assert_eq!(last["event"], "imported");
    assert!(plain(last).contains("private_token=[redacted]"), "{last}");
}

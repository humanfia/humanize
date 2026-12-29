//! What the daemon does about the home of an earlier release (REQ-DAEMON-007,
//! effects.yaml: "the one migration check and its status").

mod common;

use std::io::Read;
use std::os::unix::fs::PermissionsExt;
use std::path::Path;

use common::{IsolatedEnv, RpcClient};
use serde_json::{Value, json};

fn put(at: &Path, text: &str) {
    std::fs::create_dir_all(at.parent().unwrap()).unwrap();
    std::fs::write(at, text).unwrap();
}

/// Starts the daemon and ends it, and answers what it said and the record it keeps.
fn checked(env: &IsolatedEnv) -> (String, Value) {
    let mut daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    // SAFETY: a plain system call on a child not waited for yet.
    unsafe { libc::kill(daemon.0.id().cast_signed(), libc::SIGTERM) };
    let mut said = String::new();
    let mut from = daemon.0.stderr.take().unwrap();
    from.read_to_string(&mut said).unwrap();
    daemon.0.wait().unwrap();
    let at = env.tmp.path().join("state/hmz/migration.json");
    let mode = at.metadata().unwrap().permissions().mode() & 0o777;
    assert_eq!(mode, 0o600);
    let kept = std::fs::read_to_string(at).unwrap();
    (said, serde_json::from_str(&kept).unwrap())
}

const NOTICE: &str = "Earlier Humanize paths were found. Run `hmz migrate` to continue later.";

#[test]
fn an_earlier_home_is_found_once_and_left_alone() {
    let env = IsolatedEnv::new();
    // Settings of this release are what those of an earlier one would become.
    std::fs::remove_file(env.settings_toml()).unwrap();
    let root = env.tmp.path().to_owned();
    let home = root.join(".hmz");
    put(
        &home.join("settings.yaml"),
        "enable_sentry: false\non: {a: [1, x]}\n",
    );
    let (said, kept) = checked(&env);
    assert!(said.contains(NOTICE), "{said}");
    let record = json!({
        "found": true, "checked_homes": [home], "version": 1, "phase": "pending",
    });
    assert_eq!(kept, record);
    assert!(home.join("settings.yaml").is_file());
    assert!(!root.join("config/hmz/settings.toml").exists());
    let (said, kept) = checked(&env);
    assert!(!said.contains("Earlier Humanize"), "{said}");
    assert_eq!(kept, record);
}

#[test]
fn a_project_or_nothing_is_no_earlier_home() {
    let env = IsolatedEnv::new();
    let home = env.tmp.path().join(".hmz");
    let none = json!({ "checked_homes": [home], "version": 1, "phase": "pending" });
    assert_eq!(checked(&env), (String::new(), none.clone()));
    // Checked, and nothing there then: one that comes to be is a home seen before.
    put(&home.join("flows/one/hmz.toml"), "");
    assert_eq!(checked(&env).1, none);

    let env = IsolatedEnv::new();
    let home = env.tmp.path().join(".hmz");
    put(&home.join("flows/one/hmz.toml"), "");
    let none = json!({ "checked_homes": [home], "version": 1, "phase": "pending" });
    assert_eq!(checked(&env), (String::new(), none));
}

#[test]
fn what_cannot_be_brought_over_is_nothing_found() {
    for (at, text) in [
        ("settings.yaml", "[not, a mapping]"),
        ("settings.yaml", "a: [unended"),
        ("settings.yaml", "a: !x 1"),
        ("settings.yaml", "? [a]\n: 1"),
        ("epics/-w/one/epic.jsonl", "{\"event\": \"ended\"}\n"),
        ("epics/-w/one/other.txt", ""),
        ("server.json", "{}"),
    ] {
        let env = IsolatedEnv::new();
        put(&env.tmp.path().join(".hmz").join(at), text);
        let (said, kept) = checked(&env);
        assert_eq!(
            (said.as_str(), &kept["found"]),
            ("", &Value::Null),
            "{at}: {text}"
        );
    }
    let env = IsolatedEnv::new();
    let run = "{\"event\": \"began\", \"kind\": \"flow\", \"workspace\": \"/w\"}\n";
    put(&env.tmp.path().join(".hmz/epics/-w/one/epic.jsonl"), run);
    assert_eq!(checked(&env).1["found"], json!(true));
}

/// `hmz migrate` takes the last of a key said twice, so there is something for it to do.
#[test]
fn settings_that_say_a_key_twice_are_found() {
    for text in ["a: 1\na: 2\n", "on: {a: 1, a: 2}\n1: x\n"] {
        let env = IsolatedEnv::new();
        std::fs::remove_file(env.settings_toml()).unwrap();
        put(&env.tmp.path().join(".hmz/settings.yaml"), text);
        assert_eq!(checked(&env).1["found"], json!(true), "{text}");
    }
}

#[test]
fn a_record_that_cannot_be_read_is_said_and_kept() {
    let env = IsolatedEnv::new();
    let at = env.tmp.path().join("state/hmz/migration.json");
    put(&at, "{\"version\": 2}");
    std::fs::set_permissions(&at, std::fs::Permissions::from_mode(0o600)).unwrap();
    let (said, kept) = checked(&env);
    let why = "Could not check for earlier Humanize paths: cannot read the migration record";
    assert!(said.contains(why), "{said}");
    assert_eq!(kept, json!({ "version": 2 }));
}

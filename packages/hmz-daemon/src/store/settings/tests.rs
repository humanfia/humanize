use std::fs;
use std::os::unix::fs::PermissionsExt;

use serde_json::{Value, json};

use super::fixed::{closest, respelled};
use super::{read_settings_json, restored, says, updates};

/// What the Python daemon made of the same words.
#[test]
fn slips_are_fixed_as_they_were() {
    let golden: Value = serde_json::from_str(include_str!("golden.json")).unwrap();
    let saved = |driver: &str, name: &str| {
        [("ssh", "gpu"), ("docker", "local"), ("slurm", "a.b")].contains(&(driver, name))
    };
    for case in golden["respelled"].as_array().unwrap() {
        let said = case[0].as_str().unwrap();
        assert_eq!(respelled(said, &saved), case[1], "{said:?}");
    }
    for case in golden["closest"].as_array().unwrap() {
        let said = case[0].as_str().unwrap();
        let close = closest(said, &["command", "hosts", "state"]);
        assert_eq!(close, case[1].as_str(), "{said:?}");
    }
}

/// The file may come to hold credentials: made anew it is its owner's alone, and one there keeps
/// its mode. What an earlier release kept beside it is neither read nor touched.
#[test]
fn a_file_made_anew_is_its_owners_alone() {
    let root = tempfile::tempdir().unwrap();
    let at = root.path().join("settings.toml");
    let yaml = root.path().join("settings.yaml");
    fs::write(&yaml, "every_epic: true\n").unwrap();
    assert_eq!(read_settings_json(&at).unwrap(), json!({}));
    let turns = |name: &str| {
        updates(&at, |held| {
            held[name] = json!(true);
            Ok(())
        })
        .unwrap();
        fs::metadata(&at).unwrap().permissions().mode() & 0o7777
    };
    assert_eq!(turns("details"), 0o600);
    fs::set_permissions(&at, fs::Permissions::from_mode(0o640)).unwrap();
    assert_eq!(turns("harness_sessions"), 0o640);
    let held = read_settings_json(&at).unwrap();
    assert_eq!(
        (&held["details"], &held["harness_sessions"]),
        (&json!(true), &json!(true))
    );
    assert_eq!(held["every_epic"], Value::Null);
    assert_eq!(fs::read_to_string(&yaml).unwrap(), "every_epic: true\n");
    let there = fs::read_dir(root.path()).unwrap();
    let mut there: Vec<_> = there.map(|one| one.unwrap().file_name()).collect();
    there.sort();
    assert_eq!(
        there,
        [".settings.toml.lock", "settings.toml", "settings.yaml"]
    );
}

/// REQ-DAEMON-007: an environment of an earlier release is meant by the machines there were as it
/// was written, not by one the same write saves.
#[test]
fn req_daemon_007_an_environment_is_respelled_before_a_machine_is_saved() {
    let root = tempfile::tempdir().unwrap();
    let at = root.path().join("settings.toml");
    fs::write(&at, "[workspaces.\"/x\".flows.f.envs]\ne = \"ssh@gpu/x\"\n").unwrap();
    updates(&at, |held| {
        held["runtimes"] = json!({"ssh": {"gpu": {"host": "h"}}});
        Ok(())
    })
    .unwrap();
    let held = read_settings_json(&at).unwrap();
    assert_eq!(
        held["workspaces"]["/x"]["flows"]["f"]["envs"]["e"],
        "ssh@[gpu]/x"
    );
    assert_eq!(held["runtimes"]["ssh"]["gpu"]["host"], "h");
}

/// REQ-DAEMON-024: a file that cannot be opened is one that cannot be read, not an empty one.
#[test]
fn req_daemon_024_a_file_that_cannot_be_opened_is_unreadable() {
    let root = tempfile::tempdir().unwrap();
    let at = root.path().join("settings.toml");
    fs::create_dir(&at).unwrap();
    let why = read_settings_json(&at).unwrap_err().message;
    assert!(
        why.ends_with("cannot be read: correct or remove it"),
        "{why}"
    );
    let why = updates(&at, |_| Ok(())).unwrap_err().message;
    assert!(
        why.ends_with("cannot be read: correct or remove it"),
        "{why}"
    );
}

/// A table a change empties may go with what was in it, and nothing else may.
#[test]
fn only_what_a_change_empties_may_go() {
    let table = |said: Value| said.as_object().unwrap().clone();
    for (was, held, read, may) in [
        (
            json!({"a": {"b": {"c": 1}}}),
            json!({"a": {}}),
            json!({}),
            true,
        ),
        (
            json!({"a": {"b": {"c": 1}}}),
            json!({"a": {"b": {}}}),
            json!({}),
            true,
        ),
        (json!({"a": {}}), json!({"a": {}}), json!({}), false),
        (json!({}), json!({"a": {}}), json!({}), false),
        (json!({"a": 5}), json!({"a": {}}), json!({}), false),
        (
            json!({"a": {"b": 1}}),
            json!({"a": {"c": {}}}),
            json!({}),
            false,
        ),
        (
            json!({"a": {"b": 1}}),
            json!({"a": {"b": 2}}),
            json!({}),
            false,
        ),
        (json!({"a": 1}), json!({}), json!({"a": 1}), false),
        (json!({"a": 1}), json!({"a": 1}), json!({"a": 1.5}), false),
    ] {
        let is_said = says(
            &table(read.clone()),
            &table(was.clone()),
            &table(held.clone()),
        );
        assert_eq!(is_said, may, "{held} over {was}, read as {read}");
    }
}

/// Whoever changes the settings, by whatever helper of its own: what a file holds and JSON does not
/// is kept, and a date where a table was looked for is gone once something is put in its place.
#[test]
fn every_change_is_settled_alike() {
    let at = tempfile::tempdir().unwrap();
    let at = at.path().join("settings.toml");
    let hand =
        "big = 18446744073709551616 # kept\nchat = 1979-05-27\nends = inf\nsince = 1979-05-27\n";
    std::fs::write(&at, hand).unwrap();
    updates(&at, |held| {
        let was = json!({ "big": held["big"], "ends": held["ends"] });
        let sent = json!(["18446744073709551616", { "x": "Infinity" }, "NaN"]);
        held["sent"] = restored(sent, &was);
        held["chat"]["prefer"] = json!("flow");
        held["ends"]["n"] = json!(u64::MAX);
        held["all"] = json!([null, "18446744073709551616", "Infinity", "NaN", {"no": null}]);
        Ok(())
    })
    .unwrap();
    let kept = std::fs::read_to_string(&at).unwrap();
    for said in [
        "big = 18446744073709551616 # kept\n",
        "since = 1979-05-27\n",
        "prefer = \"flow\"",
        "n = 18446744073709551615",
        "sent = [18446744073709551616, {x = inf}, \"NaN\"]",
        "all = [\"18446744073709551616\", \"Infinity\", \"NaN\", {}]",
    ] {
        assert!(kept.contains(said), "{said:?} is not in {kept}");
    }
    assert!(!kept.contains("chat = "), "{kept}");
}

use std::time::{Duration, Instant};

use serde_json::{Value, json};

use super::fixed::{closest, respelled};
use super::{Alone, PATIENCE, restored, says, updates};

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

/// settings.schema.json (`clis`, `spelling`): what is fixed is said, a line each; and only a file
/// that says it is spelled as one is now is taken to be, whatever else it says there.
#[test]
fn a_file_of_any_other_spelling_is_fixed() {
    let at = tempfile::tempdir().unwrap();
    let at = at.path().join("settings.toml");
    for (spelling, is_fixed) in [
        ("", true),
        ("spelling = 1\n", true),
        ("spelling = \"2\"\n", true),
        ("spelling = 2\n", false),
    ] {
        let hand = "[workspaces.\"/w\".flows.f.envs]\na = \"ssh@gpu/x\"\n";
        std::fs::write(&at, format!("{spelling}{hand}")).unwrap();
        updates(&at, |_| Ok(())).unwrap();
        let kept = std::fs::read_to_string(&at).unwrap();
        assert!(kept.contains("spelling = 2\n"), "{kept}");
        assert_eq!(kept.contains("ssh@[gpu]/x"), is_fixed, "{spelling}: {kept}");
    }
    let mut held = json!({"clis": {"mine": {"command": ["mine"], "host": "h"}}});
    let done = super::fixed::fix(held.as_object_mut().unwrap());
    let said = [
        "clis.mine: 'host' renamed to 'hosts'",
        "clis.mine.hosts: 'h' made a list",
    ];
    assert_eq!(done, said);
}

/// A value of another type is another value, however equal the two are.
#[test]
fn a_change_of_type_alone_is_written() {
    let at = tempfile::tempdir().unwrap();
    let at = at.path().join("settings.toml");
    std::fs::write(&at, "on = 1\nall = [1, 0]\nmany = 20\nleft = 3\n").unwrap();
    updates(&at, |held| {
        held["on"] = json!(true);
        held["all"] = json!([true, false]);
        held["many"] = json!(20.0);
        Ok(())
    })
    .unwrap();
    let kept = std::fs::read_to_string(&at).unwrap();
    for said in [
        "on = true\n",
        "all = [true, false]\n",
        "many = 20.0\n",
        "left = 3\n",
    ] {
        assert!(kept.contains(said), "{said:?} is not in {kept}");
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

/// REQ-DAEMON-062: a write waits for another that holds the lock, which one that has stopped does
/// for as long as it is stopped, and goes ahead without it after 30 seconds.
#[test]
fn req_daemon_062_a_writer_that_has_stopped_is_waited_for_no_longer() {
    assert_eq!(PATIENCE, Duration::from_secs(30));
    let home = tempfile::tempdir().unwrap();
    let at = home.path().join("settings.toml");
    let held = std::fs::File::create(home.path().join(".settings.toml.lock")).unwrap();
    held.lock().unwrap();
    let since = Instant::now();
    drop(Alone::on(&at, Duration::from_millis(50)));
    assert!(since.elapsed() >= Duration::from_millis(50));
}

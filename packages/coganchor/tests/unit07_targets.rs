//! What each of a hundred target spellings is read as: `unit07_targets.json` has the spelling
//! back, the fields, the road's line and cache, or the refusal.
//!
//! The file was recorded, until 2026-12-31, of the Python transport that this one took the place
//! of, but for where a target keeps the coganchor shipped to it, which was only ever this one's.
//! Nothing writes it any more: a spelling is added or changed by hand.

use std::ffi::OsString;
use std::process::Command;

use coganchor::transport::{Road, Target};
use serde_json::Value;

#[path = "common/alone.rs"]
mod alone;

#[test]
fn targets_read_as_python_reads_them() {
    // As the fixture was made: no connection reuse, whose control path is this machine's.
    coganchor::transport::road::unshared();
    let table: Vec<Value> =
        serde_json::from_str(include_str!("unit07_targets.json")).expect("the fixture");
    assert!(table.len() > 90);
    let mut wrong = Vec::new();
    for case in &table {
        let said = case["said"].as_str().unwrap();
        let parsed = Target::parse(said);
        if let Some(error) = case.get("error") {
            match parsed {
                Err(ours) if ours == error.as_str().unwrap() => {}
                other => wrong.push(format!(
                    "{said:?}: Python refused with {error}, Rust {other:?}"
                )),
            }
            continue;
        }
        let target = match parsed {
            Ok(target) => target,
            Err(error) => {
                wrong.push(format!("{said:?}: Rust refused it: {error}"));
                continue;
            }
        };
        check(&mut wrong, case, "describe", Value::from(target.describe()));
        check(
            &mut wrong,
            case,
            "scheme",
            Value::from(target.scheme.clone()),
        );
        // Python keeps an ssh target's user in its host.
        let host = if target.scheme == "ssh" {
            target.login()
        } else {
            target.host.clone()
        };
        check(&mut wrong, case, "host", Value::from(host));
        check(
            &mut wrong,
            case,
            "port",
            Value::from(target.port.unwrap_or(0)),
        );
        check(
            &mut wrong,
            case,
            "path",
            Value::from(target.path.clone().unwrap_or_default()),
        );
        check(
            &mut wrong,
            case,
            "options",
            serde_json::to_value(
                target
                    .options
                    .iter()
                    .map(|(key, value)| [key, value])
                    .collect::<Vec<_>>(),
            )
            .unwrap(),
        );
        // What it spells back reads as the same target again.
        if Target::parse(&target.describe()).as_ref() != Ok(&target) {
            wrong.push(format!(
                "{said:?}: {} does not read back",
                target.describe()
            ));
        }
        if case.get("cache").is_none() {
            continue;
        }
        let road = Road::to(&target);
        check(&mut wrong, case, "cache", Value::from(road.cache()));
        check(&mut wrong, case, "owned", Value::from(road.owned()));
        if case.get("line").is_some() {
            let argv: Vec<OsString> = ["prog", "a b", "it's"].map(OsString::from).to_vec();
            let line: Vec<String> = road
                .try_line(&argv)
                .unwrap()
                .into_iter()
                .map(|word| word.into_string().unwrap())
                .collect();
            check(
                &mut wrong,
                case,
                "line",
                serde_json::to_value(line).unwrap(),
            );
        }
    }
    assert!(
        wrong.is_empty(),
        "{} differences:\n{}",
        wrong.len(),
        wrong.join("\n")
    );
}

#[test]
fn unshared_ssh_overrides_target_and_config_control_paths() {
    coganchor::transport::road::unshared();
    let dir = tempfile::tempdir().unwrap();
    let config = dir.path().join("config");
    std::fs::write(
        &config,
        "Host box\n  ControlMaster auto\n  ControlPath /custom/%C\n",
    )
    .unwrap();
    let target = Target::parse(&format!(
        "ssh://box?F={}&ControlPath=/target",
        config.display()
    ))
    .unwrap();
    let prefix = Road::to(&target).prefix().unwrap();
    assert_eq!(
        &prefix[..7],
        [
            "ssh",
            "-o",
            "ControlPath=none",
            "-F",
            config.to_str().unwrap(),
            "-o",
            "ControlPath=/target"
        ]
    );

    let dump = Command::new(&prefix[0])
        .arg("-G")
        .args(&prefix[1..])
        .output()
        .unwrap();
    assert!(
        dump.status.success(),
        "{}",
        String::from_utf8_lossy(&dump.stderr)
    );
    let config = String::from_utf8(dump.stdout).unwrap();
    assert!(config.lines().any(|line| line == "controlmaster auto"));
    assert!(
        config
            .lines()
            .filter_map(|line| line.strip_prefix("controlpath "))
            .all(|path| path.eq_ignore_ascii_case("none"))
    );
}

/// Notes in `wrong` where `ours` is not what Python said of `what`.
fn check(wrong: &mut Vec<String>, case: &Value, what: &str, ours: Value) {
    if ours != case[what] {
        let said = &case["said"];
        wrong.push(format!(
            "{said}: {what} is {ours}, Python says {}",
            case[what]
        ));
    }
}

//! What is composed here, held to what the engine of Humanize's own drivers was recorded to come
//! to for the same session, in `tests/composed`: every driver, permission, placement, account and
//! choice of its own sandbox. It is to let a CLI reach no more than that in any of them, and what
//! else differs is to be one of `tests/composed/differences.json`, each with why.
//!
//! Each driver is composed in a process of its own, started again from this one with the
//! environment it was recorded in and nothing else.

#![cfg(target_os = "linux")]

mod comparing;
mod world;

use std::collections::{BTreeMap, BTreeSet};
use std::path::{Path, PathBuf};
use std::process::Command;

use serde_json::Value;

use comparing::Difference;

/// Says to a process of these tests whose driver it is to compose for, and where its world is.
const ASKED: &str = "HMZ_COMPOSED";

fn fixtures() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/composed")
}

/// The differences there may be.
fn listed() -> Vec<Difference> {
    let held = std::fs::read(fixtures().join("differences.json")).unwrap();
    serde_json::from_slice(&held).unwrap()
}

fn recorded() -> Vec<PathBuf> {
    let all = std::fs::read_dir(fixtures()).unwrap().flatten();
    let mut all: Vec<_> = all
        .map(|one| one.path())
        .filter(|one| !one.ends_with("differences.json"))
        .collect();
    all.sort();
    all
}

/// REQ-DAEMON-099, REQ-DAEMON-102, REQ-HRNDRV-050 and REQ-HRNDRV-051.
#[test]
fn what_is_composed_reaches_no_more_than_the_engine_let_it() {
    let recorded = recorded();
    assert!(recorded.len() >= 15, "{recorded:?}");
    let mut met = BTreeSet::new();
    // Each difference once, with the cases it is of.
    let mut wrong = BTreeMap::<String, Vec<String>>::new();
    let compared = |fixture: &PathBuf| -> Value {
        let root = world::made(fixture);
        let environ = world::environ(fixture, root.path());
        let ran = Command::new(std::env::current_exe().unwrap())
            .args(["harness::composing::tests::composes_for_one", "--exact"])
            .args(["--ignored", "--nocapture", "--test-threads=1"])
            .env_clear()
            .envs(environ)
            .env(
                ASKED,
                format!("{}\n{}", fixture.display(), root.path().display()),
            )
            .current_dir(root.path().join("work"))
            .output()
            .unwrap();
        let said = root.path().join("compared.json");
        let said = std::fs::read(said).unwrap_or_else(|_| {
            let out = String::from_utf8_lossy(&ran.stdout);
            panic!(
                "{}: {out}{}",
                fixture.display(),
                String::from_utf8_lossy(&ran.stderr)
            );
        });
        serde_json::from_slice(&said).unwrap()
    };
    // So many at once.
    let all: Vec<Value> = std::thread::scope(|scope| {
        let each = recorded.chunks(recorded.len().div_ceil(4));
        let each = each.map(|some| scope.spawn(|| some.iter().map(compared).collect::<Vec<_>>()));
        let each: Vec<_> = each.collect();
        each.into_iter()
            .flat_map(|one| one.join().unwrap())
            .collect()
    });
    for (fixture, said) in recorded.iter().zip(all) {
        assert!(said["cases"].as_u64().unwrap() > 0);
        met.extend(
            said["met"]
                .as_array()
                .unwrap()
                .iter()
                .map(|one| one.as_u64().unwrap()),
        );
        let name = fixture.file_stem().unwrap().to_string_lossy();
        for one in said["wrong"].as_array().unwrap() {
            let (case, how) = one.as_str().unwrap().split_once(": ").unwrap();
            let cases = wrong.entry(how.to_owned()).or_default();
            cases.push(format!("{name} | {case}"));
        }
    }
    let wrong = wrong.iter().map(|(how, cases)| {
        let (count, first, last) = (cases.len(), &cases[0], &cases[cases.len() - 1]);
        format!("{how}\n    {count}: {first} .. {last}")
    });
    let wrong: Vec<_> = wrong.collect();
    assert!(
        wrong.is_empty(),
        "{} differences:\n{}",
        wrong.len(),
        wrong.join("\n")
    );
    let unmet = listed()
        .into_iter()
        .zip(0..)
        .filter(|(_, at)| !met.contains(at));
    let unmet: Vec<_> = unmet.map(|(one, _)| format!("{one:?}")).collect();
    assert!(
        unmet.is_empty(),
        "there are none of these any more:\n{}",
        unmet.join("\n")
    );
}

/// Composes every case of one driver, in the process the test above starts for it.
#[test]
#[ignore = "started by what_is_composed_reaches_no_more_than_the_engine_let_it"]
fn composes_for_one() {
    let Ok(asked) = std::env::var(ASKED) else {
        return;
    };
    // SAFETY: this process runs this test alone, on one thread beside the harness's own.
    unsafe { std::env::remove_var(ASKED) };
    let (fixture, root) = asked.split_once('\n').unwrap();
    let said = comparing::compared(Path::new(fixture), Path::new(root), &listed());
    std::fs::write(Path::new(root).join("compared.json"), said.to_string()).unwrap();
}

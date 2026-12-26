//! What the Python daemon did for each script of `tests/differential`, done again by this one.
//!
//! The scripts, what they compare and how to record them are said in
//! `tests/differential/__main__.py`.

mod common;

use std::path::Path;
use std::process::Command;

#[test]
fn every_golden_is_met() {
    let scripts = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/differential");
    let mut runs = Command::new("python3");
    // On a Mac the homes of the tests are in a temporary directory, all of which a fence lets be
    // written: those here, one of which is to be fenced, are where nothing is temporary.
    #[cfg(target_os = "macos")]
    let homes = tempfile::Builder::new()
        .prefix("h")
        .tempdir_in("/Users/Shared")
        .unwrap();
    #[cfg(target_os = "macos")]
    runs.env("HMZ_TEST_HOMES", homes.path());
    let ran = runs
        .arg(scripts)
        .args(["--left", "golden", "--jobs", "4"])
        .env("HMZ_DAEMON", common::daemon_bin())
        .env("PYTHONDONTWRITEBYTECODE", "1")
        .output()
        .unwrap();
    let said = String::from_utf8_lossy(&ran.stdout);
    let why = String::from_utf8_lossy(&ran.stderr);
    println!("{said}");
    assert!(ran.status.success(), "{said}\n{why}");
}

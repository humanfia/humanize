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
    let ran = Command::new("python3")
        .arg(scripts)
        .args(["--left", "golden", "--jobs", "2"])
        .env("HMZ_DAEMON", common::daemon_bin())
        .env("PYTHONDONTWRITEBYTECODE", "1")
        .output()
        .unwrap();
    let said = String::from_utf8_lossy(&ran.stdout);
    let why = String::from_utf8_lossy(&ran.stderr);
    println!("{said}");
    assert!(ran.status.success(), "{said}\n{why}");
}

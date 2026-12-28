//! Terminals and the git panel under several frontends at once, at random.
//!
//! What is done, what is to hold and how to run more of it by hand are said in
//! `tests/differential/together`. A sequence that fails says its seed, and is the same again with it.

// Whether what was started has gone is read from `/proc`.
#![cfg(target_os = "linux")]

mod common;

use std::path::Path;
use std::process::Command;

fn holds(first: u32, only: &str) {
    let scripts = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/differential/together");
    let ran = Command::new("python3")
        .arg(scripts)
        .args(["--jobs", "2", "--sequences", "80", "--only", only])
        .args(["--from", &first.to_string()])
        .env("HMZ_DAEMON", common::daemon_bin())
        .env("PYTHONDONTWRITEBYTECODE", "1")
        .output()
        .unwrap();
    let said = String::from_utf8_lossy(&ran.stdout);
    let why = String::from_utf8_lossy(&ran.stderr);
    println!("{said}");
    assert!(ran.status.success(), "{said}\n{why}");
}

/// REQ-DAEMON-033: whoever looks at a terminal, leaves it and comes back is told all it prints.
#[test]
fn req_daemon_033_terminals_are_told_whole_to_everybody() {
    holds(1, "screens");
}

/// Two change a repository by its panel, and it stands as git leaves it.
#[test]
fn a_repository_stands_as_git_leaves_it() {
    holds(2, "panel");
}

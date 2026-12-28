//! Every method of `openrpc.json` asked by chance: requests as their schemas have them and one step
//! from that, alone, in sequences and by two sessions at once.
//!
//! What is asked, what an answer is held to and how to ask one again are said in
//! `tests/differential/chance/__main__.py`.

// Only Linux holds the daemon to its home, without which it is asked nothing.
#![cfg(target_os = "linux")]

mod common;

use std::path::Path;
use std::process::Command;

/// REQ-DAEMON-001 REQ-DAEMON-002 INV-DAEMON-001 INV-DAEMON-002: none ends the daemon or is left
/// unanswered, each is answered as its method states, and one that is not as its schema has it is
/// refused as bad params.
#[test]
fn every_method_holds_to_the_contract_whatever_it_is_asked() {
    let repository = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
    let python = std::env::var_os("HMZ_PYTHON")
        .map_or_else(|| repository.join(".venv/bin/python3"), Into::into);
    let ran = Command::new(python)
        .arg(repository.join("packages/hmz-daemon/tests/differential/chance"))
        .env("HMZ_DAEMON", common::daemon_bin())
        .env("PYTHONDONTWRITEBYTECODE", "1")
        .output()
        .unwrap();
    let said = String::from_utf8_lossy(&ran.stdout);
    let why = String::from_utf8_lossy(&ran.stderr);
    println!("{said}");
    let is_skipped = said.starts_with("skipped");
    assert!(
        !is_skipped || std::env::var_os("CI").is_none(),
        "nothing was asked: {said}"
    );
    assert!(ran.status.success(), "{said}\n{why}");
}

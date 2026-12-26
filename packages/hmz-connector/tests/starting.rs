//! How `hmz-connector stdio` has this machine's daemon started where none runs, and what it says
//! where that fails. Derived from `protocol/connector/`.

use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::Path;
use std::process::{Command, Output, Stdio};
use std::time::{Duration, Instant};

use tempfile::TempDir;

/// A home with a python that does what `script` says, after noting what it was run with.
fn home(script: &str) -> TempDir {
    let at = TempDir::new().unwrap();
    let python = at.path().join("python");
    let noted = at.path().join("said");
    let script = format!(
        "#!/bin/sh\nprintf '%s ' \"$@\" >> '{}'\n{script}\n",
        noted.display()
    );
    fs::write(&python, script).unwrap();
    fs::set_permissions(&python, fs::Permissions::from_mode(0o755)).unwrap();
    at
}

fn stdio(at: &Path, args: &[&str], python: &str) -> Output {
    let began = Instant::now();
    let said = Command::new(env!("CARGO_BIN_EXE_hmz-connector"))
        .arg("stdio")
        .args(args)
        .env("HOME", at)
        .env("XDG_RUNTIME_DIR", at)
        .env("HMZ_PYTHON", at.join(python))
        .stdin(Stdio::null())
        .output()
        .unwrap();
    // Nothing comes up here, which is known as soon as the start of it ends.
    assert!(began.elapsed() < Duration::from_secs(8), "{said:?}");
    assert_eq!(said.status.code(), Some(1), "{said:?}");
    assert!(said.stdout.is_empty());
    said
}

/// REQ-CON-002: a daemon that does not come up is said to, and why, as soon as it is known.
#[test]
fn req_con_002_a_daemon_that_does_not_come_up_says_why() {
    let none = "hmz: the daemon cannot be reached: hmz-daemon is not installed";
    let at = home(&format!("echo '{none}' >&2; exit 1"));
    let said = stdio(at.path(), &[], "python");
    assert_eq!(String::from_utf8_lossy(&said.stderr), format!("{none}\n"));
    // As any client has it started, and by a route for which nothing starts another.
    let run = fs::read_to_string(at.path().join("said")).unwrap();
    assert_eq!(run, "-m hmz connector stdio --route unix: ");

    let at = home("exit 3");
    let why = String::from_utf8(stdio(at.path(), &[], "python").stderr).unwrap();
    assert!(
        why.contains("starting it ended with exit status: 3"),
        "{why}"
    );

    let why = String::from_utf8(stdio(at.path(), &[], "none").stderr).unwrap();
    let python = at.path().join("none");
    let line = format!(
        "hmz: the daemon cannot be reached: starting it with {}",
        python.display()
    );
    assert!(why.starts_with(&line), "{why}");
}

/// REQ-CON-002, effects.yaml: a daemon is started where no `--route` is given, and for none that
/// is.
#[test]
fn req_con_002_a_route_starts_no_daemon() {
    let at = home("exit 0");
    let said = stdio(at.path(), &["--route", "unix:"], "python");
    let why = String::from_utf8_lossy(&said.stderr);
    assert!(
        why.starts_with("hmz: the daemon cannot be reached: "),
        "{why}"
    );
    assert!(!at.path().join("said").exists());
}

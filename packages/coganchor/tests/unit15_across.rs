//! `coganchor internal plain` with a credential answered from another filesystem: a file renamed
//! or linked onto it, or off it, lands as it would on one filesystem rather than failing with
//! `EXDEV` (protocol 7.1.4). The CLI's home is under the temporary directory and the account
//! under `/dev/shm`; the test says why it skips where those are one filesystem.

#![cfg(target_os = "linux")]

use std::fs;
use std::os::unix::fs::MetadataExt;
use std::path::Path;
use std::process::Command;

#[path = "common/alone.rs"]
mod alone;

/// What the traced program is told to do, by the test re-running itself.
const STEP: &str = "COGANCHOR_TEST_ACROSS_HOME";

/// The traced half: a temporary file renamed onto the credential, then the credential linked
/// to a name beside it, as codex and claude write theirs.
fn traced(home: &Path) {
    let credential = home.join("auth.json");
    let temporary = home.join(".tmpXk3q");
    fs::write(&temporary, b"{\"new\":1}").unwrap();
    fs::rename(&temporary, &credential).expect("a rename onto the credential");
    assert_eq!(fs::read(&credential).unwrap(), b"{\"new\":1}");
    fs::hard_link(&credential, home.join("backup")).expect("a link of the credential");
    let again = home.join(".tmpZ9");
    fs::write(&again, b"{\"other\":1}").unwrap();
    let refused = fs::hard_link(&again, &credential).unwrap_err();
    assert_eq!(refused.raw_os_error(), Some(libc::EEXIST));
}

#[test]
fn a_file_moved_onto_a_credential_on_another_filesystem_lands_there() {
    if let Ok(home) = std::env::var(STEP) {
        return traced(Path::new(&home));
    }
    let Ok(account) = tempfile::tempdir_in("/dev/shm") else {
        eprintln!("skipped: no /dev/shm to put an account on");
        return;
    };
    let home = tempfile::tempdir().unwrap();
    let dev = |path: &Path| fs::metadata(path).unwrap().dev();
    if dev(home.path()) == dev(account.path()) {
        eprintln!("skipped: the temporary directory and /dev/shm are one filesystem");
        return;
    }
    let bin = env!("CARGO_BIN_EXE_coganchor");
    let traces = Command::new(bin)
        .args([
            "internal",
            "plain",
            "--map=/nonexistent=/nonexistent",
            "--",
            "true",
        ])
        .status()
        .is_ok_and(|status| status.success());
    if !traces {
        eprintln!("skipped: this machine does not let coganchor trace");
        return;
    }

    let mine = home.path().join("auth.json");
    let theirs = account.path().join("auth.json");
    fs::write(&mine, b"{\"home\":1}").unwrap();
    fs::write(&theirs, b"{\"old\":1}").unwrap();
    let status = Command::new(bin)
        .arg("internal")
        .arg("plain")
        .arg(format!("--map={}={}", mine.display(), theirs.display()))
        .arg("--")
        .arg(std::env::current_exe().unwrap())
        .args([
            "--exact",
            "a_file_moved_onto_a_credential_on_another_filesystem_lands_there",
            "--nocapture",
        ])
        .env(STEP, home.path())
        .status()
        .unwrap();
    assert!(status.success(), "the traced program failed: {status}");

    assert_eq!(fs::read(&theirs).unwrap(), b"{\"new\":1}");
    assert_eq!(fs::read(&mine).unwrap(), b"{\"home\":1}");
    assert!(!home.path().join(".tmpXk3q").exists());
    assert_eq!(
        fs::read(home.path().join("backup")).unwrap(),
        b"{\"new\":1}"
    );
    let left: Vec<_> = fs::read_dir(account.path())
        .unwrap()
        .map(|one| one.unwrap().file_name())
        .collect();
    assert_eq!(left, ["auth.json"], "nothing is left beside the credential");
}

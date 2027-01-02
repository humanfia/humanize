//! `coganchor internal plain`, and a turn held under a cred, which is one: a program whose sign-in is
//! read from somewhere else. The arguments it takes, the refusal of a machine that cannot
//! supervise, and that nothing of a turn's processes outlives it.

use std::process::Command;

#[path = "common/alone.rs"]
mod alone;
mod common;
#[cfg(target_os = "linux")]
#[path = "common/controlled.rs"]
mod controlled;

const BIN: &str = env!("CARGO_BIN_EXE_coganchor");

#[test]
fn a_plain_cog_line_that_names_nothing_usable_is_a_usage_error() {
    for argv in [
        &["--map=relative=/abs", "--", "true"][..],
        &["--map=/abs/only", "--", "true"],
        &["--redirect=/abs=relative", "--", "true"],
        &["--map=/a=/b"],
    ] {
        let mut cog = Command::new(BIN);
        let said = cog.args(["internal", "plain"]).args(argv).output().unwrap();

        let why = String::from_utf8_lossy(&said.stderr).to_lowercase();
        assert_eq!(said.status.code(), Some(2), "{argv:?}: {why}");
        assert!(why.contains("usage"), "{argv:?}: {why}");
    }
}

/// Refused, rather than run with the sign-in it would find itself.
#[cfg(target_os = "macos")]
#[test]
fn a_mac_refuses_a_turn_under_a_cred_and_runs_nothing() {
    let dir = tempfile::tempdir().unwrap();
    let marker = dir.path().join("ran");
    let script = format!(": > {}", marker.display());

    let said = Command::new(BIN)
        .args(["internal", "plain", "--map=/theirs.json=/mine.json", "--"])
        .args(["/bin/sh", "-c", &script])
        .output()
        .unwrap();

    let why = String::from_utf8_lossy(&said.stderr);
    assert!(!said.status.success());
    assert!(why.contains("nothing could supervise it"), "{why}");
    assert!(!marker.exists());
}

#[cfg(target_os = "linux")]
mod supervised {
    use std::fs;
    use std::path::{Path, PathBuf};
    use std::process::{Child, Command, Stdio};
    use std::time::{Duration, Instant};

    use serde_json::json;

    use super::BIN;
    use super::controlled::{Machine, comes, runs};

    /// Whether a program can be supervised here, as it is on every machine of CI's.
    fn supervises() -> bool {
        let tried = Command::new(BIN)
            .args(["internal", "plain", "--map=/nonexistent/a=/nonexistent/b"])
            .args(["--", "true"])
            .output()
            .unwrap();
        let why = String::from_utf8_lossy(&tried.stderr);
        let able = tried.status.success();
        assert!(able || std::env::var_os("CI").is_none(), "{why}");
        if !able {
            eprintln!("skipped: this machine cannot supervise a program: {why}");
        }
        able
    }

    /// A plain cog of `script`, with one path pointed elsewhere.
    fn supervising(dir: &Path, script: &str) -> Child {
        let (theirs, mine) = (dir.join("theirs.json"), dir.join("mine.json"));
        Command::new(BIN)
            .args(["internal", "plain"])
            .arg(format!("--map={}={}", theirs.display(), mine.display()))
            .args(["--", "/bin/sh", "-c", script])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .spawn()
            .unwrap()
    }

    /// Starts a job that is nobody's of the turn's once its subshell is gone, which writes
    /// `marker` in two seconds.
    fn detaching(marker: &Path) -> String {
        let job = format!("sleep 2; echo ok > {}", marker.display());
        format!("(setsid sh -c \"{job}\" </dev/null >/dev/null 2>&1 &)")
    }

    /// The process whose number is written at `at`.
    fn written(at: &Path) -> i32 {
        let read = || fs::read_to_string(at).unwrap_or_default();
        assert!(comes(|| read().ends_with('\n')));
        read().trim().parse().unwrap()
    }

    /// As a client holds a turn: under a cred, by the shared cog. What its program leaves running
    /// ends with it, in a session of its own or not, and is not waited for.
    #[test]
    fn what_a_turn_left_running_ends_with_it() {
        if !supervises() {
            return;
        }
        let machine = Machine::new();
        let (marker, pid) = (machine.dir.join("done"), machine.dir.join("pid"));
        let map = [["theirs.json", "mine.json"].map(|one| machine.dir.join(one))];
        let script = format!(
            "{}; setsid sleep 300 & echo $! > {}; sleep 0.5",
            detaching(&marker),
            pid.display()
        );
        let mut control = machine.controlled();
        let began = Instant::now();

        let ran = control.turn(
            json!({"argv": ["/bin/sh", "-c", script], "cred": {"map": map}}),
            b"",
        );

        ran.unwrap().well();
        let pid = written(&pid);
        assert!(comes(|| !runs(pid)), "a session of its own outlived it");
        std::thread::sleep(Duration::from_secs(3).saturating_sub(began.elapsed()));
        assert!(!marker.exists(), "the job it left outlived it");
    }

    #[test]
    fn a_plain_cog_does_not_wait_for_a_job_its_program_left() {
        if !supervises() {
            return;
        }
        let dir = tempfile::tempdir().unwrap();
        let pid = dir.path().join("pid");
        let script = format!("setsid sleep 300 & echo $! > {}; sleep 0.5", pid.display());

        let status = supervising(dir.path(), &script).wait().unwrap();

        assert!(status.success());
        let pid = written(&pid);
        assert!(comes(|| !runs(pid)));
    }

    #[test]
    fn the_program_is_the_plain_cogs_own_child_as_it_would_be_unsupervised() {
        if !supervises() {
            return;
        }
        let dir = tempfile::tempdir().unwrap();
        let parent: PathBuf = dir.path().join("parent");
        let script = format!("echo $PPID > {}", parent.display());

        let mut turn = supervising(dir.path(), &script);

        assert!(turn.wait().unwrap().success());
        assert_eq!(written(&parent), turn.id() as i32);
    }

    #[test]
    fn a_turn_that_is_killed_takes_its_program_and_what_left_it() {
        if !supervises() {
            return;
        }
        let dir = tempfile::tempdir().unwrap();
        let (marker, pid) = (dir.path().join("done"), dir.path().join("pid"));
        let script = format!(
            "{}; setsid sleep 300 & echo $! > {}; wait",
            detaching(&marker),
            pid.display()
        );
        let mut turn = supervising(dir.path(), &script);
        let pid = written(&pid);
        std::thread::sleep(Duration::from_millis(500));

        turn.kill().unwrap();
        turn.wait().unwrap();

        assert!(comes(|| !runs(pid)));
        std::thread::sleep(Duration::from_secs(3));
        assert!(!marker.exists());
    }
}

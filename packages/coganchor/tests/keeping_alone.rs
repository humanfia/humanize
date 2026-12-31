//! `common/alone.rs`, which has each test executable keep to itself: every one of them has it,
//! and what one makes and starts is gone once it has ended, however that comes about.

use std::fs;
use std::io::{BufRead as _, BufReader};
use std::os::unix::fs::{MetadataExt as _, PermissionsExt as _};
use std::os::unix::process::{CommandExt as _, ExitStatusExt as _};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

#[path = "common/alone.rs"]
mod alone;

/// How the executable that [`what_the_others_run`] is run in is to end.
const STEP: &str = "HMZ_TEST_ALONE_STEP";

/// What names the directory of an executable to what is in it.
const NAMED: [&str; 4] = ["XDG_RUNTIME_DIR", "TMPDIR", "TMP", "TEMP"];

/// The tests that have no hook, and why.
const WITHOUT: [(&str, &str); 1] = [(
    "landlock_kernel.rs",
    "it runs in a virtual machine of its own, which nobody shares, and measures there what a \
     fence makes of the directories that it names itself",
)];

#[test]
fn every_test_executable_keeps_to_itself() {
    let package = Path::new(env!("CARGO_MANIFEST_DIR"));
    let has = |file: &Path, lines: &str| {
        let said = fs::read_to_string(file).unwrap();
        said.contains(&format!("\n{lines}\n"))
    };
    let mut lacking = Vec::new();
    if !has(
        &package.join("src/lib.rs"),
        "#[cfg(test)]\n#[path = \"../tests/common/alone.rs\"]\nmod alone;",
    ) {
        lacking.push("src/lib.rs".to_owned());
    }
    let mut looked_at = 0;
    for file in fs::read_dir(package.join("tests")).unwrap() {
        let file = file.unwrap().path();
        let name = file.file_name().unwrap().to_str().unwrap().to_owned();
        if !name.ends_with(".rs") {
            continue;
        }
        looked_at += 1;
        let without = WITHOUT.iter().any(|(one, _)| *one == name);
        if has(&file, "#[path = \"common/alone.rs\"]\nmod alone;") == without {
            lacking.push(format!("tests/{name}"));
        }
    }
    assert!(looked_at > WITHOUT.len(), "no test was found");
    assert!(
        lacking.is_empty(),
        "each is to take in `tests/common/alone.rs`, but for {WITHOUT:?}: {lacking:?}"
    );
    // Its own executable has none, and so may have no test.
    let main = fs::read_to_string(package.join("src/main.rs")).unwrap();
    assert!(
        !main.contains("#[test]"),
        "a test of `src/main.rs` would run without `tests/common/alone.rs`"
    );
}

/// The one directory that all of [`NAMED`] name here.
fn directory() -> PathBuf {
    let named = NAMED.map(|one| std::env::var_os(one).unwrap_or_default());
    assert!(named.iter().all(|one| *one == named[0]), "{named:?}");
    PathBuf::from(&named[0])
}

#[test]
fn an_executable_has_a_directory_of_its_own_of_a_short_path() {
    let at = directory();
    let path = at.to_str().unwrap();
    assert!(path.starts_with("/tmp/h.") && path.len() == 15, "{path}");
    let is = fs::metadata(&at).unwrap();
    assert!(is.is_dir());
    assert_eq!(is.permissions().mode() & 0o777, 0o700);
    assert_eq!(is.uid(), nix::unistd::getuid().as_raw());
}

/// Else each mirror a test makes would be recorded in the user's own state.
#[test]
fn an_executable_has_a_state_directory_of_its_own() {
    let state = std::env::var_os("XDG_STATE_HOME").unwrap_or_default();
    assert_eq!(Path::new(&state), directory().join("state"));
}

/// What the tests below run in an executable of its own: says where it is, leaves a program
/// running, and ends as [`STEP`] says. Nothing where that is not set.
#[test]
fn what_the_others_run() {
    let Ok(step) = std::env::var(STEP) else {
        return;
    };
    let at = directory();
    fs::write(at.join("left"), "").unwrap();
    // One that nothing ends where there is no `/proc` is not left there.
    let left = if cfg!(target_os = "linux") {
        let mut sleeps = Command::new("/bin/sleep");
        sleeps.arg("60").stdout(Stdio::null());
        sleeps.stderr(Stdio::null()).spawn().unwrap().id()
    } else {
        0
    };
    // On a line of its own: the harness has begun one.
    println!("\nat {left} {}", at.display());
    match &*step {
        "passes" => {}
        "fails" => panic!("as it was told to"),
        "exits" => std::process::exit(7),
        "aborts" => std::process::abort(),
        "is killed" => nix::sys::signal::raise(nix::sys::signal::Signal::SIGKILL).unwrap(),
        "waits" => std::thread::sleep(Duration::from_secs(60)),
        _ => panic!("no such step: {step}"),
    }
}

/// This executable again, to end as `step` says, beside the runtime directory `beside`.
fn again(step: &str, beside: &Path) -> Command {
    let mut again = Command::new(std::env::current_exe().unwrap());
    again
        .args(["--exact", "what_the_others_run", "--nocapture"])
        .env(STEP, step)
        .envs(NAMED.map(|one| (one, beside)))
        .stdout(Stdio::piped())
        .stderr(Stdio::null());
    // One that this executable was started to ignore, by `nohup` or in the background of a shell,
    // would be ignored there too.
    // SAFETY: async-signal-safe calls alone between the fork and the exec.
    unsafe {
        again.pre_exec(|| {
            for signal in [libc::SIGHUP, libc::SIGINT, libc::SIGTERM] {
                libc::signal(signal, libc::SIG_DFL);
            }
            Ok(())
        });
    }
    again
}

/// Whether a program still runs: one that has ended may be waited for by nobody yet.
fn runs(pid: u32) -> bool {
    fs::read_to_string(format!("/proc/{pid}/stat"))
        .is_ok_and(|said| !said.rsplit(')').next().unwrap().starts_with(" Z"))
}

/// Runs this executable by itself to end as `step` says, sending it `signal` once it is up, and
/// checks that nothing of it is left and that `status` is what is heard of it.
fn ends(step: &str, signal: Option<nix::sys::signal::Signal>, status: i32) {
    let beside = tempfile::tempdir().unwrap();
    let mut ran = again(step, beside.path())
        .env_remove(alone::KEPT)
        .spawn()
        .unwrap();
    let mut lines = BufReader::new(ran.stdout.take().unwrap()).lines();
    let told = lines
        .find_map(|line| line.unwrap().strip_prefix("at ").map(str::to_owned))
        .expect("where it is");
    let (left, at) = told.split_once(' ').unwrap();
    if let Some(signal) = signal {
        nix::sys::signal::kill(nix::unistd::Pid::from_raw(ran.id() as i32), signal).unwrap();
    }
    let since = Instant::now();
    let ended = ran.wait().unwrap();
    assert!(since.elapsed() < Duration::from_secs(30), "{step}: slowly");
    assert_eq!(ended.code(), Some(status), "{step}: {:?}", ended.signal());
    assert_ne!(Path::new(at), directory(), "{step}: not one of its own");
    assert_ne!(Path::new(at), beside.path(), "{step}: not one of its own");
    assert!(!Path::new(at).exists(), "{step}: {at} is left");
    assert!(!runs(left.parse().unwrap()), "{step}: {left} still runs");
    let made: Vec<_> = fs::read_dir(beside.path()).unwrap().collect();
    assert!(made.is_empty(), "{step}: {made:?} in what it was given");
}

#[test]
fn nothing_is_left_of_an_executable_however_it_ends() {
    ends("passes", None, 0);
    ends("fails", None, 101);
    ends("exits", None, 7);
    ends("aborts", None, 128 + libc::SIGABRT);
    ends("is killed", None, 128 + libc::SIGKILL);
}

#[test]
fn a_signal_ends_the_tests_and_leaves_nothing_of_them() {
    use nix::sys::signal::Signal::{SIGHUP, SIGINT, SIGTERM};

    for signal in [SIGHUP, SIGINT, SIGTERM] {
        ends("waits", Some(signal), 128 + signal as i32);
    }
}

#[test]
fn what_a_test_starts_stays_in_the_directory_and_leaves_it_there() {
    let ran = again("exits", &directory()).output().unwrap();
    assert_eq!(ran.status.code(), Some(7));
    let said = String::from_utf8(ran.stdout).unwrap();
    let told = said.lines().find_map(|line| line.strip_prefix("at "));
    let (left, at) = told.expect(&said).split_once(' ').unwrap();
    assert_eq!(Path::new(at), directory());
    assert!(directory().is_dir());
    // It is this executable that ends what was left, at its own end.
    if cfg!(target_os = "linux") {
        assert!(runs(left.parse().unwrap()));
    }
}

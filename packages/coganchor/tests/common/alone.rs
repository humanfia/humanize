//! Has a test executable keep to itself: before its `main` it is given a runtime directory, a
//! temporary directory and a state directory of its own, so that no test reaches the user's
//! `XDG_RUNTIME_DIR`, where the machine's controller and shared cog live, the `hmz-<uid>` that
//! stands in for it in the shared temporary directory, or the user's `XDG_STATE_HOME`, where each
//! mirror is recorded. The library takes this in for its own tests, and so does each of
//! `tests/*.rs` (`keeping_alone.rs` checks that); it holds however the executable is started.
//!
//! The directory cannot be taken away by the process that runs the tests: that may be killed, may
//! abort, or may have threads that still write there as it leaves. So the executable starts itself
//! once more, in the directory, and all that the first process does is wait for the second, end
//! what is left, and leave with its status. It starts itself rather than forks, since much of a
//! Mac's own libraries does not work in a fork. A debugger is to follow it into the second
//! process, or to be given `HMZ_TESTS_ALONE` set: then the executable runs as it is.

use std::ffi::OsString;
use std::os::unix::process::{CommandExt as _, ExitStatusExt as _};
use std::path::Path;
use std::process::{Command, ExitStatus};
use std::sync::atomic::{AtomicI32, Ordering};
use std::{env, fs, io};

/// Set for the tests and all they start, which so stay in the directory: a test that starts its
/// own executable again, as `coganchor` or for one test alone, does not get another.
pub const KEPT: &str = "HMZ_TESTS_ALONE";

/// What the loader calls before `main`, as it does a C++ program's constructors.
#[used]
#[cfg_attr(target_os = "linux", unsafe(link_section = ".init_array"))]
#[cfg_attr(
    target_vendor = "apple",
    unsafe(link_section = "__DATA,__mod_init_func,mod_init_funcs")
)]
static BEFORE_MAIN: extern "C" fn() = before_main;

extern "C" fn before_main() {
    if env::var_os(KEPT).is_some() {
        return;
    }
    let status = runs_again().unwrap_or_else(|why| {
        eprintln!("the tests got no directory of their own: {why}");
        1
    });
    // SAFETY: no thread has started, and nothing is buffered. `main` is never come to.
    unsafe { libc::_exit(status) }
}

/// The process that runs the tests, or 0 while there is none.
static TESTS: AtomicI32 = AtomicI32::new(0);
/// A signal that came before there was one.
static EARLY: AtomicI32 = AtomicI32::new(0);

/// Hands a signal on: one from a terminal reaches both processes, one sent to the first alone is
/// meant for the tests too.
extern "C" fn hands_on(signal: libc::c_int) {
    match TESTS.load(Ordering::SeqCst) {
        0 => EARLY.store(signal, Ordering::SeqCst),
        // SAFETY: `kill` may be called in a signal handler, and that process is not yet waited for.
        tests => drop(unsafe { libc::kill(tests, signal) }),
    }
}

/// Runs this executable in a new directory, and gives the status to leave with.
fn runs_again() -> io::Result<i32> {
    // A short name, in `/tmp` whatever the caller's `TMPDIR` is: a Unix socket's path is limited to
    // 103 bytes (macOS), the tests make longer paths under these directories, and a long `TMPDIR`
    // (a scratch area, a build farm's) would push them over it and change what they test. The
    // price: a test does not run under a `TMPDIR` the caller chose, so what depends on its
    // filesystem (NFS, say) is covered only with `HMZ_TESTS_ALONE` set by hand.
    let directory = nix::unistd::mkdtemp("/tmp/h.XXXXXXXX")?;
    let ended = waits_for_the_tests(&directory);
    // What a test left running is ended first: one just starting as its directories go would make
    // the `/tmp/hmz-<uid>` that every Humanize without them shares, and refuses its fences for.
    ends_what_is_left(&directory);
    if let Err(why) = fs::remove_dir_all(&directory) {
        eprintln!("{} is left: {why}", directory.display());
    }
    // As a shell says it of a program that a signal ended.
    let ended = ended?;
    Ok(ended
        .code()
        .unwrap_or_else(|| 128 + ended.signal().unwrap_or(0)))
}

fn waits_for_the_tests(directory: &Path) -> io::Result<ExitStatus> {
    for signal in [libc::SIGHUP, libc::SIGINT, libc::SIGTERM] {
        let handler = hands_on as extern "C" fn(libc::c_int) as libc::sighandler_t;
        // SAFETY: the handler only reads and writes atomics and calls `kill`.
        unsafe {
            // One that the caller has ignored, as `nohup` does, stays so for the tests too.
            if libc::signal(signal, handler) == libc::SIG_IGN {
                libc::signal(signal, libc::SIG_IGN);
            }
        }
    }
    let mut args = arguments()?.into_iter();
    // Without them every test would run, whichever was asked for.
    let name = args
        .next()
        .ok_or_else(|| io::Error::other("it cannot tell its own arguments"))?;
    let mut tests = Command::new(env::current_exe()?)
        .arg0(name)
        .args(args)
        .env(KEPT, directory)
        .envs(["XDG_RUNTIME_DIR", "TMPDIR", "TMP", "TEMP"].map(|one| (one, directory)))
        .env("XDG_STATE_HOME", directory.join("state"))
        .spawn()?;
    let pid = tests.id();
    TESTS.store(pid as i32, Ordering::SeqCst);
    match EARLY.load(Ordering::SeqCst) {
        0 => {}
        early => hands_on(early),
    }
    // Its number is its own until it is waited for, which is once no signal goes to it any more.
    // SAFETY: an all-zero siginfo_t is valid to fill, and is alive for the call.
    while unsafe {
        let mut said: libc::siginfo_t = std::mem::zeroed();
        libc::waitid(libc::P_PID, pid, &mut said, libc::WEXITED | libc::WNOWAIT)
    } == -1
        && io::Error::last_os_error().kind() == io::ErrorKind::Interrupted
    {}
    TESTS.store(0, Ordering::SeqCst);
    tests.wait()
}

/// What this executable was started with, which before `main` the standard library knows with glibc
/// but not with musl.
#[cfg(target_os = "linux")]
fn arguments() -> io::Result<Vec<OsString>> {
    use std::os::unix::ffi::OsStringExt as _;

    let said = fs::read("/proc/self/cmdline")?;
    let said = said.strip_suffix(b"\0").unwrap_or(&said);
    let each = said.split(|byte| *byte == 0);
    Ok(each.map(|one| OsString::from_vec(one.to_vec())).collect())
}

#[cfg(not(target_os = "linux"))]
fn arguments() -> io::Result<Vec<OsString>> {
    Ok(env::args_os().collect())
}

/// Ends every process that was started with the directory in its environment, and those they start
/// meanwhile. One that is just becoming another program shows none, so there are none only once
/// there were none twice.
#[cfg(target_os = "linux")]
fn ends_what_is_left(directory: &Path) {
    use std::os::unix::ffi::OsStrExt as _;
    use std::time::{Duration, Instant};

    let named = directory.as_os_str().as_bytes();
    let until = Instant::now() + Duration::from_secs(5);
    let mut none = 0;
    while none < 2 && Instant::now() < until {
        none += 1;
        for process in fs::read_dir("/proc").into_iter().flatten().flatten() {
            let pid = process
                .file_name()
                .to_str()
                .and_then(|pid| pid.parse().ok());
            // That of one which has ended is empty, and another user's is not told.
            let given = fs::read(process.path().join("environ")).unwrap_or_default();
            if let Some(pid) = pid
                && given.windows(named.len()).any(|one| one == named)
            {
                none = 0;
                // SAFETY: a plain system call.
                unsafe { libc::kill(pid, libc::SIGKILL) };
            }
        }
        std::thread::sleep(Duration::from_millis(5));
    }
}

/// A Mac has no `/proc` that tells which they are.
#[cfg(not(target_os = "linux"))]
fn ends_what_is_left(_directory: &Path) {}

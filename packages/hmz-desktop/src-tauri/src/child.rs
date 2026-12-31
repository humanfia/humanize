//! Every process the app starts -- a pipe's `hmz-connector stdio`, `ssh`, `wsl.exe`,
//! what puts programs somewhere -- kept until it is done, so that quitting stops each one still
//! going, wherever starting had got to, and starts no more.

use std::io;
#[cfg(unix)]
use std::os::unix::process::CommandExt;
use std::process::{Command, ExitStatus};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use shared_child::SharedChild;
#[cfg(unix)]
use shared_child::unix::SharedChildExt;

use crate::lock;

/// How long a child may take to stop once interrupted, before it is killed.
pub const STOPPING: Duration = Duration::from_secs(3);

/// How long what a child wrote is waited for once it is gone, or has said its last: what a login
/// profile started may hold its output open for as long as that runs.
pub const LINGERING: Duration = Duration::from_secs(1);

/// The children going, and whether the app is quitting.
static GOING: Mutex<Vec<Arc<SharedChild>>> = Mutex::new(Vec::new());
static QUITTING: AtomicBool = AtomicBool::new(false);

/// The pid in WSL of a child `wsl.exe` runs and the distribution it is one of, by the
/// pid of that `wsl.exe`: killing `wsl.exe` leaves what ignores the hangup it sends going.
static INSIDE: Mutex<Vec<(u32, Option<String>, u32)>> = Mutex::new(Vec::new());

/// Tells the pid in WSL, where `said` is one, of what the `wsl.exe` with pid `wsl` runs in
/// `distro`, to kill it there should it not stop.
pub fn inside(wsl: u32, distro: Option<&str>, said: &str) -> bool {
    let Ok(pid) = said.trim().parse() else {
        return false;
    };
    lock(&INSIDE).push((wsl, distro.map(ToOwned::to_owned), pid));
    true
}

/// A child the app keeps: dropped from what quitting stops once it is dropped itself.
pub struct Child(Arc<SharedChild>);

impl std::ops::Deref for Child {
    type Target = SharedChild;
    fn deref(&self) -> &SharedChild {
        &self.0
    }
}

impl Drop for Child {
    fn drop(&mut self) {
        lock(&GOING).retain(|going| !Arc::ptr_eq(going, &self.0));
        lock(&INSIDE).retain(|(id, ..)| *id != self.0.id());
    }
}

/// Starts a command, with the signals that stop it as they are by default, and keeps it until it
/// is dropped; none once the app is quitting.
pub fn spawn(command: &mut Command) -> io::Result<Child> {
    // A signal ignored is ignored in a child too, and `hmz-connector stdio` keeps one it was handed ignored --
    // so an app started where Ctrl+C is ignored, as from a script's background job, would have
    // Quit kill it rather than stop it.
    // SAFETY: `signal` is async-signal-safe, which is all that may run between fork and exec.
    #[cfg(unix)]
    unsafe {
        command.pre_exec(|| {
            for signal in [libc::SIGINT, libc::SIGTERM, libc::SIGHUP] {
                libc::signal(signal, libc::SIG_DFL);
            }
            Ok(())
        });
    }
    // Held while it is spawned, so that a quit in between waits for it and then stops it.
    let mut going = lock(&GOING);
    if QUITTING.load(Ordering::SeqCst) {
        return Err(io::Error::new(
            io::ErrorKind::Interrupted,
            "the app is quitting",
        ));
    }
    let child = Arc::new(SharedChild::spawn(command)?);
    going.push(child.clone());
    Ok(Child(child))
}

/// Interrupts a child, as Ctrl+C would -- on Windows, which has no Ctrl+C to send, closes its
/// stdin, which ends `hmz-connector stdio` -- and kills it if it has not stopped in time. Reaped
/// either way. One started in a process group of its own is stopped with all of that group.
pub fn ended(child: &SharedChild) -> Option<ExitStatus> {
    #[cfg(unix)]
    signalled(child, libc::SIGINT);
    #[cfg(windows)]
    drop(child.take_stdin());
    if let Ok(Some(status)) = child.wait_timeout(STOPPING) {
        return Some(status);
    }
    log::warn!(
        "{} did not stop in {} s; killing it",
        child.id(),
        STOPPING.as_secs()
    );
    killed_inside(child);
    #[cfg(unix)]
    signalled(child, libc::SIGKILL);
    #[cfg(windows)]
    let _ = child.kill();
    child.wait().ok()
}

/// Sends a signal to a child still going, and to its process group where it leads one.
#[cfg(unix)]
fn signalled(child: &SharedChild, signal: libc::c_int) {
    let Ok(pid) = libc::pid_t::try_from(child.id()) else {
        return;
    };
    // SAFETY: neither touches memory; the pid is the child's until it is reaped.
    let group = matches!(child.try_wait(), Ok(None)) && unsafe { libc::getpgid(pid) } == pid;
    if group {
        unsafe { libc::kill(-pid, signal) };
    } else {
        let _ = child.send_signal(signal);
    }
}

/// Kills what a `wsl.exe` runs, in WSL, where its pid there was told; not waiting longer than
/// stopping may take, should WSL itself not answer.
fn killed_inside(child: &SharedChild) {
    use std::process::Stdio;
    let inside = lock(&INSIDE)
        .iter()
        .find(|(id, ..)| *id == child.id())
        .cloned();
    let Some((_, distro, pid)) = inside else {
        return;
    };
    let mut command = crate::wsl::command_in(distro.as_deref(), "/bin/sh", None);
    command
        .args(["-c", r#"kill -KILL "$0""#, &pid.to_string()])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    let killing = SharedChild::spawn(&mut command);
    let killed = killing
        .as_ref()
        .map(|killing| killing.wait_timeout(STOPPING));
    if !matches!(killed, Ok(Ok(Some(status))) if status.success()) {
        log::warn!("{pid} in WSL could not be killed");
        if let Ok(killing) = killing {
            let _ = killing.kill();
            let _ = killing.wait();
        }
    }
}

/// Stops every child still going, and starts none from now on: the app is quitting.
pub fn quit() {
    let going: Vec<_> = {
        let mut going = lock(&GOING);
        QUITTING.store(true, Ordering::SeqCst);
        going.drain(..).collect()
    };
    for child in going {
        ended(&child);
    }
}

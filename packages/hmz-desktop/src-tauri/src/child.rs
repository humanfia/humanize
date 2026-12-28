//! Every process the app starts -- a pipe's `hmz connector stdio`, `ssh`, `wsl.exe` or
//! uv, `hmz --version` -- kept until it is done, so that quitting stops each one still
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

/// The children going, and whether the app is quitting.
static GOING: Mutex<Vec<Arc<SharedChild>>> = Mutex::new(Vec::new());
static QUITTING: AtomicBool = AtomicBool::new(false);

/// On Windows, the pid in WSL of a child `wsl.exe` runs, by the pid of that `wsl.exe`: killing
/// `wsl.exe` leaves what ignores the hangup it sends going.
#[cfg(windows)]
static INSIDE: Mutex<Vec<(u32, u32)>> = Mutex::new(Vec::new());

/// Tells the pid in WSL of what the `wsl.exe` with pid `wsl` runs, to kill it there should it
/// not stop.
#[cfg(windows)]
pub fn inside(wsl: u32, pid: u32) {
    lock(&INSIDE).push((wsl, pid));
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
        #[cfg(windows)]
        lock(&INSIDE).retain(|&(id, _)| id != self.0.id());
    }
}

/// Starts a command, with the signals that stop it as they are by default, and keeps it until it
/// is dropped; none once the app is quitting.
pub fn spawn(command: &mut Command) -> io::Result<Child> {
    // A signal ignored is ignored in a child too, and `hmz connector stdio` keeps one it was handed ignored --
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
/// stdin, which ends `hmz connector stdio` -- and kills it if it has not stopped in time. Reaped
/// either way.
pub fn ended(child: &SharedChild) -> Option<ExitStatus> {
    #[cfg(unix)]
    let _ = child.send_signal(libc::SIGINT);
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
    #[cfg(windows)]
    killed_inside(child);
    let _ = child.kill();
    child.wait().ok()
}

/// Kills what a `wsl.exe` runs, in WSL, where its pid there was told; not waiting longer than
/// stopping may take, should WSL itself not answer.
#[cfg(windows)]
fn killed_inside(child: &SharedChild) {
    use std::process::Stdio;
    let Some(&(_, pid)) = lock(&INSIDE).iter().find(|&&(id, _)| id == child.id()) else {
        return;
    };
    let mut command = crate::wsl::command("/bin/sh", None);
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

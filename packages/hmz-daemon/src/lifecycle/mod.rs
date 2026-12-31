//! The daemon's own life: the signals it answers, when it goes, what it logs and keeps,
//! and what it reports of a crash.

#[cfg(target_vendor = "apple")]
mod apart;
pub mod groups;
mod idle;
mod log;
mod release;
pub mod signals;
pub mod systemd;
pub mod telemetry;
#[cfg(target_vendor = "apple")]
mod unreaped;

use std::fs::{File, OpenOptions};
use std::io;
use std::os::fd::AsRawFd;
use std::os::unix::fs::OpenOptionsExt;
use std::path::PathBuf;
use std::time::Duration;

use nix::sys::stat::{UtimensatFlags, utimensat};
use nix::sys::time::TimeSpec;

#[cfg(target_vendor = "apple")]
pub use apart::apart;
pub use idle::Idle;
pub use log::{Log, adds, logs};
pub use release::{later, later_installed, of_an_index};
#[cfg(target_vendor = "apple")]
pub use unreaped::{began, unreaped};

use crate::places::Places;

/// Has a program be given no more of this process than what is said to be its own: so it is as it
/// stands, every descriptor here being made to stay with this process.
#[cfg(not(target_vendor = "apple"))]
pub fn apart(_command: &mut std::process::Command) {}

/// How often the daemon's own files are marked as used, which no cleaner of old files then takes.
const RETOUCH: Duration = Duration::from_secs(3600);

/// Keeps this process and every one it starts from leaving a core file, which would hold the
/// secrets it does. One byte rather than none: a crash collector the system pipes a core to is
/// started all the same under a limit of zero.
pub fn leaves_no_core() {
    let mut now = libc::rlimit {
        rlim_cur: 0,
        rlim_max: 0,
    };
    // SAFETY: plain system calls on a struct of this frame.
    unsafe {
        if libc::getrlimit(libc::RLIMIT_CORE, &raw mut now) == 0 {
            let most = now.rlim_max.min(1);
            let most = libc::rlimit {
                rlim_cur: most,
                rlim_max: most,
            };
            libc::setrlimit(libc::RLIMIT_CORE, &raw const most);
        }
    }
}

/// Has what this process writes from now on appended to `daemon.log`, and nothing read.
pub fn writes_to_log(places: &Places) -> io::Result<()> {
    let log = OpenOptions::new()
        .create(true)
        .append(true)
        .mode(0o600)
        .open(places.daemon_log())?;
    let nothing = File::open("/dev/null")?;
    for (from, to) in [(&nothing, 0), (&log, 1), (&log, 2)] {
        // SAFETY: a plain system call, of a descriptor open here onto a standard one.
        if unsafe { libc::dup2(from.as_raw_fd(), to) } < 0 {
            return Err(io::Error::last_os_error());
        }
    }
    Ok(())
}

/// Marks the daemon's own files as used, for as long as it runs.
pub async fn retouches(files: Vec<PathBuf>) {
    loop {
        tokio::time::sleep(RETOUCH).await;
        for one in &files {
            let now = TimeSpec::UTIME_NOW;
            let _ = utimensat(
                nix::fcntl::AT_FDCWD,
                one,
                &now,
                &now,
                UtimensatFlags::NoFollowSymlink,
            );
        }
    }
}

#[cfg(test)]
mod tests {
    use std::time::SystemTime;

    use super::*;

    #[tokio::test(start_paused = true)]
    async fn its_files_are_marked_every_hour() {
        let root = tempfile::tempdir().unwrap();
        let at = root.path().join("daemon.lock");
        let file = File::create(&at).unwrap();
        let used = || at.metadata().unwrap().modified().unwrap();
        let files = vec![root.path().join("not there"), at.clone()];
        tokio::spawn(retouches(files));
        for _ in 0..2 {
            file.set_modified(SystemTime::UNIX_EPOCH).unwrap();
            tokio::time::sleep(RETOUCH - Duration::from_secs(1)).await;
            assert_eq!(used(), SystemTime::UNIX_EPOCH);
            tokio::time::sleep(Duration::from_secs(1) + Duration::from_millis(1)).await;
            assert!(used() > SystemTime::UNIX_EPOCH);
        }
    }
}

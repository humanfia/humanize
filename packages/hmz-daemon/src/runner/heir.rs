//! Who goes on keeping what the processes a runner started print, once the runner is gone.
//!
//! They print to a pipe the runner reads, which has each piece in the log of the run it holds
//! then. A driver outlives a runner that was killed, for as long as it takes down what it opened,
//! and would fail as it printed. So a process of its own reads the pipe on from there, to the last
//! of them.

use std::ffi::{CStr, c_void};
use std::io::{self, PipeReader, PipeWriter, Write};
use std::os::fd::{AsRawFd, RawFd};
use std::os::unix::ffi::OsStrExt;
use std::path::PathBuf;
use std::sync::Mutex;

use crate::session::lock;
use crate::trace::own::{self, Own};

/// The longest path that can be opened, the zero after it counted.
const LONGEST: usize = libc::PATH_MAX as usize;

/// The process that reads what a runner no longer does. It ends once nobody can print any more.
pub struct Heir {
    told: Mutex<Told>,
    /// What tells it from the programs of a run.
    #[cfg_attr(
        not(test),
        expect(dead_code, reason = "it is among them until this is dropped")
    )]
    own: Own,
}

/// The log it was told of last, and where it is told.
struct Told {
    log: PathBuf,
    to: PipeWriter,
}

impl Heir {
    /// Starts it. `printed` is what it reads on from once this process has ended.
    pub fn of(printed: &PipeReader) -> io::Result<Self> {
        let (told, to) = io::pipe()?;
        let (printed, told) = (printed.as_raw_fd(), told.as_raw_fd());
        // SAFETY: the sets are filled in before they are read. The child calls only what may be
        // called between the fork of a process with threads and an exec, allocates nothing, and
        // never returns; no signal reaches it while this process's handlers are still its own.
        let forked = unsafe {
            let mut all = std::mem::zeroed();
            let mut held = std::mem::zeroed();
            libc::sigfillset(&mut all);
            libc::pthread_sigmask(libc::SIG_SETMASK, &all, &mut held);
            let forked = libc::fork();
            if forked == 0 {
                inherits(printed, told);
            }
            let why = io::Error::last_os_error();
            libc::pthread_sigmask(libc::SIG_SETMASK, &held, std::ptr::null_mut());
            if forked < 0 { Err(why) } else { Ok(forked) }
        };
        let log = PathBuf::new();
        forked.map(|pid| Self {
            told: Mutex::new(Told { log, to }),
            own: own::counts(pid),
        })
    }

    /// Tells it which log is written to from here on, and gives that. `log` is asked here, so that
    /// of two that tell it at once the later one's is the later answer.
    pub fn tells(&self, log: impl FnOnce() -> PathBuf) -> PathBuf {
        let mut told = lock(&self.told);
        let log = log();
        if told.log != log {
            told.log.clone_from(&log);
            let mut said = log.as_os_str().as_bytes().to_vec();
            said.push(0);
            // One that is gone is no reason for this process to stop.
            if said.len() <= LONGEST {
                let _ = told.to.write_all(&said);
            }
        }
        log
    }
}

/// What the process is: it waits until its parent has ended, taking in what it is told meanwhile,
/// and then keeps what is printed.
unsafe fn inherits(printed: RawFd, told: RawFd) -> ! {
    // SAFETY: plain system calls on memory of this function's own. Nothing here may allocate or
    // panic: another thread may have held the lock of the allocator as this process was made.
    unsafe {
        // What is sent to the runner's group is not meant for it.
        libc::setsid();
        for signal in 1..32 {
            libc::signal(signal, libc::SIG_DFL);
        }
        let mut none = std::mem::zeroed();
        libc::sigemptyset(&mut none);
        libc::pthread_sigmask(libc::SIG_SETMASK, &none, std::ptr::null_mut());
        libc::chdir(c"/".as_ptr());
        // All else would be held open for as long: the runner's record, and the very ends of the
        // two pipes whose closing it waits for.
        closes_but(printed.min(told), printed.max(told));

        let mut last = [0u8; LONGEST];
        let mut said = [0u8; LONGEST];
        let mut length = 0;
        let mut some = [0u8; LONGEST];
        while let Some(read) = reads(told, &mut some) {
            for &one in some.iter().take(read) {
                if let Some(at) = said.get_mut(length) {
                    *at = one;
                    length += 1;
                }
                if one == 0 {
                    last = said;
                    length = 0;
                }
            }
        }
        let mut some = [0u8; 1 << 16];
        while let Some(read) = reads(printed, &mut some) {
            if let (Ok(log), Some(piece)) = (CStr::from_bytes_until_nul(&last), some.get(..read)) {
                appends(log, piece);
            }
        }
        libc::_exit(0)
    }
}

/// Closes every descriptor but two.
unsafe fn closes_but(first: RawFd, second: RawFd) {
    // SAFETY: plain system calls, in a process that uses no other descriptor.
    unsafe {
        #[cfg(target_os = "linux")]
        {
            let closes = |from: RawFd, to: RawFd| {
                from > to || libc::syscall(libc::SYS_close_range, from, to, 0) == 0
            };
            if closes(0, first - 1)
                && closes(first + 1, second - 1)
                && closes(second + 1, RawFd::MAX)
            {
                return;
            }
        }
        let most = libc::sysconf(libc::_SC_OPEN_MAX).clamp(1024, 1 << 20) as RawFd;
        for one in (0..most).filter(|one| *one != first && *one != second) {
            libc::close(one);
        }
    }
}

/// How much was read, or nothing once there is no more to come.
unsafe fn reads(from: RawFd, some: &mut [u8]) -> Option<usize> {
    loop {
        // SAFETY: as much as there is room for.
        let read = unsafe { libc::read(from, some.as_mut_ptr().cast::<c_void>(), some.len()) };
        match usize::try_from(read) {
            Ok(0) => return None,
            Ok(read) => return Some(read),
            Err(_) if interrupted() => {}
            Err(_) => return None,
        }
    }
}

/// Adds a piece to a log, which is made where there is none. What cannot be written is lost.
unsafe fn appends(log: &CStr, mut piece: &[u8]) {
    let how = libc::O_WRONLY | libc::O_APPEND | libc::O_CREAT | libc::O_CLOEXEC;
    // SAFETY: a path that ends, and as much as the piece has.
    unsafe {
        let to = libc::open(log.as_ptr(), how, 0o600);
        if to < 0 {
            return;
        }
        while !piece.is_empty() {
            let wrote = libc::write(to, piece.as_ptr().cast::<c_void>(), piece.len());
            match usize::try_from(wrote) {
                Ok(wrote) => piece = piece.get(wrote..).unwrap_or_default(),
                Err(_) if interrupted() => {}
                Err(_) => break,
            }
        }
        libc::close(to);
    }
}

fn interrupted() -> bool {
    io::Error::last_os_error().raw_os_error() == Some(libc::EINTR)
}

#[cfg(test)]
mod tests {
    use std::path::Path;
    use std::time::{Duration, Instant};

    use super::*;

    /// REQ-DAEMON-026: what is printed once a runner is gone is in the log it wrote to last, whose
    /// directory may have come since; the process that writes it ends with the last who could
    /// print, and is no program of the run.
    #[test]
    fn what_is_printed_after_the_runner_is_kept() {
        let at = tempfile::tempdir().unwrap();
        let (printed, mut prints) = io::pipe().unwrap();
        let heir = Heir::of(&printed).unwrap();
        let pid = heir.own.pid();
        assert!(own::roots().started.contains(&pid));
        let [first, last] = ["first", "last"].map(|one| at.path().join(one).join("host.log"));
        for log in [&first, &last] {
            assert_eq!(heir.tells(|| log.clone()), *log);
            std::fs::create_dir(log.parent().unwrap()).unwrap();
        }
        // As the runner's end closes both of its own.
        drop((heir, printed));
        prints.write_all(b"one\n").unwrap();
        prints.write_all(b"two\n").unwrap();
        drop(prints);
        let said = |log: &Path| std::fs::read_to_string(log).unwrap_or_default();
        let until = Instant::now() + Duration::from_secs(20);
        while said(&last) != "one\ntwo\n" {
            assert!(Instant::now() < until, "{:?}", said(&last));
            std::thread::sleep(Duration::from_millis(10));
        }
        assert!(!first.exists());
        let mut how = 0;
        // SAFETY: a plain system call on a child of this process that nobody else waits for.
        while unsafe { libc::waitpid(pid, &mut how, libc::WNOHANG) } != pid {
            assert!(Instant::now() < until, "it stays");
            std::thread::sleep(Duration::from_millis(10));
        }
        assert!(libc::WIFEXITED(how) && libc::WEXITSTATUS(how) == 0, "{how}");
    }
}

//! Where a program runs: its streams, terminal, environment and working directory, and who
//! is told its pid.
//!
//! A program run by `coganchor cog --plain` or `internal fence` has this process's own
//! ([`Seat::own`]): the process stands for the program, passing on the signals meant for it
//! and collecting every orphan as it goes. A turn of the shared cog has a seat of its own
//! ([`Seat::turn`]): its program is a child of the turn's thread alone, in a process group (or,
//! on a terminal, a session) of its own, waited for by its pid and nothing else, while the
//! cog's other turns run beside it.
//!
//! What the cog itself reads of an environment and a working directory while it sets a turn
//! up -- where `~` is, what `PATH` finds, a relative path in a fence -- is the turn's, held for
//! the thread doing so ([`hold`], [`var_os`], [`current_dir`]). And descriptors a turn makes
//! without close-on-exec in the same call are made apart from any fork ([`making`],
//! [`forking`]), so that no program another turn starts meanwhile holds one.

use std::cell::RefCell;
use std::ffi::{CString, OsStr, OsString};
use std::io;
use std::os::fd::{BorrowedFd, RawFd};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::process::CommandExt;
use std::path::PathBuf;
use std::process::Command;
use std::sync::atomic::{AtomicBool, AtomicI32, Ordering};
use std::sync::{Arc, Mutex, RwLock, RwLockReadGuard, RwLockWriteGuard};

/// A program's pid once it is forked, and what it was asked before it was: the signals sent
/// to it, which it is then sent, and whether it was ended, which it then is.
#[derive(Debug, Default)]
pub struct Started {
    pid: AtomicI32,
    /// The forked group leader, kept after waiting for it. Under bubblewrap this
    /// is the monitor, and `pid` is the relay's PID in the same outer namespace.
    told: AtomicI32,
    /// Signals sent before it was forked; locked while it is told.
    pending: Mutex<Vec<i32>>,
    ended: AtomicBool,
}

impl Started {
    pub fn new() -> Arc<Started> {
        Arc::new(Started::default())
    }

    /// Its pid: 0 before it is forked, or once it has been waited for.
    pub fn pid(&self) -> i32 {
        self.pid.load(Ordering::SeqCst).max(0)
    }

    /// The pid it was forked as, if it was: kept once it has been waited for.
    pub fn told(&self) -> i32 {
        self.told.load(Ordering::SeqCst)
    }

    /// Whether it was ended, forked or not.
    pub fn is_ended(&self) -> bool {
        self.ended.load(Ordering::SeqCst)
    }

    /// The program is `pid`: sent what it was sent before, and killed if it was ended.
    pub fn tell(&self, pid: i32) {
        self.tell_in_group(pid, pid);
    }

    /// Publish the group only once the program that handles its signals is in it.
    pub(crate) fn tell_in_group(&self, pid: i32, group: i32) {
        let pending = {
            let mut pending = self.pending.lock().unwrap_or_else(|e| e.into_inner());
            self.pid.store(pid, Ordering::SeqCst);
            self.told.store(group, Ordering::SeqCst);
            std::mem::take(&mut *pending)
        };
        for signal in pending {
            send(group, pid, signal);
        }
        if self.is_ended() {
            send(group, pid, libc::SIGKILL);
        }
    }

    /// Send to the program's group, keeping the signal until the program is ready.
    pub fn signal(&self, signal: i32) {
        let pid = {
            let mut pending = self.pending.lock().unwrap_or_else(|e| e.into_inner());
            let pid = self.pid.load(Ordering::SeqCst);
            if pid == 0 {
                pending.push(signal);
            }
            pid
        };
        if pid > 0 {
            send(self.told(), pid, signal);
        }
    }

    /// Ends the program, now or as soon as it is forked.
    pub fn end(&self) {
        self.ended.store(true, Ordering::SeqCst);
        self.signal(libc::SIGKILL);
    }

    /// The program has been waited for: its pid may be another's from now on.
    pub fn reaped(&self) {
        let _pending = self.pending.lock().unwrap_or_else(|e| e.into_inner());
        self.pid.store(-1, Ordering::SeqCst);
    }
}

/// Signal the whole group where it exists, otherwise the program alone.
fn send(group: i32, pid: i32, signal: i32) {
    // SAFETY: kill with integer arguments.
    unsafe {
        if libc::kill(-group, signal) != 0 {
            libc::kill(pid, signal);
        }
    }
}

/// The environment and working directory held for this thread, while a turn is set up on it.
type Held = (Option<Vec<(OsString, OsString)>>, Option<PathBuf>);

thread_local! {
    static HELD: RefCell<Held> = const { RefCell::new((None, None)) };
}

/// Holds `env` and `cwd`, where given, as this thread's environment and working directory for
/// [`var_os`], [`vars_os`] and [`current_dir`], until what this returns is dropped.
pub fn hold(env: Option<Vec<(OsString, OsString)>>, cwd: Option<PathBuf>) -> Holding {
    let was = HELD.with(|held| held.replace((env, cwd)));
    Holding(Some(was))
}

/// An environment and working directory held for this thread.
pub struct Holding(Option<Held>);

impl Drop for Holding {
    fn drop(&mut self) {
        if let Some(was) = self.0.take() {
            HELD.with(|held| held.replace(was));
        }
    }
}

/// A variable of the environment held for this thread, or of this process's.
pub fn var_os(name: impl AsRef<OsStr>) -> Option<OsString> {
    let name = name.as_ref();
    HELD.with(|held| match &held.borrow().0 {
        Some(env) => env
            .iter()
            .find(|(one, _)| one == name)
            .map(|(_, value)| value.clone()),
        None => std::env::var_os(name),
    })
}

/// The environment held for this thread, or this process's.
pub fn vars_os() -> Vec<(OsString, OsString)> {
    HELD.with(|held| match &held.borrow().0 {
        Some(env) => env.clone(),
        None => std::env::vars_os().collect(),
    })
}

/// The working directory held for this thread, or this process's.
pub fn current_dir() -> io::Result<PathBuf> {
    HELD.with(|held| match &held.borrow().1 {
        Some(cwd) => Ok(cwd.clone()),
        None => std::env::current_dir(),
    })
}

/// Descriptors being made, and forks: never both at once.
static FDS: RwLock<()> = RwLock::new(());

/// Held while descriptors are made and then marked close-on-exec in a call of their own.
pub fn making() -> RwLockReadGuard<'static, ()> {
    FDS.read().unwrap_or_else(|e| e.into_inner())
}

/// Held while a turn's program is forked.
pub fn forking() -> RwLockWriteGuard<'static, ()> {
    FDS.write().unwrap_or_else(|e| e.into_inner())
}

/// Where a program runs.
#[derive(Clone, Debug, Default)]
pub struct Seat {
    /// Its standard input, output and error, where they are not this process's own.
    pub stdio: Option<[RawFd; 3]>,
    /// Whether those are a terminal, which it then takes as its controlling one.
    pub terminal: bool,
    /// Its whole environment, where it is not this process's.
    pub env: Option<Vec<(OsString, OsString)>>,
    /// Where it starts, where not where this process is.
    pub cwd: Option<PathBuf>,
    /// Told its pid once it is forked.
    pub started: Option<Arc<Started>>,
    /// The socket its turn's callbacks are served on, where it has one, as allocated for it:
    /// the one socket beneath the machine directory a fence on a Mac lets it connect to.
    pub callback: Option<crate::transport::road::Allocated>,
}

impl Seat {
    /// This process's own streams, environment and directory: the process stands for the
    /// program.
    pub fn own() -> Seat {
        Seat::default()
    }

    /// A turn's: streams `stdio` (a terminal where `terminal`), environment `env` and
    /// directory `cwd` where given, its pid told to `started`.
    pub fn turn(
        stdio: [RawFd; 3],
        terminal: bool,
        env: Option<Vec<(OsString, OsString)>>,
        cwd: Option<PathBuf>,
        started: Arc<Started>,
    ) -> Seat {
        Seat {
            stdio: Some(stdio),
            terminal,
            env,
            cwd,
            started: Some(started),
            callback: None,
        }
    }

    /// Whether this process stands for the program: it has this process's own streams.
    pub fn alone(&self) -> bool {
        self.stdio.is_none()
    }

    /// The environment it is given: its own, or this process's.
    pub fn environ(&self) -> Vec<(OsString, OsString)> {
        self.env
            .clone()
            .unwrap_or_else(|| std::env::vars_os().collect())
    }

    /// Tells whoever waits for it that the program is `pid`.
    pub fn tell(&self, pid: i32) {
        if let Some(started) = &self.started {
            started.tell(pid);
        }
    }

    /// Says the program has been waited for.
    pub fn reaped(&self) {
        if let Some(started) = &self.started {
            started.reaped();
        }
    }

    /// Sets `command` in this seat: its streams, directory, and -- for a turn's -- a process
    /// group or session of its own. Its environment is the caller's to set.
    pub fn seat(&self, command: &mut Command) -> io::Result<()> {
        if let Some(cwd) = &self.cwd {
            command.current_dir(cwd);
        }
        let Some(fds) = self.stdio else {
            return Ok(());
        };
        let copied = |fd: RawFd| -> io::Result<std::process::Stdio> {
            // SAFETY: the descriptor is the seat's, open while the program is started.
            let borrowed = unsafe { BorrowedFd::borrow_raw(fd) };
            Ok(std::process::Stdio::from(borrowed.try_clone_to_owned()?))
        };
        command
            .stdin(copied(fds[0])?)
            .stdout(copied(fds[1])?)
            .stderr(copied(fds[2])?);
        if self.terminal {
            // SAFETY: setsid and ioctl are async-signal-safe.
            unsafe {
                command.pre_exec(|| {
                    if libc::setsid() < 0 {
                        return Err(io::Error::last_os_error());
                    }
                    if libc::ioctl(0, libc::TIOCSCTTY as _, 0) < 0 {
                        return Err(io::Error::last_os_error());
                    }
                    Ok(())
                });
            }
        } else {
            command.process_group(0);
        }
        Ok(())
    }

    /// What a forked child needs to take this seat, made before the fork.
    pub fn prepared(&self) -> io::Result<Prepared> {
        let cwd = match &self.cwd {
            Some(cwd) => Some(
                CString::new(cwd.as_os_str().as_bytes())
                    .map_err(|_| io::Error::from_raw_os_error(libc::EINVAL))?,
            ),
            None => None,
        };
        Ok(Prepared {
            stdio: self.stdio,
            terminal: self.terminal,
            cwd,
        })
    }

    /// Waits for the program `pid` to end and returns its raw wait status, by its pid alone:
    /// what another turn started is never taken.
    pub fn waited_raw(&self, pid: libc::pid_t) -> io::Result<i32> {
        loop {
            let mut status = 0;
            // SAFETY: `status` is a valid out-pointer.
            let done = unsafe { libc::waitpid(pid, &mut status, 0) };
            if done == pid {
                self.reaped();
                return Ok(status);
            }
            let error = io::Error::last_os_error();
            if error.kind() != io::ErrorKind::Interrupted {
                return Err(error);
            }
        }
    }
}

/// A seat as a forked child takes it, with nothing left to allocate.
pub struct Prepared {
    stdio: Option<[RawFd; 3]>,
    terminal: bool,
    cwd: Option<CString>,
}

impl Prepared {
    /// Takes the seat in a forked child: its streams on 0, 1 and 2, a session with the
    /// terminal as its controlling one or a process group of its own, and its directory.
    /// Raw system calls alone, as a child of a process with threads must.
    pub fn take(&self) -> Result<(), &'static str> {
        // SAFETY: async-signal-safe calls on descriptors and a path made before the fork.
        unsafe {
            if let Some(fds) = self.stdio {
                // Each moved above 2 first, so that one landing on another's place is not
                // closed under it.
                let mut high = [0; 3];
                for (at, fd) in fds.iter().enumerate() {
                    high[at] = libc::fcntl(*fd, libc::F_DUPFD_CLOEXEC, 3);
                    if high[at] < 0 {
                        return Err("cannot take its streams");
                    }
                }
                for (at, fd) in high.iter().enumerate() {
                    if libc::dup2(*fd, at as libc::c_int) < 0 {
                        return Err("cannot take its streams");
                    }
                }
                if self.terminal {
                    if libc::setsid() < 0 || libc::ioctl(0, libc::TIOCSCTTY as _, 0) < 0 {
                        return Err("cannot take its terminal");
                    }
                } else if libc::setpgid(0, 0) < 0 {
                    return Err("cannot take a process group of its own");
                }
            }
            if let Some(cwd) = &self.cwd
                && libc::chdir(cwd.as_ptr()) < 0
            {
                return Err("cannot start in its directory");
            }
        }
        Ok(())
    }
}

/// `{exit_code}` or `{signal}`, as a raw wait status says a program ended.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Ended {
    Code(i32),
    Signal(i32),
}

impl Ended {
    /// What a raw wait status says.
    pub fn of_raw(status: i32) -> Ended {
        if libc::WIFSIGNALED(status) {
            Ended::Signal(libc::WTERMSIG(status))
        } else if libc::WIFEXITED(status) {
            Ended::Code(libc::WEXITSTATUS(status))
        } else {
            Ended::Code(crate::exit::FAILED)
        }
    }

    /// The status a shell reports for it: the code, or 128 plus the signal.
    pub fn status(self) -> i32 {
        match self {
            Ended::Code(code) => code,
            Ended::Signal(signal) => 128 + signal,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_turns_program_is_seated_and_waited_for_alone() {
        let dir = tempfile::tempdir().unwrap();
        let out = dir.path().join("out");
        let file = std::fs::File::create(&out).unwrap();
        use std::os::fd::AsRawFd;
        let started = Started::new();
        let seat = Seat::turn(
            [file.as_raw_fd(), file.as_raw_fd(), file.as_raw_fd()],
            false,
            Some(vec![("X".into(), "y".into())]),
            Some(dir.path().to_owned()),
            Arc::clone(&started),
        );
        assert!(!seat.alone() && Seat::own().alone());
        let mut command = Command::new("/bin/sh");
        command
            .args(["-c", "echo \"$X $(pwd -P)\"; kill -TERM $$"])
            .env_clear()
            .envs(seat.environ());
        seat.seat(&mut command).unwrap();
        let mut child = command.spawn().unwrap();
        seat.tell(child.id() as i32);
        assert_eq!(started.pid(), child.id() as i32);
        let status = seat.waited_raw(child.id() as libc::pid_t).unwrap();
        // Reaped already: this finds it gone.
        let _ = child.try_wait();
        assert_eq!(Ended::of_raw(status), Ended::Signal(libc::SIGTERM));
        assert_eq!(Ended::of_raw(status).status(), 128 + libc::SIGTERM);
        let said = std::fs::read_to_string(&out).unwrap();
        let real = std::fs::canonicalize(dir.path()).unwrap();
        assert_eq!(said, format!("y {}\n", real.display()));
    }
}

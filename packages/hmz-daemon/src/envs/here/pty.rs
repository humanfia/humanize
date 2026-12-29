//! Programs of this machine on terminals of their own.

use std::collections::BTreeSet;
use std::ffi::CStr;
use std::io;
use std::os::fd::{AsRawFd, FromRawFd, OwnedFd};
use std::process::Stdio;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use async_trait::async_trait;
use nix::errno::Errno;
use nix::fcntl::{FcntlArg, OFlag, fcntl};
use nix::sys::signal::{Signal, killpg};
use nix::unistd::{self, Pid};
use tokio::io::unix::AsyncFd;
use tokio::process::Child;
use tokio::sync::watch;
use tokio::time::{Instant, interval};
use tokio_util::sync::CancellationToken;

use super::command::{KILLED_WITHIN, is_taken, status};
use super::program::{command, unstarted};
use crate::envs::machine::{Ended, Running};
use crate::envs::paths;
use crate::envs::trouble::{Trouble, error};
use crate::lifecycle::groups;
use crate::seam::Failure;
use crate::seam::env::Pty;
use crate::session::lock;

/// What a terminal says it is to the programs on it.
pub const TERM: &str = "xterm-256color";
/// The most one read of a terminal answers.
const READ: usize = 1 << 16;
/// How often what a killed terminal still writes is dropped, until it has ended.
const DROPPED_EVERY: Duration = Duration::from_millis(10);

/// This end of a terminal, until it is let go of.
struct Master {
    fd: Mutex<Option<Arc<AsyncFd<OwnedFd>>>>,
    closed: CancellationToken,
}

impl Drop for Master {
    fn drop(&mut self) {
        self.closed.cancel();
    }
}

impl Master {
    fn open(&self) -> Option<Arc<AsyncFd<OwnedFd>>> {
        lock(&self.fd).clone()
    }

    /// Lets go of it, waking whoever waits on it.
    fn close(&self) {
        lock(&self.fd).take();
        self.closed.cancel();
    }

    /// Reads what the terminal has written and nobody has read, and drops it: it could hold up
    /// the end of a program that is still to write it.
    fn drops(&self) {
        let mut some = [0; 1 << 12];
        if let Some(fd) = self.open() {
            while let Ok(1..) = unistd::read(fd.get_ref(), &mut some) {}
        }
    }
}

/// Has this process lead a session of its own on the terminal that is its standard input.
fn leads() -> io::Result<()> {
    nix::unistd::setsid()?;
    // SAFETY: a system call on a descriptor that is open by then.
    match unsafe { libc::ioctl(0, libc::TIOCSCTTY as _, 0) } {
        ..0 => Err(io::Error::last_os_error()),
        _ => Ok(()),
    }
}

/// A program on a terminal here.
pub struct LocalPty {
    master: Arc<Master>,
    killed: CancellationToken,
    /// Set once there is nothing left to kill: it was killed and waited for, whether or not it was
    /// seen to end, or it ended and was read to its end.
    let_go: CancellationToken,
    status: watch::Receiver<Option<i32>>,
    reading: tokio::sync::Mutex<()>,
    writing: tokio::sync::Mutex<()>,
}

impl LocalPty {
    /// Starts a program in a session whose terminal this is.
    pub fn start(given: &[String], cwd: &str, cols: u16, rows: u16) -> Result<Self, Failure> {
        let mut argv = given.to_vec();
        if argv[0].contains('/') {
            // The workdir's, wherever this process stands.
            argv[0] = paths::join(cwd, &argv[0]);
        }
        let failed =
            |why: io::Error| Trouble::from(why).failure("could not open a terminal", false, None);
        let (master, slave) = pair(cols, rows).map_err(failed)?;
        let env = [
            ("TERM".to_owned(), Some(TERM.to_owned())),
            ("COLUMNS".to_owned(), None),
            ("LINES".to_owned(), None),
        ];
        let refused = |why| unstarted(why, given, cwd);
        // SAFETY: two async-signal-safe calls.
        let command = unsafe { command(&argv, cwd, &env, leads) };
        let mut command = command.map_err(refused)?;
        let (out, err) = (slave.try_clone(), slave.try_clone());
        command
            .stdin(Stdio::from(slave))
            .stdout(Stdio::from(out.map_err(failed)?))
            .stderr(Stdio::from(err.map_err(failed)?));
        let child = command.spawn().map_err(refused)?;
        drop(command); // which holds the terminal's other end open
        let pid = child.id().and_then(|one| i32::try_from(one).ok());
        let pid = Pid::from_raw(pid.ok_or_else(|| error("a program had no process"))?);
        // SAFETY: a descriptor owned stays open, and the same, for as long as it is held.
        let master = unsafe { AsyncFd::register(master) };
        let master = master.map_err(|why| failed(why.into()))?;
        let master = Arc::new(Master {
            fd: Mutex::new(Some(Arc::new(master))),
            closed: CancellationToken::new(),
        });
        let (killed, let_go) = (CancellationToken::new(), CancellationToken::new());
        let (tells, status) = watch::channel(None);
        let attending = attended(
            child,
            pid,
            master.clone(),
            killed.clone(),
            let_go.clone(),
            tells,
        );
        tokio::spawn(attending);
        Ok(Self {
            master,
            killed,
            let_go,
            status,
            reading: tokio::sync::Mutex::default(),
            writing: tokio::sync::Mutex::default(),
        })
    }
}

/// A terminal's two ends, the first not waited on by what reads it.
fn pair(cols: u16, rows: u16) -> io::Result<(OwnedFd, OwnedFd)> {
    let last = |done: i32| match done {
        ..0 => Err(io::Error::last_os_error()),
        done => Ok(done),
    };
    let flags = libc::O_RDWR | libc::O_NOCTTY;
    // Never handed to a program started meanwhile, which would hold the terminal open.
    #[cfg(target_os = "linux")]
    let flags = flags | libc::O_CLOEXEC;
    // SAFETY: plain system calls, each on the descriptor the one before it opened, and a name
    // read into a buffer longer than any.
    unsafe {
        let master = OwnedFd::from_raw_fd(last(libc::posix_openpt(flags))?);
        fcntl(&master, FcntlArg::F_SETFD(nix::fcntl::FdFlag::FD_CLOEXEC))?;
        let fd = master.as_raw_fd();
        last(libc::grantpt(fd))?;
        last(libc::unlockpt(fd))?;
        let window = libc::winsize {
            ws_row: rows,
            ws_col: cols,
            ws_xpixel: 0,
            ws_ypixel: 0,
        };
        let mut name = [0; 128];
        named(fd, &mut name)?;
        let name = CStr::from_ptr(name.as_ptr());
        let flags = OFlag::O_RDWR | OFlag::O_NOCTTY | OFlag::O_CLOEXEC;
        let slave = nix::fcntl::open(name, flags, nix::sys::stat::Mode::empty())?;
        last(libc::ioctl(fd, libc::TIOCSWINSZ, &raw const window))?;
        fcntl(
            &master,
            FcntlArg::F_SETFL(OFlag::O_RDWR | OFlag::O_NONBLOCK),
        )?;
        Ok((master, slave))
    }
}

/// Reads the path of a terminal's other end.
///
/// # Safety
/// `fd` is a terminal's first end.
unsafe fn named(fd: i32, into: &mut [libc::c_char; 128]) -> io::Result<()> {
    #[cfg(target_os = "linux")]
    // SAFETY: the buffer is as long as is said.
    let done = unsafe { libc::ptsname_r(fd, into.as_mut_ptr(), into.len()) };
    #[cfg(not(target_os = "linux"))]
    // SAFETY: this request writes the path into a buffer of 128 bytes.
    let done = unsafe { libc::ioctl(fd, libc::TIOCPTYGNAME as _, into.as_mut_ptr()) };
    match done {
        0 => Ok(()),
        _ => Err(io::Error::last_os_error()),
    }
}

#[async_trait]
impl Pty for LocalPty {
    async fn read(&self) -> Vec<u8> {
        let _turn = self.reading.lock().await;
        let mut some = vec![0; READ];
        while let Some(fd) = self.master.open() {
            let mut able = tokio::select! {
                () = self.master.closed.cancelled() => break,
                able = fd.readable() => match able {
                    Ok(able) => able,
                    Err(_) => break,
                },
            };
            let read = able.try_io(|fd| Ok(unistd::read(fd.get_ref(), &mut some)?));
            match read {
                Err(_) => {}
                Ok(Ok(read @ 1..)) => {
                    some.truncate(read);
                    return some;
                }
                Ok(Err(why)) if why.kind() == io::ErrorKind::Interrupted => {}
                // Linux says with EIO that the other end is gone, where macOS ends the file.
                Ok(_) => self.master.close(),
            }
        }
        Vec::new()
    }

    async fn write(&self, data: &[u8]) {
        let _turn = self.writing.lock().await;
        let mut left = data;
        while !left.is_empty()
            && let Some(fd) = self.master.open()
        {
            let mut able = tokio::select! {
                () = self.master.closed.cancelled() => return,
                able = fd.writable() => match able {
                    Ok(able) => able,
                    Err(_) => return,
                },
            };
            match able.try_io(|fd| Ok(unistd::write(fd.get_ref(), left)?)) {
                Err(_) => {}
                Ok(Ok(wrote)) => left = &left[wrote..],
                Ok(Err(why)) if why.kind() == io::ErrorKind::Interrupted => {}
                Ok(Err(_)) => return,
            }
        }
    }

    async fn resize(&self, cols: u16, rows: u16) {
        let window = libc::winsize {
            ws_row: rows,
            ws_col: cols,
            ws_xpixel: 0,
            ws_ypixel: 0,
        };
        if let Some(fd) = self.master.open() {
            // SAFETY: a plain system call on a descriptor held open, which reads the window.
            unsafe { libc::ioctl(fd.as_raw_fd(), libc::TIOCSWINSZ, &raw const window) };
        }
    }

    async fn wait(&self) -> i32 {
        let mut status = self.status.clone();
        let ended = status.wait_for(Option::is_some).await;
        ended.ok().and_then(|one| *one).unwrap_or(1)
    }

    async fn kill(&self) {
        self.killed.cancel();
        self.let_go.cancelled().await;
        self.master.close();
    }
}

#[async_trait]
impl Running for LocalPty {
    async fn finished(&self) -> Result<Arc<Ended>, Failure> {
        Ok(Arc::new(Ended {
            status: self.wait().await,
            ..Ended::default()
        }))
    }

    fn kills(&self) {
        self.killed.cancel();
    }

    async fn kill(&self) {
        Pty::kill(self).await;
    }
}

/// Waits for a program to end, and kills its session where that is asked, though the program be
/// gone: a job it left on the terminal holds that open, and goes with it.
async fn attended(
    mut child: Child,
    pid: Pid,
    master: Arc<Master>,
    killed: CancellationToken,
    let_go: CancellationToken,
    tells: watch::Sender<Option<i32>>,
) {
    let mut deadline = None;
    let mut dropping = interval(DROPPED_EVERY);
    let how = loop {
        tokio::select! {
            // Before the wait, whose end frees the number the session is known by.
            biased;
            () = killed.cancelled(), if deadline.is_none() => {
                kills(pid).await;
                deadline = Some(Instant::now() + KILLED_WITHIN);
            }
            how = child.wait() => break how,
            // This end is kept until the kill has ended it: letting go of it hangs the terminal
            // up, which a program could be said to have died of instead.
            _ = dropping.tick(), if deadline.is_some() => {
                master.drops();
                if deadline.is_some_and(|one| one < Instant::now()) {
                    let_go.cancel();
                    master.close();
                }
            }
        }
    };
    let was_killed = deadline.is_some();
    if was_killed {
        master.close();
        // Whoever came to it, or went to another group of it, as it was killed. Only now, since
        // what is still to be read there may keep one from ending.
        if !is_taken(pid) {
            kills_left(pid).await;
        }
    }
    let _ = tells.send(Some(status(how)));
    if !was_killed {
        let closed = master.closed.clone();
        drop(master); // which closes once nobody else has it
        tokio::select! {
            biased;
            // A session of a number no process has is of what the program left behind.
            () = killed.cancelled() => if !is_taken(pid) {
                kills_left(pid).await;
            },
            () = closed.cancelled() => {}
        }
    }
    let_go.cancel();
}

/// Kills every group of the session a program leads: its own, and those job control put each job
/// in. Who goes from one to another meanwhile may be in neither as it is told.
async fn kills(leader: Pid) {
    let groups = tokio::task::spawn_blocking(move || session(leader)).await;
    let mut groups = groups.unwrap_or_default();
    groups.insert(leader);
    for group in groups {
        groups::tells(group.as_raw());
    }
}

/// The same of a session whose leader has been waited for, again until nobody is in it: its number
/// may be another's from then on.
async fn kills_left(leader: Pid) {
    // A group nobody is in any more is one that somebody went on from. Whom this user may not
    // signal is let be.
    let is_told = |one| killpg(one, Signal::SIGKILL) != Err(Errno::EPERM);
    let tells = move || {
        let told = session(leader).into_iter().map(is_told);
        told.fold(false, |any, one| any | one)
    };
    let kills = move || groups::kills_by(tells, || is_taken(leader));
    let _ = tokio::task::spawn_blocking(kills).await;
}

/// The process groups of every process in the session a program leads or led, but for those that
/// have ended.
fn session(leader: Pid) -> BTreeSet<Pid> {
    let mut all = processes();
    all.retain(|one| unistd::getsid(Some(*one)) == Ok(leader) && !has_ended(*one));
    let groups = all.into_iter().map(|one| unistd::getpgid(Some(one)));
    groups.flatten().collect()
}

/// Whether a process has ended and is not waited for yet, as one may never be whose parent is
/// gone, where nothing takes that upon itself. One has not whose first thread alone has ended, nor
/// one that cannot be read.
#[cfg(target_os = "linux")]
fn has_ended(pid: Pid) -> bool {
    let said = std::fs::read(format!("/proc/{pid}/stat")).unwrap_or_default();
    let said = String::from_utf8_lossy(&said);
    // After the name, which may hold anything, parentheses too.
    let Some((_, said)) = said.rsplit_once(") ") else {
        return false;
    };
    let mut said = said.split(' ');
    let state = said.next();
    let threads = said.nth(16).and_then(|one| one.parse::<u32>().ok());
    matches!(state, Some("Z" | "X")) && threads.is_none_or(|one| one < 2)
}

/// The same: a Mac says of none such what session it is in.
#[cfg(not(target_os = "linux"))]
fn has_ended(_pid: Pid) -> bool {
    false
}

#[cfg(target_os = "linux")]
fn processes() -> Vec<Pid> {
    let there = std::fs::read_dir("/proc").into_iter().flatten().flatten();
    let named = there.filter_map(|one| one.file_name().to_str()?.parse().ok());
    named.map(Pid::from_raw).collect()
}

#[cfg(not(target_os = "linux"))]
fn processes() -> Vec<Pid> {
    let Ok(mut system) = sysinfo::System::new() else {
        return Vec::new();
    };
    system.refresh_processes(sysinfo::ProcessesToUpdate::All, true);
    let there = system.processes().keys();
    there
        .filter_map(|one| Some(Pid::from_raw(i32::try_from(one.as_u32()).ok()?)))
        .collect()
}

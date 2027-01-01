//! Where a program runs: its streams, terminal, environment and working directory, and who
//! is told its pid and what fenced it.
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
//!
//! A helper started outside every fence for a program -- `cog --plain` for `procs.run`, and
//! `bwrap` -- starts from `/` ([`rooted`]) with an environment of its own, and the program's
//! environment and directory go to what starts the program on a pipe ([`hand`], [`handed`]),
//! so that nothing meant for the program reaches the helper.

use std::cell::RefCell;
use std::collections::HashSet;
use std::ffi::{CString, OsStr, OsString};
use std::fmt;
use std::fs::File;
use std::io::{self, Read, Write};
use std::os::fd::{AsRawFd as _, BorrowedFd, FromRawFd, OwnedFd, RawFd};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::atomic::{AtomicBool, AtomicI32, Ordering};
use std::sync::{Arc, Condvar, Mutex, OnceLock, RwLock, RwLockReadGuard, RwLockWriteGuard};

use tokio::sync::watch;
use tokio_util::sync::CancellationToken;

use crate::fence::Backend;
use crate::killing::kill_group;

/// Told what fenced a turn's program on another machine, as that machine said it --
/// `landlock`, `bwrap`, `seatbelt`, or [`OPEN`] -- and whether it was a command the program ran
/// there rather than the program itself.
type Listener = Box<dyn Fn(&str, bool) + Send + Sync>;

/// What a fence that holds nothing is said as, where what put a fence up is said: the program
/// runs as it is.
pub const OPEN: &str = "open";

/// What is said on a second line where a flow's worker is not kept from connecting to a socket in
/// the machine directory whose path it knows.
pub const UNHIDDEN: &str = "unhidden";

/// Who is told what fenced a turn's program on another machine, and what was told already:
/// each backend once for the program, and once for the commands it ran.
#[derive(Default)]
struct Reports {
    listener: OnceLock<Listener>,
    said: Mutex<HashSet<(String, bool)>>,
}

impl fmt::Debug for Reports {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("Reports")
            .field("listening", &self.listener.get().is_some())
            .finish_non_exhaustive()
    }
}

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
    /// What put its fence up here, once the fence is up.
    backend: OnceLock<Backend>,
    /// Whether its pid was told before its fence was up, and whether the fence went up is not
    /// yet known ([`Started::settling`]).
    settling: AtomicBool,
    /// Where that is said once the fence is up, or [`OPEN`] for a fence that holds nothing,
    /// where its caller named a descriptor for it (`internal fence --fenced-fd`), and the
    /// descriptor closed.
    report: Mutex<Option<File>>,
    /// Whether what put its fence up is said with [`UNHIDDEN`] after it.
    unhidden: AtomicBool,
    /// Who is told what fenced it, or a command it ran, on another machine.
    reports: Reports,
    /// Whether what it writes is held back until what fenced it on another machine is told
    /// ([`Started::hold`]).
    held: Mutex<bool>,
    /// Told once that is let go of.
    let_go: Condvar,
    /// This process's own copy of what it reads its input from, until it is forked: only while
    /// somebody can read it still does whoever writes to it wait for that.
    input: Mutex<Option<OwnedFd>>,
    /// How much of its input its pipe took so far, where it runs on another machine: `None`
    /// until it is started there ([`Started::takes`]).
    taken: watch::Sender<Option<watch::Receiver<u64>>>,
    /// Cancelled once it has ended.
    over: CancellationToken,
}

impl Started {
    pub fn new() -> Arc<Started> {
        Arc::new(Started::default())
    }

    /// One whose fence's backend is said on `report` once the fence is up ([`Started::settle`]),
    /// or [`OPEN`] where its fence holds nothing ([`Started::open`]).
    pub fn reporting(report: File) -> Arc<Started> {
        Arc::new(Started {
            report: Mutex::new(Some(report)),
            ..Started::default()
        })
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

    /// Its pid is about to be told before its fence is up, so that whatever it is sent reaches
    /// it while the fence goes up: whether the fence went up, and with what, is known once
    /// [`Started::settle`] says so.
    pub fn settling(&self) {
        self.settling.store(true, Ordering::SeqCst);
    }

    /// Whether its fence went up here is known: put up by `backend`, once nothing of the setup
    /// was left to fail, and said where a report is named -- the first said holds -- or, where
    /// `None`, not, and then nothing is said, the report closed.
    pub fn settle(&self, backend: Option<Backend>) {
        match backend {
            Some(backend) if self.backend.set(backend).is_ok() => {
                if self.unhidden.load(Ordering::SeqCst) {
                    self.say(&format!("{}\n{UNHIDDEN}", backend.name()));
                } else {
                    self.say(backend.name());
                }
            }
            _ => drop(self.report.lock().unwrap_or_else(|e| e.into_inner()).take()),
        }
        self.settling.store(false, Ordering::SeqCst);
    }

    /// Its fence is about to be put up with no mount over the machine directory: said once it is
    /// ([`UNHIDDEN`]).
    pub fn unhidden(&self) {
        self.unhidden.store(true, Ordering::SeqCst);
    }

    /// Whether what put its fence up is known, or nothing was to be: false only between
    /// [`Started::settling`] and [`Started::settle`].
    pub fn settled(&self) -> bool {
        !self.settling.load(Ordering::SeqCst)
    }

    /// Its fence holds nothing, and it runs as it is: said as [`OPEN`] where a report is
    /// named. What put no fence up here is no backend of its.
    pub fn open(&self) {
        self.say(OPEN);
    }

    /// Says on the report, where one is named, what its fence was put up with, and then the
    /// report is closed, so that nothing the program starts could write to it.
    fn say(&self, said: &str) {
        let report = self.report.lock().unwrap_or_else(|e| e.into_inner()).take();
        if let Some(mut report) = report {
            // In one write, so that who reads its first line has read all of it.
            let _ = report.write_all(format!("{said}\n").as_bytes());
        }
    }

    /// Tells `listener` what fenced the program, or the commands it ran, on another machine
    /// ([`Started::reported`]): the first listener stays.
    pub fn listen(&self, listener: impl Fn(&str, bool) + Send + Sync + 'static) {
        let _ = self.reports.listener.set(Box::new(listener));
    }

    /// Holds back what the program writes until [`Started::release`]: what fenced it on another
    /// machine, which comes before anything it writes there, is to be told before anything
    /// written meanwhile here, such as its terminal's echo of what it was sent.
    pub fn hold(&self) {
        *self.held.lock().unwrap_or_else(|e| e.into_inner()) = true;
    }

    /// Lets what the program writes go on, held back or not.
    pub fn release(&self) {
        *self.held.lock().unwrap_or_else(|e| e.into_inner()) = false;
        self.let_go.notify_all();
    }

    /// Waits while what the program writes is held back.
    pub fn released(&self) {
        let held = self.held.lock().unwrap_or_else(|e| e.into_inner());
        drop(
            self.let_go
                .wait_while(held, |held| *held)
                .unwrap_or_else(|e| e.into_inner()),
        );
    }

    /// The program (`command` false), or a command it ran (`command` true), was fenced on
    /// another machine with `backend`, or there [`OPEN`]: told to whoever listens, once for
    /// each backend of either.
    pub fn reported(&self, backend: &str, command: bool) {
        let Some(listener) = self.reports.listener.get() else {
            return;
        };
        // Told while what was told is held: another command reporting the same backend at
        // once waits here, and so writes nothing before it is told.
        let mut said = self.reports.said.lock().unwrap_or_else(|e| e.into_inner());
        if said.insert((backend.to_owned(), command)) {
            listener(backend, command);
        }
    }

    /// What put its fence up here, or `None` where it has none here.
    pub fn backend(&self) -> Option<Backend> {
        self.backend.get().copied()
    }

    /// Keeps `input`, what the program reads its input from, open until it is forked.
    pub fn reads(&self, input: OwnedFd) {
        *self.input.lock().unwrap_or_else(|e| e.into_inner()) = Some(input);
    }

    /// The program has its own copy of what it reads its input from, or never will.
    fn has_input(&self) {
        drop(self.input.lock().unwrap_or_else(|e| e.into_inner()).take());
    }

    /// The program runs on another machine, where its pipe took `taken` bytes so far.
    pub fn takes(&self, taken: watch::Receiver<u64>) {
        self.taken.send_replace(Some(taken));
    }

    /// Waits until the pipe of the program, which runs on another machine, took `count` bytes, or
    /// nothing says so any more.
    pub async fn took(&self, count: u64) {
        let mut started = self.taken.subscribe();
        let Ok(taken) = started
            .wait_for(Option::is_some)
            .await
            .map(|one| one.clone())
        else {
            return;
        };
        if let Some(mut taken) = taken {
            let _ = taken.wait_for(|taken| *taken >= count).await;
        }
    }

    /// The program has ended, whatever is still done for its turn.
    pub fn over(&self) {
        self.over.cancel();
    }

    /// Told once the program has ended.
    pub fn ending(&self) -> CancellationToken {
        self.over.clone()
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
        self.has_input();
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
        {
            let _pending = self.pending.lock().unwrap_or_else(|e| e.into_inner());
            self.pid.store(-1, Ordering::SeqCst);
        }
        self.has_input();
        self.over();
    }
}

/// Signal the whole group where it exists, otherwise the program alone.
fn send(group: i32, pid: i32, signal: i32) {
    if signal == libc::SIGKILL && kill_group(group) {
        return;
    }
    // SAFETY: kill with integer arguments.
    unsafe {
        if libc::kill(-group, signal) != 0 {
            libc::kill(pid, signal);
        }
    }
}

/// Variables, each by its name.
pub type Env = Vec<(OsString, OsString)>;

/// An environment that names places of the same user's beside the one held for a thread.
#[derive(Clone)]
pub enum Beside {
    /// This process's own.
    Own,
    /// What of its starter's this process was told, its own being its program's ([`handed_beside`]).
    Told(Env),
}

impl Beside {
    /// A variable of it.
    pub(crate) fn var_os(&self, name: &str) -> Option<OsString> {
        match self {
            Self::Own => std::env::var_os(name),
            Self::Told(env) => {
                let mut env = env.iter();
                env.find(|(one, _)| one == name).map(|one| one.1.clone())
            }
        }
    }
}

/// The environment and working directory held for this thread, while a turn is set up on it, and
/// what else counts beside that environment ([`hold_beside`]).
type Held = (Option<Env>, Option<PathBuf>, Option<Beside>);

thread_local! {
    static HELD: RefCell<Held> = const { RefCell::new((None, None, None)) };
}

/// Holds `env` and `cwd`, where given, as this thread's environment and working directory for
/// [`var_os`], [`vars_os`] and [`current_dir`], until what this returns is dropped.
pub fn hold(env: Option<Env>, cwd: Option<PathBuf>) -> Holding {
    let was = HELD.with(|held| held.replace((env, cwd, None)));
    Holding(Some(was))
}

/// [`hold`], where another environment names places of the same user's too, as a controller's or
/// a node's does beside that of what it starts: what a fence keeps its program out of is by both
/// ([`beside`]), whatever the program's own says.
pub fn hold_beside(env: Option<Env>, cwd: Option<PathBuf>, beside: Beside) -> Holding {
    let was = HELD.with(|held| held.replace((env, cwd, Some(beside))));
    Holding(Some(was))
}

/// What is held beside the environment held for this thread ([`hold_beside`]).
pub(crate) fn beside() -> Option<Beside> {
    HELD.with(|held| held.borrow().2.clone())
}

/// The variables that name where a user's stores are.
const NAMING: [&str; 10] = [
    "HOME",
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "XDG_STATE_HOME",
    "XDG_CACHE_HOME",
    "XDG_RUNTIME_DIR",
    "TMPDIR",
    "TEMP",
    "TMP",
    "HUMANIZE_HOME",
];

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

/// The most bytes a pipe handing a seat may say ([`handed`]): more than any environment a
/// program can be started with.
const HANDED_MOST: u64 = 64 << 20;

/// How long the writing end of a pipe handing a seat waits for its reader to take more before
/// it gives up ([`hand`]).
const HANDING: std::time::Duration = std::time::Duration::from_secs(60);

/// A close-on-exec pipe to hand a helper its program's seat on ([`hand`]): the end the helper
/// alone is to inherit (`--seat FD`), and the end to hand it on. Made atomically close-on-exec
/// where the system can; elsewhere apart from any fork that holds [`forking`].
///
/// # Errors
/// Where no pipe can be had.
pub fn pipe() -> io::Result<(OwnedFd, OwnedFd)> {
    #[cfg(target_os = "linux")]
    {
        nix::unistd::pipe2(nix::fcntl::OFlag::O_CLOEXEC).map_err(io::Error::from)
    }
    #[cfg(not(target_os = "linux"))]
    {
        let _making = making();
        crate::detach::pipe(false)
    }
}

/// A terminal of its own, of the size `size` where one is given: its master, and its slave, which
/// what runs on it is to have. Each is close-on-exec as [`pipe`]'s ends are.
///
/// # Errors
/// Where no terminal can be had.
#[cfg(target_os = "linux")]
pub fn terminal(size: Option<&nix::pty::Winsize>) -> io::Result<(OwnedFd, OwnedFd)> {
    use nix::fcntl::{OFlag, open};

    let flags = OFlag::O_RDWR | OFlag::O_NOCTTY | OFlag::O_CLOEXEC;
    let master = nix::pty::posix_openpt(flags)?;
    nix::pty::grantpt(&master)?;
    nix::pty::unlockpt(&master)?;
    // SAFETY: the call takes the flags to open with, and answers a descriptor of this process's.
    let slave = match unsafe { libc::ioctl(master.as_raw_fd(), libc::TIOCGPTPEER, flags.bits()) } {
        // By its name, where the kernel opens none by its master.
        -1 => open(
            nix::pty::ptsname_r(&master)?.as_str(),
            flags,
            nix::sys::stat::Mode::empty(),
        )?,
        // SAFETY: it has just been opened, and nothing else has it.
        slave => unsafe { OwnedFd::from_raw_fd(slave) },
    };
    if let Some(size) = size {
        // SAFETY: `size` is a valid winsize for the kernel to read.
        let set = unsafe { libc::ioctl(slave.as_raw_fd(), libc::TIOCSWINSZ, size) };
        nix::errno::Errno::result(set)?;
    }
    Ok((master.into(), slave))
}

/// A terminal of its own, of the size `size` where one is given: its master, and its slave, which
/// what runs on it is to have. Each is close-on-exec as [`pipe`]'s ends are.
///
/// # Errors
/// Where no terminal can be had.
#[cfg(not(target_os = "linux"))]
pub fn terminal(size: Option<&nix::pty::Winsize>) -> io::Result<(OwnedFd, OwnedFd)> {
    use nix::fcntl::{FcntlArg, FdFlag, fcntl};

    let _making = making();
    let pty = nix::pty::openpty(size, None)?;
    for fd in [&pty.master, &pty.slave] {
        fcntl(fd, FcntlArg::F_SETFD(FdFlag::FD_CLOEXEC))?;
    }
    Ok((pty.master, pty.slave))
}

/// Hands a helper, on `to`, the environment `env` and the directory `cwd` of the program it
/// starts: the helper, which runs outside every fence, then starts with an environment and a
/// directory of its own, and nothing meant for the program -- a loader's variable among it --
/// reaches the helper.
///
/// Eight bytes, big-endian, say how many follow: the directory, absolute, then each
/// `NAME=VALUE`, each ended by a NUL, a name given twice -- the name being what comes before the
/// first `=` -- once, with its last value. A thread of its own writes them and closes `to`, so
/// that the pipe never fills while nothing reads; the helper takes exactly as many as were said
/// ([`handed`]), never waiting for the pipe to end, which a copy of `to` that another fork took
/// meanwhile would keep from ending. The thread gives up once the reader has taken nothing for
/// [`HANDING`], so that a helper gone before it read leaves no thread behind, even where a copy
/// of the reading end another fork took meanwhile keeps the pipe open.
///
/// # Errors
/// Where a name, a value or the directory holds a NUL, as starting a program with it fails,
/// or no thread can be had.
pub fn hand(to: OwnedFd, env: &[(OsString, OsString)], cwd: &Path) -> io::Result<()> {
    hands(to, framed(env, cwd)?)
}

/// [`hand`], and after that, in the same way, what of this process's own environment names where
/// its user's stores are ([`NAMING`]): what the helper keeps the program out of besides, which is
/// no more of its own environment than the program's is ([`handed_beside`]).
///
/// # Errors
/// As [`hand`].
pub fn hand_beside(to: OwnedFd, env: &[(OsString, OsString)], cwd: &Path) -> io::Result<()> {
    let all = NAMING.iter();
    let naming = all.filter_map(|name| Some(((*name).into(), std::env::var_os(name)?)));
    let naming: Env = naming.collect();
    hands(
        to,
        [framed(env, cwd)?, framed(&naming, Path::new("/"))?].concat(),
    )
}

fn hands(to: OwnedFd, framed: Vec<u8>) -> io::Result<()> {
    std::thread::Builder::new()
        .name("hmz-seat".into())
        .spawn(move || written(to, &framed))?;
    Ok(())
}

/// What [`hand`] writes of an environment and a directory.
fn framed(env: &[(OsString, OsString)], cwd: &Path) -> io::Result<Vec<u8>> {
    /// A name as the reader takes it: what comes before the first `=` of `NAME=VALUE`.
    fn named(name: &OsStr) -> &[u8] {
        let name = name.as_bytes();
        &name[..name
            .iter()
            .position(|byte| *byte == b'=')
            .unwrap_or(name.len())]
    }
    let last: std::collections::HashMap<&[u8], usize> = env
        .iter()
        .enumerate()
        .map(|(at, (name, _))| (named(name), at))
        .collect();
    // Every name and value checked, those a later one replaces too, as starting a program with
    // them all would check them.
    let given = std::iter::once(cwd.as_os_str()).chain(
        env.iter()
            .flat_map(|(name, value)| [name.as_os_str(), value.as_os_str()]),
    );
    for one in given {
        if one.as_bytes().contains(&0) {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "nul byte found in provided data",
            ));
        }
    }
    let words = std::iter::once(cwd.as_os_str().as_bytes().to_vec()).chain(
        env.iter()
            .enumerate()
            .filter(|(at, (name, _))| last.get(named(name)) == Some(at))
            .map(|(_, (name, value))| [name.as_bytes(), b"=", value.as_bytes()].concat()),
    );
    let mut said = Vec::new();
    for word in words {
        said.extend_from_slice(&word);
        said.push(0);
    }
    let mut framed = (said.len() as u64).to_be_bytes().to_vec();
    framed.extend_from_slice(&said);
    Ok(framed)
}

/// Hands `env` and `cwd` ([`hand`]) to the helper `command` starts, which alone inherits the end
/// of the pipe this returns: to be named to it (`--seat FD`), and closed once it is started.
///
/// # Errors
/// As [`pipe`] and [`hand`].
pub fn handing(
    command: &mut tokio::process::Command,
    env: &[(OsString, OsString)],
    cwd: &Path,
) -> io::Result<OwnedFd> {
    let (theirs, ours) = pipe()?;
    let fd = theirs.as_raw_fd();
    hand(ours, env, cwd)?;
    // SAFETY: fcntl is async-signal-safe, on a descriptor the caller holds open until then.
    unsafe {
        command.pre_exec(move || {
            if libc::fcntl(fd, libc::F_SETFD, 0) < 0 {
                return Err(io::Error::last_os_error());
            }
            Ok(())
        });
    }
    Ok(theirs)
}

/// Writes `said` on `to`, giving up once its reader has taken nothing for [`HANDING`], or is
/// gone: either is no error here, the helper saying so itself.
fn written(to: OwnedFd, said: &[u8]) {
    use nix::errno::Errno;
    use nix::fcntl::{FcntlArg, OFlag, fcntl};
    use nix::poll::{PollFd, PollFlags, PollTimeout, poll};
    use std::os::fd::AsFd;
    use std::time::Instant;

    if fcntl(&to, FcntlArg::F_SETFL(OFlag::O_NONBLOCK)).is_err() {
        return;
    }
    let mut file = std::fs::File::from(to);
    let mut at = 0;
    let mut until = Instant::now() + HANDING;
    while at < said.len() {
        match file.write(&said[at..]) {
            Ok(0) => return,
            Ok(wrote) => {
                at += wrote;
                until = Instant::now() + HANDING;
            }
            Err(why) if why.kind() == io::ErrorKind::Interrupted => {}
            Err(why) if why.kind() == io::ErrorKind::WouldBlock => {
                let left = until.saturating_duration_since(Instant::now());
                let Ok(left) = PollTimeout::try_from(left) else {
                    return;
                };
                let mut ready = [PollFd::new(file.as_fd(), PollFlags::POLLOUT)];
                match poll(&mut ready, left) {
                    Ok(0) => return,
                    Ok(_) | Err(Errno::EINTR) => {}
                    Err(_) => return,
                }
            }
            Err(_) => return,
        }
    }
}

/// The environment and the directory a pipe handed this process ([`hand`]) on `fd`, which
/// it holds above its standard streams: read, and the pipe closed. The environment's `PATH`
/// is kept as every mode keeps its own ([`crate::cog::statepaths::kept_absolute`]), the
/// environment standing for the one the helper would otherwise have passed on.
///
/// # Errors
/// Where `fd` is no such pipe, or what it says is not what [`hand`] writes.
pub fn handed(fd: RawFd) -> io::Result<(Env, PathBuf)> {
    let (env, cwd) = unframed(&mut piped(fd)?)?;
    Ok((kept(env), cwd))
}

/// The same of what [`hand_beside`] wrote, with what names the stores of whoever wrote it.
///
/// # Errors
/// As [`handed`].
pub fn handed_beside(fd: RawFd) -> io::Result<(Env, PathBuf, Env)> {
    let mut file = piped(fd)?;
    let (env, cwd) = unframed(&mut file)?;
    let (naming, _) = unframed(&mut file)?;
    Ok((kept(env), cwd, naming))
}

fn piped(fd: RawFd) -> io::Result<File> {
    let mut held = std::mem::MaybeUninit::<libc::stat>::uninit();
    // SAFETY: fstat only writes what it says of the descriptor into `held`.
    let piped = fd > libc::STDERR_FILENO
        && unsafe { libc::fstat(fd, held.as_mut_ptr()) } == 0
        // SAFETY: fstat said it, filling `held` in.
        && unsafe { held.assume_init() }.st_mode & libc::S_IFMT == libc::S_IFIFO;
    if !piped {
        return Err(io::Error::other(format!(
            "--seat {fd} is not a pipe this process holds"
        )));
    }
    // SAFETY: an open pipe handed to this process for this alone, owned from here on.
    Ok(File::from(unsafe { OwnedFd::from_raw_fd(fd) }))
}

fn unframed(file: &mut File) -> io::Result<(Env, PathBuf)> {
    let unlike = || io::Error::new(io::ErrorKind::InvalidData, "what --seat says is no seat");
    let mut length = [0u8; 8];
    file.read_exact(&mut length)?;
    let length = u64::from_be_bytes(length);
    if length > HANDED_MOST {
        return Err(unlike());
    }
    let mut said = vec![0u8; usize::try_from(length).map_err(|_| unlike())?];
    file.read_exact(&mut said)?;
    let said = said.strip_suffix(&[0]).ok_or_else(unlike)?;
    let mut words = said.split(|byte| *byte == 0);
    let cwd = words
        .next()
        .map(|cwd| PathBuf::from(OsStr::from_bytes(cwd)))
        .filter(|cwd| cwd.is_absolute())
        .ok_or_else(unlike)?;
    let mut env = Env::new();
    let mut named = std::collections::HashSet::new();
    for word in words {
        let at = word
            .iter()
            .position(|byte| *byte == b'=')
            .ok_or_else(unlike)?;
        let name = OsStr::from_bytes(&word[..at]);
        // One value a name: which of two a program would see is not for a reader to choose.
        if !named.insert(name) {
            return Err(unlike());
        }
        env.push((
            name.to_owned(),
            OsStr::from_bytes(&word[at + 1..]).to_owned(),
        ));
    }
    Ok((env, cwd))
}

/// An environment with its `PATH` kept as every mode keeps its own.
fn kept(mut env: Env) -> Env {
    let kept = crate::cog::statepaths::kept_absolute;
    match env.iter_mut().find(|(name, _)| name == "PATH") {
        Some(slot) => slot.1 = kept(&slot.1),
        None => env.push(("PATH".into(), kept(OsStr::new("")))),
    }
    env
}

/// Run in a helper's child last, as the helper is started: from `/`, leaving the directory it
/// was started in -- the program's, entered first, so that a directory the program cannot
/// start in is refused as it always was.
///
/// # Errors
/// Where `/` cannot be entered.
pub fn rooted() -> io::Result<()> {
    // SAFETY: chdir is async-signal-safe, and the path is a literal.
    if unsafe { libc::chdir(c"/".as_ptr()) } != 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(())
}

/// Sets `name` in `env`, in its place where it is there already.
pub fn overlay(env: &mut Vec<(OsString, OsString)>, name: OsString, value: OsString) {
    match env.iter_mut().find(|(key, _)| *key == name) {
        Some(slot) => slot.1 = value,
        None => env.push((name, value)),
    }
}

/// Where a program runs.
#[derive(Clone, Debug, Default)]
pub struct Seat {
    /// Its standard input, output and error, where they are not this process's own. The first is
    /// not to be used once its pid was told ([`Started::reads`]).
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
    /// Whether it is a flow's worker, from which Landlock's fence hides the machine directory
    /// but for what it grants there, where this machine lends a mount namespace to do it in.
    pub worker: bool,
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
            worker: false,
        }
    }

    /// Its pid is told before its fence is up ([`Started::settling`]).
    pub fn settling(&self) {
        if let Some(started) = &self.started {
            started.settling();
        }
    }

    /// Whether its fence went up here, and with what, said to whoever started it
    /// ([`Started::settle`]).
    pub fn settle(&self, backend: Option<Backend>) {
        if let Some(started) = &self.started {
            started.settle(backend);
        }
    }

    /// Its fence is about to be put up with no mount over the machine directory
    /// ([`Started::unhidden`]).
    pub fn unhidden(&self) {
        if let Some(started) = &self.started {
            started.unhidden();
        }
    }

    /// Its fence holds nothing, and it runs as it is ([`Started::open`]).
    pub fn open(&self) {
        if let Some(started) = &self.started {
            started.open();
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

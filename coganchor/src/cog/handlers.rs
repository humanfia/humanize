//! What the supervisor does with each trapped syscall. Port of `hmz.coganchor.handlers`.
//! [Unit 10]
//!
//! Every handler sees the tracee at syscall *entry* and returns a [`Verdict`]: `Allow` lets
//! the syscall run natively (reads and lookups, once the mirror has been made to tell the
//! target's truth), `Fail(errno)` cancels it with the target's exact error, `Stall` leaves the
//! process stopped while a remote command stands in for it (`execve` only).
//!
//! Mutating syscalls are replayed on the target *first*, so its errno wins, and then allowed to
//! run locally, which keeps the mirror in step -- unless the agent's fence keeps it from
//! changing its workspace ([`Session::writes`]), when they fail `EACCES` and the target is
//! never asked.
//!
//! Before any of that, a path a redirect answers is pointed at its answer ([`Dispatcher`]): a
//! kept one at the file itself, a mapped one at a staged copy where the call only reads it
//! ([`crate::cog::swaps`]). One that cannot be rewritten fails the call `EIO` rather than let it
//! through: a turn that read the credentials of whoever is at this machine would be a turn run
//! as the wrong account.
//!
//! The dispatcher reads the tracee through [`Memory`] and the session through [`Session`], so
//! its decisions are tested against fakes; the supervisor gives it the real ones.

mod paths;

use paths::{cstring, dirname, fd_path, raw};
pub use paths::{plant, scratch};

use std::collections::HashSet;
use std::ffi::OsString;
use std::io;
use std::net::{IpAddr, Ipv4Addr, Ipv6Addr, SocketAddr};

use serde_json::Value;

use crate::cog::pathcalls::PathCall;
use crate::cog::staging::Staging;
use crate::cog::swaps::{self, Moving};
use crate::meta;
use crate::proto::json::from_os;
use crate::proto::{Meta, Op, RemoteError};
use crate::sys::ARCH;

/// What becomes of one stopped syscall.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Verdict {
    /// Let it run as (possibly rewritten) now.
    Allow,
    /// Cancel it, returning `-errno`.
    Fail(i32),
    /// Leave the tracee stopped: a remote command is standing in for it.
    Stall,
}

impl Verdict {
    /// The verdict failing a syscall with `errno`, or `EIO` where it names none (`fails`).
    pub fn fails(errno: i32) -> Verdict {
        Verdict::Fail(if errno == 0 { libc::EIO } else { errno })
    }
}

/// `AT_FDCWD`, `AT_REMOVEDIR`, `AT_SYMLINK_NOFOLLOW`: <linux/fcntl.h>, shared by every
/// architecture.
pub const AT_FDCWD: i32 = -100;
pub const AT_REMOVEDIR: u64 = 0x200;
pub const AT_SYMLINK_NOFOLLOW: u64 = 0x100;

pub const O_WRONLY: u64 = 0o1;
pub const O_RDWR: u64 = 0o2;
pub const O_CREAT: u64 = 0o100;
pub const O_EXCL: u64 = 0o200;
pub const O_TRUNC: u64 = 0o1000;
pub const O_ACCMODE: u64 = 0o3;

/// The flags `creat` is `open` with.
const CREAT_FLAGS: u64 = O_CREAT | O_WRONLY | O_TRUNC;

/// `struct open_how`: its flags are the first `u64`, its resolution the third.
const OPEN_HOW_FLAGS: usize = 8;
const OPEN_HOW_RESOLVE: usize = 16;
/// `RESOLVE_BENEATH | RESOLVE_IN_ROOT`: resolutions an answered path cannot honour.
const RESOLVE_CONFINED: u64 = 0x08 | 0x10;

/// What of a mode says which kind of file `mknod` makes, and the plain-file kind.
const S_IFMT: u64 = 0o170000;
const S_IFREG: u64 = 0o100000;

/// `UTIME_NOW` and `UTIME_OMIT`, from <linux/stat.h>.
pub const UTIME_NOW: i64 = (1 << 30) - 1;
pub const UTIME_OMIT: i64 = (1 << 30) - 2;

/// The calls that change what of a file the target is never sent (owner, extended
/// attributes), and so need its contents in the mirror first (`_KEEPS`).
const KEEPS: [&str; 7] = [
    "setxattr",
    "lsetxattr",
    "removexattr",
    "lremovexattr",
    "chown",
    "lchown",
    "fchownat",
];

/// The calls with a handler of their own, besides [`PathCall::looks`] and [`KEEPS`].
const HANDLED: [&str; 30] = [
    "execve",
    "execveat",
    "open",
    "openat",
    "openat2",
    "creat",
    "chdir",
    "mkdir",
    "mkdirat",
    "rmdir",
    "unlink",
    "unlinkat",
    "rename",
    "renameat",
    "renameat2",
    "symlink",
    "symlinkat",
    "link",
    "linkat",
    "mknod",
    "mknodat",
    "chmod",
    "fchmodat",
    "fchmodat2",
    "truncate",
    "utimensat",
    "utimes",
    "futimesat",
    "utime",
    "connect",
];

/// One stopped syscall: its name, arguments and stack pointer, with any argument the
/// dispatcher rewrites (`dirty` in the Python).
#[derive(Clone, Debug)]
pub struct Call {
    pub name: &'static str,
    pub args: [u64; 6],
    pub sp: u64,
    /// Whether an argument was changed and the registers must be written back.
    pub changed: bool,
}

impl Call {
    pub fn new(name: &'static str, args: [u64; 6], sp: u64) -> Call {
        Call {
            name,
            args,
            sp,
            changed: false,
        }
    }

    /// Argument `i` as the `int` the kernel reads a descriptor as.
    pub fn fd(&self, i: usize) -> i32 {
        self.args[i] as i32
    }

    pub fn set_arg(&mut self, i: usize, value: u64) {
        self.args[i] = value;
        self.changed = true;
    }
}

/// A stopped tracee, as the dispatcher reads it. Errors carrying `ESRCH` mean it is gone.
pub trait Memory {
    /// The NUL-terminated string at `addr` (never called with 0).
    fn read_cstring(&self, addr: u64) -> io::Result<OsString>;
    fn read_mem(&self, addr: u64, len: usize) -> io::Result<Vec<u8>>;
    fn write_mem(&self, addr: u64, data: &[u8]) -> io::Result<()>;
    /// `procfs::resolve_magic` for this tracee.
    fn resolve_magic(&self, path: &str) -> io::Result<String>;
    fn cwd(&self) -> io::Result<String>;
    fn fd_path(&self, fd: i32) -> io::Result<String>;
}

/// The session a dispatcher answers for: routing, the mirror, the target.
pub trait Session {
    /// Where `name` keeps the paths it names (`pathcalls::find`).
    fn path_call(&self, name: &str) -> Option<&'static PathCall>;
    /// Whether any path can need settling or answering (`router.redirects or router.settles`).
    fn settles(&self) -> bool;
    fn canonical(&self, path: &str) -> String;
    /// What a redirect answers `path` with, and whether it is kept (never a copy); `None`
    /// for a path that is its own.
    fn swap(&self, path: &str) -> Option<(String, bool)>;
    /// The path the target knows `path` by, where it is the mirror's; `None` for a local one.
    fn remote(&self, path: &str) -> Option<String>;
    /// Whether the cog may act for the agent at `at`, a path with every link in it followed,
    /// held open by `held`: reading it, or writing it where `write`. Never in a mirror or on
    /// procfs; where the cog walls the agent in, also within the turn's file grants and clear
    /// of Humanize's stores.
    fn may_copy(&self, at: &str, held: &[std::os::fd::BorrowedFd<'_>], write: bool) -> bool;
    /// Makes the directories an answered path about to be created lives in; false where that
    /// failed, so it is tried again next time.
    fn make_parents(&self, path: &str) -> bool;
    /// False where the fence lets nothing in the workspace be written.
    fn writes(&self) -> bool;
    fn ensure_path(&self, path: &str) -> Result<String, RemoteError>;
    fn ensure_directory(&self, path: &str) -> Result<(), RemoteError>;
    fn ensure_content(&self, path: &str) -> Result<(), RemoteError>;
    /// `EXDEV` for a call going through what `path` names, its last component followed,
    /// where that leads out of the mirror.
    fn ensure_inside(&self, path: &str, missing_leaf: bool) -> Result<String, RemoteError>;
    /// Whether `path` is itself a link.
    fn is_link(&self, path: &str) -> Result<bool, RemoteError>;
    fn note_write(&self, path: &str);
    fn note_renamed(&self, from: &str, to: &str);
    /// Flush and translate the checked local operands before issuing a mutation.
    fn replay_mutation(&self, op: Op, request: Meta) -> Result<Meta, RemoteError>;
    /// Where the network proxy sends a connection to `dest`; `None` without a proxy.
    fn redirect(&self, dest: SocketAddr) -> Option<io::Result<Option<SocketAddr>>>;
    /// The time, in nanoseconds since the epoch, `UTIME_NOW` and a null pointer mean.
    fn now_ns(&self) -> i64;
}

/// An `execve` or `execveat` read off the tracee, for the supervisor to decide.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ExecAsk {
    /// The program as asked for, absolute and with magic links followed; `None` where it could
    /// not be read (the call is then allowed).
    pub named: Option<String>,
    /// The same, settled onto this machine's spelling.
    pub resolved: Option<String>,
    /// The argument holding the program's path.
    pub path_arg: usize,
    pub argv: u64,
    pub envp: u64,
}

/// What dispatching a call came to.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Outcome {
    Verdict(Verdict),
    /// An exec, which the supervisor runs here or on the target.
    Exec(ExecAsk),
}

/// Why a handler stopped short.
#[derive(Debug)]
enum Halt {
    /// The tracee vanished: let the call go, it no longer matters.
    Gone,
    Errno(i32),
}

impl From<io::Error> for Halt {
    fn from(error: io::Error) -> Halt {
        match error.raw_os_error() {
            Some(libc::ESRCH) => Halt::Gone,
            Some(errno) if errno != 0 => Halt::Errno(errno),
            _ => Halt::Errno(libc::EIO),
        }
    }
}

impl From<RemoteError> for Halt {
    fn from(error: RemoteError) -> Halt {
        Halt::Errno(if error.errno == 0 {
            libc::EIO
        } else {
            error.errno
        })
    }
}

type Step<T> = Result<T, Halt>;

/// How a call that sets times lays out the pair it is given.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Times {
    /// Two `timespec`s (`utimensat`), with the `UTIME_NOW`/`UTIME_OMIT` sentinels.
    Timespec,
    /// Two `timeval`s (`utimes`, `futimesat`): microseconds.
    Timeval,
    /// A `utimbuf` (`utime`): two whole seconds.
    Utimbuf,
}

impl Times {
    /// How many bytes the pair takes.
    pub fn size(self) -> usize {
        match self {
            Times::Utimbuf => 16,
            _ => 32,
        }
    }
}

/// The `(atime, mtime)` in nanoseconds a pair says, `None` for one to leave alone.
/// `raw` is `None` for a null pointer, which means both now (`_read_times`).
pub fn decode_times(shape: Times, raw: Option<&[u8]>, now: i64) -> (Option<i64>, Option<i64>) {
    let Some(raw) = raw else {
        return (Some(now), Some(now));
    };
    if raw.len() < shape.size() {
        return (None, None);
    }
    let word = |i: usize| i64::from_le_bytes(raw[i * 8..i * 8 + 8].try_into().unwrap());
    match shape {
        Times::Utimbuf => (
            Some(word(0).wrapping_mul(1_000_000_000)),
            Some(word(1).wrapping_mul(1_000_000_000)),
        ),
        Times::Timeval => (
            Some(timeval_ns(word(0), word(1))),
            Some(timeval_ns(word(2), word(3))),
        ),
        Times::Timespec => (
            timespec_ns(word(0), word(1), now),
            timespec_ns(word(2), word(3), now),
        ),
    }
}

/// Nanoseconds for one `timeval`; a tracee's nonsense wraps rather than panics.
fn timeval_ns(seconds: i64, microseconds: i64) -> i64 {
    seconds
        .wrapping_mul(1_000_000_000)
        .wrapping_add(microseconds.wrapping_mul(1000))
}

/// Nanoseconds for one `timespec`: `UTIME_OMIT` is `None`, `UTIME_NOW` this machine's clock
/// (the protocol can say "leave it", but not "now").
fn timespec_ns(seconds: i64, nanoseconds: i64, now: i64) -> Option<i64> {
    match nanoseconds {
        UTIME_OMIT => None,
        UTIME_NOW => Some(now),
        _ => Some(
            seconds
                .wrapping_mul(1_000_000_000)
                .wrapping_add(nanoseconds),
        ),
    }
}

/// A `connect` destination: the family, as the tracee's socket has it, and where.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Endpoint {
    pub family: i32,
    pub addr: SocketAddr,
}

/// Decodes an IPv4 or IPv6 `sockaddr` read from the tracee (`raw` is its first
/// `min(len, 28)` bytes), ignoring anything else.
pub fn decode_sockaddr(raw: &[u8]) -> Option<Endpoint> {
    if raw.len() < 8 {
        return None;
    }
    let family = i32::from(u16::from_le_bytes([raw[0], raw[1]]));
    let port = u16::from_be_bytes([raw[2], raw[3]]);
    let ip = if family == libc::AF_INET {
        IpAddr::V4(Ipv4Addr::new(raw[4], raw[5], raw[6], raw[7]))
    } else if family == libc::AF_INET6 && raw.len() >= 24 {
        let octets: [u8; 16] = raw[8..24].try_into().unwrap();
        IpAddr::V6(Ipv6Addr::from(octets))
    } else {
        return None;
    };
    Some(Endpoint {
        family,
        addr: SocketAddr::new(ip, port),
    })
}

/// A replacement `sockaddr` in the family the tracee's socket already has: an `AF_INET6`
/// socket handed a `sockaddr_in` fails `EINVAL`. `None` where the address cannot be said in
/// that family.
pub fn encode_sockaddr(family: i32, addr: SocketAddr) -> Option<Vec<u8>> {
    let mut blob = Vec::with_capacity(28);
    if family == libc::AF_INET6 {
        let ip = match addr.ip() {
            IpAddr::V6(ip) => ip,
            IpAddr::V4(ip) => ip.to_ipv6_mapped(),
        };
        blob.extend_from_slice(&(libc::AF_INET6 as u16).to_le_bytes());
        blob.extend_from_slice(&addr.port().to_be_bytes());
        blob.extend_from_slice(&[0; 4]); // sin6_flowinfo
        blob.extend_from_slice(&ip.octets());
        blob.extend_from_slice(&[0; 4]); // sin6_scope_id
    } else {
        let ip = match addr.ip() {
            IpAddr::V4(ip) => ip,
            IpAddr::V6(ip) => ip.to_ipv4_mapped()?,
        };
        blob.extend_from_slice(&(libc::AF_INET as u16).to_le_bytes());
        blob.extend_from_slice(&addr.port().to_be_bytes());
        blob.extend_from_slice(&ip.octets());
        blob.extend_from_slice(&[0; 8]); // sin_zero
    }
    Some(blob)
}

/// Routes each trapped syscall to its handler (`SyscallDispatcher`).
#[derive(Default)]
pub struct Dispatcher {
    /// The directories answered paths have been given, so making sure of one is a lookup.
    made: HashSet<String>,
    /// The copies reads of a mapped path are answered with.
    staging: Staging,
}

impl Dispatcher {
    pub fn new() -> Dispatcher {
        Dispatcher::default()
    }

    /// A dispatcher staging its copies under `root`, held open, rather than the temporary
    /// directory; staging nothing where there is none.
    pub(crate) fn staging_under(root: Option<crate::beneath::Root>) -> Dispatcher {
        Dispatcher {
            staging: Staging::within(root),
            ..Dispatcher::default()
        }
    }

    /// Takes away the copies reads were answered with; copies nothing after.
    pub fn close(&mut self) {
        self.staging.close();
    }

    /// Whether `name`, whose path table is `table`, has a handler at all; a call without one
    /// is allowed unread.
    fn handles(name: &str, table: Option<&PathCall>) -> bool {
        table.is_some_and(|call| call.looks) || HANDLED.contains(&name) || KEEPS.contains(&name)
    }

    /// What to do with `call`, stopped at its seccomp stop in the tracee `memory` reads.
    pub fn dispatch(
        &mut self,
        memory: &dyn Memory,
        session: &dyn Session,
        call: &mut Call,
    ) -> Outcome {
        // Looked up once: this is on the way into every trapped syscall.
        let table = session.path_call(call.name);
        if !Dispatcher::handles(call.name, table) {
            return Outcome::Verdict(Verdict::Allow);
        }
        let result = match self.answer(memory, session, table, call) {
            Ok(Some(verdict)) => Ok(Outcome::Verdict(verdict)),
            Ok(None) => Handler {
                memory,
                session,
                table,
            }
            .handle(call),
            Err(halt) => Err(halt),
        };
        match result {
            Ok(outcome) => outcome,
            Err(Halt::Gone) => Outcome::Verdict(Verdict::Allow),
            Err(Halt::Errno(errno)) => {
                tracing::debug!("{} failed: errno {errno}", call.name);
                Outcome::Verdict(Verdict::fails(errno))
            }
        }
    }

    /// Points a call's paths at what this machine will really touch (`_answer`): a path a
    /// redirect answers with another, and a spelling only the target has settled onto this
    /// machine's. A redirect that cannot be planted fails the call `EIO`; a spelling that
    /// cannot is left as the tracee wrote it.
    fn answer(
        &mut self,
        memory: &dyn Memory,
        session: &dyn Session,
        table: Option<&PathCall>,
        call: &mut Call,
    ) -> Step<Option<Verdict>> {
        let Some(table) = table else {
            return Ok(None);
        };
        if table.args.is_empty() || !session.settles() {
            return Ok(None);
        }
        let mut taken = 0;
        // Read at the first path a redirect answers, which is none at nearly every stop.
        let mut flags: Option<Option<u64>> = None;
        // Where each path ends up, for a call that moves one to the other.
        let mut reached: Vec<Option<String>> = Vec::new();
        // The directories the agent named an answered path in, and the paths it named that
        // nothing answers: what a move across filesystems is limited to.
        let mut answered_in: Vec<String> = Vec::new();
        let mut unanswered: Vec<String> = Vec::new();
        let mut mirrored = false;
        for arg in table.args {
            reached.push(None);
            let dirfd = arg.dirfd.map_or(AT_FDCWD, |i| call.fd(i));
            let Some(named) = raw(memory, dirfd, call.args[arg.path])? else {
                continue;
            };
            let settled = session.canonical(&named);
            let answered = session.swap(&settled);
            let mut instead = answered
                .as_ref()
                .map_or_else(|| settled.clone(), |(to, _)| to.clone());
            mirrored |= session.remote(&settled).is_some();
            match &answered {
                Some(_) => answered_in.push(dirname(&settled).to_owned()),
                None => unanswered.push(settled.clone()),
            }
            if let Some((to, kept)) = &answered {
                let flags = *flags.get_or_insert_with(|| open_flags(memory, call));
                if creates(memory, table, call) {
                    let parent = dirname(to).to_owned();
                    if !self.made.contains(&parent) && session.make_parents(to) {
                        self.made.insert(parent);
                    }
                }
                if !kept {
                    // A credential: what only reads it is given the copy, and what could
                    // change it the account's own file, which drops the copy.
                    if swaps::changes(table, flags) {
                        self.staging.wrote(to);
                    } else if swaps::copyable(table)
                        && self.staging.root().is_some_and(|root| {
                            session.may_copy(&from_os(root.as_os_str()), &[], true)
                        })
                        && let Some(copy) = self
                            .staging
                            .reading(to, &|at, held, write| session.may_copy(at, held, write))
                    {
                        instead = copy.to_string_lossy().into_owned();
                    }
                }
            }
            *reached.last_mut().expect("pushed above") = Some(instead.clone());
            if instead == named {
                continue;
            }
            if confined(memory, call) {
                if answered.is_none() {
                    continue;
                }
                tracing::warn!(
                    "openat2 insisted on a resolution {instead} cannot be given; failing it"
                );
                return Ok(Some(Verdict::Fail(libc::EIO)));
            }
            match plant(memory, call, taken, arg.path, &instead) {
                Some(room) => taken += room,
                None if answered.is_none() => continue,
                None => {
                    tracing::warn!("{} could not be given {instead}; failing it", call.name);
                    return Ok(Some(Verdict::Fail(libc::EIO)));
                }
            }
        }
        // A rename or link that an answered path has put across two filesystems is done here,
        // as the kernel would have done it on one, and the call skipped with its outcome. Only
        // between an answered path and one beside where the agent named it -- the temporary
        // file a CLI renames onto its credential, the backup it links it to: this process is
        // outside the agent's walls, and moves nothing it was not asked to answer. Never in
        // the mirror, whose every change is the target's first.
        if !answered_in.is_empty()
            && !mirrored
            && unanswered
                .iter()
                .all(|path| answered_in.iter().any(|dir| dir == dirname(path)))
            && let Some(moving) = Moving::of(call.name, call.args[4])
            && let [Some(from), Some(to)] = &reached[..]
        {
            let unique = format!("coganchor-{:08x}", rand::random::<u32>());
            let may: &crate::beneath::May = &|at, held, write| session.may_copy(at, held, write);
            match moving.across(from, to, &unique, may) {
                Ok(false) => {}
                // Skipped, and answered as having succeeded.
                Ok(true) => return Ok(Some(Verdict::Fail(0))),
                Err(why) => {
                    return Ok(Some(Verdict::Fail(why.raw_os_error().unwrap_or(libc::EIO))));
                }
            }
        }
        Ok(None)
    }
}

/// The flags an `open` asked for: from its register, or from the front of an `openat2`'s
/// `struct open_how` (`None` where that cannot be read, and for every other call).
fn open_flags(memory: &dyn Memory, call: &Call) -> Option<u64> {
    match call.name {
        "open" => Some(call.args[1]),
        "openat" => Some(call.args[2]),
        "creat" => Some(CREAT_FLAGS),
        "openat2" => memory
            .read_mem(call.args[2], OPEN_HOW_FLAGS)
            .ok()
            .and_then(|raw| raw.try_into().ok().map(u64::from_le_bytes)),
        _ => None,
    }
}

/// Whether a stopped call may make something at a path it names (`_creates`).
fn creates(memory: &dyn Memory, table: &PathCall, call: &Call) -> bool {
    if table.makes {
        return true;
    }
    match call.name {
        "open" => call.args[1] & O_CREAT != 0,
        "openat" => call.args[2] & O_CREAT != 0,
        "openat2" => memory
            .read_mem(call.args[2], OPEN_HOW_FLAGS)
            .ok()
            .and_then(|raw| raw.try_into().ok().map(u64::from_le_bytes))
            .is_some_and(|flags| flags & O_CREAT != 0),
        _ => false,
    }
}

/// Whether an `openat2` asked for a resolution an answered path cannot be given.
fn confined(memory: &dyn Memory, call: &Call) -> bool {
    if call.name != "openat2" {
        return false;
    }
    memory
        .read_mem(call.args[2], OPEN_HOW_RESOLVE + 8)
        .ok()
        .and_then(|raw| {
            raw.get(OPEN_HOW_RESOLVE..OPEN_HOW_RESOLVE + 8)
                .map(|w| u64::from_le_bytes(w.try_into().unwrap()))
        })
        .is_some_and(|resolve| resolve & RESOLVE_CONFINED != 0)
}

/// `renameat2`'s `RENAME_NOREPLACE`, which the target's `rename` can honour (`replace`).
const RENAME_NOREPLACE: u64 = 1;

/// Which two-path mutation [`Handler::relate`] replays.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Relate {
    Link {
        follow: bool,
    },
    /// A rename, with `renameat2`'s flags.
    Rename(u64),
}

/// The handlers proper, over one tracee and one session.
struct Handler<'a> {
    memory: &'a dyn Memory,
    session: &'a dyn Session,
    /// The call's entry in the path table.
    table: Option<&'a PathCall>,
}

impl Handler<'_> {
    fn handle(&self, call: &mut Call) -> Step<Outcome> {
        let a = call.args;
        let cwd = AT_FDCWD;
        let verdict = match call.name {
            "execve" => return Ok(Outcome::Exec(self.exec(call, None, 0, a[1], a[2])?)),
            "execveat" => {
                return Ok(Outcome::Exec(self.exec(
                    call,
                    Some(call.fd(0)),
                    1,
                    a[2],
                    a[3],
                )?));
            }
            "open" => self.prepare_open(self.path(cwd, a[0])?, a[1])?,
            "openat" => self.prepare_open(self.path(call.fd(0), a[1])?, a[2])?,
            "openat2" => {
                let path = self.path(call.fd(0), a[1])?;
                let raw = self.memory.read_mem(a[2], OPEN_HOW_FLAGS)?;
                let flags = raw.try_into().map(u64::from_le_bytes).unwrap_or(0);
                self.prepare_open(path, flags)?
            }
            "creat" => self.prepare_open(self.path(cwd, a[0])?, CREAT_FLAGS)?,
            "chdir" => {
                if let Some(path) = self.path(cwd, a[0])?
                    && self.session.remote(&path).is_some()
                {
                    self.session.ensure_directory(&path)?;
                }
                Verdict::Allow
            }
            "mkdir" => self.make_dir(self.path(cwd, a[0])?, a[1])?,
            "mkdirat" => self.make_dir(self.path(call.fd(0), a[1])?, a[2])?,
            "rmdir" => self.remove(self.path(cwd, a[0])?, true)?,
            "unlink" => self.remove(self.path(cwd, a[0])?, false)?,
            "unlinkat" => self.remove(self.path(call.fd(0), a[1])?, a[2] & AT_REMOVEDIR != 0)?,
            "rename" => self.relate(
                self.path(cwd, a[0])?,
                self.path(cwd, a[1])?,
                Relate::Rename(0),
            )?,
            "renameat" => self.relate(
                self.path(call.fd(0), a[1])?,
                self.path(call.fd(2), a[3])?,
                Relate::Rename(0),
            )?,
            "renameat2" => self.relate(
                self.path(call.fd(0), a[1])?,
                self.path(call.fd(2), a[3])?,
                Relate::Rename(a[4]),
            )?,
            "link" => self.relate(
                self.path(cwd, a[0])?,
                self.path(cwd, a[1])?,
                Relate::Link { follow: false },
            )?,
            "linkat" => self.relate(
                self.path(call.fd(0), a[1])?,
                self.path(call.fd(2), a[3])?,
                Relate::Link {
                    follow: a[4] & libc::AT_SYMLINK_FOLLOW as u64 != 0
                        && !(a[4] & libc::AT_EMPTY_PATH as u64 != 0
                            && cstring(self.memory, a[1]).is_some_and(|path| path.is_empty())),
                },
            )?,
            "symlink" => self.make_symlink(cstring(self.memory, a[0]), self.path(cwd, a[1])?)?,
            "symlinkat" => {
                self.make_symlink(cstring(self.memory, a[0]), self.path(call.fd(1), a[2])?)?
            }
            "mknod" => self.make_node(self.path(cwd, a[0])?, a[1])?,
            "mknodat" => self.make_node(self.path(call.fd(0), a[1])?, a[2])?,
            "chmod" => self.change_mode(self.path(cwd, a[0])?, a[1], false)?,
            "fchmodat" => self.change_mode(self.path(call.fd(0), a[1])?, a[2], false)?,
            "fchmodat2" => self.change_mode(
                self.path(call.fd(0), a[1])?,
                a[2],
                a[3] & AT_SYMLINK_NOFOLLOW != 0,
            )?,
            "truncate" => self.truncate(self.path(cwd, a[0])?)?,
            "utimensat" => self.timing(call, Some(0), 1, 2, Times::Timespec)?,
            "utimes" => self.timing(call, None, 0, 1, Times::Timeval)?,
            "futimesat" => self.timing(call, Some(0), 1, 2, Times::Timeval)?,
            "utime" => self.timing(call, None, 0, 1, Times::Utimbuf)?,
            "connect" => self.connect(call)?,
            name => {
                // A lookup, or one of the calls whose change stays in the mirror.
                let Some(table) = self.table else {
                    return Ok(Outcome::Verdict(Verdict::Allow));
                };
                let Some(first) = table.args.first() else {
                    return Ok(Outcome::Verdict(Verdict::Allow));
                };
                let dirfd = first.dirfd.map_or(cwd, |i| call.fd(i));
                let path = self.path(dirfd, a[first.path])?;
                if KEEPS.contains(&name)
                    && let Some(path) = &path
                    && self.session.remote(path).is_some()
                {
                    let nofollow = matches!(name, "lchown" | "lsetxattr" | "lremovexattr")
                        || (name == "fchownat" && a[4] & AT_SYMLINK_NOFOLLOW != 0);
                    if nofollow {
                        let entry = self.session.ensure_path(path)?;
                        if self.session.is_link(&entry)? {
                            return Ok(Outcome::Verdict(Verdict::Allow));
                        }
                    }
                    self.session.ensure_content(path)?;
                }
                self.peek(path.as_deref())?
            }
        };
        Ok(Outcome::Verdict(verdict))
    }

    /// The path an argument names, as this machine spells it (`_path`).
    fn path(&self, dirfd: i32, addr: u64) -> Step<Option<String>> {
        Ok(raw(self.memory, dirfd, addr)?.map(|p| self.session.canonical(&p)))
    }

    fn is_remote(&self, path: &Option<String>) -> Option<String> {
        path.as_deref()
            .filter(|p| self.session.remote(p).is_some())
            .map(str::to_owned)
    }

    fn peek(&self, path: Option<&str>) -> Step<Verdict> {
        if let Some(path) = path
            && self.session.remote(path).is_some()
        {
            self.session.ensure_path(path)?;
        }
        Ok(Verdict::Allow)
    }

    /// Makes a local `open` of a mirror path behave as one on the target would.
    fn prepare_open(&self, path: Option<String>, flags: u64) -> Step<Verdict> {
        let Some(path) = self.is_remote(&path) else {
            return Ok(Verdict::Allow);
        };
        let shadow = self.session;
        let entry = shadow.ensure_path(&path)?;
        let nofollow = flags & libc::O_NOFOLLOW as u64 != 0;
        if flags & libc::O_PATH as u64 != 0 {
            if !nofollow {
                shadow.ensure_inside(&entry, false)?;
            }
            return Ok(Verdict::Allow);
        }
        let create = flags & O_CREAT != 0;
        let exclusive = create && flags & O_EXCL != 0;
        let path = if nofollow || exclusive {
            match shadow.is_link(&entry) {
                // The kernel returns the open's own errno. Nothing was opened for writing.
                Ok(link) if link || exclusive => return Ok(Verdict::Allow),
                Err(why) if create && why.errno == libc::ENOENT => {}
                found => {
                    found?;
                }
            }
            entry
        } else {
            shadow.ensure_inside(&entry, create)?
        };
        if flags & ARCH.o_directory as u64 != 0 {
            shadow.ensure_directory(&path)?;
            return Ok(Verdict::Allow);
        }
        if !(flags & O_TRUNC != 0 && flags & O_ACCMODE == O_WRONLY)
            && let Err(why) = shadow.ensure_content(&path)
            && !(create && why.errno == libc::ENOENT)
        {
            return Err(why.into());
        }
        if flags & (O_WRONLY | O_RDWR | O_CREAT) != 0 && shadow.writes() {
            shadow.note_write(&path);
        }
        Ok(Verdict::Allow)
    }

    /// Performs a mutation on the target, its errno the syscall's (`_replay`).
    fn replay(&self, op: Op, request: Meta) -> Verdict {
        match self.session.replay_mutation(op, request) {
            Ok(_) => Verdict::Allow,
            Err(error) => Verdict::fails(error.errno),
        }
    }

    fn make_dir(&self, path: Option<String>, mode: u64) -> Step<Verdict> {
        let Some(path) = self.is_remote(&path) else {
            return Ok(Verdict::Allow);
        };
        if !self.session.writes() {
            return Ok(Verdict::Fail(libc::EACCES));
        }
        let path = self.session.ensure_path(&path)?;
        let request = meta! {
            "path" => path,
            "mode" => mode & 0o7777,
            "parents" => false,
        };
        Ok(self.replay(Op::Mkdir, request))
    }

    fn remove(&self, path: Option<String>, is_dir: bool) -> Step<Verdict> {
        let Some(path) = self.is_remote(&path) else {
            return Ok(Verdict::Allow);
        };
        if !self.session.writes() {
            return Ok(Verdict::Fail(libc::EACCES));
        }
        let op = if is_dir { Op::Rmdir } else { Op::Unlink };
        Ok(self.replay(op, meta! {"path" => path}))
    }

    /// Replays a two-path mutation (`rename`, `link`) on the target, then mirrors it.
    fn relate(&self, source: Option<String>, target: Option<String>, how: Relate) -> Step<Verdict> {
        let (Some(source), Some(target)) = (source, target) else {
            return Ok(Verdict::Allow);
        };
        let (from, to) = (self.session.remote(&source), self.session.remote(&target));
        match (from, to) {
            (None, None) => return Ok(Verdict::Allow),
            (Some(_), Some(_)) => {}
            _ => return Ok(Verdict::Fail(libc::EXDEV)),
        }
        if !self.session.writes() {
            return Ok(Verdict::Fail(libc::EACCES));
        }
        let flags = match how {
            Relate::Rename(flags) if flags & !RENAME_NOREPLACE != 0 => {
                // An exchange or a whiteout has no `RENAME` to be replayed as; refused as a
                // filesystem without them refuses, so callers fall back.
                return Ok(Verdict::Fail(libc::EINVAL));
            }
            Relate::Rename(flags) => flags,
            Relate::Link { .. } => 0,
        };
        let source = self.session.ensure_path(&source)?;
        let target = self.session.ensure_path(&target)?;
        if let Relate::Link { follow } = how {
            let source = if follow {
                self.session.ensure_inside(&source, false)?
            } else {
                if self.session.is_link(&source)? {
                    return Ok(Verdict::Fail(libc::EOPNOTSUPP));
                }
                source
            };
            self.session.ensure_content(&source)?;
            return Ok(self.replay(Op::Link, meta! {"src" => source, "dst" => target}));
        }
        let replace = flags & RENAME_NOREPLACE == 0;
        let verdict = self.replay(
            Op::Rename,
            meta! {"src" => source.as_str(), "dst" => target.as_str(), "replace" => replace},
        );
        if verdict == Verdict::Allow {
            self.session.note_renamed(&source, &target);
        }
        Ok(verdict)
    }

    fn make_symlink(&self, target: Option<String>, path: Option<String>) -> Step<Verdict> {
        let (Some(target), Some(path)) = (target, self.is_remote(&path)) else {
            return Ok(Verdict::Allow);
        };
        if !self.session.writes() {
            return Ok(Verdict::Fail(libc::EACCES));
        }
        let path = self.session.ensure_path(&path)?;
        Ok(self.replay(Op::Symlink, meta! {"target" => target, "path" => path}))
    }

    /// Makes room for a node; a plain file reaches the target with the next flush, while a
    /// pipe, socket or device stays in the mirror.
    fn make_node(&self, path: Option<String>, mode: u64) -> Step<Verdict> {
        let Some(path) = self.is_remote(&path) else {
            return Ok(Verdict::Allow);
        };
        if !self.session.writes() {
            return Ok(Verdict::Fail(libc::EACCES));
        }
        let path = self.session.ensure_path(&path)?;
        if matches!(mode & S_IFMT, 0 | S_IFREG) {
            self.session.note_write(&path);
        }
        Ok(Verdict::Allow)
    }

    /// For an entry-only metadata change on a link, let the native syscall answer.
    fn metadata_operand(&self, path: &str, nofollow: bool) -> Step<Option<String>> {
        if !self.session.writes() {
            return Err(Halt::Errno(libc::EACCES));
        }
        if nofollow {
            let entry = self.session.ensure_path(path)?;
            return Ok((!self.session.is_link(&entry)?).then_some(entry));
        }
        Ok(Some(self.session.ensure_inside(path, false)?))
    }

    fn change_mode(&self, path: Option<String>, mode: u64, nofollow: bool) -> Step<Verdict> {
        let Some(path) = self.is_remote(&path) else {
            return Ok(Verdict::Allow);
        };
        let Some(path) = self.metadata_operand(&path, nofollow)? else {
            return Ok(Verdict::Allow);
        };
        Ok(self.replay(Op::Chmod, meta! {"path" => path, "mode" => mode & 0o7777}))
    }

    /// Truncation reshapes local content, which the next flush pushes: no call of its own.
    fn truncate(&self, path: Option<String>) -> Step<Verdict> {
        let Some(path) = self.is_remote(&path) else {
            return Ok(Verdict::Allow);
        };
        if !self.session.writes() {
            return Ok(Verdict::Fail(libc::EACCES));
        }
        let path = self.session.ensure_inside(&path, false)?;
        self.session.ensure_content(&path)?;
        self.session.note_write(&path);
        Ok(Verdict::Allow)
    }

    /// One of the calls setting a file's times, replayed on the target.
    fn timing(
        &self,
        call: &Call,
        descriptor: Option<usize>,
        argument: usize,
        given: usize,
        shape: Times,
    ) -> Step<Verdict> {
        let dirfd = descriptor.map_or(AT_FDCWD, |i| call.fd(i));
        let address = call.args[argument];
        // No path at all is the descriptor's own file: `futimens(fd)` is `utimensat(fd, NULL)`.
        let path = if address != 0 || dirfd == AT_FDCWD {
            self.path(dirfd, address)?
        } else {
            fd_path(self.memory, dirfd)
        };
        let Some(path) = self.is_remote(&path) else {
            return Ok(Verdict::Allow);
        };
        let pointer = call.args[given];
        let raw = if pointer == 0 {
            None
        } else {
            Some(self.memory.read_mem(pointer, shape.size())?)
        };
        let (atime, mtime) = decode_times(shape, raw.as_deref(), self.session.now_ns());
        if atime.is_none() && mtime.is_none() {
            return Ok(Verdict::Allow); // both omitted: no change at all
        }
        let nofollow = call.name == "utimensat" && call.args[3] & AT_SYMLINK_NOFOLLOW != 0;
        let Some(path) = self.metadata_operand(&path, nofollow)? else {
            return Ok(Verdict::Allow);
        };
        let request = meta! {
            "path" => path,
            "atime_ns" => atime.map_or(Value::Null, Value::from),
            "mtime_ns" => mtime.map_or(Value::Null, Value::from),
        };
        Ok(self.replay(Op::Utime, request))
    }

    /// Points a `connect` the network proxy takes at its loopback listener, in place.
    fn connect(&self, call: &mut Call) -> Step<Verdict> {
        let (address, length) = (call.args[1], call.args[2]);
        if address == 0 || length < 8 {
            return Ok(Verdict::Allow);
        }
        let Ok(raw) = self.memory.read_mem(address, length.min(28) as usize) else {
            return Ok(Verdict::Allow);
        };
        let Some(endpoint) = decode_sockaddr(&raw) else {
            return Ok(Verdict::Allow);
        };
        let Some(redirected) = self.session.redirect(endpoint.addr) else {
            return Ok(Verdict::Allow);
        };
        let Some(instead) = redirected? else {
            return Ok(Verdict::Allow);
        };
        let Some(blob) = encode_sockaddr(endpoint.family, instead) else {
            return Ok(Verdict::Allow);
        };
        if self.memory.write_mem(address, &blob).is_err() {
            return Ok(Verdict::Allow);
        }
        call.set_arg(2, blob.len() as u64);
        Ok(Verdict::Allow)
    }

    /// Reads an exec's program: absolute, magic links followed, tidied, then settled.
    fn exec(
        &self,
        call: &Call,
        dirfd: Option<i32>,
        path_arg: usize,
        argv: u64,
        envp: u64,
    ) -> Step<ExecAsk> {
        let named = raw(self.memory, dirfd.unwrap_or(AT_FDCWD), call.args[path_arg])?;
        let resolved = named.as_deref().map(|n| self.session.canonical(n));
        Ok(ExecAsk {
            named,
            resolved,
            path_arg,
            argv,
            envp,
        })
    }
}

#[cfg(test)]
mod tests;

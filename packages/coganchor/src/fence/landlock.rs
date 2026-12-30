//! Landlock: the paths and TCP ports a process tree may use. Port of
//! `hmz.coganchor.linux.landlock`. [Unit 4]
//!
//! Spoken in raw syscalls rather than through the `landlock` crate: the crate's
//! compatibility layer decides on its own which rights to drop on an older kernel, where this
//! has to grant exactly the masks the Python grants (a right too new for the kernel dropped,
//! network rules never dropped), and to grant the very descriptors [`Fence::ready`] opened
//! and checked rather than look a path up again.
//!
//! A fence's pseudo-terminals ([`Terminals`]) are a `devpts` of its own where this machine
//! lends a user namespace ([`offered`]): the child mounts it in a user and mount namespace of
//! its own just before its ruleset, and grants it as mounted ([`Devpts`]).
//!
//! [`Fence::ready`]: crate::fence::Fence::ready

use std::ffi::{CStr, CString};
use std::io;

use crate::fence::policy::{PTS, last_os_error};
use std::os::fd::{AsRawFd, FromRawFd, OwnedFd, RawFd};
use std::os::unix::ffi::OsStrExt;
use std::path::{Path, PathBuf};
use std::sync::OnceLock;

use crate::fence::hidden::Hidden;
use crate::fence::{Able, Terminals, loopback, netfilter};

// One number apiece on every architecture.
const NR_CREATE_RULESET: libc::c_long = 444;
const NR_ADD_RULE: libc::c_long = 445;
const NR_RESTRICT_SELF: libc::c_long = 446;

const CREATE_RULESET_VERSION: u32 = 1 << 0;
const RULE_PATH_BENEATH: libc::c_int = 1;
const RULE_NET_PORT: libc::c_int = 2;

// `LANDLOCK_ACCESS_FS_*`, from <linux/landlock.h>.
const FS_EXECUTE: u64 = 1 << 0;
const FS_WRITE_FILE: u64 = 1 << 1;
const FS_READ_FILE: u64 = 1 << 2;
const FS_READ_DIR: u64 = 1 << 3;
const FS_REFER: u64 = 1 << 13; // ABI 2
const FS_TRUNCATE: u64 = 1 << 14; // ABI 3
const FS_IOCTL_DEV: u64 = 1 << 15; // ABI 5
/// The thirteen rights ABI 1 already had, `EXECUTE` through `MAKE_SYM`.
const FS_ABI1: u64 = (1 << 13) - 1;
/// The rights that mean anything on a file rather than a directory.
const FS_FILE: u64 = FS_EXECUTE | FS_WRITE_FILE | FS_READ_FILE | FS_TRUNCATE | FS_IOCTL_DEV;
/// What "read" grants: open and list, and run what is there.
const FS_READ: u64 = FS_EXECUTE | FS_READ_FILE | FS_READ_DIR;
/// The first ABI that can govern truncating a file. Before it, a file that may only be read
/// can still be emptied through its path, so no fence on paths is held with less.
pub const FS_ABI: u32 = 3;

// `LANDLOCK_ACCESS_NET_*`, ABI 4.
const NET_BIND_TCP: u64 = 1 << 0;
const NET_CONNECT_TCP: u64 = 1 << 1;
/// The first ABI that can govern TCP at all.
pub const NET_ABI: u32 = 4;

// `LANDLOCK_SCOPE_*`, ABI 6.
const SCOPE_ABSTRACT_UNIX_SOCKET: u64 = 1 << 0;
const SCOPE_SIGNAL: u64 = 1 << 1;
/// The first ABI that confines signals and abstract Unix sockets to the ruleset.
pub const SCOPE_ABI: u32 = 6;

/// Why a path is left out of a ruleset rather than failing it (`_UNREACHABLE`).
const UNREACHABLE: [i32; 4] = [libc::ENOENT, libc::ENOTDIR, libc::EACCES, libc::ELOOP];

/// How many rulesets Landlock stacks on one process at most (`LANDLOCK_MAX_NUM_LAYERS`).
const LAYERS: usize = 16;

/// `DEVPTS_SUPER_MAGIC`: what `fstatfs` says of a `devpts`.
const DEVPTS_MAGIC: libc::c_long = 0x1cd1;

/// The device number of a `devpts`'s own `ptmx` (`TTYAUX_MAJOR`, 2), which opens a new
/// terminal rather than being one.
const DEVPTS_PTMX: (u32, u32) = (5, 2);

/// How a fence's own `devpts` is mounted: anyone may open its `ptmx`, as anyone may this
/// machine's `/dev/ptmx`, and each terminal in it is its opener's, which its group may write
/// to, as a login's is.
const DEVPTS_OPTIONS: &CStr = c"newinstance,ptmxmode=0666,mode=620";

/// `struct landlock_path_beneath_attr`, which the kernel declares packed.
#[repr(C, packed)]
struct PathBeneath {
    allowed_access: u64,
    parent_fd: i32,
}

/// `struct landlock_net_port_attr`.
#[repr(C)]
struct NetPort {
    allowed_access: u64,
    port: u64,
}

/// `struct landlock_ruleset_attr`, as far as ABI 6.
#[repr(C)]
struct RulesetAttr {
    handled_access_fs: u64,
    handled_access_net: u64,
    scoped: u64,
}

/// The ABI version this kernel speaks, 0 where it has no Landlock.
pub fn abi() -> u32 {
    static ABI: OnceLock<u32> = OnceLock::new();
    *ABI.get_or_init(|| {
        // SAFETY: asking for the version passes no memory.
        let done = unsafe {
            libc::syscall(
                NR_CREATE_RULESET,
                std::ptr::null::<libc::c_void>(),
                0usize,
                CREATE_RULESET_VERSION,
            )
        };
        u32::try_from(done).unwrap_or(0)
    })
}

/// Whether a ruleset can be enforced here: ABI 3, or ABI 4 where it governs TCP.
pub fn available(net: bool) -> bool {
    abi() >= if net { NET_ABI } else { FS_ABI }
}

/// Whether this kernel can confine signals and abstract Unix sockets to the ruleset.
pub fn scopes_sockets() -> bool {
    abi() >= SCOPE_ABI
}

/// What this machine answers of each thing a Landlock fence needs: what [`able`] is decided
/// from, and what a refusal names ([`lacks`]).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct Probes {
    /// The ABI this kernel speaks, 0 where it has none or does not say ([`abi`]).
    pub abi: u32,
    /// Whether the process filter every wall holds can be installed here
    /// ([`netfilter::filterable`]).
    pub filter: bool,
    /// Whether seccomp user notification is available, which stops every `bind` and `listen`
    /// inside a fence that cuts the network ([`netfilter::notifiable`]).
    pub notify: bool,
    /// Whether `pidfd_getfd` works here, which the supervisor answering those takes the
    /// caller's socket with ([`loopback::pidfd_getfd`]).
    pub pidfd_getfd: bool,
    /// Yama's `ptrace_scope`, where this kernel has Yama and it reads
    /// ([`loopback::ptrace_scope`]).
    pub ptrace_scope: Option<i64>,
}

/// What this machine answers, asked once per process, so that what is decided and what a
/// refusal says are read off the same answer: a `ptrace_scope` changed since is seen once the
/// process starts again.
pub(crate) fn probes() -> &'static Probes {
    static PROBES: OnceLock<Probes> = OnceLock::new();
    PROBES.get_or_init(|| Probes {
        abi: abi(),
        filter: netfilter::filterable(),
        notify: netfilter::notifiable(),
        pidfd_getfd: loopback::pidfd_getfd(),
        ptrace_scope: loopback::ptrace_scope(),
    })
}

/// Why Landlock cannot hold a fence on a machine whose probes answer `probes`, cutting the
/// network too where `net`, as a refusal says it: what such a fence needs, then each thing the
/// machine lacks of it; None where it holds the fence. Paths need ABI 3 and the process filter;
/// the network also needs ABI 4, user notification and a supervisor able to take a tracee's
/// descriptor: `pidfd_getfd`, and a `ptrace_scope` below [`loopback::ADMIN_ONLY`] where Yama
/// says one. Without the process filter nothing more is named for the network: no Landlock
/// fence holds without it, and [`deciding`] does not ask the probes those would come from.
pub(crate) fn lacks(probes: &Probes, net: bool) -> Option<String> {
    let need = if net { NET_ABI } else { FS_ABI };
    let mut wanting: Vec<String> = Vec::new();
    if probes.abi == 0 {
        wanting.push("this kernel has no Landlock".to_owned());
    } else if probes.abi < need {
        let what = if net {
            "cutting the network needs"
        } else {
            "paths need"
        };
        wanting.push(format!(
            "this kernel has Landlock ABI {}, and {what} {need}",
            probes.abi
        ));
    }
    if !probes.filter {
        wanting.push("a seccomp filter cannot be installed here".to_owned());
    }
    if net && probes.filter {
        if !probes.notify {
            wanting.push("seccomp user notification is not available".to_owned());
        }
        if !probes.pidfd_getfd {
            wanting.push("pidfd_getfd is not available".to_owned());
        }
        if let Some(scope) = probes
            .ptrace_scope
            .filter(|scope| *scope >= loopback::ADMIN_ONLY)
        {
            wanting.push(format!(
                "ptrace_scope is {scope}, and a supervisor needs it below {}",
                loopback::ADMIN_ONLY
            ));
        }
    }
    if wanting.is_empty() {
        return None;
    }
    let needs = if net {
        format!("Landlock ABI {NET_ABI} (Linux 6.7 or later) and seccomp to cut the network")
    } else {
        format!(
            "Landlock ABI {FS_ABI} (Linux 6.2 or later, with landlock in its lsm= list) and seccomp"
        )
    };
    Some(format!("{needs} ({})", wanting.join("; ")))
}

/// Landlock's probes as deciding and refusing a fence need them: as answered once ([`probes`])
/// where the process filter can be installed. Where it cannot, Landlock holds nothing whatever
/// else answers, and [`lacks`] names the ABI and the filter alone, so the probes of user
/// notification and `pidfd_getfd`, which run in a child, are not asked: both are given as no,
/// and Yama's setting as unread. `fence.able`'s report still asks every probe where Landlock is
/// tried.
pub(crate) fn deciding() -> Probes {
    if netfilter::filterable() {
        return *probes();
    }
    Probes {
        abi: abi(),
        filter: false,
        notify: false,
        pidfd_getfd: false,
        ptrace_scope: None,
    }
}

/// What this machine can fence with Landlock: what it lacks nothing for ([`lacks`]), as its
/// probes answered once ([`deciding`]).
pub fn able() -> Able {
    let probes = deciding();
    Able {
        fs: lacks(&probes, false).is_none(),
        net: lacks(&probes, true).is_none(),
    }
}

/// What this machine can give a Landlock fence of pseudo-terminals, asked once:
/// [`Terminals::Own`] where a child can make a user and mount namespace of its own and mount a
/// `devpts` in it, as [`Devpts`] does; [`Terminals::Outer`] where this process is inside a
/// Landlock domain already ([`nested`]), which refuses every mount; [`Terminals::Withheld`]
/// otherwise -- no user namespace lent, or none in which a mount is allowed.
pub fn offered() -> Terminals {
    static OFFERED: OnceLock<Terminals> = OnceLock::new();
    *OFFERED.get_or_init(|| {
        let devpts = Devpts::of_user();
        // SAFETY: the child calls only async-signal-safe syscalls, on what was made before the
        // fork, and leaves with `_exit`: a process with threads may fork it.
        let pid = unsafe { libc::fork() };
        if pid == 0 {
            let code = match devpts.namespace.entered().and_then(|()| devpts.mount()) {
                Ok(()) => 0,
                Err(_) if nested() => 2,
                Err(_) => 1,
            };
            // SAFETY: leaving the forked child at once.
            unsafe { libc::_exit(code) };
        }
        let mut status = 0;
        // SAFETY: `status` is a valid out-pointer.
        while pid > 0 && unsafe { libc::waitpid(pid, &mut status, libc::__WALL) } != pid {
            if io::Error::last_os_error().raw_os_error() != Some(libc::EINTR) {
                return Terminals::Withheld;
            }
        }
        match (pid > 0 && libc::WIFEXITED(status)).then(|| libc::WEXITSTATUS(status)) {
            Some(0) => Terminals::Own,
            Some(2) => Terminals::Outer,
            _ => Terminals::Withheld,
        }
    })
}

/// Whether this process is inside a Landlock domain already, whose mounts Landlock refuses.
///
/// Landlock has no call that says so, but it stacks at most [`LAYERS`] rulesets on a process,
/// a limit unchanged since it began: a process that can add fewer has one above it. Asked in a
/// child of its own, walled in for nothing, it can err only one way -- were the limit raised, a
/// nested process would be taken for one that is not, whose mount was refused, and so its
/// fence would hold no pseudo-terminal, never a wider grant.
fn nested() -> bool {
    // SAFETY: integer arguments only.
    if unsafe { libc::prctl(libc::PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) } != 0 {
        return false;
    }
    let attr = RulesetAttr {
        handled_access_fs: FS_EXECUTE,
        handled_access_net: 0,
        scoped: 0,
    };
    for _ in 0..LAYERS {
        // SAFETY: `attr` outlives the call; ABI 1 reads its first 8 bytes.
        let ruleset =
            unsafe { libc::syscall(NR_CREATE_RULESET, &attr as *const RulesetAttr, 8usize, 0u32) };
        if ruleset < 0 {
            return false;
        }
        // SAFETY: integer arguments only.
        let done = unsafe { libc::syscall(NR_RESTRICT_SELF, ruleset as RawFd, 0u32) };
        let errno = io::Error::last_os_error().raw_os_error();
        // SAFETY: the kernel returned it, and nothing else holds it.
        unsafe { libc::close(ruleset as RawFd) };
        if done != 0 {
            return errno == Some(libc::E2BIG);
        }
    }
    false
}

/// A `devpts` of the fence's own, as a child mounts it ([`Terminals::Own`]): in a user and
/// mount namespace it makes of its own just before its ruleset, the user's own uid and gid
/// mapped and `setgroups` denied, at `/dev/pts`, where `/dev/ptmx` opens it. The namespace's
/// mounts stay as the kernel copies them for a user namespace: they receive what this machine
/// mounts later, an automount among them, as the user's do, and send nothing out. Made before
/// the fork, so that the child allocates nothing to mount it.
#[derive(Debug)]
pub struct Devpts {
    at: CString,
    namespace: Namespace,
}

/// A user and mount namespace a child makes of its own, as [`Devpts`] says of it.
#[derive(Debug)]
pub struct Namespace {
    uid_map: CString,
    gid_map: CString,
}

impl Devpts {
    /// What mounts one for the user this process runs as.
    pub fn of_user() -> Devpts {
        Devpts {
            at: CString::new(PTS).expect("a path without NUL"),
            namespace: Namespace::of_user(),
        }
    }

    /// Mounts it in the namespace entered before: raw syscalls on what was made before, which a
    /// child forked from threads may call. The call that failed, and its errno.
    fn mount(&self) -> Result<(), Failed> {
        // SAFETY: NUL-terminated strings alive for the call.
        let mounted = unsafe {
            libc::mount(
                c"devpts".as_ptr(),
                self.at.as_ptr(),
                c"devpts".as_ptr(),
                libc::MS_NOSUID | libc::MS_NOEXEC,
                DEVPTS_OPTIONS.as_ptr().cast(),
            )
        };
        if mounted != 0 {
            return Err(("mount devpts", errno()));
        }
        Ok(())
    }

    /// Mounted, and opened as mounted, with no capability left to whatever runs next: what
    /// the ruleset grants written as the fence's pseudo-terminals.
    fn made(&self) -> io::Result<OwnedFd> {
        self.mount().map_err(|failed| said(failed, "a devpts"))?;
        // SAFETY: NUL-terminated and alive for the call.
        let fd = unsafe {
            libc::open(
                self.at.as_ptr(),
                libc::O_PATH | libc::O_DIRECTORY | libc::O_NOFOLLOW | libc::O_CLOEXEC,
            )
        };
        if fd < 0 {
            return Err(last_os_error(PTS));
        }
        // SAFETY: just opened, owned here.
        let held = unsafe { OwnedFd::from_raw_fd(fd) };
        // SAFETY: an all-zero `statfs` is a valid value to be overwritten.
        let mut seen: libc::statfs = unsafe { std::mem::zeroed() };
        // SAFETY: `seen` is a valid out-pointer.
        if unsafe { libc::fstatfs(held.as_raw_fd(), &mut seen) } != 0 {
            return Err(last_os_error(PTS));
        }
        if seen.f_type as libc::c_long != DEVPTS_MAGIC {
            return Err(io::Error::other(format!(
                "{PTS} is not the devpts just mounted"
            )));
        }
        Ok(held)
    }
}

impl Namespace {
    /// What makes one for the user this process runs as.
    pub fn of_user() -> Namespace {
        // SAFETY: neither call has preconditions.
        let (uid, gid) = unsafe { (libc::geteuid(), libc::getegid()) };
        Namespace {
            uid_map: CString::new(format!("{uid} {uid} 1")).expect("digits"),
            gid_map: CString::new(format!("{gid} {gid} 1")).expect("digits"),
        }
    }

    /// Makes it, this thread in it: raw syscalls, as [`Devpts::mount`] makes.
    fn entered(&self) -> Result<(), Failed> {
        // SAFETY: integer arguments only.
        if unsafe { libc::unshare(libc::CLONE_NEWUSER | libc::CLONE_NEWNS) } != 0 {
            return Err(("unshare(CLONE_NEWUSER | CLONE_NEWNS)", errno()));
        }
        for (path, line) in [
            (c"/proc/self/setgroups", c"deny"),
            (c"/proc/self/uid_map", self.uid_map.as_c_str()),
            (c"/proc/self/gid_map", self.gid_map.as_c_str()),
        ] {
            // SAFETY: NUL-terminated and alive for the calls.
            let fd = unsafe { libc::open(path.as_ptr(), libc::O_WRONLY | libc::O_CLOEXEC) };
            let bytes = line.to_bytes();
            // SAFETY: `bytes` is alive and as long as said; the descriptor was just opened.
            let wrote = fd >= 0
                && unsafe { libc::write(fd, bytes.as_ptr().cast(), bytes.len()) }
                    == bytes.len() as isize;
            let why = errno();
            if fd >= 0 {
                // SAFETY: opened above, and held by nothing else.
                unsafe { libc::close(fd) };
            }
            if !wrote {
                return Err(("writing the user namespace's maps", why));
            }
        }
        Ok(())
    }
}

/// The call that failed, and its errno.
type Failed = (&'static str, i32);

fn errno() -> i32 {
    io::Error::last_os_error()
        .raw_os_error()
        .unwrap_or(libc::EIO)
}

/// What failed giving the fence `what` of its own, as it is said.
fn said((call, errno): Failed, what: &str) -> io::Error {
    let desc = nix::errno::Errno::from_raw(errno).desc();
    let why = format!("{desc}, giving the fence {what} of its own");
    crate::fence::policy::os_said(errno, &why, call)
}

/// Empties every capability set of this process, which a user namespace of its own filled, and
/// refuses to go on where any is left, as bubblewrap's relay does ([`crate::fence::relay`]):
/// nothing the fence starts is to hold one, a caller of uid 0 included.
fn uncapped() -> io::Result<()> {
    crate::fence::uncap().map_err(|why| {
        crate::fence::policy::os_error(why.raw_os_error().unwrap_or(libc::EIO), "capset")
    })?;
    let [effective, permitted, inheritable] = crate::fence::capabilities()?;
    if effective | permitted | inheritable == 0 {
        return Ok(());
    }
    Err(io::Error::other(format!(
        "the fence's user namespace left it capabilities (effective {effective:#x}, permitted \
         {permitted:#x}, inheritable {inheritable:#x})"
    )))
}

/// Every filesystem right an ABI version can govern (`handled_fs`).
pub fn handled_fs(version: u32) -> u64 {
    let mut mask = if version >= 1 { FS_ABI1 } else { 0 };
    if version >= 2 {
        mask |= FS_REFER;
    }
    if version >= FS_ABI {
        mask |= FS_TRUNCATE;
    }
    if version >= 5 {
        mask |= FS_IOCTL_DEV;
    }
    mask
}

/// The rights one path is granted (`fs_rights`).
pub fn fs_rights(version: u32, write: bool, directory: bool) -> u64 {
    let rights = if write {
        handled_fs(version)
    } else {
        FS_READ & handled_fs(version)
    };
    if directory { rights } else { rights & FS_FILE }
}

/// A ruleset to restrict the calling thread, and everything it later starts, to.
#[derive(Debug, Default)]
pub struct Ruleset {
    /// Paths that may be read and executed.
    pub read: Vec<PathBuf>,
    /// Directories (opened `O_PATH`) that may also be written.
    pub write: Vec<OwnedFd>,
    /// TCP ports that may be connected to, where `net` governs the network.
    pub connect_ports: Vec<u16>,
    /// TCP ports that may be bound (0 for any ephemeral one), where `net` governs it.
    pub bind_ports: Vec<u16>,
    /// Whether to govern TCP at all.
    pub net: bool,
    /// Where the fence's pseudo-terminals are a `devpts` of its own ([`Terminals::Own`]): what
    /// mounts it, the one more path written.
    pub devpts: Option<Devpts>,
    /// Where the machine directory and those of ssh masters are hidden from it: the namespace that
    /// is done in, which its `devpts` is then mounted in too, and what lies over them.
    pub hidden: Option<(Namespace, Hidden)>,
}

impl Ruleset {
    /// Applies the ruleset to the calling thread, after setting `no_new_privs`. Call in a
    /// freshly forked child just before `execve`.
    ///
    /// A path that is not there, or cannot be reached to begin with, is left out rather than
    /// failing the call. On ABI 6 and later a signal, and a connection to an abstract Unix
    /// socket, cannot reach a process outside the ruleset. Where it has a [`Devpts`], the thread
    /// first moves into a user and mount namespace of its own with it mounted, holding no
    /// capability; one that cannot be made fails the call, never a wall without it. The
    /// terminal the thread holds as a standard stream, made outside ([`seat_terminals`]), is
    /// granted as the file it is, so that what runs can open it again through `/dev/stderr` or
    /// `/proc/self/fd/N` wherever this machine's `/dev/pts` is carved out.
    ///
    /// On every ABI the thread, and everything it starts, also cannot change another process's
    /// resource limits, nor the priority of a process group or of a user's processes, which no
    /// Landlock right governs ([`netfilter::process_program`]); where that filter cannot be
    /// installed the call fails.
    pub fn restrict_self(&self) -> io::Result<()> {
        let version = abi();
        if (!self.connect_ports.is_empty() || !self.bind_ports.is_empty()) && !self.net {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "ports were given for a ruleset that does not govern TCP",
            ));
        }
        if !available(self.net) {
            let needs = if self.net {
                format!("ABI {NET_ABI} to govern TCP")
            } else {
                format!("ABI {FS_ABI} to govern truncation")
            };
            return Err(io::Error::other(format!(
                "this kernel speaks Landlock ABI {version}; needs {needs}"
            )));
        }
        let scoped = if version >= SCOPE_ABI {
            SCOPE_ABSTRACT_UNIX_SOCKET | SCOPE_SIGNAL
        } else {
            0
        };
        let attr = RulesetAttr {
            handled_access_fs: handled_fs(version),
            handled_access_net: if self.net {
                NET_BIND_TCP | NET_CONNECT_TCP
            } else {
                0
            },
            scoped,
        };
        let size: usize = if scoped != 0 {
            24
        } else if self.net {
            16
        } else {
            8
        };
        let namespace = self.hidden.as_ref().map(|(namespace, _)| namespace);
        let namespace = namespace.or(self.devpts.as_ref().map(|one| &one.namespace));
        if let Some(namespace) = namespace {
            (namespace.entered()).map_err(|failed| said(failed, "a mount namespace"))?;
        }
        if let Some((_, hidden)) = &self.hidden {
            hidden.mount()?;
        }
        let own = self.devpts.as_ref().map(Devpts::made).transpose()?;
        if namespace.is_some() {
            uncapped()?;
        }
        // SAFETY: `attr` outlives the call and is at least `size` bytes.
        let done =
            unsafe { libc::syscall(NR_CREATE_RULESET, &attr as *const RulesetAttr, size, 0u32) };
        if done < 0 {
            return Err(last_os_error("landlock_create_ruleset"));
        }
        // SAFETY: the kernel just returned this descriptor, which nothing else owns.
        let ruleset = unsafe { OwnedFd::from_raw_fd(done as RawFd) };
        for path in &self.read {
            add_path(&ruleset, path, version)?;
        }
        for fd in self.write.iter().chain(&own) {
            add_held(&ruleset, fd.as_raw_fd(), version, true)?;
        }
        for fd in seat_terminals() {
            add_held(&ruleset, fd, version, true)?;
        }
        for (ports, right) in [
            (&self.connect_ports, NET_CONNECT_TCP),
            (&self.bind_ports, NET_BIND_TCP),
        ] {
            for port in ports {
                let rule = NetPort {
                    allowed_access: right,
                    port: u64::from(*port),
                };
                add_rule(&ruleset, RULE_NET_PORT, &rule as *const NetPort as *const _)?;
            }
        }
        // SAFETY: prctl with integer arguments only.
        if unsafe { libc::prctl(libc::PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) } != 0 {
            return Err(last_os_error("prctl(PR_SET_NO_NEW_PRIVS)"));
        }
        // SAFETY: integer arguments only.
        if unsafe { libc::syscall(NR_RESTRICT_SELF, ruleset.as_raw_fd(), 0u32) } < 0 {
            return Err(last_os_error("landlock_restrict_self"));
        }
        netfilter::install_process_filter()
    }
}

/// The standard streams that are a terminal of a `devpts`: the terminal this thread was
/// started on, which it holds already. Never a `devpts`'s `ptmx`, which opens a new terminal
/// rather than being one. Plain syscalls, as a child forked from threads may make.
fn seat_terminals() -> impl Iterator<Item = RawFd> {
    (0..3).filter(|&fd| {
        // SAFETY: all-zero `statfs` and `stat` are valid values to be overwritten.
        let (mut fs, mut seen): (libc::statfs, libc::stat) =
            unsafe { (std::mem::zeroed(), std::mem::zeroed()) };
        // SAFETY: valid out-pointers; a descriptor that is not open fails the call.
        let known = unsafe { libc::fstatfs(fd, &mut fs) == 0 && libc::fstat(fd, &mut seen) == 0 };
        known
            && fs.f_type as libc::c_long == DEVPTS_MAGIC
            && seen.st_mode & libc::S_IFMT == libc::S_IFCHR
            && (libc::major(seen.st_rdev), libc::minor(seen.st_rdev)) != DEVPTS_PTMX
    })
}

fn add_rule(ruleset: &OwnedFd, kind: libc::c_int, attr: *const libc::c_void) -> io::Result<()> {
    // SAFETY: `attr` points at the attribute struct `kind` names, alive for the call.
    let done = unsafe { libc::syscall(NR_ADD_RULE, ruleset.as_raw_fd(), kind, attr, 0u32) };
    if done < 0 {
        return Err(last_os_error("landlock_add_rule"));
    }
    Ok(())
}

/// Grants one path to read, or nothing where there is nothing there to grant.
fn add_path(ruleset: &OwnedFd, path: &Path, version: u32) -> io::Result<()> {
    let Ok(name) = CString::new(path.as_os_str().as_bytes()) else {
        return Ok(()); // a name with a NUL in it names nothing
    };
    // SAFETY: `name` is NUL-terminated and alive for the call.
    let fd = unsafe { libc::open(name.as_ptr(), libc::O_PATH | libc::O_CLOEXEC) };
    if fd < 0 {
        let why = io::Error::last_os_error();
        if why
            .raw_os_error()
            .is_some_and(|errno| UNREACHABLE.contains(&errno))
        {
            return Ok(());
        }
        return Err(crate::fence::policy::os_error(
            why.raw_os_error().unwrap_or(libc::EIO),
            path.to_string_lossy(),
        ));
    }
    // SAFETY: just opened, owned here.
    let held = unsafe { OwnedFd::from_raw_fd(fd) };
    add_held(ruleset, held.as_raw_fd(), version, false)
}

/// Grants the file or directory a descriptor holds, as it is.
fn add_held(ruleset: &OwnedFd, fd: RawFd, version: u32, write: bool) -> io::Result<()> {
    // SAFETY: an all-zero `stat` is a valid value to be overwritten.
    let mut seen: libc::stat = unsafe { std::mem::zeroed() };
    // SAFETY: `seen` is a valid out-pointer.
    if unsafe { libc::fstat(fd, &mut seen) } != 0 {
        return Err(last_os_error("fstat"));
    }
    let directory = seen.st_mode & libc::S_IFMT == libc::S_IFDIR;
    let rule = PathBeneath {
        allowed_access: fs_rights(version, write, directory),
        parent_fd: fd,
    };
    add_rule(
        ruleset,
        RULE_PATH_BENEATH,
        &rule as *const PathBeneath as *const _,
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rights_follow_the_abi() {
        assert_eq!(handled_fs(0), 0);
        assert_eq!(handled_fs(1), (1 << 13) - 1);
        assert_eq!(handled_fs(2), (1 << 14) - 1);
        assert_eq!(handled_fs(4), (1 << 15) - 1);
        assert_eq!(handled_fs(5), (1 << 16) - 1);
        assert_eq!(fs_rights(5, false, true), 0b1101);
        assert_eq!(fs_rights(5, false, false), 0b0101);
        assert_eq!(fs_rights(1, true, false), 0b0111);
        assert_eq!(fs_rights(5, true, false), FS_FILE);
        assert_eq!(std::mem::size_of::<PathBeneath>(), 12);
    }
}

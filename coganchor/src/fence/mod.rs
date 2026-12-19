//! Fences: holding a program to the paths and hosts its flow permits. Port of
//! `hmz.coganchor.fence` and `hmz internal fence`.
//!
//! [`policy::Fence`] is what a fence is, as JSON. On Linux it is put up with one of two
//! backends, which `--sandbox` chooses between ([`backend`]): Landlock with a filter on what it
//! leaves open of other processes, and a socket filter and a `bind`/`listen` user-notification
//! filter answered from outside ([`landlock`], [`netfilter`], [`loopback`]); or bubblewrap
//! ([`bubblewrap`], [`relay`]), where Landlock cannot hold the fence, would close a write no
//! rule requested to new entries, or cannot give it pseudo-terminals of its own
//! ([`Terminals`]). On a Mac it is Seatbelt ([`seatbelt`]). Where the network is cut, [`proxy`]
//! is the one way out, passing only the hosts the fence names.
//! [`abroad`] draws a fence again on the target for a command a fenced agent runs there.

pub mod abroad;
pub mod bubblewrap;
#[cfg(target_os = "linux")]
pub mod landlock;
#[cfg(target_os = "linux")]
pub mod loopback;
#[cfg(target_os = "linux")]
pub mod netfilter;
pub mod policy;
mod private;
pub mod proxy;
pub mod relay;
pub mod seat;
pub mod seatbelt;
mod ways;
pub mod wrap;

pub use policy::Fence;
pub(crate) use private::{Outside, guarded};

use crate::cli::FenceArgs;

/// What this machine can hold around a command, as a `HELLO` reply's `fence` says it.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Able {
    /// Paths: Landlock ABI 3 and a seccomp filter, or Seatbelt.
    pub fs: bool,
    /// The network as well: Landlock ABI 4, the socket filter and loopback supervision, or
    /// Seatbelt.
    pub net: bool,
}

/// What `--sandbox` asks a fence to be put up with on Linux, as `sandbox.backend` in the
/// settings of the machine hmz runs on says it: the machine's own choice ([`backend`]), or one
/// of the two alone. A machine nobody told chooses for itself.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Sandbox {
    #[default]
    Auto,
    Landlock,
    Bwrap,
}

impl Sandbox {
    /// As `sandbox.backend` is read: `landlock` or `bwrap`, and anything else `auto`.
    pub fn of(said: Option<&str>) -> Sandbox {
        match said {
            Some("landlock") => Sandbox::Landlock,
            Some("bwrap") => Sandbox::Bwrap,
            _ => Sandbox::Auto,
        }
    }
}

/// What puts a fence up here.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Backend {
    Landlock,
    Bwrap,
    Seatbelt,
}

/// What a Landlock fence's pseudo-terminals are: the devices `/dev/pts` and `/dev/ptmx` stand
/// for, which every fence drawn from rules writes ([`wrap::walled`]).
///
/// A fence's pseudo-terminals are its own. Landlock grants a path with everything beneath it,
/// and judges the open of a pseudo-terminal's slave on its path, `TIOCGPTPEER`'s included; so
/// this machine's `/dev/pts`, and every other place a `devpts` is mounted at launch, is carved
/// out of every grant, and a fence that writes `/dev/pts` is given a `devpts` of its own
/// instead, mounted in a user and mount namespace of its own -- which a machine may not lend.
/// The terminal its program was started on, which it holds as a standard stream, is granted as
/// the file it is, whatever the mode ([`landlock::Ruleset::restrict_self`]).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Terminals {
    /// This machine's, as the fence grants them: it writes `/` or grants `/dev` itself, and so
    /// keeps this machine's `/dev`, as it would under bubblewrap.
    Machine,
    /// Those of the Landlock fence this process is already inside, as that fence grants them:
    /// no mount can be made inside one, and nothing it carved out can be granted again.
    Outer,
    /// A `devpts` instance of the fence's own at `/dev/pts`, which `/dev/ptmx` opens: mounted in
    /// a user and mount namespace of the fence's own, this machine's carved out of every grant.
    Own,
    /// None: `/dev/pts` and `/dev/ptmx` carved out of every grant, where this machine can make
    /// no such namespace, or the fence writes no `/dev/pts`.
    Withheld,
}

impl Terminals {
    /// Whether `fence`, held so, is said to hold no pseudo-terminal: it writes them, and gets
    /// none (`fence.able`'s `terminals`).
    pub(crate) fn withheld_from(self, fence: &Fence) -> bool {
        self == Terminals::Withheld && fence.write.iter().any(|one| one == policy::PTS)
    }
}

/// What the selected backend needs at launch. Landlock consumes the
/// snapshot made when checking whether the exclusions could be held, with the fence's
/// pseudo-terminals.
#[derive(Debug)]
pub(crate) enum Prepared {
    // Read only where Landlock puts fences up.
    Landlock(
        #[cfg_attr(not(target_os = "linux"), allow(dead_code))] wrap::Expansion,
        Terminals,
    ),
    Bwrap,
    Seatbelt,
}

/// What puts a fence up on this machine (one cutting the network too, where `net`), as
/// `asked` chooses; `None` where nothing can. Never one that was not asked for in place of one
/// that was: a machine pinned to a backend is refused rather than held some other way.
///
/// Left to choose on Linux: Landlock where it can, else bubblewrap where it starts. A fence
/// Landlock would hold without all it asks for -- a write it would withdraw, a write no rule
/// requested that holds more than what it keeps read-only and that Landlock would close to new
/// entries around it, a directory Landlock cannot list, or pseudo-terminals of its own
/// ([`Terminals`]) -- is moved to bubblewrap where bubblewrap can put that fence up
/// ([`Fence::prepared`]).
pub fn backend(net: bool, asked: Sandbox) -> Option<Backend> {
    #[cfg(target_os = "linux")]
    {
        let landlocked = || {
            let able = landlock::able();
            if net { able.net } else { able.fs }
        };
        if asked != Sandbox::Bwrap && landlocked() {
            return Some(Backend::Landlock);
        }
        if asked != Sandbox::Landlock && bubblewrap::available(net) {
            return Some(Backend::Bwrap);
        }
        None
    }
    #[cfg(target_os = "macos")]
    {
        let _ = asked;
        let able = seatbelt::able();
        (if net { able.net } else { able.fs }).then_some(Backend::Seatbelt)
    }
}

/// What this machine can fence, as `asked` chooses.
pub fn able_with(asked: Sandbox) -> Able {
    Able {
        fs: backend(false, asked).is_some(),
        net: backend(true, asked).is_some(),
    }
}

/// What this machine can fence, choosing for itself: what a `HELLO` reply says of it.
pub fn able() -> Able {
    able_with(Sandbox::Auto)
}

impl Backend {
    /// The backend as `fence.able`, a turn's answer and a fenced program's report say it.
    pub(crate) fn name(self) -> &'static str {
        match self {
            Backend::Landlock => "landlock",
            Backend::Bwrap => "bwrap",
            Backend::Seatbelt => "seatbelt",
        }
    }
}

/// Filesystem and network support. With a policy, also return the effective grants, backend,
/// any writes lost to Landlock, the writes it takes apart to keep a program to reading, and whether
/// its program gets no pseudo-terminal, or the cause of refusal: for a policy that walls in a
/// supervised agent (`supervised`), which no other backend could hold, a refusal that names none
/// ([`Fence::prepared_as`]).
/// Selecting a backend may make missing private stores -- bubblewrap's mount points, and under
/// Seatbelt each a fenced program could make -- and test the mounts, and asks a child whether a
/// user and mount namespace can be made ([`landlock::offered`]).
pub fn said(policy: Option<&str>, asked: Sandbox, supervised: bool) -> serde_json::Value {
    // A supervised agent's wall is Landlock's alone, on Linux, whatever was asked.
    let asked = if supervised && cfg!(target_os = "linux") {
        Sandbox::Landlock
    } else {
        asked
    };
    let able = able_with(asked);
    let mut said = serde_json::json!({"fs": able.fs, "net": able.net});
    if let Some(policy) = policy {
        let unheld = Fence::loads(policy)
            .and_then(|fence| {
                // An open policy has no backend to require or report.
                if fence.open() {
                    said["policy"] = serde_json::json!(fence);
                    return Ok(());
                }
                let (backend, held, withdrawn) = fence.prepared_as(asked, !supervised)?;
                if !withdrawn.is_empty() {
                    said["readonly"] = serde_json::json!(withdrawn);
                }
                if let Prepared::Landlock(_, terminals) = &backend
                    && terminals.withheld_from(&held)
                {
                    said["terminals"] = false.into();
                }
                #[cfg(target_os = "linux")]
                if let Prepared::Landlock((_, granted), _) = &backend {
                    let apart = held.apart(granted);
                    if !apart.is_empty() {
                        said["apart"] = serde_json::json!(apart);
                    }
                }
                said["policy"] = serde_json::json!(held);
                said["backend"] = match &backend {
                    Prepared::Landlock(..) => Backend::Landlock,
                    Prepared::Bwrap => Backend::Bwrap,
                    Prepared::Seatbelt => Backend::Seatbelt,
                }
                .name()
                .into();
                if matches!(backend, Prepared::Bwrap) {
                    bubblewrap::carves(&held).map_err(|why| policy::spelled(&why))?;
                }
                Ok(())
            })
            .err();
        said["unheld"] = serde_json::Value::from(unheld);
    }
    said
}

/// `struct __user_cap_header_struct`, at `_LINUX_CAPABILITY_VERSION_3`: each capability set in
/// two halves of 32 bits, the low one first.
#[cfg(target_os = "linux")]
#[repr(C)]
struct CapabilityHeader {
    version: u32,
    pid: libc::c_int,
}

#[cfg(target_os = "linux")]
impl CapabilityHeader {
    fn of_this_thread() -> CapabilityHeader {
        CapabilityHeader {
            version: 0x2008_0522,
            pid: 0,
        }
    }
}

/// One half of `struct __user_cap_data_struct`'s three sets.
#[cfg(target_os = "linux")]
#[repr(C)]
#[derive(Clone, Copy, Default)]
struct CapabilityHalf {
    effective: u32,
    permitted: u32,
    inheritable: u32,
}

/// This process's effective, permitted and inheritable capabilities, as `capget` says them:
/// what no fence leaves its program, under bubblewrap ([`relay`]) or Landlock ([`landlock`]).
#[cfg(target_os = "linux")]
pub(crate) fn capabilities() -> std::io::Result<[u64; 3]> {
    let mut header = CapabilityHeader::of_this_thread();
    let mut halves = [CapabilityHalf::default(); 2];
    // SAFETY: this version fills two halves, and `halves` holds two.
    if unsafe { libc::syscall(libc::SYS_capget, &raw mut header, halves.as_mut_ptr()) } != 0 {
        return Err(std::io::Error::last_os_error());
    }
    let [low, high] = halves;
    let whole = |low: u32, high: u32| (u64::from(high) << 32) | u64::from(low);
    Ok([
        whole(low.effective, high.effective),
        whole(low.permitted, high.permitted),
        whole(low.inheritable, high.inheritable),
    ])
}

/// Empties every capability set of this thread (`capset`).
#[cfg(target_os = "linux")]
pub(crate) fn uncap() -> std::io::Result<()> {
    let mut header = CapabilityHeader::of_this_thread();
    let halves = [CapabilityHalf::default(); 2];
    // SAFETY: this version reads two halves, and `halves` holds two.
    if unsafe { libc::syscall(libc::SYS_capset, &raw mut header, halves.as_ptr()) } != 0 {
        return Err(std::io::Error::last_os_error());
    }
    Ok(())
}

/// `coganchor internal fence`: run a program inside a fence and exit with its status.
pub fn main(args: FenceArgs) -> i32 {
    wrap::main(args)
}

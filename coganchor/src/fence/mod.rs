//! Fences: holding a program to the paths and hosts its flow permits. Port of
//! `hmz.coganchor.fence` and `hmz internal fence`.
//!
//! [`policy::Fence`] is what a fence is, as JSON. On Linux it is put up with one of two
//! backends, which `--sandbox` chooses between ([`backend`]): Landlock with a filter on what it
//! leaves open of other processes, and a socket filter and a `bind`/`listen` user-notification
//! filter answered from outside ([`landlock`], [`netfilter`], [`loopback`]); or bubblewrap,
//! where Landlock cannot hold it ([`bubblewrap`], [`relay`]). On a Mac it is Seatbelt
//! ([`seatbelt`]). Where the network is cut, [`proxy`] is the one way out, passing only the
//! hosts the fence names.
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
pub mod wrap;

pub use policy::Fence;
pub(crate) use private::Outside;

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
/// settings of the machine hmz runs on says it: Landlock where it can hold the fence and
/// bubblewrap otherwise, or one of them alone. A machine nobody told chooses for itself.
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

/// What the selected backend needs at launch. Landlock consumes the
/// snapshot made when checking whether the exclusions could be held.
#[derive(Debug)]
pub(crate) enum Prepared {
    // Read only where Landlock puts fences up.
    Landlock(#[cfg_attr(not(target_os = "linux"), allow(dead_code))] wrap::Expansion),
    Bwrap,
    Seatbelt,
}

/// What puts a fence up on this machine (one cutting the network too, where `net`), as
/// `asked` chooses; `None` where nothing can. Never one that was not asked for in place of one
/// that was: a machine pinned to a backend is refused rather than held some other way.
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

/// Filesystem and network support. With a policy, also return the effective
/// grants, backend and any writes lost to Landlock, or the cause of refusal.
/// Selecting a backend may create private mount points and test the mounts.
pub fn said(policy: Option<&str>, asked: Sandbox) -> serde_json::Value {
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
                let (backend, held, withdrawn) = fence.prepared(asked)?;
                if !withdrawn.is_empty() {
                    said["readonly"] = serde_json::json!(withdrawn);
                }
                said["policy"] = serde_json::json!(held);
                said["backend"] = match backend {
                    Prepared::Landlock(_) => "landlock",
                    Prepared::Bwrap => "bwrap",
                    Prepared::Seatbelt => "seatbelt",
                }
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

/// `coganchor internal fence`: run a program inside a fence and exit with its status.
pub fn main(args: FenceArgs) -> i32 {
    wrap::main(args)
}

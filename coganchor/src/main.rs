//! `coganchor`: the command line, routed to the part of a session it names.

use std::ffi::{OsStr, OsString};

use clap::Parser;
use coganchor::cli::{Attach, Cli, Internal, Mode};

fn main() {
    path_kept_absolute();
    let cli = Cli::parse();
    kept_from_cores();
    if cli.no_ssh_reuse {
        coganchor::transport::road::unshared();
    }
    let status = match cli.mode {
        Mode::Cog(args) => coganchor::cog::main(args),
        Mode::Anchor(args) => coganchor::anchor::main(args),
        Mode::Controller(args) => coganchor::controller::main(args),
        Mode::Attach(Attach::Anchor(args)) => {
            coganchor::node::attach::main(coganchor::node::attach::Kind::Anchor, args)
        }
        Mode::Attach(Attach::Cog(args)) => {
            coganchor::node::attach::main(coganchor::node::attach::Kind::Cog, args)
        }
        Mode::Internal(Internal::Fence(args)) => coganchor::fence::main(args),
        Mode::Internal(Internal::Able(args)) => {
            let asked = coganchor::fence::Sandbox::of(args.sandbox.as_deref());
            println!(
                "{}",
                coganchor::fence::said(args.policy.as_deref(), asked, false)
            );
            0
        }
        Mode::Internal(Internal::Tools) => coganchor::callbacks::tools(),
        Mode::Internal(Internal::Hook) => coganchor::callbacks::hook(),
        Mode::Internal(Internal::Cli(args)) => coganchor::callbacks::cli(args),
        Mode::Internal(Internal::Relay(args)) => coganchor::callbacks::relay(&args),
        Mode::Internal(Internal::Session) => coganchor::cog::drive::session_here(),
    };
    std::process::exit(status);
}

/// Keeps this process, and every program it starts, from leaving core files: its core size
/// limit, soft and hard, is one byte, which none of them can raise, or zero where the hard
/// limit already is. One byte rather than zero: a `core_pattern` that pipes to a crash
/// collector still starts the collector under a limit of zero, and not under one byte. A
/// failure is said, and is no reason to stop.
fn kept_from_cores() {
    use nix::sys::resource::{Resource, getrlimit, setrlimit};

    let kept = getrlimit(Resource::RLIMIT_CORE).and_then(|(_, hard)| {
        let byte = hard.min(1);
        setrlimit(Resource::RLIMIT_CORE, byte, byte)
    });
    if let Err(why) = kept {
        coganchor::log::say(format!(
            "cannot keep this process from leaving core files: {why}"
        ));
    }
}

/// Drops the empty and relative entries of this process's `PATH`, which name the working
/// directory or a directory relative to it, so that neither this process nor a program that
/// inherits its `PATH` looks a program up by name through one ([`absolute`]); a `PATH` that is
/// unset is taken as empty.
fn path_kept_absolute() {
    let given = std::env::var_os("PATH");
    let kept = absolute(given.as_deref().unwrap_or_default());
    if given.as_ref() != Some(&kept) {
        // SAFETY: the first thing this process does: no other thread reads or writes its
        // environment yet.
        unsafe { std::env::set_var("PATH", kept) };
    }
}

/// The absolute entries of a `PATH`, in their order; the system's standard search path where
/// there is none, rather than nothing, which a program may take for a default of its own that
/// holds the working directory.
fn absolute(path: &OsStr) -> OsString {
    let kept: Vec<_> = std::env::split_paths(path)
        .filter(|one| one.is_absolute())
        .collect();
    match std::env::join_paths(kept) {
        Ok(kept) if !kept.is_empty() => kept,
        _ => coganchor::cog::statepaths::default_path().into(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A `PATH` keeps its absolute entries, in their order, and loses its empty and relative
    /// ones; one left with none is the system's standard search path, never an empty one.
    #[test]
    fn a_path_keeps_only_its_absolute_entries_in_their_order() {
        let kept = absolute(OsStr::new(":/usr/bin:bin:./x::/opt/a b:../y:/bin:"));
        assert_eq!(kept, OsString::from("/usr/bin:/opt/a b:/bin"));
        assert_eq!(absolute(OsStr::new("/usr/bin:/bin")), "/usr/bin:/bin");
        for none in ["", ".:bin:"] {
            let standard = absolute(OsStr::new(none));
            let entries: Vec<_> = std::env::split_paths(&standard).collect();
            assert!(
                !entries.is_empty() && entries.iter().all(|one| one.is_absolute()),
                "{none:?} became {standard:?}"
            );
        }
    }
}

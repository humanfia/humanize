//! Reaching an anchor on a target: where it runs and how it is started there. [Unit 7]
//!
//! `local[:REAL]` runs it as a child; `ssh://`, `docker://`, `apple-container://` and
//! `slurm://` run it on the far side through a [`Road`], having shipped this very binary there
//! (the right one for that machine's OS and architecture) if it is not already in its cache.
//! What then speaks to it over its pipes is [`crate::client`].

pub mod road;
pub mod ship;
pub mod target;

use std::ffi::OsString;
use std::io;

pub use road::Road;
pub use target::{Endpoint, Target};

/// The command that leaves an anchor serving `exports` over its own stdin and stdout on the
/// target: `coganchor anchor --stdio --export E...`, shipped there first. Port of
/// `transport.serve_line`.
pub fn serve_line(target: &Target, exports: &[String]) -> io::Result<Vec<OsString>> {
    let mut args: Vec<OsString> = ["anchor", "--stdio"].map(OsString::from).to_vec();
    for export in exports {
        args.push("--export".into());
        args.push(export.into());
    }
    ship::command(&Road::to(target), &args)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tcp_and_peer_have_no_road() {
        let target = Target::parse("tcp://127.0.0.1:1").unwrap();
        assert!(Road::to(&target).try_line(&[]).is_err());
    }
}

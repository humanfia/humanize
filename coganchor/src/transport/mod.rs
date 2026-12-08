//! Reaching an anchor on a target: where it runs and how it is started there. [Unit 7]
//!
//! `local[:REAL]` runs it as a child; `ssh://`, `docker://`, `apple-container://`, `slurm://`
//! and `exec://` run it on the far side through a [`Road`], having shipped this very binary there
//! (the right one for that machine's OS and architecture) if it is not already in its cache.
//! The controller starts every node down its target's road ([`crate::controller::nodes`]).

pub mod road;
pub mod ship;
pub mod target;

pub use road::Road;
pub use target::{Endpoint, Target};

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tcp_and_peer_have_no_road() {
        let target = Target::parse("tcp://127.0.0.1:1").unwrap();
        assert!(Road::to(&target).try_line(&[]).is_err());
    }
}

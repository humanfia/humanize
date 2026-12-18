//! The cog: beside the agent, on its harness machine. Port of `hmz internal anchor` (not
//! `serve`): `hmz.coganchor.anchor` and everything it runs.
//!
//! One cog per machine and user, shared and persistent ([`run`]): many controllers reach it,
//! each over control channels of its own, and it runs every turn they start beside the others,
//! each on a thread and in a seat of its own ([`turn`]). Under the default arrangement a turn's
//! agent runs here under [`supervisor`] (Linux only), keeping its credentials, state directory
//! and model connection, while its work is answered from a [`shadow`] mirror of the workspace
//! and every command it starts runs on the target. Under `--native` ([`drive`]) the target's
//! own CLI runs and this side carries its streams. A plain turn ([`plain`]) runs its program on
//! this machine as it is, held to its fence and answered its credentials by the cog: what every
//! turn with no target is.

pub mod callbacks;
pub mod config;
pub mod drive;
#[cfg(target_os = "linux")]
pub mod execproxy;
#[cfg(target_os = "linux")]
pub mod handlers;
pub mod homes;
pub mod lending;
pub mod mergers;
pub mod netproxy;
pub mod options;
pub mod pathcalls;
pub mod plain;
pub mod policy;
pub mod relay;
pub mod router;
pub mod run;
pub mod shadow;
#[cfg(target_os = "linux")]
pub mod staging;
#[cfg(target_os = "linux")]
pub mod standin;
pub mod statepaths;
#[cfg(target_os = "linux")]
pub mod supervisor;
#[cfg(target_os = "linux")]
pub mod swaps;
pub mod turn;
#[cfg(target_os = "linux")]
pub mod walls;

use crate::cli::CogMode;

/// `coganchor cog`: the shared cog, or one program run as it is; returns its status.
pub fn main(mode: CogMode) -> i32 {
    run::main(mode)
}

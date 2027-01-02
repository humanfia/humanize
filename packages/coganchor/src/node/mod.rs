//! A node: one capability of a machine ([`Capability`]) as the controller reaches it over a
//! control channel, joined to other nodes by edges, each one HTTP/2 connection carrying gRPC and
//! S3 side by side.
//!
//! `coganchor node` ([`main`]) is the one entry of every node. What a node serves is what it was
//! started with (`--cap`), one process for each capability: a node of `work` is an anchor
//! ([`crate::anchor::listen`]), one of `harness` a cog ([`crate::cog::run`]), one of `flow` runs
//! flow workers ([`flow`]), and a relay serves nothing but the edges that pass through it.

pub mod attach;
mod capability;
pub mod control;
pub mod daemon;
pub mod edges;
pub mod flow;
mod flow_callback;
mod flow_fence;
mod flow_report;
pub mod http;
pub mod ops;
pub(crate) mod queue;
pub mod relay;
pub mod wiring;

use std::sync::Arc;

pub use self::capability::Capability;
use crate::anchor::{ExportTable, listen};
use crate::cli::NodeArgs;

/// Runs `coganchor node`, returning its exit status.
pub fn main(args: NodeArgs) -> i32 {
    crate::log::init(args.log_level.as_deref(), "warning");
    if let Some(why) = refused(&args) {
        return crate::cli::usage(&["node"], why);
    }
    let exports = if args.exports.is_empty() {
        None
    } else {
        match ExportTable::parse(&args.exports) {
            Ok(table) => Some(Arc::new(table)),
            Err(message) => {
                crate::log::say(message);
                return crate::exit::USAGE;
            }
        }
    };
    let (Some(socket), Some(record)) = (&args.listen, args.record) else {
        // clap holds to one of --control and --listen, and --listen to a --record.
        return listen::control(
            args.cap,
            exports,
            args.control.as_deref().unwrap_or("stdio"),
        );
    };
    let socket = match daemon::socket_of(socket) {
        Ok(socket) => socket,
        Err(status) => return status,
    };
    let idle = match daemon::idle_of(args.idle) {
        Ok(idle) => idle,
        Err(status) => return status,
    };
    let shared = daemon::Daemon {
        socket,
        record,
        idle,
    };
    match args.cap {
        Capability::Work => shared.run(|| Ok(listen::hosted(exports))),
        Capability::Harness => shared.run(crate::cog::run::hosted),
        Capability::Flow => shared.run(flow::hosted),
        // Refused above: a relay listens for nobody.
        Capability::Relay => crate::exit::USAGE,
    }
}

/// Why options that are fine each by itself are none of a node of `args.cap`.
fn refused(args: &NodeArgs) -> Option<&'static str> {
    let stdio = args.control.as_deref() == Some("stdio");
    if !args.exports.is_empty() && args.cap != Capability::Work {
        return Some("--export is an option of --cap work alone");
    }
    match args.cap {
        Capability::Work => None,
        Capability::Relay if !stdio => Some("--cap relay takes --control stdio alone"),
        Capability::Relay => None,
        Capability::Harness | Capability::Flow if args.control.is_some() => {
            Some("--cap harness and --cap flow take --listen, not --control")
        }
        Capability::Harness | Capability::Flow => None,
    }
}

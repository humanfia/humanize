//! coganchor: running a coding agent on one machine and having it act on another.
//!
//! One program, four places. [`controller`] is the one process the daemon side reaches, over
//! a Unix socket alone: it starts the nodes, cogs and anchors, and joins them by edges.
//! [`cog`] runs beside the agent on its harness machine: a seccomp-filtered ptrace supervisor
//! intercepts the cold syscalls that name a path, start a program or open a socket, answers
//! them from a mirror of the workspace, and sends what must happen on the target there; or,
//! plain, it runs a program here inside its fence with its credentials answered.
//! [`anchor`] runs on the machine the work lands on and carries those requests out. A node's
//! control channel ([`node`]) is JSON-RPC lines from the controller; an edge between two nodes
//! is one HTTP/2 connection carrying gRPC ([`pb`]) and S3, inside TLS-PSK, over TCP, a Unix
//! socket, a WebRTC data channel or a relay ([`net`]). [`detach`] is what holds the controller
//! apart from its starter.
//!
//! Linux-only parts (ptrace, seccomp, Landlock) are compiled only for Linux; the anchor builds
//! for macOS as well.

#[cfg(test)]
#[path = "../tests/common/alone.rs"]
mod alone;
pub mod anchor;
mod beneath;
pub mod callbacks;
pub mod cli;
pub mod client;
pub mod cog;
pub mod controller;
pub mod detach;
pub mod exit;
pub mod fence;
pub mod killing;
pub mod log;
pub mod net;
pub mod node;
/// The node-to-node gRPC wire, `coganchor.v1`, generated from `proto/node.proto`.
#[allow(clippy::all, clippy::pedantic, missing_docs)]
pub mod pb {
    tonic::include_proto!("coganchor.v1");
}
mod processes;
pub mod proto;
#[cfg(target_os = "linux")]
pub mod sys;
pub mod transport;

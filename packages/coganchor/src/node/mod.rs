//! A node: a cog or an anchor as the controller reaches it over a control channel, joined
//! to other nodes by edges, each one HTTP/2 connection carrying gRPC and S3 side by side.

pub mod attach;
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

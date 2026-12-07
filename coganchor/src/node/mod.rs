//! A node: a cog or an anchor as the controller runs it (`--control stdio`), joined to other
//! nodes by edges, each one HTTP/2 connection carrying gRPC and S3 side by side.

pub mod control;
pub mod edges;
pub mod forwards;
pub mod http;
pub mod ops;
pub mod relay;
pub mod wiring;

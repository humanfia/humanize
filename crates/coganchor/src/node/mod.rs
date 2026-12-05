//! A node (a cog or an anchor) as the other nodes reach it: one HTTP/2 connection per edge,
//! carrying gRPC and S3 side by side.

pub mod http;

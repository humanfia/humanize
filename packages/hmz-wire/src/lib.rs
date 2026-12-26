//! The wires `hmz-daemon` speaks: with its clients, its runners, and the flows and drivers it
//! runs in processes of their own.
//!
//! - [`line`]: one JSON object a line, and how long a line may be.
//! - [`peer`]: one end of a two-way JSON-RPC 2.0 conversation over such lines.
//! - [`blob`]: values too large for a line, kept by the daemon and named in their place.
//! - [`pyjson`]: JSON written byte for byte as Python's `json.dumps` writes it.
//! - [`harness`], [`mod@env`], [`flow`]: the messages of `protocol/{harnessdriver,envdriver,flow}`.

pub mod blob;
pub mod env;
pub mod fault;
pub mod flow;
pub mod harness;
pub mod line;
pub mod peer;
pub mod pyjson;
pub mod shape;
mod whole;

pub use fault::Fault;
pub use peer::{Call, Peer, PeerConfig, Pending, Serve};

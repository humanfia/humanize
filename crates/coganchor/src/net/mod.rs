//! The network layer of the coganchor controller and its nodes, asynchronous on tokio.
//!
//! - [`carrier`]: a pipe of bytes each way (standard streams, a child's pipes, a Unix socket,
//!   TCP), and whether its other end is trusted as it is.
//! - [`secret`]: a named secret and what it derives.
//! - [`psk`]: TLS 1.3 with that secret as an external PSK, on any carrier.
//! - [`lines`]: NDJSON lines and a JSON-RPC 2.0 peer on them.
//! - [`p2p`]: a WebRTC data channel as a carrier, its signals carried by the controller.
//!
//! The controller speaks [`lines`] to hmz on a Unix socket, and to each node on its carrier,
//! inside [`psk`] where the carrier is not trusted. Nothing here starts a runtime: a mode that
//! uses it builds one, after any fork it makes (a forked child keeps no runtime threads).

pub mod carrier;
pub mod lines;
pub mod p2p;
pub mod psk;
pub mod secret;

pub use carrier::{Carried, Carrier};
pub use secret::Secret;

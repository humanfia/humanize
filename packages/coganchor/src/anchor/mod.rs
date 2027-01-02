//! The anchor: on the machine the work lands on, carrying out what a cog asks for.
//!
//! A connection carries the `coganchor.v1` gRPC services of [`grpc`]: short filesystem operations
//! run off the async threads, and long-lived work (commands, tunnels) is handed to [`Sink`]s that
//! stream their output back through an [`Outbox`] from threads of their own.

pub mod exports;
pub mod fsops;
pub mod grpc;
pub mod listen;
pub mod s3;
pub mod server;
pub mod sessions;
pub mod tunnel;

pub use exports::{Export, ExportTable};

use std::sync::Arc;
use std::sync::atomic::AtomicBool;

use crate::proto::{Frame, ProtocolError, RemoteError, Stream};

/// Where a long-lived exchange sends its frames: the connection's writing half.
pub trait Outbox: Send + Sync {
    /// Sends one frame; fails once the connection has gone.
    fn send(&self, frame: Frame) -> Result<(), ProtocolError>;
}

/// A long-lived exchange the client feeds: a command, a tunnel.
pub trait Sink: Send {
    /// A `CHUNK` the client sent on this exchange.
    fn feed(&mut self, stream: Stream, body: &[u8]) -> Result<(), RemoteError>;
    /// An `END` the client sent on this exchange.
    fn end(&mut self, stream: Stream) -> Result<(), RemoteError>;
    /// A `SIGNAL` naming this exchange. Only commands take one.
    fn signal(&mut self, _signal: i32) {}
    /// A `RESIZE` naming this exchange: the window of its terminal is now `rows` by `cols`.
    /// Only a command run under a pty takes one.
    fn resize(&mut self, _rows: u16, _cols: u16) {}
    /// A `HOLD` naming this exchange: its output is read no further while `held`, so that
    /// what it writes waits in it. Only commands take one.
    fn hold(&mut self, _held: bool) {}
    /// An `UNREAD` naming this exchange: nobody reads its output `stream` any more, which is
    /// then read no further, held or not, and closed here. Only commands on pipes take one.
    fn unread(&mut self, _stream: Stream) {}
    /// Whether the exchange has closed (its `RSP` or `ERR` sent), so it can be forgotten.
    fn is_done(&self) -> bool {
        false
    }
    /// What to set once the exchange is to end, where feeding it may wait for the other side, and
    /// whoever ends it does not have it meanwhile: it then waits for one that takes nothing no
    /// longer.
    fn leaving(&self) -> Option<Arc<AtomicBool>> {
        None
    }
    /// The connection has gone: stop, killing whatever was started.
    fn shutdown(&mut self);
}

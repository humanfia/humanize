//! What the anchor's operations and the cog's code share: the operations (`Op`), the
//! metadata they take and answer (`Meta`), the errors they fail with (`RemoteError`, its errno
//! verbatim, never translated between platforms), and the frames (`Frame`) a long-lived
//! operation -- a command, a tunnel -- hands its output and its end to.
//! None of it crosses a wire as it is: node to node is gRPC and S3 (`crate::anchor::grpc`,
//! `crate::client`), and a control channel is JSON-RPC (`crate::node::control`).
//!
//! Strings in the metadata are JSON strings, and a path that is not UTF-8 crosses the wire the
//! way Python's `surrogateescape` spells it: each undecodable byte `0xXX` as the lone surrogate
//! `\udcXX`. [`json`] carries such strings in Rust as UTF-8 with each of those bytes stood in
//! for by a private-use character, and [`json::to_os`] / [`json::from_os`] convert at the
//! operating system's boundary.

pub mod json;
pub mod paths;

use std::fmt;
use std::io;

use serde_json::{Map, Value};

pub use paths::{path_key, path_spellings, path_within, rewrite_path_prefix, spelled_twice};

/// Body size used when splitting large payloads into stream chunks.
pub const CHUNK_SIZE: usize = 1 << 16;

/// The platforms a target may be read as running.
pub const PLATFORMS: [&str; 2] = ["darwin", "linux"];

/// The platforms whose filesystem does not tell `A` from `a`.
pub const CASE_INSENSITIVE: [&str; 1] = ["darwin"];

/// A frame's metadata: a JSON object, in the order its keys were written.
pub type Meta = Map<String, Value>;

/// Frame kind, spelled on the wire as one character in `"k"`.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Kind {
    Req,
    Rsp,
    Err,
    Chunk,
    End,
    /// What a command's fence was put up with, said before anything of its output
    /// ([`Frame::fenced`]).
    Fenced,
    /// How much of its standard input a command's pipe took so far ([`Frame::taken`]).
    Taken,
}

impl Kind {
    /// The character the wire spells this kind with.
    pub fn as_str(self) -> &'static str {
        match self {
            Kind::Req => "q",
            Kind::Rsp => "r",
            Kind::Err => "e",
            Kind::Chunk => "c",
            Kind::End => "z",
            Kind::Fenced => "f",
            Kind::Taken => "t",
        }
    }

    /// The kind a wire spelling names, if any.
    pub fn parse(said: &str) -> Option<Kind> {
        Some(match said {
            "q" => Kind::Req,
            "r" => Kind::Rsp,
            "e" => Kind::Err,
            "c" => Kind::Chunk,
            "z" => Kind::End,
            "f" => Kind::Fenced,
            "t" => Kind::Taken,
            _ => return None,
        })
    }
}

/// The operations a serving half understands, spelled on the wire in `"op"`.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub enum Op {
    Hello,
    Listdir,
    Stat,
    Read,
    Write,
    Mkdir,
    Rmdir,
    Unlink,
    Rename,
    Symlink,
    Link,
    Readlink,
    Chmod,
    Truncate,
    Utime,
    Exec,
    Signal,
    Resize,
    Hold,
    Connect,
}

impl Op {
    /// Every operation, in the order `proto.py` declares them.
    pub const ALL: [Op; 20] = [
        Op::Hello,
        Op::Listdir,
        Op::Stat,
        Op::Read,
        Op::Write,
        Op::Mkdir,
        Op::Rmdir,
        Op::Unlink,
        Op::Rename,
        Op::Symlink,
        Op::Link,
        Op::Readlink,
        Op::Chmod,
        Op::Truncate,
        Op::Utime,
        Op::Exec,
        Op::Signal,
        Op::Resize,
        Op::Hold,
        Op::Connect,
    ];

    /// The name the wire spells this operation with.
    pub fn as_str(self) -> &'static str {
        match self {
            Op::Hello => "hello",
            Op::Listdir => "listdir",
            Op::Stat => "stat",
            Op::Read => "read",
            Op::Write => "write",
            Op::Mkdir => "mkdir",
            Op::Rmdir => "rmdir",
            Op::Unlink => "unlink",
            Op::Rename => "rename",
            Op::Symlink => "symlink",
            Op::Link => "link",
            Op::Readlink => "readlink",
            Op::Chmod => "chmod",
            Op::Truncate => "truncate",
            Op::Utime => "utime",
            Op::Exec => "exec",
            Op::Signal => "signal",
            Op::Resize => "resize",
            Op::Hold => "hold",
            Op::Connect => "connect",
        }
    }

    /// The operation a wire spelling names, or `None` for one this build does not know.
    pub fn parse(said: &str) -> Option<Op> {
        Op::ALL.into_iter().find(|op| op.as_str() == said)
    }
}

/// Which byte stream a `CHUNK` or `END` belongs to.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
#[repr(u8)]
pub enum Stream {
    Stdin = 0,
    Stdout = 1,
    Stderr = 2,
    Data = 3,
}

impl Stream {
    /// The stream a wire number names.
    pub fn from_number(number: u64) -> Option<Stream> {
        Some(match number {
            0 => Stream::Stdin,
            1 => Stream::Stdout,
            2 => Stream::Stderr,
            3 => Stream::Data,
            _ => return None,
        })
    }
}

/// A malformed frame or an unexpected end of stream.
#[derive(Debug, thiserror::Error)]
#[error("{0}")]
pub struct ProtocolError(pub String);

impl From<ProtocolError> for io::Error {
    fn from(error: ProtocolError) -> io::Error {
        io::Error::new(io::ErrorKind::InvalidData, error.0)
    }
}

/// An error that happened on the other machine, carrying that machine's errno verbatim.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct RemoteError {
    pub errno: i32,
    pub strerror: String,
    pub filename: Option<String>,
}

impl RemoteError {
    /// An error with this errno and the local description of it.
    pub fn errno(errno: i32) -> RemoteError {
        RemoteError {
            errno,
            strerror: io::Error::from_raw_os_error(errno).to_string_without_code(),
            filename: None,
        }
    }

    /// An error with this errno and message.
    pub fn new(errno: i32, strerror: impl Into<String>) -> RemoteError {
        RemoteError {
            errno,
            strerror: strerror.into(),
            filename: None,
        }
    }

    /// The same error, naming the file it concerns.
    pub fn with_filename(mut self, filename: impl Into<String>) -> RemoteError {
        self.filename = Some(filename.into());
        self
    }

    /// An `io::Error` as the wire carries it: its errno (`EIO` when it has none) and message.
    pub fn from_io(error: &io::Error, filename: Option<&str>) -> RemoteError {
        let errno = error.raw_os_error().unwrap_or(libc::EIO);
        let strerror = match error.raw_os_error() {
            Some(_) => error.to_string_without_code(),
            None => error.to_string(),
        };
        RemoteError {
            errno,
            strerror: if strerror.is_empty() {
                "remote error".into()
            } else {
                strerror
            },
            filename: filename.map(str::to_owned),
        }
    }

    /// The error an `ERR` frame's metadata describes.
    pub fn from_meta(meta: &Meta) -> RemoteError {
        RemoteError {
            errno: meta.get("errno").and_then(Value::as_i64).unwrap_or(0) as i32,
            strerror: meta
                .get("strerror")
                .and_then(Value::as_str)
                .unwrap_or("remote error")
                .to_owned(),
            filename: meta
                .get("filename")
                .and_then(Value::as_str)
                .map(str::to_owned),
        }
    }

    /// The metadata of the `ERR` frame carrying this error.
    pub fn to_meta(&self) -> Meta {
        let mut meta = Meta::new();
        meta.insert("errno".into(), Value::from(self.errno));
        meta.insert("strerror".into(), Value::from(self.strerror.clone()));
        meta.insert(
            "filename".into(),
            self.filename.clone().map_or(Value::Null, Value::from),
        );
        meta
    }

    /// This error as a local `io::Error` carrying the same raw errno, so that a caller
    /// handing it on to a traced process (or matching on it) gets the target's own number.
    /// The message is the local description of that number; [`RemoteError`]'s `Display`
    /// keeps the remote one.
    pub fn to_io(&self) -> io::Error {
        io::Error::from_raw_os_error(self.errno)
    }
}

impl fmt::Display for RemoteError {
    /// Spelled as Python spells an `OSError`: `[Errno N] message: 'file'`.
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "[Errno {}] {}", self.errno, self.strerror)?;
        if let Some(filename) = &self.filename {
            write!(f, ": '{filename}'")?;
        }
        Ok(())
    }
}

impl std::error::Error for RemoteError {}

trait WithoutCode {
    fn to_string_without_code(&self) -> String;
}

impl WithoutCode for io::Error {
    /// The message alone, as `strerror` gives it, without Rust's ` (os error N)` suffix.
    fn to_string_without_code(&self) -> String {
        let full = self.to_string();
        match full.rfind(" (os error ") {
            Some(cut) => full[..cut].to_owned(),
            None => full,
        }
    }
}

/// One protocol frame.
#[derive(Clone, Debug, PartialEq)]
pub struct Frame {
    pub kind: Kind,
    pub id: u64,
    pub meta: Meta,
    pub body: Vec<u8>,
}

impl Frame {
    /// A request opening exchange `id`.
    pub fn request(id: u64, op: Op, mut meta: Meta, body: Vec<u8>) -> Frame {
        let mut first = Meta::new();
        first.insert("op".into(), Value::from(op.as_str()));
        first.append(&mut meta);
        Frame {
            kind: Kind::Req,
            id,
            meta: first,
            body,
        }
    }

    /// A successful reply closing exchange `id`.
    pub fn reply(id: u64, meta: Meta, body: Vec<u8>) -> Frame {
        Frame {
            kind: Kind::Rsp,
            id,
            meta,
            body,
        }
    }

    /// A failed reply closing exchange `id`.
    pub fn error(id: u64, error: &RemoteError) -> Frame {
        Frame {
            kind: Kind::Err,
            id,
            meta: error.to_meta(),
            body: Vec::new(),
        }
    }

    /// A piece of `stream` on exchange `id`.
    pub fn chunk(id: u64, stream: Stream, body: Vec<u8>) -> Frame {
        let mut meta = Meta::new();
        meta.insert("s".into(), Value::from(stream as u8));
        Frame {
            kind: Kind::Chunk,
            id,
            meta,
            body,
        }
    }

    /// The end of `stream` on exchange `id`.
    pub fn end(id: u64, stream: Stream) -> Frame {
        let mut meta = Meta::new();
        meta.insert("s".into(), Value::from(stream as u8));
        Frame {
            kind: Kind::End,
            id,
            meta,
            body: Vec::new(),
        }
    }

    /// What the fence of the command of exchange `id` was put up with, said once before
    /// anything of its output: `landlock`, `bwrap` or `seatbelt`, or `open` where the fence
    /// drawn for it holds nothing and it runs as it is.
    pub fn fenced(id: u64, backend: &str) -> Frame {
        let mut meta = Meta::new();
        meta.insert("backend".into(), Value::from(backend));
        Frame {
            kind: Kind::Fenced,
            id,
            meta,
            body: Vec::new(),
        }
    }

    /// The backend a `FENCED` frame says, "" for a frame that says none.
    pub fn backend(&self) -> &str {
        self.meta
            .get("backend")
            .and_then(Value::as_str)
            .unwrap_or("")
    }

    /// How many bytes of its standard input the pipe of the command of exchange `id` took so far.
    pub fn taken(id: u64, count: u64) -> Frame {
        let mut meta = Meta::new();
        meta.insert("count".into(), Value::from(count));
        Frame {
            kind: Kind::Taken,
            id,
            meta,
            body: Vec::new(),
        }
    }

    /// The bytes a `TAKEN` frame says were taken, 0 for a frame that says none.
    pub fn count(&self) -> u64 {
        self.meta.get("count").and_then(Value::as_u64).unwrap_or(0)
    }

    /// The requested operation, or `None` if absent or unknown to this build.
    pub fn op(&self) -> Option<Op> {
        self.meta
            .get("op")
            .and_then(Value::as_str)
            .and_then(Op::parse)
    }

    /// The stream a `CHUNK` or `END` names, `Data` when it names none.
    pub fn stream(&self) -> Stream {
        self.meta
            .get("s")
            .and_then(Value::as_u64)
            .and_then(Stream::from_number)
            .unwrap_or(Stream::Data)
    }
}

/// The platform names a target's `HELLO` reply answers to.
pub fn hello_capabilities(said: &Meta) -> Vec<&'static str> {
    let platform = said.get("platform").and_then(Value::as_str).unwrap_or("");
    PLATFORMS
        .into_iter()
        .filter(|name| *name == platform)
        .collect()
}

/// Whether a target said at the handshake that it can fence the commands it runs.
pub fn hello_fences(said: &Meta, net: bool) -> bool {
    let Some(Value::Object(able)) = said.get("fence") else {
        return false;
    };
    able.get("fs") == Some(&Value::Bool(true))
        && (!net || able.get("net") == Some(&Value::Bool(true)))
}

/// This machine's platform as `sys.platform` spells it.
pub fn this_platform() -> &'static str {
    if cfg!(target_os = "macos") {
        "darwin"
    } else {
        "linux"
    }
}

/// Builds a `Meta` from `key => value` pairs.
#[macro_export]
macro_rules! meta {
    () => { $crate::proto::Meta::new() };
    ($($key:expr => $value:expr),+ $(,)?) => {{
        let mut meta = $crate::proto::Meta::new();
        $( meta.insert(($key).into(), ::serde_json::Value::from($value)); )+
        meta
    }};
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn errors_spell_their_errno() {
        let error = RemoteError::errno(libc::ENOENT).with_filename("/x");
        let back = RemoteError::from_meta(&error.to_meta());
        assert_eq!(back, error);
        assert_eq!(back.to_io().raw_os_error(), Some(libc::ENOENT));
        assert_eq!(back.to_io().kind(), io::ErrorKind::NotFound);
    }

    #[test]
    fn unknown_ops_are_none() {
        let frame = Frame::request(1, Op::Hello, Meta::new(), Vec::new());
        assert_eq!(frame.op(), Some(Op::Hello));
        let mut odd = frame.clone();
        odd.meta.insert("op".into(), Value::from("teleport"));
        assert_eq!(odd.op(), None);
    }

    #[test]
    fn fences_are_read_from_hello() {
        let said = meta! {"fence" => serde_json::json!({"fs": true, "net": false})};
        assert!(hello_fences(&said, false));
        assert!(!hello_fences(&said, true));
        assert!(!hello_fences(&Meta::new(), false));
        let able = |fence: serde_json::Value, net| hello_fences(&meta! {"fence" => fence}, net);
        assert!(able(serde_json::json!({"fs": true, "net": true}), true));
        for fence in [
            serde_json::json!({"fs": false, "net": true}),
            serde_json::json!({"fs": 1, "net": true}),
            serde_json::json!("fs net"),
        ] {
            assert!(!able(fence.clone(), false), "{fence}");
            assert!(!able(fence.clone(), true), "{fence}");
        }
    }
}

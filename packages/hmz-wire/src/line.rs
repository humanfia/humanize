//! Lines: one compact JSON object in UTF-8 and a line feed.

use std::io;

use serde_json::Value;
use tokio::io::{AsyncBufRead, AsyncBufReadExt};

/// The longest line of each wire, its line feed included.
pub mod longest {
    /// Clients, runners and the coganchor controller: 32 MiB and the line feed.
    pub const SESSION: usize = 33_554_432 + 1;
    /// Driver processes: 16 MiB with the line feed.
    pub const DRIVER: usize = 16_777_216;
    /// Flow workers: 64 KiB with the line feed.
    pub const FLOW: usize = 65_536;
}

/// What one read of a line came to.
#[derive(Debug, PartialEq, Eq)]
pub enum Read {
    /// A whole line, without its line feed.
    Line(Vec<u8>),
    /// One longer than may be, read past where [`next`] was told to and otherwise left there.
    TooLong,
    /// The end. A last line with no line feed is no line.
    End,
}

/// Reads one line of at most `longest` bytes, its line feed among them.
///
/// Not to be dropped halfway: what it had read of the line goes with it.
pub async fn next<R>(from: &mut R, longest: usize, read_past: bool) -> io::Result<Read>
where
    R: AsyncBufRead + Unpin,
{
    let mut held = Vec::new();
    let mut over = false;
    loop {
        let some = from.fill_buf().await?;
        if some.is_empty() {
            return Ok(if over { Read::TooLong } else { Read::End });
        }
        let end = some.iter().position(|&byte| byte == b'\n');
        let part = end.unwrap_or(some.len());
        if !over && held.len() + part + 1 > longest {
            if !read_past {
                return Ok(Read::TooLong);
            }
            over = true;
            held = Vec::new();
        }
        if !over {
            held.extend_from_slice(&some[..part]);
        }
        from.consume(part + usize::from(end.is_some()));
        if end.is_some() {
            return Ok(if over {
                Read::TooLong
            } else {
                Read::Line(held)
            });
        }
    }
}

/// A message as its line, or None for one longer than `longest` allows.
pub fn encode(message: &Value, longest: usize) -> Option<Vec<u8>> {
    let mut line = serde_json::to_vec(message).ok()?;
    line.push(b'\n');
    (line.len() <= longest).then_some(line)
}

/// How many bytes a value takes up in a line.
pub fn size(value: &Value) -> usize {
    struct Counted(usize);
    impl io::Write for Counted {
        fn write(&mut self, some: &[u8]) -> io::Result<usize> {
            self.0 += some.len();
            Ok(some.len())
        }
        fn flush(&mut self) -> io::Result<()> {
            Ok(())
        }
    }
    let mut counted = Counted(0);
    let _ = serde_json::to_writer(&mut counted, value);
    counted.0
}

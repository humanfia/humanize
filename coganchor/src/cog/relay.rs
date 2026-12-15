//! A native turn's callbacks, carried from the target to the cog.
//!
//! The target's own CLI runs on the target, where the cog's socket is not. So beside it the cog
//! runs, as a command of the turn's own on the target, `coganchor internal relay`
//! ([`crate::callbacks::relay`]): it makes the turn's directory there -- `coganchor`, a program
//! per `--cli`, the preload under `--preload` -- binds a socket in it, writes the directory's
//! path and a line feed, and then carries every connection made to that socket over its own
//! standard streams as [`Frame`]s. The cog connects each to its own socket ([`spliced`]), where
//! the connection's first line, its `callback.hello`, is read as any other's: the relay knows
//! no token, and a wrong one is refused by the cog. A socket whose path is too long for an
//! address is reached through a link to it in a short directory of the relay's own
//! ([`aliased`]), never from inside its directory, which would move every thread of the cog.

use std::collections::HashMap;
use std::io::{Read as _, Write as _};
use std::net::Shutdown;
use std::os::unix::net::UnixStream;
use std::path::PathBuf;
use std::sync::Arc;

use crate::client::Event;
use crate::cog::callbacks::Dir;
use crate::cog::drive::Feed;
use crate::proto::Stream;

/// The most bytes one frame carries.
pub const MOST: usize = 16 * 1024;

/// One piece of a relayed connection, as the relay's streams carry it: a kind byte, the
/// connection's number (four bytes, big-endian), the length of what follows (four bytes,
/// big-endian) and that many bytes.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Frame {
    /// A connection was made (relay to cog).
    Opened(u32),
    /// Bytes of a connection, either way.
    Data(u32, Vec<u8>),
    /// The end of what one side of a connection writes, either way.
    Ended(u32),
}

impl Frame {
    /// The frame as bytes.
    pub fn encoded(&self) -> Vec<u8> {
        let (kind, id, data): (u8, u32, &[u8]) = match self {
            Frame::Opened(id) => (1, *id, &[]),
            Frame::Data(id, data) => (2, *id, data),
            Frame::Ended(id) => (3, *id, &[]),
        };
        let mut said = Vec::with_capacity(9 + data.len());
        said.push(kind);
        said.extend_from_slice(&id.to_be_bytes());
        said.extend_from_slice(&u32::try_from(data.len()).unwrap_or(u32::MAX).to_be_bytes());
        said.extend_from_slice(data);
        said
    }
}

/// Frames read out of a stream of bytes as they come, however it was cut.
#[derive(Default)]
pub struct Frames {
    held: Vec<u8>,
}

impl Frames {
    /// Takes more bytes; every frame now whole, or `Err` for bytes that are no frame.
    pub fn take(&mut self, more: &[u8]) -> Result<Vec<Frame>, String> {
        self.held.extend_from_slice(more);
        let mut said = Vec::new();
        loop {
            if self.held.len() < 9 {
                return Ok(said);
            }
            let id = u32::from_be_bytes(self.held[1..5].try_into().unwrap_or_default());
            let length = u32::from_be_bytes(self.held[5..9].try_into().unwrap_or_default());
            let length = usize::try_from(length).unwrap_or(usize::MAX);
            if length > MOST {
                return Err(format!("a frame of {length} bytes"));
            }
            if self.held.len() < 9 + length {
                return Ok(said);
            }
            let data = self.held[9..9 + length].to_vec();
            said.push(match self.held[0] {
                1 => Frame::Opened(id),
                2 => Frame::Data(id, data),
                3 => Frame::Ended(id),
                other => return Err(format!("a frame of kind {other}")),
            });
            self.held.drain(..9 + length);
        }
    }
}

/// What a relay said first: the turn's directory on the target, and what came after it.
pub struct Begun {
    pub dir: String,
    pub rest: Vec<u8>,
}

/// Reads the relay's first line off its events: `None` where it ended first.
pub fn begun(events: &std::sync::mpsc::Receiver<Event>) -> Option<Begun> {
    let mut held = Vec::new();
    loop {
        match events.recv_timeout(crate::cog::drive::SETTLING).ok()? {
            Event::Chunk(Stream::Stdout, data) => {
                held.extend_from_slice(&data);
                if let Some(at) = held.iter().position(|byte| *byte == b'\n') {
                    let dir = String::from_utf8_lossy(&held[..at]).into_owned();
                    let rest = held[at + 1..].to_vec();
                    return Some(Begun { dir, rest });
                }
            }
            Event::Chunk(..) | Event::End(_) => {}
            Event::Done(_) => return None,
        }
    }
}

/// What writes to one end of a relayed connection, on a thread of its own so that no other
/// connection waits on it: bytes to write, or `None` for the end of what is written to it.
pub type Writer = std::sync::mpsc::Sender<Option<Vec<u8>>>;

/// Writes to `stream` what its [`Writer`] is handed, in order, until it is handed `None` --
/// which shuts the stream's writing half -- or the stream will take no more.
pub fn writer(stream: UnixStream) -> Writer {
    let (writes, handed) = std::sync::mpsc::channel::<Option<Vec<u8>>>();
    let _ = std::thread::Builder::new()
        .name("hmz-relay-write".into())
        .spawn(move || {
            let mut stream = stream;
            for one in handed {
                match one {
                    Some(data) => {
                        if stream.write_all(&data).is_err() {
                            break;
                        }
                    }
                    None => {
                        let _ = stream.shutdown(Shutdown::Write);
                        break;
                    }
                }
            }
        });
    writes
}

/// Reads `stream` to its end, handing each piece to `said` as a [`Frame::Data`] of `id` and,
/// last, [`Frame::Ended`]; stops early where `said` will take no more.
pub fn reader(id: u32, mut stream: UnixStream, said: impl Fn(&[u8]) -> bool) {
    let mut buffer = vec![0u8; MOST];
    loop {
        match stream.read(&mut buffer) {
            Ok(0) | Err(_) => break,
            Ok(n) => {
                if !said(&Frame::Data(id, buffer[..n].to_vec()).encoded()) {
                    return;
                }
            }
        }
    }
    said(&Frame::Ended(id).encoded());
}

/// The way to `socket`: itself, or, where its path is too long for an address, a link to it in
/// a directory of its own, taken away as it is dropped. Where none can be made, `socket` again,
/// tried as it is: Linux takes a path of up to 107 bytes, macOS of up to 103.
fn aliased(socket: PathBuf) -> (PathBuf, Option<Dir>) {
    if socket.as_os_str().len() <= crate::node::attach::LONGEST {
        return (socket, None);
    }
    let Ok(dir) = Dir::made("/s".len()) else {
        return (socket, None);
    };
    let link = dir.path().join("s");
    if std::os::unix::fs::symlink(&socket, &link).is_err() {
        return (socket, None);
    }
    (link, Some(dir))
}

/// Carries every connection the relay announces on `events` to the cog's `socket`, and back
/// through `feed`, until the relay ends; `first` is what it said after its first line.
pub(crate) fn spliced(
    events: std::sync::mpsc::Receiver<Event>,
    first: Vec<u8>,
    feed: Arc<dyn Feed>,
    socket: PathBuf,
) {
    // Held until the relay ends, and the link with it.
    let (socket, _alias) = aliased(socket);
    let mut frames = Frames::default();
    let mut held: HashMap<u32, Writer> = HashMap::new();
    let mut take = |more: &[u8]| -> bool {
        let Ok(taken) = frames.take(more) else {
            return false;
        };
        for frame in taken {
            match frame {
                Frame::Opened(id) => match UnixStream::connect(&socket)
                    .and_then(|stream| Ok((stream.try_clone()?, stream)))
                {
                    Ok((reading, writing)) => {
                        held.insert(id, writer(writing));
                        let feed = Arc::clone(&feed);
                        let _ = std::thread::Builder::new()
                            .name("hmz-relayed".into())
                            .spawn(move || reader(id, reading, |frame| feed.send(frame).is_ok()));
                    }
                    Err(_) => {
                        let _ = feed.send(&Frame::Ended(id).encoded());
                    }
                },
                Frame::Data(id, data) => {
                    if let Some(writes) = held.get(&id) {
                        let _ = writes.send(Some(data));
                    }
                }
                Frame::Ended(id) => {
                    if let Some(writes) = held.remove(&id) {
                        let _ = writes.send(None);
                    }
                }
            }
        }
        true
    };
    if !take(&first) {
        return;
    }
    for event in events {
        match event {
            Event::Chunk(Stream::Stdout, data) => {
                if !take(&data) {
                    break;
                }
            }
            Event::Chunk(..) | Event::End(_) => {}
            Event::Done(_) => break,
        }
    }
    // The relay has gone, and every connection it carried with it.
    for (_, writes) in held.drain() {
        let _ = writes.send(None);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn frames_are_read_back_however_the_bytes_were_cut() {
        let sent = [
            Frame::Opened(1),
            Frame::Data(1, b"hello\n".to_vec()),
            Frame::Data(7, Vec::new()),
            Frame::Ended(1),
        ];
        let bytes: Vec<u8> = sent.iter().flat_map(Frame::encoded).collect();
        let mut frames = Frames::default();
        let mut got = Vec::new();
        for one in bytes.chunks(3) {
            got.extend(frames.take(one).unwrap());
        }
        assert_eq!(got, sent);
    }

    #[test]
    fn bytes_that_are_no_frame_are_refused() {
        let mut frames = Frames::default();
        assert!(frames.take(&[9, 0, 0, 0, 1, 0, 0, 0, 0]).is_err());
        let mut frames = Frames::default();
        assert!(
            frames
                .take(&[2, 0, 0, 0, 1, 0xff, 0xff, 0xff, 0xff])
                .is_err()
        );
    }
}

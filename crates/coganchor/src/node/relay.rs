//! Relaying: a relay node splicing two hops byte for byte (coganchor.md §5.9).
//!
//! The bytes are opaque here: the relayed edge's own TLS-PSK runs end to end inside. Nothing
//! closes half-way: once either direction ends, by end of stream or by error, both hops are
//! closed.
//!
//! Both directions are driven by one task, each hop polled whole rather than split in halves:
//! a hop is a TLS stream, whose reading may need to write and whose writing may need to read,
//! and halves on two tasks would each set the one waker the socket keeps per direction.

use std::future::poll_fn;
use std::io;
use std::pin::Pin;
use std::task::{Context, Poll, ready};

use tokio::io::{AsyncRead, AsyncWrite, AsyncWriteExt, ReadBuf};

use crate::node::edges::Carrier;

/// How much one direction reads before it writes.
const BUFFER: usize = 64 * 1024;

/// One direction of a splice: what was read and is not yet written.
struct Direction {
    buffer: Box<[u8]>,
    start: usize,
    end: usize,
}

impl Direction {
    fn new() -> Direction {
        Direction {
            buffer: vec![0; BUFFER].into_boxed_slice(),
            start: 0,
            end: 0,
        }
    }

    /// Copies from `from` to `to` until it would wait; ready once `from` has ended or either
    /// has failed.
    fn poll(
        &mut self,
        cx: &mut Context<'_>,
        from: &mut Carrier,
        to: &mut Carrier,
    ) -> Poll<io::Result<()>> {
        loop {
            while self.start < self.end {
                let wrote =
                    ready!(Pin::new(&mut *to).poll_write(cx, &self.buffer[self.start..self.end]))?;
                if wrote == 0 {
                    return Poll::Ready(Err(io::ErrorKind::WriteZero.into()));
                }
                self.start += wrote;
            }
            ready!(Pin::new(&mut *to).poll_flush(cx))?;
            let mut read = ReadBuf::new(&mut self.buffer);
            ready!(Pin::new(&mut *from).poll_read(cx, &mut read))?;
            let n = read.filled().len();
            if n == 0 {
                return Poll::Ready(Ok(()));
            }
            (self.start, self.end) = (0, n);
        }
    }
}

/// Copies bytes between `a` and `b` both ways until either direction ends, then closes both.
pub async fn splice(mut a: Carrier, mut b: Carrier) {
    let (mut ab, mut ba) = (Direction::new(), Direction::new());
    poll_fn(|cx| {
        if ab.poll(cx, &mut a, &mut b).is_ready() || ba.poll(cx, &mut b, &mut a).is_ready() {
            return Poll::Ready(());
        }
        Poll::Pending
    })
    .await;
    let _ = a.shutdown().await;
    let _ = b.shutdown().await;
}

#[cfg(test)]
mod tests {
    use super::*;
    use tokio::io::AsyncReadExt;

    #[tokio::test]
    async fn a_splice_carries_both_ways_and_closes_both_at_once() {
        let (x, x_far) = tokio::io::duplex(64);
        let (y, y_far) = tokio::io::duplex(64);
        let spliced = tokio::spawn(splice(Box::new(x_far), Box::new(y_far)));
        let (mut x_read, mut x_write) = tokio::io::split(x);
        let (mut y_read, mut y_write) = tokio::io::split(y);
        x_write.write_all(b"ping").await.unwrap();
        let mut got = [0u8; 4];
        y_read.read_exact(&mut got).await.unwrap();
        assert_eq!(&got, b"ping");
        y_write.write_all(b"pong").await.unwrap();
        x_read.read_exact(&mut got).await.unwrap();
        assert_eq!(&got, b"pong");
        // Ending one direction closes the other too: no half-close.
        x_write.shutdown().await.unwrap();
        let mut rest = Vec::new();
        y_read.read_to_end(&mut rest).await.unwrap();
        assert!(rest.is_empty());
        assert_eq!(x_read.read(&mut got).await.unwrap(), 0);
        spliced.await.unwrap();
    }
}

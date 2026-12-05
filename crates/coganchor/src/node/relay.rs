//! Relaying: a relay node splicing two hops byte for byte (coganchor.md §5.9).
//!
//! The bytes are opaque here: the relayed edge's own TLS-PSK runs end to end inside. Nothing
//! closes half-way: once either direction ends, by end of stream or by error, both hops are
//! closed.

use tokio::io::AsyncWriteExt;

use crate::node::edges::Carrier;

/// Copies bytes between `a` and `b` both ways until either direction ends, then closes both.
pub async fn splice(a: Carrier, b: Carrier) {
    let (mut a_read, mut a_write) = tokio::io::split(a);
    let (mut b_read, mut b_write) = tokio::io::split(b);
    tokio::select! {
        _ = tokio::io::copy(&mut a_read, &mut b_write) => {}
        _ = tokio::io::copy(&mut b_read, &mut a_write) => {}
    }
    let _ = a_write.shutdown().await;
    let _ = b_write.shutdown().await;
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

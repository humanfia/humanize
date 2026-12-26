//! Shared TLS 1.3 External PSK -> `ingress.sock` downgrade preamble -> bidirectional splice.

use std::time::Duration;

use tokio::io::{AsyncRead, AsyncReadExt, AsyncWrite, AsyncWriteExt, Interest};
use tokio::net::UnixStream;
use tokio::time::{sleep, timeout};

use crate::net::psk;
use crate::paths;
use crate::secrets::SecretsStore;

/// Formats the mandatory first-line JSON downgrade preamble for `ingress.sock`.
pub fn preamble(device: &str) -> Vec<u8> {
    #[derive(serde::Serialize)]
    struct Preamble<'a> {
        trusted: bool,
        device: &'a str,
    }
    let mut bytes = serde_json::to_vec(&Preamble {
        trusted: false,
        device,
    })
    .expect("JSON serialization of preamble");
    bytes.push(b'\n');
    bytes
}

/// Terminates TLS 1.3 External PSK against read-only `secrets.json`, connects to `ingress.sock`
/// (verifying peer UID), writes the downgrade preamble, and splices bytes bidirectionally until
/// either side closes (no half-close).
pub async fn carry_to_ingress<S>(stream: S, secrets: SecretsStore, kind: &'static str)
where
    S: AsyncRead + AsyncWrite + Unpin + Send + 'static,
{
    let lookup_store = secrets.clone();
    let (mut secured, device) = match psk::answer(stream, move |id| lookup_store.find(id)).await {
        Ok(res) => res,
        Err(why) => {
            tracing::warn!("a {kind} client was refused: {why}");
            return;
        }
    };

    let ingress_path = paths::ingress_socket_path();
    let mut ingress = match paths::connect_verified_unix(&ingress_path).await {
        Ok(sock) => sock,
        Err(why) => {
            tracing::warn!("a {kind} client could not be carried to ingress: {why}");
            let _ = secured.shutdown().await;
            return;
        }
    };

    if let Err(why) = ingress.write_all(&preamble(&device)).await {
        tracing::warn!("a {kind} client could not write ingress preamble: {why}");
        let _ = secured.shutdown().await;
        return;
    }

    splice_no_half_close(secured, ingress).await;
}

/// How often it is looked whether the daemon is still there while a client takes nothing.
const LOOKS: Duration = Duration::from_millis(250);

/// Until the other end of `stream` is found closed, though what it said last is still unread.
async fn closed(stream: &UnixStream) {
    loop {
        sleep(LOOKS).await;
        match stream.ready(Interest::READABLE).await {
            Ok(ready) if !ready.is_read_closed() => {}
            _ => return,
        }
    }
}

/// Splices a client to the daemon without half-close: once either ends, both are closed. What
/// either said last is passed on: the client's to its end, though it takes no more itself, and the
/// daemon's for as long as the client takes it. One that takes nothing is closed with the daemon,
/// whose end would else never be read up to.
pub async fn splice_no_half_close<A>(client: A, daemon: UnixStream)
where
    A: AsyncRead + AsyncWrite + Unpin,
{
    let (mut client_read, mut client_write) = tokio::io::split(client);
    let (mut daemon_read, mut daemon_write) = daemon.into_split();

    let outwards = async {
        let mut held = vec![0; 16 * 1024];
        while let Ok(read @ 1..) = daemon_read.read(&mut held).await {
            let passes = async {
                client_write.write_all(&held[..read]).await?;
                client_write.flush().await
            };
            tokio::select! {
                biased;
                passed = passes => if passed.is_err() {
                    // It has gone, and what it said before may still be on its way: the daemon is
                    // read on, which would else wait to be, and read no more itself.
                    while let Ok(1..) = daemon_read.read(&mut held).await {}
                    return;
                },
                () = closed(daemon_read.as_ref()) => return,
            }
        }
        let _ = timeout(LOOKS, client_write.shutdown()).await;
    };

    tokio::select! {
        _ = tokio::io::copy(&mut client_read, &mut daemon_write) => {}
        () = outwards => {}
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A revoked device is closed by the daemon, and must be by this too: one that reads nothing
    /// would else keep its connection for as long as it liked.
    #[tokio::test(start_paused = true)]
    async fn a_client_that_reads_nothing_is_closed_once_the_daemon_is_gone() {
        let (mut client, ours) = tokio::io::duplex(64);
        let (theirs, mut daemon) = UnixStream::pair().unwrap();
        let splicing = tokio::spawn(splice_no_half_close(ours, theirs));
        client.write_all(b"in\n").await.unwrap();
        let mut said = [0; 3];
        daemon.read_exact(&mut said).await.unwrap();
        daemon.write_all(&[b'x'; 4096]).await.unwrap();
        drop(daemon);
        tokio::time::timeout(LOOKS * 4, splicing)
            .await
            .expect("it is still open")
            .unwrap();
    }

    /// One that reads, though slowly, is given all the daemon said before its end.
    #[tokio::test(start_paused = true)]
    async fn a_client_that_reads_is_given_what_the_daemon_said_last() {
        let (mut client, ours) = tokio::io::duplex(1024);
        let (theirs, mut daemon) = UnixStream::pair().unwrap();
        let splicing = tokio::spawn(splice_no_half_close(ours, theirs));
        daemon.write_all(&[b'x'; 65536]).await.unwrap();
        drop(daemon);
        let (mut said, mut held) = (0, [0; 1024]);
        while let read @ 1.. = client.read(&mut held).await.unwrap() {
            said += read;
            sleep(LOOKS / 50).await;
        }
        assert_eq!(said, 65536);
        splicing.await.unwrap();
    }

    /// A client that leaves while the daemon still talks to it is heard to its last word.
    #[tokio::test]
    async fn what_a_client_said_last_reaches_a_daemon_that_goes_on_talking() {
        const SAID: usize = 1024 * 1024;
        let (mut client, ours) = tokio::io::duplex(64 * 1024);
        let (theirs, daemon) = UnixStream::pair().unwrap();
        tokio::spawn(splice_no_half_close(ours, theirs));
        let (mut hears, mut talks) = daemon.into_split();
        tokio::spawn(async move { while talks.write_all(&[b'x'; 4096]).await.is_ok() {} });
        tokio::spawn(async move { client.write_all(&[b'y'; SAID]).await });
        let (mut heard, mut held) = (0, vec![0; 16 * 1024]);
        while let Ok(read @ 1..) = hears.read(&mut held).await {
            heard += read;
            // So that some of it always waits to be read.
            sleep(LOOKS / 250).await;
        }
        assert_eq!(heard, SAID);
    }
}

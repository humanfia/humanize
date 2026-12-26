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

/// How long an end that is still there may take over what is left once the other is gone.
pub(crate) const PARTING: Duration = Duration::from_secs(5);

/// How long an end that is told that no more comes may say nothing before it is taken to stay.
const SILENCE: Duration = Duration::from_secs(1);

/// Tells an end that no more comes, and reads away what it still says until it closes: closed
/// over that, it could not say it, and would hear no more of what it was told before.
pub(crate) async fn parts(mut reads: impl AsyncRead + Unpin, mut writes: impl AsyncWrite + Unpin) {
    let reads_away = async {
        let mut held = vec![0; 16 * 1024];
        while let Ok(Ok(1..)) = timeout(SILENCE, reads.read(&mut held)).await {}
    };
    let _ = timeout(PARTING, async {
        tokio::join!(writes.shutdown(), reads_away)
    })
    .await;
}

/// Until the other end of `stream` is found closed, though what it said last is still unread.
async fn closed(stream: &UnixStream) {
    loop {
        match stream.ready(Interest::READABLE).await {
            Ok(ready) if !ready.is_read_closed() => sleep(LOOKS).await,
            _ => return,
        }
    }
}

/// Reads away what a client goes on saying, until it ends: closed over what is unread, its
/// connection would be reset, and what it was told last lost.
async fn unheard(client: &mut (impl AsyncRead + Unpin)) {
    let _ = tokio::io::copy(client, &mut tokio::io::sink()).await;
}

/// Splices a client to the daemon without half-close: once either ends, both are closed. What
/// either said last is passed on: the client's to its end, though it takes no more itself, and the
/// daemon's for as long as the client takes it. One that takes nothing is closed soon after the
/// daemon, whose end would else never be read up to.
pub async fn splice_no_half_close<A>(client: A, daemon: UnixStream)
where
    A: AsyncRead + AsyncWrite + Unpin,
{
    let (mut client_read, mut client_write) = tokio::io::split(client);
    let (mut daemon_read, mut daemon_write) = daemon.into_split();

    let inwards = async {
        let mut held = vec![0; 16 * 1024];
        while let Ok(read @ 1..) = client_read.read(&mut held).await {
            if daemon_write.write_all(&held[..read]).await.is_ok() {
                continue;
            }
            // What the daemon said last may be on its way still, which ends as that has gone
            // out; one that is there and only reads no more has half-closed.
            let stays = async {
                let gone = closed(daemon_write.as_ref());
                if timeout(PARTING, gone).await.is_ok() {
                    std::future::pending::<()>().await;
                }
            };
            tokio::select! {
                () = unheard(&mut client_read) => {}
                () = stays => {}
            }
            return false;
        }
        true
    };

    let outwards = async {
        let mut held = vec![0; 16 * 1024];
        while let Ok(read @ 1..) = daemon_read.read(&mut held).await {
            let passes = async {
                client_write.write_all(&held[..read]).await?;
                client_write.flush().await
            };
            let given_up = async {
                closed(daemon_read.as_ref()).await;
                sleep(PARTING).await;
            };
            tokio::select! {
                biased;
                passed = passes => if passed.is_err() {
                    // It has gone, and what it said before may still be on its way: the daemon is
                    // read on, which would else wait to be, and read no more itself.
                    while let Ok(1..) = daemon_read.read(&mut held).await {}
                    return false;
                },
                () = given_up => return false,
            }
        }
        matches!(timeout(PARTING, client_write.shutdown()).await, Ok(Ok(())))
    };

    let (heard, told) = tokio::select! {
        heard = inwards => (heard, false),
        told = outwards => (false, told),
    };
    if heard {
        drop((client_read, client_write));
        parts(daemon_read, daemon_write).await;
        return;
    }
    drop((daemon_read, daemon_write));
    if told {
        let _ = timeout(PARTING, unheard(&mut client_read)).await;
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
        tokio::time::timeout(PARTING * 3, splicing)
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
        // As the client reads: a Mac's socket holds 8 KiB of it.
        tokio::spawn(async move { daemon.write_all(&[b'x'; 65536]).await.unwrap() });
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
        // The daemon reads no more once it cannot say something, as its peers do.
        let mut talking =
            tokio::spawn(async move { while talks.write_all(&[b'x'; 4096]).await.is_ok() {} });
        tokio::spawn(async move { client.write_all(&[b'y'; SAID]).await });
        let (mut heard, mut held) = (0, vec![0; 16 * 1024]);
        loop {
            let read = tokio::select! {
                biased;
                _ = &mut talking => break,
                read = hears.read(&mut held) => read,
            };
            let Ok(read @ 1..) = read else { break };
            heard += read;
            // So that some of it always waits to be read.
            sleep(LOOKS / 250).await;
        }
        talking.abort();
        assert_eq!(heard, SAID);
    }
}

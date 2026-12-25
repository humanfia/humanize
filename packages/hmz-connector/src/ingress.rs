//! Shared TLS 1.3 External PSK -> `ingress.sock` downgrade preamble -> bidirectional splice.

use std::time::Duration;

use tokio::io::{AsyncRead, AsyncWrite, AsyncWriteExt};

use crate::net::psk;
use crate::paths;
use crate::secrets::SecretsStore;

/// How long an unread client has to drain daemon bytes once `ingress.sock` closes.
const DRAIN_TIMEOUT: Duration = Duration::from_secs(5);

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

/// Splices two bidirectional async streams without half-close: when either direction reaches EOF
/// or errors, the other direction is allowed up to `DRAIN_TIMEOUT` (only when ingress ends first)
/// or immediately cancelled, and both sides are shut down.
pub async fn splice_no_half_close<A, B>(a: A, b: B)
where
    A: AsyncRead + AsyncWrite + Unpin,
    B: AsyncRead + AsyncWrite + Unpin,
{
    let (mut a_read, mut a_write) = tokio::io::split(a);
    let (mut b_read, mut b_write) = tokio::io::split(b);

    let a_to_b = async {
        let _ = tokio::io::copy(&mut a_read, &mut b_write).await;
        let _ = b_write.shutdown().await;
    };
    let b_to_a = async {
        let _ = tokio::io::copy(&mut b_read, &mut a_write).await;
        let _ = a_write.shutdown().await;
    };

    tokio::pin!(a_to_b);
    tokio::pin!(b_to_a);

    tokio::select! {
        () = &mut a_to_b => {
            // Client ended: close both sides immediately.
        }
        () = &mut b_to_a => {
            // Ingress ended: give a brief drain window then close.
            let _ = tokio::time::timeout(DRAIN_TIMEOUT, &mut a_to_b).await;
        }
    }
}

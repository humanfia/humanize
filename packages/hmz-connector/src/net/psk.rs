//! TLS-PSK: TLS 1.3 with an external PSK, over any carrier at all, as
//! `hmz.trust.psk` speaks it.
//!
//! Both ends prove they hold one named secret and nothing else: the client offers the
//! secret's identity and its PSK, the server looks the identity up among its secrets, and the
//! handshake ends only where both hold the same PSK. TLS 1.3 alone, `TLS_AES_128_GCM_SHA256` or
//! `TLS_CHACHA20_POLY1305_SHA256`, always with a fresh (EC)DHE share (`psk_dhe_ke`, OpenSSL's
//! only mode unless told otherwise), ALPN `hmz`; no certificate either way, no session ticket,
//! and nothing sent until the handshake is over.
//!
//! OpenSSL, since rustls has no external PSK. The PSK goes in through OpenSSL's PSK callbacks,
//! which in TLS 1.3 make an external PSK whose hash is SHA-256: what Python's `ssl` does too.
//!
//! ```no_run
//! # async fn f(tcp: tokio::net::TcpStream, secret: hmz_connector::net::secret::Secret) -> std::io::Result<()> {
//! use hmz_connector::net::psk;
//! let session = psk::dial(tcp, &secret).await?;
//! # Ok(()) }
//! ```

use std::io;
use std::pin::Pin;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use openssl::ssl::{
    AlpnError, Ssl, SslContext, SslContextBuilder, SslMethod, SslOptions, SslVerifyMode,
    SslVersion, select_next_proto,
};
use tokio::io::{AsyncRead, AsyncWrite};
use tokio_openssl::SslStream;

use super::secret::Secret;

/// The one application protocol either side offers.
pub const ALPN: &str = "hmz";

/// The cipher suites a session may use: those of SHA-256, which the PSK is for.
pub const CIPHERS: [&str; 2] = ["TLS_AES_128_GCM_SHA256", "TLS_CHACHA20_POLY1305_SHA256"];

/// How long a handshake may take: an end that connects and says nothing is let go.
pub const HANDSHAKING: Duration = Duration::from_secs(30);

/// ALPN as it crosses the wire: each protocol prefixed by its length.
const ALPN_WIRE: &[u8] = b"\x03hmz";

/// A session inside TLS-PSK: a carrier itself, of the same reads and writes.
pub type Secured<S> = SslStream<S>;

/// Opens TLS-PSK as the client, offering one secret.
///
/// Fails with [`io::ErrorKind::PermissionDenied`] where the other end did not accept the
/// secret, agreed on what this does not speak, or closed during the handshake, and with
/// [`io::ErrorKind::TimedOut`] after [`HANDSHAKING`].
pub async fn dial<S>(io: S, secret: &Secret) -> io::Result<Secured<S>>
where
    S: AsyncRead + AsyncWrite + Unpin,
{
    let mut context = context(SslMethod::tls_client())?;
    // No authority is loaded, so a server that answers with a certificate is refused.
    context.set_verify(SslVerifyMode::PEER);
    context.set_alpn_protos(ALPN_WIRE).map_err(failed)?;
    let identity = secret.identity();
    let key = secret.psk();
    context.set_psk_client_callback(move |_, _hint, offered, psk| {
        // The identity is a C string: its 32 bytes and a NUL.
        let said = identity.as_bytes();
        if offered.len() <= said.len() || psk.len() < key.len() {
            return Ok(0);
        }
        offered[..said.len()].copy_from_slice(said);
        offered[said.len()] = 0;
        psk[..key.len()].copy_from_slice(&key);
        Ok(key.len())
    });
    let mut stream =
        SslStream::new(Ssl::new(&context.build()).map_err(failed)?, io).map_err(failed)?;
    shaken(
        Pin::new(&mut stream).connect(),
        "the other end did not accept this secret",
    )
    .await?;
    spoken(&stream)?;
    Ok(stream)
}

/// Answers TLS-PSK as the server, admitting a client that holds one of its secrets.
///
/// `find` is handed the identity the client offered, which proves nothing yet, and gives back
/// the secret it is of and that secret's name, or `None` ([`super::secret::find`] looks one up
/// among several). The answer is the session and the name of the secret it was opened with,
/// which only now is proved held.
///
/// Fails with [`io::ErrorKind::PermissionDenied`] where the client offered no secret `find`
/// knows or the handshake fails, and with [`io::ErrorKind::TimedOut`] after [`HANDSHAKING`].
pub async fn answer<S, F>(io: S, find: F) -> io::Result<(Secured<S>, String)>
where
    S: AsyncRead + AsyncWrite + Unpin,
    F: Fn(&str) -> Option<(String, Secret)> + Send + Sync + 'static,
{
    let mut context = context(SslMethod::tls_server())?;
    // A session is never resumed: each is opened with the secret, as it is now.
    context.set_num_tickets(0).map_err(failed)?;
    context.set_alpn_select_callback(|_, offered| {
        select_next_proto(ALPN_WIRE, offered).ok_or(AlpnError::ALERT_FATAL)
    });
    let found: Arc<Mutex<Option<String>>> = Arc::default();
    let named = found.clone();
    context.set_psk_server_callback(move |_, identity, psk| {
        let held = identity
            .and_then(|identity| std::str::from_utf8(identity).ok())
            .and_then(&find);
        let Some((name, secret)) = held else {
            return Ok(0);
        };
        let key = secret.psk();
        if psk.len() < key.len() {
            return Ok(0);
        }
        psk[..key.len()].copy_from_slice(&key);
        *named.lock().unwrap() = Some(name);
        Ok(key.len())
    });
    let mut stream =
        SslStream::new(Ssl::new(&context.build()).map_err(failed)?, io).map_err(failed)?;
    shaken(
        Pin::new(&mut stream).accept(),
        "the client offered no secret held here",
    )
    .await?;
    spoken(&stream)?;
    let name = found.lock().unwrap().take();
    match name {
        Some(name) => Ok((stream, name)),
        None => Err(refused("the client offered no secret held here")),
    }
}

/// What either side's TLS is: 1.3 alone, the two suites, no tickets.
fn context(method: SslMethod) -> io::Result<SslContextBuilder> {
    let mut context = SslContext::builder(method).map_err(failed)?;
    context
        .set_min_proto_version(Some(SslVersion::TLS1_3))
        .map_err(failed)?;
    context
        .set_max_proto_version(Some(SslVersion::TLS1_3))
        .map_err(failed)?;
    context
        .set_ciphersuites(&CIPHERS.join(":"))
        .map_err(failed)?;
    context.set_options(SslOptions::NO_TICKET);
    if let Some(path) = std::env::var_os("SSLKEYLOGFILE").filter(|p| !p.is_empty()) {
        context.set_keylog_callback(move |_, line| keeps(path.as_ref(), line));
    }
    Ok(context)
}

/// Appends a line of secrets to a file that other sessions and other programs append to as well.
fn keeps(at: &std::path::Path, line: &str) {
    use std::io::Write;
    let mut open = std::fs::OpenOptions::new();
    if let Ok(mut file) = open.create(true).append(true).open(at) {
        // With its end in one write, or another's line comes between the two.
        let _ = file.write_all(format!("{line}\n").as_bytes());
    }
}

/// Runs a handshake to its end within [`HANDSHAKING`].
async fn shaken(
    handshake: impl Future<Output = Result<(), openssl::ssl::Error>>,
    why: &str,
) -> io::Result<()> {
    match tokio::time::timeout(HANDSHAKING, handshake).await {
        Ok(Ok(())) => Ok(()),
        Ok(Err(error)) => {
            tracing::debug!("TLS-PSK handshake failed: {error}");
            Err(refused(why))
        }
        Err(_) => Err(io::Error::new(
            io::ErrorKind::TimedOut,
            "the TLS-PSK handshake took too long",
        )),
    }
}

/// Refuses a session that agreed on another application protocol or cipher suite.
fn spoken<S>(stream: &Secured<S>) -> io::Result<()> {
    let ssl = stream.ssl();
    let alpn = ssl.selected_alpn_protocol() == Some(ALPN.as_bytes());
    let suite = ssl
        .current_cipher()
        .is_some_and(|cipher| CIPHERS.contains(&cipher.standard_name().unwrap_or(cipher.name())));
    if alpn && suite {
        Ok(())
    } else {
        Err(refused("the other end does not speak hmz"))
    }
}

fn refused(why: &str) -> io::Error {
    io::Error::new(io::ErrorKind::PermissionDenied, why.to_owned())
}

fn failed(error: openssl::error::ErrorStack) -> io::Error {
    io::Error::other(error)
}

#[cfg(test)]
mod tests {
    use super::*;
    use tokio::io::{AsyncReadExt, AsyncWriteExt};

    /// ENVIRONMENT, SSLKEYLOGFILE: what sessions append at once is there line by line.
    #[test]
    fn secrets_kept_at_once_are_each_a_line() {
        let dir = tempfile::tempdir().unwrap();
        let at = dir.path().join("keys");
        let line = |of: usize| format!("CLIENT_TRAFFIC_SECRET_0 {of:064x} {of:064x}");
        std::thread::scope(|all| {
            for of in 0..8 {
                let at = &at;
                all.spawn(move || (0..500).for_each(|_| keeps(at, &line(of))));
            }
        });
        let said = std::fs::read_to_string(&at).unwrap();
        assert_eq!(said.lines().count(), 4000);
        for of in 0..8 {
            let whole = said.lines().filter(|one| *one == line(of)).count();
            assert_eq!(whole, 500, "of {of}");
        }
    }

    async fn pair(
        ours: Secret,
        theirs: Vec<(&'static str, Secret)>,
    ) -> (
        io::Result<Secured<tokio::io::DuplexStream>>,
        io::Result<String>,
    ) {
        let (a, b) = tokio::io::duplex(1 << 16);
        let serving = tokio::spawn(async move {
            let found = answer(b, move |identity| {
                super::super::secret::find(theirs.iter().map(|(n, s)| (*n, s)), identity)
            })
            .await;
            match found {
                Ok((mut stream, name)) => {
                    let mut said = [0u8; 5];
                    stream.read_exact(&mut said).await.unwrap();
                    stream.write_all(&said).await.unwrap();
                    stream.shutdown().await.unwrap();
                    Ok(name)
                }
                Err(error) => Err(error),
            }
        });
        let dialled = dial(a, &ours).await;
        let dialled = match dialled {
            Ok(mut stream) => {
                stream.write_all(b"hello").await.unwrap();
                let mut back = Vec::new();
                stream.read_to_end(&mut back).await.unwrap();
                assert_eq!(back, b"hello");
                Ok(stream)
            }
            Err(error) => Err(error),
        };
        (dialled, serving.await.unwrap())
    }

    #[tokio::test]
    async fn one_secret_opens_a_session_named_by_it() {
        let secret = Secret::generate();
        let (dialled, name) = pair(
            secret.clone(),
            vec![("other", Secret::generate()), ("laptop", secret)],
        )
        .await;
        let stream = dialled.unwrap();
        assert_eq!(name.unwrap(), "laptop");
        let ssl = stream.ssl();
        assert_eq!(ssl.version_str(), "TLSv1.3");
        assert!(ssl.peer_certificate().is_none());
    }

    /// A secret revoked leaves its holder no ticket to come in by.
    #[tokio::test]
    async fn no_session_can_be_resumed() {
        let secret = Secret::generate();
        let (a, b) = tokio::io::duplex(1 << 16);
        let held = secret.clone();
        let serving = tokio::spawn(async move {
            let find = move |_: &str| Some(("laptop".to_owned(), held.clone()));
            let (mut stream, _) = answer(b, find).await.unwrap();
            stream.write_all(b"said").await.unwrap();
            stream
        });

        // A client that would keep a ticket, where it is sent one.
        let mut context = SslContext::builder(SslMethod::tls_client()).unwrap();
        context.set_alpn_protos(ALPN_WIRE).unwrap();
        context.set_ciphersuites(&CIPHERS.join(":")).unwrap();
        context.set_session_cache_mode(openssl::ssl::SslSessionCacheMode::CLIENT);
        let tickets: Arc<Mutex<usize>> = Arc::default();
        let kept = tickets.clone();
        context.set_new_session_callback(move |_, _| *kept.lock().unwrap() += 1);
        context.set_psk_client_callback(move |_, _, offered, psk| {
            let (said, key) = (secret.identity(), secret.psk());
            offered[..said.len()].copy_from_slice(said.as_bytes());
            offered[said.len()] = 0;
            psk[..key.len()].copy_from_slice(&key);
            Ok(key.len())
        });
        let mut client = SslStream::new(Ssl::new(&context.build()).unwrap(), a).unwrap();
        Pin::new(&mut client).connect().await.unwrap();
        // Read after whatever ended the handshake, a ticket among it.
        let mut said = [0; 4];
        client.read_exact(&mut said).await.unwrap();
        assert_eq!(&said, b"said");
        assert_eq!(*tickets.lock().unwrap(), 0);
        drop(serving.await.unwrap());
    }

    #[tokio::test]
    async fn another_secret_is_refused_both_ways() {
        let (dialled, name) = pair(Secret::generate(), vec![("x", Secret::generate())]).await;
        assert_eq!(dialled.unwrap_err().kind(), io::ErrorKind::PermissionDenied);
        assert_eq!(name.unwrap_err().kind(), io::ErrorKind::PermissionDenied);
    }
}

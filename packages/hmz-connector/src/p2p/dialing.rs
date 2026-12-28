//! Reaching the server of a WebSocket medium: straight, or by the HTTP proxy the environment names.

use std::collections::BTreeSet;
use std::ffi::OsString;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use anyhow::{Context as _, anyhow, bail};
use base64::Engine as _;
use base64::engine::general_purpose::STANDARD as BASE64;
use reqwest::Url;
use rumqttc::tokio_rustls::TlsConnector;
use rumqttc::tokio_rustls::rustls::crypto::{CryptoProvider, ring};
use rumqttc::tokio_rustls::rustls::pki_types::ServerName;
use rumqttc::tokio_rustls::rustls::{ClientConfig, RootCertStore};
use tokio::io::{AsyncRead, AsyncReadExt, AsyncWrite, AsyncWriteExt};
use tokio::net::TcpStream;
use tokio::time::{Instant, timeout_at};
use tokio_tungstenite::{Connector, MaybeTlsStream, WebSocketStream, client_async_tls_with_config};

/// How long a server that was not reached is left alone.
const AGAIN_AFTER: Duration = Duration::from_secs(5);
/// The most reasons that are said, should a proxy have ever another one.
const MOST_SAID: usize = 32;
/// How long a server and its proxy together have to be reached.
const CONNECT_TIMEOUT: Duration = Duration::from_secs(10);
/// The most of an answer a proxy is let send ahead of the tunnel.
const MOST_OF_A_HEAD: usize = 16 * 1024;

pub trait Io: AsyncRead + AsyncWrite + Send + Unpin {}
impl<T: AsyncRead + AsyncWrite + Send + Unpin> Io for T {}

pub type Socket = WebSocketStream<MaybeTlsStream<Box<dyn Io>>>;

/// That it was the proxy, and not the server, that could not be reached or would not serve.
#[derive(Debug)]
struct Unproxied;

impl std::fmt::Display for Unproxied {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str("the proxy of the environment cannot be used")
    }
}

/// A WebSocket to `url`, through the proxy the environment names for it if it names one. A proxy
/// that cannot be used is an error: what was to go through it never goes around it.
pub async fn dialed(url: &str) -> anyhow::Result<Socket> {
    let until = Instant::now() + CONNECT_TIMEOUT;
    let to = Url::parse(url)?;
    let (host, port) = place(&to)?;
    let stream: Box<dyn Io> = match proxy_for(to.scheme(), &host).context(Unproxied)? {
        Some(proxy) => timeout_at(until, tunneled(&proxy, &host, port))
            .await
            .unwrap_or_else(|_| Err(anyhow!("{} did not answer in time", told_as(&proxy))))
            .context(Unproxied)?,
        None => {
            let reached = timeout_at(until, TcpStream::connect((bare(&host), port))).await;
            Box::new(reached.with_context(|| format!("{url}: timed out connecting"))??)
        }
    };
    let secured_by = Some(Connector::Rustls(trusting()));
    let greeted = client_async_tls_with_config(url, stream, None, secured_by);
    let greeted = timeout_at(until, greeted).await;
    let (socket, _) = greeted.with_context(|| format!("{url}: timed out connecting"))??;
    Ok(socket)
}

/// A WebSocket to `url`, tried for until there is one. What is wrong with the proxy is said, since
/// it takes every server away at once.
pub async fn dialed_at_last(url: &str) -> Socket {
    loop {
        match dialed(url).await {
            Ok(socket) => return socket,
            Err(why) if why.is::<Unproxied>() => unproxied(url, &why),
            Err(why) => tracing::debug!("p2p: {url} is not reached: {why:#}"),
        }
        tokio::time::sleep(AGAIN_AFTER).await;
    }
}

/// Says that a server is not reached for what is wrong with the proxy, aloud but once: they all
/// have the same to say of it.
pub fn unproxied(url: &str, why: &anyhow::Error) {
    let reason = format!("{why:#}");
    if is_new(&reason) {
        tracing::warn!("p2p: {url} is not reached, nor may others be: {reason}");
    } else {
        tracing::debug!("p2p: {url} is not reached: {reason}");
    }
}

/// Whether something about the proxy was not said yet, which it is from now on.
fn is_new(reason: &str) -> bool {
    static SAID: Mutex<BTreeSet<String>> = Mutex::new(BTreeSet::new());
    let mut said = SAID.lock().unwrap();
    said.len() < MOST_SAID && said.insert(reason.to_owned())
}

/// The host of a URL, an IPv6 address in its brackets, and its port.
fn place(url: &Url) -> anyhow::Result<(String, u16)> {
    let host = url.host_str().context("a URL without a host")?;
    let port = url
        .port_or_known_default()
        .context("a URL without a port")?;
    Ok((host.to_owned(), port))
}

/// A host as a name to look up: an IPv6 address out of its brackets.
fn bare(host: &str) -> &str {
    host.trim_start_matches('[').trim_end_matches(']')
}

/// What a variable of a proxy is set to, and the name it is set by: the one in capitals, or the
/// same in small letters where that is not set. An empty one is not set.
fn set(name: &str) -> Option<(String, OsString)> {
    let small = name.to_ascii_lowercase();
    [name.to_owned(), small].into_iter().find_map(|name| {
        let value = std::env::var_os(&name).filter(|value| !value.is_empty())?;
        Some((name, value))
    })
}

/// The proxy the environment names for what is reached by a scheme at a host, unless `NO_PROXY` has
/// it reached straight. One that cannot be used is an error, but for one of another kind named in
/// small letters: that is left aside, and said once.
pub fn proxy_for(scheme: &str, host: &str) -> anyhow::Result<Option<Url>> {
    let own = if matches!(scheme, "wss" | "https") {
        "HTTPS_PROXY"
    } else {
        "HTTP_PROXY"
    };
    let named: Vec<_> = [own, "ALL_PROXY"].into_iter().filter_map(set).collect();
    if named.is_empty() {
        return Ok(None);
    }
    if let Some((name, straight)) = set("NO_PROXY") {
        let straight = straight.to_str();
        let straight = straight.with_context(|| format!("{name} is not text"))?;
        if goes_straight(straight, host) {
            return Ok(None);
        }
    }
    for (name, value) in named {
        // The value may hold a password, and one with a `/`, `?` or `#` in it ends up in any part
        // of the URL: so the value is not told, nor any part of what is not a whole proxy.
        let unread = || anyhow!("{name} is not the URL of a proxy");
        let value = value.to_str().ok_or_else(unread)?;
        let proxy = if value.contains("://") {
            Url::parse(value)
        } else {
            Url::parse(&format!("http://{value}"))
        };
        let proxy = proxy.map_err(|_| unread())?;
        if !matches!(proxy.scheme(), "http" | "https") {
            let kind = ["socks4", "socks4a", "socks5", "socks5h"]
                .into_iter()
                .find(|kind| *kind == proxy.scheme())
                .unwrap_or("different");
            let why = format!(
                "{name} names a {kind} proxy, and only http and https proxies are supported"
            );
            if name.starts_with(|one: char| one.is_ascii_uppercase()) {
                bail!(why);
            }
            if is_new(&why) {
                tracing::warn!("p2p: {why}: it is left aside");
            }
            continue;
        }
        if !matches!(proxy.path(), "" | "/")
            || proxy.query().is_some()
            || proxy.fragment().is_some()
        {
            return Err(unread());
        }
        return Ok(Some(proxy));
    }
    Ok(None)
}

/// A proxy as an error names it: by its host and port, without who asks.
fn told_as(proxy: &Url) -> String {
    let port = proxy.port_or_known_default().unwrap_or_default();
    format!("proxy {}:{port}", proxy.host_str().unwrap_or_default())
}

/// Whether a `NO_PROXY` names a host, or a domain it is in.
fn goes_straight(named: &str, host: &str) -> bool {
    let host = bare(host).to_ascii_lowercase();
    named.split(',').any(|one| {
        let one = one.trim().to_ascii_lowercase();
        if one == "*" {
            return true;
        }
        let one = bare(one.trim_start_matches("*.").trim_start_matches('.'));
        !one.is_empty()
            && host
                .strip_suffix(one)
                .is_some_and(|before| before.is_empty() || before.ends_with('.'))
    })
}

/// A connection to a host that a proxy makes (RFC 9110, section 9.3.6).
async fn tunneled(proxy: &Url, host: &str, port: u16) -> anyhow::Result<Box<dyn Io>> {
    let (through, at) = place(proxy)?;
    let named = told_as(proxy);
    let stream = TcpStream::connect((bare(&through), at))
        .await
        .with_context(|| named.clone())?;
    let mut stream: Box<dyn Io> = if proxy.scheme() == "https" {
        Box::new(
            secured(stream, bare(&through))
                .await
                .with_context(|| named.clone())?,
        )
    } else {
        Box::new(stream)
    };
    let mut asks = format!("CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n");
    if !proxy.username().is_empty() || proxy.password().is_some() {
        let mut who = decoded(proxy.username());
        who.push(b':');
        who.extend(decoded(proxy.password().unwrap_or_default()));
        asks += &format!("Proxy-Authorization: Basic {}\r\n", BASE64.encode(who));
    }
    asks += "\r\n";
    stream.write_all(asks.as_bytes()).await?;
    stream.flush().await?;

    // One byte at a time, since what follows the head is the tunnel's.
    let mut head = Vec::new();
    while !head.ends_with(b"\r\n\r\n") {
        if head.len() == MOST_OF_A_HEAD {
            bail!("{named} gave no end to its answer");
        }
        let next = stream.read_u8().await;
        head.push(next.with_context(|| format!("{named} ended without an answer"))?);
    }
    let head = String::from_utf8_lossy(&head);
    let status = head.lines().next().unwrap_or_default();
    let code = status.split(' ').nth(1).unwrap_or_default();
    if !status.starts_with("HTTP/1.") || code.len() != 3 || !code.starts_with('2') {
        bail!("{named} refused: {status}");
    }
    Ok(stream)
}

/// The stream secured to a proxy that is an `https` one, by the authorities the system trusts.
async fn secured(stream: TcpStream, host: &str) -> anyhow::Result<impl Io + 'static> {
    let name = ServerName::try_from(host.to_owned())?;
    let connector = TlsConnector::from(trusting());
    Ok(connector.connect(name, stream).await?)
}

/// What TLS is done by, which is what `reqwest` does it by as well: `aws-lc-rs`, that `rustls` would
/// rather have for its post-quantum algorithms, is a C library more to build for each target. It is
/// named wherever there is TLS: left to find one, `rustls` panics in a program that has both.
#[expect(deprecated, reason = "it has no post-quantum algorithms, as before")]
fn provider() -> CryptoProvider {
    ring::default_provider()
}

/// A TLS client that trusts the authorities the system does. One it cannot make out is passed
/// over: `TlsConfiguration::default` panics over it.
pub fn trusting() -> Arc<ClientConfig> {
    let found = rustls_native_certs::load_native_certs();
    for why in &found.errors {
        tracing::debug!("certificates of the system: {why}");
    }
    let mut trusted = RootCertStore::empty();
    trusted.add_parsable_certificates(found.certs);
    let config = ClientConfig::builder_with_provider(Arc::new(provider()))
        .with_safe_default_protocol_versions()
        .expect("ring has ciphers of each version")
        .with_root_certificates(trusted);
    Arc::new(config.with_no_client_auth())
}

/// What a part of a URL says, its percent signs undone.
fn decoded(part: &str) -> Vec<u8> {
    let mut said = Vec::with_capacity(part.len());
    let mut rest = part.as_bytes();
    while let Some((&first, after)) = rest.split_first() {
        let escaped = after
            .get(..2)
            .filter(|_| first == b'%')
            .and_then(|two| hex::decode(two).ok());
        if let Some(byte) = escaped {
            said.extend(byte);
            rest = &after[2..];
        } else {
            said.push(first);
            rest = after;
        }
    }
    said
}

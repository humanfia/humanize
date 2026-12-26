//! Reaching the server of a WebSocket medium: straight, or by the HTTP proxy the environment names.

use std::time::Duration;

use anyhow::{Context as _, anyhow, bail};
use base64::Engine as _;
use base64::engine::general_purpose::STANDARD as BASE64;
use reqwest::Url;
use rumqttc::TlsConfiguration;
use rumqttc::tokio_rustls::TlsConnector;
use rumqttc::tokio_rustls::rustls::pki_types::ServerName;
use tokio::io::{AsyncRead, AsyncReadExt, AsyncWrite, AsyncWriteExt};
use tokio::net::TcpStream;
use tokio_tungstenite::{MaybeTlsStream, WebSocketStream};

/// How long a server and its proxy together have to be reached.
const CONNECT_TIMEOUT: Duration = Duration::from_secs(10);
/// The most of an answer a proxy is let send ahead of the tunnel.
const MOST_OF_A_HEAD: usize = 16 * 1024;

pub trait Io: AsyncRead + AsyncWrite + Send + Unpin {}
impl<T: AsyncRead + AsyncWrite + Send + Unpin> Io for T {}

pub type Socket = WebSocketStream<MaybeTlsStream<Box<dyn Io>>>;

/// A WebSocket to `url`, through the proxy the environment names for it if it names one. A proxy
/// that cannot be used is an error: what was to go through it never goes around it.
pub async fn dialed(url: &str) -> anyhow::Result<Socket> {
    let reached = async {
        let to = Url::parse(url)?;
        let (host, port) = place(&to)?;
        let stream: Box<dyn Io> = match proxy_for(to.scheme(), &host)? {
            Some(proxy) => tunneled(&proxy, &host, port).await?,
            None => Box::new(TcpStream::connect((bare(&host), port)).await?),
        };
        let (socket, _) = tokio_tungstenite::client_async_tls(url, stream).await?;
        Ok(socket)
    };
    tokio::time::timeout(CONNECT_TIMEOUT, reached)
        .await
        .map_err(|_| anyhow!("{url}: timed out connecting"))?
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

/// The proxy the environment names for a host, unless `NO_PROXY` has it reached straight.
fn proxy_for(scheme: &str, host: &str) -> anyhow::Result<Option<Url>> {
    let set = |name: &str| std::env::var(name).ok().filter(|value| !value.is_empty());
    let own = if scheme == "wss" {
        "HTTPS_PROXY"
    } else {
        "HTTP_PROXY"
    };
    let Some((name, value)) = [own, "ALL_PROXY"]
        .into_iter()
        .find_map(|name| Some((name, set(name)?)))
    else {
        return Ok(None);
    };
    if set("NO_PROXY").is_some_and(|named| goes_straight(&named, host)) {
        return Ok(None);
    }
    let value = if value.contains("://") {
        value
    } else {
        format!("http://{value}")
    };
    // The value may hold a password, so neither it nor what is wrong with it is told.
    let proxy = Url::parse(&value).map_err(|_| anyhow!("{name} is not a URL"))?;
    if !matches!(proxy.scheme(), "http" | "https") {
        let scheme = proxy.scheme();
        bail!("{name} names a {scheme} proxy, and only http and https proxies are supported");
    }
    Ok(Some(proxy))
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
    let named = format!("proxy {through}:{at}");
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
        bail!("{named} refused {host}:{port}: {status}");
    }
    Ok(stream)
}

/// The stream secured to a proxy that is an `https` one, by the authorities the system trusts.
async fn secured(stream: TcpStream, host: &str) -> anyhow::Result<impl Io + 'static> {
    // It reads files, and panics over those it cannot read.
    let trusted = tokio::task::spawn_blocking(TlsConfiguration::default).await;
    let Ok(TlsConfiguration::Rustls(trusted)) = trusted else {
        bail!("the certificates of this system could not be read");
    };
    let name = ServerName::try_from(host.to_owned())?;
    Ok(TlsConnector::from(trusted).connect(name, stream).await?)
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

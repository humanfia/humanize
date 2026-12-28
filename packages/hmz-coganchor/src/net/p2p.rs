//! A `p2p` carrier: one WebRTC data channel between two nodes, as a byte stream.
//!
//! The offerer opens exactly one data channel, labelled `hmz`, ordered and reliable. Its binary
//! messages carry consecutive bytes of the carrier, each at most [`CHUNK`] bytes; a text message
//! closes it, both ways. Each description carries every ICE candidate its side gathered: ICE
//! does not trickle, so one [`Signal`] each way is the whole of the signalling, and the
//! controller carries both over its control channel.
//!
//! [`offer`] and [`answer`] give up unless the channel opens within [`OPEN_TIMEOUT`].

use std::io;
use std::pin::Pin;
use std::sync::Arc;
use std::task::{Context, Poll};
use std::time::Duration;

use anyhow::{Context as _, anyhow, bail};
use bytes::BytesMut;
use futures_util::{Stream, StreamExt};
use serde::{Deserialize, Serialize};
use tokio::io::{AsyncRead, AsyncReadExt, AsyncWrite, AsyncWriteExt, DuplexStream, ReadBuf};
use tokio::sync::{mpsc, watch};
use tokio::time::Instant;
use webrtc::data_channel::{
    DataChannel, DataChannelEvent, RTCDataChannelInit, RTCDataChannelState,
};
use webrtc::peer_connection::{
    PeerConnection, PeerConnectionBuilder, PeerConnectionEventHandler, RTCConfigurationBuilder,
    RTCIceGatheringState, RTCIceServer, RTCPeerConnectionState, RTCSessionDescription,
};

/// The STUN servers both ends use, on top of the setting `ice_servers`.
pub const STUN: [&str; 4] = [
    "stun:stun.l.google.com:19302",
    "stun:stun1.l.google.com:19302",
    "stun:stun.cloudflare.com:3478",
    "stun:global.stun.twilio.com:3478",
];

/// The label of the one data channel an offer opens.
pub const LABEL: &str = "hmz";

/// The most bytes one message of the data channel carries.
pub const CHUNK: usize = 16384;

/// How long a carrier may take to open, from the call that starts it.
pub const OPEN_TIMEOUT: Duration = Duration::from_secs(30);

/// How long closing may wait for the other side, while that takes nothing of what is left and does
/// not close, before the connection is closed anyway.
const CLOSING: Duration = Duration::from_secs(5);

/// How long closing may wait for the other side while that still takes something: for what is left
/// to go out, and then for it to arrive.
const CLOSING_AT_MOST: Duration = Duration::from_secs(60);

/// How often it is looked whether the other side has closed the channel.
const LOOKS: Duration = Duration::from_millis(50);

/// The bytes that may wait to leave on the channel before a write waits for them.
const SEND_LIMIT: usize = 1024 * 1024;

/// The bytes buffered between the stream and the channel, each way.
const BUFFER: usize = 256 * 1024;

/// The addresses a connection binds: every interface, either family.
const ANY: [&str; 2] = ["0.0.0.0:0", "[::]:0"];

/// What a text message closing the channel says; its content is not read.
const CLOSE: &str = "close";

/// One STUN or TURN server, as WebRTC names its fields and the setting `ice_servers` holds it.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct IceServer {
    /// One URL or several.
    #[serde(with = "one_or_many")]
    pub urls: Vec<String>,
    /// The user name of a TURN server.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub username: Option<String>,
    /// The credential of a TURN server.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub credential: Option<String>,
}

mod one_or_many {
    use serde::{Deserialize, Deserializer, Serialize, Serializer};

    #[derive(Deserialize)]
    #[serde(untagged)]
    enum Urls {
        One(String),
        Many(Vec<String>),
    }

    pub fn serialize<S: Serializer>(urls: &[String], serializer: S) -> Result<S::Ok, S::Error> {
        urls.serialize(serializer)
    }

    pub fn deserialize<'de, D: Deserializer<'de>>(
        deserializer: D,
    ) -> Result<Vec<String>, D::Error> {
        let urls = match Urls::deserialize(deserializer)? {
            Urls::One(url) => vec![url],
            Urls::Many(urls) => urls,
        };
        if urls.is_empty() {
            return Err(serde::de::Error::custom("an ICE server names no URL"));
        }
        Ok(urls)
    }
}

/// The STUN and TURN servers one end of a carrier uses.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct IceServers(pub Vec<IceServer>);

impl IceServers {
    /// The built-in [`STUN`] servers followed by those of the setting `ice_servers`.
    pub fn with_setting(setting: impl IntoIterator<Item = IceServer>) -> Self {
        let mut servers = Self::default();
        servers.0.extend(setting);
        servers
    }

    /// No server at all: only host candidates are gathered.
    pub fn none() -> Self {
        Self(Vec::new())
    }

    fn rtc(&self) -> Vec<RTCIceServer> {
        self.0
            .iter()
            .map(|server| RTCIceServer {
                urls: server.urls.clone(),
                username: server.username.clone().unwrap_or_default(),
                credential: server.credential.clone().unwrap_or_default(),
            })
            .collect()
    }
}

impl Default for IceServers {
    /// The built-in [`STUN`] servers alone.
    fn default() -> Self {
        Self(
            STUN.iter()
                .map(|url| IceServer {
                    urls: vec![(*url).to_owned()],
                    username: None,
                    credential: None,
                })
                .collect(),
        )
    }
}

/// Whether a signal offers a connection or answers an offer.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum SignalType {
    Offer,
    Answer,
}

/// One description, `{"v": 1, "type": <type>, "sdp": <sdp>}`, with exactly those keys.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Signal {
    /// Always 1; a signal of another version is dropped.
    pub v: u32,
    /// Offer or answer.
    #[serde(rename = "type")]
    pub kind: SignalType,
    /// The session description, every gathered candidate in it.
    pub sdp: String,
}

impl Signal {
    /// The version of [`Signal`] this module speaks.
    pub const VERSION: u32 = 1;

    /// An offer of `sdp`.
    pub fn offer(sdp: String) -> Self {
        Self {
            v: Self::VERSION,
            kind: SignalType::Offer,
            sdp,
        }
    }

    /// An answer of `sdp`.
    pub fn answer(sdp: String) -> Self {
        Self {
            v: Self::VERSION,
            kind: SignalType::Answer,
            sdp,
        }
    }
}

/// Opens a carrier as the offerer: sends one offer through `send_signal` and keeps the first
/// answer `recv_signal` yields, dropping every other signal.
///
/// A signal carries no offer id: `recv_signal` yields the signals of this one edge alone.
///
/// # Errors
///
/// If the connection cannot be made, `recv_signal` ends before an answer, the answer does not
/// fit the offer, or the channel has not opened within [`OPEN_TIMEOUT`].
pub async fn offer<F, S>(
    servers: &IceServers,
    send_signal: F,
    recv_signal: S,
) -> anyhow::Result<P2pStream>
where
    F: FnMut(Signal) + Send,
    S: Stream<Item = Signal> + Unpin + Send,
{
    open(Side::Offer, servers, &ANY, send_signal, recv_signal).await
}

/// Opens a carrier as the answerer: keeps the first offer `recv_signal` yields, dropping every
/// other signal, and sends one answer through `send_signal`.
///
/// # Errors
///
/// If the connection cannot be made, `recv_signal` ends before an offer, the offer is not one
/// this side can answer or opens a channel other than `hmz`, or the channel has not opened
/// within [`OPEN_TIMEOUT`].
pub async fn answer<F, S>(
    servers: &IceServers,
    send_signal: F,
    recv_signal: S,
) -> anyhow::Result<P2pStream>
where
    F: FnMut(Signal) + Send,
    S: Stream<Item = Signal> + Unpin + Send,
{
    open(Side::Answer, servers, &ANY, send_signal, recv_signal).await
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Side {
    Offer,
    Answer,
}

/// What the connection's driver tells the side waiting on it.
struct Events {
    gathered: watch::Sender<bool>,
    failed: watch::Sender<bool>,
    lost: watch::Sender<bool>,
    channels: mpsc::UnboundedSender<Arc<dyn DataChannel>>,
}

#[async_trait::async_trait]
impl PeerConnectionEventHandler for Events {
    async fn on_ice_gathering_state_change(&self, state: RTCIceGatheringState) {
        if state == RTCIceGatheringState::Complete {
            self.gathered.send_replace(true);
        }
    }

    async fn on_connection_state_change(&self, state: RTCPeerConnectionState) {
        if matches!(
            state,
            RTCPeerConnectionState::Failed | RTCPeerConnectionState::Closed
        ) {
            self.failed.send_replace(true);
        }
        if state == RTCPeerConnectionState::Failed {
            self.lost.send_replace(true);
        }
    }

    async fn on_data_channel(&self, channel: Arc<dyn DataChannel>) {
        // Handed over, never awaited on here: this runs on the connection's driver.
        let _ = self.channels.send(channel);
    }
}

struct Waits {
    gathered: watch::Receiver<bool>,
    failed: watch::Receiver<bool>,
    channels: mpsc::UnboundedReceiver<Arc<dyn DataChannel>>,
}

async fn open<F, S>(
    side: Side,
    servers: &IceServers,
    udp: &[&str],
    send_signal: F,
    recv_signal: S,
) -> anyhow::Result<P2pStream>
where
    F: FnMut(Signal) + Send,
    S: Stream<Item = Signal> + Unpin + Send,
{
    let deadline = Instant::now() + OPEN_TIMEOUT;
    let (gathered, gathered_rx) = watch::channel(false);
    let (failed, failed_rx) = watch::channel(false);
    let (lost, lost_rx) = watch::channel(false);
    let (channels, channels_rx) = mpsc::unbounded_channel();
    let peer: Arc<dyn PeerConnection> = Arc::new(
        PeerConnectionBuilder::new()
            .with_configuration(
                RTCConfigurationBuilder::new()
                    .with_ice_servers(servers.rtc())
                    .build(),
            )
            .with_handler(Arc::new(Events {
                gathered,
                failed,
                lost,
                channels,
            }))
            .with_udp_addrs(udp.iter().map(|addr| (*addr).to_owned()).collect())
            .with_data_channel_send_buffer_limit(SEND_LIMIT)
            .build()
            .await
            .context("cannot make a WebRTC connection")?,
    );
    let mut waits = Waits {
        gathered: gathered_rx,
        failed: failed_rx,
        channels: channels_rx,
    };
    let negotiated = tokio::time::timeout_at(deadline, async {
        match side {
            Side::Offer => offering(&peer, &mut waits, send_signal, recv_signal).await,
            Side::Answer => answering(&peer, &mut waits, send_signal, recv_signal).await,
        }
    })
    .await;
    match negotiated {
        Ok(Ok(channel)) => {
            // The offer opens exactly one channel: any other is closed as it comes.
            let mut extra = waits.channels;
            tokio::spawn(async move {
                while let Some(channel) = extra.recv().await {
                    let _ = channel.close().await;
                }
            });
            Ok(P2pStream::new(peer, channel, lost_rx))
        }
        Ok(Err(error)) => {
            let _ = peer.close().await;
            Err(error)
        }
        Err(_) => {
            let _ = peer.close().await;
            bail!(
                "the p2p carrier did not open within {} seconds",
                OPEN_TIMEOUT.as_secs()
            )
        }
    }
}

async fn offering<F, S>(
    peer: &Arc<dyn PeerConnection>,
    waits: &mut Waits,
    mut send_signal: F,
    mut recv_signal: S,
) -> anyhow::Result<Arc<dyn DataChannel>>
where
    F: FnMut(Signal) + Send,
    S: Stream<Item = Signal> + Unpin + Send,
{
    let channel = peer
        .create_data_channel(LABEL, Some(RTCDataChannelInit::default()))
        .await
        .context("cannot open the data channel")?;
    let offer = peer
        .create_offer(None)
        .await
        .context("cannot make an offer")?;
    send_signal(Signal::offer(describe(peer, offer, waits).await?));
    let sdp = next(&mut recv_signal, SignalType::Answer).await?;
    let answer = RTCSessionDescription::answer(sdp).context("the answer is not a description")?;
    peer.set_remote_description(answer)
        .await
        .context("the answer does not fit the offer")?;
    opened(&channel, waits).await?;
    Ok(channel)
}

async fn answering<F, S>(
    peer: &Arc<dyn PeerConnection>,
    waits: &mut Waits,
    mut send_signal: F,
    mut recv_signal: S,
) -> anyhow::Result<Arc<dyn DataChannel>>
where
    F: FnMut(Signal) + Send,
    S: Stream<Item = Signal> + Unpin + Send,
{
    let sdp = next(&mut recv_signal, SignalType::Offer).await?;
    let offer = RTCSessionDescription::offer(sdp).context("the offer is not a description")?;
    peer.set_remote_description(offer)
        .await
        .context("the offer cannot be answered")?;
    let answer = peer
        .create_answer(None)
        .await
        .context("cannot make an answer")?;
    send_signal(Signal::answer(describe(peer, answer, waits).await?));
    let channel = tokio::select! {
        channel = waits.channels.recv() => channel.ok_or_else(|| anyhow!("the connection ended"))?,
        _ = waits.failed.wait_for(|failed| *failed) => bail!("the WebRTC connection failed"),
    };
    let label = channel.label().await.unwrap_or_default();
    if label != LABEL {
        bail!("the offer opened the data channel {label:?}, not {LABEL:?}");
    }
    let ordered = channel.ordered().await.unwrap_or(false);
    let retransmits = channel.max_retransmits().await.ok().flatten();
    let lifetime = channel.max_packet_life_time().await.ok().flatten();
    if !ordered || retransmits.is_some() || lifetime.is_some() {
        bail!("the offer opened the data channel {LABEL:?} unordered or unreliable");
    }
    opened(&channel, waits).await?;
    Ok(channel)
}

/// The first signal of `kind` and version 1 the stream yields.
async fn next<S: Stream<Item = Signal> + Unpin>(
    signals: &mut S,
    kind: SignalType,
) -> anyhow::Result<String> {
    while let Some(signal) = signals.next().await {
        if signal.v == Signal::VERSION && signal.kind == kind {
            return Ok(signal.sdp);
        }
    }
    bail!("the signals ended before an {kind:?} came")
}

/// Sets the local description and gives it back once every candidate is gathered into it.
async fn describe(
    peer: &Arc<dyn PeerConnection>,
    description: RTCSessionDescription,
    waits: &mut Waits,
) -> anyhow::Result<String> {
    peer.set_local_description(description)
        .await
        .context("cannot set the local description")?;
    waits
        .gathered
        .wait_for(|gathered| *gathered)
        .await
        .map_err(|_| anyhow!("the connection ended while gathering candidates"))?;
    let local = peer
        .local_description()
        .await
        .ok_or_else(|| anyhow!("the connection has no local description"))?;
    Ok(local.sdp)
}

/// Waits for the channel to open.
async fn opened(channel: &Arc<dyn DataChannel>, waits: &mut Waits) -> anyhow::Result<()> {
    loop {
        if channel.ready_state().await.ok() == Some(RTCDataChannelState::Open) {
            return Ok(());
        }
        tokio::select! {
            event = channel.poll() => match event {
                Some(DataChannelEvent::OnOpen) => return Ok(()),
                Some(DataChannelEvent::OnClose) | None => bail!("the data channel closed before it opened"),
                Some(_) => {}
            },
            _ = waits.failed.wait_for(|failed| *failed) => bail!("the WebRTC connection failed"),
        }
    }
}

/// Waits for the other side to close the channel, or to say that it does as this one has: it reads
/// nothing after that. The connection forgets a channel that was closed at once, but may say so
/// only as it next has something to do, up to two seconds later.
async fn closed(channel: &Arc<dyn DataChannel>) {
    loop {
        tokio::select! {
            event = channel.poll() => {
                match event {
                    Some(DataChannelEvent::OnMessage(message)) if !message.is_string => {}
                    Some(DataChannelEvent::OnMessage(_) | DataChannelEvent::OnClose) | None => {
                        return;
                    }
                    Some(_) => {}
                }
            }
            () = tokio::time::sleep(LOOKS) => {
                if channel.ready_state().await.is_err() {
                    return;
                }
            }
        }
    }
}

/// Ends once the other side has taken nothing for [`CLOSING`] of what was sent to it: over a slow
/// link, what is left takes longer than that to arrive.
async fn stalled(channel: &Arc<dyn DataChannel>) {
    let mut left = usize::MAX;
    let mut since = Instant::now();
    while since.elapsed() < CLOSING {
        let now = channel.outstanding_bytes().await.unwrap_or(0);
        if now < left {
            (left, since) = (now, Instant::now());
        }
        tokio::time::sleep(LOOKS).await;
    }
}

/// An open `p2p` carrier: bytes each way until either side closes it.
///
/// Shutting the stream down or dropping it closes the carrier both ways, as a text message on
/// the channel; one from the other side ends what is read here after the bytes before it, and
/// makes further writes fail.
pub struct P2pStream {
    inner: DuplexStream,
    /// Dropped with the stream, which is how it is known to be.
    _held: watch::Sender<()>,
}

impl P2pStream {
    fn new(
        peer: Arc<dyn PeerConnection>,
        channel: Arc<dyn DataChannel>,
        lost: watch::Receiver<bool>,
    ) -> Self {
        let (inner, pump) = tokio::io::duplex(BUFFER);
        let (_held, held) = watch::channel(());
        tokio::spawn(carry(peer, channel, lost, held, pump));
        Self { inner, _held }
    }
}

/// Carries bytes between the stream and the channel until either ends, or until the other side is
/// given up for lost, which the channel itself never says; then closes both. Once nothing is `held`
/// any more, the stream was dropped, and the other side is waited for only while it takes what is
/// left ([`stalled`]), and no longer than [`CLOSING_AT_MOST`] for either step.
async fn carry(
    peer: Arc<dyn PeerConnection>,
    channel: Arc<dyn DataChannel>,
    mut lost: watch::Receiver<bool>,
    mut held: watch::Receiver<()>,
    pump: DuplexStream,
) {
    let (mut from_stream, mut to_stream) = tokio::io::split(pump);
    let mut gone = held.clone();
    let inbound = async {
        let mut is_read = true;
        loop {
            // What came before is read first.
            let event = tokio::select! {
                biased;
                event = channel.poll() => event,
                _ = lost.wait_for(|lost| *lost) => return,
            };
            match event {
                Some(DataChannelEvent::OnMessage(message)) if !message.is_string => {
                    // Nobody reads any more: what was written before is still to go out, and
                    // `outbound` ends once it has.
                    is_read = is_read && to_stream.write_all(&message.data).await.is_ok();
                }
                Some(DataChannelEvent::OnMessage(_) | DataChannelEvent::OnClose) | None => return,
                Some(_) => {}
            }
        }
    };
    let outbound = async {
        let mut buffer = vec![0; CHUNK];
        loop {
            match from_stream.read(&mut buffer).await {
                Ok(0) | Err(_) => return true,
                Ok(n) => {
                    // The channel waits for as long as the other side is there and takes nothing.
                    let given_up = async {
                        let _ = held.wait_for(|()| false).await;
                        stalled(&channel).await;
                    };
                    let sent = tokio::select! {
                        sent = channel.send(BytesMut::from(&buffer[..n])) => sent.is_ok(),
                        () = given_up => false,
                    };
                    if !sent {
                        return false;
                    }
                }
            }
        }
    };
    let overdue = async {
        let _ = gone.wait_for(|()| false).await;
        tokio::time::sleep(CLOSING_AT_MOST).await;
    };
    let is_all_sent = tokio::select! {
        () = inbound => false,
        is_all_sent = outbound => is_all_sent,
        () = overdue => false,
    };
    // Both halves go: what is read ends after the bytes already buffered, and writing fails.
    drop((from_stream, to_stream));
    if is_all_sent {
        // The other side closes its channel once it reads the text, after every byte before it.
        let told = async {
            if channel.send_text(CLOSE).await.is_ok() {
                closed(&channel).await;
            }
        };
        tokio::select! {
            () = told => {}
            () = stalled(&channel) => {}
            () = tokio::time::sleep(CLOSING_AT_MOST) => {}
        }
    }
    let _ = channel.close().await;
    let _ = peer.close().await;
}

impl AsyncRead for P2pStream {
    fn poll_read(
        mut self: Pin<&mut Self>,
        cx: &mut Context<'_>,
        buf: &mut ReadBuf<'_>,
    ) -> Poll<io::Result<()>> {
        Pin::new(&mut self.inner).poll_read(cx, buf)
    }
}

impl AsyncWrite for P2pStream {
    fn poll_write(
        mut self: Pin<&mut Self>,
        cx: &mut Context<'_>,
        buf: &[u8],
    ) -> Poll<io::Result<usize>> {
        Pin::new(&mut self.inner).poll_write(cx, buf)
    }

    fn poll_flush(mut self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<io::Result<()>> {
        Pin::new(&mut self.inner).poll_flush(cx)
    }

    fn poll_shutdown(mut self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<io::Result<()>> {
        Pin::new(&mut self.inner).poll_shutdown(cx)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use futures_util::stream;
    use sha2::{Digest, Sha256};
    use tokio::net::UdpSocket;
    use tokio::sync::mpsc::{UnboundedReceiver, UnboundedSender};

    const LOOPBACK: [&str; 1] = ["127.0.0.1:0"];

    fn signals(rx: UnboundedReceiver<Signal>) -> impl Stream<Item = Signal> + Unpin + Send {
        Box::pin(stream::unfold(rx, |mut rx| async move {
            rx.recv().await.map(|s| (s, rx))
        }))
    }

    async fn pair() -> (P2pStream, P2pStream) {
        let (to_answerer, from_offerer) = mpsc::unbounded_channel();
        let (to_offerer, from_answerer) = mpsc::unbounded_channel();
        let none = IceServers::none();
        let offerer = open(
            Side::Offer,
            &none,
            &LOOPBACK,
            move |signal| {
                let _ = to_answerer.send(signal);
            },
            signals(from_answerer),
        );
        let answerer = open(
            Side::Answer,
            &none,
            &LOOPBACK,
            move |signal| {
                let _ = to_offerer.send(signal);
            },
            signals(from_offerer),
        );
        let (a, b) = tokio::join!(offerer, answerer);
        (a.expect("offer"), b.expect("answer"))
    }

    #[tokio::test(flavor = "multi_thread", worker_threads = 4)]
    async fn bulk_both_ways_then_close() {
        let (a, mut b) = pair().await;
        let size = 4 * 1024 * 1024 + 123;
        let data: Vec<u8> = (0..size).map(|i| (i * 31 % 251) as u8).collect();
        let want = Sha256::digest(&data);

        let sent = data.clone();
        let (mut a_read, mut a_write) = tokio::io::split(a);
        let writer = tokio::spawn(async move {
            a_write.write_all(&sent).await.unwrap();
            a_write
        });
        let mut got = vec![0; size];
        b.read_exact(&mut got).await.unwrap();
        assert_eq!(Sha256::digest(&got), want);

        b.write_all(&data[..CHUNK * 3 + 7]).await.unwrap();
        let mut back = vec![0; CHUNK * 3 + 7];
        a_read.read_exact(&mut back).await.unwrap();
        assert_eq!(back, data[..CHUNK * 3 + 7]);

        // Closing one side ends the other's reads and fails its writes.
        b.shutdown().await.unwrap();
        drop(b);
        let mut rest = Vec::new();
        tokio::time::timeout(Duration::from_secs(10), a_read.read_to_end(&mut rest))
            .await
            .expect("EOF in time")
            .unwrap();
        assert!(rest.is_empty());
        a_write = writer.await.unwrap();
        let failed = tokio::time::timeout(Duration::from_secs(10), async {
            loop {
                if a_write.write_all(b"x").await.is_err() {
                    return;
                }
                tokio::time::sleep(Duration::from_millis(10)).await;
            }
        })
        .await;
        assert!(
            failed.is_ok(),
            "writes keep succeeding after the other side closed"
        );
        drop(a_read.unsplit(a_write));
    }

    #[tokio::test(flavor = "multi_thread", worker_threads = 4)]
    async fn bytes_written_before_close_arrive() {
        let (mut a, mut b) = pair().await;
        let data = vec![7u8; CHUNK * 10];
        a.write_all(&data).await.unwrap();
        a.shutdown().await.unwrap();
        drop(a);
        let mut got = Vec::new();
        tokio::time::timeout(Duration::from_secs(10), b.read_to_end(&mut got))
            .await
            .expect("EOF in time")
            .unwrap();
        assert_eq!(got, data);
    }

    /// Two sides whose datagrams go by way of here, those of the first at `rate` bytes a second.
    async fn slow_pair(rate: f64) -> (P2pStream, P2pStream) {
        let (to_answerer, from_offerer) = mpsc::unbounded_channel();
        let (to_offerer, from_answerer) = mpsc::unbounded_channel();
        let bind = || async { Arc::new(UdpSocket::bind(LOOPBACK[0]).await.unwrap()) };
        // Each stands in for one side: what comes to it is sent on, as from it, to the other.
        let (as_first, as_second) = (bind().await, bind().await);
        let (first_at, second_at) = (watch::channel(0), watch::channel(0));
        for (at, by, mut to, rate) in [
            (as_second.clone(), as_first.clone(), second_at.1, rate),
            (
                as_first.clone(),
                as_second.clone(),
                first_at.1,
                f64::INFINITY,
            ),
        ] {
            let (queue, mut queued) = mpsc::unbounded_channel();
            tokio::spawn(async move {
                let mut buffer = vec![0; 65536];
                while let Ok(n) = at.recv(&mut buffer).await {
                    let _ = queue.send(buffer[..n].to_vec());
                }
            });
            tokio::spawn(async move {
                let to = *to.wait_for(|port| *port != 0).await.unwrap();
                let mut free = Instant::now();
                while let Some(datagram) = queued.recv().await {
                    let takes = Duration::from_secs_f64(datagram.len() as f64 / rate);
                    free = free.max(Instant::now()) + takes;
                    tokio::time::sleep_until(free).await;
                    let _ = by.send_to(&datagram, ("127.0.0.1", to)).await;
                }
            });
        }
        let tells = |at: watch::Sender<u16>, stand_in: &UdpSocket, to: UnboundedSender<Signal>| {
            let stand_in = stand_in.local_addr().unwrap().port();
            move |mut signal: Signal| {
                let found = signal.sdp.lines().find(|l| l.starts_with("a=candidate:"));
                let port = found.unwrap().split(' ').nth(5).unwrap().to_owned();
                let (own, instead) = (format!(" {port} typ"), format!(" {stand_in} typ"));
                signal.sdp = signal.sdp.replace(&own, &instead);
                at.send_replace(port.parse().unwrap());
                let _ = to.send(signal);
            }
        };
        let none = IceServers::none();
        let first = open(
            Side::Offer,
            &none,
            &LOOPBACK,
            tells(first_at.0, &as_first, to_answerer),
            signals(from_answerer),
        );
        let second = open(
            Side::Answer,
            &none,
            &LOOPBACK,
            tells(second_at.0, &as_second, to_offerer),
            signals(from_offerer),
        );
        let (first, second) = tokio::join!(first, second);
        (first.expect("offer"), second.expect("answer"))
    }

    /// All there is to read until the end, which may take long but not stand still.
    async fn read_to_end(from: &mut (impl AsyncRead + Unpin)) -> Vec<u8> {
        let mut got = Vec::new();
        loop {
            let read = tokio::time::timeout(Duration::from_secs(30), from.read_buf(&mut got)).await;
            match read {
                Ok(Ok(0)) => return got,
                Ok(read) => drop(read.unwrap()),
                Err(_) => panic!("nothing came after {} bytes, nor the end", got.len()),
            }
        }
    }

    /// A side that goes says all it had said first, however long the way there takes for it.
    #[tokio::test(flavor = "multi_thread", worker_threads = 4)]
    async fn bytes_written_before_close_arrive_over_a_slow_link() {
        let (mut a, mut b) = slow_pair(64.0 * 1024.0).await;
        let data: Vec<u8> = (0..SEND_LIMIT).map(|i| (i * 31 % 251) as u8).collect();
        a.write_all(&data).await.unwrap();
        drop(a);
        let got = read_to_end(&mut b).await;
        assert_eq!(got.len(), data.len());
        assert!(got == data);
    }

    /// A side that goes while more is still sent to it says all it had said first.
    #[tokio::test(flavor = "multi_thread", worker_threads = 4)]
    async fn bytes_written_before_close_arrive_though_more_is_sent_here() {
        let (mut a, b) = pair().await;
        let (mut b_read, mut b_write) = tokio::io::split(b);
        // Which nobody reads, so that some of it always waits to be.
        let sending = tokio::spawn(async move {
            let more = vec![1u8; CHUNK];
            while b_write.write_all(&more).await.is_ok() {}
        });
        let data: Vec<u8> = (0..SEND_LIMIT * 4).map(|i| (i * 31 % 251) as u8).collect();
        let said = data.clone();
        let saying = tokio::spawn(async move {
            a.write_all(&said).await.unwrap();
            drop(a);
        });
        let got = read_to_end(&mut b_read).await;
        assert_eq!(got.len(), data.len());
        assert!(got == data);
        saying.await.unwrap();
        sending.await.unwrap();
    }

    /// ICE gives a side up within 30 seconds, and nothing else says that it is gone.
    #[test]
    fn a_side_that_vanished_ends_what_is_read() {
        let runtime = || tokio::runtime::Runtime::new().unwrap();
        let (here, there) = (runtime(), runtime());
        let (to_answerer, from_offerer) = mpsc::unbounded_channel();
        let (to_offerer, from_answerer) = mpsc::unbounded_channel();
        let gone = there.spawn(async move {
            let send = move |signal| drop(to_answerer.send(signal));
            let none = IceServers::none();
            open(Side::Offer, &none, &LOOPBACK, send, signals(from_answerer)).await
        });
        here.block_on(async {
            let send = move |signal| drop(to_offerer.send(signal));
            let none = IceServers::none();
            let answering = open(Side::Answer, &none, &LOOPBACK, send, signals(from_offerer));
            let mut left = answering.await.expect("answer");
            let gone = gone.await.unwrap().expect("offer");
            there.shutdown_background();
            let mut said = Vec::new();
            tokio::time::timeout(Duration::from_secs(60), left.read_to_end(&mut said))
                .await
                .expect("EOF in time")
                .unwrap();
            assert!(said.is_empty());
            drop(gone);
        });
    }

    /// A side that is there but reads nothing is closed soon after the other has gone.
    #[tokio::test(flavor = "multi_thread", worker_threads = 4)]
    async fn a_side_that_reads_nothing_is_closed_once_the_other_has_gone() {
        let (a, mut b) = pair().await;
        let (_a_read, mut a_write) = tokio::io::split(a);
        // Until nothing more goes: all there is between the two is full.
        let more = vec![1u8; CHUNK];
        while let Ok(sent) = tokio::time::timeout(CLOSING, b.write_all(&more)).await {
            sent.unwrap();
        }
        drop(b);
        let closed = async {
            while a_write.write_all(b"x").await.is_ok() {
                tokio::time::sleep(Duration::from_millis(50)).await;
            }
        };
        let closed = tokio::time::timeout(CLOSING * 3, closed).await;
        assert!(closed.is_ok(), "it is still open");
    }

    /// Two sides that go at once wait for each other no longer than for one that stays.
    #[tokio::test(flavor = "multi_thread", worker_threads = 4)]
    async fn sides_that_go_at_once_are_closed_at_once() {
        for _ in 0..5 {
            let (a, b) = pair().await;
            // What carries for a side holds this until it is done.
            let (one, other) = (a._held, b._held);
            drop((a.inner, b.inner));
            let closed = async { tokio::join!(one.closed(), other.closed()) };
            let closed = tokio::time::timeout(CLOSING / 2, closed).await;
            assert!(closed.is_ok(), "each still waits for the other");
        }
    }

    #[tokio::test]
    async fn gives_up_without_an_answer() {
        tokio::time::pause();
        let none = IceServers::none();
        let started = open(
            Side::Offer,
            &none,
            &LOOPBACK,
            |_| {},
            Box::pin(stream::pending()),
        );
        let error = started.await.err().expect("no answer, no carrier");
        assert!(
            error.to_string().contains("did not open within 30 seconds"),
            "{error}"
        );
    }

    #[test]
    fn signal_and_servers_wire_forms() {
        let signal: Signal = serde_json::from_str(r#"{"v":1,"type":"offer","sdp":"x"}"#).unwrap();
        assert_eq!(signal, Signal::offer("x".into()));
        assert_eq!(
            serde_json::to_string(&Signal::answer("y".into())).unwrap(),
            r#"{"v":1,"type":"answer","sdp":"y"}"#
        );
        assert!(
            serde_json::from_str::<Signal>(r#"{"v":1,"type":"offer","sdp":"x","z":0}"#).is_err()
        );

        let one: IceServer =
            serde_json::from_str(r#"{"urls":"turn:t:3478","username":"u","credential":"c"}"#)
                .unwrap();
        assert_eq!(one.urls, ["turn:t:3478"]);
        assert!(serde_json::from_str::<IceServer>(r#"{"urls":[]}"#).is_err());
        let servers = IceServers::with_setting([one]);
        assert_eq!(servers.0.len(), STUN.len() + 1);
        assert_eq!(servers.rtc()[STUN.len()].username, "u");
    }
}

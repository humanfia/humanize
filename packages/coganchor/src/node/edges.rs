//! The edges of a node: what each is keyed by, how far it has come, and what carries it.
//!
//! An **edge** joins two nodes under an edge secret the controller makes for it alone, and
//! has a client side and a server side. It is carried by a Unix-domain connection, a TCP
//! connection, a p2p data channel, or a hop through a relay; whatever carries it, TLS-PSK under
//! its secret runs on top, the client side as TLS client whichever side opened the carrier.
//! The controller tries the carriers in one order (`unix`, `tcp`, `tcp-back`, `p2p`, `relay`)
//! and never moves back; a node holds it to that order too.
//!
//! A **hop** joins a node to a relay: once up, it is held rather than served, for the relay to
//! splice ([`crate::node::relay::splice`]) and for an end of the relayed edge to carry that edge
//! inside it (`link.dial {via}`).
//!
//! TLS-PSK and the p2p carrier are reached through [`Psk`] and [`P2p`], so that the library
//! implementations (`net::psk`, `net::p2p`) plug in where the node is started.

use std::collections::HashMap;
use std::future::Future;
use std::io;
use std::path::PathBuf;
use std::pin::Pin;
use std::sync::{Arc, Mutex, MutexGuard, OnceLock};
use std::task::{Context, Poll};

use serde_json::Value;
use tokio::io::{AsyncRead, AsyncWrite, ReadBuf};
use tokio::sync::{mpsc, oneshot};
use tokio::task::AbortHandle;

use crate::anchor::ExportTable;

/// A boxed future, as the pluggable parts return them.
pub type BoxFuture<T> = Pin<Box<dyn Future<Output = T> + Send + 'static>>;

/// A byte stream both ways: what an edge is carried on.
pub trait Io: AsyncRead + AsyncWrite + Unpin + Send + 'static {}
impl<T: AsyncRead + AsyncWrite + Unpin + Send + 'static> Io for T {}

/// A carrier, boxed.
pub type Carrier = Box<dyn Io>;

/// Finds the secret (its text) whose identity is the one offered.
pub type Lookup = Arc<dyn Fn(&str) -> Option<String> + Send + Sync>;

/// TLS-PSK on a carrier.
pub trait Psk: Send + Sync {
    /// The identity of the secret of this text, or why it is no secret.
    fn identity(&self, secret: &str) -> io::Result<String>;
    /// Opens TLS-PSK as its client under `secret`.
    fn offer(&self, carrier: Carrier, secret: String) -> BoxFuture<io::Result<Carrier>>;
    /// Answers TLS-PSK as its server under the secret `lookup` gives for the identity offered,
    /// returning that identity with the secured carrier.
    fn answer(&self, carrier: Carrier, lookup: Lookup) -> BoxFuture<io::Result<(String, Carrier)>>;
}

/// The signals of one p2p attempt: `send` goes to the controller as `link.signal`, `recv`
/// holds what the controller relays from the other node.
pub struct Signals {
    pub send: mpsc::UnboundedSender<Value>,
    pub recv: mpsc::UnboundedReceiver<Value>,
}

/// The p2p carrier: one WebRTC data channel, the dialing node its offerer.
pub trait P2p: Send + Sync {
    /// Offers: sends the offer through `signals`, then waits for the answer there. `ice` are
    /// the STUN and TURN servers beside the built-in ones.
    fn offer(&self, signals: Signals, ice: Vec<String>) -> BoxFuture<io::Result<Carrier>>;
    /// Answers `offer`, sending the answer through `signals`.
    fn answer(
        &self,
        offer: Value,
        signals: Signals,
        ice: Vec<String>,
    ) -> BoxFuture<io::Result<Carrier>>;
}

/// The [`Psk`] of a build without TLS-PSK (`net::psk`), which keys nothing.
pub fn unbuilt_psk() -> Arc<dyn Psk> {
    struct Unbuilt;
    fn unbuilt() -> io::Error {
        io::Error::new(io::ErrorKind::Unsupported, "this build has no TLS-PSK")
    }
    impl Psk for Unbuilt {
        fn identity(&self, _: &str) -> io::Result<String> {
            Err(unbuilt())
        }
        fn offer(&self, _: Carrier, _: String) -> BoxFuture<io::Result<Carrier>> {
            Box::pin(async { Err(unbuilt()) })
        }
        fn answer(&self, _: Carrier, _: Lookup) -> BoxFuture<io::Result<(String, Carrier)>> {
            Box::pin(async { Err(unbuilt()) })
        }
    }
    Arc::new(Unbuilt)
}

/// The side of an edge a node is.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Side {
    Client,
    Server,
}

impl Side {
    pub fn named(name: &str) -> Option<Side> {
        match name {
            "client" => Some(Side::Client),
            "server" => Some(Side::Server),
            _ => None,
        }
    }
}

/// What carries an edge, in the order the controller tries them.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub enum Way {
    Unix,
    Tcp,
    P2p,
    Via,
}

impl Way {
    /// As `node.status` names it, `carrier`.
    pub fn name(self) -> &'static str {
        match self {
            Way::Unix => "unix",
            Way::Tcp => "tcp",
            Way::P2p => "p2p",
            Way::Via => "via",
        }
    }
}

/// How far an edge has come.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum State {
    /// Keyed, and nothing being tried.
    Planned,
    /// Listening or dialing.
    Trying,
    /// Carried, TLS-PSK up (and, for a direct edge, its HTTP/2 connection).
    Up(Way),
}

/// An established direct edge as it is handed on.
pub struct Delivered {
    pub edge: String,
    pub side: Side,
    pub way: Way,
    pub carrier: Carrier,
    /// The scopes of the channel it came on: an anchor serves each request on the edge from
    /// the exports of the scope its authority names.
    pub scopes: Scopes,
    /// Sent once the edge's HTTP/2 connection is established, which makes the edge up;
    /// dropped unsent, the edge fails.
    pub ready: oneshot::Sender<()>,
}

/// The edges one control channel is the client side of and has opened HTTP/2 on, by name.
#[derive(Default)]
pub struct Opened(Mutex<HashMap<String, crate::client::edge::Edge>>);

impl Opened {
    /// Opens HTTP/2 on `edge`, whose client side this is, and keeps it until it ends, `ready`
    /// sent once it is up.
    pub async fn keep(&self, edge: Delivered) {
        use crate::client::edge::Edge;
        match Edge::watched(edge.carrier).await {
            Ok((opened, driving)) => {
                self.held().insert(edge.edge.clone(), opened);
                let _ = edge.ready.send(());
                let _ = driving.await;
                // An edge brought up again meanwhile has replaced this one: it stays.
                let mut held = self.held();
                if held.get(&edge.edge).is_some_and(Edge::is_closed) {
                    held.remove(&edge.edge);
                }
            }
            Err(error) => tracing::warn!("edge {}: HTTP/2 did not start: {error}", edge.edge),
        }
    }

    /// The edge `name`, where it is up.
    pub fn get(&self, name: &str) -> Option<crate::client::edge::Edge> {
        self.held().get(name).cloned()
    }

    /// Lets every edge go.
    pub fn clear(&self) {
        self.held().clear();
    }

    fn held(&self) -> std::sync::MutexGuard<'_, HashMap<String, crate::client::edge::Edge>> {
        self.0.lock().unwrap_or_else(|e| e.into_inner())
    }
}

/// The scopes of one control channel, by name: each the exports (none, for a scope of no
/// exports) that serve what names it -- an anchor's calls on the channel that give it as
/// `scope`, and the requests on the channel's edges that give it as their authority -- until
/// it is closed, which ends every request still being served in it. An anchor started with
/// `--export` serves those in every scope.
#[derive(Clone, Default)]
pub struct Scopes {
    given: Option<Arc<ExportTable>>,
    open: Arc<Mutex<HashMap<String, Scope>>>,
}

/// One open scope: its exports, and what its requests watch to end with it.
struct Scope {
    exports: Option<Arc<ExportTable>>,
    /// Dropped as the scope closes, which every receiver of it sees.
    open: tokio::sync::watch::Sender<()>,
}

impl Scopes {
    /// The scopes of a channel of a node started with the exports `given`, if any.
    pub fn new(given: Option<Arc<ExportTable>>) -> Scopes {
        Scopes {
            given,
            open: Arc::default(),
        }
    }

    /// The exports the node was started with.
    pub fn given(&self) -> Option<&Arc<ExportTable>> {
        self.given.as_ref()
    }

    fn held(&self) -> MutexGuard<'_, HashMap<String, Scope>> {
        self.open
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
    }

    /// The exports of the open scope `scope`: `None` where it is not open, `Some(None)` where
    /// it has none.
    pub fn get(&self, scope: &str) -> Option<Option<Arc<ExportTable>>> {
        self.held().get(scope).map(|open| open.exports.clone())
    }

    /// What ends once `scope` closes: `None` where it is not open.
    pub fn closing(&self, scope: &str) -> Option<BoxFuture<()>> {
        let mut open = self.held().get(scope)?.open.subscribe();
        Some(Box::pin(async move {
            // Nothing is ever sent: the sender going is the scope's close.
            while open.changed().await.is_ok() {}
        }))
    }

    /// Opens `scope` with `exports`, or the node's own where it was started with some;
    /// `false` where it is open already.
    pub fn open(&self, scope: &str, exports: Option<Arc<ExportTable>>) -> bool {
        let exports = self.given.clone().or(exports);
        let mut open = self.held();
        if open.contains_key(scope) {
            return false;
        }
        let (alive, _) = tokio::sync::watch::channel(());
        open.insert(
            scope.to_owned(),
            Scope {
                exports,
                open: alive,
            },
        );
        true
    }

    /// Closes `scope`; whether it was open.
    pub fn close(&self, scope: &str) -> bool {
        self.held().remove(scope).is_some()
    }
}

/// What a node does with each direct edge: an anchor serves it with the HTTP/2 router, a cog
/// opens its client on it. The future lives as long as the edge's connection.
pub type Deliver = Arc<dyn Fn(Delivered) -> BoxFuture<()> + Send + Sync>;

/// The parts a node is wired with.
#[derive(Clone)]
pub struct Wiring {
    pub psk: Arc<dyn Psk>,
    pub p2p: Option<Arc<dyn P2p>>,
    pub deliver: Deliver,
}

/// One edge.
pub struct Edge {
    pub secret: String,
    pub identity: String,
    pub side: Side,
    /// Held for a relay rather than served.
    pub hop: bool,
    pub state: State,
    /// The furthest carrier tried so far: none before it is tried again.
    pub tried: Option<Way>,
    /// Whether an offer for this edge is to be answered (`link.listen {p2p: true}`).
    pub answering: bool,
    /// Where `link.signal`s the controller relays for this edge go, while p2p is tried.
    pub signals: Option<mpsc::UnboundedSender<Value>>,
    /// The listeners opened for it.
    pub listeners: Vec<AbortHandle>,
    /// The Unix-domain socket listened on for it.
    pub socket: Option<PathBuf>,
    /// An up hop's carrier, until a splice or a relayed edge takes it.
    pub held: Option<Carrier>,
    /// What serves or splices the edge once it is up, aborted when it closes.
    pub task: Option<AbortHandle>,
    /// Whether `node.status up` was said of it since it last came up: only then is its
    /// closing said.
    pub said_up: bool,
}

impl Edge {
    pub fn new(secret: String, identity: String) -> Edge {
        Edge {
            secret,
            identity,
            side: Side::Client,
            hop: false,
            state: State::Planned,
            tried: None,
            answering: false,
            signals: None,
            listeners: Vec::new(),
            socket: None,
            held: None,
            task: None,
            said_up: false,
        }
    }

    /// Starts trying `way`: refused once up, and for a carrier before one already tried.
    pub fn begin(&mut self, way: Way) -> Result<(), String> {
        if let State::Up(_) = self.state {
            return Err("The edge is already up.".into());
        }
        if self.tried.is_some_and(|tried| way < tried) {
            return Err(format!("The edge has gone past {} already.", way.name()));
        }
        // Whatever an earlier attempt left listening is given up.
        self.stop();
        self.state = State::Trying;
        self.tried = Some(way);
        Ok(())
    }

    /// The attempt at `way` failed: back to planned, unless something else moved it on.
    pub fn fail(&mut self, way: Way) {
        if self.state == State::Trying && self.tried == Some(way) {
            self.stop();
            self.state = State::Planned;
        }
    }

    /// The edge is carried by `way`; false where it is no longer being tried, in which case
    /// the carrier is to be dropped.
    pub fn establish(&mut self, way: Way) -> bool {
        if self.state != State::Trying || self.tried.is_some_and(|tried| way < tried) {
            return false;
        }
        self.stop();
        self.state = State::Up(way);
        true
    }

    /// Stops trying: closes every listener and forgets the signals.
    fn stop(&mut self) {
        for listener in self.listeners.drain(..) {
            listener.abort();
        }
        if let Some(socket) = self.socket.take() {
            release_socket(&socket);
        }
        self.answering = false;
        self.signals = None;
    }

    /// Closes the edge, dropping what carries it; it may be tried again by a later carrier.
    /// True where it was said to be up.
    pub fn close(&mut self) -> bool {
        self.unready();
        self.stop();
        self.state = State::Planned;
        std::mem::take(&mut self.said_up)
    }

    /// Drops what carries the edge and tries again: its HTTP/2 connection did not start.
    pub fn unready(&mut self) {
        self.held = None;
        if let Some(task) = self.task.take() {
            task.abort();
        }
        if let State::Up(_) = self.state {
            self.state = State::Trying;
        }
    }
}

/// The edge sockets this process listens on: one node's socket is never another's.
fn sockets() -> MutexGuard<'static, std::collections::HashSet<PathBuf>> {
    static SOCKETS: OnceLock<Mutex<std::collections::HashSet<PathBuf>>> = OnceLock::new();
    SOCKETS
        .get_or_init(Default::default)
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

/// Claims `path` for an edge socket of this process; false where another edge has it.
pub fn claim_socket(path: &std::path::Path) -> bool {
    sockets().insert(path.to_owned())
}

/// Removes an edge socket and gives up its claim.
pub fn release_socket(path: &std::path::Path) {
    let mut sockets = sockets();
    if sockets.remove(path) {
        let _ = std::fs::remove_file(path);
    }
}

/// Removes every edge socket of this process, as it exits.
pub fn release_all_sockets() {
    for path in sockets().drain() {
        let _ = std::fs::remove_file(path);
    }
}

/// The edges of one node, by name.
#[derive(Default)]
pub struct Edges(Mutex<HashMap<String, Edge>>);

impl Edges {
    pub fn lock(&self) -> MutexGuard<'_, HashMap<String, Edge>> {
        self.0
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
    }

    /// Closes every edge.
    pub fn close_all(&self) {
        for edge in self.lock().values_mut() {
            edge.close();
        }
    }
}

/// Whether `name` is an edge name: `[a-z0-9][a-z0-9-]{0,63}`.
pub fn is_edge_name(name: &str) -> bool {
    let fits = |b: u8| b.is_ascii_lowercase() || b.is_ascii_digit();
    let bytes = name.as_bytes();
    !bytes.is_empty()
        && bytes.len() <= 64
        && fits(bytes[0])
        && bytes[1..].iter().all(|&b| fits(b) || b == b'-')
}

/// A carrier handed on beyond the node, tied to a future: the future ends once the carrier is
/// dropped, and dropping the future (as closing the edge aborts it) closes the carrier.
pub fn watched(carrier: Carrier) -> (Carrier, BoxFuture<()>) {
    let (kill, killed) = oneshot::channel::<()>();
    let (gone, dropped) = oneshot::channel::<()>();
    let carrier = Watched {
        inner: Some(carrier),
        killed,
        _gone: gone,
    };
    let watching = async move {
        let _kill = kill;
        let _ = dropped.await;
    };
    (Box::new(carrier), Box::pin(watching))
}

struct Watched {
    inner: Option<Carrier>,
    killed: oneshot::Receiver<()>,
    _gone: oneshot::Sender<()>,
}

impl Watched {
    /// The carrier, unless the edge was closed, in which case it is dropped now.
    fn live(&mut self, cx: &mut Context<'_>) -> Option<&mut Carrier> {
        if self.inner.is_some() && Pin::new(&mut self.killed).poll(cx).is_ready() {
            self.inner = None;
        }
        self.inner.as_mut()
    }
}

fn closed() -> io::Error {
    io::Error::new(io::ErrorKind::BrokenPipe, "the edge was closed")
}

impl AsyncRead for Watched {
    fn poll_read(
        mut self: Pin<&mut Self>,
        cx: &mut Context<'_>,
        buf: &mut ReadBuf<'_>,
    ) -> Poll<io::Result<()>> {
        match self.live(cx) {
            Some(inner) => Pin::new(inner).poll_read(cx, buf),
            None => Poll::Ready(Ok(())),
        }
    }
}

impl AsyncWrite for Watched {
    fn poll_write(
        mut self: Pin<&mut Self>,
        cx: &mut Context<'_>,
        buf: &[u8],
    ) -> Poll<io::Result<usize>> {
        match self.live(cx) {
            Some(inner) => Pin::new(inner).poll_write(cx, buf),
            None => Poll::Ready(Err(closed())),
        }
    }

    fn poll_flush(mut self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<io::Result<()>> {
        match self.live(cx) {
            Some(inner) => Pin::new(inner).poll_flush(cx),
            None => Poll::Ready(Err(closed())),
        }
    }

    fn poll_shutdown(mut self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<io::Result<()>> {
        match self.live(cx) {
            Some(inner) => Pin::new(inner).poll_shutdown(cx),
            None => Poll::Ready(Ok(())),
        }
    }
}

/// Hands an edge a cog established to its client ([`established`]), returning a future that
/// lasts as long as the client keeps the edge's carrier. The client sends `ready` once its
/// HTTP/2 connection is up.
pub fn hand_over_watched(mut delivered: Delivered) -> BoxFuture<()> {
    let (carrier, watching) = watched(delivered.carrier);
    delivered.carrier = carrier;
    let edge = delivered.edge.clone();
    let id = hand_over(delivered);
    Box::pin(async move {
        // Closed before its client took it, the edge is not left waiting.
        let _untaken = Untaken { edge, id };
        watching.await;
    })
}

struct Untaken {
    edge: String,
    id: u64,
}

impl Drop for Untaken {
    fn drop(&mut self) {
        let mut waiting = waiting();
        if matches!(waiting.get(&self.edge), Some(Waiting::Carrier(id, _)) if *id == self.id) {
            waiting.remove(&self.edge);
        }
    }
}

/// Edges a cog established, waiting for its client to take them, by name.
enum Waiting {
    Carrier(u64, Delivered),
    Taker(oneshot::Sender<Delivered>),
}

fn waiting() -> MutexGuard<'static, HashMap<String, Waiting>> {
    static WAITING: OnceLock<Mutex<HashMap<String, Waiting>>> = OnceLock::new();
    WAITING
        .get_or_init(Default::default)
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

/// Hands an edge a cog established to whoever takes it by name ([`established`]),
/// returning the id it waits under.
pub fn hand_over(delivered: Delivered) -> u64 {
    static IDS: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
    let id = IDS.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
    let mut waiting = waiting();
    match waiting.remove(&delivered.edge) {
        Some(Waiting::Taker(taker)) => {
            if let Err(delivered) = taker.send(delivered) {
                waiting.insert(delivered.edge.clone(), Waiting::Carrier(id, delivered));
            }
        }
        // A carrier not yet taken is replaced by the newer one.
        _ => {
            waiting.insert(delivered.edge.clone(), Waiting::Carrier(id, delivered));
        }
    }
    id
}

/// The edge named `edge` once this cog has established it: what `client::Edge` is built on.
pub async fn established(edge: &str) -> Option<Delivered> {
    let taken = {
        let mut waiting = waiting();
        match waiting.remove(edge) {
            Some(Waiting::Carrier(_, delivered)) => return Some(delivered),
            _ => {
                let (taker, taken) = oneshot::channel();
                waiting.insert(edge.to_owned(), Waiting::Taker(taker));
                taken
            }
        }
    };
    taken.await.ok()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn edge() -> Edge {
        Edge::new("s".into(), "i".into())
    }

    #[test]
    fn the_order_never_goes_back() {
        let mut one = edge();
        one.begin(Way::Unix).unwrap();
        one.fail(Way::Unix);
        assert_eq!(one.state, State::Planned);
        one.begin(Way::Tcp).unwrap();
        one.fail(Way::Tcp);
        // tcp-back is tcp again.
        one.begin(Way::Tcp).unwrap();
        one.begin(Way::P2p).unwrap();
        assert!(one.begin(Way::Tcp).is_err());
        assert!(one.establish(Way::P2p));
        assert!(one.begin(Way::Via).is_err());
        one.said_up = true;
        assert!(one.close());
        assert_eq!(one.state, State::Planned);
        // Closed after p2p, the edge goes on to a relay, never back.
        assert!(one.begin(Way::P2p).is_ok());
        one.begin(Way::Via).unwrap();
        assert!(one.begin(Way::P2p).is_err());
    }

    #[test]
    fn a_failure_of_a_given_up_carrier_changes_nothing() {
        let mut one = edge();
        one.begin(Way::Tcp).unwrap();
        one.begin(Way::P2p).unwrap();
        one.fail(Way::Tcp);
        assert_eq!(one.state, State::Trying);
        assert!(!one.close());
    }

    #[test]
    fn edge_names() {
        assert!(is_edge_name("e0"));
        assert!(is_edge_name("target-1"));
        assert!(!is_edge_name(""));
        assert!(!is_edge_name("-e"));
        assert!(!is_edge_name("E"));
        assert!(!is_edge_name(&"e".repeat(65)));
    }

    #[tokio::test]
    async fn a_cog_edge_waits_for_its_taker() {
        let delivered = |name: &str| Delivered {
            edge: name.into(),
            side: Side::Client,
            way: Way::Tcp,
            carrier: Box::new(tokio::io::duplex(1).0),
            scopes: Scopes::default(),
            ready: oneshot::channel().0,
        };
        hand_over(delivered("early"));
        assert_eq!(established("early").await.unwrap().edge, "early");
        let late = tokio::spawn(async { established("late").await.map(|d| d.edge) });
        while !matches!(waiting().get("late"), Some(Waiting::Taker(_))) {
            tokio::task::yield_now().await;
        }
        hand_over(delivered("late"));
        assert_eq!(late.await.unwrap().as_deref(), Some("late"));
    }
}

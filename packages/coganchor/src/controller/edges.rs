//! Bringing up the edge between two nodes: the states `unix`, `tcp`,
//! `tcp-back`, `p2p` and `relay`, entered in that order and never gone back to, each under a
//! fresh edge secret both nodes are given first and made to forget once the state is left.
//!
//! One edge joins a cog's channel to an anchor's (or to another cog's, for `state.pull`) for
//! every turn between them ([`Shared`]): brought up by the first turn that needs it, kept up
//! while any turn holds it ([`Lent`]), and closed once none has for the controller's idle time.
//! Each turn rides it in a scope of its own; one that cannot be brought up again fails every
//! turn on it.

use std::collections::HashMap;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use serde_json::{Map, Value, json};
use tokio::sync::watch;

use super::link::{Heard, Node, Reach};
use super::nodes::Held;
use super::server::{Fault, locked};
use crate::net::Secret;
use crate::transport::Target;

/// The carrier an edge came up on, as `node.status` names it.
pub type Carrier = &'static str;

/// The states a direct edge passes through, in order.
pub const STATES: [&str; 5] = ["unix", "tcp", "tcp-back", "p2p", "relay"];

/// The index of `relay` in [`STATES`].
const RELAY: usize = 4;

/// How long an edge stays up before a close of it is taken for a new trouble: brought up again
/// from the first state, not the one after the state it was up in.
const HEALTHY: Duration = Duration::from_secs(60);

/// An established edge with the status subscriptions for its carrier and any relay it uses.
pub struct Joined {
    pub carrier: Carrier,
    pub relay: Option<Arc<Node>>,
    pub state: usize,
    status: Status,
}

/// Both status subscriptions of one carrier attempt, from before it can come up.
struct Status {
    key: String,
    sides: [(Arc<Node>, Heard); 2],
}

impl Status {
    fn listen(client: &Arc<Node>, server: &Arc<Node>, edge: &str) -> Self {
        let key = format!("status:{edge}");
        let sides = [client, server].map(|node| (Arc::clone(node), node.listen(&key)));
        Self { key, sides }
    }

    /// The first close of this carrier, or None if a control channel ended.
    async fn closed(mut self, carrier: Carrier) -> Option<String> {
        async fn reason(heard: &mut Heard, carrier: Carrier) -> Option<String> {
            let mut up = false;
            while let Some((method, said)) = heard.recv().await {
                if method == "closed" {
                    break;
                }
                match said["state"].as_str() {
                    Some("up") => up = said["carrier"] == carrier,
                    // The other side's close from a previous attempt may still be in transit.
                    Some("closed") if up => {
                        return Some(said["why"].as_str().unwrap_or("it closed").to_owned());
                    }
                    _ => {}
                }
            }
            None
        }

        let [(_, client), (_, server)] = &mut self.sides;
        tokio::select! {
            why = reason(client, carrier) => why,
            why = reason(server, carrier) => why,
        }
    }
}

impl Drop for Status {
    fn drop(&mut self) {
        for (node, heard) in &mut self.sides {
            node.unlisten(&self.key, heard);
        }
    }
}

/// Gives both nodes a fresh secret for `edge`.
async fn keyed(nodes: [&Node; 2], edge: &str) -> Result<(), Fault> {
    let secret = Secret::generate().text();
    for node in nodes {
        let mut said = Map::new();
        said.insert("edge_secrets".into(), json!({edge: secret}));
        node.configure(said).await?;
    }
    Ok(())
}

/// Has both nodes close `edge` and forget its secret: the state it was tried in is left.
async fn forgotten(nodes: [&Node; 2], edge: &str) {
    for node in nodes {
        let _ = node.call("link.close", json!({"edge": edge})).await;
        let mut said = Map::new();
        said.insert("edge_secrets".into(), json!({edge: null}));
        let _ = node.configure(said).await;
    }
}

fn with(mut params: Value, hop: bool) -> Value {
    if hop {
        params["hop"] = Value::Bool(true);
    }
    params
}

/// One state of a direct edge: `listener` listens as `listening_side`, `dialler` dials as the
/// other side, with what the listener answered.
async fn attempt(
    listener: &Node,
    dialler: &Node,
    edge: &str,
    listening_side: &str,
    how: &str,
    hop: bool,
) -> Result<(), Fault> {
    let dialling_side = if listening_side == "server" {
        "client"
    } else {
        "server"
    };
    let listen = match how {
        "unix" => json!({"edge": edge, "side": listening_side, "unix": true, "tcp": false}),
        "p2p" => json!({"edge": edge, "side": listening_side, "p2p": true, "tcp": false}),
        _ => json!({"edge": edge, "side": listening_side, "tcp": true}),
    };
    let said = listener.call("link.listen", with(listen, hop)).await?;
    let dial = match how {
        "unix" => json!({"edge": edge, "side": dialling_side, "unix": said["unix"]}),
        "p2p" => json!({"edge": edge, "side": dialling_side, "p2p": true}),
        _ => json!({"edge": edge, "side": dialling_side, "tcp": said["tcp"]}),
    };
    dialler.call("link.dial", with(dial, hop)).await.map(drop)
}

/// Carries the p2p signals of `edge` between the two nodes while `work` runs.
async fn signalled(
    a: &Arc<Node>,
    b: &Arc<Node>,
    edge: &str,
    work: impl Future<Output = Result<(), Fault>>,
) -> Result<(), Fault> {
    let key = format!("signal:{edge}");
    let bridge = |from: &Arc<Node>, to: &Arc<Node>| {
        let mut heard = from.listen(&key);
        let to = Arc::clone(to);
        tokio::spawn(async move {
            while let Some((method, params)) = heard.recv().await {
                if method == "link.signal" {
                    to.notify("link.signal", params);
                }
            }
        })
    };
    let (ab, ba) = (bridge(a, b), bridge(b, a));
    let done = work.await;
    a.forget(&key);
    b.forget(&key);
    ab.abort();
    ba.abort();
    done
}

/// Brings `edge` up directly between `client` and `server`, as a hop where `hop`, entering the
/// states of [`STATES`] from the index `from` on: `unix` where both run on this machine, then
/// `tcp`, `tcp-back` and `p2p`. Answers the carrier and the index of the state it came up in.
pub async fn direct(
    client: &Arc<Node>,
    server: &Arc<Node>,
    edge: &str,
    hop: bool,
    from: usize,
) -> Result<(Carrier, usize), Vec<String>> {
    let (carrier, state, ()) = try_direct(client, server, edge, hop, from, || ()).await?;
    Ok((carrier, state))
}

/// Arm observation before each attempt and return only the successful attempt's observer.
async fn try_direct<T>(
    client: &Arc<Node>,
    server: &Arc<Node>,
    edge: &str,
    hop: bool,
    from: usize,
    observe: impl Fn() -> T,
) -> Result<(Carrier, usize, T), Vec<String>> {
    let mut failures = Vec::new();
    let both_here = client.local && server.local;
    for (index, state) in STATES.iter().enumerate().take(RELAY).skip(from) {
        if *state == "unix" && !both_here {
            continue;
        }
        let how = match *state {
            "tcp-back" => "tcp",
            other => other,
        };
        if let Err(fault) = keyed([client, server], edge).await {
            failures.push(format!("{state}: {}", fault.message));
            break;
        }
        let observer = observe();
        let tried = match *state {
            "tcp-back" => attempt(client, server, edge, "client", how, hop).await,
            "p2p" => {
                signalled(
                    client,
                    server,
                    edge,
                    attempt(server, client, edge, "server", how, hop),
                )
                .await
            }
            _ => attempt(server, client, edge, "server", how, hop).await,
        };
        match tried {
            Ok(()) => {
                let carrier = match how {
                    "unix" => "unix",
                    "p2p" => "p2p",
                    _ => "tcp",
                };
                return Ok((carrier, index, observer));
            }
            Err(fault) => {
                tracing::info!("edge {edge} not up by {state}: {}", fault.message);
                failures.push(format!("{state}: {}", fault.message));
                forgotten([client, server], edge).await;
            }
        }
    }
    Err(failures)
}

/// Brings `edge` up between `client` and `server`, entering the states from the index
/// `from` on, through a relay of this machine where no direct carrier serves; fails with 503
/// naming `target` where none does.
pub async fn join(
    client: &Arc<Node>,
    server: &Arc<Node>,
    edge: &str,
    target: &str,
    ice_servers: &[serde_json::Value],
    from: usize,
) -> Result<Joined, Fault> {
    let unreachable =
        |why: String| Fault::unreachable(format!("{target} cannot be reached from here: {why}"));
    if from > RELAY {
        return Err(unreachable("every way to it has failed".into()));
    }
    let observe = || Status::listen(client, server, edge);
    let failures = match try_direct(client, server, edge, false, from, observe).await {
        Ok((carrier, state, status)) => {
            return Ok(Joined {
                carrier,
                relay: None,
                state,
                status,
            });
        }
        Err(failures) => failures,
    };
    let relayed = async {
        let argv = super::nodes::line(
            &Target::parse("local").expect("local"),
            ["node", "--cap", "relay", "--control", "stdio"]
                .map(Into::into)
                .to_vec(),
        )
        .await?;
        let relay = Node::open(
            "local".into(),
            true,
            Reach::Started {
                argv,
                cwd: None,
                env: None,
            },
        )
        .await?;
        let mut said = Map::new();
        said.insert("ice_servers".into(), json!(ice_servers));
        relay.configure(said).await?;
        let (a, b) = (format!("{edge}-a"), format!("{edge}-b"));
        direct(client, &relay, &a, true, 0)
            .await
            .map_err(|why| unreachable(why.join("; ")))?;
        direct(&relay, server, &b, true, 0)
            .await
            .map_err(|why| unreachable(why.join("; ")))?;
        relay
            .call("link.splice", json!({"edge_a": a, "edge_b": b}))
            .await?;
        keyed([client, server], edge).await?;
        let status = observe();
        let (dialled, answered) = tokio::join!(
            client.call(
                "link.dial",
                json!({"edge": edge, "side": "client", "via": a})
            ),
            server.call(
                "link.dial",
                json!({"edge": edge, "side": "server", "via": b})
            ),
        );
        dialled?;
        answered?;
        Ok::<_, Fault>(Joined {
            carrier: "via",
            relay: Some(relay),
            state: RELAY,
            status,
        })
    };
    match relayed.await {
        Ok(joined) => Ok(joined),
        Err(fault) => {
            let mut all = failures;
            all.push(format!("relay: {}", fault.message));
            Err(unreachable(all.join("; ")))
        }
    }
}

/// An edge kept up while its turn runs: the relay it is carried through, if any, and the task
/// that brings it up again once it closes.
pub struct Kept {
    relay: Arc<Mutex<Option<Arc<Node>>>>,
    state: Arc<AtomicUsize>,
    /// Set while the edge, closed, is being brought up again.
    rejoining: Arc<std::sync::atomic::AtomicBool>,
    keeping: tokio::task::AbortHandle,
}

impl Kept {
    /// The state the edge is up in, an index of [`STATES`]; past them once it has failed.
    pub fn state(&self) -> usize {
        self.state.load(Ordering::SeqCst)
    }

    /// Whether the edge, closed, is being brought up again.
    pub fn is_rejoining(&self) -> bool {
        self.rejoining.load(Ordering::SeqCst)
    }

    /// Stops keeping the edge, and ends the relay it was carried through.
    pub fn end(&self) {
        self.keeping.abort();
        if let Some(relay) = locked(&self.relay).take() {
            relay.end();
        }
    }
}

/// Keeps `edge`, up as `joined` says, up between `client` and `server`: once either says it
/// closed (`node.status`), the edge enters the state after the one it was up in, never going
/// back -- unless it had been up for [`HEALTHY`], when it is tried again from the first, under
/// fresh secrets as every state is. `failed` is called once no state is left that brings it up
/// again, or once a node of it ends.
pub fn keep(
    client: Arc<Node>,
    server: Arc<Node>,
    edge: String,
    target: String,
    ice_servers: Vec<Value>,
    mut joined: Joined,
    failed: impl FnOnce(Fault) + Send + 'static,
) -> Kept {
    let relay = Arc::new(Mutex::new(joined.relay.take()));
    let held = Arc::clone(&relay);
    let state_now = Arc::new(AtomicUsize::new(joined.state));
    let telling = Arc::clone(&state_now);
    let rejoining = Arc::new(std::sync::atomic::AtomicBool::new(false));
    let saying = Arc::clone(&rejoining);
    let keeping = tokio::spawn(async move {
        let mut since = tokio::time::Instant::now();
        loop {
            let Some(why) = joined.status.closed(joined.carrier).await else {
                failed(Fault::new(502, format!("edge {edge}: a node of it ended")));
                return;
            };
            saying.store(true, Ordering::SeqCst);
            tracing::info!("edge {edge} closed ({why}); bringing it up again");
            if let Some(gone) = locked(&held).take() {
                gone.end();
            }
            forgotten([&client, &server], &edge).await;
            let from = if since.elapsed() >= HEALTHY {
                0
            } else {
                joined.state + 1
            };
            match join(&client, &server, &edge, &target, &ice_servers, from).await {
                Ok(again) => {
                    joined = again;
                    tracing::info!("edge {edge} up again by {}", STATES[joined.state]);
                    since = tokio::time::Instant::now();
                    *locked(&held) = joined.relay.take();
                    telling.store(joined.state, Ordering::SeqCst);
                    saying.store(false, Ordering::SeqCst);
                }
                Err(fault) => {
                    telling.store(STATES.len(), Ordering::SeqCst);
                    failed(fault);
                    return;
                }
            }
        }
    })
    .abort_handle();
    Kept {
        relay,
        state: state_now,
        rejoining,
        keeping,
    }
}

/// The edges this controller keeps, one between each two channels any turn joins: by the
/// client's channel and the server's.
pub struct Shared {
    pairs: Mutex<HashMap<(usize, usize), Arc<Pair>>>,
    /// How long an edge nothing holds is kept before it is closed.
    keep: Duration,
}

/// One pair of channels' place.
#[derive(Default)]
struct Pair {
    /// Held while the edge is brought up.
    joining: tokio::sync::Mutex<()>,
    edge: Mutex<Option<Arc<Up>>>,
}

/// An edge, up and kept up, and how many hold it.
struct Up {
    name: String,
    /// Its two channels, held for as long as it is.
    client: Held,
    server: Held,
    kept: Kept,
    /// True once it cannot be brought up again.
    lost: watch::Sender<bool>,
    /// How many hold it, and how often it has been lent or let go.
    lent: Mutex<(usize, u64)>,
    /// How long it is kept once nothing holds it: `None` where a channel of it is of no pool.
    keep: Option<Duration>,
    pair: std::sync::Weak<Pair>,
}

impl Up {
    fn is_live(&self) -> bool {
        !*self.lost.borrow() && !self.client.is_ended() && !self.server.is_ended()
    }

    fn lend(self: &Arc<Self>) -> Lent {
        let mut lent = locked(&self.lent);
        lent.0 += 1;
        lent.1 += 1;
        Lent {
            up: Arc::clone(self),
        }
    }

    fn release(self: &Arc<Self>) {
        let since = {
            let mut lent = locked(&self.lent);
            lent.0 -= 1;
            lent.1 += 1;
            if lent.0 > 0 {
                return;
            }
            lent.1
        };
        let up = Arc::clone(self);
        let closing = async move {
            if let Some(keep) = up.keep {
                tokio::time::sleep(keep).await;
            }
            // Under the pair's lock, so that no turn is lent it as it closes.
            let pair = up.pair.upgrade();
            let _joining = match &pair {
                Some(pair) => Some(pair.joining.lock().await),
                None => None,
            };
            if *locked(&up.lent) != (0, since) {
                return;
            }
            up.close().await;
        };
        if let Ok(runtime) = tokio::runtime::Handle::try_current() {
            runtime.spawn(closing);
        }
    }

    /// Closes the edge on both nodes, ends its relay, and lets its channels go.
    async fn close(&self) {
        if let Some(pair) = self.pair.upgrade() {
            let mut edge = locked(&pair.edge);
            if edge.as_ref().is_some_and(|now| now.name == self.name) {
                *edge = None;
            }
        }
        self.kept.end();
        forgotten([self.client.node(), self.server.node()], &self.name).await;
    }
}

/// An edge lent to a turn, let go once dropped.
pub struct Lent {
    up: Arc<Up>,
}

impl Lent {
    /// Its name, which the turn is told as its `target_edge`.
    pub fn name(&self) -> &str {
        &self.up.name
    }

    /// Changes to true once the edge cannot be brought up again, or a node of it has ended.
    pub fn lost(&self) -> watch::Receiver<bool> {
        self.up.lost.subscribe()
    }

    /// The state it is up in, an index of [`STATES`]; past them once it has failed.
    pub fn state(&self) -> usize {
        self.up.kept.state()
    }
}

impl Drop for Lent {
    fn drop(&mut self) {
        self.up.release();
    }
}

impl Shared {
    /// Edges kept for `keep` once nothing holds them.
    pub fn new(keep: Duration) -> Shared {
        Shared {
            pairs: Mutex::default(),
            keep,
        }
    }

    /// The edge between `client` and `server`, brought up (named by `name`) where none is,
    /// or where the one there is lost; `target` is what a failure names.
    pub async fn lend(
        &self,
        client: &Held,
        server: &Held,
        name: impl FnOnce() -> String,
        target: &str,
        ice_servers: &[Value],
    ) -> Result<Lent, Fault> {
        let key = (
            Arc::as_ptr(client.node()) as usize,
            Arc::as_ptr(server.node()) as usize,
        );
        let pair = Arc::clone(locked(&self.pairs).entry(key).or_default());
        let _joining = pair.joining.lock().await;
        let was = locked(&pair.edge).clone();
        if let Some(up) = &was {
            // One closed a moment ago is lent once it is up again, not while it is not.
            while up.kept.is_rejoining() && up.is_live() {
                tokio::time::sleep(Duration::from_millis(50)).await;
            }
            if up.is_live() {
                return Ok(up.lend());
            }
        }
        if let Some(gone) = was {
            gone.close().await;
        }
        let name = name();
        let joined = join(client.node(), server.node(), &name, target, ice_servers, 0).await?;
        tracing::info!("edge {name} came up by {}", STATES[joined.state]);
        let (lost, _) = watch::channel(false);
        let telling = lost.clone();
        let kept = keep(
            Arc::clone(client.node()),
            Arc::clone(server.node()),
            name.clone(),
            target.to_owned(),
            ice_servers.to_vec(),
            joined,
            move |fault| {
                tracing::warn!("{}", fault.message);
                let _ = telling.send(true);
            },
        );
        let keep = (client.is_shared() && server.is_shared()).then_some(self.keep);
        let up = Arc::new(Up {
            name,
            client: client.again(),
            server: server.again(),
            kept,
            lost,
            lent: Mutex::new((0, 0)),
            keep,
            pair: Arc::downgrade(&pair),
        });
        *locked(&pair.edge) = Some(Arc::clone(&up));
        locked(&self.pairs)
            .retain(|_, pair| Arc::strong_count(pair) > 1 || locked(&pair.edge).is_some());
        Ok(up.lend())
    }

    /// How many edges are up between channels.
    pub fn up(&self) -> usize {
        locked(&self.pairs)
            .values()
            .filter(|pair| locked(&pair.edge).as_ref().is_some_and(|up| up.is_live()))
            .count()
    }
}

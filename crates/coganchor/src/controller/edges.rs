//! Bringing up the edge between two nodes (coganchor.md §5.7): the states `unix`, `tcp`,
//! `tcp-back`, `p2p` and `relay`, entered in that order and never gone back to, each under a
//! fresh edge secret both nodes are given first and made to forget once the state is left.

use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};

use serde_json::{Map, Value, json};

use super::link::{Node, Reach};
use super::server::{Fault, locked};
use crate::net::Secret;
use crate::transport::Target;

/// The carrier an edge came up on, as `node.status` names it.
pub type Carrier = &'static str;

/// The states of §5.7.1 a direct edge passes through, in order.
pub const STATES: [&str; 5] = ["unix", "tcp", "tcp-back", "p2p", "relay"];

/// The index of `relay` in [`STATES`].
const RELAY: usize = 4;

/// What an edge brought up through a relay keeps running: the relay itself; and the state it
/// came up in, the index of [`STATES`].
pub struct Joined {
    pub carrier: Carrier,
    pub relay: Option<Arc<Node>>,
    pub state: usize,
}

/// Gives both nodes a fresh secret for `edge`.
async fn keyed(nodes: [&Node; 2], edge: &str) -> Result<(), Fault> {
    let secret = Secret::generate().text();
    for node in nodes {
        let mut said = Map::new();
        said.insert("edge_secrets".into(), json!({edge: secret}));
        node.configure(None, said).await?;
    }
    Ok(())
}

/// Has both nodes close `edge` and forget its secret: the state it was tried in is left.
async fn forgotten(nodes: [&Node; 2], edge: &str) {
    for node in nodes {
        let _ = node.call("link.close", json!({"edge": edge})).await;
        let mut said = Map::new();
        said.insert("edge_secrets".into(), json!({edge: null}));
        let _ = node.configure(None, said).await;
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
                return Ok((carrier, index));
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

/// Brings `edge` up between `client` and `server` (§5.7.1), entering the states from the index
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
    let failures = match direct(client, server, edge, false, from).await {
        Ok((carrier, state)) => {
            return Ok(Joined {
                carrier,
                relay: None,
                state,
            });
        }
        Err(failures) => failures,
    };
    let relayed = async {
        let argv = super::nodes::line(
            &Target::parse("local").expect("local"),
            ["anchor", "--control", "stdio"].map(Into::into).to_vec(),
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
        relay.configure(Some("relay"), said).await?;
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
        Ok::<_, Fault>(relay)
    };
    match relayed.await {
        Ok(relay) => Ok(Joined {
            carrier: "via",
            relay: Some(relay),
            state: RELAY,
        }),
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
    keeping: tokio::task::AbortHandle,
}

impl Kept {
    /// The state the edge is up in, an index of [`STATES`]; past them once it has failed.
    pub fn state(&self) -> usize {
        self.state.load(Ordering::SeqCst)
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
/// back (§5.7.1). `failed` is called once no state is left that brings it up again.
pub fn keep(
    client: Arc<Node>,
    server: Arc<Node>,
    edge: String,
    target: String,
    ice_servers: Vec<Value>,
    joined: Joined,
    failed: impl FnOnce(Fault) + Send + 'static,
) -> Kept {
    let relay = Arc::new(Mutex::new(joined.relay));
    let held = Arc::clone(&relay);
    let state_now = Arc::new(AtomicUsize::new(joined.state));
    let telling = Arc::clone(&state_now);
    let key = format!("status:{edge}");
    let keeping = tokio::spawn(async move {
        let mut state = joined.state;
        loop {
            let (mut from_client, mut from_server) = (client.listen(&key), server.listen(&key));
            let why = loop {
                let heard = tokio::select! {
                    heard = from_client.recv() => heard,
                    heard = from_server.recv() => heard,
                };
                match heard {
                    // A node that ended ends the turn by itself.
                    None => return,
                    Some((method, _)) if method == "closed" => return,
                    Some((_, said)) if said["state"] == "closed" => {
                        break said["why"].as_str().unwrap_or("it closed").to_owned();
                    }
                    Some(_) => {}
                }
            };
            client.forget(&key);
            server.forget(&key);
            tracing::info!("edge {edge} closed ({why}); bringing it up again");
            if let Some(gone) = locked(&held).take() {
                gone.end();
            }
            forgotten([&client, &server], &edge).await;
            match join(&client, &server, &edge, &target, &ice_servers, state + 1).await {
                Ok(again) => {
                    tracing::info!("edge {edge} up again by {}", STATES[again.state]);
                    state = again.state;
                    *locked(&held) = again.relay;
                    telling.store(state, Ordering::SeqCst);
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
        keeping,
    }
}

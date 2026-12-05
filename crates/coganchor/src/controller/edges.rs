//! Bringing up the edge between two nodes (coganchor.md §5.7): the states `unix`, `tcp`,
//! `tcp-back`, `p2p` and `relay`, entered in that order and never gone back to, each under a
//! fresh edge secret both nodes are given first and made to forget once the state is left.

use std::sync::Arc;

use serde_json::{Map, Value, json};

use super::link::{Node, Reach};
use super::server::Fault;
use crate::net::Secret;
use crate::transport::Target;

/// The carrier an edge came up on, as `node.status` names it.
pub type Carrier = &'static str;

/// What an edge brought up through a relay keeps running: the relay itself.
pub struct Joined {
    pub carrier: Carrier,
    pub relay: Option<Arc<Node>>,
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

/// Brings `edge` up directly between `client` and `server`, as a hop where `hop`: `unix` where
/// both run on this machine, then `tcp`, `tcp-back` and `p2p`.
pub async fn direct(
    client: &Arc<Node>,
    server: &Arc<Node>,
    edge: &str,
    hop: bool,
) -> Result<Carrier, Vec<String>> {
    let mut failures = Vec::new();
    let states: &[(&str, &str)] = if client.local && server.local {
        &[
            ("unix", "unix"),
            ("tcp", "tcp"),
            ("tcp-back", "tcp"),
            ("p2p", "p2p"),
        ]
    } else {
        &[("tcp", "tcp"), ("tcp-back", "tcp"), ("p2p", "p2p")]
    };
    for (state, how) in states {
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
            Ok(()) => return Ok(if *state == "tcp-back" { "tcp" } else { how }),
            Err(fault) => {
                tracing::info!("edge {edge} not up by {state}: {}", fault.message);
                failures.push(format!("{state}: {}", fault.message));
                forgotten([client, server], edge).await;
            }
        }
    }
    Err(failures)
}

/// Brings `edge` up between `client` and `server` (§5.7.1), through a relay of this machine
/// where no direct carrier serves; fails with 503 naming `target` where none does.
pub async fn join(
    client: &Arc<Node>,
    server: &Arc<Node>,
    edge: &str,
    target: &str,
    ice_servers: &[serde_json::Value],
) -> Result<Joined, Fault> {
    let failures = match direct(client, server, edge, false).await {
        Ok(carrier) => {
            return Ok(Joined {
                carrier,
                relay: None,
            });
        }
        Err(failures) => failures,
    };
    let unreachable =
        |why: String| Fault::unreachable(format!("{target} cannot be reached from here: {why}"));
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
        direct(client, &relay, &a, true)
            .await
            .map_err(|why| unreachable(why.join("; ")))?;
        direct(&relay, server, &b, true)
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
        }),
        Err(fault) => {
            let mut all = failures;
            all.push(format!("relay: {}", fault.message));
            Err(unreachable(all.join("; ")))
        }
    }
}

//! Nodes joined by edges, driven by a controller written here: in-process nodes, each on a
//! control channel of its own, with stand-ins for TLS-PSK and the p2p carrier that keep their
//! shape (identity lookup, client and server sides, offer and answer signals) without their
//! cryptography; but for what holds an edge to its secret, which is by the real TLS-PSK.

use std::collections::HashMap;
use std::io;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use coganchor::node::control::{self, Context, Notify, Ops, Refusal, Start};
use coganchor::node::edges::{
    BoxFuture, Carrier, Deliver, Delivered, Lookup, P2p, Psk, Role, Signals, Wiring, watched,
};
use serde_json::{Map, Value, json};
use tokio::io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader, DuplexStream};
use tokio::net::{TcpListener, TcpStream};
use tokio::sync::{mpsc, oneshot};
use tokio::time::timeout;

#[path = "common/alone.rs"]
mod alone;

const WAIT: Duration = Duration::from_secs(20);

/// TLS-PSK's shape: the client names the identity and proves the secret; the server looks the
/// identity up and admits only that secret.
struct FakePsk;

async fn line_of(carrier: &mut Carrier) -> io::Result<String> {
    let mut line = Vec::new();
    let mut byte = [0u8; 1];
    loop {
        if carrier.read(&mut byte).await? == 0 {
            return Err(io::ErrorKind::UnexpectedEof.into());
        }
        if byte[0] == b'\n' {
            return String::from_utf8(line).map_err(|_| io::ErrorKind::InvalidData.into());
        }
        line.push(byte[0]);
    }
}

impl Psk for FakePsk {
    fn identity(&self, secret: &str) -> io::Result<String> {
        if secret.is_empty() {
            return Err(io::ErrorKind::InvalidInput.into());
        }
        Ok(format!("id-{secret}"))
    }

    fn offer(&self, mut carrier: Carrier, secret: String) -> BoxFuture<io::Result<Carrier>> {
        Box::pin(async move {
            carrier
                .write_all(format!("id-{secret} {secret}\n").as_bytes())
                .await?;
            let mut said = [0u8; 1];
            carrier.read_exact(&mut said).await?;
            if said[0] != b'+' {
                return Err(io::ErrorKind::PermissionDenied.into());
            }
            Ok(carrier)
        })
    }

    fn answer(
        &self,
        mut carrier: Carrier,
        lookup: Lookup,
    ) -> BoxFuture<io::Result<(String, Carrier)>> {
        Box::pin(async move {
            let line = line_of(&mut carrier).await?;
            let (identity, secret) = line.split_once(' ').unwrap_or((&line, ""));
            if lookup(identity).as_deref() != Some(secret) {
                carrier.write_all(b"-").await?;
                return Err(io::ErrorKind::PermissionDenied.into());
            }
            carrier.write_all(b"+").await?;
            Ok((identity.to_owned(), carrier))
        })
    }
}

/// The p2p carrier's shape: an offer and an answer through the signals, then a byte stream.
struct FakeP2p;

impl P2p for FakeP2p {
    fn offer(&self, mut signals: Signals, _: Vec<String>) -> BoxFuture<io::Result<Carrier>> {
        Box::pin(async move {
            let listener = TcpListener::bind("127.0.0.1:0").await?;
            let sdp = listener.local_addr()?.to_string();
            let _ = signals
                .send
                .send(json!({"v": 1, "type": "offer", "sdp": sdp}));
            let answer = signals.recv.recv().await.ok_or(io::ErrorKind::BrokenPipe)?;
            assert_eq!(answer["type"], "answer");
            let (stream, _) = listener.accept().await?;
            Ok(Box::new(stream) as Carrier)
        })
    }

    fn answer(
        &self,
        offer: Value,
        signals: Signals,
        _: Vec<String>,
    ) -> BoxFuture<io::Result<Carrier>> {
        Box::pin(async move {
            let sdp = offer["sdp"].as_str().unwrap_or_default().to_owned();
            let stream = TcpStream::connect(sdp).await?;
            let _ = signals
                .send
                .send(json!({"v": 1, "type": "answer", "sdp": "-"}));
            Ok(Box::new(stream) as Carrier)
        })
    }
}

/// An anchor's stand-in for the HTTP/2 router: ready at once, then echo every byte.
fn echo(edge: Delivered) -> BoxFuture<()> {
    Box::pin(async move {
        let _ = edge.ready.send(());
        let (mut read, mut write) = tokio::io::split(edge.carrier);
        let _ = tokio::io::copy(&mut read, &mut write).await;
    })
}

type Pending = Arc<Mutex<HashMap<u64, oneshot::Sender<Value>>>>;

/// The controller's end of one node's control channel.
struct Ctl {
    send: mpsc::UnboundedSender<Value>,
    pending: Pending,
    ids: AtomicU64,
}

impl Ctl {
    async fn call(&self, method: &str, params: Value) -> Result<Value, Value> {
        let id = self.ids.fetch_add(1, Ordering::SeqCst);
        let (tx, rx) = oneshot::channel();
        self.pending.lock().unwrap().insert(id, tx);
        self.send
            .send(json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params}))
            .unwrap();
        let answer = timeout(WAIT, rx).await.unwrap().unwrap();
        match answer.get("error") {
            Some(error) => Err(error.clone()),
            None => Ok(answer["result"].clone()),
        }
    }

    fn raw(&self, line: Value) {
        let _ = self.send.send(line);
    }
}

/// A notification a node sent: which node, its method, its params.
type Heard = (usize, String, Value);

/// Nodes on control channels of their own, and the controller's routing of signals.
struct Mesh {
    nodes: Vec<Arc<Ctl>>,
    peers: Arc<Mutex<Vec<Arc<Ctl>>>>,
    routes: Arc<Mutex<HashMap<String, (usize, usize)>>>,
    heard: mpsc::UnboundedReceiver<Heard>,
    heard_tx: mpsc::UnboundedSender<Heard>,
    /// Notifications read while waiting for another, in the order sent.
    seen: Vec<Heard>,
    /// What each cog node established, by node.
    cogs: Vec<Option<mpsc::UnboundedReceiver<Delivered>>>,
    psk: Arc<dyn Psk>,
    /// How many edges an anchor was handed to serve.
    served: Arc<AtomicU64>,
}

fn plain(kind: Role) -> Start {
    Start {
        kind,
        exports: None,
        about: json!({"hostname": "here"}),
        ops: None,
    }
}

impl Mesh {
    fn new() -> Mesh {
        let (heard_tx, heard) = mpsc::unbounded_channel();
        Mesh {
            nodes: Vec::new(),
            peers: Arc::default(),
            routes: Arc::default(),
            heard,
            heard_tx,
            seen: Vec::new(),
            cogs: Vec::new(),
            psk: Arc::new(FakePsk),
            served: Arc::default(),
        }
    }

    /// Starts a node, says hello and configures it as `role` with `secrets`.
    async fn node(&mut self, role: Role, secrets: Value) -> usize {
        let kind = if role == Role::Cog {
            Role::Cog
        } else {
            Role::Anchor
        };
        let index = self.start(plain(kind));
        let ctl = self.nodes[index].clone();
        let hello = ctl
            .call(
                "node.hello",
                json!({"protocol": coganchor::node::control::PROTOCOL}),
            )
            .await
            .unwrap();
        assert_eq!(hello["protocol"], control::PROTOCOL);
        assert_eq!(hello["hostname"], "here");
        let configured = ctl
            .call(
                "node.configure",
                json!({"role": role.name(), "edge_secrets": secrets}),
            )
            .await;
        assert_eq!(configured, Ok(json!({})));
        index
    }

    /// Starts a node on a control channel of its own, saying nothing yet.
    fn start(&mut self, start: Start) -> usize {
        let index = self.nodes.len();
        let (cogs_tx, cogs_rx) = mpsc::unbounded_channel();
        let deliver: Deliver = match start.kind {
            // The cog's stand-in client: up at once, the carrier handed to the test.
            Role::Cog => Arc::new(move |mut edge: Delivered| {
                let (carrier, watching) = watched(edge.carrier);
                edge.carrier = carrier;
                let _ = std::mem::replace(&mut edge.ready, oneshot::channel().0).send(());
                let _ = cogs_tx.send(edge);
                watching
            }),
            _ => {
                let served = self.served.clone();
                Arc::new(move |edge| {
                    served.fetch_add(1, Ordering::SeqCst);
                    echo(edge)
                })
            }
        };
        self.cogs.push((start.kind == Role::Cog).then_some(cogs_rx));
        let wiring = Wiring {
            psk: self.psk.clone(),
            p2p: Some(Arc::new(FakeP2p)),
            deliver,
        };
        let (ours, theirs) = tokio::io::duplex(1 << 16);
        let (node_read, node_write) = tokio::io::split(theirs);
        tokio::spawn(control::serve(start, wiring, node_read, node_write));
        let ctl = self.wire(index, ours);
        self.nodes.push(ctl.clone());
        self.peers.lock().unwrap().push(ctl);
        index
    }

    fn wire(&self, index: usize, channel: DuplexStream) -> Arc<Ctl> {
        let (read, mut write) = tokio::io::split(channel);
        let (send, mut outgoing) = mpsc::unbounded_channel::<Value>();
        tokio::spawn(async move {
            while let Some(line) = outgoing.recv().await {
                let mut text = line.to_string();
                text.push('\n');
                if write.write_all(text.as_bytes()).await.is_err() {
                    break;
                }
            }
        });
        let pending: Pending = Arc::default();
        let ctl = Arc::new(Ctl {
            send,
            pending: pending.clone(),
            ids: AtomicU64::new(1),
        });
        let routes = self.routes.clone();
        let heard = self.heard_tx.clone();
        let peers = self.peers.clone();
        tokio::spawn(async move {
            let mut lines = BufReader::new(read).lines();
            while let Ok(Some(line)) = lines.next_line().await {
                let message: Value = serde_json::from_str(&line).unwrap();
                if let Some(id) = message.get("id").and_then(Value::as_u64) {
                    if let Some(tx) = pending.lock().unwrap().remove(&id) {
                        let _ = tx.send(message);
                    }
                    continue;
                }
                let method = message["method"].as_str().unwrap_or_default().to_owned();
                let params = message["params"].clone();
                if method == "link.signal" {
                    let edge = params["edge"].as_str().unwrap_or_default();
                    let route = routes.lock().unwrap().get(edge).copied();
                    if let Some((a, b)) = route {
                        let other = if a == index { b } else { a };
                        let target = peers.lock().unwrap().get(other).cloned();
                        if let Some(target) = target {
                            target.raw(message.clone());
                        }
                    }
                }
                let _ = heard.send((index, method, params));
            }
            let _ = heard.send((index, "ended".into(), json!({})));
        });
        ctl
    }

    fn route(&self, edge: &str, a: usize, b: usize) {
        self.routes.lock().unwrap().insert(edge.into(), (a, b));
    }

    /// Waits for a notification of `node` with `method` whose params hold `wanted`.
    async fn hear(&mut self, node: usize, method: &str, wanted: Value) -> Value {
        let fits = |heard: &Heard| {
            heard.0 == node
                && heard.1 == method
                && wanted
                    .as_object()
                    .unwrap()
                    .iter()
                    .all(|(key, value)| heard.2.get(key) == Some(value))
        };
        if let Some(at) = self.seen.iter().position(fits) {
            return self.seen.remove(at).2;
        }
        timeout(WAIT, async {
            loop {
                let heard = self.heard.recv().await.unwrap();
                if fits(&heard) {
                    return heard.2;
                }
                self.seen.push(heard);
            }
        })
        .await
        .unwrap_or_else(|_| panic!("node {node} never sent {method} {wanted}"))
    }

    async fn status(&mut self, node: usize, edge: &str, state: &str) -> Value {
        self.hear(node, "node.status", json!({"edge": edge, "state": state}))
            .await
    }

    async fn established(&mut self, cog: usize) -> Delivered {
        let edges = self.cogs[cog].as_mut().unwrap();
        timeout(WAIT, edges.recv()).await.unwrap().unwrap()
    }
}

/// Writes through a cog's edge and reads the anchor's echo back.
async fn echoes(edge: Delivered) -> Carrier {
    let mut carrier = edge.carrier;
    carrier.write_all(b"over the edge").await.unwrap();
    let mut back = [0u8; 13];
    timeout(WAIT, carrier.read_exact(&mut back))
        .await
        .unwrap()
        .unwrap();
    assert_eq!(&back, b"over the edge");
    carrier
}

async fn ends(carrier: &mut Carrier) {
    let mut rest = Vec::new();
    let _ = timeout(WAIT, carrier.read_to_end(&mut rest)).await.unwrap();
}

#[tokio::test(flavor = "multi_thread")]
async fn a_tcp_edge_under_its_secret() {
    let mut mesh = Mesh::new();
    let anchor = mesh.node(Role::Anchor, json!({"e": "s", "bad": "x"})).await;
    let cog = mesh.node(Role::Cog, json!({"e": "s", "bad": "y"})).await;

    let listened = mesh.nodes[anchor]
        .call("link.listen", json!({"edge": "e", "side": "server"}))
        .await
        .unwrap();
    assert_eq!(listened["unix"], Value::Null);
    let tcp = listened["tcp"].clone();
    assert!(!tcp.as_array().unwrap().is_empty());
    let dialed = mesh.nodes[cog]
        .call(
            "link.dial",
            json!({"edge": "e", "side": "client", "tcp": tcp}),
        )
        .await;
    assert_eq!(dialed, Ok(json!({})));
    let up = mesh.status(anchor, "e", "up").await;
    assert_eq!(up["carrier"], "tcp");
    mesh.status(cog, "e", "up").await;
    let edge = mesh.established(cog).await;
    assert_eq!(edge.edge, "e");
    let mut carrier = echoes(edge).await;

    // Two secrets that differ open nothing.
    let other = mesh.nodes[anchor]
        .call("link.listen", json!({"edge": "bad", "side": "server"}))
        .await
        .unwrap();
    let refused = mesh.nodes[cog]
        .call(
            "link.dial",
            json!({"edge": "bad", "side": "client", "tcp": other["tcp"]}),
        )
        .await
        .unwrap_err();
    assert_eq!(refused["code"], 503);
    assert!(
        refused["message"]
            .as_str()
            .unwrap()
            .starts_with("The edge bad cannot be opened: ")
    );
    // An up edge takes no other carrier.
    let twice = mesh.nodes[cog]
        .call(
            "link.dial",
            json!({"edge": "e", "side": "client", "tcp": tcp}),
        )
        .await
        .unwrap_err();
    assert_eq!(twice["code"], 409);

    // Closing the edge at the anchor ends the cog's carrier, and the cog says so.
    assert_eq!(
        mesh.nodes[anchor]
            .call("link.close", json!({"edge": "e"}))
            .await,
        Ok(json!({}))
    );
    let closed = mesh.status(anchor, "e", "closed").await;
    assert!(closed["why"].is_string());
    ends(&mut carrier).await;
    drop(carrier);
    mesh.status(cog, "e", "closed").await;
}

#[tokio::test(flavor = "multi_thread")]
async fn tcp_back_keeps_each_side_its_tls_role() {
    let mut mesh = Mesh::new();
    let anchor = mesh.node(Role::Anchor, json!({"e": "s"})).await;
    let cog = mesh.node(Role::Cog, json!({"e": "s"})).await;
    // The client side listens, the server side dials.
    let listened = mesh.nodes[cog]
        .call("link.listen", json!({"edge": "e", "side": "client"}))
        .await
        .unwrap();
    let dialed = mesh.nodes[anchor]
        .call(
            "link.dial",
            json!({"edge": "e", "side": "server", "tcp": listened["tcp"]}),
        )
        .await;
    assert_eq!(dialed, Ok(json!({})));
    let edge = mesh.established(cog).await;
    echoes(edge).await;
}

#[tokio::test(flavor = "multi_thread")]
async fn a_unix_edge_on_one_machine() {
    let mut mesh = Mesh::new();
    let anchor = mesh.node(Role::Anchor, json!({"e": "s"})).await;
    let cog = mesh.node(Role::Cog, json!({"e": "s"})).await;
    let listened = mesh.nodes[anchor]
        .call(
            "link.listen",
            json!({"edge": "e", "side": "server", "unix": true, "tcp": false}),
        )
        .await
        .unwrap();
    assert_eq!(listened["tcp"], Value::Null);
    let path = listened["unix"].as_str().unwrap().to_owned();
    assert!(path.contains("/edge-") && path.ends_with(".sock"));
    {
        use std::os::unix::fs::PermissionsExt;
        let mode = std::fs::metadata(&path).unwrap().permissions().mode();
        assert_eq!(mode & 0o777, 0o600);
    }
    let dialed = mesh.nodes[cog]
        .call(
            "link.dial",
            json!({"edge": "e", "side": "client", "unix": path}),
        )
        .await;
    assert_eq!(dialed, Ok(json!({})));
    let up = mesh.status(anchor, "e", "up").await;
    assert_eq!(up["carrier"], "unix");
    // Its socket goes once the edge is up.
    assert!(!std::path::Path::new(&path).exists());
    let edge = mesh.established(cog).await;
    echoes(edge).await;
}

#[tokio::test(flavor = "multi_thread")]
async fn a_relay_splices_two_hops_and_closes_both() {
    let mut mesh = Mesh::new();
    let relay = mesh
        .node(Role::Relay, json!({"hop-x": "hx", "hop-y": "hy"}))
        .await;
    let cog = mesh.node(Role::Cog, json!({"hop-x": "hx", "e": "s"})).await;
    let anchor = mesh
        .node(Role::Anchor, json!({"hop-y": "hy", "e": "s"}))
        .await;

    for (node, hop) in [(cog, "hop-x"), (anchor, "hop-y")] {
        let listened = mesh.nodes[relay]
            .call("link.listen", json!({"edge": hop, "side": "server"}))
            .await
            .unwrap();
        let dialed = mesh.nodes[node]
            .call(
                "link.dial",
                json!({"edge": hop, "side": "client", "tcp": listened["tcp"], "hop": true}),
            )
            .await;
        assert_eq!(dialed, Ok(json!({})));
        mesh.status(relay, hop, "up").await;
    }
    // A hop is held, not served: nothing reached the cog.
    assert!(mesh.cogs[cog].as_mut().unwrap().try_recv().is_err());
    let spliced = mesh.nodes[relay]
        .call("link.splice", json!({"edge_a": "hop-x", "edge_b": "hop-y"}))
        .await;
    assert_eq!(spliced, Ok(json!({})));
    let again = mesh.nodes[relay]
        .call("link.splice", json!({"edge_a": "hop-x", "edge_b": "hop-y"}))
        .await
        .unwrap_err();
    assert_eq!(again["code"], 409);
    assert_eq!(again["message"], "The edge hop-x is not up here.");

    // The edge itself, TLS-PSK end to end through the splice, both ends dialing their hop.
    let (left, right) = (mesh.nodes[cog].clone(), mesh.nodes[anchor].clone());
    let (cog_dialed, anchor_dialed) = tokio::join!(
        left.call(
            "link.dial",
            json!({"edge": "e", "side": "client", "via": "hop-x"})
        ),
        right.call(
            "link.dial",
            json!({"edge": "e", "side": "server", "via": "hop-y"})
        ),
    );
    assert_eq!(cog_dialed, Ok(json!({})));
    assert_eq!(anchor_dialed, Ok(json!({})));
    let up = mesh.status(anchor, "e", "up").await;
    assert_eq!(up["carrier"], "via");
    let edge = mesh.established(cog).await;
    let mut carrier = echoes(edge).await;
    // Having gone to a relay, the edge does not go back to tcp.
    let back = mesh.nodes[cog]
        .call(
            "link.dial",
            json!({"edge": "e", "side": "client", "tcp": ["127.0.0.1:1"]}),
        )
        .await
        .unwrap_err();
    assert_eq!(back["code"], 409);

    // Closing a hop closes the edge riding it; the relay closes both hops at once.
    mesh.nodes[anchor]
        .call("link.close", json!({"edge": "hop-y"}))
        .await
        .unwrap();
    mesh.status(anchor, "e", "closed").await;
    mesh.status(relay, "hop-x", "closed").await;
    mesh.status(relay, "hop-y", "closed").await;
    ends(&mut carrier).await;
}

#[tokio::test(flavor = "multi_thread")]
async fn a_p2p_edge_signalled_through_the_controller() {
    let mut mesh = Mesh::new();
    let cog = mesh.node(Role::Cog, json!({"e": "s"})).await;
    let anchor = mesh.node(Role::Anchor, json!({"e": "s"})).await;
    mesh.route("e", cog, anchor);
    let listened = mesh.nodes[anchor]
        .call(
            "link.listen",
            json!({"edge": "e", "side": "server", "p2p": true, "tcp": false}),
        )
        .await;
    assert_eq!(listened, Ok(json!({"tcp": null, "unix": null})));
    let dialed = mesh.nodes[cog]
        .call(
            "link.dial",
            json!({"edge": "e", "side": "client", "p2p": true}),
        )
        .await;
    assert_eq!(dialed, Ok(json!({})));
    let offer = mesh.hear(cog, "link.signal", json!({"edge": "e"})).await;
    assert_eq!(offer["signal"]["type"], "offer");
    let up = mesh.status(anchor, "e", "up").await;
    assert_eq!(up["carrier"], "p2p");
    let edge = mesh.established(cog).await;
    let mut carrier = echoes(edge).await;
    // Closing the edge at the cog reaches the client holding it.
    mesh.nodes[cog]
        .call("link.close", json!({"edge": "e"}))
        .await
        .unwrap();
    ends(&mut carrier).await;
    assert!(carrier.write_all(b"x").await.is_err());
}

/// coganchor(1), ENVIRONMENT: the TLS secrets of a connection between machines are appended to the
/// file SSLKEYLOGFILE names, those of both its ends.
#[test]
fn the_secrets_of_an_edge_are_appended_where_sslkeylogfile_says() {
    let dir = tempfile::tempdir().unwrap();
    let kept = dir.path().join("keys");
    std::fs::write(&kept, "# mine\n").unwrap();
    // In a process of its own, whose environment is nobody else's.
    let ran = std::process::Command::new(std::env::current_exe().unwrap())
        .args([
            "--exact",
            "req_coganchor_004_an_edge_is_opened_by_its_secret_under_tls_1_3_alone",
        ])
        .env("SSLKEYLOGFILE", &kept)
        .output()
        .unwrap();
    let out = String::from_utf8_lossy(&ran.stdout);
    assert!(ran.status.success() && out.contains("1 passed"), "{out}");

    let said = std::fs::read_to_string(&kept).unwrap();
    let mut lines = said.lines();
    assert_eq!(lines.next(), Some("# mine"));
    let mut of = std::collections::BTreeMap::<(&str, &str), Vec<&str>>::new();
    for line in lines {
        let [what, session, secret] = line.split(' ').collect::<Vec<_>>()[..] else {
            panic!("{line}");
        };
        assert!(
            session.len() == 64 && hex::decode(session).is_ok(),
            "{line}"
        );
        of.entry((what, session)).or_default().push(secret);
    }
    let both = |what: &str| {
        of.iter()
            .any(|(at, all)| at.0 == what && all.len() == 2 && all[0] == all[1])
    };
    for what in ["CLIENT_TRAFFIC_SECRET_0", "SERVER_TRAFFIC_SECRET_0"] {
        assert!(both(what), "{what}: {said}");
    }
}

/// REQ-COGANCHOR-004: whoever has not the secret the controller gave both ends of an edge gets no
/// session on it, whichever carrier it comes by, and the anchor serves nothing for it.
#[tokio::test(flavor = "multi_thread")]
async fn req_coganchor_004_an_edge_is_opened_by_its_secret_under_tls_1_3_alone() {
    use coganchor::net::{Secret, psk};
    let (secret, other) = (Secret::generate(), Secret::generate());
    let mut mesh = Mesh::new();
    mesh.psk = coganchor::node::wiring::psk();
    let secrets = |bad: &Secret| {
        json!({"e": secret.text(), "p": secret.text(), "bad": bad.text(), "hop-x": other.text(),
            "hop-y": other.text(), "via": bad.text()})
    };
    let anchor = mesh.node(Role::Anchor, secrets(&secret)).await;
    let cog = mesh.node(Role::Cog, secrets(&other)).await;
    let listened = mesh.nodes[anchor]
        .call("link.listen", json!({"edge": "e", "side": "server"}))
        .await
        .unwrap();
    let at = listened["tcp"][0].as_str().unwrap().to_owned();

    let stranger = TcpStream::connect(&at).await.unwrap();
    let refused = psk::dial(stranger, &other).await.unwrap_err();
    assert_eq!(refused.kind(), io::ErrorKind::PermissionDenied);
    // Nor is one served that speaks what an edge carries without any TLS.
    let mut bare = TcpStream::connect(&at).await.unwrap();
    bare.write_all(b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n")
        .await
        .unwrap();
    let mut said = Vec::new();
    let _ = timeout(WAIT, bare.read_to_end(&mut said)).await.unwrap();
    // A TLS alert at most: a record of kind 21.
    assert!(said.is_empty() || said[0] == 21, "{said:?}");

    // Signalled, and through a relay: the ends hold secrets that differ.
    let refuses = |said: Result<Value, Value>| assert_eq!(said.unwrap_err()["code"], 503);
    mesh.route("bad", cog, anchor);
    let listens = json!({"edge": "bad", "side": "server", "p2p": true, "tcp": false});
    mesh.nodes[anchor]
        .call("link.listen", listens)
        .await
        .unwrap();
    let dials = json!({"edge": "bad", "side": "client", "p2p": true});
    refuses(mesh.nodes[cog].call("link.dial", dials).await);
    let relay = mesh.node(Role::Relay, secrets(&secret)).await;
    for (node, hop) in [(cog, "hop-x"), (anchor, "hop-y")] {
        let listens = json!({"edge": hop, "side": "server"});
        let tcp = mesh.nodes[relay]
            .call("link.listen", listens)
            .await
            .unwrap()["tcp"]
            .clone();
        let dials = json!({"edge": hop, "side": "client", "tcp": tcp, "hop": true});
        mesh.nodes[node].call("link.dial", dials).await.unwrap();
        mesh.status(relay, hop, "up").await;
    }
    let splices = json!({"edge_a": "hop-x", "edge_b": "hop-y"});
    mesh.nodes[relay]
        .call("link.splice", splices)
        .await
        .unwrap();
    let (left, right) = tokio::join!(
        mesh.nodes[cog].call(
            "link.dial",
            json!({"edge": "via", "side": "client", "via": "hop-x"})
        ),
        mesh.nodes[anchor].call(
            "link.dial",
            json!({"edge": "via", "side": "server", "via": "hop-y"})
        ),
    );
    refuses(left);
    refuses(right);
    assert!(mesh.cogs[cog].as_mut().unwrap().try_recv().is_err());
    assert_eq!(mesh.served.load(Ordering::SeqCst), 0);

    // With the secret it is TLS 1.3, and the anchor serves it.
    let tcp = TcpStream::connect(&at).await.unwrap();
    let mut session = psk::dial(tcp, &secret).await.unwrap();
    assert_eq!(session.ssl().version_str(), "TLSv1.3");
    session.write_all(b"hello").await.unwrap();
    let mut back = [0u8; 5];
    timeout(WAIT, session.read_exact(&mut back))
        .await
        .unwrap()
        .unwrap();
    assert_eq!(&back, b"hello");
    assert_eq!(mesh.served.load(Ordering::SeqCst), 1);
}

#[tokio::test(flavor = "multi_thread")]
async fn the_control_channel_keeps_to_its_methods() {
    let mut mesh = Mesh::new();
    let node = mesh.start(plain(Role::Anchor));
    let ctl = mesh.nodes[node].clone();
    let early = ctl
        .call("link.listen", json!({"edge": "e"}))
        .await
        .unwrap_err();
    assert_eq!(early["code"], -32600);
    let old = ctl
        .call("node.hello", json!({"protocol": "1.4.0"}))
        .await
        .unwrap_err();
    assert_eq!(old["code"], 426);
    assert_eq!(old["data"], json!({"protocol": control::PROTOCOL}));
    let hello = ctl
        .call(
            "node.hello",
            json!({"protocol": coganchor::node::control::PROTOCOL}),
        )
        .await
        .unwrap();
    assert_eq!(
        hello["version"],
        concat!("coganchor ", env!("CARGO_PKG_VERSION"))
    );
    assert_eq!(hello["exports"], json!([]));
    // node.configure comes second.
    let unconfigured = ctl
        .call("link.close", json!({"edge": "e"}))
        .await
        .unwrap_err();
    assert_eq!(unconfigured["code"], -32600);
    let cog = ctl
        .call("node.configure", json!({"role": "cog"}))
        .await
        .unwrap_err();
    assert_eq!(cog["code"], 400);
    let extra = ctl
        .call("node.configure", json!({"role": "anchor", "colour": 1}))
        .await
        .unwrap_err();
    assert_eq!(extra["code"], -32602);
    let bad_name = ctl
        .call(
            "node.configure",
            json!({"role": "anchor", "edge_secrets": {"Bad": "s"}}),
        )
        .await
        .unwrap_err();
    assert_eq!(bad_name["code"], 400);
    // A channel's exports and target edge are its scopes' and its turns', not its own.
    for said in [
        json!({"role": "anchor", "target_edge": "e"}),
        json!({"role": "anchor", "exports": [{"virtual": "/w", "real": "/tmp"}]}),
    ] {
        let refused = ctl.call("node.configure", said).await.unwrap_err();
        assert_eq!(refused["code"], -32602);
    }
    let configured = ctl
        .call(
            "node.configure",
            json!({"role": "anchor", "edge_secrets": {"e": "s"},
                "ice_servers": ["stun:example.org"]}),
        )
        .await;
    assert_eq!(configured, Ok(json!({})));
    let keeps = ctl
        .call("node.configure", json!({"role": "relay"}))
        .await
        .unwrap_err();
    assert_eq!(keeps["code"], 409);
    assert_eq!(keeps["message"], "A node keeps its role.");
    let hello = ctl
        .call(
            "node.hello",
            json!({"protocol": coganchor::node::control::PROTOCOL}),
        )
        .await
        .unwrap();
    assert_eq!(hello["exports"], json!([]));
    let unknown = ctl.call("node.nothing", json!({})).await.unwrap_err();
    assert_eq!(unknown["code"], -32601);
    // No operations were wired in.
    let unwired = ctl
        .call("fs.stat", json!({"path": "/w"}))
        .await
        .unwrap_err();
    assert_eq!(unwired["code"], -32601);
    let two = ctl
        .call(
            "link.dial",
            json!({"edge": "e", "side": "client", "p2p": true, "unix": "/x"}),
        )
        .await
        .unwrap_err();
    assert_eq!(two["code"], -32602);
    let sideless = ctl
        .call("link.listen", json!({"edge": "e"}))
        .await
        .unwrap_err();
    assert_eq!(sideless["code"], -32602);
    // Forgetting a secret forgets the edge.
    ctl.call(
        "node.configure",
        json!({"role": "anchor", "edge_secrets": {"e": null}}),
    )
    .await
    .unwrap();
    let gone = ctl
        .call("link.listen", json!({"edge": "e", "side": "server"}))
        .await
        .unwrap_err();
    assert_eq!(gone["code"], 404);
    assert_eq!(gone["message"], "There is no edge e.");
    // link.close is answered whatever the edge.
    assert_eq!(
        ctl.call("link.close", json!({"edge": "e"})).await,
        Ok(json!({}))
    );
    // A line that is not a JSON object ends the channel.
    ctl.raw(Value::String("not an object".into()));
    mesh.hear(node, "ended", json!({})).await;
}

#[tokio::test(flavor = "multi_thread")]
async fn an_anchor_started_with_exports_keeps_them() {
    let mut mesh = Mesh::new();
    let table = coganchor::anchor::ExportTable::parse(&["/w:/tmp".into()]).unwrap();
    let node = mesh.start(Start {
        exports: Some(Arc::new(table)),
        ..plain(Role::Anchor)
    });
    let ctl = mesh.nodes[node].clone();
    let hello = ctl
        .call(
            "node.hello",
            json!({"protocol": coganchor::node::control::PROTOCOL}),
        )
        .await
        .unwrap();
    assert_eq!(hello["exports"][0]["bucket"], "e0");
    assert_eq!(hello["exports"][0]["virtual"], "/w");
}

/// Operations that answer from their params and notify once.
struct EchoOps;

impl Ops for EchoOps {
    fn call(
        &self,
        method: &str,
        params: Map<String, Value>,
        notify: Notify,
        _context: Context,
    ) -> BoxFuture<Result<Value, Refusal>> {
        let method = method.to_owned();
        Box::pin(async move {
            notify("exec.output", json!({"for": method}));
            Ok(json!({"method": method, "params": params}))
        })
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn operations_go_to_the_ops_of_the_role() {
    let mut mesh = Mesh::new();
    let ops: Arc<dyn Ops> = Arc::new(EchoOps);
    let anchor = mesh.start(Start {
        ops: Some(ops.clone()),
        ..plain(Role::Anchor)
    });
    let cog = mesh.start(Start {
        ops: Some(ops),
        ..plain(Role::Cog)
    });
    for (node, role) in [(anchor, "anchor"), (cog, "cog")] {
        let ctl = mesh.nodes[node].clone();
        ctl.call(
            "node.hello",
            json!({"protocol": coganchor::node::control::PROTOCOL}),
        )
        .await
        .unwrap();
        ctl.call("node.configure", json!({"role": role}))
            .await
            .unwrap();
    }
    let stat = mesh.nodes[anchor]
        .call("fs.stat", json!({"path": "/w"}))
        .await
        .unwrap();
    assert_eq!(stat, json!({"method": "fs.stat", "params": {"path": "/w"}}));
    mesh.hear(anchor, "exec.output", json!({"for": "fs.stat"}))
        .await;
    let turn = mesh.nodes[cog].call("turn.start", json!({})).await.unwrap();
    assert_eq!(turn["method"], "turn.start");
    // A cog serves no files, an anchor runs no turn.
    let no_fs = mesh.nodes[cog]
        .call("fs.stat", json!({"path": "/w"}))
        .await
        .unwrap_err();
    assert_eq!(no_fs["code"], -32601);
    let no_turn = mesh.nodes[anchor]
        .call("turn.start", json!({}))
        .await
        .unwrap_err();
    assert_eq!(no_turn["code"], -32601);
}

/// Operations that say which channel's they are, and count how many have ended.
struct Numbered {
    number: u64,
    ended: Arc<AtomicU64>,
}

impl Ops for Numbered {
    fn call(
        &self,
        _method: &str,
        _params: Map<String, Value>,
        _notify: Notify,
        _context: Context,
    ) -> BoxFuture<Result<Value, Refusal>> {
        let number = self.number;
        Box::pin(async move { Ok(json!({"ops": number})) })
    }

    fn end(&self) {
        self.ended.fetch_add(1, Ordering::SeqCst);
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn many_channels_each_have_operations_of_their_own() {
    let (made, ended) = (Arc::new(AtomicU64::new(0)), Arc::new(AtomicU64::new(0)));
    let fresh: control::Fresh = {
        let (made, ended) = (made.clone(), ended.clone());
        Arc::new(move || {
            Arc::new(Numbered {
                number: made.fetch_add(1, Ordering::SeqCst),
                ended: ended.clone(),
            }) as Arc<dyn Ops>
        })
    };
    let wiring = Wiring {
        psk: Arc::new(FakePsk),
        p2p: Some(Arc::new(FakeP2p)),
        deliver: Arc::new(echo),
    };
    let many = control::Many::new(plain(Role::Anchor), wiring, fresh);
    let mut open = many.open();
    let mesh = Mesh::new();
    let mut channels = Vec::new();
    for index in 0..2 {
        let (ours, theirs) = tokio::io::duplex(1 << 16);
        let (node_read, node_write) = tokio::io::split(theirs);
        tokio::spawn(many.serve(node_read, node_write));
        channels.push(mesh.wire(index, ours));
    }
    // Counted as open from the call on.
    assert_eq!(*open.borrow_and_update(), 2);
    for (index, ctl) in channels.iter().enumerate() {
        ctl.call(
            "node.hello",
            json!({"protocol": coganchor::node::control::PROTOCOL}),
        )
        .await
        .unwrap();
        ctl.call("node.configure", json!({"role": "anchor"}))
            .await
            .unwrap();
        let said = ctl.call("fs.stat", json!({"path": "/w"})).await.unwrap();
        assert_eq!(said, json!({"ops": index}));
    }
    // A batch ends the first channel: its operations end, the other's do not.
    channels[0].raw(json!([]));
    timeout(WAIT, open.wait_for(|open| *open == 1))
        .await
        .unwrap()
        .unwrap();
    assert_eq!(ended.load(Ordering::SeqCst), 1);
    let said = channels[1]
        .call("fs.stat", json!({"path": "/w"}))
        .await
        .unwrap();
    assert_eq!(said, json!({"ops": 1}));
    assert_eq!(made.load(Ordering::SeqCst), 2);
}

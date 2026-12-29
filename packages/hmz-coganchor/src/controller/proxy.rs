//! Files, commands and tunnels on an anchor: `fs.*`, `exec.*`, `tunnel.*`.
//!
//! Each is the method of the same name on the anchor's control channel, less `anchor` and in
//! the scope the session's anchor handle is on that channel ([`Scoped`]). A command or
//! tunnel the anchor runs is a [`Flow`] of the session: what
//! the session sends it is handed on in the order sent, and what the anchor notifies of it is
//! sent to the session under the flow's `sub`.

use std::sync::Arc;

use serde_json::{Map, Value, json};
use tokio::sync::mpsc;

use super::link::Node;
use super::nodes::Scoped;
use super::server::{Fault, Params, Session, locked};

/// An anchor a session opened: its scope on the anchor's channel.
pub struct Anchor {
    pub scoped: Scoped,
}

impl Anchor {
    /// The params of a call of the session's on the anchor: `p`'s, less `anchor`, in the
    /// handle's scope.
    fn params(&self, p: &Params) -> Value {
        let mut params = p.without(&["anchor"]);
        params.insert("scope".into(), Value::from(self.scoped.name().to_owned()));
        Value::Object(params)
    }
}

/// A command or tunnel in progress on an anchor.
pub struct Flow {
    /// The handle of the anchor it runs on.
    pub anchor: String,
    /// What it is sent, in order.
    orders: mpsc::UnboundedSender<Order>,
}

/// What a command or a tunnel is sent.
enum Order {
    /// By the session: a method of the anchor's and its params.
    Said(String, Map<String, Value>),
    /// Whether its session is behind in reading what it writes.
    Behind(bool),
}

const HOLD: &str = "exec.hold";

impl Order {
    /// Whether it says that a command is to wait, or no longer.
    fn holds(&self) -> bool {
        match self {
            Order::Said(method, _) => method == HOLD,
            Order::Behind(_) => true,
        }
    }
}

/// The parameters each `fs.*` call takes beside `anchor`.
fn fs_params(op: &str) -> Option<&'static [&'static str]> {
    Some(match op {
        "stat" | "listdir" | "rmdir" | "unlink" | "readlink" => &["path"],
        "mkdir" => &["path", "mode", "parents"],
        "rename" => &["src", "dst", "replace"],
        "symlink" => &["target", "path"],
        "link" => &["src", "dst"],
        "chmod" => &["path", "mode"],
        "truncate" => &["path", "size"],
        "utime" => &["path", "atime_ns", "mtime_ns"],
        "read" => &["path", "offset", "length"],
        "write" => &["path", "offset", "data", "mode", "mtime_ns", "eof"],
        _ => return None,
    })
}

fn anchor_of(session: &Session, p: &Params) -> Result<Arc<Anchor>, Fault> {
    let named = p.text("anchor")?;
    locked(&session.anchors)
        .get(&named)
        .cloned()
        .ok_or_else(|| Fault::missing(format!("There is no anchor {named}.")))
}

/// `fs.*`.
pub async fn fs(session: &Arc<Session>, p: &Params) -> Result<Value, Fault> {
    let op = p.method.strip_prefix("fs.").unwrap_or_default();
    let Some(taken) = fs_params(op) else {
        return Err(Fault::new(
            -32601,
            format!("There is no method {}.", p.method),
        ));
    };
    let mut names = vec!["anchor"];
    names.extend_from_slice(taken);
    p.only(&names)?;
    p.text("path").or_else(|_| p.text("src"))?;
    if op == "write" && p.opt_bytes("data")?.is_some_and(|data| data.len() > MOST) {
        return Err(Fault::new(413, "That is more than a call here may carry."));
    }
    let anchor = anchor_of(session, p)?;
    anchor
        .scoped
        .anchor()
        .call(&p.method, anchor.params(p))
        .await
}

/// The most bytes one `fs.read` or `fs.write` carries.
pub const MOST: usize = 1 << 20;

/// `exec.start {anchor, argv, program?, cwd, env, tty, winsize?, fence?, sandbox?}` ->
/// `{exec, sub}`.
pub async fn exec(session: &Arc<Session>, p: &Params) -> Result<Value, Fault> {
    p.only(&[
        "anchor", "argv", "program", "cwd", "env", "tty", "winsize", "fence", "sandbox",
    ])?;
    if p.texts("argv")?.is_empty() {
        return Err(Fault::params("exec.start needs a program in argv."));
    }
    p.text("cwd")?;
    p.opt_env("env")?;
    p.opt_text("sandbox")?;
    started(session, p, "exec").await
}

/// `tunnel.open {anchor, host, port}` -> `{tunnel, sub}`.
pub async fn tunnel(session: &Arc<Session>, p: &Params) -> Result<Value, Fault> {
    p.only(&["anchor", "host", "port"])?;
    p.text("host")?;
    u16::try_from(p.int("port")?)
        .map_err(|_| Fault::params("tunnel.open takes port as a port."))?;
    started(session, p, "tunnel").await
}

/// Starts a command or a tunnel on the anchor, and the flow carrying it for the session.
async fn started(session: &Arc<Session>, p: &Params, kind: &str) -> Result<Value, Fault> {
    let named_anchor = p.text("anchor")?;
    let anchor = anchor_of(session, p)?;
    let node = Arc::clone(anchor.scoped.anchor().node());
    let said = node.call(&p.method, anchor.params(p)).await?;
    let remote = said
        .get(kind)
        .and_then(Value::as_str)
        .ok_or_else(|| Fault::new(502, format!("The node on {} said no {kind}.", node.target)))?
        .to_owned();
    let key = format!("{kind}:{remote}");
    let heard = node.listen(&key);
    let (named, sub) = (
        session.controller.next(kind),
        session.controller.next("sub"),
    );
    let (orders, queued) = mpsc::unbounded_channel();
    tokio::spawn(deliver(
        Arc::clone(session),
        Arc::clone(&node),
        key,
        (heard, orders.clone()),
        sub.clone(),
    ));
    tokio::spawn(hand_on(Arc::clone(&node), queued, kind.to_owned(), remote));
    let flow = Arc::new(Flow {
        anchor: named_anchor,
        orders,
    });
    let table = if kind == "exec" {
        &session.execs
    } else {
        &session.tunnels
    };
    locked(table).insert(named.clone(), flow);
    let mut answer = Map::new();
    answer.insert(kind.to_owned(), Value::from(named));
    answer.insert("sub".into(), Value::from(sub));
    Ok(Value::Object(answer))
}

/// `exec.stdin|signal|resize|hold` and `tunnel.send`, handed on in the order sent and answered
/// `{}` whether or not the command still runs.
pub fn control(session: &Session, p: &Params) -> Result<Value, Fault> {
    let (key, table) = if p.method == "tunnel.send" {
        ("tunnel", &session.tunnels)
    } else {
        ("exec", &session.execs)
    };
    match p.method.as_str() {
        "exec.stdin" | "tunnel.send" => {
            p.only(&[key, "data", "eof"])?;
            p.opt_bytes("data")?;
            p.opt_bool("eof")?;
        }
        "exec.signal" => {
            p.only(&[key, "sig"])?;
        }
        "exec.resize" => {
            p.only(&[key, "rows", "cols"])?;
            for dim in ["rows", "cols"] {
                u16::try_from(p.int(dim)?)
                    .map_err(|_| Fault::params(format!("exec.resize takes {dim} as a size.")))?;
            }
        }
        _ => {
            p.only(&[key, "held"])?;
            p.opt_bool("held")?
                .ok_or_else(|| Fault::params("exec.hold needs held."))?;
        }
    }
    let mut params = p.without(&[key]);
    if p.method == "exec.signal" {
        params.insert("sig".into(), Value::from(p.signal("sig")?));
    }
    let named = p.text(key)?;
    let flow = locked(table)
        .get(&named)
        .cloned()
        .ok_or_else(|| Fault::missing(format!("There is no {key} {named}.")))?;
    let _ = flow.orders.send(Order::Said(p.method.clone(), params));
    Ok(Value::Object(Map::new()))
}

/// Hands on what a flow is sent, one call after another, until the flow is forgotten. A command
/// is held while its session says so, and while that is behind. That may change again and again
/// before a distant anchor has answered: of the changes waiting one behind another only the last
/// is said, so that nothing else the command is sent waits behind them all.
async fn hand_on(
    node: Arc<Node>,
    mut queued: mpsc::UnboundedReceiver<Order>,
    kind: String,
    remote: String,
) {
    let (mut held, mut behind) = (false, false);
    let mut next = None;
    loop {
        let order = match next.take() {
            Some(order) => order,
            None => match queued.recv().await {
                Some(order) => order,
                None => return,
            },
        };
        let (method, mut params) = match order {
            Order::Said(method, params) => {
                if method == HOLD {
                    held = params.get("held").and_then(Value::as_bool) == Some(true);
                }
                (method, params)
            }
            Order::Behind(is) => {
                behind = is;
                (HOLD.to_owned(), Map::new())
            }
        };
        if method == HOLD {
            next = queued.try_recv().ok();
            if next.as_ref().is_some_and(Order::holds) {
                continue;
            }
            params.insert("held".into(), Value::from(held || behind));
        }
        params.insert(kind.clone(), Value::from(remote.clone()));
        if let Err(fault) = node.call(&method, Value::Object(params)).await {
            tracing::debug!(
                "cannot hand {method} on to {}: {}",
                node.target,
                fault.message
            );
        }
    }
}

/// Sends the session what the anchor notifies of a flow, as `exec.output`/`exec.exited` or
/// `tunnel.data` under `sub`; a node that ends first ends the flow. A session closes over too much
/// that waits for it: a command that writes faster than its session reads is held meanwhile, and
/// until all that had come of it by then has been sent on, which is as much as a distant anchor
/// says before it hears of the hold.
async fn deliver(
    session: Arc<Session>,
    node: Arc<Node>,
    key: String,
    (mut heard, orders): (super::link::Heard, mpsc::UnboundedSender<Order>),
    sub: String,
) {
    let mut held = false;
    while let Some((method, params)) = heard.recv().await {
        let mut said = match params {
            Value::Object(said) => said,
            _ => Map::new(),
        };
        said.remove("exec");
        said.remove("tunnel");
        said.insert("sub".into(), Value::from(sub.clone()));
        match method.as_str() {
            "exec.output" | "tunnel.data" => {
                let last = said.get("eof").and_then(Value::as_bool) == Some(true);
                session.notify(&method, Value::Object(said));
                if last {
                    break;
                }
                if method == "exec.output" && (held || session.is_behind()) {
                    if !held {
                        held = true;
                        let _ = orders.send(Order::Behind(true));
                    }
                    if session.is_behind() || heard.is_empty() {
                        session.catches_up().await;
                    }
                    if heard.is_empty() {
                        held = false;
                        let _ = orders.send(Order::Behind(false));
                    }
                }
            }
            "exec.exited" => {
                session.notify("exec.exited", Value::Object(said));
                break;
            }
            _ => {
                // The anchor ended first.
                let ended = node.ended();
                if key.starts_with("exec:") {
                    session.notify(
                        "exec.exited",
                        json!({"sub": sub, "exit_code": 255, "error": {"strerror": ended.message}}),
                    );
                } else {
                    session.notify("tunnel.data", json!({"sub": sub, "data": "", "eof": true}));
                }
                break;
            }
        }
    }
    node.forget(&key);
}

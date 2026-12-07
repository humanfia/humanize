//! Files, commands and tunnels on an anchor: `fs.*`, `exec.*`, `tunnel.*`.
//!
//! Each is the method of the same name on the anchor's control channel, less `anchor`. A command or
//! tunnel the anchor runs is a [`Flow`] of the session: what
//! the session sends it is handed on in the order sent, and what the anchor notifies of it is
//! sent to the session under the flow's `sub`.
//!
//! `tunnel.listen` is the one the other way round: the anchor listens on a socket of its
//! machine, and each connection made to it is spliced, here, to a socket of this machine's
//! that the session named -- a connection of the controller's own, never the session's.

use std::sync::Arc;

use base64::Engine as _;
use serde_json::{Map, Value, json};
use tokio::sync::mpsc;

use super::link::Node;
use super::server::{Fault, Params, Session, locked};

/// An anchor a session opened.
pub struct Anchor {
    pub node: Arc<Node>,
}

/// A command or tunnel in progress on an anchor.
pub struct Flow {
    /// The handle of the anchor it runs on.
    pub anchor: String,
    /// What the session sends it, in order: a method of the anchor's and its params.
    orders: mpsc::UnboundedSender<(String, Map<String, Value>)>,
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
        .node
        .call(&p.method, Value::Object(p.without(&["anchor"])))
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

/// `tunnel.listen {anchor, name, local}` -> `{path, dir, exe}`: a socket called `name` the
/// anchor listens on in a directory of its own, each connection to which is spliced to the
/// Unix-domain socket `local` of this machine, for as long as the anchor is open.
pub async fn listen(session: &Arc<Session>, p: &Params) -> Result<Value, Fault> {
    p.only(&["anchor", "name", "local"])?;
    let name = p.text("name")?;
    let local = p.text("local")?;
    if !local.starts_with('/') {
        return Err(Fault::params(
            "tunnel.listen takes local as an absolute path.",
        ));
    }
    let anchor = anchor_of(session, p)?;
    let node = Arc::clone(&anchor.node);
    let said = node.call("tunnel.listen", json!({"name": name})).await?;
    let remote = said
        .get("listen")
        .and_then(Value::as_str)
        .ok_or_else(|| Fault::new(502, format!("The node on {} said no listen.", node.target)))?
        .to_owned();
    let key = format!("listen:{remote}");
    let heard = node.listen(&key);
    tokio::spawn(accepting(node, key, heard, local));
    let mut answer = Map::new();
    for one in ["path", "dir", "exe"] {
        answer.insert(one.into(), said.get(one).cloned().unwrap_or(Value::Null));
    }
    Ok(Value::Object(answer))
}

/// `tunnel.programs {anchor, programs}` -> `{dir}`.
pub async fn programs(session: &Arc<Session>, p: &Params) -> Result<Value, Fault> {
    p.only(&["anchor", "programs"])?;
    let wrong = || Fault::params("tunnel.programs takes programs as a list of {name, argv}.");
    let listed = p
        .get("programs")
        .and_then(Value::as_array)
        .ok_or_else(wrong)?;
    for one in listed {
        let one = one.as_object().ok_or_else(wrong)?;
        let named = one.get("name").is_some_and(Value::is_string);
        let argv = one
            .get("argv")
            .and_then(Value::as_array)
            .is_some_and(|argv| !argv.is_empty() && argv.iter().all(Value::is_string));
        if !named || !argv || one.len() != 2 {
            return Err(wrong());
        }
    }
    let anchor = anchor_of(session, p)?;
    anchor
        .node
        .call(&p.method, Value::Object(p.without(&["anchor"])))
        .await
}

/// Splices each connection the anchor announces on `key` to `local`, until the anchor ends.
async fn accepting(node: Arc<Node>, key: String, mut heard: super::link::Heard, local: String) {
    while let Some((method, params)) = heard.recv().await {
        if method != "tunnel.accepted" {
            break;
        }
        if let Some(tunnel) = params.get("tunnel").and_then(Value::as_str) {
            tokio::spawn(spliced(Arc::clone(&node), tunnel.to_owned(), local.clone()));
        }
    }
    node.forget(&key);
}

/// One connection made on the anchor, spliced to `local`: each half carried until it ends,
/// and the other half then carried on until it ends too. A socket that cannot be reached ends
/// the connection at once; an anchor that ends, ends it.
///
/// `local` is read and written by blocking threads of its own, never through the runtime's
/// reactor: on macOS a Unix-domain stream registered with kqueue may have its `shutdown` of
/// writing never reach the peer, which would then wait for the end of what it is asked for
/// forever.
async fn spliced(node: Arc<Node>, tunnel: String, local: String) {
    let key = format!("tunnel:{tunnel}");
    let mut heard = node.listen(&key);
    let reached = {
        let local = local.clone();
        tokio::task::spawn_blocking(move || {
            let stream = std::os::unix::net::UnixStream::connect(&local)?;
            let reading = stream.try_clone()?;
            let closing = stream.try_clone()?;
            Ok::<_, std::io::Error>((stream, reading, closing))
        })
        .await
        .unwrap_or_else(|e| Err(std::io::Error::other(e)))
    };
    let (writing, reading, closing) = match reached {
        Ok(reached) => reached,
        Err(error) => {
            tracing::info!(
                "cannot reach {local} for {tunnel} on {}: {error}",
                node.target
            );
            node.forget(&key);
            ended_there(&node, &tunnel).await;
            return;
        }
    };
    // Up: what `local` says, read on a thread, sent to the anchor in order.
    let (said, mut saying) = mpsc::unbounded_channel::<Vec<u8>>();
    std::thread::spawn(move || {
        let mut reading = reading;
        let mut buffer = vec![0u8; crate::proto::CHUNK_SIZE];
        loop {
            match std::io::Read::read(&mut reading, &mut buffer) {
                Ok(0) => break,
                Ok(n) => {
                    if said.send(buffer[..n].to_vec()).is_err() {
                        break;
                    }
                }
                Err(error) if error.kind() == std::io::ErrorKind::Interrupted => {}
                Err(_) => break,
            }
        }
    });
    let up = {
        let (node, tunnel) = (Arc::clone(&node), tunnel.clone());
        tokio::spawn(async move {
            while let Some(data) = saying.recv().await {
                let sent = json!({"tunnel": tunnel, "data": super::server::b64(&data)});
                if node.call("tunnel.send", sent).await.is_err() {
                    return;
                }
            }
            ended_there(&node, &tunnel).await;
        })
    };
    // Down: what the anchor carries, written on a thread, its end the end of writing here.
    let (write, writes) = std::sync::mpsc::channel::<Vec<u8>>();
    std::thread::spawn(move || {
        let mut writing = writing;
        for data in writes {
            if std::io::Write::write_all(&mut writing, &data).is_err() {
                break;
            }
        }
        let _ = writing.shutdown(std::net::Shutdown::Write);
    });
    let mut ended = false;
    while let Some((method, said)) = heard.recv().await {
        if method != "tunnel.data" {
            break;
        }
        let data = said
            .get("data")
            .and_then(Value::as_str)
            .and_then(|data| base64::engine::general_purpose::STANDARD.decode(data).ok())
            .unwrap_or_default();
        if !data.is_empty() && write.send(data).is_err() {
            break;
        }
        if said.get("eof").and_then(Value::as_bool) == Some(true) {
            ended = true;
            break;
        }
    }
    node.forget(&key);
    drop(write);
    if ended {
        let _ = up.await;
    } else {
        // The anchor ended, or this side could not be written: nothing more is carried up,
        // and the program there is told so, where the anchor is there to tell it.
        let _ = closing.shutdown(std::net::Shutdown::Both);
        up.abort();
        ended_there(&node, &tunnel).await;
    }
}

/// Tells the anchor nothing more is written to `tunnel`: its writing half there is shut.
async fn ended_there(node: &Node, tunnel: &str) {
    let _ = node
        .call(
            "tunnel.send",
            json!({"tunnel": tunnel, "data": "", "eof": true}),
        )
        .await;
}

/// Starts a command or a tunnel on the anchor, and the flow carrying it for the session.
async fn started(session: &Arc<Session>, p: &Params, kind: &str) -> Result<Value, Fault> {
    let named_anchor = p.text("anchor")?;
    let anchor = anchor_of(session, p)?;
    let node = Arc::clone(&anchor.node);
    let said = node
        .call(&p.method, Value::Object(p.without(&["anchor"])))
        .await?;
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
    tokio::spawn(deliver(
        Arc::clone(session),
        Arc::clone(&node),
        key,
        heard,
        sub.clone(),
    ));
    let (orders, queued) = mpsc::unbounded_channel();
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
    let _ = flow.orders.send((p.method.clone(), params));
    Ok(Value::Object(Map::new()))
}

/// Hands on what the session sends a flow, one call after another, until the flow is
/// forgotten.
async fn hand_on(
    node: Arc<Node>,
    mut queued: mpsc::UnboundedReceiver<(String, Map<String, Value>)>,
    kind: String,
    remote: String,
) {
    while let Some((method, mut params)) = queued.recv().await {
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
/// `tunnel.data` under `sub`; a node that ends first ends the flow.
async fn deliver(
    session: Arc<Session>,
    node: Arc<Node>,
    key: String,
    mut heard: super::link::Heard,
    sub: String,
) {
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

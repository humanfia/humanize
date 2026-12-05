//! Files, commands and tunnels on an anchor: `fs.*`, `exec.*`, `tunnel.*`.
//!
//! [`Anchor`] is the seam between the controller API and the node an anchor is: today the
//! anchor's stdio server, reached down the pipe it was started with; the node↔node client
//! takes its place behind the same methods. Each command and tunnel is a [`Flow`]: what the
//! session sends it is handed on in order from a thread of its own, and what comes back is
//! sent to the session as notifications from another.

use std::sync::mpsc::{self, Receiver, Sender};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use serde_json::{Map, Value};

use super::server::{Fault, Params, Session, b64, blocking, locked};
use crate::client::{Event, Exchange, RemoteClient};
use crate::proto::{Meta, Op, RemoteError, Stream};
use crate::transport::{self, Link, Target};

/// The most bytes one `fs.read` or `fs.write` carries.
pub const MOST: usize = 1 << 20;

/// How long a pending write is kept unused.
pub const PENDING: Duration = Duration::from_secs(600);

/// A file being written in pieces, not yet landed.
pub struct Pending {
    data: Vec<u8>,
    touched: Instant,
}

/// An anchor the controller started, and the connection to it.
pub struct Anchor {
    client: RemoteClient,
    link: Mutex<Option<Link>>,
    hello: Meta,
    target: String,
}

impl Anchor {
    /// Starts an anchor serving `exports` on `target` and shakes hands with it. Blocks.
    pub fn open(target: &Target, exports: &[String], token: Option<&str>) -> Result<Anchor, Fault> {
        let link = transport::connect(target, exports, token)
            .map_err(|e| Fault::unreachable(format!("cannot reach {}: {e}", target.describe())))?;
        let client = RemoteClient::new(Arc::clone(&link.channel));
        match client.start(token) {
            Ok(hello) => Ok(Anchor {
                client,
                link: Mutex::new(Some(link)),
                hello,
                target: target.describe(),
            }),
            Err(error) => {
                client.close();
                link.close();
                Err(Fault::remote(&error))
            }
        }
    }

    /// What the anchor said of itself.
    pub fn hello(&self) -> &Meta {
        &self.hello
    }

    /// What an error of a call to the anchor is answered with: 502 where the anchor has
    /// ended, else its operating-system error.
    pub fn fault(&self, error: &RemoteError) -> Fault {
        let ended = match locked(&self.link).as_mut() {
            None => true,
            Some(link) => link
                .child
                .as_mut()
                .is_some_and(|child| matches!(child.try_wait(), Ok(Some(_)))),
        };
        // The connection's own failures are spelled by the client, not by an OS.
        let lost = error.errno == libc::EPIPE
            && (error.strerror.contains("connection") || error.strerror.contains("disconnected"));
        if ended || lost {
            Fault::new(502, format!("The node on {} ended.", self.target))
        } else {
            Fault::remote(error)
        }
    }

    /// Ends the connection and the anchor's process. Blocks for a while at most.
    pub fn close(&self) {
        self.client.close();
        if let Some(link) = locked(&self.link).take() {
            link.close();
        }
    }
}

impl Drop for Anchor {
    fn drop(&mut self) {
        self.close();
    }
}

/// What a session sends a command or a tunnel.
enum Control {
    Data(Vec<u8>),
    Eof,
    Signal(i32),
    Resize(i64, i64),
    Hold(bool),
}

/// A command or tunnel in progress.
pub struct Flow {
    control: Sender<Control>,
    /// The handle of the anchor it runs on.
    pub anchor: String,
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
    let op_name = p.method.strip_prefix("fs.").unwrap_or_default();
    let (Some(taken), Some(op)) = (fs_params(op_name), Op::parse(op_name)) else {
        return Err(Fault::new(
            -32601,
            format!("There is no method {}.", p.method),
        ));
    };
    let mut names = vec!["anchor"];
    names.extend_from_slice(taken);
    p.only(&names)?;
    let anchor_name = p.text("anchor")?;
    let anchor = anchor_of(session, p)?;
    match op {
        Op::Read => {
            let path = p.text("path")?;
            let offset = nonnegative(p, "offset")?.unwrap_or(0);
            let length = nonnegative(p, "length")?.unwrap_or(MOST).min(MOST);
            blocking(move || {
                let (body, meta) = anchor
                    .client
                    .read_file(&path)
                    .map_err(|e| anchor.fault(&e))?;
                let start = offset.min(body.len());
                let end = start.saturating_add(length).min(body.len());
                let mut said = meta;
                said.insert("data".into(), Value::from(b64(&body[start..end])));
                said.insert("eof".into(), Value::Bool(end == body.len()));
                said.insert("size".into(), Value::from(body.len()));
                Ok(Value::Object(said))
            })
            .await
        }
        Op::Write => {
            let path = p.text("path")?;
            let offset = nonnegative(p, "offset")?.unwrap_or(0);
            let data = p.opt_bytes("data")?.unwrap_or_default();
            if data.len() > MOST {
                return Err(Fault::new(413, "That is more than a call here may carry."));
            }
            let mode = match p.opt_int("mode")? {
                None => None,
                Some(mode) => Some(
                    u32::try_from(mode)
                        .map_err(|_| Fault::params("fs.write takes mode as an integer."))?,
                ),
            };
            let mtime_ns = p.opt_int("mtime_ns")?;
            let eof = p.opt_bool("eof")?.unwrap_or(true);
            let key = (anchor_name, path.clone());
            let whole = {
                let mut pending = locked(&session.pending);
                pending.retain(|_, one| one.touched.elapsed() < PENDING);
                if offset == 0 {
                    pending.insert(
                        key.clone(),
                        Pending {
                            data,
                            touched: Instant::now(),
                        },
                    );
                } else {
                    let had = pending.get(&key).map_or(0, |one| one.data.len());
                    if had != offset {
                        return Err(Fault::new(409, format!("Write at {had}.")));
                    }
                    let one = pending.get_mut(&key).expect("pending");
                    one.data.extend_from_slice(&data);
                    one.touched = Instant::now();
                }
                if !eof {
                    let size = pending.get(&key).map_or(0, |one| one.data.len());
                    return Ok(serde_json::json!({"size": size}));
                }
                pending.remove(&key).map(|one| one.data).unwrap_or_default()
            };
            blocking(move || {
                // Landed whole, as the anchor lands a file: written aside, then renamed.
                let size = whole.len();
                anchor
                    .client
                    .write_file(&path, &whole, mode)
                    .map_err(|e| anchor.fault(&e))?;
                if let Some(mtime_ns) = mtime_ns {
                    anchor
                        .client
                        .call(
                            Op::Utime,
                            crate::meta! {"path" => path, "mtime_ns" => mtime_ns},
                        )
                        .map_err(|e| anchor.fault(&e))?;
                }
                Ok(serde_json::json!({"size": size}))
            })
            .await
        }
        _ => {
            let request = p.without(&["anchor"]);
            blocking(move || {
                anchor
                    .client
                    .call(op, request)
                    .map(Value::Object)
                    .map_err(|e| anchor.fault(&e))
            })
            .await
        }
    }
}

fn nonnegative(p: &Params, name: &str) -> Result<Option<usize>, Fault> {
    match p.opt_int(name)? {
        None => Ok(None),
        Some(n) => usize::try_from(n).map(Some).map_err(|_| {
            Fault::params(format!(
                "{} takes {name} as a non-negative integer.",
                p.method
            ))
        }),
    }
}

/// `exec.start {anchor, argv, program?, cwd, env, tty, winsize?, fence?}` -> `{exec, sub}`.
pub async fn exec(session: &Arc<Session>, p: &Params) -> Result<Value, Fault> {
    p.only(&[
        "anchor", "argv", "program", "cwd", "env", "tty", "winsize", "fence",
    ])?;
    p.texts("argv")?;
    let anchor = anchor_of(session, p)?;
    let request = p.without(&["anchor"]);
    let opened = Arc::clone(&anchor);
    let exchange = blocking(move || {
        opened
            .client
            .start_exec(request)
            .map_err(|e| opened.fault(&e))
    })
    .await?;
    let (named, sub) = (
        session.controller.next("exec"),
        session.controller.next("sub"),
    );
    let flow = bridge(
        session,
        anchor,
        exchange,
        Kind::Exec,
        p.text("anchor")?,
        &sub,
    );
    locked(&session.execs).insert(named.clone(), flow);
    Ok(serde_json::json!({"exec": named, "sub": sub}))
}

/// `tunnel.open {anchor, host, port}` -> `{tunnel, sub}`.
pub async fn tunnel(session: &Arc<Session>, p: &Params) -> Result<Value, Fault> {
    p.only(&["anchor", "host", "port"])?;
    let host = p.text("host")?;
    let port = u16::try_from(p.int("port")?)
        .map_err(|_| Fault::params("tunnel.open takes port as a port."))?;
    let anchor = anchor_of(session, p)?;
    let opened = Arc::clone(&anchor);
    let exchange = blocking(move || {
        opened
            .client
            .open_tunnel(&host, port)
            .map_err(|e| opened.fault(&e))
    })
    .await?;
    let (named, sub) = (
        session.controller.next("tunnel"),
        session.controller.next("sub"),
    );
    let flow = bridge(
        session,
        anchor,
        exchange,
        Kind::Tunnel,
        p.text("anchor")?,
        &sub,
    );
    locked(&session.tunnels).insert(named.clone(), flow);
    Ok(serde_json::json!({"tunnel": named, "sub": sub}))
}

/// `exec.stdin|signal|resize|hold` and `tunnel.send`, carried out in the order sent.
pub fn control(session: &Session, p: &Params) -> Result<Value, Fault> {
    let (key, table) = if p.method == "tunnel.send" {
        ("tunnel", &session.tunnels)
    } else {
        ("exec", &session.execs)
    };
    let control = match p.method.as_str() {
        "exec.stdin" | "tunnel.send" => {
            p.only(&[key, "data", "eof"])?;
            let data = p.opt_bytes("data")?.unwrap_or_default();
            let eof = p.opt_bool("eof")?.unwrap_or(false);
            let mut sent = Vec::new();
            if !data.is_empty() {
                sent.push(Control::Data(data));
            }
            if eof {
                sent.push(Control::Eof);
            }
            sent
        }
        "exec.signal" => {
            p.only(&[key, "sig"])?;
            vec![Control::Signal(p.signal("sig")?)]
        }
        "exec.resize" => {
            p.only(&[key, "rows", "cols"])?;
            vec![Control::Resize(p.int("rows")?, p.int("cols")?)]
        }
        _ => {
            p.only(&[key, "held"])?;
            let held = p
                .opt_bool("held")?
                .ok_or_else(|| Fault::params("exec.hold needs held."))?;
            vec![Control::Hold(held)]
        }
    };
    let named = p.text(key)?;
    let flow = locked(table)
        .get(&named)
        .cloned()
        .ok_or_else(|| Fault::missing(format!("There is no {key} {named}.")))?;
    for one in control {
        let _ = flow.control.send(one);
    }
    Ok(Value::Object(Map::new()))
}

#[derive(Clone, Copy, PartialEq)]
enum Kind {
    Exec,
    Tunnel,
}

/// Starts the two threads that carry a command or tunnel: one handing on what the session
/// sends, one sending the session what comes back.
fn bridge(
    session: &Arc<Session>,
    anchor: Arc<Anchor>,
    mut exchange: Exchange,
    kind: Kind,
    anchor_name: String,
    sub: &str,
) -> Arc<Flow> {
    let (control, controls) = mpsc::channel();
    let events = std::mem::replace(&mut exchange.events, mpsc::channel().1);
    let (to, sub_name) = (Arc::clone(session), sub.to_owned());
    std::thread::spawn(move || deliver(&to, &events, kind, &sub_name));
    std::thread::spawn(move || hand_on(&anchor, &exchange, &controls, kind));
    Arc::new(Flow {
        control,
        anchor: anchor_name,
    })
}

/// Hands on what the session sends, until the flow is forgotten.
fn hand_on(anchor: &Anchor, exchange: &Exchange, controls: &Receiver<Control>, kind: Kind) {
    let data = if kind == Kind::Exec {
        Stream::Stdin
    } else {
        Stream::Data
    };
    for control in controls {
        let sent = match control {
            Control::Data(bytes) => exchange.send(data, &bytes),
            Control::Eof => exchange.end(data),
            Control::Signal(signal) => exchange.signal(signal),
            Control::Resize(rows, cols) => anchor
                .client
                .call(
                    Op::Resize,
                    crate::meta! {"target" => exchange.id, "rows" => rows, "cols" => cols},
                )
                .map(drop),
            Control::Hold(held) => anchor
                .client
                .call(
                    Op::Hold,
                    crate::meta! {"target" => exchange.id, "held" => held},
                )
                .map(drop),
        };
        if let Err(error) = sent {
            tracing::debug!("cannot hand on to the anchor: {error}");
        }
    }
}

/// Sends the session what comes back, ending with `exec.exited` or a closing `tunnel.data`.
fn deliver(session: &Session, events: &Receiver<Event>, kind: Kind, sub: &str) {
    let mut ended = false;
    for event in events {
        match (event, kind) {
            (Event::Chunk(stream, bytes), Kind::Exec) => session.notify(
                "exec.output",
                serde_json::json!({"sub": sub, "stream": stream as u8, "data": b64(&bytes)}),
            ),
            (Event::Chunk(_, bytes), Kind::Tunnel) => session.notify(
                "tunnel.data",
                serde_json::json!({"sub": sub, "data": b64(&bytes)}),
            ),
            (Event::End(_), Kind::Exec) => {}
            (Event::End(_), Kind::Tunnel) => {
                if !ended {
                    ended = true;
                    session.notify(
                        "tunnel.data",
                        serde_json::json!({"sub": sub, "data": "", "eof": true}),
                    );
                }
            }
            (Event::Done(outcome), _) => {
                // Kept, as the session's, until it or its anchor closes: what is sent to it
                // now is answered and goes nowhere.
                if kind == Kind::Exec {
                    let mut said = match &outcome {
                        Ok(meta) => meta.clone(),
                        Err(error) => failed(error),
                    };
                    said.insert("sub".into(), Value::from(sub));
                    session.notify("exec.exited", Value::Object(said));
                } else if !ended {
                    session.notify(
                        "tunnel.data",
                        serde_json::json!({"sub": sub, "data": "", "eof": true}),
                    );
                }
                return;
            }
        }
    }
}

fn failed(error: &RemoteError) -> Map<String, Value> {
    let mut said = Map::new();
    said.insert(
        "error".into(),
        serde_json::json!({"errno": error.errno, "strerror": error.strerror}),
    );
    said
}

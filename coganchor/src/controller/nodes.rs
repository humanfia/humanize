//! Anchors on targets: `targets.check`, `anchors.open`, `anchors.close`, and starting the nodes
//! the controller runs.
//!
//! An anchor is shared: one per machine and user, persistent, held apart from whatever started
//! it and ending once idle ([`crate::anchor::daemon`]). The controller reaches it by running
//! `coganchor attach anchor` on its target down the target's road, the binary shipped there
//! first ([`ship::command`]): that starts the anchor where none of this build runs, and is a
//! control channel of its own to it on its standard input and output. Each `anchors.open`, each
//! `targets.check` and each turn is one such channel, with exports, commands, tunnels and edges
//! of its own; ending it (its session closing, the handle closed) ends those and not the anchor.
//! The channels are kept in a pool owned by the controller, by machine and user ([`Pool`]),
//! which keeps the channels to each machine's shared cog the same way ([`Kind::Cog`]): the cog
//! every turn of that harness machine runs on.
//!
//! A `tcp://` target is an anchor already listening there, serving its own exports, reached
//! inside TLS-PSK under its secret. A `slurm://` target still gets an anchor of its own per
//! channel, `coganchor anchor --control stdio`: a job step's processes end with the step, so an
//! anchor one step started could not outlive it for another.

use std::collections::HashMap;
use std::ffi::OsString;
use std::sync::{Arc, Mutex, Weak};

use serde_json::{Map, Value, json};

use super::link::{Node, Reach};
use super::proxy::Anchor;
use super::server::{Fault, Params, Session, blocking, locked};
pub use crate::node::attach::Kind;
use crate::transport::{Road, Target, ship};

/// The command line running `coganchor <args>` on `target`, shipped there first.
pub async fn line(target: &Target, args: Vec<OsString>) -> Result<Vec<OsString>, Fault> {
    let mut words: Vec<OsString> = Vec::new();
    if !crate::transport::road::shared() {
        words.push("--no-ssh-reuse".into());
    }
    words.extend(args);
    let target = target.clone();
    blocking(move || {
        ship::command(&Road::to(&target), &words).map_err(|e| {
            Fault::unreachable(format!(
                "{} cannot be reached from here: cannot put coganchor there: {e}",
                target.describe()
            ))
        })
    })
    .await
}

/// The control channels this controller holds to shared anchors and cogs, by the kind of node
/// and the machine and user they reach (a target's spelling names both): the first channel to
/// a node is opened alone, so that one node is started there rather than several racing for its
/// socket, and the rest after it, side by side.
#[derive(Default)]
pub struct Pool {
    machines: Mutex<HashMap<String, Arc<Pooled>>>,
}

/// One node's channels.
#[derive(Default)]
struct Pooled {
    /// Held while a channel is opened to a machine none is open to.
    first: tokio::sync::Mutex<()>,
    channels: Mutex<Vec<Weak<Node>>>,
}

impl Pooled {
    fn open(&self) -> usize {
        let mut channels = locked(&self.channels);
        channels.retain(|node| node.upgrade().is_some_and(|node| !node.is_ended()));
        channels.len()
    }
}

/// The controller's pool.
pub fn pool() -> &'static Pool {
    static POOL: std::sync::OnceLock<Pool> = std::sync::OnceLock::new();
    POOL.get_or_init(Pool::default)
}

impl Pool {
    /// Opens one more control channel to the shared node of `kind` on `target`, starting it if
    /// need be.
    pub async fn attach(&self, kind: Kind, target: &Target) -> Result<Arc<Node>, Fault> {
        let spelled = target.describe();
        let pooled = Arc::clone(
            locked(&self.machines)
                .entry(format!("{} {spelled}", kind.name()))
                .or_default(),
        );
        let first = if pooled.open() == 0 {
            Some(pooled.first.lock().await)
        } else {
            None
        };
        let args = ["attach", kind.name()].map(OsString::from).to_vec();
        let reach = Reach::Started {
            argv: line(target, args).await?,
            cwd: None,
            env: None,
        };
        let node = Node::open(spelled, target.scheme == "local", reach).await?;
        locked(&pooled.channels).push(Arc::downgrade(&node));
        drop(first);
        Ok(node)
    }

    /// How many channels are open to the shared node of `kind` on `target`.
    pub fn open(&self, kind: Kind, target: &Target) -> usize {
        locked(&self.machines)
            .get(&format!("{} {}", kind.name(), target.describe()))
            .map_or(0, |pooled| pooled.open())
    }
}

/// Opens a control channel to the anchor on `target` serving `exports` (`[{virtual, real}]`)
/// on it: the shared one ([`Pool::attach`]), one of its own on a `slurm://` target, or the one
/// listening at a `tcp://` target with the secret `token`; and configures it.
pub async fn start_anchor(
    target: &Target,
    exports: Vec<Value>,
    token: Option<String>,
    ice_servers: &[Value],
) -> Result<Arc<Node>, Fault> {
    let spelled = target.describe();
    let local = target.scheme == "local";
    let node = match target.scheme.as_str() {
        "tcp" => {
            let reach = Reach::Dialled {
                host: target.host.clone(),
                port: target.port.unwrap_or(0),
                secret: token.unwrap_or_default(),
            };
            Node::open(spelled, local, reach).await?
        }
        "slurm" => {
            let args = ["anchor", "--control", "stdio"]
                .map(OsString::from)
                .to_vec();
            let reach = Reach::Started {
                argv: line(target, args).await?,
                cwd: None,
                env: None,
            };
            Node::open(spelled, local, reach).await?
        }
        _ => pool().attach(Kind::Anchor, target).await?,
    };
    let mut configure = Map::new();
    configure.insert("ice_servers".into(), json!(ice_servers));
    if target.scheme != "tcp" && !exports.is_empty() {
        configure.insert("exports".into(), Value::Array(exports));
    }
    node.configure(Some("anchor"), configure).await?;
    Ok(node)
}

/// `targets.check {target, exports?, token?}` -> `{hostname, platform, pid, exports, fence}`,
/// over a channel of its own to the target's anchor, ended once answered.
pub async fn check(session: &Arc<Session>, p: &Params) -> Result<Value, Fault> {
    p.only(&["target", "exports", "token"])?;
    let target = parsed(p)?;
    let token = token(p, &target)?;
    let exports = exports(p)?;
    let ice = session.controller.ice_servers().to_vec();
    let node = start_anchor(&target, exports, token, &ice).await?;
    // Asked again now that it serves the exports: the first hello answered before it did.
    let hello = node
        .call(
            "node.hello",
            json!({"protocol": crate::node::control::PROTOCOL}),
        )
        .await;
    node.end();
    let hello = hello?;
    let mut said = Map::new();
    for key in ["hostname", "platform", "pid", "exports", "fence"] {
        said.insert(key.into(), hello.get(key).cloned().unwrap_or(Value::Null));
    }
    Ok(Value::Object(said))
}

/// `anchors.open {target, exports, token?}` -> `{anchor}`: a control channel of the session's
/// own to the target's anchor.
pub async fn open(session: &Arc<Session>, p: &Params) -> Result<Value, Fault> {
    p.only(&["target", "exports", "token"])?;
    let target = parsed(p)?;
    let token = token(p, &target)?;
    if p.get("exports").is_none() {
        return Err(Fault::params("anchors.open needs exports."));
    }
    let exports = exports(p)?;
    if target.scheme == "tcp" && !exports.is_empty() {
        return Err(Fault::refused(
            "An anchor listening at a tcp:// target serves its own exports: give [].",
        ));
    }
    let ice = session.controller.ice_servers().to_vec();
    let node = start_anchor(&target, exports, token, &ice).await?;
    let named = session.controller.next("anchor");
    locked(&session.anchors).insert(named.clone(), Arc::new(Anchor { node }));
    if session.is_closed() {
        // The session ended while the channel was being opened: so does the channel.
        if let Some(anchor) = locked(&session.anchors).remove(&named) {
            anchor.node.end();
        }
    }
    Ok(json!({"anchor": named}))
}

/// `anchors.close {anchor}`: the handle, its commands and tunnels, and its channel to the anchor
/// (which, shared, ends by itself once idle).
pub async fn close(session: &Arc<Session>, p: &Params) -> Result<Value, Fault> {
    p.only(&["anchor"])?;
    let named = p.text("anchor")?;
    let anchor = locked(&session.anchors)
        .remove(&named)
        .ok_or_else(|| Fault::missing(format!("There is no anchor {named}.")))?;
    locked(&session.execs).retain(|_, flow| flow.anchor != named);
    locked(&session.tunnels).retain(|_, flow| flow.anchor != named);
    anchor.node.end();
    Ok(Value::Object(Map::new()))
}

fn parsed(p: &Params) -> Result<Target, Fault> {
    Target::parse(&p.text("target")?).map_err(Fault::refused)
}

/// `token`, which a `tcp://` target needs.
fn token(p: &Params, target: &Target) -> Result<Option<String>, Fault> {
    let token = p.opt_text("token")?;
    if target.scheme == "tcp" && token.is_none() {
        return Err(Fault::params(format!(
            "{} needs token for a tcp:// target.",
            p.method
        )));
    }
    Ok(token)
}

/// `exports`, each `{virtual, real}`; none where absent.
fn exports(p: &Params) -> Result<Vec<Value>, Fault> {
    let wrong = || {
        Fault::params(format!(
            "{} takes exports as an array of {{virtual, real}}.",
            p.method
        ))
    };
    let Some(items) = p.get("exports") else {
        return Ok(Vec::new());
    };
    let items = items.as_array().ok_or_else(wrong)?;
    for item in items {
        let export = item.as_object().ok_or_else(wrong)?;
        let texts = ["virtual", "real"]
            .iter()
            .all(|key| export.get(*key).is_some_and(Value::is_string));
        if !texts || export.len() != 2 {
            return Err(wrong());
        }
    }
    Ok(items.clone())
}

//! Anchors on targets: `targets.check`, `anchors.open`, `anchors.close`, and the control
//! channels the controller keeps to the nodes it runs.
//!
//! An anchor is shared: one per machine and user, persistent, held apart from whatever started
//! it and ending once idle ([`crate::anchor::daemon`]). The controller reaches it by running
//! `coganchor attach anchor` on its target down the target's road, the binary shipped there
//! first ([`ship::command`]): that starts the anchor where none of this build runs, and is a
//! control channel of its own to it on its standard input and output. The controller keeps one
//! such channel to each shared anchor, and one to each machine's shared cog ([`Kind::Cog`]), in
//! its [`Pool`]: opened by the first turn or session that needs it, every later one lent the
//! same ([`Held`]), and ended once none has held it for the controller's idle time. Each
//! `anchors.open`, each `targets.check` and each turn is a scope on its anchor's channel
//! ([`Scoped`], `scope.open`), with exports, commands and tunnels of its own; closing it closes
//! those and nothing else the channel carries. A channel that ends under them fails every turn
//! and session on it, and the next to need it opens it again.
//!
//! A `tcp://` target is an anchor already listening there, serving its own exports, reached
//! inside TLS-PSK under its secret: one channel of the pool per target and secret. A `slurm://`
//! target still gets an anchor of its own per turn or session, `coganchor anchor --control
//! stdio`: a job step's processes end with the step, so an anchor one step started could not
//! outlive it for another.

use std::collections::HashMap;
use std::ffi::OsString;
use std::sync::{Arc, Mutex, Weak};
use std::time::Duration;

use serde_json::{Map, Value, json};
use sha2::{Digest, Sha256};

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

/// The control channels this controller keeps to shared anchors and cogs, one to each, by the
/// kind of node and the machine and user it reaches (a target's spelling names both): the
/// channel is opened alone, so that one node is started there rather than several racing for
/// its socket, and lent to every turn and session that needs it.
pub struct Pool {
    machines: Mutex<HashMap<String, Arc<Pooled>>>,
    /// Canonical `(kind, machine_id, uid)` index so distinct target routes resolving to the
    /// same machine and OS user share a single pooled control channel: but `tcp://` ones, each
    /// of which leads to an anchor of its owner's.
    canonical: Mutex<HashMap<(String, String, u64), Arc<Pooled>>>,
    /// How long a channel nothing holds is kept before it is ended.
    keep: Duration,
}

/// One node's place in the pool.
#[derive(Default)]
struct Pooled {
    /// Held while the channel is opened.
    opening: Arc<tokio::sync::Mutex<()>>,
    channel: Mutex<Option<Arc<Channel>>>,
}

/// A control channel, and how many hold it.
pub struct Channel {
    node: Arc<Node>,
    /// How many hold it, and how often it has been lent or let go: a channel let go is ended
    /// only where nothing has been lent it since.
    lent: Mutex<(usize, u64)>,
    /// How long it is kept once nothing holds it: `None` for one ended at once, of no pool's.
    keep: Option<Duration>,
    pooled: Option<Weak<Pooled>>,
}

impl Channel {
    fn lend(self: &Arc<Self>) -> Held {
        let mut lent = locked(&self.lent);
        lent.0 += 1;
        lent.1 += 1;
        Held {
            channel: Arc::clone(self),
        }
    }

    /// One holder has let go: once none holds it, it is ended, at once or after its keep.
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
        let Some(keep) = self.keep else {
            self.node.end();
            return;
        };
        let channel = Arc::clone(self);
        let ending = async move {
            tokio::time::sleep(keep).await;
            // Under the pool's lock, so that no turn is lent it as it ends.
            let pooled = channel.pooled.as_ref().and_then(Weak::upgrade);
            let _opening = match &pooled {
                Some(pooled) => Some(pooled.opening.lock().await),
                None => None,
            };
            if *locked(&channel.lent) == (0, since) {
                channel.end();
            }
        };
        match tokio::runtime::Handle::try_current() {
            Ok(runtime) => {
                runtime.spawn(ending);
            }
            // Off the runtime (a controller ending): ended where it stands.
            Err(_) => self.end(),
        }
    }

    /// Ends the channel and takes it out of its pool.
    fn end(&self) {
        self.node.end();
        if let Some(pooled) = self.pooled.as_ref().and_then(Weak::upgrade) {
            let mut channel = locked(&pooled.channel);
            if channel
                .as_ref()
                .is_some_and(|now| Arc::ptr_eq(&now.node, &self.node))
            {
                *channel = None;
            }
        }
    }
}

/// A control channel lent to a turn or session, let go once dropped.
pub struct Held {
    channel: Arc<Channel>,
}

impl Held {
    /// A channel of no pool's, ended once nothing holds it.
    pub fn apart(node: Arc<Node>) -> Held {
        Arc::new(Channel {
            node,
            lent: Mutex::new((0, 0)),
            keep: None,
            pooled: None,
        })
        .lend()
    }

    /// The same channel, lent once more.
    pub fn again(&self) -> Held {
        self.channel.lend()
    }

    /// The node it reaches.
    pub fn node(&self) -> &Arc<Node> {
        &self.channel.node
    }

    /// Whether it is a pool's, shared with others and kept a while once nothing holds it.
    pub fn is_shared(&self) -> bool {
        self.channel.keep.is_some()
    }
}

impl std::ops::Deref for Held {
    type Target = Node;

    fn deref(&self) -> &Node {
        &self.channel.node
    }
}

impl Drop for Held {
    fn drop(&mut self) {
        self.channel.release();
    }
}

impl Pool {
    /// A pool keeping a channel nothing holds for `keep`.
    pub fn new(keep: Duration) -> Pool {
        Pool {
            machines: Mutex::default(),
            canonical: Mutex::default(),
            keep,
        }
    }

    /// The channel to the shared node of `kind` on `target`, opened and configured with
    /// `ice_servers`.
    pub async fn attach(
        &self,
        kind: Kind,
        target: &Target,
        ice_servers: &[Value],
    ) -> Result<Held, Fault> {
        let spelled = machine(target);
        let key = format!("{} {spelled}", kind.name());
        self.lent(key, spelled, kind, true, ice_servers, || async {
            let args = if kind == Kind::Node {
                ["attach", "node", "--cap", "work,harness,flow"]
                    .map(OsString::from)
                    .to_vec()
            } else {
                ["attach", kind.name()].map(OsString::from).to_vec()
            };
            Ok(Reach::Started {
                argv: line(target, args).await?,
                cwd: None,
                env: None,
            })
        })
        .await
    }

    /// The channel to the unified node on `target` with explicit `--cap` capabilities.
    pub async fn attach_node(&self, target: &Target, ice_servers: &[Value]) -> Result<Held, Fault> {
        self.attach(Kind::Node, target, ice_servers).await
    }

    /// The channel to the anchor listening at the `tcp://` target `target` under the secret
    /// `token`: that one's own, as it serves what its owner exported and no other does.
    async fn dialled(
        &self,
        target: &Target,
        token: String,
        ice_servers: &[Value],
    ) -> Result<Held, Fault> {
        let keyed = hex::encode(Sha256::digest(token.as_bytes()));
        let spelled = target.describe();
        let key = format!("anchor {spelled} {keyed}");
        self.lent(key, spelled, Kind::Anchor, false, ice_servers, || async {
            Ok(Reach::Dialled {
                host: target.host.clone(),
                port: target.port.unwrap_or(0),
                secret: token,
            })
        })
        .await
    }

    /// The channel the route `key` has, opened by `reach` where it has none. One that `merges`
    /// is shared by every such route to the same machine and user.
    async fn lent<F, R>(
        &self,
        key: String,
        spelled: String,
        kind: Kind,
        merges: bool,
        ice_servers: &[Value],
        reach: F,
    ) -> Result<Held, Fault>
    where
        F: FnOnce() -> R,
        R: Future<Output = Result<Reach, Fault>>,
    {
        let mut pooled = self.place(&key);
        let _opening = loop {
            let opening = Arc::clone(&pooled.opening).lock_owned().await;
            // The route may have been given another place while this waited for that one, which
            // is by now the place of a route to another machine.
            let now = self.place(&key);
            if Arc::ptr_eq(&now, &pooled) {
                break opening;
            }
            pooled = now;
        };
        if let Some(channel) = locked(&pooled.channel).as_ref()
            && !channel.node.is_ended()
        {
            return Ok(channel.lend());
        }
        let local = spelled == "local";
        let node = Node::open(spelled, local, reach().await?).await?;
        let canon_key = identity_of(&node.hello)
            .filter(|_| merges)
            .map(|(mid, uid)| (kind.name().to_owned(), mid, uid));
        // Deduplicate by canonical (kind, machine_id, uid) before configuring: if another route
        // already holds a live pooled channel to the same machine and OS user, merge onto it.
        if let Some(ref canon_key) = canon_key
            && let Some((existing_pooled, held)) = self.find_canonical(canon_key)
        {
            locked(&self.machines).insert(key, existing_pooled);
            node.end();
            return Ok(held);
        }
        let mut said = Map::new();
        said.insert("ice_servers".into(), json!(ice_servers));
        let configured = if kind == Kind::Node {
            said.insert("capabilities".into(), json!(["work", "harness", "flow"]));
            node.configure(None, said).await
        } else {
            node.configure(Some(kind.name()), said).await
        };
        if let Err(fault) = configured {
            node.end();
            return Err(fault);
        }
        if let Some(canon_key) = canon_key {
            let mut canonical = locked(&self.canonical);
            canonical.retain(|_, entry| {
                locked(&entry.channel)
                    .as_ref()
                    .is_some_and(|ch| !ch.node.is_ended())
            });
            let existing = canonical.get(&canon_key).and_then(|existing_pooled| {
                let guard = locked(&existing_pooled.channel);
                let existing_channel = guard.as_ref()?;
                if existing_channel.node.is_ended() {
                    return None;
                }
                Some((existing_channel.lend(), Arc::clone(existing_pooled)))
            });
            if let Some((held, existing_pooled)) = existing {
                drop(canonical);
                locked(&self.machines).insert(key, existing_pooled);
                node.end();
                return Ok(held);
            }
            let pooled = self.own(&key, &pooled);
            let channel = Arc::new(Channel {
                node,
                lent: Mutex::new((0, 0)),
                keep: Some(self.keep),
                pooled: Some(Arc::downgrade(&pooled)),
            });
            *locked(&pooled.channel) = Some(Arc::clone(&channel));
            canonical.insert(canon_key, pooled);
            return Ok(channel.lend());
        }
        let pooled = self.own(&key, &pooled);
        let channel = Arc::new(Channel {
            node,
            lent: Mutex::new((0, 0)),
            keep: Some(self.keep),
            pooled: Some(Arc::downgrade(&pooled)),
        });
        *locked(&pooled.channel) = Some(Arc::clone(&channel));
        Ok(channel.lend())
    }

    /// The place the route `key` has, or one made for it.
    fn place(&self, key: &str) -> Arc<Pooled> {
        let mut machines = locked(&self.machines);
        // A place nothing is opening and no channel is in is let go.
        machines
            .retain(|_, pooled| Arc::strong_count(pooled) > 1 || locked(&pooled.channel).is_some());
        Arc::clone(machines.entry(key.to_owned()).or_default())
    }

    /// The place to keep a channel the route `key` opened: `pooled`, the one it had, where no
    /// other route has it too, and otherwise one of its own. Routes merged as one machine share
    /// a place, and each may lead to another machine by the time it opens a channel again.
    fn own(&self, key: &str, pooled: &Arc<Pooled>) -> Arc<Pooled> {
        let mut machines = locked(&self.machines);
        let shares = |one: &Arc<Pooled>| Arc::ptr_eq(one, pooled);
        let others = machines.iter().any(|(at, one)| at != key && shares(one));
        if !others && machines.get(key).is_some_and(shares) {
            return Arc::clone(pooled);
        }
        let own = Arc::<Pooled>::default();
        machines.insert(key.to_owned(), Arc::clone(&own));
        own
    }

    /// Look up an existing live pooled channel by canonical `(kind, machine_id, uid)`.
    fn find_canonical(&self, canon_key: &(String, String, u64)) -> Option<(Arc<Pooled>, Held)> {
        let mut canonical = locked(&self.canonical);
        canonical.retain(|_, entry| {
            locked(&entry.channel)
                .as_ref()
                .is_some_and(|ch| !ch.node.is_ended())
        });
        let existing_pooled = canonical.get(canon_key)?;
        let existing_channel = locked(&existing_pooled.channel).as_ref()?.clone();
        if existing_channel.node.is_ended() {
            return None;
        }
        Some((Arc::clone(existing_pooled), existing_channel.lend()))
    }

    /// A channel of its own to the shared node of `kind` on `target`, of no pool's: ended once
    /// nothing holds it.
    pub async fn apart(
        &self,
        kind: Kind,
        target: &Target,
        ice_servers: &[Value],
    ) -> Result<Held, Fault> {
        let args = ["attach", kind.name()].map(OsString::from).to_vec();
        let reach = Reach::Started {
            argv: line(target, args).await?,
            cwd: None,
            env: None,
        };
        let node = Node::open(machine(target), target.scheme == "local", reach).await?;
        let held = Held::apart(node);
        let mut said = Map::new();
        said.insert("ice_servers".into(), json!(ice_servers));
        held.configure(Some(kind.name()), said).await?;
        Ok(held)
    }

    /// How many channels are open to the shared node of `kind` the target `target` reaches by
    /// its road (`tcp://` targets are no such): one or none.
    pub fn open(&self, kind: Kind, target: &Target) -> usize {
        let pooled = locked(&self.machines)
            .get(&format!("{} {}", kind.name(), machine(target)))
            .cloned();
        pooled.map_or(0, |pooled| {
            usize::from(
                locked(&pooled.channel)
                    .as_ref()
                    .is_some_and(|channel| !channel.node.is_ended()),
            )
        })
    }
}

/// Extract canonical `(machine_id, uid)` from a node's `node.hello` response.
fn identity_of(hello: &Value) -> Option<(String, u64)> {
    let mid = hello.get("machine_id")?.as_str()?.trim();
    if mid.is_empty() {
        return None;
    }
    let uid = hello.get("uid")?.as_u64()?;
    Some((mid.to_owned(), uid))
}

/// The machine and user `target` reaches, as spelled: `local` for every directory of this
/// machine.
fn machine(target: &Target) -> String {
    if target.scheme == "local" {
        "local".to_owned()
    } else {
        target.describe()
    }
}

/// The channel to the anchor on `target`: the shared one ([`Pool::attach`]), the one
/// listening at a `tcp://` target with the secret `token`, or one of its own on a `slurm://`
/// target.
pub async fn anchor(
    pool: &Pool,
    target: &Target,
    token: Option<String>,
    ice_servers: &[Value],
) -> Result<Held, Fault> {
    match target.scheme.as_str() {
        "tcp" => {
            pool.dialled(target, token.unwrap_or_default(), ice_servers)
                .await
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
            let node = Node::open(target.describe(), false, reach).await?;
            let held = Held::apart(node);
            let mut said = Map::new();
            said.insert("ice_servers".into(), json!(ice_servers));
            held.configure(Some("anchor"), said).await?;
            Ok(held)
        }
        _ => pool.attach(Kind::Anchor, target, ice_servers).await,
    }
}

/// A scope open on an anchor's channel: one turn's or session's exports, commands and tunnels
/// there, closed (and the channel let go) once dropped.
pub struct Scoped {
    anchor: Option<Held>,
    name: String,
    /// The exports it serves, as `scope.open` answered them.
    pub exports: Value,
    /// What the target forecast of a fence it was asked about (`readonly`, `terminals`, `unheld`).
    forecast: Map<String, Value>,
}

impl Scoped {
    /// Opens the scope `name` on `anchor`, serving `exports` (`[{virtual, real}]`); an anchor
    /// at a `tcp://` target serves its own.
    pub async fn open(anchor: Held, name: String, exports: Vec<Value>) -> Result<Scoped, Fault> {
        Self::checking(anchor, name, exports, None).await
    }

    async fn checking(
        anchor: Held,
        name: String,
        exports: Vec<Value>,
        fence: Option<&Value>,
    ) -> Result<Scoped, Fault> {
        let mut params = Map::new();
        params.insert("scope".into(), Value::from(name.clone()));
        if !exports.is_empty() {
            params.insert("exports".into(), Value::Array(exports));
        }
        if let Some(fence) = fence {
            params.insert("fence".into(), fence.clone());
        }
        let said = anchor.call("scope.open", Value::Object(params)).await?;
        let forecast = ["readonly", "terminals", "unheld"]
            .into_iter()
            .filter_map(|key| Some((key.to_owned(), said.get(key)?.clone())))
            .collect();
        Ok(Scoped {
            anchor: Some(anchor),
            name,
            exports: said.get("exports").cloned().unwrap_or(json!([])),
            forecast,
        })
    }

    /// The channel it is open on.
    pub fn anchor(&self) -> &Held {
        self.anchor.as_ref().expect("held until dropped")
    }

    /// Its name, which the calls and edge requests of it give.
    pub fn name(&self) -> &str {
        &self.name
    }
}

impl Drop for Scoped {
    fn drop(&mut self) {
        let Some(anchor) = self.anchor.take() else {
            return;
        };
        let closing = json!({"scope": self.name});
        let close = async move {
            if !anchor.is_ended() {
                let _ = anchor.call("scope.close", closing).await;
            }
            drop(anchor);
        };
        if let Ok(runtime) = tokio::runtime::Handle::try_current() {
            runtime.spawn(close);
        }
    }
}

/// `targets.check`, including any private store costing the first export its write,
/// in a scope of its own on the target's anchor, closed once answered.
pub async fn check(session: &Arc<Session>, p: &Params) -> Result<Value, Fault> {
    p.only(&["target", "exports", "token", "fence"])?;
    let target = parsed(p)?;
    let token = token(p, &target)?;
    let mut exports = exports(p)?;
    if target.scheme == "tcp" {
        // An anchor listening at a tcp:// target serves its own.
        exports.clear();
    }
    let controller = &session.controller;
    let ice = controller.ice_servers().to_vec();
    let anchor = anchor(&controller.pool, &target, token, &ice).await?;
    let hello = anchor.hello.clone();
    let scoped =
        Scoped::checking(anchor, controller.next("check"), exports, p.get("fence")).await?;
    let mut said = Map::new();
    for key in ["hostname", "platform", "pid", "fence", "machine_id", "uid"] {
        said.insert(key.into(), hello.get(key).cloned().unwrap_or(Value::Null));
    }
    said.insert("exports".into(), scoped.exports.clone());
    said.extend(scoped.forecast.clone());
    Ok(Value::Object(said))
}

/// `anchors.open {target, exports, token?}` -> `{anchor, machine_id, uid}`: a scope of the
/// session's own on the target's anchor.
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
    let controller = &session.controller;
    let ice = controller.ice_servers().to_vec();
    let anchor = anchor(&controller.pool, &target, token, &ice).await?;
    let machine_id = anchor
        .hello
        .get("machine_id")
        .cloned()
        .unwrap_or(Value::Null);
    let uid = anchor.hello.get("uid").cloned().unwrap_or(Value::Null);
    let named = controller.next("anchor");
    let scoped = Scoped::open(anchor, named.clone(), exports).await?;
    locked(&session.anchors).insert(named.clone(), Arc::new(Anchor { scoped }));
    if session.is_closed() {
        // The session ended while the scope was being opened: so does the scope.
        locked(&session.anchors).remove(&named);
    }
    Ok(json!({
        "anchor": named,
        "machine_id": machine_id,
        "uid": uid,
    }))
}

/// `anchors.close {anchor}`: the handle, its commands and tunnels, and its scope on the anchor
/// (which, shared, ends by itself once idle).
pub async fn close(session: &Arc<Session>, p: &Params) -> Result<Value, Fault> {
    p.only(&["anchor"])?;
    let named = p.text("anchor")?;
    let anchor = locked(&session.anchors)
        .remove(&named)
        .ok_or_else(|| Fault::missing(format!("There is no anchor {named}.")))?;
    locked(&session.execs).retain(|_, flow| flow.anchor != named);
    locked(&session.tunnels).retain(|_, flow| flow.anchor != named);
    drop(anchor);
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

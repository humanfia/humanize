//! The sessions this daemon serves, each over a pipe of its own.
//!
//! A session is trusted over `daemon.sock`, and is a secret's device over `ingress.sock`. Its
//! first call is `session.hello`; its calls are carried out side by side, but for those naming
//! one `sub`, which go one after another in the order sent. A write that carries `idem` is
//! carried out once per device.

use std::collections::{BTreeMap, BTreeSet, HashMap};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex, MutexGuard, OnceLock, PoisonError, Weak};
use std::time::{Duration, Instant};

use hmz_wire::{Call, Peer, PeerConfig, Serve};
use serde_json::{Value, json};
use tokio::io::{AsyncRead, AsyncWrite};
use tokio::sync::{oneshot, watch};
use tokio_util::sync::CancellationToken;

use crate::api::{Ask, DaemonApp, served};
use crate::going::Going;
use crate::hosts::{Hosted, Subscription};
use crate::rpc::{RpcError, RpcResult, catalog, validate_params};

/// How much may wait to be sent a session before it is too far behind.
const BEHIND: usize = 64 << 20;
const TOO_FAR: &str = "too far behind; attach again";
const TOO_FAR_NOTICES: &str = "too far behind; subscribe again";

/// How long an idempotent write's answer is kept, and how many of one device's are.
const KEPT: Duration = Duration::from_secs(600);
const KEPT_MOST: usize = 1024;

pub(crate) fn lock<T>(held: &Mutex<T>) -> MutexGuard<'_, T> {
    held.lock().unwrap_or_else(PoisonError::into_inner)
}

/// What Ai-chan's conversation may reach, over the scoped link her tools come over.
#[derive(Debug, Clone)]
pub struct Reach {
    pub id: u64,
    pub scope: String,
    pub workspace: Option<String>,
    pub epic: Option<String>,
}

/// Who a session is, as its carrier says.
#[derive(Debug, Clone)]
pub struct Carried {
    /// The secret it came in under, or `local`.
    pub device: String,
    /// The PSK identity of that secret, or "" over a trusted carrier.
    pub identity: String,
    pub reach: Option<Reach>,
}

impl Carried {
    pub fn local() -> Self {
        Self {
            device: "local".to_owned(),
            identity: String::new(),
            reach: None,
        }
    }
}

/// One client's session.
pub struct Session {
    pub device: String,
    pub identity: String,
    pub reach: Option<Reach>,
    app: Weak<DaemonApp>,
    peer: OnceLock<Peer>,
    greeted: AtomicBool,
    /// The client's name and kind, as `session.hello` said them.
    client: OnceLock<(String, String)>,
    pub subs: Mutex<BTreeMap<String, Arc<Subscription>>>,
    pub notices: Mutex<BTreeSet<String>>,
    /// The host whose runner this is, once it said `runners.hello`: what comes over it from
    /// then on is the runner's link, which no method serves.
    pub runner: OnceLock<Arc<Hosted>>,
    count: AtomicU64,
    /// Of each `sub` a call names, when the last one naming it is over.
    lanes: Mutex<HashMap<String, oneshot::Receiver<()>>>,
}

impl Session {
    pub fn trusted(&self) -> bool {
        self.identity.is_empty()
    }

    /// Whether it came in on this daemon's own socket, which only its user reaches.
    pub fn local(&self) -> bool {
        self.trusted() && self.reach.is_none() && self.device == "local"
    }

    pub fn name(&self) -> &str {
        self.client.get().map_or("", |one| &one.0)
    }

    pub fn kind(&self) -> &str {
        self.client.get().map_or("", |one| &one.1)
    }

    /// Keeps who the client says it is.
    pub fn named(&self, name: &str, kind: &str) {
        let _ = self.client.set((name.to_owned(), kind.to_owned()));
    }

    pub fn peer(&self) -> Option<&Peer> {
        self.peer.get()
    }

    pub fn is_closed(&self) -> bool {
        self.peer.get().is_some_and(Peer::is_closed)
    }

    /// A `sub` not given out before on this session.
    pub fn numbered(&self) -> String {
        format!("s{}", self.count.fetch_add(1, Ordering::Relaxed) + 1)
    }

    /// Sends a notification, or drops it where the session has closed.
    pub fn tell(&self, method: &str, params: Value) {
        if let Some(peer) = self.peer.get() {
            let _ = peer.notify(method, params);
        }
    }

    pub fn close(&self) {
        if let Some(peer) = self.peer.get() {
            peer.close();
        }
    }

    /// The epic subscription of a name.
    pub fn subscription(&self, sub: &str) -> Result<Arc<Subscription>, RpcError> {
        let held = lock(&self.subs).get(sub).cloned();
        held.filter(|one| !one.is_gone())
            .ok_or_else(|| RpcError::gone(sub))
    }

    fn refusal(&self, call: &Call) -> Option<RpcError> {
        const HELLO: &str = "session.hello";
        let greeted = self.greeted.load(Ordering::Acquire);
        if !greeted && call.method != HELLO {
            return Some(RpcError::invalid_request(
                "A client says session.hello first.",
            ));
        }
        if greeted && call.method == HELLO {
            return Some(RpcError::invalid_request(
                "This session has already said hello.",
            ));
        }
        let Some(spec) = catalog().methods.get(&call.method) else {
            return Some(RpcError::method_not_found(&call.method));
        };
        if let Err(why) = validate_params(spec, &call.params) {
            return Some(why);
        }
        if self.reach.is_some() && spec.reach_scope == "never" {
            return Some(RpcError::forbidden(format!(
                "{} is out of Ai-chan's reach.",
                call.method
            )));
        }
        if call.method == HELLO {
            self.greeted.store(true, Ordering::Release);
        }
        None
    }

    /// Carries a call out, on a task of its own and behind those naming its `sub`.
    fn carries(self: &Arc<Self>, app: Arc<DaemonApp>, call: Call) {
        if let Some(why) = self.refusal(&call) {
            return call.fail(why.into());
        }
        let Some(does) = served().get(call.method.as_str()).copied() else {
            let why = RpcError::method_not_found(&call.method);
            return call.fail(why.into());
        };
        let apart = call.method == "epic.aside" || call.method.starts_with("env.");
        let lane = call.params.get("sub").and_then(Value::as_str);
        let lane = lane.filter(|_| !apart).map(|sub| {
            let (over, next) = oneshot::channel::<()>();
            let before = lock(&self.lanes).insert(sub.to_owned(), next);
            (sub.to_owned(), before, over)
        });
        let session = self.clone();
        let held = app.sessions.going.hold();
        tokio::spawn(async move {
            let _held = held;
            let over = match lane {
                Some((sub, before, over)) => {
                    if let Some(before) = before {
                        let _ = before.await;
                    }
                    Some((sub, over))
                }
                None => None,
            };
            session.answers(app, does, call).await;
            if let Some((sub, over)) = over {
                // Closed under the lock: the last of a lane takes the lane with it.
                let mut lanes = lock(&session.lanes);
                drop(over);
                if let Some(next) = lanes.get_mut(&sub)
                    && next.try_recv() == Err(oneshot::error::TryRecvError::Closed)
                {
                    lanes.remove(&sub);
                }
            }
        });
    }

    async fn answers(self: &Arc<Self>, app: Arc<DaemonApp>, does: crate::api::Handler, call: Call) {
        let answered = CancellationToken::new();
        let ask = Ask {
            app: app.clone(),
            session: self.clone(),
            method: call.method.clone(),
            params: Value::Object(call.params.clone()),
            cancelled: call.cancelled.clone(),
            answered: answered.clone(),
        };
        let writes = catalog()
            .methods
            .get(&call.method)
            .is_some_and(|one| one.writes);
        let idem = ask.said("idem").filter(|_| writes).map(ToOwned::to_owned);
        // On a task of its own, so that one that panics is answered as a failure is.
        let method = call.method.clone();
        let doing = async move {
            tokio::spawn(does(ask)).await.unwrap_or_else(|why| {
                eprintln!("hmz-daemon: {method} failed: {why}");
                Err(RpcError::internal("the daemon could not carry it out"))
            })
        };
        let outcome = match idem {
            Some(key) => {
                app.sessions
                    .idems
                    .once(&self.device, &key, &call.method, doing)
                    .await
            }
            None => doing.await,
        };
        // Told of what a subscription holds only once its `sub` is known.
        let opens = (call.method == "epic.attach")
            .then(|| {
                outcome.as_ref().ok()?["sub"]
                    .as_str()
                    .map(ToOwned::to_owned)
            })
            .flatten();
        call.settled(outcome.map_err(Into::into));
        answered.cancel();
        if let Some(sub) = opens.and_then(|sub| lock(&self.subs).get(&sub).cloned()) {
            sub.opened();
        }
    }
}

/// What a session's pipe is served by.
struct Served(Arc<Session>);

impl Serve for Served {
    fn serve(&self, call: Call) {
        let session = &self.0;
        if let Some(runner) = session.runner.get() {
            return runner.told(call);
        }
        // Sent only by this end, or, of one never answered, no concern of anybody's.
        if call.id.is_none() {
            return;
        }
        match session.app.upgrade() {
            Some(app) => {
                let _ = session.peer.set(call.peer.clone());
                session.carries(app, call);
            }
            None => call.fail(hmz_wire::Fault::cancelled()),
        }
    }

    fn behind(&self, _peer: &Peer, dropped: Vec<Vec<u8>>) {
        let session = &self.0;
        // One ended for an earlier fall behind, whose end was dropped with the rest, is still
        // followed until its client hears so.
        for line in dropped {
            let Ok(told) = serde_json::from_slice::<Value>(&line) else {
                continue;
            };
            let params = &told["params"];
            let ended = match told["method"].as_str() {
                Some("epic.event") => params["message"]["type"] == "gone",
                Some("notices.event") => params.get("gone").is_some(),
                _ => false,
            };
            if ended {
                session.tell(told["method"].as_str().unwrap_or(""), params.clone());
            }
        }
        let subs: Vec<_> = lock(&session.subs).values().cloned().collect();
        for sub in subs {
            sub.end(TOO_FAR);
        }
        for sub in std::mem::take(&mut *lock(&session.notices)) {
            let gone = json!({"sub": sub, "gone": TOO_FAR_NOTICES});
            session.tell("notices.event", gone);
        }
    }

    fn closed(&self) {
        let session = &self.0;
        let Some(app) = session.app.upgrade() else {
            return;
        };
        app.sessions.forget(session);
        if let Some(runner) = session.runner.get() {
            app.hosts.went(runner);
        }
        let subs: Vec<_> = lock(&session.subs).values().cloned().collect();
        for sub in subs {
            sub.dropped();
        }
    }
}

/// Every session this daemon serves, and the writes its devices made.
pub struct Sessions {
    held: Mutex<Vec<Arc<Session>>>,
    /// Since when nothing has changed, and whether any session was ever served.
    since: Mutex<(Instant, bool)>,
    pub idems: Idems,
    pub going: Going,
}

impl Default for Sessions {
    fn default() -> Self {
        Self {
            held: Mutex::default(),
            since: Mutex::new((Instant::now(), false)),
            idems: Idems::default(),
            going: Going::default(),
        }
    }
}

impl Sessions {
    /// Takes a session on over a pipe, where `admitted` still says so once it is held: so that
    /// a secret revoked meanwhile closes it too.
    pub fn admit<R, W>(
        app: &Arc<DaemonApp>,
        (from, to): (R, W),
        carried: Carried,
        admitted: impl FnOnce() -> bool,
    ) -> Option<Arc<Session>>
    where
        R: AsyncRead + Send + Unpin + 'static,
        W: AsyncWrite + Send + Unpin + 'static,
    {
        let session = Arc::new(Session {
            device: carried.device,
            identity: carried.identity,
            reach: carried.reach,
            app: Arc::downgrade(app),
            peer: OnceLock::new(),
            greeted: AtomicBool::new(false),
            client: OnceLock::new(),
            subs: Mutex::default(),
            notices: Mutex::default(),
            runner: OnceLock::new(),
            count: AtomicU64::new(0),
            lanes: Mutex::default(),
        });
        app.sessions.keep(session.clone());
        if !admitted() {
            app.sessions.forget(&session);
            return None;
        }
        let config = PeerConfig {
            behind: Some(BEHIND),
            ..PeerConfig::SESSION
        };
        let peer = Peer::new(from, to, config, Arc::new(Served(session.clone())));
        let _ = session.peer.set(peer.clone());
        // Let go of between being held and having a pipe to close.
        if !app.sessions.holds(&session) && session.runner.get().is_none() {
            peer.close();
        }
        Some(session)
    }

    fn keep(&self, session: Arc<Session>) {
        lock(&self.held).push(session);
        *lock(&self.since) = (Instant::now(), true);
    }

    fn holds(&self, session: &Arc<Session>) -> bool {
        lock(&self.held).iter().any(|one| Arc::ptr_eq(one, session))
    }

    /// Holds a session no longer: closed, or a runner's link from now on.
    pub fn forget(&self, session: &Arc<Session>) {
        lock(&self.held).retain(|one| !Arc::ptr_eq(one, session));
        lock(&self.since).0 = Instant::now();
    }

    pub fn listed(&self) -> Vec<Arc<Session>> {
        lock(&self.held).clone()
    }

    /// Closes every session of a secret's value rotated or revoked, by that value's identity.
    pub fn rekeyed(&self, identity: &str) {
        let gone = {
            let mut held = lock(&self.held);
            let (gone, kept): (Vec<_>, Vec<_>) = std::mem::take(&mut *held)
                .into_iter()
                .partition(|one| one.identity == identity);
            *held = kept;
            gone
        };
        for one in gone {
            one.close();
        }
    }

    /// For how long nobody has been served, or None while somebody is or a call of one that went
    /// is not over; and whether anybody was.
    pub fn alone(&self) -> (Option<Duration>, bool) {
        let (since, ever) = *lock(&self.since);
        let alone = lock(&self.held).is_empty().then(|| since.elapsed());
        let over = self.going.over();
        (alone.and_then(|alone| Some(alone.min(over?))), ever)
    }
}

type Outcome = watch::Receiver<Option<RpcResult>>;

/// The answers of the writes that carried `idem`, each kept 600 seconds, the latest 1,024 of a
/// device's.
#[derive(Default)]
pub struct Idems(Mutex<HashMap<String, Vec<Kept>>>);

struct Kept {
    key: String,
    method: String,
    at: Instant,
    outcome: Outcome,
}

impl Idems {
    /// Carries a write out once per device and key; each repeat is answered as the first was,
    /// waiting for it where it is still going.
    pub async fn once(
        &self,
        device: &str,
        key: &str,
        method: &str,
        doing: impl Future<Output = RpcResult>,
    ) -> RpcResult {
        let (settles, mut outcome) = {
            let mut kept = lock(&self.0);
            let kept = kept.entry(device.to_owned()).or_default();
            kept.retain(|one| one.at.elapsed() <= KEPT);
            if let Some(one) = kept.iter().find(|one| one.key == key) {
                if one.method != method {
                    let why = "That idem key was used for another method.";
                    return Err(RpcError::conflict(why));
                }
                (None, one.outcome.clone())
            } else {
                let (settles, outcome) = watch::channel(None);
                kept.push(Kept {
                    key: key.to_owned(),
                    method: method.to_owned(),
                    at: Instant::now(),
                    outcome: outcome.clone(),
                });
                if kept.len() > KEPT_MOST {
                    kept.remove(0);
                }
                (Some(settles), outcome)
            }
        };
        if let Some(settles) = settles {
            let said = doing.await;
            let _ = settles.send(Some(said.clone()));
            return said;
        }
        match outcome.wait_for(Option::is_some).await {
            Ok(said) => said.clone().expect("waited for"),
            Err(_) => Err(RpcError::internal("the first call of it was given up")),
        }
    }
}

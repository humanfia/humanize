//! The sessions this daemon serves, each over a pipe of its own.
//!
//! A session is trusted over `daemon.sock`, and is a secret's device over `ingress.sock`. Its
//! first call is `session.hello`; its calls are carried out side by side, but for those naming
//! one `sub`, which go one after another in the order sent. A write that carries `idem` is
//! carried out once per device.

#[cfg(test)]
mod closing;
mod greeting;
mod idems;
mod lanes;

use std::collections::BTreeMap;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex, MutexGuard, OnceLock, PoisonError, Weak};
use std::time::Duration;

use crate::wire::{Call, Peer, PeerConfig, Serve};
use serde_json::{Value, json};
use tokio::io::{AsyncRead, AsyncWrite};
use tokio::sync::{Notify, Semaphore};
use tokio::task::JoinError;
use tokio::time::Instant;
use tokio_util::sync::CancellationToken;

use crate::aichan::reach::{Held as Reaching, Reach};
use crate::api::{Ask, DaemonApp, Handler, served};
use crate::going::Going;
use crate::hosts::{Hosted, Subscription};
use crate::lifecycle::logs;
use crate::rpc::{RpcError, RpcResult, catalog, validate_params};
use greeting::{Greeting, Hello};
use idems::Idems;
use lanes::Lanes;

/// How much may wait to be sent a session before it is too far behind.
const BEHIND: usize = 64 << 20;
/// How much of what it was answered may wait to be sent a session while more is read of it.
const UNREAD: usize = 4 << 20;
const HELLO: &str = "session.hello";
const TOO_FAR: &str = "too far behind; attach again";
const TOO_FAR_NOTICES: &str = "too far behind; subscribe again";

/// How long an `idem` may be, in characters.
const IDEM_MOST: usize = 64;

/// How many threads that may wait for a disk one session's calls hold at once: an eighth of the
/// 512 there are for the whole daemon, and more than any client of its own has use for.
const SHARE_MOST: usize = 64;

tokio::task_local! {
    /// The places among those threads of the session whose call is being carried out.
    static SHARE: Arc<Semaphore>;
}

/// Does what may wait for a disk on a thread that may. For a call of a session it first waits for
/// one of that session's own places: past them a call is slower, and is not refused.
///
/// `does` may not wait for what another `aside` of the same session is still to do: with every
/// place held by one that waits so, none of them would end.
pub async fn aside<T: Send + 'static>(
    does: impl FnOnce() -> T + Send + 'static,
) -> Result<T, JoinError> {
    let place = match SHARE.try_with(Arc::clone) {
        Ok(share) => Some(share.acquire_owned().await.expect("never closed")),
        Err(_) => None,
    };
    let held = move || {
        // Held for as long as the thread is, whether or not the call is still waited for.
        let _place = place;
        does()
    };
    tokio::task::spawn_blocking(held).await
}

pub(crate) fn lock<T>(held: &Mutex<T>) -> MutexGuard<'_, T> {
    held.lock().unwrap_or_else(PoisonError::into_inner)
}

/// Who a session is, as its carrier says.
#[derive(Debug, Clone)]
pub struct Carried {
    /// The secret it came in under, or `local`.
    pub device: String,
    /// The PSK identity of that secret, or "" over a trusted carrier.
    pub identity: String,
    /// What Ai-chan's conversation may reach, over the scoped link her tools come over.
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
    /// Whether it was closed from here, which may be before it has a pipe.
    closed: Mutex<bool>,
    greeting: Greeting,
    /// The client's name and kind, as `session.hello` said them.
    client: OnceLock<(String, String)>,
    pub subs: Mutex<BTreeMap<String, Arc<Subscription>>>,
    /// Its subscriptions to notices, each beside what is told once its client knows its `sub`,
    /// and as it ends.
    pub notices: Mutex<BTreeMap<String, Arc<Notify>>>,
    /// The host whose runner this is, once it said `runners.hello`: what comes over it from
    /// then on is the runner's link, which no method serves.
    pub runner: OnceLock<Arc<Hosted>>,
    count: AtomicU64,
    lanes: Lanes,
    /// Its places among the threads that may wait for a disk.
    share: Arc<Semaphore>,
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

    /// How often it fell behind, for [`Self::tell_since`].
    pub fn falls(&self) -> u64 {
        self.peer.get().map_or(0, Peer::falls)
    }

    /// Sends a notification of a subscription, or drops it where it fell behind since there were
    /// so many [`Self::falls`]: the end of the subscription is all that is still to be told of it.
    pub fn tell_since(&self, falls: u64, method: &str, params: Value) {
        if let Some(peer) = self.peer.get() {
            let _ = peer.notify_since(falls, method, params);
        }
    }

    /// Whether this daemon goes, and ends every session with it.
    pub fn is_abandoned(&self) -> bool {
        let app = self.app.upgrade();
        app.is_none_or(|app| app.sessions.is_closed())
    }

    /// Closes it, from when on it is served no call: one still being admitted too.
    pub fn close(&self) {
        *lock(&self.closed) = true;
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

    fn refusal(&self, call: &Call, hello: Hello) -> Option<RpcError> {
        if call.method != HELLO && hello != Hello::Admitted {
            return Some(RpcError::invalid_request(
                "A client says session.hello first.",
            ));
        }
        if call.method == HELLO && hello != Hello::Unsaid {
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
        if !call.exact {
            // There is no telling it from the float nearest to it.
            let (least, most) = (i64::MIN, u64::MAX);
            let why = format!(
                "{} takes no whole number past {least} or {most}.",
                call.method
            );
            return Some(match spec.refuses {
                true => RpcError::bad_request(why),
                false => RpcError::invalid_params(why),
            });
        }
        let idem = call.params.get("idem").and_then(Value::as_str);
        if idem.is_some_and(|key| !(1..=IDEM_MOST).contains(&key.chars().count())) {
            return Some(RpcError::invalid_params(format!(
                "{} takes idem as 1 to {IDEM_MOST} characters.",
                call.method
            )));
        }
        None
    }

    /// Carries a call out, on a task of its own and behind those naming its `sub`.
    fn carries(self: &Arc<Self>, app: Arc<DaemonApp>, call: Call, hello: Hello) {
        if let Some(why) = self.refusal(&call, hello) {
            return call.fail(why.into());
        }
        let Some(does) = served().get(call.method.as_str()).copied() else {
            let why = RpcError::method_not_found(&call.method);
            return call.fail(why.into());
        };
        if call.method == HELLO {
            return self.greets(app, does, call);
        }
        let apart = call.method == "epic.aside" || call.method.starts_with("env.");
        let sub = call.params.get("sub").and_then(Value::as_str);
        let mut lane = sub.filter(|_| !apart).map(|sub| self.lanes.enter(sub));
        let session = self.clone();
        let held = app.part::<Going>().hold();
        tokio::spawn(async move {
            let _held = held;
            let cancelled = call.cancelled.clone();
            let mut call = Some(call);
            if let Some(lane) = &mut lane {
                tokio::select! {
                    biased;
                    () = lane.comes() => {}
                    () = cancelled.cancelled() => {
                        given_up(call.take());
                        // Those behind it still go after those before it.
                        lane.comes().await;
                    }
                }
            }
            if cancelled.is_cancelled() {
                given_up(call.take());
            }
            if let Some(call) = call {
                session.answers(app, does, call).await;
            }
            if let Some(lane) = lane {
                session.lanes.leave(lane);
            }
        });
    }

    /// Answers a hello, whether or not it is given up, and then carries out or refuses what was
    /// sent behind it.
    fn greets(self: &Arc<Self>, app: Arc<DaemonApp>, does: Handler, call: Call) {
        self.greeting.begins();
        let session = self.clone();
        tokio::spawn(async move {
            let hello = if session.answers(app.clone(), does, call).await {
                Hello::Admitted
            } else {
                Hello::Refused
            };
            while let Some(behind) = session.greeting.ends(hello) {
                for call in behind {
                    session.carries(app.clone(), call, hello);
                }
            }
        });
    }

    /// Carries a call out and answers it: whether it was carried out, rather than refused.
    async fn answers(self: &Arc<Self>, app: Arc<DaemonApp>, does: Handler, call: Call) -> bool {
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
        let share = self.share.clone();
        let doing = async move {
            let doing = SHARE.scope(share, does(ask));
            tokio::spawn(doing).await.unwrap_or_else(|why| {
                logs(format_args!("{method} failed: {why}"));
                Err(RpcError::internal("the daemon could not carry it out"))
            })
        };
        let reaching = async {
            // Held to its reach before an answer kept for another session is looked for.
            let reach = Reaching::of(&app, self);
            if let Some(reach) = &reach {
                reach.admits(&call.method, &call.params).await?;
            }
            let said = match idem {
                Some(key) => {
                    let idems = &app.sessions.idems;
                    let held = &call.cancelled;
                    idems
                        .once(&self.device, &key, &call.method, held, doing)
                        .await
                }
                None => doing.await,
            }?;
            Ok(match reach {
                Some(reach) => reach.answered(&call.method, said).await,
                None => said,
            })
        };
        let outcome: RpcResult = reaching.await;
        // Told of what a subscription holds only once its `sub` is known.
        let opens = matches!(call.method.as_str(), "epic.attach" | "notices.subscribe")
            .then(|| {
                outcome.as_ref().ok()?["sub"]
                    .as_str()
                    .map(ToOwned::to_owned)
            })
            .flatten();
        let done = outcome.is_ok();
        call.settled(outcome.map_err(Into::into));
        answered.cancel();
        if let Some(told) = opens
            .as_ref()
            .and_then(|sub| lock(&self.notices).get(sub).cloned())
        {
            told.notify_one();
        }
        if let Some(sub) = opens.and_then(|sub| lock(&self.subs).get(&sub).cloned()) {
            sub.opened();
        }
        done
    }
}

/// Answers a call of which nothing was carried out yet, given up or its session closed.
fn given_up(call: Option<Call>) {
    if let Some(call) = call {
        call.fail(RpcError::cancelled().into());
    }
}

/// What a session's pipe is served by.
struct Served(Arc<Session>);

impl Serve for Served {
    fn serve(&self, call: Call) {
        let session = &self.0;
        if *lock(&session.closed) {
            return call.fail(RpcError::cancelled().into());
        }
        if let Some(runner) = session.runner.get() {
            return match session.app.upgrade() {
                Some(app) if matches!(&*call.method, "rewinding" | "rewound") => {
                    app.hosts.rewinds_for(runner, call);
                }
                _ => runner.told(call),
            };
        }
        // Sent only by this end, or, of one never answered, no concern of anybody's.
        if call.id.is_none() {
            return;
        }
        match session.app.upgrade() {
            Some(app) => {
                let _ = session.peer.set(call.peer.clone());
                if let Some((call, hello)) = session.greeting.meets(call) {
                    session.carries(app, call, hello);
                }
            }
            None => call.fail(RpcError::cancelled().into()),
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
        for (sub, told) in std::mem::take(&mut *lock(&session.notices)) {
            told.notify_one();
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
    /// None once the daemon stops, when no other is taken on.
    held: Mutex<Option<Vec<Arc<Session>>>>,
    /// Since when nothing has changed, and whether any session was ever served.
    since: Mutex<(Instant, bool)>,
    pub idems: Idems,
}

impl Default for Sessions {
    fn default() -> Self {
        Self {
            held: Mutex::new(Some(Vec::new())),
            since: Mutex::new((Instant::now(), false)),
            idems: Idems::default(),
        }
    }
}

impl Sessions {
    /// Takes a session on over a pipe, where `admitted` still says so once it is held: so that
    /// a secret revoked meanwhile closes it too. None where it was closed as it came.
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
            closed: Mutex::default(),
            greeting: Greeting::default(),
            client: OnceLock::new(),
            subs: Mutex::default(),
            notices: Mutex::default(),
            runner: OnceLock::new(),
            count: AtomicU64::new(0),
            lanes: Lanes::default(),
            share: Arc::new(Semaphore::new(SHARE_MOST)),
        });
        if !app.sessions.keep(session.clone()) {
            return None;
        }
        if !admitted() || *lock(&session.closed) {
            app.sessions.forget(&session);
            return None;
        }
        let config = PeerConfig {
            behind: Some(BEHIND),
            unread: Some(UNREAD),
            ..PeerConfig::SESSION
        };
        let peer = Peer::new(from, to, config, Arc::new(Served(session.clone())));
        let _ = session.peer.set(peer.clone());
        // Closed before it had a pipe to close.
        if *lock(&session.closed) {
            peer.close();
            return None;
        }
        Some(session)
    }

    fn keep(&self, session: Arc<Session>) -> bool {
        let mut held = lock(&self.held);
        let Some(held) = &mut *held else {
            return false;
        };
        held.push(session);
        *lock(&self.since) = (Instant::now(), true);
        true
    }

    /// Closes every session, and takes on no other.
    pub fn closes(&self) {
        let gone = lock(&self.held).take();
        for one in gone.into_iter().flatten() {
            one.close();
        }
    }

    pub fn is_closed(&self) -> bool {
        lock(&self.held).is_none()
    }

    /// Holds a session no longer: closed, or a runner's link from now on.
    pub fn forget(&self, session: &Arc<Session>) {
        if let Some(held) = &mut *lock(&self.held) {
            held.retain(|one| !Arc::ptr_eq(one, session));
        }
        lock(&self.since).0 = Instant::now();
    }

    pub fn listed(&self) -> Vec<Arc<Session>> {
        lock(&self.held).clone().unwrap_or_default()
    }

    /// Closes every session of a secret's value rotated or revoked, by that value's identity.
    pub fn rekeyed(&self, identity: &str) {
        let gone: Vec<_> = match &mut *lock(&self.held) {
            Some(held) => held
                .extract_if(.., |one| one.identity == identity)
                .collect(),
            None => return,
        };
        for one in gone {
            one.close();
        }
    }

    /// For how long nobody has been served, or None while somebody is; and whether anybody was.
    pub fn alone(&self) -> (Option<Duration>, bool) {
        let (since, ever) = *lock(&self.since);
        let held = lock(&self.held).as_ref().is_some_and(|one| !one.is_empty());
        let alone = (!held).then(|| since.elapsed());
        (alone, ever)
    }
}

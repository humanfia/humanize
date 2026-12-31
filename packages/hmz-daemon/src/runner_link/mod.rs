//! The link between the daemon and a runner, at the runner's end.
//!
//! A runner dials `daemon.sock`, says `session.hello` with kind `runner` and then
//! `runners.hello`. From then on the connection is no client's session: the daemon calls down it
//! and the runner notifies up it, JSON-RPC 2.0, one message to a line, as everywhere on that
//! socket. No client may send or is sent any of this.
//!
//! The daemon calls:
//!
//! - `attach` `{tag, name, kind, replay, since}`: attaches a frontend. `since` is
//!   `{epoch, seq}` or null; `replay` is whether the kept records are told at all where it is
//!   null. Answered `{client}`, after everything the frontend is told first.
//! - `ask` `{client, said}`: what that frontend asks, `said.do` naming it: the method of `epic.*`
//!   or `env.*` without its `epic.`, beside its parameters but `sub` and `idem`. A `start` says
//!   `attempt` too, where one was reserved.
//! - `chat` `{said}`: what `chat.*` asks, `said.do` naming it without its `chat.`, and `said.by`
//!   who asks.
//! - `env` `{said}`: a `hosts.env.*`, `said.do` naming it.
//! - `env_on` `{env}`: answered `{on}`, the machine an environment listed is on.
//! - `hold` `{hold, on}`: from now on no turn begins on that machine, or on any where `on` is
//!   null, until `hold` is let go of, or is given up after a while. Answered `{working}`, the
//!   `role` and `workdir` of each turn open there already, and `of`, the epic or chat it is of;
//!   which a rewind is asked with as `said.working`. Said again of one that is still going, it is
//!   waited for as long again.
//! - `unhold` `{hold}`: lets go of it.
//! - `detach` `{client}`: lets that frontend go. Answered `{}`.
//! - `status` `{asked?}`: answered the runner's `pid`, `workspace`, `slot`, `started`, `kind` and
//!   `protocol`, and the host's `Status`. Where `asked` is true, each question of `pending` says
//!   when it was asked as `at`, and a chat's host how many turns it has ended as `turns`: neither
//!   is for a client.
//! - `detach_all` `{}`: lets every frontend go. Answered `{let_go}`, how many there were.
//!
//! `ask`, `chat`, `env` and `env_on` are answered `{ok: true, ...}` with the result, or
//! `{ok: false, why, code?, data?}` with what the call is refused with, 409 where no code is said.
//! An error of the link itself says the host has closed. The daemon notifies `close` `{}`: the
//! host closes, and the runner ends.
//!
//! The runner calls `rewinding` `{hold, on}`, as a flow of its is to rewind something on that
//! machine: answered `{working}`, the turns every other host has open there, once each has its
//! turns wait as `hold` has them. It calls that again down each link it dials while the rewind goes
//! on. They wait until the runner calls `rewound` `{hold}`, answered `{}`, which it does until it is
//! heard; or until it has gone. A daemon that knows no `hold` of that name tells every host to let
//! go of it.
//!
//! The runner notifies:
//!
//! - `told` `{tag, message}`: a message for the frontend attached with that tag, in order. `gone`
//!   is its last.
//! - `went`, how it stands as it goes, as `status` says it where it is `asked`: the last thing
//!   said, before the link closes.
//!
//! A link that closes otherwise lets go of every frontend attached down it and leaves the runs
//! going. The runner dials again until a daemon takes it, and what it says then is said afresh:
//! nothing is kept of a link but the records a frontend asks for with `since`. A runner outlives
//! daemons, so that either end may be of another release: a member neither knows is passed over,
//! and what the daemon asks for no older runner carries out is refused by the daemon first, by
//! the `protocol` and `version` of `runners.hello`.

mod told;

use std::path::PathBuf;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};

use crate::wire::peer::CallError;
use crate::wire::{Call, Fault, Peer, PeerConfig, Serve};
use serde_json::{Map, Value, json};
use tokio::io::{AsyncRead, AsyncWrite};
use tokio::net::UnixStream;
use tokio::sync::watch;

use crate::host::{Host, UNATTACHED, answered};
use crate::hosts::CLOSED;
use crate::lifecycle::logs;
use crate::places::reached;
use crate::rpc::PROTOCOL_VERSION;
use crate::server::{Whose, whose};
use told::told;

/// How long the daemon is given to take this runner on.
const DIALING: Duration = Duration::from_secs(10);
/// How long it first waits to dial again a daemon that is not there, and at most.
const REDIALING: Duration = Duration::from_millis(100);
const REDIAL: Duration = Duration::from_secs(1);
/// How long it waits to dial again one that refused it.
const REFUSED: Duration = Duration::from_secs(10);
/// How long, as the runner goes, whoever asked something of its host is still answered: a host that
/// has closed refuses all else at once.
const ANSWERING: Duration = Duration::from_secs(2);
/// How long what it says last may take to go out.
const LEAVING: Duration = Duration::from_secs(5);

/// This end of the link: what the daemon asks of the host, carried out.
pub struct Carrier {
    host: Arc<Host>,
    /// What the runner says of itself.
    own: Value,
    /// Whether a frontend has ever attached.
    ever: AtomicBool,
    /// How many answers are still being given.
    giving: watch::Sender<usize>,
}

/// An answer being given, until this is dropped.
struct Giving(Arc<Carrier>);

impl Giving {
    fn new(carrier: &Arc<Carrier>) -> Self {
        carrier.giving.send_modify(|many| *many += 1);
        Self(carrier.clone())
    }
}

impl Drop for Giving {
    fn drop(&mut self) {
        self.0.giving.send_modify(|many| *many -= 1);
    }
}

impl Carrier {
    pub fn new(host: Arc<Host>, own: Value) -> Arc<Self> {
        Arc::new(Self {
            host,
            own,
            ever: AtomicBool::new(false),
            giving: watch::Sender::new(0),
        })
    }

    /// Whether a frontend has ever attached.
    pub fn was_reached(&self) -> bool {
        self.ever.load(Ordering::Relaxed)
    }

    /// Carries out what is asked over a connection.
    pub fn over(
        self: &Arc<Self>,
        from: impl AsyncRead + Unpin + Send + 'static,
        to: impl AsyncWrite + Unpin + Send + 'static,
    ) -> Peer {
        Peer::new(
            from,
            to,
            PeerConfig::SESSION,
            Arc::new(Carried(self.clone())),
        )
    }

    /// Closes a link for good, the host having closed: once whoever asked something of it has the
    /// answer, he who had it closed among them, and the daemon was told how it stood.
    pub async fn leaves(&self, link: &Peer) {
        let mut giving = self.giving.subscribe();
        let _ = tokio::time::timeout(ANSWERING, giving.wait_for(|many| *many == 0)).await;
        let _ = link.notify("went", self.told_more());
        link.flush_then_close();
        let _ = tokio::time::timeout(LEAVING, link.closed()).await;
    }

    /// How the runner and its host stand.
    pub fn status(&self) -> Value {
        self.with(self.host.status())
    }

    /// What the runner says of itself, with how its host stands.
    fn with(&self, stands: Map<String, Value>) -> Value {
        let mut said = self.own.clone();
        if let Value::Object(said) = &mut said {
            said.extend(stands);
        }
        said
    }

    /// How they stand, with what the daemon alone goes by: when each question was asked, and how
    /// many turns a chat has ended.
    fn told_more(&self) -> Value {
        let (stands, turns) = self.host.stood();
        let mut said = self.with(stands);
        self.host.when_asked(&mut said["pending"]);
        if let Some(turns) = turns {
            said["turns"] = json!(turns);
        }
        said
    }

    fn attach(&self, link: &Peer, said: &Map<String, Value>) -> Result<Value, Fault> {
        let text = |name: &str| said.get(name).and_then(Value::as_str).unwrap_or("");
        let since = said.get("since").filter(|one| one.is_object()).map(|one| {
            let epoch = one["epoch"].as_str().unwrap_or("");
            (epoch.to_owned(), one["seq"].as_u64().unwrap_or(0))
        });
        let kind = Some(text("kind"))
            .filter(|one| !one.is_empty())
            .unwrap_or("sdk");
        let replay = said.get("replay") != Some(&json!(false));
        let (heard, client) = told(link, &self.host, text("tag"));
        let attached = self.host.attach(text("name"), kind, heard, replay, since);
        let attached = attached.ok_or_else(|| Fault::new(409, CLOSED))?;
        let _ = client.set(attached.clone());
        // A link that closed meanwhile has let go already of all it knew of, and maybe not of this.
        if link.is_closed() {
            self.host.loses(&attached);
            return Err(Fault::new(409, CLOSED));
        }
        self.ever.store(true, Ordering::Relaxed);
        Ok(json!({ "client": attached }))
    }

    /// What a `hold` or an `unhold` is answered, or None where it is neither.
    fn holds(&self, call: &Call) -> Option<Result<Value, Fault>> {
        let hold = call.params.get("hold").and_then(Value::as_str);
        let hold = hold.unwrap_or("");
        match call.method.as_str() {
            "hold" => {
                let on = call.params.get("on").cloned().unwrap_or(Value::Null);
                let on = serde_json::from_value(on).map_err(|why| Fault::new(400, why.to_string()));
                Some(on.map(|on| json!({ "working": self.host.holds(hold, on) })))
            }
            "unhold" => {
                self.host.unholds(hold);
                Some(Ok(json!({})))
            }
            _ => None,
        }
    }

    async fn answers(&self, call: &mut Call) -> Result<Value, Fault> {
        let mut said = std::mem::take(&mut call.params);
        let client = said
            .get("client")
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_owned();
        let asked = match said.shift_remove("said") {
            Some(Value::Object(asked)) => asked,
            _ => Map::new(),
        };
        Ok(match call.method.as_str() {
            "attach" => self.attach(&call.peer, &said)?,
            // Whoever asked it has gone with the link.
            "ask" if call.peer.is_closed() => {
                json!({"ok": false, "why": UNATTACHED})
            }
            "ask" => answered(self.host.asked(&client, asked).await),
            "chat" => answered(self.host.chatted(asked).await),
            "env" => answered(self.host.env(asked).await),
            "env_on" => {
                let env = said.get("env").and_then(Value::as_str);
                answered(self.host.env_on(env.unwrap_or("")))
            }
            "detach" => {
                self.host.detach(&client);
                json!({})
            }
            "status" if said.get("asked") == Some(&json!(true)) => self.told_more(),
            "status" => self.status(),
            "detach_all" => json!({"let_go": self.host.detach_all()}),
            does => {
                let why = format!("There is no method {does}.");
                return Err(Fault::new(crate::wire::fault::code::METHOD_NOT_FOUND, why));
            }
        })
    }
}

/// A [`Carrier`] on one link.
struct Carried(Arc<Carrier>);

impl Serve for Carried {
    fn serve(&self, mut call: Call) {
        // Here and now, so that one let go of is never held after.
        if let Some(answer) = self.0.holds(&call) {
            return call.settled(answer);
        }
        let giving = Giving::new(&self.0);
        tokio::spawn(async move {
            let carrier = &giving.0;
            if call.method == "close" {
                return carrier.host.close().await;
            }
            let answer = carrier.answers(&mut call).await;
            call.settled(answer);
        });
    }
}

/// The runner's dialling of the daemon, again and again, a while apart.
pub struct Link {
    sock: PathBuf,
    peer: Option<Peer>,
    next: Instant,
    pause: Duration,
    /// Whether the last dial was refused, which is written down once.
    refused: bool,
}

/// Closed however the runner ends: one that a panic is ending answers nobody.
impl Drop for Link {
    fn drop(&mut self) {
        if let Some(peer) = &self.peer {
            peer.close();
        }
    }
}

impl Link {
    pub fn new(sock: PathBuf) -> Self {
        Self {
            sock,
            peer: None,
            next: Instant::now(),
            pause: REDIALING,
            refused: false,
        }
    }

    /// The link there is, taken from this for what is said last.
    pub fn taken(mut self) -> Option<Peer> {
        self.peer.take()
    }

    /// Dials where there is no link, and waits for the one there is to close. Dropped while it
    /// dials, it gives that dial up.
    pub async fn moves(&mut self, carrier: &Arc<Carrier>) {
        if let Some(peer) = &self.peer {
            peer.closed().await;
            carrier.host.linked(None);
            // That daemon has gone: what it attached goes with it.
            self.peer = None;
            carrier.host.loses_all();
        }
        tokio::time::sleep_until(self.next.into()).await;
        let dialled = tokio::time::timeout(DIALING, self.dials(carrier)).await;
        match dialled.unwrap_or(Err(None)) {
            Ok(peer) => {
                carrier.host.linked(Some(peer.clone()));
                self.peer = Some(peer);
                self.pause = REDIALING;
                self.refused = false;
            }
            // Nobody is there, or none that answers: the runs wait for the next daemon.
            Err(None) => {
                self.next = Instant::now() + self.pause;
                self.pause = (self.pause * 2).min(REDIAL);
            }
            Err(Some(why)) => {
                if !std::mem::replace(&mut self.refused, true) {
                    logs(why);
                }
                self.next = Instant::now() + REFUSED;
            }
        }
    }

    /// Dials once: refused with what to write down, or None where no daemon answered.
    async fn dials(&self, carrier: &Arc<Carrier>) -> Result<Peer, Option<String>> {
        let sock = reached(&self.sock).map_err(|_| None)?;
        let stream = UnixStream::connect(&sock.at).await.map_err(|_| None)?;
        match whose(&stream) {
            Whose::Ours => {}
            // It ended as it was dialled, and the next one is dialled soon.
            Whose::Gone => return Err(None),
            Whose::Others => {
                let why = "the daemon's socket is refused: it is another user's";
                return Err(Some(why.into()));
            }
        }
        let (from, to) = stream.into_split();
        let dialled = Dialled(carrier.over(from, to), carrier, false);
        let hello = json!({
            "protocol": PROTOCOL_VERSION,
            "client": {"name": format!("runner {}", std::process::id()), "kind": "runner"},
        });
        let mut said = Map::new();
        for key in ["workspace", "slot", "pid", "started", "protocol"] {
            said.insert(key.to_owned(), carrier.own[key].clone());
        }
        said.insert("version".to_owned(), json!(env!("CARGO_PKG_VERSION")));
        for (method, params) in [("session.hello", hello), ("runners.hello", json!(said))] {
            dialled
                .0
                .call(method, params)
                .await
                .map_err(|why| match why {
                    CallError::Refused(why) => Some(refusal(&why)),
                    CallError::Unsent | CallError::Closed => None,
                })?;
        }
        Ok(dialled.takes())
    }
}

/// A link not taken on yet, closed where it is not, with whatever was attached by it.
struct Dialled<'a>(Peer, &'a Carrier, bool);

impl Dialled<'_> {
    fn takes(mut self) -> Peer {
        self.2 = true;
        self.0.clone()
    }
}

impl Drop for Dialled<'_> {
    fn drop(&mut self) {
        if !self.2 {
            self.0.close();
            self.1.host.loses_all();
        }
    }
}

fn refusal(why: &Fault) -> String {
    let theirs = why.member("protocol");
    let older = |theirs: &str| {
        let theirs = semver::Version::parse(theirs).ok()?;
        Some(theirs < semver::Version::parse(PROTOCOL_VERSION).ok()?)
    };
    if why.code == crate::wire::fault::code::PROTOCOL_MISMATCH && older(theirs) == Some(true) {
        return format!(
            "The daemon runs an earlier release of hmz (protocol {theirs}) and must be restarted \
             to accept this runner."
        );
    }
    format!("the daemon refused this runner: {why}")
}

#[cfg(test)]
mod tests {
    use std::sync::Mutex;

    use crate::wire::peer::Nothing;

    use super::*;
    use crate::host::Heard;
    use crate::host::tests::{idle, kept};
    use crate::session::lock;

    #[tokio::test]
    async fn nothing_is_attached_to_a_host_that_closed_or_down_a_link_that_did() {
        let held = idle();
        let carrier = Carrier::new(held.host.clone(), json!({"pid": 7}));
        let (theirs, ours) = UnixStream::pair().unwrap();
        let of = |stream: UnixStream, serve: Arc<dyn Serve>| {
            let (from, to) = stream.into_split();
            Peer::new(from, to, PeerConfig::SESSION, serve)
        };
        let daemon = of(theirs, Arc::new(Nothing));
        let link = of(ours, Arc::new(Carried(carrier.clone())));
        let client = json!({"tag": "1", "name": "one", "kind": "cli"});
        let attached = daemon.call("attach", client.clone()).await.unwrap();
        assert!(attached["client"].is_string(), "{attached}");
        held.host.close().await;
        let Err(CallError::Refused(why)) = daemon.call("attach", client.clone()).await else {
            panic!("it attached to a host that has closed");
        };
        assert_eq!((why.code, why.message.as_str()), (409, CLOSED));
        // The link goes on.
        assert_eq!(daemon.call("status", json!({})).await.unwrap()["pid"], 7);

        let held = idle();
        let carrier = Carrier::new(held.host.clone(), json!({}));
        link.close();
        link.closed().await;
        let why = carrier.attach(&link, client.as_object().unwrap());
        assert_eq!(why.unwrap_err().code, 409);
        assert!(!carrier.was_reached());
        assert_eq!(held.host.detach_all(), 0);
    }

    /// REQ-DAEMON-025, REQ-DAEMON-028: an end kept for whoever comes first is not lost with a link
    /// that goes as it attaches somebody, unless somebody else is there who was told of it.
    #[tokio::test]
    async fn an_end_is_kept_from_one_attached_down_a_link_that_closed() {
        let held = kept().await;
        let carrier = Carrier::new(held.host.clone(), json!({}));
        let (_theirs, ours) = UnixStream::pair().unwrap();
        let (from, to) = ours.into_split();
        let link = Peer::new(from, to, PeerConfig::SESSION, Arc::new(Nothing));
        link.close();
        link.closed().await;
        let client = json!({"tag": "1", "name": "one", "kind": "cli"});
        let attaches = || carrier.attach(&link, client.as_object().unwrap());
        for _ in 0..2 {
            assert_eq!(attaches().unwrap_err().code, 409);
            assert!(!held.host.is_idle());
        }
        let told: Arc<Mutex<Vec<Value>>> = Arc::default();
        let hears = told.clone();
        let heard: Heard = Arc::new(move |message| lock(&hears).push(message));
        let next = held.host.attach("two", "cli", heard, true, None).unwrap();
        assert!(lock(&told).iter().any(|one| one["type"] == "ended"));
        assert_eq!(attaches().unwrap_err().code, 409);
        held.host.detach(&next);
        assert!(held.host.is_idle());
    }
}

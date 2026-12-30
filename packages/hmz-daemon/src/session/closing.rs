//! Tests of what is not carried out: the calls of a session closed as it is admitted, one given
//! up before its turn came and one that fails as nobody foresaw; and of a session that is behind.

use std::sync::Arc;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::Duration;

use crate::wire::{Call, Peer, PeerConfig, Serve};
use serde_json::{Value, json};
use tokio::io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader, DuplexStream};

use super::{Carried, Session, Sessions, lock};
use crate::api::{Answering, Ask, DaemonApp, Handler, served};
use crate::places::Places;
use crate::rpc::catalog;
use crate::store::secrets::Secrets;
use crate::watch::notices::Notices;

struct Daemon {
    app: Arc<DaemonApp>,
    _root: tempfile::TempDir,
}

impl Daemon {
    fn new() -> Self {
        let root = tempfile::tempdir().unwrap();
        let app = DaemonApp::new(Places::under(root.path()));
        Self { app, _root: root }
    }

    /// A client let in under a secret's identity, or on the daemon's own socket where that is
    /// empty, having sent a hello and a write already. `meanwhile` comes as it is let in.
    async fn admits(
        &self,
        identity: &str,
        meanwhile: impl FnOnce(),
    ) -> (Option<Arc<Session>>, DuplexStream) {
        let (mut ours, theirs) = tokio::io::duplex(1 << 16);
        let hello = json!({"protocol": "4.16.0", "client": {"name": "x", "kind": "cli"}});
        for (id, method, params) in [
            (1, "session.hello", hello),
            (2, "secrets.generate", json!({"name": "made"})),
        ] {
            let call = json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params});
            ours.write_all(format!("{call}\n").as_bytes())
                .await
                .unwrap();
        }
        let carried = Carried {
            identity: identity.to_owned(),
            ..Carried::local()
        };
        let admitted = || {
            meanwhile();
            true
        };
        let session = Sessions::admit(&self.app, tokio::io::split(theirs), carried, admitted);
        (session, ours)
    }

    /// That a client is closed with nothing answered, and nothing it asked was carried out.
    async fn served_nothing(&self, (session, mut client): (Option<Arc<Session>>, DuplexStream)) {
        let mut said = String::new();
        let reads = client.read_to_string(&mut said);
        let closed = tokio::time::timeout(std::time::Duration::from_secs(5), reads).await;
        assert!(closed.is_ok(), "it is still open");
        assert_eq!(said, "");
        assert!(session.is_none(), "it was taken on");
        assert_eq!(self.app.part::<Secrets>().listed().unwrap(), json!([]));
        assert!(self.app.sessions.listed().is_empty(), "it is still held");
    }
}

/// REQ-DAEMON-023; openrpc.json, `secrets.revoke`: a session being admitted as its secret goes
/// is served no call.
#[tokio::test]
async fn req_daemon_023_a_secret_that_goes_as_its_session_is_admitted() {
    let daemon = Daemon::new();
    let revokes = || daemon.app.sessions.rekeyed("one");
    let client = daemon.admits("one", revokes).await;
    daemon.served_nothing(client).await;
}

/// REQ-DAEMON-015: nor is one being admitted, or that comes later, as the daemon stops.
#[tokio::test]
async fn req_daemon_015_no_session_is_taken_on_as_the_daemon_stops() {
    let daemon = Daemon::new();
    let client = daemon.admits("", || daemon.app.sessions.closes()).await;
    daemon.served_nothing(client).await;
    let client = daemon.admits("", || ()).await;
    daemon.served_nothing(client).await;
}

/// REQ-DAEMON-022: a call waiting behind another of its `sub` is given up there and then, and
/// answered once.
#[tokio::test]
async fn req_daemon_022_a_call_waiting_its_turn_is_given_up() {
    let daemon = Daemon::new();
    let (session, client) = daemon.admits("", || ()).await;
    let mut client = BufReader::new(client);
    let mut said = String::new();
    for _ in 0..2 {
        client.read_line(&mut said).await.unwrap();
    }
    let session = session.unwrap();
    let before = session.lanes.enter("s");
    for line in [
        json!({"jsonrpc": "2.0", "id": 3, "method": "epic.status", "params": {"sub": "s"}}),
        json!({"jsonrpc": "2.0", "method": "session.cancel", "params": {"id": 3}}),
    ] {
        client
            .write_all(format!("{line}\n").as_bytes())
            .await
            .unwrap();
    }
    said.clear();
    let reads = client.read_line(&mut said);
    let answered = tokio::time::timeout(std::time::Duration::from_secs(5), reads).await;
    assert!(answered.is_ok(), "it waited for its turn");
    let said: serde_json::Value = serde_json::from_str(&said).unwrap();
    let why = json!({"code": -32800, "message": "The call was cancelled."});
    assert_eq!((&said["id"], &said["error"]), (&json!(3), &why));
    session.lanes.leave(before);
    let mut more = String::new();
    let reads = client.read_line(&mut more);
    let quiet = std::time::Duration::from_millis(200);
    assert!(tokio::time::timeout(quiet, reads).await.is_err(), "{more}");
}

/// The next message a client is sent.
async fn hears(client: &mut BufReader<DuplexStream>) -> Value {
    let mut said = String::new();
    let reads = client.read_line(&mut said);
    let read = tokio::time::timeout(Duration::from_secs(20), reads).await;
    read.expect("nothing is said").unwrap();
    serde_json::from_str(&said).unwrap()
}

async fn says(client: &mut BufReader<DuplexStream>, id: u64, method: &str, params: Value) {
    let call = json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params});
    let line = format!("{call}\n");
    client.write_all(line.as_bytes()).await.unwrap();
}

/// asyncapi.yaml, JSON-RPC: a question on the side and what is asked of an environment wait for
/// no other call naming their `sub`.
#[tokio::test]
async fn what_is_asked_beside_a_run_waits_for_no_other_call() {
    let daemon = Daemon::new();
    let (session, client) = daemon.admits("", || ()).await;
    let mut client = BufReader::new(client);
    for _ in 0..2 {
        hears(&mut client).await;
    }
    let session = session.unwrap();
    let before = session.lanes.enter("s");
    let mut asked = 0;
    for (name, method) in &catalog().methods {
        if name != "epic.aside" && !name.starts_with("env.") {
            continue;
        }
        let needed = method.params.iter().filter(|one| one.required);
        let given = needed.map(|one| {
            let value = match one.types.first().map(String::as_str) {
                _ if one.name == "sub" => json!("s"),
                Some("integer") => json!(1),
                Some("array") => json!(["x"]),
                _ => json!("x"),
            };
            (one.name.clone(), value)
        });
        says(&mut client, 3, name, given.collect()).await;
        let said = hears(&mut client).await;
        assert_eq!(said["error"]["code"], 410, "{name}: {said}");
        asked += 1;
    }
    assert_eq!(asked, 25);
    session.lanes.leave(before);
}

/// Carries out each call of a session as [`Session::answers`] does, but for `secrets.generate`,
/// which breaks.
struct Breaks {
    app: Arc<DaemonApp>,
    session: Arc<Session>,
}

static BROKE: AtomicUsize = AtomicUsize::new(0);

fn breaks(_: Ask) -> Answering {
    Box::pin(async {
        let broke = BROKE.fetch_add(1, Ordering::Relaxed);
        assert_eq!(broke, usize::MAX, "nobody foresaw this");
        Ok(json!({}))
    })
}

impl Serve for Breaks {
    fn serve(&self, call: Call) {
        let (app, session) = (self.app.clone(), self.session.clone());
        let does: Handler = match call.method.as_str() {
            "secrets.generate" => breaks,
            method => served()[method],
        };
        tokio::spawn(async move { session.answers(app, does, call).await });
    }
}

/// REQ-DAEMON-003; asyncapi.yaml, JSON-RPC: a call that breaks as it is carried out is answered
/// -32603, a repeat of it the same with nothing carried out again, and its session goes on.
#[tokio::test]
async fn req_daemon_003_a_call_that_breaks_is_answered_and_its_session_goes_on() {
    let daemon = Daemon::new();
    let (session, _admitted) = daemon.admits("", || ()).await;
    let serve = Breaks {
        app: daemon.app.clone(),
        session: session.unwrap(),
    };
    let (ours, theirs) = tokio::io::duplex(1 << 16);
    let (from, to) = tokio::io::split(theirs);
    let _peer = Peer::new(from, to, PeerConfig::SESSION, Arc::new(serve));
    let mut client = BufReader::new(ours);
    let made = json!({"name": "phone", "idem": "k"});
    let mut said = Vec::new();
    for id in 1..=2 {
        says(&mut client, id, "secrets.generate", made.clone()).await;
        said.push(hears(&mut client).await["error"].clone());
    }
    assert_eq!(said[0]["code"], -32603, "{said:?}");
    assert_eq!(said[0], said[1]);
    assert_eq!(BROKE.load(Ordering::Relaxed), 1);
    says(&mut client, 3, "hosts.list", json!({})).await;
    let said = hears(&mut client).await;
    assert_eq!(said["id"], 3, "{said}");
    assert!(said.get("result").is_some(), "{said}");
}

/// REQ-DAEMON-020; asyncapi.yaml, `NoticesEvent`: a client that reads too little loses its
/// subscriptions to notices, is told so of each, and may subscribe again.
#[tokio::test]
async fn req_daemon_020_a_client_too_far_behind_is_told_no_more_notices() {
    let daemon = Daemon::new();
    let (session, client) = daemon.admits("", || ()).await;
    let session = session.unwrap();
    let mut client = BufReader::new(client);
    for _ in 0..2 {
        hears(&mut client).await;
    }
    says(&mut client, 3, "notices.subscribe", json!({})).await;
    let sub = hears(&mut client).await["result"]["sub"].clone();
    assert!(sub.is_string());
    let much = "x".repeat(1 << 20);
    for _ in 0..70 {
        session.tell("epic.event", json!({"pad": much}));
    }
    let told = loop {
        let said = hears(&mut client).await;
        if said["method"] == "notices.event" {
            break said["params"].clone();
        }
    };
    let why = "too far behind; subscribe again";
    assert_eq!(told, json!({"sub": sub, "gone": why}));
    says(&mut client, 4, "notices.unsubscribe", json!({"sub": sub})).await;
    assert_eq!(hears(&mut client).await["error"]["code"], 410);
    says(&mut client, 5, "notices.subscribe", json!({})).await;
    assert!(hears(&mut client).await["result"]["sub"].is_string());
}

/// REQ-DAEMON-020; asyncapi.yaml, `NoticesEvent`: a notice made as a client falls behind is sent
/// past none that dropped, which it would never hear of again, asking for those after that one.
#[tokio::test]
async fn req_daemon_020_a_client_behind_is_told_no_notice_past_one_it_missed() {
    let daemon = Daemon::new();
    let (session, client) = daemon.admits("", || ()).await;
    let session = session.unwrap();
    let mut client = BufReader::new(client);
    for _ in 0..2 {
        hears(&mut client).await;
    }
    let notices = daemon.app.part::<Notices>();
    let asks = |questions: &[&str]| {
        let pending = questions
            .iter()
            .map(|one| json!({"question": one, "mode": "ask", "role": "boss", "text": "which?"}));
        let pending: Vec<Value> = pending.collect();
        let status = json!({"state": "running", "epic": "e", "pending": pending, "ended": null});
        notices.look(vec![(("/w".to_owned(), String::new()), status)]);
    };
    asks(&[]);
    says(&mut client, 3, "notices.subscribe", json!({})).await;
    hears(&mut client).await;
    let much = || session.tell("epic.event", json!({"pad": "x".repeat(1 << 20)}));
    much();
    asks(&["q1"]);
    // Until that one waits to be sent.
    for _ in 0..100 {
        tokio::task::yield_now().await;
    }
    asks(&["q1", "q2"]);
    for _ in 0..70 {
        much();
    }
    let mut heard = Vec::new();
    loop {
        let said = hears(&mut client).await;
        if said["method"] == "notices.event" {
            if said["params"].get("gone").is_some() {
                break;
            }
            heard.push(said["params"]["notice"].clone());
        }
    }
    let made = notices.since(0).0;
    assert_eq!(made.len(), 2, "{made:?}");
    assert!(made.starts_with(&heard), "{heard:?} of {made:?}");
}

/// REQ-DAEMON-020; asyncapi.yaml, `NoticesEvent` and `EpicEvent`: what ended a subscription is
/// still told where the client falls behind once more before it read that, beside what this ends.
#[tokio::test]
async fn req_daemon_020_a_client_behind_twice_is_told_of_every_end() {
    let daemon = Daemon::new();
    let (session, client) = daemon.admits("", || ()).await;
    let session = session.unwrap();
    let mut client = BufReader::new(client);
    for _ in 0..2 {
        hears(&mut client).await;
    }
    let until = async |holds: bool| {
        let waits = async {
            while lock(&session.notices).is_empty() == holds {
                tokio::time::sleep(Duration::from_millis(5)).await;
            }
        };
        let waited = tokio::time::timeout(Duration::from_secs(20), waits).await;
        waited.expect("nothing came of it");
    };
    let falls = || {
        let much = "x".repeat(1 << 20);
        for _ in 0..70 {
            session.tell("epic.event", json!({"pad": much}));
        }
    };
    says(&mut client, 3, "notices.subscribe", json!({})).await;
    until(true).await;
    falls();
    until(false).await;
    let gone = json!({"type": "gone", "seq": 1, "why": "over"});
    session.tell("epic.event", json!({"sub": "e", "message": gone}));
    says(&mut client, 4, "notices.subscribe", json!({})).await;
    until(true).await;
    falls();
    until(false).await;
    says(&mut client, 5, "hosts.list", json!({})).await;

    let (mut subs, mut ended) = (Vec::new(), Vec::new());
    loop {
        let said = hears(&mut client).await;
        let params = &said["params"];
        if said["id"] == 5 {
            break;
        } else if said["id"].is_number() {
            subs.push(said["result"]["sub"].clone());
        } else if params.get("gone").is_some() || params["message"]["type"] == "gone" {
            ended.push(params["sub"].clone());
        }
    }
    let [first, second] = &subs[..] else {
        panic!("{subs:?}");
    };
    assert_eq!(ended, [first.clone(), json!("e"), second.clone()]);
}

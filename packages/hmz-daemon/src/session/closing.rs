//! Tests of what is not carried out: the calls of a session closed as it is admitted, and one given
//! up before its turn came; and of what is answered all the same: a call that broke off, and a
//! client that fell behind.

use std::sync::Arc;

use hmz_wire::{Call, Peer, PeerConfig, Serve};
use serde_json::{Value, json};
use tokio::io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader, DuplexStream};

use super::{Carried, Served, Session, Sessions, lock};
use crate::api::{Answering, Ask, DaemonApp, Handler};
use crate::places::Places;
use crate::rpc::RpcError;
use crate::store::secrets::Secrets;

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
        assert_eq!(self.app.part::<Secrets>().listed(), json!([]));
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

/// REQ-DAEMON-022: what asks an epic's environments, or asks aside, waits for no other call of its
/// `sub`.
#[tokio::test]
async fn req_daemon_022_some_calls_of_a_sub_wait_for_no_other() {
    let daemon = Daemon::new();
    let (session, client) = daemon.admits("", || ()).await;
    let mut client = BufReader::new(client);
    let mut said = String::new();
    for _ in 0..2 {
        client.read_line(&mut said).await.unwrap();
    }
    let session = session.unwrap();
    let _before = session.lanes.enter("s");
    for (id, method, params) in [
        (3, "epic.status", json!({"sub": "s"})),
        (4, "epic.aside", json!({"sub": "s"})),
        (5, "env.list", json!({"sub": "s", "env": "e", "path": "."})),
    ] {
        let call = json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params});
        let line = format!("{call}\n");
        client.write_all(line.as_bytes()).await.unwrap();
    }
    let mut answered = Vec::new();
    for _ in 0..2 {
        said.clear();
        let reads = client.read_line(&mut said);
        let read = tokio::time::timeout(std::time::Duration::from_secs(5), reads).await;
        assert!(read.is_ok(), "it waited for its turn");
        let said: Value = serde_json::from_str(&said).unwrap();
        assert_eq!(said["error"]["code"], json!(410), "{said}");
        answered.push(said["id"].as_i64().unwrap());
    }
    answered.sort_unstable();
    assert_eq!(answered, [4, 5]);
}

/// Hands every call on to the test.
struct Handed(tokio::sync::mpsc::UnboundedSender<Call>);

impl Serve for Handed {
    fn serve(&self, call: Call) {
        let _ = self.0.send(call);
    }
}

/// REQ-DAEMON-003: a write that breaks off is answered -32603, and a repeat of it as it was, with
/// nothing carried out; so is one that was refused, with all the refusal said.
#[tokio::test]
async fn req_daemon_003_a_write_that_breaks_off_is_answered_and_kept() {
    fn breaks(_: Ask) -> Answering {
        Box::pin(async { panic!("nobody anticipated this") })
    }
    fn refuses(_: Ask) -> Answering {
        let why = RpcError::with_data(409, "not now", json!({"why": "busy"}));
        Box::pin(async { Err(why) })
    }
    fn carries_out(_: Ask) -> Answering {
        Box::pin(async { Ok(json!("again")) })
    }
    let daemon = Daemon::new();
    let (session, _client) = daemon.admits("", || ()).await;
    let session = session.unwrap();
    let (near, far) = tokio::io::duplex(1 << 16);
    let (calls, mut handed) = tokio::sync::mpsc::unbounded_channel();
    let (from, to) = tokio::io::split(near);
    let _serves = Peer::new(from, to, PeerConfig::SESSION, Arc::new(Handed(calls)));
    let (from, to) = tokio::io::split(far);
    let nothing = Arc::new(hmz_wire::peer::Nothing);
    let asks = Peer::new(from, to, PeerConfig::SESSION, nothing);
    let mut answered = async |key: &str, does: Handler| {
        let said = json!({"name": "made", "idem": key});
        let mut asked = asks.request("secrets.generate", said).unwrap();
        let call = handed.recv().await.unwrap();
        session.answers(daemon.app.clone(), does, call).await;
        asked.wait().await
    };
    let broke = hmz_wire::Fault::new(
        -32603,
        "Something went wrong here: the daemon could not carry it out",
    );
    let broke = Err(hmz_wire::peer::CallError::Refused(broke));
    assert_eq!(answered("one", breaks).await, broke);
    assert_eq!(answered("one", carries_out).await, broke);
    let refused = answered("two", refuses).await;
    match &refused {
        Err(hmz_wire::peer::CallError::Refused(why)) => {
            assert_eq!((why.code, &*why.message), (409, "not now"));
            assert_eq!(why.data, Some(json!({"why": "busy"})));
        }
        said => panic!("it is refused, not {said:?}"),
    }
    assert_eq!(answered("two", carries_out).await, refused);
    assert_eq!(answered("three", carries_out).await, Ok(json!("again")));
}

/// asyncapi.yaml, `epic.event` and `notices.event`: a client too far behind is told that each of
/// its subscriptions ended, and told so again where that was dropped as it fell behind once more.
#[tokio::test]
async fn a_client_that_fell_behind_hears_that_its_subscriptions_ended() {
    let daemon = Daemon::new();
    let (session, client) = daemon.admits("", || ()).await;
    let mut client = BufReader::new(client);
    let mut line = String::new();
    for _ in 0..2 {
        client.read_line(&mut line).await.unwrap();
    }
    let session = session.unwrap();
    let peer = session.peer().unwrap().clone();
    let serves = Served(session.clone());
    let told = |method: &str, params: Value| json!({"method": method, "params": params});
    let ended = |sub: &str| {
        let gone = json!({"type": "gone", "why": "the host went away"});
        told("epic.event", json!({"sub": sub, "message": gone}))
    };
    let live = json!({"sub": "s2", "message": {"type": "live"}});
    let live = told("epic.event", live);
    let notice = told("notices.event", json!({"sub": "s3", "notice": {"n": 1}}));
    let behind = |dropped: &[&Value]| {
        let dropped = dropped.iter().map(|one| one.to_string().into_bytes());
        serves.behind(&peer, dropped.collect());
    };
    let mut hears = async |all: &[&Value]| {
        for one in all {
            line.clear();
            let reads = client.read_line(&mut line);
            let read = tokio::time::timeout(std::time::Duration::from_secs(5), reads).await;
            assert!(read.is_ok(), "{one} is not said");
            let mut said: Value = serde_json::from_str(&line).unwrap();
            said.as_object_mut().unwrap().remove("jsonrpc");
            assert_eq!(said, **one);
        }
    };
    let subscribed = Arc::new(tokio::sync::Notify::new());
    lock(&session.notices).insert("s3".to_owned(), subscribed);
    behind(&[&ended("s1"), &live, &notice]);
    let over = json!({"sub": "s3", "gone": "too far behind; subscribe again"});
    let over = told("notices.event", over);
    hears(&[&ended("s1"), &over]).await;
    assert!(lock(&session.notices).is_empty());
    for _ in 0..2 {
        behind(&[&over, &ended("s1"), &live]);
        hears(&[&over, &ended("s1")]).await;
    }
    session.tell("last", json!({}));
    hears(&[&told("last", json!({}))]).await;
}

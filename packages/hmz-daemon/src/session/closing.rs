//! Tests of what is not carried out: the calls of a session closed as it is admitted, and one given
//! up before its turn came.

use std::sync::Arc;

use serde_json::json;
use tokio::io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader, DuplexStream};

use super::{Carried, Session, Sessions};
use crate::api::DaemonApp;
use crate::places::Places;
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

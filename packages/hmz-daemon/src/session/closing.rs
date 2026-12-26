//! Tests that a session closed as it is admitted is served nothing.

use std::sync::Arc;

use serde_json::json;
use tokio::io::{AsyncReadExt, AsyncWriteExt, DuplexStream};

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

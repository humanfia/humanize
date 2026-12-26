//! Her end of her scoped link: the one session her conversation holds to the daemon, opened as
//! a tool of hers is first called.

use std::path::PathBuf;
use std::sync::Arc;

use hmz_wire::peer::{CallError, Nothing};
use hmz_wire::{Peer, PeerConfig};
use serde_json::{Map, Value, json};
use tokio::net::UnixStream;
use tokio::sync::Mutex;

use super::links::reached;
use crate::rpc::{PROTOCOL_VERSION, catalog};
use crate::seam::Failure;

pub struct Link {
    at: PathBuf,
    /// The workspace of her scope, which a call names where she names none; "" where her scope
    /// is the daemon.
    pub workspace: String,
    held: Mutex<Option<Peer>>,
}

/// What a call is given of what a tool took: all but what says nothing.
pub fn said(params: Value) -> Map<String, Value> {
    let Value::Object(mut params) = params else {
        return Map::new();
    };
    params.retain(|_, one| !one.is_null());
    params
}

fn failed(why: CallError) -> Failure {
    match why {
        CallError::Refused(why) => Failure::new("Refused", why.message),
        why => Failure::new("Refused", format!("{why}, and may have carried this out")),
    }
}

impl Link {
    pub fn new(at: PathBuf, workspace: String) -> Self {
        Self {
            at,
            workspace,
            held: Mutex::default(),
        }
    }

    /// The session, opened where none is.
    async fn opened(&self) -> Result<Peer, Failure> {
        let mut held = self.held.lock().await;
        if let Some(peer) = held.as_ref().filter(|one| !one.is_closed()) {
            return Ok(peer.clone());
        }
        let no = |why: std::io::Error| {
            let why = format!("The daemon cannot be reached: {why}.");
            Failure::new("ConnectionError", why)
        };
        let stream = reached(&self.at, |at| std::os::unix::net::UnixStream::connect(at));
        let stream = stream.map_err(no)?;
        stream.set_nonblocking(true).map_err(no)?;
        let stream = UnixStream::from_std(stream).map_err(no)?;
        let uid = nix::unistd::geteuid().as_raw();
        if stream.peer_cred().map_err(no)?.uid() != uid {
            let why = format!("{} is another user's.", self.at.display());
            return Err(Failure::new("PermissionError", why));
        }
        let (from, to) = stream.into_split();
        let peer = Peer::new(from, to, PeerConfig::SESSION, Arc::new(Nothing));
        let hello = json!({
            "protocol": PROTOCOL_VERSION, "client": {"name": "", "kind": super::KIND},
        });
        peer.call("session.hello", hello).await.map_err(failed)?;
        *held = Some(peer.clone());
        Ok(peer)
    }

    /// Calls one method. The daemon she spoke to may have gone, her host outliving it: the next
    /// one listens on the same link once it has taken her host on.
    pub async fn call(&self, method: &str, params: Map<String, Value>) -> Result<Value, Failure> {
        let params = Value::Object(params);
        let first = self.opened().await?.call(method, params.clone()).await;
        let reads = catalog().methods.get(method).is_some_and(|one| !one.writes);
        match first {
            Err(CallError::Unsent) => {}
            Err(CallError::Closed) if reads => {}
            said => return said.map_err(failed),
        }
        let again = self.opened().await?.call(method, params).await;
        again.map_err(failed)
    }

    /// The workspace a call names: the one given, else her scope's, else none.
    pub fn workspace(&self, given: &Value) -> Value {
        match given.as_str() {
            Some(given) if !given.is_empty() => json!(given),
            _ if self.workspace.is_empty() => Value::Null,
            _ => json!(self.workspace),
        }
    }

    /// Calls one method of what a host holds, attached to it as one frontend for the call.
    pub async fn on_host(
        &self,
        workspace: &Value,
        slot: &Value,
        method: &str,
        mut params: Map<String, Value>,
    ) -> Result<Value, Failure> {
        let to = said(json!({
            "workspace": self.workspace(workspace), "slot": slot, "replay": false,
        }));
        let attached = self.call("epic.attach", to).await?;
        let sub = said(json!({"sub": attached["sub"]}));
        params.extend(sub.clone());
        let answer = self.call(method, params).await;
        // Whatever it was refused with is what is said, and not how letting go went.
        let _ = self.call("epic.detach", sub).await;
        answer
    }
}

impl Drop for Link {
    fn drop(&mut self) {
        if let Some(peer) = self.held.get_mut().take() {
            peer.close();
        }
    }
}

//! Her end of her scoped link: the one session her conversation holds to the daemon, opened as
//! a tool of hers is first called.

use std::path::PathBuf;
use std::sync::Arc;
use std::time::Duration;

use crate::wire::peer::{CallError, Nothing};
use crate::wire::{Peer, PeerConfig};
use serde_json::{Map, Value, json};
use tokio::net::UnixStream;
use tokio::sync::Mutex;
use tokio_util::sync::CancellationToken;

use crate::places::reached;
use crate::rpc::{PROTOCOL_VERSION, catalog};
use crate::seam::Failure;
use crate::server::is_own;

/// How long the daemon may take to say hello, during which no other tool of hers is called.
const OPENING: Duration = Duration::from_secs(30);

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

/// Has something done to its end on a task of its own, told where whoever asked for it is gone.
pub async fn outlasts<F>(does: impl FnOnce(CancellationToken) -> F) -> Result<Value, Failure>
where
    F: Future<Output = Result<Value, Failure>> + Send + 'static,
{
    let given_up = CancellationToken::new();
    let _asks = given_up.clone().drop_guard();
    let done = tokio::spawn(does(given_up)).await;
    done.unwrap_or_else(|why| Err(Failure::new("InternalError", why.to_string())))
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
        let way = reached(&self.at).map_err(|why| no(std::io::Error::other(why)))?;
        let stream = UnixStream::connect(&way.at).await.map_err(no)?;
        if !is_own(&stream).map_err(no)? {
            let why = format!("{} is another user's.", self.at.display());
            return Err(Failure::new("PermissionError", why));
        }
        let (from, to) = stream.into_split();
        let peer = Peer::new(from, to, PeerConfig::SESSION, Arc::new(Nothing));
        let hello = json!({
            "protocol": PROTOCOL_VERSION, "client": {"name": "", "kind": super::KIND},
        });
        let answered = tokio::time::timeout(OPENING, peer.call("session.hello", hello)).await;
        let answered = answered.map_or_else(
            |_| Err(no(std::io::Error::other("it said no hello in 30 seconds"))),
            |said| said.map_err(failed),
        );
        if let Err(why) = answered {
            peer.close();
            return Err(why);
        }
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
    ///
    /// Let go of whatever becomes of whoever asked: a host nobody lets go of never folds away.
    pub async fn on_host(
        self: &Arc<Self>,
        workspace: &Value,
        slot: &Value,
        method: &str,
        params: Map<String, Value>,
    ) -> Result<Value, Failure> {
        let to = said(json!({
            "workspace": self.workspace(workspace), "slot": slot, "replay": false,
        }));
        let (me, method) = (self.clone(), method.to_owned());
        outlasts(|given_up| me.attached(to, method, params, given_up)).await
    }

    /// Calls one method, unless whoever asked for it gives it up first.
    pub async fn unless(
        &self,
        given_up: &CancellationToken,
        method: &str,
        params: Map<String, Value>,
    ) -> Result<Value, Failure> {
        tokio::select! {
            biased;
            () = given_up.cancelled() => Err(Failure::new("Cancelled", "It was given up.")),
            answer = self.call(method, params) => answer,
        }
    }

    async fn attached(
        self: Arc<Self>,
        to: Map<String, Value>,
        method: String,
        mut params: Map<String, Value>,
        given_up: CancellationToken,
    ) -> Result<Value, Failure> {
        let attached = self.call("epic.attach", to).await?;
        let sub = said(json!({"sub": attached["sub"]}));
        params.extend(sub.clone());
        let answer = self.unless(&given_up, &method, params).await;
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

#[cfg(test)]
mod tests {
    use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
    use tokio::net::UnixListener;

    use super::*;

    /// REQ-DAEMON-001: a tool of hers given up lets go of the host it attached to, whether it had
    /// attached by then or not.
    #[tokio::test]
    async fn what_is_given_up_lets_go_of_its_host() {
        for given_up_at in ["epic.attach", "epic.say"] {
            let held = tempfile::tempdir().unwrap();
            let at = held.path().join("l");
            let listener = UnixListener::bind(&at).unwrap();
            let link = Arc::new(Link::new(at, "/w".to_owned()));
            let asked = tokio::spawn(async move {
                let said = said(json!({"text": "hi"}));
                let to = (Value::Null, json!("chat:0a"));
                link.on_host(&to.0, &to.1, "epic.say", said).await
            });
            let (stream, _) = listener.accept().await.unwrap();
            let (from, mut to) = stream.into_split();
            let mut lines = BufReader::new(from).lines();
            let mut heard = Vec::new();
            while let Some(line) = lines.next_line().await.unwrap() {
                let line: Value = serde_json::from_str(&line).unwrap();
                let method = line["method"].as_str().unwrap_or("").to_owned();
                heard.push(method.clone());
                if method == given_up_at {
                    asked.abort();
                    // Dropped before the answer to what it waits on is read.
                    while !asked.is_finished() {
                        tokio::task::yield_now().await;
                    }
                }
                let answer = match method.as_str() {
                    "session.hello" => json!({}),
                    "epic.attach" => json!({"sub": "s1"}),
                    "epic.detach" => {
                        assert_eq!(line["params"]["sub"], json!("s1"));
                        break;
                    }
                    _ => continue,
                };
                let answer = json!({"jsonrpc": "2.0", "id": line["id"], "result": answer});
                to.write_all(format!("{answer}\n").as_bytes())
                    .await
                    .unwrap();
            }
            assert_eq!(heard.last().unwrap(), "epic.detach", "{heard:?}");
            let said = heard.iter().any(|one| one == "epic.say");
            assert_eq!(said, given_up_at == "epic.say", "{heard:?}");
        }
    }

    /// What listens on her link as another user is told nothing.
    #[tokio::test]
    async fn another_user_at_the_other_end_of_her_link_is_told_nothing() {
        let held = tempfile::tempdir().unwrap();
        let at = held.path().join("l");
        let listener = UnixListener::bind(&at).unwrap();
        let link = Link::new(at.clone(), String::new());
        let _strangers = crate::server::strangers::Strangers::all();
        let why = link.call("runs.list", Map::new()).await.unwrap_err();
        assert_eq!(why.kind, "PermissionError");
        assert_eq!(why.message, format!("{} is another user's.", at.display()));
        let (mut stream, _) = listener.accept().await.unwrap();
        let mut heard = String::new();
        let read = tokio::io::AsyncReadExt::read_to_string(&mut stream, &mut heard);
        read.await.unwrap();
        assert_eq!(heard, "");
    }

    /// REQ-DAEMON-001: a daemon that takes her link up and says nothing fails the tool that waits
    /// on it, and the next is called over another session.
    #[tokio::test(start_paused = true)]
    async fn a_daemon_that_says_no_hello_is_not_waited_on_for_ever() {
        let held = tempfile::tempdir().unwrap();
        let at = held.path().join("l");
        let listener = UnixListener::bind(&at).unwrap();
        let link = Link::new(at, String::new());
        for _ in 0..2 {
            let called = link.call("runs.list", Map::new());
            let why = tokio::time::timeout(OPENING * 2, called).await;
            let why = why.expect("it is given up").unwrap_err();
            assert_eq!(why.kind, "ConnectionError");
            let says = "The daemon cannot be reached: it said no hello in 30 seconds.";
            assert_eq!(why.message, says);
            let (mut stream, _) = listener.accept().await.unwrap();
            let mut heard = String::new();
            let read = tokio::io::AsyncReadExt::read_to_string(&mut stream, &mut heard);
            read.await.unwrap();
            assert_eq!(heard.lines().count(), 1, "{heard}");
        }
    }
}

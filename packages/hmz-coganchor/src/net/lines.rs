//! NDJSON lines and JSON-RPC 2.0 on them, as transport 4.0.0 carries a session: what the controller
//! speaks on its Unix socket, and to each node.
//!
//! Every byte belongs to a line: one compact JSON object in UTF-8, then a line feed, at most
//! [`LONGEST`] bytes before it. Each line carries one JSON-RPC 2.0 call, notification or
//! response, and either end of a [`Peer`] may call, notify and answer: the controller is the
//! client of its nodes and the server of hmz, and a node is told things as well as asked.
//!
//! ```no_run
//! # async fn f(io: tokio::net::UnixStream) {
//! use coganchor::net::lines::{Incoming, Peer};
//! let (peer, mut incoming) = Peer::open(io);
//! let said = peer.call("node.hello", serde_json::json!({})).await;
//! while let Some(Incoming::Call(call)) = incoming.recv().await {
//!     let answer = Ok(serde_json::json!({"seen": call.method}));
//!     call.answer(answer);
//! }
//! # }
//! ```

use std::collections::HashMap;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};

use futures_util::{SinkExt, StreamExt};
use jsonrpsee_types::{ErrorObjectOwned, Id, Notification, Request, Response, ResponsePayload};
use serde_json::value::RawValue;
use serde_json::{Map, Value, json};
use tokio::io::{AsyncRead, AsyncWrite};
use tokio::sync::{mpsc, oneshot};
use tokio_util::codec::{AnyDelimiterCodec, FramedRead, FramedWrite, LinesCodec};
use tokio_util::sync::CancellationToken;

/// The longest line a reader accepts, line feed aside, and so the longest a writer sends: 32 MiB.
pub const LONGEST: usize = 33_554_432;

/// The first call of every session.
pub const HELLO: &str = "session.hello";

/// The notification that the end that made the call `id` waits for its answer no more.
pub const CANCEL: &str = "session.cancel";

/// A JSON-RPC error object: `code`, `message`, and `data` where a method states more.
pub type RpcError = ErrorObjectOwned;

/// The JSON-RPC error codes a session answers with.
pub mod code {
    /// The line does not hold JSON.
    pub const PARSE: i32 = -32700;
    /// Not a JSON-RPC 2.0 request, a batch, or a call before `session.hello`.
    pub const INVALID_REQUEST: i32 = -32600;
    /// No such method.
    pub const NO_METHOD: i32 = -32601;
    /// Parameters not as the OpenRPC document states.
    pub const INVALID_PARAMS: i32 = -32602;
    /// A failure the method does not anticipate.
    pub const INTERNAL: i32 = -32603;
    /// The call was given up.
    pub const CANCELLED: i32 = -32800;
    /// A value the method refuses.
    pub const BAD: i32 = 400;
    /// Refused to this session.
    pub const FORBIDDEN: i32 = 403;
    /// What the call names does not exist.
    pub const NOT_FOUND: i32 = 404;
    /// Refused in the state things are in.
    pub const CONFLICT: i32 = 409;
    /// No such subscription.
    pub const GONE: i32 = 410;
    /// More than a call or an answer here can carry.
    pub const TOO_LARGE: i32 = 413;
    /// Another protocol version.
    pub const VERSION: i32 = 426;
    /// A program or service asked did not answer.
    pub const BAD_GATEWAY: i32 = 502;
    /// What the call needs cannot be reached now.
    pub const UNAVAILABLE: i32 = 503;
}

/// An error of `code` saying `message`.
pub fn error(code: i32, message: impl Into<String>) -> RpcError {
    ErrorObjectOwned::owned::<()>(code, message, None)
}

/// An error of `code` saying `message`, with `data`, an object of further fields.
pub fn error_with(code: i32, message: impl Into<String>, data: Value) -> RpcError {
    ErrorObjectOwned::owned(code, message, Some(data))
}

/// A call that got no result.
#[derive(Debug, thiserror::Error)]
pub enum CallError {
    /// The other end answered with an error, or this end refused to send the call (413).
    #[error("{} ({})", .0.message(), .0.code())]
    Rpc(RpcError),
    /// The session closed before an answer came.
    #[error("the session closed")]
    Closed,
}

/// What the other end sent that this end is to act on.
#[derive(Debug)]
pub enum Incoming {
    /// A call, to be answered exactly once.
    Call(Call),
    /// A notification, never answered.
    Notification { method: String, params: Value },
}

/// One call the other end made. Dropped unanswered, it is answered -32603.
#[derive(Debug)]
pub struct Call {
    pub method: String,
    /// The parameters: an object, empty where none were sent.
    pub params: Value,
    /// Cancelled once the other end waits for the answer no more. It is answered all the same.
    pub given_up: CancellationToken,
    id: Option<Id<'static>>,
    peer: Arc<Shared>,
}

impl Call {
    /// Answers the call with its result or its error.
    pub fn answer(mut self, answer: Result<Value, RpcError>) {
        if let Some(id) = self.id.take() {
            self.peer.answer(id, answer);
        }
    }
}

impl Drop for Call {
    fn drop(&mut self) {
        if let Some(id) = self.id.take() {
            let why = format!(
                "Something went wrong here: {} was not answered",
                self.method
            );
            self.peer.answer(id, Err(error(code::INTERNAL, why)));
        }
    }
}

/// One end of a session of lines: calls and notifications out, answers matched to calls.
/// Cloned freely; the session closes once [`Peer::close`] is called or the carrier ends.
#[derive(Clone, Debug)]
pub struct Peer {
    shared: Arc<Shared>,
}

#[derive(Debug)]
struct Shared {
    /// Each line to write, in the order written; the writer task holds the other end.
    out: mpsc::UnboundedSender<String>,
    /// The calls this end made that are still unanswered, by id.
    pending: Mutex<HashMap<u64, oneshot::Sender<Result<Value, RpcError>>>>,
    /// The calls the other end made that are still unanswered, by id: what says of each that it
    /// was given up.
    serving: Mutex<HashMap<Id<'static>, CancellationToken>>,
    next: AtomicU64,
    closed: CancellationToken,
}

impl Peer {
    /// Starts carrying lines on `io`: a reader and a writer task on the current tokio runtime.
    /// Returns this end, and what the other end sends it, which ends when the session does.
    pub fn open<S>(io: S) -> (Peer, mpsc::UnboundedReceiver<Incoming>)
    where
        S: AsyncRead + AsyncWrite + Send + 'static,
    {
        let (reading, writing) = tokio::io::split(io);
        let (out, lines) = mpsc::unbounded_channel();
        let (told, incoming) = mpsc::unbounded_channel();
        let shared = Arc::new(Shared {
            out,
            pending: Mutex::default(),
            serving: Mutex::default(),
            next: AtomicU64::new(1),
            closed: CancellationToken::new(),
        });
        tokio::spawn(write(writing, lines, shared.closed.clone()));
        tokio::spawn(read(reading, shared.clone(), told));
        (Peer { shared }, incoming)
    }

    /// Calls `method` with `params` (an object, or null for none) and waits for its answer.
    pub async fn call(&self, method: &str, params: Value) -> Result<Value, CallError> {
        let id = self.shared.next.fetch_add(1, Ordering::Relaxed);
        let raw = match params {
            Value::Null => None,
            params => Some(RawValue::from_string(params.to_string()).expect("a Value is JSON")),
        };
        let line = serde_json::to_string(&Request::owned(method.into(), raw, Id::Number(id)))
            .expect("a request is JSON");
        if line.len() > LONGEST {
            let why = "That is more than a call here may carry.";
            return Err(CallError::Rpc(error(code::TOO_LARGE, why)));
        }
        let (answered, answer) = oneshot::channel();
        self.shared.pending.lock().unwrap().insert(id, answered);
        // The reader drops every pending call once the session is closed; one put after it
        // did is dropped here.
        if self.shared.closed.is_cancelled() || self.shared.out.send(line).is_err() {
            self.shared.pending.lock().unwrap().remove(&id);
            return Err(CallError::Closed);
        }
        match answer.await {
            Ok(Ok(result)) => Ok(result),
            Ok(Err(error)) => Err(CallError::Rpc(error)),
            Err(_) => Err(CallError::Closed),
        }
    }

    /// Sends the notification `method` with `params` (an object, or null for none). One
    /// longer than a line may be is dropped, and logged.
    pub fn notify(&self, method: &str, params: Value) -> Result<(), CallError> {
        let params = if params.is_null() {
            Value::Object(Map::new())
        } else {
            params
        };
        let line = serde_json::to_string(&Notification::new(method.into(), params))
            .expect("a notification is JSON");
        if line.len() > LONGEST {
            tracing::warn!(
                "dropped {method}: {} bytes is more than a line carries",
                line.len()
            );
            return Ok(());
        }
        self.shared.out.send(line).map_err(|_| CallError::Closed)
    }

    /// Closes the session: nothing more is written or read, and every call waiting fails.
    pub fn close(&self) {
        self.shared.closed.cancel();
    }

    /// Whether the session is closed.
    pub fn is_closed(&self) -> bool {
        self.shared.closed.is_cancelled()
    }

    /// Waits until the session is closed, by either end.
    pub async fn closed(&self) {
        self.shared.closed.cancelled().await;
    }
}

impl Shared {
    /// Writes the answer to the call `id`, which no longer is in use.
    fn answer(&self, id: Id<'static>, answer: Result<Value, RpcError>) {
        let payload = match answer {
            Ok(result) => ResponsePayload::success(result),
            Err(error) => ResponsePayload::error(error),
        };
        let mut line =
            serde_json::to_string(&Response::new(payload, id.clone())).expect("a response is JSON");
        if line.len() > LONGEST {
            let why = "That is more than an answer here may carry.";
            let payload = ResponsePayload::<Value>::error(error(code::TOO_LARGE, why));
            line = serde_json::to_string(&Response::new(payload, id.clone()))
                .expect("a response is JSON");
        }
        self.serving.lock().unwrap().remove(&id);
        let _ = self.out.send(line);
    }

    /// Answers a line that could not be taken with an error, `id` null where none is known.
    fn refuse(&self, id: Id<'static>, error: RpcError) {
        let line =
            serde_json::to_string(&Response::new(ResponsePayload::<Value>::error(error), id))
                .expect("a response is JSON");
        let _ = self.out.send(line);
    }

    /// Takes a [`CANCEL`]: one of no call still unanswered is ignored.
    fn gives_up(&self, params: &Value) {
        if let Some(id) = id_of(params.get("id"))
            && let Some(given_up) = self.serving.lock().unwrap().get(&id)
        {
            given_up.cancel();
        }
    }

    /// Takes one line: answers what is not JSON-RPC, matches an answer to its call, and hands
    /// out a call or a notification.
    fn took(self: &Arc<Self>, line: &[u8], told: &mpsc::UnboundedSender<Incoming>) {
        const NOT_RPC: &str = "That is not a JSON-RPC 2.0 request.";
        // Bytes that are not UTF-8 are not JSON either: answered, and the session goes on.
        let Ok(said) = serde_json::from_slice::<Value>(line) else {
            return self.refuse(Id::Null, error(code::PARSE, "Send JSON."));
        };
        let object = match said {
            Value::Object(object) => object,
            Value::Array(_) => {
                return self.refuse(
                    Id::Null,
                    error(code::INVALID_REQUEST, "Send one request a line."),
                );
            }
            _ => return self.refuse(Id::Null, error(code::INVALID_REQUEST, NOT_RPC)),
        };
        let two = object.get("jsonrpc").and_then(Value::as_str) == Some("2.0");
        let id = id_of(object.get("id"));
        let method = object.get("method").and_then(Value::as_str);
        let params = match object.get("params") {
            None => Some(Value::Object(Map::new())),
            Some(params @ Value::Object(_)) => Some(params.clone()),
            Some(_) => None,
        };
        if object.contains_key("method") {
            if !object.contains_key("id") {
                // A notification that is not one is dropped, never answered.
                if let (true, Some(method), Some(params)) = (two, method, params) {
                    if method == CANCEL {
                        self.gives_up(&params);
                    }
                    let method = method.to_owned();
                    let _ = told.send(Incoming::Notification { method, params });
                }
                return;
            }
            let (true, Some(method), Some(params), Some(id)) = (two, method, params, id.clone())
            else {
                return self.refuse(
                    id.unwrap_or(Id::Null),
                    error(code::INVALID_REQUEST, NOT_RPC),
                );
            };
            let given_up = CancellationToken::new();
            {
                let mut serving = self.serving.lock().unwrap();
                if serving.contains_key(&id) {
                    drop(serving);
                    let why = "That id is in use by another call.";
                    return self.refuse(Id::Null, error(code::INVALID_REQUEST, why));
                }
                serving.insert(id.clone(), given_up.clone());
            }
            let call = Call {
                method: method.to_owned(),
                params,
                given_up,
                id: Some(id),
                peer: self.clone(),
            };
            let _ = told.send(Incoming::Call(call));
            return;
        }
        if object.contains_key("result") || object.contains_key("error") {
            // An answer to no call still unanswered is dropped.
            let Ok(response) = serde_json::from_slice::<Response<'_, Value>>(line) else {
                return;
            };
            let Id::Number(number) = response.id else {
                return;
            };
            let Some(waiting) = self.pending.lock().unwrap().remove(&number) else {
                return;
            };
            let _ = waiting.send(match response.payload {
                ResponsePayload::Success(result) => Ok(result.into_owned()),
                ResponsePayload::Error(error) => Err(error.into_owned()),
            });
            return;
        }
        self.refuse(
            id.unwrap_or(Id::Null),
            error(code::INVALID_REQUEST, NOT_RPC),
        );
    }
}

/// The id a call may have: a string, or a number that is not negative.
fn id_of(said: Option<&Value>) -> Option<Id<'static>> {
    match said? {
        Value::String(text) => Some(Id::Str(text.clone().into())),
        Value::Number(number) => number.as_u64().map(Id::Number),
        _ => None,
    }
}

/// Reads lines until the carrier ends, a line is too long, or the session is closed; then
/// closes it and fails every call still waiting.
async fn read<R>(reading: R, shared: Arc<Shared>, told: mpsc::UnboundedSender<Incoming>)
where
    R: AsyncRead + Send,
{
    let mut lines = std::pin::pin!(FramedRead::new(
        reading,
        // Raw bytes rather than `LinesCodec`'s text, so that a line that is not UTF-8 is answered
        // -32700 rather than ending the session.
        AnyDelimiterCodec::new_with_max_length(b"\n".to_vec(), b"\n".to_vec(), LONGEST)
    ));
    loop {
        let line = tokio::select! {
            () = shared.closed.cancelled() => break,
            line = lines.next() => line,
        };
        match line {
            Some(Ok(line)) => shared.took(&line, &told),
            Some(Err(error)) => {
                tracing::warn!("the session ends: {error}");
                break;
            }
            None => break,
        }
    }
    shared.closed.cancel();
    shared.pending.lock().unwrap().clear();
}

/// How long the lines queued as a session closes have to leave, on a carrier nobody reads.
const PARTING: std::time::Duration = std::time::Duration::from_secs(1);

/// Writes each line in order, flushing each, until the session closes; then shuts the
/// carrier's writing half, having written what was already queued within [`PARTING`].
async fn write<W>(writing: W, mut lines: mpsc::UnboundedReceiver<String>, closed: CancellationToken)
where
    W: AsyncWrite + Send,
{
    let mut out = std::pin::pin!(FramedWrite::new(
        writing,
        LinesCodec::new_with_max_length(LONGEST)
    ));
    loop {
        let line = tokio::select! {
            biased;
            line = lines.recv() => line,
            () = closed.cancelled() => None,
        };
        let Some(line) = line else { break };
        // A carrier the other end stopped reading holds a write forever: closing gives up on it.
        let sent = tokio::select! {
            sent = out.send(line) => sent,
            () = closed.cancelled() => break,
        };
        if let Err(error) = sent {
            tracing::warn!("the session ends: {error}");
            closed.cancel();
            break;
        }
    }
    // What was answered as the session closed still leaves, as far as it can.
    let parting = async {
        while let Ok(line) = lines.try_recv() {
            if out.feed(line).await.is_err() {
                return;
            }
        }
        let _ = SinkExt::<String>::close(&mut out).await;
    };
    let _ = tokio::time::timeout(PARTING, parting).await;
}

/// Opens a session from the client's end: `session.hello {protocol, client: {name, kind}}`.
///
/// A 426 answer means nothing more may be called on the session, and its message is what to
/// report.
pub async fn hello(
    peer: &Peer,
    protocol: &str,
    name: &str,
    kind: &str,
) -> Result<Value, CallError> {
    let client = json!({"name": name, "kind": kind});
    peer.call(HELLO, json!({"protocol": protocol, "client": client}))
        .await
}

/// Checks a client's protocol version `theirs` from the server's end, the server speaking
/// `ours` as process `pid`: one of its own major version and no greater minor version is
/// admitted, every other refused 426 with `data.protocol`, and one
/// that is not a version at all -32602.
pub fn admit(theirs: &str, ours: &str, pid: u32) -> Result<(), RpcError> {
    let Ok(client) = semver::Version::parse(theirs) else {
        let why = "session.hello takes protocol as a version.";
        return Err(error(code::INVALID_PARAMS, why));
    };
    let own = semver::Version::parse(ours).expect("this end's protocol is a version");
    if client.major == own.major && client.minor <= own.minor {
        return Ok(());
    }
    let message = if client < own {
        "held for frontends by a newer Humanize; `hmz` of it reads it".to_owned()
    } else {
        format!(
            "the runs on this machine are held by an older Humanize (pid {pid}); stop it with \
             that version"
        )
    };
    Err(error_with(
        code::VERSION,
        message,
        json!({"protocol": ours}),
    ))
}

/// Holds a served session to `session.hello` first and only once.
#[derive(Debug, Default)]
pub struct Gate {
    greeted: bool,
}

impl Gate {
    /// Whether a call of `method` may be carried out now. Call it for every call, in order;
    /// a `session.hello` let through counts as said even if it is then refused.
    pub fn pass(&mut self, method: &str) -> Result<(), RpcError> {
        match (self.greeted, method == HELLO) {
            (false, true) => {
                self.greeted = true;
                Ok(())
            }
            (false, false) => Err(error(
                code::INVALID_REQUEST,
                "A client says session.hello first.",
            )),
            (true, true) => Err(error(
                code::INVALID_REQUEST,
                "This session has already said hello.",
            )),
            (true, false) => Ok(()),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};

    /// A served session on one end of a socket pair, answering `echo` and refusing the rest,
    /// and the raw other end.
    fn served() -> (Peer, tokio::net::UnixStream) {
        let (ours, theirs) = tokio::net::UnixStream::pair().unwrap();
        let (peer, mut incoming) = Peer::open(ours);
        let notifier = peer.clone();
        tokio::spawn(async move {
            while let Some(said) = incoming.recv().await {
                match said {
                    Incoming::Call(call) if call.method == "echo" => {
                        let params = call.params.clone();
                        call.answer(Ok(params));
                    }
                    Incoming::Call(call) if call.method == "drop" => drop(call),
                    Incoming::Call(call) => {
                        let why = format!("There is no method {}.", call.method);
                        call.answer(Err(error(code::NO_METHOD, why)));
                    }
                    Incoming::Notification { method, params } => {
                        notifier.notify(&format!("{method}.seen"), params).unwrap();
                    }
                }
            }
        });
        (peer, theirs)
    }

    async fn said(raw: &mut BufReader<tokio::net::UnixStream>, line: &str) -> Value {
        raw.get_mut()
            .write_all(format!("{line}\n").as_bytes())
            .await
            .unwrap();
        let mut back = String::new();
        raw.read_line(&mut back).await.unwrap();
        serde_json::from_str(&back).unwrap()
    }

    #[tokio::test]
    async fn every_line_is_answered_as_rpc_says() {
        let (_peer, raw) = served();
        let mut raw = BufReader::new(raw);
        let cases = [
            (
                "nope",
                json!({"jsonrpc": "2.0", "id": null, "error": {"code": -32700, "message": "Send JSON."}}),
            ),
            (
                "[]",
                json!({"jsonrpc": "2.0", "id": null, "error": {"code": -32600, "message": "Send one request a line."}}),
            ),
            (
                r#"{"jsonrpc":"2.0","id":7,"method":1}"#,
                json!({"jsonrpc": "2.0", "id": 7, "error": {"code": -32600, "message": "That is not a JSON-RPC 2.0 request."}}),
            ),
            (
                r#"{"jsonrpc":"2.0","id":"a","method":"echo","params":{"é":1}}"#,
                json!({"jsonrpc": "2.0", "id": "a", "result": {"é": 1}}),
            ),
            (
                r#"{"jsonrpc":"2.0","id":2,"method":"nada"}"#,
                json!({"jsonrpc": "2.0", "id": 2, "error": {"code": -32601, "message": "There is no method nada."}}),
            ),
            (
                r#"{"jsonrpc":"2.0","id":3,"method":"drop"}"#,
                json!({"jsonrpc": "2.0", "id": 3, "error": {"code": -32603, "message": "Something went wrong here: drop was not answered"}}),
            ),
            // A notification is passed on, and one that is not a notification is dropped.
            (
                r#"{"jsonrpc":"2.0","method":"x","params":[1]}"#,
                Value::Null,
            ),
            (
                r#"{"jsonrpc":"2.0","method":"tick","params":{"n":1}}"#,
                json!({"jsonrpc": "2.0", "method": "tick.seen", "params": {"n": 1}}),
            ),
        ];
        for (line, want) in cases {
            if want.is_null() {
                raw.get_mut()
                    .write_all(format!("{line}\n").as_bytes())
                    .await
                    .unwrap();
                continue;
            }
            assert_eq!(said(&mut raw, line).await, want, "{line}");
        }
    }

    #[tokio::test]
    async fn both_ends_call_and_answer() {
        let (a, b) = tokio::io::duplex(1 << 20);
        let (client, _) = Peer::open(a);
        let (server, mut incoming) = Peer::open(b);
        tokio::spawn(async move {
            let mut gate = Gate::default();
            while let Some(Incoming::Call(call)) = incoming.recv().await {
                if let Err(refused) = gate.pass(&call.method) {
                    call.answer(Err(refused));
                    continue;
                }
                let answer = match call.method.as_str() {
                    HELLO => admit(call.params["protocol"].as_str().unwrap_or(""), "1.2.0", 7)
                        .map(|()| json!({"protocol": "1.2.0"})),
                    _ => Ok(call.params.clone()),
                };
                call.answer(answer);
            }
        });
        let refused = client.call("x", Value::Null).await.unwrap_err();
        assert!(
            matches!(refused, CallError::Rpc(ref e) if e.message() == "A client says session.hello first.")
        );
        let newer = hello(&client, "1.3.0", "me", "daemon").await.unwrap_err();
        let CallError::Rpc(newer) = newer else {
            panic!()
        };
        assert_eq!(newer.code(), 426);
        assert!(newer.message().contains("(pid 7)"));
        assert_eq!(newer.data().unwrap().get(), r#"{"protocol":"1.2.0"}"#);
        let again = hello(&client, "1.0.0", "me", "daemon").await.unwrap_err();
        assert!(
            again
                .to_string()
                .starts_with("This session has already said hello.")
        );
        // Many calls at once, each matched to its own answer.
        let calls = (0..50).map(|n| {
            let client = client.clone();
            async move { client.call("echo", json!({"n": n})).await.unwrap()["n"].clone() }
        });
        let answers = futures_util::future::join_all(calls).await;
        assert_eq!(answers, (0..50).map(Value::from).collect::<Vec<_>>());
        server.close();
        assert!(matches!(
            client.call("echo", json!({})).await,
            Err(CallError::Closed)
        ));
        client.closed().await;
    }

    #[tokio::test]
    async fn a_line_that_is_not_utf8_is_answered_and_the_session_goes_on() {
        let (_peer, raw) = served();
        let mut raw = BufReader::new(raw);
        raw.get_mut()
            .write_all(b"{\"a\":\"\xff\"}\n")
            .await
            .unwrap();
        let mut back = String::new();
        raw.read_line(&mut back).await.unwrap();
        assert_eq!(
            serde_json::from_str::<Value>(&back).unwrap()["error"]["code"],
            -32700
        );
        let echoed = said(&mut raw, r#"{"jsonrpc":"2.0","id":1,"method":"echo"}"#).await;
        assert_eq!(echoed["result"], json!({}));
    }

    #[test]
    fn versions_admitted() {
        assert!(admit("1.0.0", "1.0.0", 1).is_ok());
        assert!(admit("1.0.9", "1.1.0", 1).is_ok());
        assert_eq!(admit("0.9.0", "1.0.0", 1).unwrap_err().code(), 426);
        let older = admit("1.0.0", "1.1.0", 1);
        assert!(older.is_ok());
        let newer = admit("2.0.0", "1.0.0", 1).unwrap_err();
        assert_eq!(newer.code(), 426);
        assert_eq!(admit("one", "1.0.0", 1).unwrap_err().code(), -32602);
    }

    #[tokio::test]
    async fn too_long_a_call_is_refused_here() {
        let (a, _b) = tokio::io::duplex(64);
        let (peer, _) = Peer::open(a);
        let big = "x".repeat(LONGEST);
        let refused = peer
            .call("fs.write", json!({"data": big}))
            .await
            .unwrap_err();
        assert!(matches!(refused, CallError::Rpc(ref e) if e.code() == 413));
    }
}

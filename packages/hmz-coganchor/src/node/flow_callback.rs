//! One connection of a flow worker to its callback socket: each line it sends is called for on
//! the control channel, and what that is answered written back.

use serde_json::{Value, json};
use tokio::io::{AsyncReadExt, AsyncWriteExt, Interest};
use tokio::net::UnixStream;
use tokio::net::unix::OwnedReadHalf;

use crate::net::lines::CANCEL;
use crate::node::control::{Caller, Notify};
use crate::node::flow::FLOW_CALLBACK_MAX_BYTES;

/// How often a connection with more to read than is kept of it is looked at for having closed.
const LOOKING: std::time::Duration = std::time::Duration::from_millis(100);

/// Serve one connection to a flow worker's isolated callback socket `s`.
///
/// Enforces:
/// 1. Peer UID matches this node process's effective UID (`REQ-COGANCHOR-011`).
/// 2. First line is `callback.hello` with exact ephemeral 128-bit token; otherwise closes with
///    zero bytes written (`REQ-COGANCHOR-011`).
/// 3. Every subsequent line is <= [`FLOW_CALLBACK_MAX_BYTES`] (`65536` bytes); oversized lines
///    are rejected with JSON-RPC error `413` and never forwarded onto the control channel
///    (`REQ-COGANCHOR-013`, `INV-COGANCHOR-005`).
pub async fn serve(
    stream: UnixStream,
    flow: String,
    expected_token: String,
    caller: Caller,
    notify: Notify,
) {
    if crate::detach::peer_uid(&stream) != Some(nix::unistd::getuid().as_raw()) {
        return;
    }
    let (read_half, mut write_half) = stream.into_split();
    let mut lines = Lines {
        from: read_half,
        ahead: Vec::new(),
        ended: false,
    };

    // 1. Authenticate with `callback.hello` and ephemeral token.
    let hello = tokio::time::timeout(std::time::Duration::from_secs(30), lines.next()).await;
    let Ok(Read::Line(hello)) = hello else {
        return;
    };
    let Ok(hello) = serde_json::from_slice::<Value>(&hello) else {
        return;
    };
    let method_ok = hello.get("method").and_then(Value::as_str) == Some("callback.hello");
    let token_ok = hello
        .get("params")
        .and_then(|p| p.get("token"))
        .and_then(Value::as_str)
        == Some(expected_token.as_str());
    if !method_ok || !token_ok {
        return;
    }

    // 2. Relay bounded control lines as `flow.callback` over the existing control channel.
    loop {
        let line = match lines.next().await {
            Read::Line(line) => line,
            Read::End => break,
            Read::TooLong => {
                let err_line = json!({
                    "jsonrpc": "2.0",
                    "error": {
                        "code": 413,
                        "message": "flow.callback payload exceeds 65536 bytes."
                    }
                });
                let _ = write_half
                    .write_all(format!("{err_line}\n").as_bytes())
                    .await;
                let _ = write_half.flush().await;
                break;
            }
        };
        let Ok(line) = String::from_utf8(line) else {
            break;
        };
        let mut asked = caller("flow.callback", json!({"flow": flow, "line": line}));
        let answered = tokio::select! {
            biased;
            answered = &mut asked => answered,
            () = lines.closes() => {
                // The controller answers all the same, to nobody. What was sent before the
                // connection closed is still called for: a notification needs nobody waiting.
                notify(CANCEL, json!({"id": asked.id}));
                continue;
            }
        };
        match answered {
            Ok(answered) => {
                if let Some(reply) = answered.get("line").and_then(Value::as_str) {
                    if reply.len() > FLOW_CALLBACK_MAX_BYTES {
                        break;
                    }
                    if write_half
                        .write_all(format!("{reply}\n").as_bytes())
                        .await
                        .is_err()
                    {
                        break;
                    }
                    let _ = write_half.flush().await;
                }
            }
            Err(_) => break,
        }
    }
}

/// What a callback connection brought next.
enum Read {
    /// A line, without its ending.
    Line(Vec<u8>),
    /// A line longer than one may be, read to its end.
    TooLong,
    /// The connection has closed; what follows its last whole line is none.
    End,
}

/// The lines of a callback connection, which are read ahead while one waits for its answer: a
/// worker that has closed the connection is only seen behind all it sent.
struct Lines {
    from: OwnedReadHalf,
    ahead: Vec<u8>,
    ended: bool,
}

impl Lines {
    async fn more(&mut self) {
        // Nothing read is lost where this is given up on.
        self.ended = !matches!(self.from.read_buf(&mut self.ahead).await, Ok(read) if read > 0);
    }

    async fn next(&mut self) -> Read {
        let mut long = false;
        loop {
            if let Some(at) = self.ahead.iter().position(|one| *one == b'\n') {
                let mut line: Vec<u8> = self.ahead.drain(..=at).collect();
                while matches!(line.last(), Some(b'\n' | b'\r')) {
                    line.pop();
                }
                if long || line.len() > FLOW_CALLBACK_MAX_BYTES {
                    return Read::TooLong;
                }
                return Read::Line(line);
            }
            if self.ahead.len() > FLOW_CALLBACK_MAX_BYTES + 1 {
                long = true;
                self.ahead.clear();
            }
            if self.ended {
                return if long { Read::TooLong } else { Read::End };
            }
            self.more().await;
        }
    }

    /// Waits for the other end to close the connection, whatever it sent before that. No more of
    /// it is kept than a line may hold: the rest stays with the socket.
    async fn closes(&mut self) {
        while !self.ended {
            if self.ahead.len() <= FLOW_CALLBACK_MAX_BYTES + 1 {
                self.more().await;
                continue;
            }
            // It says so at once also where nothing but what is not read yet is new.
            match self.from.ready(Interest::READABLE).await {
                Ok(ready) if !ready.is_read_closed() => tokio::time::sleep(LOOKING).await,
                _ => return,
            }
        }
    }
}

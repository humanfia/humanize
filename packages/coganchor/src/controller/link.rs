//! The nodes the controller starts, and their control channels.
//!
//! A node is `coganchor anchor --control stdio`, or `coganchor attach anchor|cog` (a channel to
//! the machine's shared anchor or cog), started on its machine down that machine's road (the
//! binary shipped there first), whose standard input and output are its control channel; or
//! `coganchor anchor --control tcp:…` listening at a `tcp://` target,
//! reached inside TLS-PSK under the target's secret. The controller is the client of the
//! channel ([`Peer`]); one channel carries many turns and sessions at once, so what the node
//! notifies is routed to whoever listens for it, by the command, tunnel, turn or edge it names,
//! and the one call a node makes, a cog's `turn.callback`, to whatever answers it for the turn
//! it names ([`Node::answering`]).

use std::collections::HashMap;
use std::ffi::OsString;
use std::process::Stdio;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use serde_json::{Map, Value, json};
use tokio::process::{Child, Command};
use tokio::sync::mpsc;
use tokio_util::sync::CancellationToken;

use super::server::{Fault, locked};
use crate::net::lines::{CallError, Incoming, Peer};
use crate::net::{Secret, psk};

/// How long an ending node is given to go of itself before it is killed.
const ENDING: Duration = Duration::from_secs(5);

/// How long connecting to a `tcp://` target is given.
const DIALLING: Duration = Duration::from_secs(30);

/// What a listener of a node hears: the notification's method and params, and, once the
/// node's channel has ended, `("closed", {})`.
pub type Heard = mpsc::UnboundedReceiver<(String, Value)>;

/// What answers a node's `turn.callback` or `flow.callback`: its params, and what is cancelled
/// once nobody waits for the answer, answered with the result or a refusal.
pub type Callee = Arc<
    dyn Fn(
            Value,
            CancellationToken,
        ) -> std::pin::Pin<Box<dyn Future<Output = Result<Value, Fault>> + Send>>
        + Send
        + Sync,
>;

/// The key a notification is routed by: the command, tunnel, turn, flow or edge it names.
fn key_of(method: &str, params: &Value) -> Option<String> {
    let named = |key: &str| params.get(key).and_then(Value::as_str);
    match method {
        "exec.output" | "exec.exited" => named("exec").map(|exec| format!("exec:{exec}")),
        "tunnel.data" => named("tunnel").map(|tunnel| format!("tunnel:{tunnel}")),
        "turn.output" | "turn.fenced" | "turn.exited" => {
            named("turn").map(|turn| format!("turn:{turn}"))
        }
        "flow.output" | "flow.fenced" | "flow.exited" => {
            named("flow").map(|flow| format!("flow:{flow}"))
        }
        "node.status" => named("edge").map(|edge| format!("status:{edge}")),
        "link.signal" => named("edge").map(|edge| format!("signal:{edge}")),
        _ => None,
    }
}

/// Who hears what a node notifies, by key; and what came for a key before anyone listened for
/// it (a command's first output may come before the answer naming it).
#[derive(Default)]
struct Routes {
    live: HashMap<String, mpsc::UnboundedSender<(String, Value)>>,
    early: HashMap<String, Vec<(String, Value)>>,
}

/// The most notifications kept for a key nobody listens for yet.
const EARLY: usize = 4096;

/// A node, and the control channel to it.
pub struct Node {
    peer: Peer,
    /// The target or harness it runs on, as it is spelled.
    pub target: String,
    /// Whether it runs on the controller's own machine.
    pub local: bool,
    /// What `node.hello` answered.
    pub hello: Value,
    child: Mutex<Option<Child>>,
    routes: Arc<Mutex<Routes>>,
    /// The role the controller configured it with, which every later `node.configure` says.
    role: Mutex<Option<String>>,
    /// The capabilities the controller configured a unified node with.
    capabilities: Mutex<Option<Vec<String>>>,
    /// What answers the node's `turn.callback` and `flow.callback`, by key.
    callee: Arc<Mutex<HashMap<String, Callee>>>,
}

/// How a node is reached.
pub enum Reach {
    /// Start `argv` here, in `cwd` and with `env` as its whole environment where given.
    Started {
        argv: Vec<OsString>,
        cwd: Option<String>,
        env: Option<Vec<(String, String)>>,
    },
    /// Dial the anchor listening at `host:port`, inside TLS-PSK under `secret`.
    Dialled {
        host: String,
        port: u16,
        secret: String,
    },
}

impl Node {
    /// Starts or dials a node, and says hello: its role is the controller's to configure.
    pub async fn open(target: String, local: bool, reach: Reach) -> Result<Arc<Node>, Fault> {
        let unreachable = |why: &dyn std::fmt::Display| {
            Fault::unreachable(format!("{target} cannot be reached from here: {why}"))
        };
        let (peer, incoming, child) = match reach {
            Reach::Started { argv, cwd, env } => {
                let (program, args) = argv
                    .split_first()
                    .ok_or_else(|| Fault::internal("nothing to start"))?;
                let mut command = Command::new(program);
                command
                    .args(args)
                    .stdin(Stdio::piped())
                    .stdout(Stdio::piped())
                    .stderr(Stdio::inherit())
                    .kill_on_drop(true);
                if let Some(cwd) = cwd {
                    command.current_dir(cwd);
                }
                if let Some(env) = env {
                    command.env_clear().envs(env);
                }
                let mut child = command.spawn().map_err(|e| unreachable(&e))?;
                let (Some(stdin), Some(stdout)) = (child.stdin.take(), child.stdout.take()) else {
                    return Err(Fault::internal("the node has no pipes"));
                };
                let (peer, incoming) = Peer::open(tokio::io::join(stdout, stdin));
                (peer, incoming, Some(child))
            }
            Reach::Dialled { host, port, secret } => {
                let secret = Secret::read(&secret).map_err(|why| {
                    Fault::refused(format!("The token of {target} is not a secret: {why}"))
                })?;
                let stream = tokio::time::timeout(
                    DIALLING,
                    tokio::net::TcpStream::connect((host.as_str(), port)),
                )
                .await
                .map_err(|_| unreachable(&"it did not answer"))?
                .map_err(|e| unreachable(&e))?;
                let _ = stream.set_nodelay(true);
                let secured = psk::dial(stream, &secret)
                    .await
                    .map_err(|e| unreachable(&e))?;
                let (peer, incoming) = Peer::open(secured);
                (peer, incoming, None)
            }
        };
        let routes: Arc<Mutex<Routes>> = Arc::default();
        let callee: Arc<Mutex<HashMap<String, Callee>>> = Arc::default();
        tokio::spawn(route(
            incoming,
            Arc::clone(&routes),
            Arc::clone(&callee),
            peer.clone(),
        ));
        let mut node = Node {
            peer,
            target: target.clone(),
            local,
            hello: Value::Null,
            child: Mutex::new(child),
            routes,
            role: Mutex::new(None),
            capabilities: Mutex::new(None),
            callee,
        };
        let hello = node
            .call(
                "node.hello",
                json!({"protocol": crate::node::control::PROTOCOL}),
            )
            .await;
        match hello {
            Ok(hello) => {
                node.hello = hello;
                Ok(Arc::new(node))
            }
            Err(fault) => {
                node.end();
                Err(if fault.code == 502 {
                    unreachable(&"it ended before it said hello")
                } else {
                    fault
                })
            }
        }
    }

    /// `node.configure`: `role` and/or `capabilities` the first time, preserved on every later call.
    pub async fn configure(
        &self,
        role: Option<&str>,
        mut params: Map<String, Value>,
    ) -> Result<(), Fault> {
        let caps = {
            let mut held_caps = locked(&self.capabilities);
            if let Some(Value::Array(arr)) = params.get("capabilities") {
                let parsed: Vec<String> = arr
                    .iter()
                    .filter_map(Value::as_str)
                    .map(str::to_owned)
                    .collect();
                if held_caps.is_none() && !parsed.is_empty() {
                    *held_caps = Some(parsed);
                }
            }
            held_caps.clone()
        };
        let role = {
            let mut held = locked(&self.role);
            if let (None, Some(role)) = (held.as_ref(), role) {
                *held = Some(role.to_owned());
            }
            held.clone()
        };
        if let Some(caps) = caps {
            params.insert("capabilities".into(), json!(caps));
        }
        if let Some(role) = role {
            params.insert("role".into(), Value::from(role));
        } else if !params.contains_key("capabilities") {
            return Err(Fault::internal(
                "a node configured with no role or capabilities",
            ));
        }
        self.call("node.configure", Value::Object(params))
            .await
            .map(drop)
    }

    /// Calls `method` on the node.
    pub async fn call(&self, method: &str, params: Value) -> Result<Value, Fault> {
        match self.peer.call(method, params).await {
            Ok(result) => Ok(result),
            Err(CallError::Rpc(error)) => Err(Fault {
                code: error.code(),
                message: error.message().to_owned(),
                data: error
                    .data()
                    .and_then(|raw| serde_json::from_str(raw.get()).ok()),
            }),
            Err(CallError::Closed) => Err(self.ended()),
        }
    }

    /// What a call to a node that has ended fails with.
    pub fn ended(&self) -> Fault {
        Fault::new(502, format!("The node on {} ended.", self.target))
    }

    /// Has `callee` answer every `turn.callback` the node makes for `turn` from now on.
    pub fn answering(&self, turn: &str, callee: Callee) {
        locked(&self.callee).insert(turn.to_owned(), callee);
    }

    /// Answers no more `turn.callback` for `turn`.
    pub fn unanswering(&self, turn: &str) {
        locked(&self.callee).remove(turn);
    }

    /// Sends the node a notification.
    pub fn notify(&self, method: &str, params: Value) {
        let _ = self.peer.notify(method, params);
    }

    /// Hears what the node notifies about `key` (`exec:<exec>`, `tunnel:<tunnel>`,
    /// `turn:<turn>`, `status:<edge>` or `signal:<edge>`), until [`Node::forget`]
    /// or the node's end.
    pub fn listen(&self, key: &str) -> Heard {
        let (told, heard) = mpsc::unbounded_channel();
        let mut routes = locked(&self.routes);
        for said in routes.early.remove(key).unwrap_or_default() {
            let _ = told.send(said);
        }
        if self.peer.is_closed() {
            let _ = told.send(("closed".into(), Value::Object(Map::new())));
        } else {
            routes.live.insert(key.to_owned(), told);
        }
        heard
    }

    pub fn forget(&self, key: &str) {
        let mut routes = locked(&self.routes);
        routes.live.remove(key);
        routes.early.remove(key);
    }

    /// Release this listener without removing a replacement registered under the same key.
    pub(super) fn unlisten(&self, key: &str, heard: &mut Heard) {
        let mut routes = locked(&self.routes);
        heard.close();
        if routes
            .live
            .get(key)
            .is_some_and(|sender| sender.is_closed())
        {
            routes.live.remove(key);
        }
    }

    /// Its process id, where the controller started it on this machine.
    pub fn pid(&self) -> Option<u32> {
        if !self.local {
            return None;
        }
        locked(&self.child).as_ref().and_then(Child::id)
    }

    /// Whether its control channel has ended.
    pub fn is_ended(&self) -> bool {
        self.peer.is_closed()
    }

    /// Ends the control channel, which ends the node; one that does not go in a while is
    /// killed.
    pub fn end(&self) {
        self.peer.close();
        if let Some(mut child) = locked(&self.child).take() {
            let ending = async move {
                if tokio::time::timeout(ENDING, child.wait()).await.is_err() {
                    let _ = child.kill().await;
                }
            };
            match tokio::runtime::Handle::try_current() {
                Ok(runtime) => {
                    runtime.spawn(ending);
                }
                Err(_) => {
                    // Off the runtime (a controller ending): killed where it stands.
                    drop(ending);
                }
            }
        }
    }
}

impl Drop for Node {
    fn drop(&mut self) {
        self.end();
    }
}

/// Hands every notification of a node to whoever listens for what it names, and its
/// `turn.callback` to what answers it; any other call it makes is refused. Once its channel
/// ends, every listener is told so.
async fn route(
    mut incoming: mpsc::UnboundedReceiver<Incoming>,
    routes: Arc<Mutex<Routes>>,
    callee: Arc<Mutex<HashMap<String, Callee>>>,
    peer: Peer,
) {
    while let Some(said) = incoming.recv().await {
        match said {
            Incoming::Notification { method, params } => {
                let Some(key) = key_of(&method, &params) else {
                    continue;
                };
                let mut routes = locked(&routes);
                match routes.live.get(&key) {
                    Some(told) => {
                        let _ = told.send((method, params));
                    }
                    None if key.starts_with("exec:")
                        || key.starts_with("tunnel:")
                        || key == "turn" =>
                    {
                        let early = routes.early.entry(key).or_default();
                        if early.len() < EARLY {
                            early.push((method, params));
                        }
                    }
                    None => {}
                }
            }
            Incoming::Call(call) if call.method == "flow.callback" => {
                let line = call
                    .params
                    .get("line")
                    .and_then(Value::as_str)
                    .unwrap_or("");
                if line.len() > crate::node::flow::FLOW_CALLBACK_MAX_BYTES {
                    call.answer(Err(crate::net::lines::error(
                        413,
                        "flow.callback payload exceeds 65536 bytes.",
                    )));
                    continue;
                }
                let flow = call.params.get("flow").and_then(Value::as_str);
                let Some(answering) =
                    flow.and_then(|flow| locked(&callee).get(&format!("flow:{flow}")).cloned())
                else {
                    call.answer(Err(crate::net::lines::error(
                        404,
                        "This flow takes no callbacks.",
                    )));
                    continue;
                };
                let (asked, given_up) = (call.params.clone(), call.given_up.clone());
                tokio::spawn(async move {
                    let answer =
                        answering(asked, given_up)
                            .await
                            .map_err(|fault| match fault.data {
                                Some(data) => {
                                    crate::net::lines::error_with(fault.code, fault.message, data)
                                }
                                None => crate::net::lines::error(fault.code, fault.message),
                            });
                    call.answer(answer);
                });
            }
            Incoming::Call(call) if call.method == "turn.callback" => {
                let turn = call.params.get("turn").and_then(Value::as_str);
                let Some(answering) = turn.and_then(|turn| locked(&callee).get(turn).cloned())
                else {
                    call.answer(Err(crate::net::lines::error(
                        404,
                        "This turn takes no callbacks.",
                    )));
                    continue;
                };
                let (asked, given_up) = (call.params.clone(), call.given_up.clone());
                // Apart: a callback may take as long as the flow's answer does, and the node's
                // other notifications go on meanwhile.
                tokio::spawn(async move {
                    let answer =
                        answering(asked, given_up)
                            .await
                            .map_err(|fault| match fault.data {
                                Some(data) => {
                                    crate::net::lines::error_with(fault.code, fault.message, data)
                                }
                                None => crate::net::lines::error(fault.code, fault.message),
                            });
                    call.answer(answer);
                });
            }
            Incoming::Call(call) => {
                let why = format!("There is no method {}.", call.method);
                call.answer(Err(crate::net::lines::error(-32601, why)));
            }
        }
    }
    peer.close();
    for (_, told) in locked(&routes).live.drain() {
        let _ = told.send(("closed".into(), Value::Object(Map::new())));
    }
}

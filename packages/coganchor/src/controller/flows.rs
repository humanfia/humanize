//! Flow worker lifecycle and scoped `NodeFlow <-> NodeWork` data-edge brokering:
//! `flows.start`, `flows.stop`, `flows.grant_scope`, and bounded `flows.callback` relay.

use std::sync::{Arc, Mutex};
use std::time::Duration;

use serde_json::{Map, Value, json};
use tokio::sync::{Notify, watch};

use super::edges::Lent;
use super::link::Callee;
use super::nodes::Held;
use super::server::{Fault, Params, Session, locked};
use crate::node::Capability;
use crate::node::flow::FLOW_CALLBACK_MAX_BYTES;
use crate::transport::Target;

/// How long the node is given to say that a flow it stops is over: longer than it waits itself
/// for the processes it killed, and so short that the call is answered within 6 seconds.
const STOPPING: Duration = Duration::from_millis(5900);

/// A running flow worker owned by a controller session.
pub struct RunningFlow {
    pub handle: String,
    pub node_flow: String,
    pub node: Held,
    /// Data edges (`NodeFlow <-> NodeWork`) granted to this flow; dropped on `flows.stop`.
    grants: Mutex<Vec<Lent>>,
    /// Set to true once the session was told of its exit, or is told of nothing any more.
    over: watch::Sender<bool>,
    /// The node has not said in time that it exited.
    overdue: Notify,
}

impl RunningFlow {
    /// Stops this flow worker on the node, revoking its callback socket and all granted data edges.
    pub fn stop(&self) {
        locked(&self.grants).clear();
        self.node.unanswering(&format!("flow:{}", self.node_flow));
        self.node.forget(&format!("flow:{}", self.node_flow));
        let node = self.node.again();
        let name = self.node_flow.clone();
        if let Ok(rt) = tokio::runtime::Handle::try_current() {
            rt.spawn(async move {
                if !node.is_ended() {
                    let _ = node.call("flow.stop", json!({"flow": name})).await;
                }
            });
        }
    }
}

/// `flows.start`: launch a fenced flow worker on a target node with `--cap flow`.
pub async fn start(session: &Arc<Session>, p: &Params) -> Result<Value, Fault> {
    p.only(&[
        "target",
        "argv",
        "cwd",
        "env",
        "fence",
        "callbacks",
        "token",
    ])?;
    let target_spec = p.text("target")?;
    let target = Target::parse(&target_spec).map_err(|why| {
        Fault::params(format!(
            "flows.start takes target as a target spelling: {why}"
        ))
    })?;
    let argv = p.texts("argv")?;
    if argv.is_empty() {
        return Err(Fault::params(
            "flows.start needs argv as a non-empty array.",
        ));
    }
    let cwd = p.opt_text("cwd")?;
    let env = p.opt_object("env")?;
    let fence = p
        .opt_object("fence")?
        .ok_or_else(|| Fault::params("flows.start needs fence as an object."))?
        .clone();
    let cb_handle = p.text("callbacks")?;
    if session.controller.callbacks(&cb_handle).is_none() {
        return Err(Fault::missing(format!(
            "There is no callbacks {cb_handle}."
        )));
    }

    let node = session
        .controller
        .pool
        .attach(Capability::Flow, &target, session.controller.ice_servers())
        .await?;

    let flow_handle = session.controller.next("flow");
    let sub = session.controller.next("sub");
    let node_flow = flow_handle.clone();

    // Register bounded `flow.callback` -> `flows.callback` relay enforcing the 65536-byte limit.
    let controller = Arc::clone(&session.controller);
    let cb_for_callee = cb_handle.clone();
    let flow_for_callee = flow_handle.clone();
    let callee: Callee = Arc::new(move |params: Value, given_up| {
        let controller = Arc::clone(&controller);
        let cb_handle = cb_for_callee.clone();
        let flow_handle = flow_for_callee.clone();
        Box::pin(async move {
            let line = params
                .get("line")
                .and_then(Value::as_str)
                .unwrap_or("")
                .to_owned();
            if line.len() > FLOW_CALLBACK_MAX_BYTES {
                return Err(Fault::new(
                    413,
                    "flow.callback payload exceeds 65536 bytes.",
                ));
            }
            let Some(owner) = controller.callbacks(&cb_handle) else {
                return Err(Fault::missing(format!(
                    "There is no callbacks {cb_handle}."
                )));
            };
            let answer = owner
                .call(
                    "flows.callback",
                    json!({
                        "callbacks": cb_handle,
                        "flow": flow_handle,
                        "line": line,
                    }),
                    given_up,
                )
                .await?;
            if let Some(reply) = answer.get("line").and_then(Value::as_str)
                && reply.len() > FLOW_CALLBACK_MAX_BYTES
            {
                return Err(Fault::new(
                    413,
                    "flows.callback response exceeds 65536 bytes.",
                ));
            }
            Ok(answer)
        })
    });
    node.answering(&format!("flow:{node_flow}"), callee);

    // Subscribe to `flow.output`, `flow.fenced`, `flow.exited` notifications before `flow.start`.
    let mut heard = node.listen(&format!("flow:{node_flow}"));

    let mut req = Map::new();
    req.insert("flow".into(), Value::from(node_flow.clone()));
    req.insert("argv".into(), json!(argv));
    req.insert("fence".into(), Value::Object(fence));
    if let Some(cwd) = cwd {
        req.insert("cwd".into(), Value::from(cwd));
    }
    if let Some(env) = env {
        req.insert("env".into(), Value::Object(env));
    }

    let started = match node.call("flow.start", Value::Object(req)).await {
        Ok(res) => res,
        Err(fault) => {
            node.unanswering(&format!("flow:{node_flow}"));
            node.forget(&format!("flow:{node_flow}"));
            return Err(fault);
        }
    };

    let machine_id = node
        .hello
        .get("machine_id")
        .and_then(Value::as_str)
        .unwrap_or("")
        .to_owned();
    let uid = node.hello.get("uid").and_then(Value::as_u64).unwrap_or(0);

    let running = Arc::new(RunningFlow {
        handle: flow_handle.clone(),
        node_flow: node_flow.clone(),
        node: node.again(),
        grants: Mutex::new(Vec::new()),
        over: watch::channel(false).0,
        overdue: Notify::new(),
    });
    locked(&session.flows).insert(flow_handle.clone(), Arc::clone(&running));
    if session.is_closed()
        && let Some(flow) = locked(&session.flows).remove(&flow_handle)
    {
        // The session ended while the flow was being started: so does the flow.
        flow.stop();
    }

    // Forward node flow notifications to the daemon session.
    let session_weak = Arc::downgrade(session);
    let sub_id = sub.clone();
    let flow_id = flow_handle.clone();
    let node_ref = node.again();
    let flow = Arc::clone(&running);
    tokio::spawn(async move {
        loop {
            let said = tokio::select! {
                // First, however much is still written by what the worker left.
                biased;
                () = flow.overdue.notified() => {
                    Some(("flow.exited".into(), json!({"signal": libc::SIGKILL})))
                }
                said = heard.recv() => said,
            };
            let Some((method, mut params)) = said else {
                break;
            };
            let Some(session) = session_weak.upgrade() else {
                break;
            };
            if session.is_closed() {
                break;
            }
            if method == "closed" {
                locked(&session.flows).remove(&flow_id);
                session.notify("flows.exited", json!({"sub": sub_id, "exit_code": 255}));
                break;
            }
            let out_method = match method.as_str() {
                "flow.output" => "flows.output",
                "flow.fenced" => "flows.fenced",
                "flow.exited" => "flows.exited",
                _ => continue,
            };
            if let Some(obj) = params.as_object_mut() {
                obj.remove("flow");
                obj.insert("sub".into(), Value::from(sub_id.clone()));
            }
            let done = out_method == "flows.exited";
            session.notify(out_method, params);
            if done {
                locked(&session.flows).remove(&flow_id);
                break;
            }
        }
        node_ref.unanswering(&format!("flow:{node_flow}"));
        node_ref.forget(&format!("flow:{node_flow}"));
        flow.over.send_replace(true);
    });

    let mut result = json!({
        "flow": flow_handle,
        "sub": sub,
        "machine_id": machine_id,
        "uid": uid,
    });
    if let Some(pid) = started.get("pid").and_then(Value::as_i64) {
        result["pid"] = json!(pid);
    }
    if let Some(backend) = started.get("backend").and_then(Value::as_str) {
        result["backend"] = json!(backend);
    }
    Ok(result)
}

/// `flows.stop`: stop a running flow worker and revoke its callback socket and data-edge grants.
/// Answered once `flows.exited` was sent of it, with how many of its processes are `left`.
pub async fn stop(session: &Arc<Session>, p: &Params) -> Result<Value, Fault> {
    p.only(&["flow"])?;
    let handle = p.text("flow")?;
    let running = locked(&session.flows)
        .get(&handle)
        .cloned()
        .ok_or_else(|| Fault::missing(format!("There is no flow {handle}.")))?;
    locked(&running.grants).clear();
    // What it asks is answered until it is over: cut off, it would take its session for gone.
    let mut over = running.over.subscribe();
    let stopped = tokio::time::timeout(STOPPING, async {
        let asked = json!({"flow": running.node_flow});
        let stopped = running.node.call("flow.stop", asked).await;
        // Its end came before that answer, or, where the node has ended, comes with that.
        let _ = over.wait_for(|over| *over).await;
        stopped
    })
    .await;
    let said = match stopped {
        Ok(Ok(said)) => said,
        // It ended meanwhile, or with its node: what was told says so.
        Ok(Err(_)) => return Ok(json!({})),
        Err(_) => {
            running.overdue.notify_one();
            let _ = over.wait_for(|over| *over).await;
            return Err(Fault::internal(
                "the flow's node does not say that its processes are gone",
            ));
        }
    };
    let left = said.get("left").and_then(Value::as_u64);
    Ok(left.map_or_else(|| json!({}), |left| json!({"left": left})))
}

/// `flows.grant_scope`: broker a direct `NodeFlow <-> NodeWork` TLS 1.3 PSK / WebRTC / Relay
/// data edge and bind the target `Env` scope to the running flow worker.
pub async fn grant_scope(session: &Arc<Session>, p: &Params) -> Result<Value, Fault> {
    p.only(&["flow", "anchor"])?;
    let flow_handle = p.text("flow")?;
    let anchor_handle = p.text("anchor")?;

    let running = locked(&session.flows)
        .get(&flow_handle)
        .cloned()
        .ok_or_else(|| Fault::missing(format!("There is no flow {flow_handle}.")))?;
    let anchor = locked(&session.anchors)
        .get(&anchor_handle)
        .cloned()
        .ok_or_else(|| Fault::missing(format!("There is no anchor {anchor_handle}.")))?;

    let target_desc = anchor.scoped.anchor().target.clone();
    let edge_name_gen = || session.controller.next("edge");
    let lent = session
        .controller
        .edges
        .lend(
            &running.node,
            anchor.scoped.anchor(),
            edge_name_gen,
            &target_desc,
            session.controller.ice_servers(),
        )
        .await?;

    let grant_id = session.controller.next("grant");
    let edge_name = lent.name().to_owned();
    let scope_name = anchor.scoped.name().to_owned();
    let exports = anchor.scoped.exports.clone();

    let granted = running
        .node
        .call(
            "flow.grant_scope",
            json!({
                "flow": running.node_flow,
                "grant": grant_id,
                "edge": edge_name,
                "scope": scope_name,
                "exports": exports,
            }),
        )
        .await?;

    locked(&running.grants).push(lent);
    Ok(granted)
}

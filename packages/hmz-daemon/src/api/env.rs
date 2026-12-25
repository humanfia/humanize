//! `env.*`: the desk of an epic's environments, which its host carries out.

use serde_json::Value;

use super::Ask;
use crate::rpc::RpcResult;

methods! {
    "env.list" => asks,
    "env.stat" => asks,
    "env.read" => asks,
    "env.find" => asks,
    "env.search" => asks,
    "env.write" => asks,
    "env.mkdir" => asks,
    "env.rename" => asks,
    "env.remove" => asks,
    "env.term.open" => asks,
    "env.term.input" => asks,
    "env.term.resize" => asks,
    "env.term.ack" => asks,
    "env.term.close" => asks,
    "env.term.list" => asks,
    "env.git.status" => asks,
    "env.git.diff" => asks,
    "env.git.log" => asks,
    "env.git.stage" => asks,
    "env.git.unstage" => asks,
    "env.git.discard" => asks,
    "env.git.commit" => asks,
    "env.git.snapshots" => asks,
    "env.git.rewind" => asks,
}

/// Asks the host attached, by the method's whole name.
async fn asks(ask: Ask) -> RpcResult {
    let sub = ask.session.subscription(ask.text("sub"))?;
    let mut said = ask.but(&["sub", "idem"]);
    said.insert("do".into(), Value::from(ask.method.as_str()));
    sub.hosted.ask(sub.client(), said).await
}

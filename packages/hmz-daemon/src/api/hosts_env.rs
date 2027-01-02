//! `hosts.env.*`: the environments of an epic, for whoever is not attached.

use serde_json::Value;

use super::{Ask, workspace};
use crate::desk::outside::NO_FLOW;
use crate::rpc::{RpcError, RpcResult};

methods! {
    "hosts.env.list" => asks,
    "hosts.env.read" => asks,
    "hosts.env.write" => asks,
    "hosts.env.exec" => asks,
    "hosts.env.grep" => asks,
}

/// Asks the host of a workspace, by the method's whole name, starting none.
async fn asks(ask: Ask) -> RpcResult {
    let at = workspace::named(&ask, true)?;
    let slot = workspace::slot(ask.said("slot"), false)?;
    let hosted = ask.app.hosts.get(&at, &slot);
    let hosted = hosted.ok_or_else(|| {
        let kept_from = ask.app.hosts.kept_from(&at, &slot);
        kept_from.unwrap_or_else(|| RpcError::conflict(NO_FLOW))
    })?;
    let mut said = ask.but(&["workspace", "slot", "idem"]);
    said.insert("do".into(), Value::from(ask.method.as_str()));
    hosted.env(said).await
}

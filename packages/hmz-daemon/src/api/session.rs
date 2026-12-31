//! `session.*` and `rpc.discover`: what a client says first, and the contract itself.

use serde_json::{Value, json};

use super::Ask;
use crate::catalogue::Releases;
use crate::rpc::{PROTOCOL_VERSION, RpcError, RpcResult, catalog, check_protocol_compat};

methods! {
    "session.hello" => hello,
    "rpc.discover" => discover,
}

/// What a flow runner says it is, which only one on this daemon's own socket may.
const RUNNER: &str = "runner";
/// What Ai-chan says she is, on her scoped link alone.
const AI: &str = "ai-chan";

async fn hello(ask: Ask) -> RpcResult {
    let client = &ask.params["client"];
    if let Err(why) = check_protocol_compat(ask.text("protocol")) {
        if ask.session.local() && client["kind"] == RUNNER {
            ask.app.hosts.refuses(client["name"].as_str().unwrap_or(""));
        }
        return Err(why);
    }
    let (Some(name), Some(kind)) = (client["name"].as_str(), client["kind"].as_str()) else {
        let why = "session.hello takes client as {name, kind}.";
        return Err(RpcError::invalid_params(why));
    };
    let session = &ask.session;
    if session.reach.is_some() && kind != AI {
        return Err(RpcError::forbidden("This link is Ai-chan's."));
    }
    if session.reach.is_none() && kind == AI {
        return Err(RpcError::forbidden("Only Ai-chan says hello as ai-chan."));
    }
    if kind == RUNNER && !session.local() {
        return Err(RpcError::forbidden(super::runners::LOCAL));
    }
    match &session.reach {
        Some(reach) => session.named(&format!("Ai-chan#{}", reach.id), kind),
        None => session.named(name, kind),
    }
    let wsl = std::env::var("WSL_DISTRO_NAME").ok();
    Ok(json!({
        "version": env!("CARGO_PKG_VERSION"),
        "protocol": PROTOCOL_VERSION,
        "machine": crate::places::machine_name(),
        "wsl": wsl.filter(|one| !one.is_empty()),
        "newer": ask.app.part::<Releases>().newer(ask.flag("newest")).await,
        "device": session.device,
        "daemon": ask.app.places.daemon_id().map_err(|why| RpcError::internal(format!("{why:#}")))?,
    }))
}

async fn discover(_ask: Ask) -> RpcResult {
    Ok(Value::clone(&catalog().doc))
}

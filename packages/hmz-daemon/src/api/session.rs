//! `session.*` and `rpc.discover`: what a client says first, and the contract itself.

use serde_json::{Value, json};

use super::Ask;
use crate::lifecycle;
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
    check_protocol_compat(ask.text("protocol"))?;
    let client = &ask.params["client"];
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
    let machine = nix::unistd::gethostname().unwrap_or_default();
    let machine = machine.to_string_lossy();
    let wsl = std::env::var("WSL_DISTRO_NAME").ok();
    Ok(json!({
        "version": env!("CARGO_PKG_VERSION"),
        "protocol": PROTOCOL_VERSION,
        "machine": machine.split('.').next(),
        "wsl": wsl.filter(|one| !one.is_empty()),
        "newer": lifecycle::newer(&ask.app.places),
        "device": session.device,
        "daemon": ask.app.places.daemon_id().map_err(|why| RpcError::internal(format!("{why:#}")))?,
    }))
}

async fn discover(_ask: Ask) -> RpcResult {
    Ok(Value::clone(&catalog().doc))
}

#[cfg(test)]
mod tests {
    use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};

    use super::*;
    use crate::api::DaemonApp;
    use crate::places::Places;
    use crate::session::{Carried, Sessions};

    /// openrpc.json `session.hello`, `newer`: the release this machine has heard of, while it is
    /// later than the daemon's own.
    #[tokio::test]
    async fn hello_says_which_release_is_newer() {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        let kept = places.releases_json();
        std::fs::create_dir_all(kept.parent().unwrap()).unwrap();
        let app = DaemonApp::new(places);

        for (latest, newer) in [("1.3.0", "1.3.0"), ("1.2.0", "")] {
            std::fs::write(&kept, json!({"latest": latest}).to_string()).unwrap();
            let (mut ours, theirs) = tokio::io::duplex(1 << 16);
            let theirs = tokio::io::split(theirs);
            Sessions::admit(&app, theirs, Carried::local(), || true).unwrap();
            let params =
                json!({"protocol": PROTOCOL_VERSION, "client": {"name": "x", "kind": "cli"}});
            let call =
                json!({"jsonrpc": "2.0", "id": 1, "method": "session.hello", "params": params});
            ours.write_all(format!("{call}\n").as_bytes())
                .await
                .unwrap();
            let mut said = String::new();
            BufReader::new(ours).read_line(&mut said).await.unwrap();
            let said: Value = serde_json::from_str(&said).unwrap();
            assert_eq!(said["result"]["newer"], newer, "{said}");
        }
    }
}

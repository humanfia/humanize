//! `env.*`: the desk of an epic's environments, which its host carries out.

use serde_json::{Map, Value};

use super::Ask;
use crate::rpc::{RpcError, RpcResult};
use crate::store::settings::read_settings_json;

const NO_TERMINALS: &str = "Terminals are off for sessions authenticated by a secret; turn on \
                            envs.paired_terminals.";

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
    "env.term.open" => types,
    "env.term.input" => types,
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
    "env.git.rewind" => rewinds,
}

/// Asks what runs whatever is typed, which a session admitted by a secret may only where its user
/// says so.
async fn types(ask: Ask) -> RpcResult {
    ask.session.subscription(ask.text("sub"))?;
    if !ask.session.trusted() {
        // A file that cannot be read turns nothing on, and its path is not a device's to know.
        let settings = read_settings_json(&ask.app.places.settings_toml());
        if !settings.is_ok_and(|held| held["envs"]["paired_terminals"] == true) {
            return Err(RpcError::conflict(NO_TERMINALS));
        }
    }
    asks(ask).await
}

/// Rewinds with no turn open there, be it one of another host than the one attached: that one is
/// told of theirs, and theirs wait to begin until it has answered.
async fn rewinds(ask: Ask) -> RpcResult {
    let sub = ask.session.subscription(ask.text("sub"))?;
    let rewinding = ask.app.hosts.rewinds(&sub.hosted, ask.text("env")).await?;
    let mut said = asked(&ask);
    said.insert("working".into(), rewinding.working.clone());
    sub.hosted.ask(sub.client(), said).await
}

/// Asks the host attached, by the method's whole name.
async fn asks(ask: Ask) -> RpcResult {
    let sub = ask.session.subscription(ask.text("sub"))?;
    sub.hosted.ask(sub.client(), asked(&ask)).await
}

fn asked(ask: &Ask) -> Map<String, Value> {
    let mut said = ask.but(&["sub", "idem"]);
    said.insert("do".into(), Value::from(ask.method.as_str()));
    said
}

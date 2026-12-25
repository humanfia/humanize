//! `secrets.*`: the secrets other machines come in under, managed over a trusted route.

use super::Ask;
use serde_json::json;

use crate::rpc::{RpcError, RpcResult};
use crate::store::secrets as store;

methods! {
    "secrets.list" => list,
    "secrets.generate" => generate,
    "secrets.rotate" => rotate,
    "secrets.revoke" => revoke,
}

fn trusted(ask: &Ask) -> Result<(), RpcError> {
    if ask.session.trusted() {
        return Ok(());
    }
    let why = "Secrets are managed over a trusted route.";
    Err(RpcError::forbidden(why))
}

async fn list(ask: Ask) -> RpcResult {
    trusted(&ask)?;
    store::list(&ask.app.places.secrets_json())
}

async fn generate(ask: Ask) -> RpcResult {
    trusted(&ask)?;
    store::generate(&ask.app.places.secrets_json(), ask.text("name"))
}

async fn rotate(ask: Ask) -> RpcResult {
    changed(&ask, store::rotate)
}

async fn revoke(ask: Ask) -> RpcResult {
    changed(&ask, store::revoke)?;
    Ok(json!({}))
}

/// Changes a secret, and closes every session that came in under the value it had.
fn changed(ask: &Ask, change: fn(&std::path::Path, &str) -> RpcResult) -> RpcResult {
    trusted(ask)?;
    let (at, name) = (ask.app.places.secrets_json(), ask.text("name"));
    let gone = store::identity(&at, name);
    let said = change(&at, name)?;
    if let Some(gone) = gone {
        ask.app.sessions.rekeyed(&gone);
    }
    Ok(said)
}

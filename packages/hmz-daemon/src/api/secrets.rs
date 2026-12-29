//! `secrets.*`: the secrets other machines come in under, managed over a trusted route.

use serde_json::json;

use super::Ask;
use crate::rpc::{RpcError, RpcResult};
use crate::session;
use crate::store::secrets::Secrets;

methods! {
    "secrets.list" => list,
    "secrets.generate" => generate,
    "secrets.rotate" => rotate,
    "secrets.revoke" => revoke,
}

/// Reads or writes the secrets for a session trusted to, off the threads that serve the others.
async fn kept(
    ask: Ask,
    does: impl FnOnce(&Ask, &Secrets) -> RpcResult + Send + 'static,
) -> RpcResult {
    if !ask.session.trusted() {
        let why = "Secrets are managed over a trusted route.";
        return Err(RpcError::forbidden(why));
    }
    let done = session::aside(move || does(&ask, &ask.app.part::<Secrets>()));
    done.await
        .unwrap_or_else(|why| Err(RpcError::internal(why.to_string())))
}

async fn list(ask: Ask) -> RpcResult {
    kept(ask, |_, secrets| Ok(secrets.listed())).await
}

async fn generate(ask: Ask) -> RpcResult {
    let does = |ask: &Ask, secrets: &Secrets| {
        let name = ask.text("name");
        Ok(json!({"name": name, "secret": secrets.generate(name)?.text}))
    };
    kept(ask, does).await
}

async fn rotate(ask: Ask) -> RpcResult {
    let does = |ask: &Ask, secrets: &Secrets| {
        let name = ask.text("name");
        let changed = secrets.rotate(name)?;
        closes(ask, changed.gone);
        Ok(json!({"name": name, "secret": changed.text}))
    };
    kept(ask, does).await
}

async fn revoke(ask: Ask) -> RpcResult {
    let does = |ask: &Ask, secrets: &Secrets| {
        closes(ask, secrets.revoke(ask.text("name"))?);
        Ok(json!({}))
    };
    kept(ask, does).await
}

/// Closes every session let in under a value no longer held.
fn closes(ask: &Ask, gone: Option<String>) {
    if let Some(gone) = gone {
        ask.app.sessions.rekeyed(&gone);
    }
}

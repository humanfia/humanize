//! `runs.trace` to `runs.span`: what an epic did, as it is traced.

use std::sync::Arc;

use serde_json::{Value, json};

use super::{Ask, DaemonApp};
use crate::rpc::{RpcError, RpcResult};
use crate::trace::runs::Runs;

methods! {
    "runs.trace" => trace,
    "runs.traced" => traced,
    "runs.timeline" => timeline,
    "runs.span" => span,
}

async fn trace(ask: Ask) -> RpcResult {
    let runs = ask.app.part::<Runs>();
    let ran = runs.named(ask.text("name")).await?;
    let sessions = runs.transcripts(&ran).await?;
    Ok(json!({ "sessions": *sessions }))
}

async fn traced(ask: Ask) -> RpcResult {
    let runs = ask.app.part::<Runs>();
    let ran = runs.named(ask.text("name")).await?;
    let window = (ask.text("start"), ask.text("end"));
    let keep = ask.params.get("keep") != Some(&Value::Bool(false));
    let traced = runs.traced(&ran, window, keep).await?;
    let handle = handed(&ask.app, &traced.filename, &traced.text).await?;
    // Kept last: one that could not be handed over is gathered again.
    if let Err(why) = Runs::keeps(&traced) {
        let _ = ask.app.files.close(&handle).await;
        return Err(why);
    }
    Ok(json!({
        "at": traced.at.unwrap_or_default(),
        "handle": handle,
        "filename": traced.filename,
        "size": traced.text.len(),
    }))
}

/// A handle that reads some text as a file of a name.
async fn handed(app: &Arc<DaemonApp>, name: &str, text: &str) -> Result<String, RpcError> {
    let made = app.files.create(name, text.len() as u64).await?;
    let handle = made["handle"].as_str().unwrap_or_default().to_owned();
    let at = app.files.take_path(&handle).await;
    let written = match at {
        Some(at) => tokio::fs::write(at, text).await,
        None => Err(std::io::ErrorKind::NotFound.into()),
    };
    if let Err(why) = written {
        let _ = app.files.close(&handle).await;
        return Err(RpcError::internal(why.to_string()));
    }
    Ok(handle)
}

async fn timeline(ask: Ask) -> RpcResult {
    let runs = ask.app.part::<Runs>();
    let ran = runs.named(ask.text("name")).await?;
    Ok(runs.timeline(&ran).await?.document.clone())
}

async fn span(ask: Ask) -> RpcResult {
    let runs = ask.app.part::<Runs>();
    let ran = runs.named(ask.text("name")).await?;
    let text = |name: &str| match &ask.params[name] {
        Value::String(said) => said.clone(),
        said => said.to_string(),
    };
    runs.span(&ran, &text("id"), &text("layout")).await
}

//! `runs.trace` to `runs.span`: what an epic did, as it is traced.

use serde_json::{Value, json};

use super::Ask;
use super::files::aside;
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
    aside(move || {
        let handle = handed(&ask, &traced.text).map_err(|why| {
            RpcError::internal(format!("The trace cannot be handed over: {why}."))
        })?;
        // Kept last: one that could not be handed over is gathered again.
        if let Err(why) = Runs::keeps(&traced) {
            let _ = ask.app.files.close(&ask.session, &handle);
            return Err(why);
        }
        Ok(json!({
            "at": traced.at.unwrap_or_default(),
            "handle": handle,
            "filename": traced.filename,
            "size": traced.text.len(),
        }))
    })
    .await
}

/// A read handle of the session that asks, on some text.
fn handed(ask: &Ask, text: &str) -> std::io::Result<String> {
    let scratch = ask.app.files.scratch()?;
    let at = scratch.path().join("trace");
    std::fs::write(&at, text)?;
    let file = std::fs::File::open(at)?;
    ask.app.files.reading(&ask.session, file, Some(scratch))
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

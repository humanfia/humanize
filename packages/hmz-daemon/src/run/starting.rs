//! `epic.start`: an epic checked here, where a client is told of all that is wrong with it at
//! once, and then started by its host.

use std::path::Path;
use std::sync::atomic::{AtomicBool, Ordering};

use serde_json::{Map, Value, json};

use super::admission::{Grounds, check, conflict};
use super::remembering::{Setup, remembers};
use super::setting::Settings;
use super::specs::parse_envs;
use super::waking::beside;
use super::{budget, drivers::Machines, parts};
use crate::api::Ask;
use crate::rpc::{RpcError, RpcResult};
use crate::session::lock;

/// Checks an epic to start before its host is asked to, and what is to be remembered of it. One
/// naming no flow is left to the host to refuse, and one of a flow fetched from another machine
/// to it to check.
pub async fn checks(
    grounds: &Grounds,
    workspace: &Path,
    said: &Map<String, Value>,
) -> Result<Option<Setup>, RpcError> {
    match said.get("flow_env") {
        None | Some(Value::Null) => {}
        Some(Value::String(at)) if at.is_empty() => {}
        Some(Value::String(at)) => {
            let settings = Settings::read(&grounds.places);
            let given = [format!("flow_env={at}")];
            parse_envs(&given, &*grounds.drivers, &Machines::of(&settings.held))
                .map_err(RpcError::bad_request)?;
        }
        Some(_) => return Err(RpcError::bad_request("flow_env must be a string.")),
    }
    let flow = said.get("flow").and_then(Value::as_str).unwrap_or("");
    if flow.is_empty() {
        return Ok(None);
    }
    let refused = |mut why: RpcError| {
        why.code = conflict(why.code);
        why
    };
    let mut declared = None;
    if !flow.starts_with("git+") {
        let checked = check(grounds, workspace, said).await.map_err(refused)?;
        declared = Some(checked.1.declared().1.clone());
    }
    if said.get("remember") != Some(&Value::Bool(true)) {
        return Ok(None);
    }
    let setup = remembers(grounds, workspace, said, declared).await;
    setup.map(Some).map_err(refused)
}

pub async fn start(ask: Ask) -> RpcResult {
    let sub = ask.session.subscription(ask.text("sub"))?;
    let hosted = &sub.hosted;
    if hosted.slot.starts_with("chat:") {
        // Before the flow is looked for: a chat host starts no flow of any name.
        return Err(RpcError::conflict("a chat is started with chat.start"));
    }
    let mut said = ask.but(&["sub", "idem", "attempt"]);
    // What the start is called is the one its frontend attached with, and once.
    let attempt = std::mem::take(&mut *lock(&sub.attempt));
    let workspace = Path::new(&hosted.workspace);
    let places = &ask.app.places;
    let _handing = if attempt.is_empty() {
        None
    } else {
        Some(ask.app.hosts.handing(&hosted.workspace, &attempt, &sub)?)
    };
    let settings = Settings::read(places);
    let asked = said.get("budget").and_then(Value::as_object);
    let asked = asked.and_then(|said| budget::read(said).ok());
    // Where it cannot be known, a runner that could hold no limit strictly takes no start.
    let known = settings.strict(&asked.unwrap_or_default()).is_ok();
    let strict = json!({"strict_cost_caps": true});
    hosted.starts_epics(if known { &settings.held } else { &strict })?;
    let grounds = parts::checking(&ask.app, workspace);
    let checked = said.clone();
    said.insert("do".into(), json!("start"));
    if !attempt.is_empty() {
        said.insert("attempt".into(), json!(attempt));
    }
    let client = sub.client();
    let meant = said.clone();
    let flow = checked.get("flow").and_then(Value::as_str).unwrap_or("");
    // A flow of another machine is not checked here, nor one that is not named.
    let is_checked = AtomicBool::new(flow.is_empty() || flow.starts_with("git+"));
    let starts = async {
        let setup = checks(&grounds, workspace, &checked).await?;
        is_checked.store(true, Ordering::Relaxed);
        Ok::<_, RpcError>((setup, hosted.ask(client, said).await?))
    };
    // Kept until the start is answered, or refused here.
    let readies = async {
        if !is_checked.load(Ordering::Relaxed) {
            hosted.readies(client, &meant).await;
        }
    };
    let (setup, mut answer) = beside(starts, readies).await?;
    if let Some(setup) = setup {
        let written = setup.write(places, workspace).await;
        written.map_err(|why| {
            let run = &answer["run"];
            let said = format!("Epic {run} started, and is not remembered: {}", why.message);
            RpcError::new(why.code, said)
        })?;
    }
    answer["slot"] = json!(hosted.slot);
    answer["workspace"] = json!(hosted.workspace);
    Ok(answer)
}

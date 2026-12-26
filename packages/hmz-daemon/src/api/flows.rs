//! `flows.*`: the flows of a workspace, what each declares, and what one is set up with.

use std::path::PathBuf;

use serde_json::{Map, Value};

use super::workspace::{absolute, named, resolved};
use super::{Ask, DaemonApp, Part};
use crate::flow_names::serving::{Serving, Whose};
use crate::rpc::{RpcError, RpcResult};

methods! {
    "flows.list" => list,
    "flows.get" => get,
    "flows.backends" => backends,
    "flows.setup" => setup,
    "flows.check" => check,
    "flows.parse" => parse,
    "flows.params" => params,
    "flows.fork" => fork,
}

/// Where what only another part of the daemon knows is put in place.
impl Part for Serving {
    fn new(app: &DaemonApp) -> Self {
        Self::new(&app.places)
    }
}

/// The workspace of a call that only reads, whether or not it is there; the home directory, whose
/// own flows are the user's already, where it names none.
fn whose(ask: &Ask) -> Result<Whose, RpcError> {
    let said = ask.said("workspace");
    Ok(Whose {
        workspace: resolved(&absolute(said.unwrap_or("~"))?).into(),
        own: said.is_some(),
    })
}

fn said(ask: &Ask) -> Map<String, Value> {
    ask.but(&["workspace"])
}

async fn list(ask: Ask) -> RpcResult {
    Ok(ask.app.part::<Serving>().listed(whose(&ask)?).await)
}

async fn get(ask: Ask) -> RpcResult {
    let flows = ask.app.part::<Serving>();
    flows.got(whose(&ask)?, ask.text("name")).await
}

async fn params(ask: Ask) -> RpcResult {
    let given = ask.params["params"].as_object().cloned();
    let flows = ask.app.part::<Serving>();
    let given = given.unwrap_or_default();
    flows.params(whose(&ask)?, ask.text("flow"), given).await
}

async fn backends(ask: Ask) -> RpcResult {
    let flows = ask.app.part::<Serving>();
    flows.backends(&whose(&ask)?.workspace).await
}

async fn parse(ask: Ask) -> RpcResult {
    let flows = ask.app.part::<Serving>();
    flows.parsed(&whose(&ask)?.workspace, &said(&ask)).await
}

async fn setup(ask: Ask) -> RpcResult {
    let workspace = PathBuf::from(named(&ask, false)?);
    let flows = ask.app.part::<Serving>();
    flows.setup(&workspace, &said(&ask)).await
}

async fn check(ask: Ask) -> RpcResult {
    let workspace = PathBuf::from(named(&ask, false)?);
    let flows = ask.app.part::<Serving>();
    flows.checked(&workspace, &said(&ask)).await
}

async fn fork(ask: Ask) -> RpcResult {
    let workspace = PathBuf::from(named(&ask, false)?);
    let flows = ask.app.part::<Serving>();
    flows.forked(&workspace, ask.text("flow")).await
}

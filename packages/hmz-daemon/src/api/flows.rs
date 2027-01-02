//! `flows.*`: what a flow declares, and what one is set up with.

use std::path::{Path, PathBuf};
use std::sync::Arc;

use serde_json::{Map, Value};

use super::workspace::{absolute, named, resolved};
use super::{Ask, DaemonApp, Part};
use crate::flow::{Declaring, Workers};
use crate::flow_names::agents::Agents;
use crate::flow_names::finding::Finding;
use crate::flow_names::serving::{Asked, Serving};
use crate::flow_names::starts::Starts;
use crate::rpc::{RpcError, RpcResult};
use crate::run::parts::checking;
use crate::run::waking::beside;
use crate::seam::flow::Flows;
use crate::seam::reach::SystemClock;

methods! {
    "flows.get" => get,
    "flows.backends" => backends,
    "flows.setup" => setup,
    "flows.check" => check,
    "flows.parse" => parse,
    "flows.params" => params,
}

impl Part for Serving {
    fn new(app: &DaemonApp) -> Self {
        let places = app.places.clone();
        let flows: Arc<dyn Flows> = Arc::new(Finding::new(&places));
        let asked = places.clone();
        let workers = app.part::<Workers>();
        Self {
            places,
            flows,
            declares: Arc::new(move |workspace: &Path, far| {
                Arc::new(Declaring {
                    places: asked.clone(),
                    workspace: workspace.to_owned(),
                    clock: Arc::new(SystemClock),
                    workers: workers.clone(),
                    far,
                })
            }),
            installed: Arc::new(Agents(app.part())),
        }
    }
}

/// The workspace of a call that only reads, whether or not it is there; the home directory where
/// it names none.
fn workspace_of(ask: &Ask) -> Result<PathBuf, RpcError> {
    let said = ask.said("workspace");
    Ok(resolved(&absolute(said.unwrap_or("~"))?).into())
}

/// The flow a call names, and where it is read.
fn asked(ask: &Ask) -> Result<Asked, RpcError> {
    let flow_env = ask.params["flow_env"].as_str().map(str::to_owned);
    Ok(Asked {
        workspace: workspace_of(ask)?,
        flow: ask.text("flow").to_owned(),
        flow_env: flow_env.filter(|one| !one.trim().is_empty()),
    })
}

fn said(ask: &Ask) -> Map<String, Value> {
    ask.but(&["workspace"])
}

async fn get(ask: Ask) -> RpcResult {
    let flows = ask.app.part::<Serving>();
    let load = ask.params["load"].as_bool().unwrap_or(false);
    flows.got(asked(&ask)?, load).await
}

async fn params(ask: Ask) -> RpcResult {
    let given = ask.params["params"].as_object().cloned();
    let flows = ask.app.part::<Serving>();
    let given = given.unwrap_or_default();
    flows.params(asked(&ask)?, given).await
}

async fn backends(ask: Ask) -> RpcResult {
    let flows = ask.app.part::<Serving>();
    flows.backends(&workspace_of(&ask)?).await
}

async fn parse(ask: Ask) -> RpcResult {
    let flows = ask.app.part::<Serving>();
    flows.parsed(&workspace_of(&ask)?, &said(&ask)).await
}

async fn setup(ask: Ask) -> RpcResult {
    let workspace = PathBuf::from(named(&ask, false)?);
    let flows = ask.app.part::<Serving>();
    flows.setup(&workspace, &said(&ask)).await
}

async fn check(ask: Ask) -> RpcResult {
    let workspace = PathBuf::from(named(&ask, false)?);
    let flows = ask.app.part::<Serving>();
    let starts = Starts {
        grounds: checking(&ask.app, &workspace),
    };
    let said = said(&ask);
    let checked = flows.checked(&workspace, &said, &starts);
    beside(checked, starts.grounds.wakes(&said, true)).await
}

//! `flows.*`: the flows of a workspace, what each declares, and what one is set up with.

use std::path::{Path, PathBuf};
use std::sync::Arc;

use serde_json::{Map, Value};

use super::workspace::{absolute, named, resolved};
use super::{Ask, DaemonApp, Part};
use crate::flow::{Declaring, Workers};
use crate::flow_names::agents::Agents;
use crate::flow_names::finding::Finding;
use crate::flow_names::serving::{Serving, Whose};
use crate::flow_names::starts::Starts;
use crate::rpc::{RpcError, RpcResult};
use crate::run::parts::checking;
use crate::run::waking::beside;
use crate::seam::flow::Flows;
use crate::seam::reach::SystemClock;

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

impl Part for Serving {
    fn new(app: &DaemonApp) -> Self {
        let places = app.places.clone();
        let flows: Arc<dyn Flows> = Arc::new(Finding::new(&places));
        let asked = (places.clone(), flows.clone());
        let workers = app.part::<Workers>();
        Self {
            places,
            flows,
            declares: Arc::new(move |workspace: &Path| {
                Arc::new(Declaring {
                    places: asked.0.clone(),
                    flows: asked.1.clone(),
                    workspace: workspace.to_owned(),
                    clock: Arc::new(SystemClock),
                    workers: workers.clone(),
                })
            }),
            installed: Arc::new(Agents(app.part())),
        }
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
    let starts = Starts {
        grounds: checking(&ask.app, &workspace),
    };
    let said = said(&ask);
    let checked = flows.checked(&workspace, &said, &starts);
    beside(checked, starts.grounds.wakes(&said, true)).await
}

async fn fork(ask: Ask) -> RpcResult {
    let workspace = PathBuf::from(named(&ask, false)?);
    let flows = ask.app.part::<Serving>();
    flows.forked(&workspace, ask.text("flow")).await
}

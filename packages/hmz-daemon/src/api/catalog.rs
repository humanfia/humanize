//! `catalog.list`: the flows a catalogue lists, to be looked at. Beside it, what the families that
//! install drivers share.

use std::collections::HashMap;
use std::path::PathBuf;

use futures_util::StreamExt;
use serde_json::{Value, json};

use super::{Ask, DaemonApp, workspace};
use crate::catalog::Catalog;
use crate::catalog::listing::{self, Listed};
use crate::catalog::names::plain;
use crate::catalog::scan::Skipped;
use crate::flow_ids::fetching::{self, Machine};
use crate::flow_ids::{FlowId, escaped};
use crate::flow_names::finding::CATALOGUE;
use crate::flow_refs::{FlowRef, parse};
use crate::rpc::{RpcError, RpcResult};

methods! {
    "catalog.list" => list,
}

/// What there is for the workspace a call names, or for this machine alone where it names none.
pub fn catalog(ask: &Ask) -> Result<Catalog, RpcError> {
    let workspace = match ask.text("workspace") {
        "" => None,
        _ => Some(PathBuf::from(workspace::named(ask, true)?)),
    };
    Ok(Catalog::new(&ask.app.places, workspace))
}

/// Why a change was not made: its call was given up, or what `why` says.
pub fn unmade(ask: &Ask, why: String) -> RpcError {
    match ask.cancelled.is_cancelled() {
        true => RpcError::cancelled(),
        false => RpcError::bad_request(why),
    }
}

/// Whether a run is going anywhere on this machine, of those in a slot that `counts`.
pub async fn is_going(app: &DaemonApp, counts: impl Fn(&str) -> bool) -> bool {
    let hosts = app.hosts.listed();
    let asked: Vec<_> = hosts.iter().filter(|one| counts(&one.slot)).collect();
    let all = futures_util::future::join_all(asked.iter().map(|one| one.status())).await;
    let going = |one: &Value| matches!(one["state"].as_str(), Some("running" | "stopping"));
    all.iter().any(going)
}

pub fn skipped(all: &[Skipped]) -> Value {
    let one = |one: &Skipped| json!({ "at": one.at.to_string_lossy(), "why": one.why });
    all.iter().map(one).collect()
}

/// The flows of the public catalogue, or of the one whose id is given: its repository fetched as a
/// flow's is, on this machine, and nothing it lists fetched or run; the tags of each repository it
/// names asked of its host, newest first.
async fn list(ask: Ask) -> RpcResult {
    let asked = match ask.text("catalog").trim() {
        "" => CATALOGUE.to_owned(),
        said => said.to_owned(),
    };
    let id = match parse(&asked) {
        Ok(FlowRef::Id { id, entry: None }) => id,
        _ => {
            let why = format!("{} is no id of a catalogue", plain(&escaped(&asked)));
            return Err(RpcError::bad_request(why));
        }
    };
    let fetched = fetching::fetch(&Machine::Here, &id, None).await;
    let fetched = fetched.map_err(|why| RpcError::not_found(why.message))?;
    let read = tokio::task::spawn_blocking(listing::read(fetched.at.as_ref())).await;
    let read = read.map_err(|why| RpcError::internal(why.to_string()))?;
    let (flows, skipped_there) = read.map_err(|why| {
        RpcError::not_found(format!(
            "{} holds no catalogue: {why}",
            plain(&escaped(&asked))
        ))
    })?;
    // The tags of each repository, asked of their hosts a few at a time; one that cannot be
    // asked lists no version, and its flows are listed all the same.
    let mut repositories: Vec<FlowId> = Vec::new();
    for one in &flows {
        if let Ok(FlowRef::Id { id, .. }) = parse(&one.id)
            && !repositories.iter().any(|had| same_repository(had, &id))
        {
            repositories.push(id);
        }
    }
    let asking = futures_util::stream::iter(repositories)
        .map(|id| async move {
            let tags = fetching::tags(&Machine::Here, &id)
                .await
                .unwrap_or_default();
            ((id.host, id.repository), tags)
        })
        .buffer_unordered(AT_ONCE)
        .collect::<HashMap<(String, String), Vec<String>>>();
    let tags = tokio::select! {
        tags = asking => tags,
        () = ask.cancelled.cancelled() => return Err(RpcError::cancelled()),
    };
    let listed: Vec<Value> = flows
        .iter()
        .map(|one| {
            let versions = match parse(&one.id) {
                Ok(FlowRef::Id { id, .. }) => tags
                    .get(&(id.host, id.repository))
                    .cloned()
                    .unwrap_or_default(),
                _ => Vec::new(),
            };
            shown(one, versions)
        })
        .collect();
    Ok(json!({
        "catalog": asked,
        "flows": listed,
        "skipped": skipped(&skipped_there),
    }))
}

/// How many hosts are asked for tags at once.
const AT_ONCE: usize = 8;

fn same_repository(one: &FlowId, other: &FlowId) -> bool {
    (&one.host, &one.repository) == (&other.host, &other.repository)
}

fn shown(one: &Listed, versions: Vec<String>) -> Value {
    json!({"id": one.id, "description": one.description, "versions": versions})
}

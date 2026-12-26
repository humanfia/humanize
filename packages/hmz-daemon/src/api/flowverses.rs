//! `flowverses.*`: where flows are fetched and installed from.

use std::path::PathBuf;
use std::sync::Arc;

use serde_json::{Map, Value, json};

use super::{Ask, DaemonApp, workspace};
use crate::catalog::index::Listed;
use crate::catalog::index::versions::default;
use crate::catalog::installing::Installed;
use crate::catalog::names::{called, plain};
use crate::catalog::program::{during, wanted};
use crate::catalog::scan::Skipped;
use crate::catalog::verses::Flowverse;
use crate::catalog::{Catalog, offloaded};
use crate::going::Going;
use crate::rpc::{RpcError, RpcResult};

methods! {
    "flowverses.list" => list,
    "flowverses.get" => get,
    "flowverses.add" => add,
    "flowverses.fetch" => fetch,
    "flowverses.remove" => remove,
    "flowverses.install" => install,
    "flowverses.uninstall" => uninstall,
}

/// Fetches every flowverse as the daemon starts, once and in the background, telling nobody.
pub fn begins(app: &Arc<DaemonApp>) {
    let catalog = Catalog::new(&app.places, None);
    let going = app.part::<Going>();
    tokio::spawn(async move {
        // What it was making is taken away before a daemon that stops is gone.
        let _held = going.hold();
        let fetches = move || {
            catalog.fetch_every();
            Ok(())
        };
        let _ = offloaded(&going.stopping(), fetches).await;
    });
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

/// Refuses a change to what is installed while an epic is going. A chat runs no flow, nor does
/// Ai-chan.
async fn idle(ask: &Ask) -> Result<(), RpcError> {
    let runs = |slot: &str| !slot.starts_with("chat:") && !slot.starts_with("ai:");
    if is_going(&ask.app, runs).await {
        // A workspace that is none is refused as that, whatever goes.
        catalog(ask)?;
        let why = "An epic is running: flows change once none is.";
        return Err(RpcError::conflict(why));
    }
    Ok(())
}

pub fn skipped(all: &[Skipped]) -> Value {
    let one = |one: &Skipped| json!({ "at": one.at.to_string_lossy(), "why": one.why });
    all.iter().map(one).collect()
}

fn source(one: &Flowverse) -> &'static str {
    match one.kind() {
        "path" => "local",
        kind => kind,
    }
}

fn installed(one: &Installed) -> Value {
    json!({
        "flow": one.called(),
        "verse": one.verse,
        "id": one.id,
        "version": one.version,
        "commit": one.commit,
        "url": plain(&one.url),
        "path": one.path,
        "skills": one.skills,
    })
}

/// Every flowverse, what is installed and newer, and the refs to flowverses passed over.
fn listed(catalog: &Catalog) -> Map<String, Value> {
    let have = catalog.installed();
    let verse = |one: &Flowverse| {
        json!({
            "name": one.name,
            "url": catalog.whence(one),
            "source": source(one),
            "origin": catalog.origin(one),
            "fetched": one.fetched,
            "fixed": one.fixed,
            "edited": one.is_edited(),
            "installed": have.iter().filter(|each| each.verse == one.name).count(),
            "error": catalog.problem(one),
        })
    };
    let verses = catalog.flowverses().into_iter();
    let verses: Vec<Value> = verses
        .filter(|one| !one.is_mine())
        .map(|one| verse(&one))
        .collect();
    let updates = catalog.updates().into_iter().map(|one| {
        json!({
            "flow": one.installed.called(),
            "from": one.installed.version,
            "to": one.version,
        })
    });
    let mut said = Map::new();
    said.insert("verses".into(), verses.into());
    said.insert("installed".into(), have.iter().map(installed).collect());
    said.insert("updates".into(), updates.collect());
    said.insert("skipped".into(), skipped(&catalog.passed_over()));
    said
}

/// Makes one change, and answers what `does` says of it beside the list.
async fn changed(
    ask: &Ask,
    does: impl FnOnce(&Catalog) -> Result<Value, String> + Send + 'static,
) -> RpcResult {
    let catalog = catalog(ask)?;
    let stopping = ask.app.part::<Going>().stopping();
    let done = offloaded(&ask.cancelled, move || {
        let Value::Object(mut said) = does(&catalog)? else {
            unreachable!("every change says an object");
        };
        // The change is made, so that it is answered in full, whoever gave the call up by now.
        said.extend(during(stopping, || listed(&catalog)));
        Ok(Value::Object(said))
    });
    done.await.map_err(|why| unmade(ask, why))
}

/// Answers what `does` finds. What a call given up had not seen by then is no answer.
async fn looked<T: Send + 'static>(
    ask: &Ask,
    does: impl FnOnce() -> T + Send + 'static,
) -> Result<T, RpcError> {
    let found = offloaded(&ask.cancelled, move || {
        let found = does();
        wanted().map(|()| found)
    });
    found
        .await
        .map_err(|why| match ask.cancelled.is_cancelled() {
            true => RpcError::cancelled(),
            false => RpcError::internal(why),
        })
}

async fn list(ask: Ask) -> RpcResult {
    let catalog = catalog(&ask)?;
    looked(&ask, move || Value::Object(listed(&catalog))).await
}

async fn get(ask: Ask) -> RpcResult {
    let catalog = catalog(&ask)?;
    let name = ask.text("name").to_owned();
    let found = looked(&ask, move || {
        let one = catalog.flowverse(&name);
        one.map(|one| described(&catalog, &one))
    });
    let found = found.await?;
    found.ok_or_else(|| RpcError::not_found(format!("There is no flowverse {}.", ask.text("name"))))
}

/// One flowverse: what it is, and each flow it lists with every version of it.
fn described(catalog: &Catalog, one: &Flowverse) -> Value {
    let index = catalog.index(one);
    let have = catalog.installed();
    let have = |id: &str| {
        let mut all = have.iter();
        let found = all.find(|each| each.verse == one.name && each.id == id);
        found.map_or("", |each| each.version.as_str())
    };
    let flow = |flow: &Listed| {
        let versions = flow.versions.iter().map(|each| {
            json!({
                "version": each.version,
                "semver": each.semver,
                "prerelease": each.prerelease,
                "ref": each.ref_,
                "commit": each.commit,
            })
        });
        let entries = flow.entries.iter().map(
            |each| json!({ "key": each.key, "name": each.name, "description": each.description }),
        );
        let chosen = default(&flow.versions);
        json!({
            "id": flow.id,
            // What it is offered under once installed, as `flowverses.install` takes it.
            "flow": called(&one.name, &flow.id),
            "kind": flow.kind,
            "name": flow.name,
            "description": flow.description,
            "url": plain(&flow.url),
            "path": flow.path,
            "installed": have(&flow.id),
            "default": chosen.map_or("", |each| each.version.as_str()),
            "versions": versions.collect::<Vec<_>>(),
            "entries": entries.collect::<Vec<_>>(),
        })
    };
    json!({
        "name": one.name,
        "url": catalog.whence(one),
        "source": source(one),
        "origin": catalog.origin(one),
        "fetched": one.fetched,
        "fixed": one.fixed,
        "edited": one.is_edited(),
        "error": index.error,
        "flows": index.flows.iter().map(flow).collect::<Vec<_>>(),
        "skipped": skipped(&index.skipped),
    })
}

async fn add(ask: Ask) -> RpcResult {
    let (url, name) = (ask.text("url").to_owned(), ask.text("name").to_owned());
    changed(&ask, move |catalog| {
        let one = catalog.add(&url, &name)?;
        Ok(json!({ "said": format!("added {}", one.name) }))
    })
    .await
}

async fn fetch(ask: Ask) -> RpcResult {
    let name = ask.text("name").to_owned();
    changed(&ask, move |catalog| {
        let one = catalog.fetch(&name)?;
        Ok(json!({ "said": format!("fetched {}", one.name) }))
    })
    .await
}

async fn remove(ask: Ask) -> RpcResult {
    idle(&ask).await?;
    let name = ask.text("name").to_owned();
    changed(&ask, move |catalog| {
        let said = if catalog.remove(&name)? {
            format!("removed {name}")
        } else {
            format!("there was no {name}")
        };
        Ok(json!({ "said": said }))
    })
    .await
}

async fn install(ask: Ask) -> RpcResult {
    idle(&ask).await?;
    let (flow, version) = (ask.text("flow").to_owned(), ask.text("version").to_owned());
    changed(&ask, move |catalog| {
        let one = catalog.install(&flow, &version)?;
        let said = format!("{} {}", one.called(), one.version);
        let said = [&[said][..], &one.stale].concat().join("; ");
        Ok(json!({ "said": said, "touched": [installed(&one)] }))
    })
    .await
}

async fn uninstall(ask: Ask) -> RpcResult {
    idle(&ask).await?;
    let flow = ask.text("flow").to_owned();
    changed(&ask, move |catalog| {
        let said = if catalog.uninstall(&flow)? {
            format!("uninstalled {flow}")
        } else {
            format!("{flow} was not installed")
        };
        Ok(json!({ "said": said }))
    })
    .await
}

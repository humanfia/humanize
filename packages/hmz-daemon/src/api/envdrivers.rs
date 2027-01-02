//! `envdrivers.*`: the env drivers installed, and what both kinds of driver are answered with.

use futures_util::future::join_all;
use serde_json::{Map, Value, json};

use super::flowverses::{catalog, is_going, skipped, unmade};
use super::{Ask, DaemonApp};
use crate::catalog::names::plain;
use crate::catalog::scan::Skipped;
use crate::catalog::{Catalog, offloaded};
use crate::places::Places;
use crate::plugins::drivers::Drivers;
use crate::plugins::finding::{Driver, Found, drivers, project};
use crate::plugins::installing::{self, Wanted};
use crate::plugins::site::site;
use crate::plugins::{Hosting, Kind, Python, hosted_for, there};
use crate::rpc::{RpcError, RpcResult};

methods! {
    "envdrivers.list" => list,
    "envdrivers.get" => get,
    "envdrivers.install" => install,
    "envdrivers.remove" => remove,
}

async fn list(ask: Ask) -> RpcResult {
    listed(&ask, Kind::Env).await.map(Value::Object)
}

async fn get(ask: Ask) -> RpcResult {
    shown(&ask, Kind::Env).await
}

async fn install(ask: Ask) -> RpcResult {
    installed(&ask, Kind::Env).await
}

async fn remove(ask: Ask) -> RpcResult {
    removed(&ask, Kind::Env).await
}

/// What a kind of driver is called where one is said, and the list of them.
fn words(kind: Kind) -> (&'static str, &'static str) {
    match kind {
        Kind::Harness => ("harness driver", "harness_drivers"),
        _ => ("env driver", "env_drivers"),
    }
}

/// The drivers found for a call, and the Python they run on, or why there is none.
struct Looked {
    found: Found,
    /// Those in the workspace's own sources, or those of them that a name is answered by.
    project: Vec<Skipped>,
    python: Hosting,
}

/// Whether what is said of a driver is another by the Python it is hosted on.
fn asks_python(one: &Driver) -> bool {
    let said = &one.plugin.manifest;
    said.exec.is_none() && (said.requires_python.is_some() || !said.dependencies.is_empty())
}

async fn looked(ask: &Ask, kind: Kind, name: Option<&str>) -> Result<Looked, RpcError> {
    let Catalog { places, workspace } = catalog(ask)?;
    let of = places.clone();
    let finds = async || {
        let places = of.clone();
        offloaded(&ask.cancelled, move || Ok(drivers(&places, kind))).await
    };
    let mut found = finds().await.map_err(RpcError::internal)?;
    // A list of harness drivers loads each of them, and waits for what they are hosted on.
    let loads = kind == Kind::Harness && name.is_none();
    let python = if loads || found.of(name).into_iter().any(asks_python) {
        let python = hosted_for(&ask.cancelled, &places).await;
        // One that does not run on it is passed over.
        found = finds().await.map_err(RpcError::internal)?;
        Hosting::Found(python)
    } else {
        Hosting::Brought(places.clone())
    };
    let name = name.map(str::to_owned);
    let looks = offloaded(&ask.cancelled, move || {
        let there = there(&places);
        Ok((project(&workspace, kind, name.as_deref()), there))
    });
    let (project, there) = looks.await.map_err(RpcError::internal)?;
    let python = match (kind, python) {
        // Nothing is said of an env driver by what it is hosted on, which is not brought for it.
        (Kind::Env, Hosting::Brought(_)) => {
            Hosting::Found(there.ok_or_else(|| "it was not looked for".to_owned().into()))
        }
        (_, python) => python,
    };
    Ok(Looked {
        found,
        project,
        python,
    })
}

/// Every driver of a kind, the ones a nearer place hides, and what was skipped.
pub async fn listed(ask: &Ask, kind: Kind) -> Result<Map<String, Value>, RpcError> {
    let Looked {
        found,
        project,
        python,
    } = looked(ask, kind, None).await?;
    let all = async |all: &[Driver]| {
        let each = all.iter().map(|one| described(&ask.app, one, &python));
        join_all(each).await
    };
    let (answered, hidden) = tokio::join!(all(&found.drivers), all(&found.shadowed));
    let mut said = Map::new();
    said.insert(words(kind).1.into(), answered.into());
    said.insert("shadowed".into(), hidden.into());
    let passed = [found.skipped, project].concat();
    said.insert("skipped".into(), skipped(&passed));
    Ok(said)
}

/// The driver a name is answered by, and every one of its id a nearer place hides.
pub async fn shown(ask: &Ask, kind: Kind) -> RpcResult {
    let name = ask.text("id");
    let Looked {
        found,
        project,
        python,
    } = looked(ask, kind, Some(name)).await?;
    let Some(one) = found.find(name) else {
        let none = || format!("There is no {} {name}.", words(kind).0);
        let why = project.into_iter().next().map_or_else(none, |one| one.why);
        return Err(RpcError::not_found(why));
    };
    let hidden = found.shadowed.iter().filter(|each| each.id() == one.id());
    let hidden = join_all(hidden.map(|each| described(&ask.app, each, &python))).await;
    let mut said = described(&ask.app, one, &python).await;
    said["shadowed"] = hidden.into();
    Ok(said)
}

/// Refuses a change while anything is going: whatever does may start a driver.
async fn idle(ask: &Ask, kind: Kind) -> Result<(), RpcError> {
    if is_going(&ask.app, |_| true).await {
        let what = words(kind).0;
        let why = format!("An epic is running: {what}s change once none is.");
        return Err(RpcError::conflict(why));
    }
    ask.app.hosts.kept_from_any(|_| true).map_or(Ok(()), Err)
}

pub async fn installed(ask: &Ask, kind: Kind) -> RpcResult {
    idle(ask, kind).await?;
    let wanted = Wanted {
        kind,
        source: ask.text("source").to_owned(),
        version: ask.text("version").to_owned(),
        catalog: catalog(ask)?,
    };
    let done = installing::install(&ask.app, wanted, &ask.cancelled).await;
    let one = done.map_err(|why| unmade(ask, why))?;
    let mut said = listed(ask, kind).await?;
    let called = match one.verse.as_str() {
        "" => one.id().to_owned(),
        verse => format!("@{verse}/{}", one.id()),
    };
    let version = one.installed.as_ref().map_or("", |kept| &kept.version);
    said.insert(
        "said".into(),
        match kind {
            Kind::Harness => json!(format!("installed {called}")),
            _ => json!(format!("installed {called} {version}")),
        },
    );
    let places = ask.app.places.clone();
    let python = Hosting::Brought(places);
    said.insert("touched".into(), described(&ask.app, &one, &python).await);
    Ok(Value::Object(said))
}

pub async fn removed(ask: &Ask, kind: Kind) -> RpcResult {
    idle(ask, kind).await?;
    let catalog = catalog(ask)?;
    let name = ask.text("id").to_owned();
    let removing = offloaded(&ask.cancelled, move || {
        installing::remove(&catalog, kind, &name)
    });
    let gone = removing.await.map_err(|why| unmade(ask, why))?;
    if let Some(at) = &gone {
        ask.app.part::<Drivers>().forget(at).await;
    }
    let name = ask.text("id");
    let mut said = listed(ask, kind).await?;
    said.insert(
        "said".into(),
        match gone {
            Some(_) => json!(format!("removed {name}")),
            None => json!(format!("{name} was not installed")),
        },
    );
    said.insert("removed".into(), json!(gone.is_some()));
    Ok(Value::Object(said))
}

/// One driver, as every method answers it. A harness driver is loaded, in a process of its own,
/// to say whether it can be.
async fn described(app: &DaemonApp, one: &Driver, python: &Hosting) -> Value {
    let mut said = declared(&app.places, one, python.python(one).await.ok().as_ref());
    if one.plugin.manifest.kind == Kind::Harness.as_str() {
        let pool = app.part::<Drivers>();
        // Whoever mended it looks here for whether that was enough.
        pool.retries(&one.plugin.root);
        let loaded = pool.profiled(&app.places, one, python).await;
        said["loads"] = json!(loaded.is_ok());
        said["error"] = json!(loaded.err().map(|why| why.to_string()).unwrap_or_default());
    }
    said
}

/// What the manifest of a driver and where it is say of it.
fn declared(places: &Places, one: &Driver, python: Option<&Python>) -> Value {
    let manifest = &one.plugin.manifest;
    let mut said = json!({
        "id": one.id(),
        "name": manifest.name,
        "description": manifest.description,
        "origin": one.plugin.origin,
        "verse": one.verse,
        "at": one.at.to_string_lossy(),
        "object": manifest.object(),
    });
    let words = |name: &str| manifest.words(name).unwrap_or_default();
    if manifest.kind == Kind::Harness.as_str() {
        said["aliases"] = json!(words("aliases"));
        said["agent_mixins"] = json!(words("agent-mixins"));
        said["reflective"] = json!(manifest.reflective());
        said["environment"] = json!(manifest.environment());
    } else {
        said["env_mixins"] = json!(words("env-mixins"));
        said["pool"] = json!(manifest.pool());
        said["here_default"] = json!(manifest.here_default());
    }
    let site = python.and_then(|python| site(places, one, python));
    said["dependencies"] = json!(manifest.dependencies);
    said["requires_python"] = json!(manifest.requires_python.as_deref().unwrap_or(""));
    said["url"] = json!(plain(manifest.url.as_deref().unwrap_or("")));
    said["installed"] = one.installed.as_ref().map_or(Value::Null, |kept| {
        json!({
            "version": kept.version,
            "commit": kept.commit,
            "url": plain(&kept.url),
            "path": kept.path,
        })
    });
    said["ready"] = json!(site.as_ref().is_none_or(|at| at.is_dir()));
    said["site"] = json!(site.unwrap_or_default().to_string_lossy());
    said
}

/// The launchers of each harness driver installed, each loaded to say them; one that cannot be
/// loaded says none.
pub(super) async fn launchers(
    ask: &Ask,
) -> Result<Vec<Vec<crate::wire::harness::Launcher>>, RpcError> {
    let Looked { found, python, .. } = looked(ask, Kind::Harness, None).await?;
    let pool = ask.app.part::<Drivers>();
    let each = found
        .drivers
        .iter()
        .map(|one| pool.profiled(&ask.app.places, one, &python));
    let all = join_all(each).await;
    let profiles = all.into_iter().flatten();
    Ok(profiles
        .map(|info| info.profile.launchers.clone().unwrap_or_default())
        .collect())
}

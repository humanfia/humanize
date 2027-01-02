//! `folders.*`: the project settings of a repository, trusted by the user as they are now, or no
//! longer. Only a person asks: a session with an Ai-chan reach is refused by the scope of both.

use std::sync::Arc;

use serde_json::json;

use super::Ask;
use super::workspace::{self, aside};
use crate::coganchor::CogAnchorClient;
use crate::envs::Environments;
use crate::flow_names::given::{parse_envs, place};
use crate::flow_names::known::{HERE, Here as Known};
use crate::harness::trusting::{self, Bounds, Here, Looked, OnMachine};
use crate::hosts::recorded;
use crate::places::Places;
use crate::rpc::{RpcError, RpcResult};
use crate::seam::Failure;
use crate::store::secrets::utc_stamp;
use crate::store::settings::update_settings;
use crate::wire::env::Owner;
use crate::wire::harness::Launcher;

methods! {
    "folders.trust" => trust,
    "folders.distrust" => distrust,
}

async fn trust(ask: Ask) -> RpcResult {
    let launchers = super::envdrivers::launchers(&ask).await?;
    let (env, looked) = look(&ask, &launchers).await?;
    let untrustable = looked.untrustable();
    if !untrustable.is_empty() {
        let why = format!(
            "These project settings of {} cannot be trusted as they are: {}.",
            looked.root,
            untrustable.join("; ")
        );
        return Err(RpcError::bad_request(why));
    }
    let kept = (env.clone(), looked.clone());
    update_settings(&ask.app.places.settings_toml(), move |held| {
        trusting::trusts(held, &kept.0, &kept.1);
        Ok(())
    })
    .await?;
    Ok(json!({
        "env": env,
        "root": looked.root,
        "digest": looked.digest(),
        "found": looked.said(),
    }))
}

async fn distrust(ask: Ask) -> RpcResult {
    // Of a folder that is there, the root of its repository; of one that is gone, as it is named.
    let (env, root) = match look(&ask, &[]).await {
        Ok((env, looked)) => (env, looked.root),
        Err(why) if why.code == 404 => (machine(&ask).await?, gone(ask.text("path"))?),
        Err(why) => return Err(why),
    };
    let kept = (env.clone(), root.clone());
    update_settings(&ask.app.places.settings_toml(), move |held| {
        trusting::forgets(held, &kept.0, &kept.1);
        Ok(())
    })
    .await?;
    Ok(json!({ "env": env, "root": root }))
}

/// A path that names its place whole, as it is written.
fn gone(path: &str) -> Result<String, RpcError> {
    if !crate::envs::paths::is_whole(path) {
        return Err(RpcError::bad_request(format!(
            "{path} is not an absolute path."
        )));
    }
    let at = workspace::expanded(path)
        .map_or_else(|| path.to_owned(), |one| one.to_string_lossy().into_owned());
    Ok(crate::envs::paths::normal(&at))
}

/// The machine `env` names, as the settings name it: "" for this one.
async fn machine(ask: &Ask) -> Result<String, RpcError> {
    Ok(named(ask)
        .await?
        .map_or_else(String::new, |(driver, provider)| {
            trusting::machine(&driver, &provider)
        }))
}

/// The driver and provider of the machine `env` names, None for this one.
async fn named(ask: &Ask) -> Result<Option<(String, String)>, RpcError> {
    let env = ask.text("env");
    if env.is_empty() || env == HERE {
        return Ok(None);
    }
    let spec = format!("workspace={env}/");
    let places = ask.app.places.clone();
    let there = aside(move || {
        let known = Known::new(&places, &crate::places::home().unwrap_or_default());
        parse_envs(&known, &[spec])
    });
    let there = there.await?.map_err(RpcError::bad_request)?;
    let [there] = there.as_slice() else {
        let why = format!("{env} names more than one machine.");
        return Err(RpcError::bad_request(why));
    };
    if there.driver == HERE {
        return Ok(None);
    }
    Ok(Some((there.driver.clone(), there.provider.clone())))
}

/// What the launchers count of the folder `path` names, on the machine `env` names.
async fn look(ask: &Ask, launchers: &[Launcher]) -> Result<(String, Looked), RpcError> {
    let path = ask.text("path");
    if !crate::envs::paths::is_whole(path) {
        return Err(RpcError::bad_request(format!(
            "{path} is not an absolute path."
        )));
    }
    let Some((driver, provider)) = named(ask).await? else {
        let at = workspace::expanded(path)
            .ok_or_else(|| RpcError::bad_request("Could not determine home directory."))?;
        let whole = aside(move || std::fs::canonicalize(&at)).await?;
        let whole = whole
            .ok()
            .filter(|one| one.is_dir())
            .ok_or_else(|| RpcError::not_found(format!("There is no folder {path}.")))?;
        let bounds = Bounds {
            home: crate::places::home().map(|one| one.to_string_lossy().into_owned()),
            top: None,
        };
        let looked = trusting::looked(&Here, &whole.to_string_lossy(), &bounds, launchers).await;
        return Ok((String::new(), looked.map_err(unreadable)?));
    };
    let spec = place(&driver, &provider, path);
    let places = ask.app.places.clone();
    let launchers = launchers.to_vec();
    // In a task of its own, so that the environment and its driver's process are ended whoever
    // asked is gone.
    let looks = tokio::spawn(async move { there(places, spec, &launchers).await });
    let looked = looks
        .await
        .map_err(|why| RpcError::internal(why.to_string()))?;
    let looked = looked.map_err(|why| match why.kind.as_str() {
        "EnvUnavailable" | "EnvConnectionError" => RpcError::new(503, why.message),
        "EnvFileNotFound" => RpcError::not_found(why.message),
        _ => unreadable(why),
    })?;
    Ok((trusting::machine(&driver, &provider), looked))
}

fn unreadable(why: Failure) -> RpcError {
    RpcError::new(
        503,
        format!("The project settings could not be read: {}", why.message),
    )
}

/// The same on another machine, through an environment opened there for it alone.
async fn there(places: Places, spec: String, launchers: &[Launcher]) -> Result<Looked, Failure> {
    let started = &recorded(&places.daemon_json())["started"];
    let owner = Owner {
        pid: std::process::id().into(),
        started: started.as_str().map_or_else(utc_stamp, str::to_owned),
        run: None,
    };
    let controller = Arc::new(CogAnchorClient::new(places.clone()));
    let envs = Environments::new(places, owner, Some(controller));
    let looked = match envs.looked_at(&spec).await {
        Ok((env, whole)) => {
            let looks = OnMachine(env.clone());
            let looked = trusting::looked(&looks, &whole, &Bounds::default(), launchers).await;
            env.close().await;
            looked
        }
        Err(why) => Err(why),
    };
    envs.close().await;
    looked
}

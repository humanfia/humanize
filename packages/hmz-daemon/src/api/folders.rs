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
    // Each harness's on its own, as a session of it looks, and all that any of them counts.
    let launchers = super::envdrivers::launchers(&ask).await?;
    let (env, looked) = look(&ask, &launchers).await?;
    let untrustable = looked.untrustable();
    if !untrustable.is_empty() {
        let untrustable: Vec<String> = untrustable.iter().map(|one| trusting::shown(one)).collect();
        let why = format!(
            "These project settings of {} cannot be trusted as they are: {}.",
            trusting::shown(&looked.root),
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
        Err(why) if why.code == 404 => {
            let env = machine(&ask).await?;
            let root = gone(ask.text("path"), &env)?;
            let root = if env.is_empty() {
                aside(move || resolved(&root)).await?
            } else {
                root
            };
            (env, root)
        }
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

/// A path that names its place whole, as it is written, on the machine `env` names ("" this
/// one): from its root where that is another, whose home is not known here.
fn gone(path: &str, env: &str) -> Result<String, RpcError> {
    if !crate::envs::paths::is_whole(path) {
        return Err(RpcError::bad_request(format!(
            "{path} is not an absolute path."
        )));
    }
    if !env.is_empty() && crate::envs::paths::under_home(path).is_some() {
        return Err(RpcError::bad_request(format!(
            "There is no folder {path} on {env}: name it from /."
        )));
    }
    let at = workspace::expanded(path)
        .map_or_else(|| path.to_owned(), |one| one.to_string_lossy().into_owned());
    Ok(crate::envs::paths::normal(&at))
}

/// A path of this machine with the links of as much of it as is there resolved, as a trust names
/// its root.
fn resolved(path: &str) -> String {
    let mut there = std::path::PathBuf::from(path);
    let mut rest = Vec::new();
    loop {
        if let Ok(whole) = std::fs::canonicalize(&there) {
            let whole = rest.iter().rev().fold(whole, |at, one| at.join(one));
            return crate::envs::paths::normal(&whole.to_string_lossy());
        }
        let (Some(name), Some(up)) = (there.file_name(), there.parent()) else {
            return path.to_owned();
        };
        rest.push(name.to_owned());
        there = up.to_owned();
    }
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

/// What the launchers of each harness count of the folder `path` names, on the machine `env`
/// names, all together.
async fn look(ask: &Ask, launchers: &[Vec<Launcher>]) -> Result<(String, Looked), RpcError> {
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
        let looked = each(&Here, &whole.to_string_lossy(), &Bounds::here(), launchers).await;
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

/// What each set of launchers counts, as one look of them all.
async fn each(
    looks: &dyn trusting::Looks,
    start: &str,
    bounds: &Bounds,
    launchers: &[Vec<Launcher>],
) -> Result<Looked, Failure> {
    let none = [Vec::new()];
    let sets = if launchers.is_empty() {
        &none[..]
    } else {
        launchers
    };
    let mut all: Option<Looked> = None;
    for one in sets {
        let looked = trusting::looked(looks, start, bounds, one).await?;
        match &mut all {
            Some(all) => all.found.extend(looked.found),
            None => all = Some(looked),
        }
    }
    Ok(all.unwrap_or_default())
}

/// The same on another machine, through an environment opened there for it alone.
async fn there(
    places: Places,
    spec: String,
    launchers: &[Vec<Launcher>],
) -> Result<Looked, Failure> {
    let started = &recorded(&places.daemon_json())["started"];
    let owner = Owner {
        pid: std::process::id().into(),
        started: started.as_str().map_or_else(utc_stamp, str::to_owned),
        run: None,
    };
    let controller = Arc::new(CogAnchorClient::new(places.clone()));
    let envs = Environments::new(places, owner, Some(controller));
    let looked = match envs.looked_at(&spec).await {
        Ok((env, whole, home)) => {
            let looks = OnMachine(env.clone());
            let home = home.filter(|one| one.starts_with('/'));
            let bounds = Bounds {
                home: home.map(|one| crate::envs::paths::normal(&one)),
                ..Bounds::default()
            };
            let looked = each(&looks, &whole, &bounds, launchers).await;
            env.close().await;
            looked
        }
        Err(why) => Err(why),
    };
    envs.close().await;
    looked
}

#[cfg(test)]
mod tests {
    use super::gone;

    /// REQ-DAEMON-168: a folder that is gone from another machine is not named by this one's home.
    #[test]
    fn req_daemon_168_a_folder_gone_from_another_machine_is_named_from_its_root() {
        assert_eq!(gone("/x/../y", "ssh@box").unwrap(), "/y");
        let why = gone("~/x", "ssh@box").unwrap_err();
        assert_eq!(why.code, 400);
        let home = crate::places::home().unwrap();
        let here = gone("~/x", "").unwrap();
        assert_eq!(here, home.join("x").to_string_lossy());
    }
}

#[cfg(test)]
mod resolving {
    use super::resolved;

    /// REQ-DAEMON-168: a folder that is gone is named by where the links to it led, as its trust
    /// names it.
    #[test]
    fn req_daemon_168_a_folder_gone_is_named_where_its_links_lead() {
        let made = tempfile::tempdir().unwrap();
        let real = made.path().canonicalize().unwrap().join("real");
        std::fs::create_dir_all(&real).unwrap();
        std::os::unix::fs::symlink(&real, made.path().join("link")).unwrap();
        let gone = made.path().join("link/gone/deeper");
        let said = resolved(&gone.to_string_lossy());
        assert_eq!(said, real.join("gone/deeper").to_string_lossy());
    }
}

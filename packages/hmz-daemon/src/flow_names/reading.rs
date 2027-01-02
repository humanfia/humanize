//! Where a flow is read to tell what it declares: on the machine of the `flow_env` a call gives, or
//! on this one where it gives none. An environment whose driver makes what it opens, a container
//! or a job, is not opened for it: what its flow declares is told once an epic of it has started.

use std::path::{Path, PathBuf};
use std::sync::Arc;

use tokio_util::sync::CancellationToken;

use super::known::{HERE, Here as Known};
use crate::coganchor::CogAnchorClient;
use crate::envs::Environments;
use crate::flow::Far;
use crate::flow_ids::fetching::Machine;
use crate::hosts::recorded;
use crate::placement::read_flow_env;
use crate::places::Places;
use crate::plugins::{Kind, find_plugin};
use crate::seam::Failure;
use crate::seam::reach::Envs;
use crate::store::secrets::utc_stamp;
use crate::wire::env::Owner;

/// Where a flow is read.
pub enum Reach {
    /// On this machine, a relative path taken from `from`.
    Here { from: PathBuf },
    /// On the machine of the flow_env, opened for it.
    There {
        from: PathBuf,
        far: Arc<Far>,
        envs: Environments,
    },
    /// In an environment made for the epic, which is not made for this.
    Unknown,
}

impl Reach {
    /// The machine it is read on, where it is read at all.
    pub fn machine(&self) -> Option<Machine> {
        match self {
            Self::Here { .. } => Some(Machine::Here),
            Self::There { far, .. } => Some(Machine::There(far.env.clone())),
            Self::Unknown => None,
        }
    }

    /// The directory a relative path is taken from, there.
    pub fn from(&self) -> &Path {
        match self {
            Self::Here { from } | Self::There { from, .. } => from,
            Self::Unknown => Path::new(""),
        }
    }

    /// The machine of the worker that is to say what it declares, where that is another.
    pub fn far(&self) -> Option<Arc<Far>> {
        match self {
            Self::There { far, .. } => Some(far.clone()),
            _ => None,
        }
    }

    /// Lets go of what was opened for it.
    pub async fn close(self) {
        if let Self::There { envs, .. } = self {
            envs.close().await;
        }
    }
}

/// Whether the env driver of that name says its machines are there before they are opened.
pub fn is_standing(places: &Places, driver: &str) -> bool {
    if driver == HERE {
        return true;
    }
    let found = find_plugin(places, Kind::Env, driver);
    found.is_some_and(|one| one.manifest.driver.get("standing") == Some(&serde_json::json!(true)))
}

/// Where a call that gives `flow_env`, or none, has a flow read: `workspace` is what a relative path
/// is taken from where it gives none.
pub async fn reach(
    places: &Places,
    workspace: &Path,
    flow_env: Option<&str>,
) -> Result<Reach, Failure> {
    let given = flow_env.map(str::trim).unwrap_or("");
    let known = Known::new(places, workspace);
    let spec = read_flow_env(&known, given).map_err(|why| Failure::refused(400, why))?;
    let Some(spec) = spec else {
        return Ok(Reach::Here {
            from: workspace.to_owned(),
        });
    };
    let (places, driver) = (places.clone(), spec.driver.clone());
    let standing = {
        let places = places.clone();
        tokio::task::spawn_blocking(move || is_standing(&places, &driver)).await
    };
    if !standing.unwrap_or(false) {
        return Ok(Reach::Unknown);
    }
    let started = &recorded(&places.daemon_json())["started"];
    let owner = Owner {
        pid: std::process::id().into(),
        started: started.as_str().map_or_else(utc_stamp, str::to_owned),
        run: None,
    };
    let controller = Arc::new(CogAnchorClient::new(places.clone()));
    let envs = Environments::new(places, owner, Some(controller));
    let env = match envs.open(given).await {
        Ok(env) => env,
        Err(why) => {
            envs.close().await;
            return Err(why);
        }
    };
    let from = PathBuf::from(env.workdir());
    if env.placement().spot.anchor.is_none() {
        envs.close().await;
        return Ok(Reach::Here { from });
    }
    let far = Far::new(env, CancellationToken::new());
    Ok(Reach::There { from, far, envs })
}

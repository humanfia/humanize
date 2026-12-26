//! Where each harness logs its sessions, as its own driver says.

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use hmz_wire::harness::{
    DriverHelloParams, DriverHelloResult, DriverInfo, Owner, Profile, Protocol, method,
};
use hmz_wire::peer::Nothing;
use serde::de::DeserializeOwned;
use serde_json::{Value, json};
use tokio::runtime::Handle;

use crate::places::Places;
use crate::plugins::{DiscoveredPlugin, Kind, Process, find_plugin};
use crate::session::lock;
use crate::store::epics::{Harness, Harnesses};
use crate::store::secrets::utc_stamp;

/// How long a driver is given to start and say what its harness is.
const PATIENCE: Duration = Duration::from_secs(60);
/// How long one that did not say is taken not to, before it is asked again.
const AGAIN: Duration = Duration::from_secs(30);

type Said = Result<Harness, String>;

/// What one driver last said and when, held while it is asked.
type Asked = Arc<Mutex<Option<(Instant, Said)>>>;

/// The harnesses installed, each asked of its driver once.
pub struct Backends {
    places: Places,
    runtime: Handle,
    held: Mutex<HashMap<PathBuf, Asked>>,
}

impl Backends {
    /// Drivers are run on `runtime`, and waited for on threads that are not its own.
    pub fn new(places: Places, runtime: Handle) -> Self {
        Self {
            places,
            runtime,
            held: Mutex::default(),
        }
    }
}

impl Harnesses for Backends {
    fn named(&self, name: &str) -> Result<Option<Harness>, String> {
        let Some(plugin) = find_plugin(&self.places, Kind::Harness, name) else {
            return Ok(None);
        };
        let slot = lock(&self.held)
            .entry(plugin.root.clone())
            .or_default()
            .clone();
        let mut held = lock(&slot);
        if let Some((at, said)) = &*held
            && (said.is_ok() || at.elapsed() < AGAIN)
        {
            return said.clone().map(Some);
        }
        let said = self.runtime.block_on(asked(&plugin));
        *held = Some((Instant::now(), said.clone()));
        said.map(Some)
    }
}

/// Starts a driver's process, asks it what its harness is, and ends it.
async fn asked(plugin: &DiscoveredPlugin) -> Said {
    let process = Process::start(plugin, Arc::new(Nothing))?;
    let asking = async {
        let plugin = serde_json::from_value(Process::plugin(plugin));
        let hello = DriverHelloParams {
            protocol: Protocol::One,
            owner: Owner {
                pid: std::process::id().into(),
                started: utc_stamp(),
                run: None,
            },
            plugin: plugin.map_err(|why| why.to_string())?,
        };
        let hello = serde_json::to_value(&hello).map_err(|why| why.to_string())?;
        said::<DriverHelloResult>(&process, method::DRIVER_HELLO, hello).await?;
        said::<DriverInfo>(&process, method::DRIVER_INFO, json!({})).await
    };
    let info = tokio::time::timeout(PATIENCE, asking).await;
    if info.is_err() {
        process.kill();
    }
    process.close().await;
    let info = info.unwrap_or_else(|_| {
        let id = &plugin.manifest.id;
        Err(format!("The driver {id} did not say what its harness is."))
    })?;
    Ok(logging(info.profile))
}

async fn said<T: DeserializeOwned>(
    process: &Process,
    method: &'static str,
    params: Value,
) -> Result<T, String> {
    let said = match process.peer.call(method, params).await {
        Ok(said) => said,
        Err(why) => {
            return Err(process
                .lost(why)
                .await
                .unwrap_or_else(|fault| fault.message));
        }
    };
    serde_json::from_value(said)
        .map_err(|why| format!("{method} of the driver {}: {why}", process.id))
}

fn logging(profile: Profile) -> Harness {
    let moved = std::env::var_os(&profile.home_var).filter(|said| !said.is_empty());
    let home = std::env::home_dir().unwrap_or_default();
    Harness {
        home: homed(&profile, moved.as_deref().map(Path::new), &home),
        name: profile.name,
        globs: profile.logs,
        encodes: profile.encodes == Some(true),
    }
}

/// The directory a harness calls its home, its own variable naming `moved` or not.
fn homed(profile: &Profile, moved: Option<&Path>, home: &Path) -> PathBuf {
    let within = profile.home_in.as_deref().unwrap_or("");
    // One of Humanize's own moves by a whole path alone.
    let moved = moved.filter(|at| !within.starts_with("hmz/") || at.is_absolute());
    moved.map_or_else(|| home.join(&profile.home_dir), |at| at.join(within))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_home_is_where_its_variable_says() {
        let of = |within: Value| -> Profile {
            let mut said = json!({
                "name": "a", "aliases": ["a"], "home_var": "A_HOME", "home_dir": ".a",
                "logs": [], "efforts": [],
            });
            if !within.is_null() {
                said["home_in"] = within;
            }
            serde_json::from_value(said).unwrap()
        };
        let home = Path::new("/home/me");
        let at =
            |within: Value, moved: Option<&str>| homed(&of(within), moved.map(Path::new), home);
        assert_eq!(at(Value::Null, None), Path::new("/home/me/.a"));
        assert_eq!(at(Value::Null, Some("/b")), Path::new("/b"));
        assert_eq!(at(json!("a"), Some("/b")), Path::new("/b/a"));
        assert_eq!(at(json!("hmz/a"), Some("b")), Path::new("/home/me/.a"));
    }
}

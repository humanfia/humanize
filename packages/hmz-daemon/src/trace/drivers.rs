//! The harness drivers, asked what the logs of their CLIs hold.

use std::collections::HashMap;
use std::ffi::OsString;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use async_trait::async_trait;
use hmz_wire::harness::{
    DriverInfo, Owner, Profile, TallyEntry, TallyParseParams, TallyParseResult, TraceSession,
    TracesCollectParams, TracesCollectResult, method,
};
use serde::Serialize;
use serde::de::DeserializeOwned;
use serde_json::{Map, Value};

use crate::api::{DaemonApp, Part};
use crate::harness::{Harnesses, Means};
use crate::lifecycle::logs;
use crate::places::Places;
use crate::plugins::{Kind, discover_plugins, find_plugin};
use crate::seam::Failure;
use crate::session::lock;
use crate::store::secrets::utc_stamp;

/// How long the drivers' processes are kept once nobody asks them anything, a client looking at
/// a run that goes asking again and again.
const IDLE: Duration = Duration::from_secs(60);
/// How long a driver is given to start and say what it is: longer than it is given to say hello.
const LOADING: Duration = Duration::from_secs(90);

/// What reads the logs CLIs keep.
#[async_trait]
pub trait Logs: Send + Sync {
    /// The harnesses there are, in the order their manifests give them.
    fn harnesses(&self) -> Vec<String>;
    /// What a harness is, or None where there is none of that name, or it does not load.
    async fn info(&self, harness: &str) -> Option<DriverInfo>;
    /// The sessions its logs hold.
    async fn collect(
        &self,
        harness: &str,
        asked: &TracesCollectParams,
    ) -> Result<Vec<TraceSession>, Failure>;
    /// What each row of a log of it spent.
    async fn tally(
        &self,
        harness: &str,
        rows: Vec<Map<String, Value>>,
    ) -> Result<Vec<TallyEntry>, Failure>;
}

/// Where a CLI keeps its state and its logs, wherever `said` says it was moved to: what a
/// variable of this process holds.
pub fn home(profile: &Profile, said: impl Fn(&str) -> Option<OsString>) -> PathBuf {
    let within = profile.home_in.as_deref().unwrap_or("");
    let moved = Some(profile.home_var.as_str()).filter(|one| !one.is_empty());
    let moved = moved.and_then(&said).filter(|one| !one.is_empty());
    let moved = moved.map(PathBuf::from).filter(|one| {
        // A home of Humanize's own follows the XDG specification, which passes over a relative
        // value; a CLI's follows the CLI.
        !within.starts_with("hmz/") || one.is_absolute()
    });
    match moved {
        Some(moved) if within.is_empty() => moved,
        Some(moved) => moved.join(within),
        None => {
            let home = said("HOME").unwrap_or_default();
            Path::new(&home).join(&profile.home_dir)
        }
    }
}

/// The processes of the drivers, as long as anybody asks them anything.
pub struct Drivers {
    places: Places,
    held: Arc<Mutex<Held>>,
}

#[derive(Default)]
struct Held {
    harnesses: Option<Arc<Harnesses>>,
    /// How many are asking, and how often anybody has begun to.
    asking: usize,
    began: u64,
    /// Why each that does not load did not when it was last asked, as the log says it.
    broken: HashMap<String, String>,
}

impl Part for Drivers {
    fn new(app: &DaemonApp) -> Self {
        Self::at(app.places.clone())
    }
}

impl Drivers {
    pub fn at(places: Places) -> Self {
        Self {
            places,
            held: Arc::default(),
        }
    }

    /// The drivers, whose processes last until this is dropped and nobody has asked for a while.
    pub fn reading(&self) -> Reading {
        let mut held = lock(&self.held);
        held.asking += 1;
        held.began += 1;
        let made = || {
            let owner = Owner {
                pid: std::process::id().into(),
                started: utc_stamp(),
                run: None,
            };
            Harnesses::new(self.places.clone(), owner, Means::default())
        };
        Reading {
            harnesses: held.harnesses.get_or_insert_with(made).clone(),
            places: self.places.clone(),
            held: self.held.clone(),
        }
    }
}

/// The drivers, being asked.
pub struct Reading {
    places: Places,
    harnesses: Arc<Harnesses>,
    held: Arc<Mutex<Held>>,
}

impl Drop for Reading {
    fn drop(&mut self) {
        let mut held = lock(&self.held);
        held.asking -= 1;
        let Ok(runtime) = tokio::runtime::Handle::try_current() else {
            return;
        };
        if held.asking == 0 {
            let (kept, began) = (self.held.clone(), held.began);
            runtime.spawn(async move {
                tokio::time::sleep(IDLE).await;
                let ended = {
                    let mut held = lock(&kept);
                    let idle = held.began == began;
                    idle.then(|| held.harnesses.take()).flatten()
                };
                if let Some(ended) = ended {
                    ended.close().await;
                }
            });
        }
    }
}

impl Reading {
    async fn asks<T: DeserializeOwned>(
        &self,
        harness: &str,
        method: &'static str,
        params: &impl Serialize,
    ) -> Result<T, Failure> {
        let found = find_plugin(&self.places, Kind::Harness, harness);
        let none = || Failure::new("HarnessMissing", format!("There is no harness {harness}."));
        let plugin = found.ok_or_else(none)?;
        self.harnesses.ask(&plugin, method, params).await
    }
}

#[async_trait]
impl Logs for Reading {
    fn harnesses(&self) -> Vec<String> {
        let found = discover_plugins(&self.places, Kind::Harness).into_values();
        let ordered = found.map(|one| {
            let order = one.manifest.driver["order"].as_i64().unwrap_or(1000);
            (order, one.manifest.id)
        });
        let mut ordered: Vec<_> = ordered.collect();
        ordered.sort();
        ordered.into_iter().map(|one| one.1).collect()
    }

    async fn info(&self, harness: &str) -> Option<DriverInfo> {
        let plugin = find_plugin(&self.places, Kind::Harness, harness)?;
        let nothing = Map::new();
        let asks = self
            .harnesses
            .ask::<DriverInfo>(&plugin, method::DRIVER_INFO, &nothing);
        let info = tokio::time::timeout(LOADING, asks).await;
        // However it fails to load, that is no reason the others are not read.
        let why = match info {
            Ok(Ok(info)) => {
                lock(&self.held).broken.remove(harness);
                return Some(info);
            }
            Ok(Err(why)) => why.to_string(),
            Err(_) => "it did not say what it is".to_owned(),
        };
        let told = lock(&self.held)
            .broken
            .insert(harness.to_owned(), why.clone());
        if told.as_ref() != Some(&why) {
            logs(format_args!("harness {harness} is left out: {why}"));
        }
        None
    }

    async fn collect(
        &self,
        harness: &str,
        asked: &TracesCollectParams,
    ) -> Result<Vec<TraceSession>, Failure> {
        let said: TracesCollectResult = self.asks(harness, method::TRACES_COLLECT, asked).await?;
        Ok(said.sessions)
    }

    async fn tally(
        &self,
        harness: &str,
        rows: Vec<Map<String, Value>>,
    ) -> Result<Vec<TallyEntry>, Failure> {
        let asked = TallyParseParams { rows };
        let said: TallyParseResult = self.asks(harness, method::TALLY_PARSE, &asked).await?;
        Ok(said.entries)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_home_is_where_its_variable_moves_it() {
        let profile = |var: &str, within: Option<&str>| Profile {
            name: "cli".into(),
            home_var: var.into(),
            home_dir: ".cli".into(),
            home_in: within.map(str::to_owned),
            ..Profile::default()
        };
        let at = |profile: &Profile, moved: &str| {
            let said = |name: &str| match name {
                "HOME" => Some("/home/me".into()),
                "CLI_HOME" => Some(moved.into()),
                _ => None,
            };
            home(profile, said).to_str().unwrap().to_owned()
        };
        let own = profile("CLI_HOME", None);
        assert_eq!(at(&own, "/moved"), "/moved");
        assert_eq!(at(&own, "moved"), "moved");
        assert_eq!(at(&own, ""), "/home/me/.cli");
        assert_eq!(at(&profile("", None), "/moved"), "/home/me/.cli");
        assert_eq!(at(&profile("OTHER", None), "/moved"), "/home/me/.cli");
        assert_eq!(at(&profile("CLI_HOME", Some("cli")), "/data"), "/data/cli");
        let humanize = profile("CLI_HOME", Some("hmz/cli"));
        assert_eq!(at(&humanize, "/state"), "/state/hmz/cli");
        assert_eq!(at(&humanize, "state"), "/home/me/.cli");
    }
}

//! The harness drivers, asked what the logs of their CLIs hold.

use std::collections::HashMap;
use std::ffi::OsString;
use std::path::PathBuf;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use crate::wire::harness::{
    DriverInfo, Profile, TallyEntry, TallyParseParams, TallyParseResult, TraceSession,
    TracesCollectParams, TracesCollectResult, method,
};
use async_trait::async_trait;
use serde::Serialize;
use serde::de::DeserializeOwned;
use serde_json::{Map, Value};

use crate::api::{DaemonApp, Part};
use crate::lifecycle::logs;
use crate::places::Places;
use crate::plugins::drivers::Drivers as Pool;
use crate::plugins::{Hosting, Kind, discover_plugins, finding, waited};
use crate::seam::Failure;
use crate::session::lock;

/// How long a driver is given to read the logs of a run, which may be long.
const READING: Duration = Duration::from_secs(900);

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
            let home = crate::places::home_where(said("HOME")).unwrap_or_default();
            home.join(&profile.home_dir)
        }
    }
}

/// The drivers of the harnesses there are, asked in the processes everybody asks them in.
pub struct Drivers {
    places: Places,
    pool: Pool,
    /// Why each that does not load did not when it was last asked, as the log says it.
    broken: Arc<Mutex<HashMap<String, String>>>,
}

impl Part for Drivers {
    fn new(app: &DaemonApp) -> Self {
        Self::at(app.places.clone(), (*app.part::<Pool>()).clone())
    }
}

impl Drivers {
    pub fn at(places: Places, pool: Pool) -> Self {
        Self {
            places,
            pool,
            broken: Arc::default(),
        }
    }

    pub fn reading(&self) -> Reading {
        Reading {
            places: self.places.clone(),
            pool: self.pool.clone(),
            broken: self.broken.clone(),
        }
    }
}

/// The drivers, being asked.
pub struct Reading {
    places: Places,
    pool: Pool,
    broken: Arc<Mutex<HashMap<String, String>>>,
}

impl Reading {
    async fn asks<T: DeserializeOwned>(
        &self,
        harness: &str,
        method: &'static str,
        params: &impl Serialize,
    ) -> Result<T, Failure> {
        let found = waited(|| finding::drivers(&self.places, Kind::Harness));
        let python = Hosting::Brought(self.places.clone());
        let driven = self.pool.driven(&self.places, &found, harness, &python);
        let none = || Failure::new("HarnessMissing", format!("There is no harness {harness}."));
        let (driver, _) = driven.await.ok_or_else(none)?;
        self.pool
            .call(&driver.plugin, method, params, READING)
            .await
    }
}

#[async_trait]
impl Logs for Reading {
    fn harnesses(&self) -> Vec<String> {
        let found = discover_plugins(&self.places, Kind::Harness).into_values();
        let ordered = found.map(|one| (one.manifest.order(), one.manifest.id));
        let mut ordered: Vec<_> = ordered.collect();
        ordered.sort();
        ordered.into_iter().map(|one| one.1).collect()
    }

    async fn info(&self, harness: &str) -> Option<DriverInfo> {
        let found = waited(|| finding::drivers(&self.places, Kind::Harness));
        let python = Hosting::Brought(self.places.clone());
        let driven = self.pool.driven(&self.places, &found, harness, &python);
        let (driver, said) = driven.await?;
        // One edited where it is since may not load any more.
        let said = match said {
            Ok(said) => {
                let said = self.pool.as_it_is(&driver.plugin, said).await;
                said.map_err(|why| why.message)
            }
            Err(why) => Err(why.to_string()),
        };
        // However it fails to load, that is no reason the others are not read.
        let why = match said {
            Ok(info) => {
                lock(&self.broken).remove(harness);
                return Some((*info).clone());
            }
            Err(why) => why,
        };
        let told = lock(&self.broken).insert(harness.to_owned(), why.clone());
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

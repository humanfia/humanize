//! Which machine an `-e` puts an environment on, and which it may move to.

use std::path::Path;
use std::sync::Arc;

use serde_json::Value;

use super::here::LOCAL;
use super::trouble::unavailable;
use super::{drivers, paths, words};
use crate::placement::parse_env_spec;
use crate::places::Places;
use crate::plugins::{DiscoveredPlugin, Kind, find_plugin};
use crate::seam::Failure;
use crate::store::settings::{effective_machines, read_settings_json};

/// Which machine of which driver, and the directory there.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Spec {
    pub driver: String,
    /// A machine's name, "" for the driver's defaults, or an address in brackets.
    pub provider: String,
    /// Absolute, or `~/...`.
    pub workdir: String,
}

/// What a machine is opened with.
pub enum Chosen {
    /// This machine, worked in directly.
    Here,
    Driver {
        plugin: Arc<DiscoveredPlugin>,
        config: hmz_wire::env::Config,
        address: Option<String>,
    },
}

impl Spec {
    /// Reads an `-e`, in the workdir its machine was saved with where it names none.
    pub fn read(places: &Places, said: &str) -> Result<Self, Failure> {
        let read = parse_env_spec(said)?;
        let provider = match (read.machine, read.address) {
            (Some(machine), _) => machine,
            (None, Some(address)) => format!("[{}]", address.trim()),
            (None, None) => String::new(),
        };
        // A `~` after the slash is the home there, and no directory of that name.
        let named = match read.path.strip_prefix('/') {
            Some(path) if paths::under_home(path).is_some() => path.to_owned(),
            _ => read.path,
        };
        let mut spec = Self {
            driver: read.driver,
            provider,
            workdir: named,
        };
        if spec.workdir == "~" && !said.trim_end().ends_with('~') {
            let saved = spec.saved(places)?;
            let saved = saved.as_ref().and_then(|one| one["workdir"].as_str());
            if let Some(saved) = saved.filter(|one| !one.is_empty()) {
                spec.workdir = saved.to_owned();
            }
        }
        Ok(spec)
    }

    /// The machine as a fallback list names one.
    pub fn machine(&self) -> String {
        format!("{}:{}", self.driver, self.provider)
    }

    /// What is saved of the machine it names, or None where nothing is.
    fn saved(&self, places: &Places) -> Result<Option<Value>, Failure> {
        if self.provider.is_empty() || self.provider.starts_with('[') {
            return Ok(None);
        }
        let saved = effective_machines(&read_settings_json(&places.settings_toml())?);
        let saved = saved.get(&self.driver);
        Ok(saved.and_then(|one| one.get(&self.provider)).cloned())
    }

    /// What it may move to where its machine cannot hold it: each of the machine's fallback
    /// list, whose own lists are not walked on, in the workdir that one was saved with where it
    /// has one. A name of `local` is the driver's default here where nothing is saved as that.
    pub fn fallbacks(&self, places: &Places) -> Result<Vec<Self>, Failure> {
        let saved = self.saved(places)?.unwrap_or_default();
        let named = saved["fallback"].as_array().into_iter().flatten();
        let mut onward = Vec::new();
        for one in named.filter_map(Value::as_str) {
            let (driver, name) = one.split_once(':').unwrap_or((one, ""));
            let Some(plugin) = find_plugin(places, Kind::Env, driver) else {
                continue;
            };
            let mut spec = Self {
                driver: driver.to_owned(),
                provider: name.to_owned(),
                workdir: self.workdir.clone(),
            };
            let saved = spec.saved(places)?;
            let is_here = plugin.manifest.driver["here-default"] == true;
            if name == LOCAL && saved.is_none() && is_here {
                spec.provider.clear();
            }
            let saved = saved.as_ref().and_then(|one| one["workdir"].as_str());
            if let Some(saved) = saved.filter(|one| !one.is_empty()) {
                spec.workdir = saved.to_owned();
            }
            onward.push(spec);
        }
        Ok(onward)
    }

    /// What its machine is opened with.
    pub fn choose(&self, places: &Places) -> Result<Chosen, Failure> {
        let Self {
            driver, provider, ..
        } = self;
        let found = find_plugin(places, Kind::Env, driver);
        let is_ours = found.as_ref().is_none_or(|one| one.origin == "builtin");
        if driver == LOCAL && is_ours {
            return Ok(Chosen::Here);
        }
        let Some(plugin) = found else {
            return Err(unavailable(format!("there is no env driver {driver}")));
        };
        let address = provider.strip_prefix('[');
        let address = address.map(|one| one.trim_end_matches(']').to_owned());
        let config = if provider.is_empty() || address.is_some() {
            drivers::config("", &Value::Null)
        } else {
            let saved = self.saved(places)?;
            let kept = format!(
                "runtimes.{driver}.{provider} in {}",
                Path::display(&places.settings_toml())
            );
            let named = words::repr(provider);
            match saved {
                Some(saved) if saved.is_object() => drivers::config(provider, &saved),
                Some(_) => {
                    return Err(unavailable(format!(
                        "the {driver} runtime {named} cannot be read; fix or remove it: {kept}"
                    )));
                }
                None => {
                    let of = &plugin.manifest.driver;
                    let otherwise = match of["here-default"] == true {
                        true => format!(
                            ", or name none for the driver's defaults, as {driver}/<workdir>"
                        ),
                        false => String::new(),
                    };
                    let unsaved = match of["address"].is_string() {
                        true => format!(", or name one not saved as {driver}@[{provider}]"),
                        false => String::new(),
                    };
                    return Err(unavailable(format!(
                        "no {driver} runtime is saved as {named}: add one as \
                         {kept}{otherwise}{unsaved}"
                    )));
                }
            }
        };
        Ok(Chosen::Driver {
            plugin: Arc::new(plugin),
            config,
            address,
        })
    }
}

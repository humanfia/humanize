//! Which machine an `-e` puts an environment on, and which it may move to.

use std::collections::BTreeMap;
use std::path::Path;
use std::sync::Arc;

use serde_json::Value;

use super::here::LOCAL;
use super::trouble::unavailable;
use super::{drivers, words};
use crate::flow_names::given::{fallbacks, is_readable, parse_envs};
use crate::flow_names::known::{Cli, Driver, Known, taken};
use crate::flow_names::naming::is_identifier;
use crate::places::Places;
use crate::plugins::{DiscoveredPlugin, Kind, discover_plugins, find_plugin, lacks};
use crate::rpc::RpcError;
use crate::seam::Failure;
use crate::store::settings::{effective_machines, read_settings_json};

/// The role of an environment opened for none, which an `-e` is always for.
const NO_ROLE: &str = "env";

/// Which machine of which driver, and the directory there. The provider is a machine's name, "" for
/// the driver's defaults, or an address in brackets.
pub use crate::flow_names::given::EnvSpec as Spec;

/// What a machine is opened with.
pub enum Chosen {
    /// This machine, worked in directly.
    Here,
    Driver {
        plugin: Arc<DiscoveredPlugin>,
        config: crate::wire::env::Config,
        address: Option<String>,
    },
}

/// Reads what an `-e` gives a role, held to what its driver takes, and what it may move to where
/// its machine cannot hold it.
pub fn read(places: &Places, role: &str, said: &str) -> Result<(Spec, Vec<Spec>), Failure> {
    let role = if is_identifier(role) { role } else { NO_ROLE };
    let refused = |why: String| Failure::from(RpcError::bad_request(why));
    let there = There::read(places);
    let read = parse_envs(&there, &[format!("{role}={said}")]).map_err(refused)?;
    let [spec] = <[Spec; 1]>::try_from(read).map_err(|read| {
        let (said, n) = (words::repr(said), read.len());
        refused(format!("-e {said}: names {n} environments, not one"))
    })?;
    let onward = fallbacks(&there, &spec);
    Ok((spec, onward))
}

/// What an `-e` is read against: the env drivers there are, and the machines saved for them.
struct There {
    places: Places,
    machines: BTreeMap<String, BTreeMap<String, Value>>,
}

impl There {
    fn read(places: &Places) -> Self {
        // Settings that cannot be read set nothing.
        let settings = read_settings_json(&places.settings_toml()).unwrap_or_default();
        Self {
            places: places.clone(),
            machines: effective_machines(&settings),
        }
    }
}

impl Known for There {
    fn cli(&self, _name: &str) -> Result<Option<Cli>, String> {
        Ok(None)
    }

    fn nous(&self, name: &str) -> Result<String, String> {
        Err(format!("{} is no nous", words::repr(name)))
    }

    fn drivers(&self) -> BTreeMap<String, Driver> {
        let found = discover_plugins(&self.places, Kind::Env).into_values();
        let read = found.map(|one| {
            let takes = &one.manifest.driver;
            let address = takes["address"].as_str();
            let driver = Driver {
                here: takes["here-default"] == true,
                address: address.map(taken),
            };
            (one.manifest.id, driver)
        });
        // A directory here is opened whether or not its package is found.
        let local = Driver {
            here: true,
            address: None,
        };
        [(LOCAL.to_owned(), local)]
            .into_iter()
            .chain(read)
            .collect()
    }

    fn uninstalled(&self, kind: Kind, name: &str) -> Option<String> {
        lacks(kind, name)
    }

    fn saved(&self, driver: &str, name: &str) -> Option<Value> {
        self.machines.get(driver)?.get(name).cloned()
    }
}

/// The machine of a spec, as a fallback list names one.
pub fn machine(spec: &Spec) -> String {
    format!("{}:{}", spec.driver, spec.provider)
}

/// What the machine of a spec is opened with.
pub fn choose(places: &Places, spec: &Spec) -> Result<Chosen, Failure> {
    let Spec {
        driver, provider, ..
    } = spec;
    let found = find_plugin(places, Kind::Env, driver);
    let is_ours = found.as_ref().is_none_or(|one| one.origin == "builtin");
    if driver == LOCAL && is_ours {
        return Ok(Chosen::Here);
    }
    let Some(plugin) = found else {
        let none = || format!("there is no env driver {driver}");
        return Err(unavailable(lacks(Kind::Env, driver).unwrap_or_else(none)));
    };
    let address = provider.strip_prefix('[');
    let address = address.map(|one| one.trim_end_matches(']').to_owned());
    let config = if provider.is_empty() || address.is_some() {
        drivers::config("", &Value::Null)
    } else {
        let there = There::read(places);
        let kept = format!(
            "runtimes.{driver}.{provider} in {}",
            Path::display(&places.settings_toml())
        );
        let named = words::repr(provider);
        match there.saved(driver, provider) {
            Some(saved) if is_readable(&there, driver, provider) => {
                drivers::config(provider, &saved)
            }
            Some(_) => {
                return Err(unavailable(format!(
                    "the {driver} runtime {named} cannot be read; fix or remove it: {kept}"
                )));
            }
            None => {
                let of = &plugin.manifest.driver;
                let otherwise = match of["here-default"] == true {
                    true => {
                        format!(", or name none for the driver's defaults, as {driver}/<workdir>")
                    }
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

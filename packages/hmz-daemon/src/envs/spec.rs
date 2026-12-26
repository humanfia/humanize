//! Which machine an `-e` puts an environment on, and which it may move to.

use std::path::Path;
use std::sync::{Arc, LazyLock};

use regex::Regex;
use serde_json::Value;

use super::here::LOCAL;
use super::trouble::unavailable;
use super::{drivers, paths, words};
use crate::places::Places;
use crate::plugins::{DiscoveredPlugin, Kind, find_plugin};
use crate::rpc::RpcError;
use crate::seam::Failure;
use crate::store::settings::{effective_machines, read_settings_json};

/// What an environment is spelled as, as a refusal says it.
const SPELLING: &str = "<driver>[@<provider>][/<workdir>]";
static SPELLED: LazyLock<Regex> = LazyLock::new(|| {
    let spelled = r"^(?<driver>[^@/\[\]]*)(?:@(?<provider>\[[^\]/]*\]|[^/]*))?(?<at>/.*)?$";
    Regex::new(spelled).expect("a pattern")
});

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
    /// Reads an `-e`, in the workdir its machine was saved with where it names none, and held to
    /// what its driver takes.
    pub fn read(places: &Places, said: &str) -> Result<Self, Failure> {
        let said = said.trim();
        let refused = |why: String| {
            let said = words::repr(said);
            Failure::from(RpcError::bad_request(format!("-e {said}: {why}")))
        };
        let read = SPELLED.captures(said);
        let read = read.ok_or_else(|| refused(format!("expected {SPELLING}")))?;
        let part = |name: &str| read.name(name).map(|one| one.as_str());
        let (driver, at) = (read["driver"].trim(), part("at"));
        let rest = at.unwrap_or("/<workdir>");
        let provider = takes(places, driver, part("provider"), rest).map_err(refused)?;
        let mut spec = Self {
            driver: driver.to_owned(),
            provider,
            workdir: String::new(),
        };
        if let Some(at) = at {
            // A `~` after the slash is the home there, and no directory of that name.
            let home = at
                .strip_prefix('/')
                .filter(|one| paths::under_home(one).is_some());
            spec.workdir = home.unwrap_or(at).to_owned();
            return Ok(spec);
        }
        let saved = spec.saved(places)?;
        let workdir = saved.as_ref().and_then(|one| one["workdir"].as_str());
        if let Some(workdir) = workdir.filter(|one| !one.is_empty()) {
            spec.workdir = workdir.to_owned();
        } else if spec.names_nobody() || saved.is_some_and(|one| one.is_object()) {
            return Err(refused(format!(
                "expected {SPELLING}; /<workdir> may be left off only for a runtime saved with one"
            )));
        }
        // One that is not saved, or cannot be read, is refused as it is opened, whatever its
        // workdir.
        Ok(spec)
    }

    /// Whether it names no saved machine: none at all, or one by its address.
    fn names_nobody(&self) -> bool {
        self.provider.is_empty() || self.provider.starts_with('[')
    }

    /// The machine as a fallback list names one.
    pub fn machine(&self) -> String {
        format!("{}:{}", self.driver, self.provider)
    }

    /// What is saved of the machine it names, or None where nothing is.
    fn saved(&self, places: &Places) -> Result<Option<Value>, Failure> {
        if self.names_nobody() {
            return Ok(None);
        }
        let saved = effective_machines(&read_settings_json(&places.settings_toml())?);
        let saved = saved.get(&self.driver);
        Ok(saved.and_then(|one| one.get(&self.provider)).cloned())
    }

    /// What it may move to where its machine cannot hold it: each of the machine's fallback
    /// list, whose own lists are not walked on, in the workdir that one was saved with where it
    /// has one. A name of `local` is the driver's default here where nothing is saved as that.
    /// None where the list names this machine, which nothing falls back to: such a machine is not
    /// opened either.
    pub fn fallbacks(&self, places: &Places) -> Result<Vec<Self>, Failure> {
        let saved = self.saved(places)?.filter(is_sound).unwrap_or_default();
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
                Some(saved) if is_sound(&saved) => drivers::config(provider, &saved),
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

/// Whether what is saved of a machine can be read: a table, whose fallback list does not name the
/// machine this runs on.
fn is_sound(saved: &Value) -> bool {
    let mut onward = saved["fallback"].as_array().into_iter().flatten();
    let is_here = |one: &Value| {
        let driver = one.as_str().and_then(|one| one.split_once(':'));
        driver.is_some_and(|one| one.0 == LOCAL)
    };
    saved.is_object() && !onward.any(is_here)
}

/// The provider an `-e` names, held to what its driver takes, and refused saying how to write it.
/// `rest` is its workdir as it was written, or a word standing for one.
fn takes(
    places: &Places,
    driver: &str,
    written: Option<&str>,
    rest: &str,
) -> Result<String, String> {
    let provider = written.unwrap_or("").trim();
    let address = provider
        .strip_prefix('[')
        .and_then(|one| one.strip_suffix(']'));
    if address.is_none() && provider.contains(['[', ']']) {
        return Err(format!("expected {SPELLING}"));
    }
    if driver == LOCAL {
        return match written {
            None => Ok(String::new()),
            Some(_) => Err(format!("local takes no provider; write local{rest}")),
        };
    }
    // One there is no driver for is refused as it is opened.
    let plugin = find_plugin(places, Kind::Env, driver);
    let Some(takes) = plugin.map(|one| one.manifest.driver) else {
        return Ok(provider.to_owned());
    };
    let pattern = takes["address"].as_str();
    let pattern = pattern.and_then(|one| Regex::new(&format!("^(?:{one})$")).ok());
    if let Some(address) = address.map(str::trim) {
        let Some(pattern) = pattern else {
            return Err(format!(
                "{driver} takes no machine nobody saved; {driver}@<name> names a {driver} \
                 runtime saved on the runtimes page of /settings"
            ));
        };
        if !pattern.is_match(address) {
            let address = words::repr(address);
            return Err(format!(
                "{address} is not an address {driver} takes in brackets"
            ));
        }
        return Ok(format!("[{address}]"));
    }
    if !provider.is_empty() {
        return Ok(provider.to_owned());
    }
    if written.is_some() {
        return Err(format!(
            "an @ is written only before a provider; write {driver}{rest}"
        ));
    }
    if takes["here-default"] != true {
        let unsaved = match pattern {
            Some(_) => format!(", or {driver}@[<address>]{rest} for one not saved"),
            None => String::new(),
        };
        return Err(format!(
            "{driver} has nothing on this machine; name a runtime saved for it: write \
             {driver}@<name>{rest}{unsaved}"
        ));
    }
    Ok(String::new())
}

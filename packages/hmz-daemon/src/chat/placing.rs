//! Where a chat works, as `-e` spells an environment after `<role>=`.

use std::path::{Component, Path, PathBuf};
use std::sync::LazyLock;

use hmz_wire::pyjson::quoted;
use regex::Regex;
use serde_json::Value;

use crate::places::Places;
use crate::plugins::{Kind, discover_plugins};
use crate::seam::Failure;
use crate::seam::env::EnvDriver;
use crate::seam::reach::Envs;
use crate::store::settings::{effective_machines, read_settings_json};

const LOCAL: &str = "local";
/// What `-e` takes, as a message says it.
const SPELLING: &str = "<role>=<driver>[@<provider>][/<workdir>]";

/// An environment, read and checked against the drivers installed and the machines saved.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Place {
    pub driver: String,
    /// A saved machine's name, an address in brackets, or "" for this machine.
    pub provider: String,
    /// Absolute, or under `~`.
    pub workdir: String,
}

fn at(driver: &str, provider: &str) -> String {
    match provider {
        "" => driver.to_owned(),
        provider => format!("{driver}@{provider}"),
    }
}

/// A path as `-e` writes it back: no `.`, no slash twice, none at its end.
fn plain(said: &str) -> String {
    let names = said.split('/').filter(|one| !one.is_empty() && *one != ".");
    let names = names.collect::<Vec<_>>().join("/");
    if said.starts_with('/') {
        format!("/{names}")
    } else {
        names
    }
}

impl Place {
    pub fn spelled(&self) -> String {
        let workdir = self.workdir.trim_start_matches('/');
        format!("{}/{workdir}", at(&self.driver, &self.provider))
    }

    /// The directory of this machine it is, where it is one and can be told which.
    pub fn here(&self) -> Option<PathBuf> {
        if self.driver != LOCAL {
            return None;
        }
        let Some(within) = self.workdir.strip_prefix('~') else {
            return Some(self.workdir.clone().into());
        };
        if !within.is_empty() && !within.starts_with('/') {
            return None;
        }
        let within = within.trim_start_matches('/');
        Some(std::env::home_dir().unwrap_or_default().join(within))
    }

    /// Whether it may be `/` where it is: said so, or known only once it is opened.
    pub fn rooted(&self, places: &Places) -> bool {
        let own = discover_plugins(places, Kind::Env).remove(&self.driver);
        let own = own.is_some_and(|one| one.origin == "builtin");
        !own || self.workdir == "~" || self.workdir.trim_matches('/').is_empty()
    }

    /// Reads one, refused in the words `-e` refuses it with.
    pub fn read(places: &Places, said: &str) -> Result<Self, String> {
        static SHAPE: LazyLock<Regex> = LazyLock::new(|| {
            let shape = r"(?s)^([^@/\[\]]*)(?:@(\[[^\]/]*\]|[^/]*))?(/.*)?$";
            Regex::new(shape).expect("a pattern")
        });
        let asked = said.trim();
        let role = "workspace";
        let no = |why: String| format!("-e {}: {why}", quoted(&format!("{role}={asked}")));
        let expected = || no(format!("expected {SPELLING}"));
        let read = SHAPE.captures(asked).ok_or_else(expected)?;
        let part = |which| read.get(which).map(|one| one.as_str());
        let (named, written) = (part(1).unwrap_or(""), part(2));

        let there = discover_plugins(places, Kind::Env);
        let driver = named.trim();
        // This machine's own directories are opened here, by no package.
        let own = (driver == LOCAL).then_some(&Value::Null);
        let manifest = there.get(driver).map(|one| &one.manifest.driver).or(own);
        let Some(manifest) = manifest else {
            let there: Vec<&str> = there.keys().map(String::as_str).collect();
            let there = there.join(", ");
            return Err(no(format!(
                "{} is not a driver; one of {there}",
                quoted(named)
            )));
        };
        let here = manifest["here-default"] == Value::Bool(true);
        let address = manifest["address"].as_str().map(|one| {
            Regex::new(&format!("^(?:{one})$"))
                .map_err(|why| no(format!("the address {driver} takes cannot be read: {why}")))
        });
        let address = address.transpose()?;
        let held = read_settings_json(&places.settings_toml()).unwrap_or(Value::Null);
        let saved = effective_machines(&held).remove(driver).unwrap_or_default();

        let rest = part(3).unwrap_or("/<workdir>");
        let instead = |one: &str| format!("write {role}={}{rest}", at(driver, one));
        let provider = written.unwrap_or("").trim();
        let bracketed = provider
            .strip_prefix('[')
            .and_then(|one| one.strip_suffix(']'));
        if bracketed.is_none() && provider.contains(['[', ']']) {
            return Err(expected());
        }
        let unsaved = match address {
            Some(_) => format!(", or {driver}@[<address>]{rest} for one not saved"),
            None => String::new(),
        };
        let provider = if driver == LOCAL {
            if written.is_some() {
                return Err(no(format!("local takes no provider; {}", instead(""))));
            }
            String::new()
        } else if let Some(host) = bracketed {
            let Some(address) = &address else {
                return Err(no(format!(
                    "{driver} takes no machine nobody saved; {driver}@<name> names a {driver} \
                     runtime saved on the runtimes page of /settings"
                )));
            };
            let host = host.trim();
            if !address.is_match(host) {
                let host = quoted(host);
                let why = format!("{host} is not an address {driver} takes in brackets");
                return Err(no(why));
            }
            format!("[{host}]")
        } else if provider.is_empty() {
            if written.is_some() {
                let why = "an @ is written only before a provider";
                return Err(no(format!("{why}; {}", instead(""))));
            }
            if !here {
                return Err(no(format!(
                    "{driver} has nothing on this machine; name a runtime saved for it: \
                     {}{unsaved}",
                    instead("<name>")
                )));
            }
            String::new()
        } else if saved.contains_key(provider) {
            provider.to_owned()
        } else {
            let none = format!("no {driver} runtime is saved as {}", quoted(provider));
            let why = if address.is_some_and(|one| one.is_match(provider)) {
                let instead = instead(&format!("[{provider}]"));
                format!("{none}; {instead} for one not saved")
            } else if provider == LOCAL && here {
                format!(
                    "{driver} on this machine names no provider; {}",
                    instead("")
                )
            } else {
                let otherwise = match here {
                    true => format!(", or {} for {driver} on this machine", instead("")),
                    false => String::new(),
                };
                let page = "save one on the runtimes page of /settings";
                format!("{none}; {page}{otherwise}{unsaved}")
            };
            return Err(no(why));
        };

        let own = saved.get(&provider).and_then(|one| one["workdir"].as_str());
        let own = own.filter(|one| !one.is_empty());
        let Some(workdir) = part(3).or(own) else {
            return Err(no(format!(
                "expected {SPELLING}; /<workdir> may be left off only for a runtime saved with one"
            )));
        };
        let within = workdir.trim_start_matches('/');
        let workdir = match within.starts_with('~') && !workdir.starts_with("//") {
            true => plain(within),
            false => plain(&format!("/{within}")),
        };
        Ok(Self {
            driver: driver.to_owned(),
            provider,
            workdir,
        })
    }

    /// Opens it: refused where it cannot be reached, or is not there.
    pub async fn open(&self, envs: &dyn Envs) -> Result<std::sync::Arc<dyn EnvDriver>, Failure> {
        match self.here() {
            Some(at) if at.is_absolute() => envs.local(&at).await,
            None if self.driver == LOCAL => {
                let named = &self.workdir;
                let why = format!("{named} is in the home of another user; write its whole path");
                Err(Failure::refused(400, why))
            }
            _ => envs.open(&self.spelled()).await,
        }
    }
}

/// Reads an environment a client names, spelled again as `-e` writes it.
pub fn env_spec(places: &Places, said: Option<&Value>) -> Result<String, String> {
    let said = said.and_then(Value::as_str).map_or("", str::trim);
    if said.is_empty() {
        return Err("env is <driver>[@<runtime>][/<directory>]".to_owned());
    }
    Place::read(places, said).map(|one| one.spelled())
}

/// A directory as it is said to a harness driver: absolute, and not through what it links to.
pub fn absolute(at: &Path) -> PathBuf {
    let at = std::path::absolute(at).unwrap_or_else(|_| at.to_owned());
    at.components()
        .filter(|one| *one != Component::CurDir)
        .collect()
}

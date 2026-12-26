//! Where a chat works, as `-e` spells an environment after `<role>=`.

use std::path::{Component, Path, PathBuf};

use serde_json::{Value, json};

use crate::envs::read_env;
use crate::flow_names::given::{EnvSpec, place};
use crate::places::Places;
use crate::plugins::{Kind, discover_plugins};
use crate::run::drivers::Machines;
use crate::seam::Failure;
use crate::seam::env::EnvDriver;
use crate::seam::reach::Envs;
use crate::store::settings::read_settings_json;

const LOCAL: &str = "local";

/// An environment, read and checked against the drivers installed and the machines saved.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Place(EnvSpec);

impl Place {
    pub fn spelled(&self) -> String {
        place(&self.0.driver, &self.0.provider, &self.0.workdir)
    }

    /// The directory of this machine it is, where it is one and can be told which.
    pub fn here(&self) -> Option<PathBuf> {
        if self.0.driver != LOCAL {
            return None;
        }
        let Some(within) = self.0.workdir.strip_prefix('~') else {
            return Some(self.0.workdir.clone().into());
        };
        if !within.is_empty() && !within.starts_with('/') {
            return None;
        }
        let within = within.trim_start_matches('/');
        Some(std::env::home_dir().unwrap_or_default().join(within))
    }

    /// Whether it may be `/` where it is: said so, or known only once it is opened.
    pub fn rooted(&self, places: &Places) -> bool {
        let own = discover_plugins(places, Kind::Env).remove(&self.0.driver);
        let own = own.is_some_and(|one| one.origin == "builtin");
        !own || rooted(&self.0.workdir)
    }

    /// Its directory, as it was said.
    pub fn workdir(&self) -> &str {
        &self.0.workdir
    }

    /// The machine it is on, without where on it.
    pub fn runtime(&self) -> String {
        runtime(&self.0.driver, &self.0.provider)
    }

    /// Whether the driver of its machine says its machines cannot fence, asked before any is
    /// brought up; None where it does not say, as Humanize's own do not.
    pub async fn unfenced(&self, places: &Places, envs: &dyn Envs) -> Option<bool> {
        let (driver, name) = (&self.0.driver, &self.0.provider);
        let own = discover_plugins(places, Kind::Env).remove(driver);
        // The settings of a machine named by its address are read only as it is opened.
        if own.is_none_or(|one| one.origin == "builtin") || name.starts_with('[') {
            return None;
        }
        let config = if name.is_empty() {
            json!({})
        } else {
            let held = read_settings_json(&places.settings_toml()).ok()?;
            Machines::of(&held).config(driver, name)?.clone()
        };
        envs.unfenced(driver, name, &config).await
    }

    /// Reads one, refused in the words `-e` refuses it with.
    pub fn read(places: &Places, said: &str) -> Result<Self, String> {
        let read = read_env(places, "workspace", said.trim());
        read.map(|(spec, _)| Self(spec)).map_err(|why| why.message)
    }

    /// Opens it: refused where it cannot be reached, or is not there.
    pub async fn open(&self, envs: &dyn Envs) -> Result<std::sync::Arc<dyn EnvDriver>, Failure> {
        match self.here() {
            Some(at) if at.is_absolute() => envs.local(&at).await,
            None if self.0.driver == LOCAL => {
                let named = &self.0.workdir;
                let why = format!("{named} is in the home of another user; write its whole path");
                Err(Failure::refused(400, why))
            }
            _ => envs.open(&self.spelled()).await,
        }
    }
}

/// Whether a directory of another machine is `/`, or may be: `~` is the home of who signs in there.
pub fn rooted(workdir: &str) -> bool {
    let mut at = Vec::new();
    for one in Path::new(workdir).components() {
        match one {
            Component::Normal(name) => at.push(name),
            Component::ParentDir => drop(at.pop()),
            _ => {}
        }
    }
    at.is_empty() || (at.len() == 1 && at[0] == "~")
}

/// A machine, as `-e` spells one.
pub fn runtime(driver: &str, provider: &str) -> String {
    match provider {
        "" => driver.to_owned(),
        provider => format!("{driver}@{provider}"),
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_directory_that_may_be_the_root_is_told() {
        for at in ["/", "//", "/.", "/a/..", "~", "~/.", "/../"] {
            assert!(rooted(at), "{at}");
        }
        for at in ["/a", "~/a", "~nobody", "/a/../b"] {
            assert!(!rooted(at), "{at}");
        }
        let said = [runtime("ssh", "lab"), runtime("double", "")];
        assert_eq!(said, ["ssh@lab", "double"]);
    }
}

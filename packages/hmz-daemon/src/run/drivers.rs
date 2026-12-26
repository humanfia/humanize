//! What an `-a` and an `-e` may name: the harnesses and env drivers installed, and the machines
//! saved.

use std::collections::{BTreeMap, BTreeSet};
use std::path::PathBuf;
use std::sync::Arc;

use async_trait::async_trait;
use hmz_wire::pyjson::quoted;
use regex::Regex;
use serde_json::Value;

use crate::flow_names::known::taken;
use crate::harness::Harnesses;
use crate::placement::Machine;
use crate::places::Places;
use crate::plugins::{
    DiscoveredPlugin, Kind, PluginManifest, discover_plugins, lacks, load_manifest,
};
use crate::store::settings::effective_machines;

/// A harness, as far as what a role may ask of it.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Harness {
    /// The id of its driver, which a role may ask for: that of the protocol for one added by hand.
    pub id: String,
    /// The name its accounts and its spec are written under: its driver's own, or the one it was
    /// added by hand under.
    pub cli: String,
    /// The agent mixins it serves, by their class names.
    pub capabilities: BTreeSet<String>,
    /// The modes of reflective tool it takes: `cli`, `mcp`.
    pub reflective: BTreeSet<String>,
    /// Whether its turns work in no environment.
    pub nowhere: bool,
}

impl Harness {
    /// What the manifest of its driver says of it.
    pub fn of(said: &PluginManifest) -> Self {
        let words = said.words("agent-mixins").unwrap_or_default();
        let mut capabilities: BTreeSet<String> = words.iter().map(|one| mixin(one)).collect();
        // One that forks a session forks it in place too.
        if words.contains(&"fork") {
            capabilities.insert(mixin("fork-in-place"));
        }
        let reflective = said.words("reflective").unwrap_or(vec!["cli", "mcp"]);
        Self {
            id: said.id.clone(),
            cli: said.id.clone(),
            capabilities,
            reflective: reflective.into_iter().map(str::to_owned).collect(),
            nowhere: !said.environment(),
        }
    }
}

/// An env driver, as far as what an `-e` may ask of it.
#[derive(Debug, Clone, Default)]
pub struct EnvKind {
    pub id: String,
    /// Whether `-e <id>/<path>`, naming no machine, is it on this machine.
    pub here_default: bool,
    /// What `-e <id>@[<address>]/...` may hold in its brackets.
    pub address: Option<Regex>,
    /// Whether it is Humanize's own.
    pub builtin: bool,
    /// What of a machine it may grant, by the class names of the mixins.
    pub grants: Vec<String>,
}

/// What harnesses and env drivers there are.
#[async_trait]
pub trait Drivers: Send + Sync {
    /// The harness a name or an alias means, or why one that is there cannot be used.
    fn harness(&self, name: &str) -> Result<Option<Harness>, String>;
    /// That harness as the package it is driven by has it, where the nearest will not load.
    async fn driven(&self, harness: Harness) -> Harness {
        harness
    }
    /// Whether what the driver of a harness depends on is still to be installed.
    fn is_unprepared(&self, _harness: &str) -> bool {
        false
    }
    /// Ends the processes of harness drivers nobody uses, and the others once nobody does.
    fn rests(&self) {}
    fn envs(&self) -> BTreeMap<String, EnvKind>;
    /// How to install an env driver only the workspace has, which runs from no workspace.
    fn uninstalled(&self, _env: &str) -> Option<String> {
        None
    }
}

/// The class of an agent mixin a manifest names: `fork-in-place` is `ForkInPlaceAgentMixin`.
fn mixin(word: &str) -> String {
    let words = word.split('-').map(|one| {
        let mut chars = one.chars();
        let first = chars.next().map(|one| one.to_ascii_uppercase());
        first.into_iter().chain(chars).collect::<String>()
    });
    words.collect::<String>() + "AgentMixin"
}

/// The class of an env mixin a manifest names.
fn amount(word: &str) -> Option<&'static str> {
    AMOUNTS.iter().find(|one| one.0 == word).map(|one| one.1)
}

/// The env mixins a driver's manifest says of it. Every other depends on the machine, and is known
/// once that is reached.
pub const AMOUNTS: [(&str, &str); 4] = [
    ("cpu", "CPUEnvMixin"),
    ("memory", "MemoryEnvMixin"),
    ("gpu", "GPUEnvMixin"),
    ("image", "ImageEnvMixin"),
];

/// Those found on this machine.
pub struct Installed {
    pub places: Places,
    /// Whose own packages are named where they are not installed.
    pub workspace: PathBuf,
    pub harnesses: Arc<Harnesses>,
}

impl Installed {
    fn project(&self, kind: Kind, name: &str) -> Option<String> {
        let (dir, word) = match kind {
            Kind::Env => ("envdrivers", "env"),
            _ => ("harnessdrivers", "harness"),
        };
        let within = std::fs::read_dir(self.workspace.join(".hmz").join(dir)).ok()?;
        let mut within: Vec<PathBuf> = within.flatten().map(|one| one.path()).collect();
        within.sort();
        within.into_iter().find_map(|at| {
            let said = load_manifest(&at, kind).ok()?;
            (said.id == name || said.answers_to(name)).then(|| {
                let at = shell_quoted(&at.to_string_lossy());
                format!(
                    "{} runs only from an installed copy. Install or refresh it with \
                     hmz driver {word} install {at}",
                    said.id
                )
            })
        })
    }
}

/// A word as a shell reads it back.
pub fn shell_quoted(said: &str) -> String {
    let plain = |one: char| one.is_ascii_alphanumeric() || "@%+=:,./-_".contains(one);
    if !said.is_empty() && said.chars().all(plain) {
        return said.to_owned();
    }
    format!("'{}'", said.replace('\'', r#"'"'"'"#))
}

#[async_trait]
impl Drivers for Installed {
    fn harness(&self, name: &str) -> Result<Option<Harness>, String> {
        let Some((plugin, _, cli)) = crate::harness::finds(&self.places, name)? else {
            return match self.project(Kind::Harness, name) {
                Some(why) => Err(why),
                None => Ok(None),
            };
        };
        Ok(Some(Harness {
            cli,
            ..Harness::of(&plugin.manifest)
        }))
    }

    async fn driven(&self, harness: Harness) -> Harness {
        let driven = self.harnesses.driver(&harness.id).await;
        let Some(one) = driven else { return harness };
        Harness {
            cli: harness.cli,
            ..Harness::of(&one.manifest)
        }
    }

    fn is_unprepared(&self, harness: &str) -> bool {
        self.harnesses.is_unprepared(harness)
    }

    fn rests(&self) {
        self.harnesses.rests();
    }

    fn envs(&self) -> BTreeMap<String, EnvKind> {
        let read = |(id, one): (String, DiscoveredPlugin)| {
            let said = &one.manifest.driver;
            let address = said["address"].as_str();
            let kind = EnvKind {
                id: id.clone(),
                here_default: said["here-default"] == Value::Bool(true),
                address: address.map(taken),
                builtin: one.origin == "builtin",
                grants: one
                    .manifest
                    .words("env-mixins")
                    .map_or_else(Vec::new, |all| {
                        all.into_iter()
                            .filter_map(amount)
                            .map(str::to_owned)
                            .collect()
                    }),
            };
            (id, kind)
        };
        let found = discover_plugins(&self.places, Kind::Env);
        found.into_iter().map(read).collect()
    }

    fn uninstalled(&self, env: &str) -> Option<String> {
        let lacks = || lacks(Kind::Env, env);
        self.project(Kind::Env, env).or_else(lacks)
    }
}

/// The machines written down, by driver and name.
#[derive(Debug, Clone, Default)]
pub struct Machines(BTreeMap<String, BTreeMap<String, Value>>);

impl Machines {
    pub fn of(settings: &Value) -> Self {
        let mut held = effective_machines(settings);
        // One that is no table is none.
        held.values_mut()
            .for_each(|all| all.retain(|_, one| one.is_object()));
        Self(held)
    }

    fn plain(name: &str) -> bool {
        let first = name
            .bytes()
            .next()
            .is_some_and(|one| one.is_ascii_alphanumeric());
        first
            && name
                .bytes()
                .all(|one| one.is_ascii_alphanumeric() || b"._-".contains(&one))
    }

    /// Whether one of a driver is written down under a name, whether or not it can be read.
    pub fn saved(&self, driver: &str, name: &str) -> bool {
        let held = self.0.get(driver).filter(|_| Self::plain(name));
        held.is_some_and(|one| one.contains_key(name))
    }

    fn find(&self, driver: &str, name: &str) -> Option<&Value> {
        let held = self
            .0
            .get(driver)
            .filter(|_| driver != "local" && Self::plain(name))?;
        held.get(name)
    }

    /// The directory it was written down with, or "".
    pub fn workdir(&self, driver: &str, name: &str) -> &str {
        let found = self.find(driver, name);
        found.and_then(|one| one["workdir"].as_str()).unwrap_or("")
    }

    /// What it falls back to, each a driver and a name, in the order they are tried.
    pub fn fallbacks(&self, driver: &str, name: &str) -> Vec<(String, String)> {
        let said = self.find(driver, name).map(|one| &one["fallback"]);
        let said = match said {
            Some(Value::Array(all)) => all.iter().filter_map(Value::as_str).collect(),
            Some(Value::String(one)) => vec![one.as_str()],
            _ => Vec::new(),
        };
        let parted = |one: &str| {
            let (driver, name) = one.split_once(':').unwrap_or((one, ""));
            (driver.to_owned(), name.to_owned())
        };
        said.into_iter().map(parted).collect()
    }

    /// Those opted in to being chosen, by a driver there is.
    pub fn opted_in(&self, there: &BTreeMap<String, EnvKind>) -> Vec<Machine> {
        let all = self.0.iter().flat_map(|(driver, all)| {
            let kind = there.get(driver);
            all.iter().filter_map(move |(name, entry)| {
                let capabilities = kind?.grants.clone();
                let one = Machine::saved(driver, name, entry);
                (one.auto && self.find(driver, name).is_some()).then_some(Machine {
                    capabilities,
                    ..one
                })
            })
        });
        all.collect()
    }

    pub fn config(&self, driver: &str, name: &str) -> Option<&Value> {
        self.find(driver, name)
    }
}

/// Some roles, as a message says them.
pub fn roles<'a>(names: impl IntoIterator<Item = &'a str>) -> String {
    let said: Vec<String> = names.into_iter().map(quoted).collect();
    if said.is_empty() {
        "none".to_owned()
    } else {
        said.join(", ")
    }
}

#[cfg(test)]
mod tests {
    use serde_json::json;

    use super::*;
    use crate::harness::Means;
    use crate::plugins::drivers::Drivers as Processes;
    use crate::run::specs::parse_envs;

    /// REQ-ENVDRV-002: the pattern is Python's, and not every one of those is one here. The driver
    /// holds an address to it.
    #[test]
    fn an_address_no_pattern_here_can_hold_is_left_to_its_driver() {
        let root = tempfile::tempdir().unwrap();
        let at = |name: &str| root.path().join(name).join("hmz");
        let places = Places {
            config: at("config"),
            data: at("data"),
            state: at("state"),
            cache: at("cache"),
            machine: at("run"),
        };
        for (id, takes) in [
            ("odd", "address = '(?!-)[a-z]+'"),
            ("none", ""),
            ("toy", ""),
        ] {
            let package = places.data.join("envdrivers").join(id);
            std::fs::create_dir_all(&package).unwrap();
            let said = format!(
                "format = '1'\ntype = 'env-driver'\nid = '{id}'\nname = 'A'\ndescription = 'A'\n\
                 [exec]\ncommand = ['none']\n[driver]\nenv-mixins = ['cpu']\npool = 'compute'\n\
                 here-default = {}\n{takes}\n",
                id == "toy"
            );
            std::fs::write(package.join("hmz.toml"), said).unwrap();
        }
        let drivers = Processes::own();
        let known = Installed {
            harnesses: Harnesses::new(places.clone(), drivers, Means::default()),
            places,
            workspace: root.path().to_owned(),
        };
        let read = |said: &str| parse_envs(&[format!("a={said}")], &known, &Machines::default());

        let taken = read("odd@[north]/w").unwrap();
        assert_eq!(
            (taken[0].provider.as_str(), taken[0].workdir.as_str()),
            ("[north]", "/w")
        );
        let why = read("none@[north]/w").unwrap_err();
        assert!(why.contains("none takes no machine nobody saved"), "{why}");

        // One that is on this machine unless said otherwise needs no provider named.
        let here = read("toy/x").unwrap();
        let here = (&*here[0].driver, &*here[0].provider, &*here[0].workdir);
        assert_eq!(here, ("toy", "", "/x"));
        // The directory a machine was saved with is one from its root, however it was written.
        let saved = json!({"machines": {"odd": {"box": {"workdir": "srv"}}}});
        let saved = Machines::of(&saved);
        let read = parse_envs(&["a=odd@box".to_owned()], &known, &saved).unwrap();
        assert_eq!(read[0].workdir, "/srv");
    }
}

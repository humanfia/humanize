//! What harnesses there are, read off the manifests of their drivers and off the settings.

use serde_json::Value;

use crate::places::Places;
use crate::plugins::{DiscoveredPlugin, Kind, discover_plugins, lacks};
use crate::store::settings;

/// How a harness is reached.
#[derive(Debug, Clone)]
pub enum Source {
    Driver(Box<DiscoveredPlugin>),
    /// The command of a CLI somebody added by hand, spoken to in the Agent Client Protocol.
    Added(Vec<String>),
}

#[derive(Debug, Clone)]
pub struct Harness {
    pub id: String,
    pub source: Source,
}

impl Harness {
    fn answers_to(&self, name: &str) -> bool {
        match &self.source {
            Source::Driver(plugin) => plugin.manifest.answers_to(name),
            Source::Added(_) => self.id == name,
        }
    }
}

/// Every harness there is, in the order they are listed.
#[derive(Debug, Clone, Default)]
pub struct Known(Vec<Harness>);

impl Known {
    pub fn new(harnesses: Vec<Harness>) -> Self {
        Self(harnesses)
    }

    /// Reads them, starting nothing. An added CLI a driver answers to the name of is the driver's.
    /// Settings that cannot be read add none.
    pub fn read(places: &Places) -> Self {
        Self::of(places, &settings::read(&places.settings_toml()))
    }

    /// Those there are by these settings.
    pub fn of(places: &Places, settings: &Value) -> Self {
        let drivers = discover_plugins(places, Kind::Harness).into_values();
        let mut drivers: Vec<_> = drivers
            .map(|plugin| Harness {
                id: plugin.manifest.id.clone(),
                source: Source::Driver(Box::new(plugin)),
            })
            .collect();
        drivers.sort_by_key(|one| match &one.source {
            Source::Driver(plugin) => plugin.manifest.driver["order"].as_i64().unwrap_or(1000),
            Source::Added(_) => i64::MAX,
        });
        let mut known = Self(drivers);
        for (name, entry) in settings["clis"].as_object().into_iter().flatten() {
            if let (None, Some(command)) = (known.named(name), command(entry)) {
                known.0.push(Harness {
                    id: name.clone(),
                    source: Source::Added(command),
                });
            }
        }
        known
    }

    /// The harness of a name, or of an alias.
    pub fn named(&self, name: &str) -> Option<&Harness> {
        let own = self.0.iter().find(|one| one.id == name);
        own.or_else(|| self.0.iter().find(|one| one.answers_to(name)))
    }

    /// Whether there is a harness of a name, or why there is not where one is Humanize's own.
    pub fn there(&self, name: &str) -> Result<bool, String> {
        match self.named(name) {
            Some(_) => Ok(true),
            None => lacks(Kind::Harness, name).map_or(Ok(false), Err),
        }
    }

    pub fn iter(&self) -> impl Iterator<Item = &Harness> {
        self.0.iter()
    }
}

/// The command of an entry of `clis`, or None for an entry that is ignored.
fn command(entry: &Value) -> Option<Vec<String>> {
    let argv = match entry {
        Value::Object(said) => {
            let known = |key: &String| ["command", "hosts", "state"].contains(&key.as_str());
            let lists = ["hosts", "state"].map(|key| said.get(key).is_none_or(Value::is_array));
            if !said.keys().all(known) || lists != [true; 2] {
                return None;
            }
            said.get("command")?
        }
        entry => entry,
    };
    let argv = argv.as_array().filter(|all| !all.is_empty())?;
    let text = |one: &Value| one.as_str().map_or_else(|| one.to_string(), str::to_owned);
    Some(argv.iter().map(text).collect())
}

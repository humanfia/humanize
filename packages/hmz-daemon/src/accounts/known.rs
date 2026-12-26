//! What harnesses there are, read off the manifests of their drivers and off the settings.

use serde_json::Value;

use crate::harness::added::all;
use crate::places::Places;
use crate::plugins::finding::Driver;
use crate::plugins::{Kind, found, lacks};
use crate::store::settings;

/// How a harness is reached.
#[derive(Debug, Clone)]
pub enum Source {
    Driver(Box<Driver>),
    /// The command of a CLI somebody added by hand, spoken to in the Agent Client Protocol.
    Added(Vec<String>),
}

#[derive(Debug, Clone)]
pub struct Harness {
    pub id: String,
    pub source: Source,
    /// The packages of its id that the nearest hides, for where that will not load.
    pub behind: Vec<Driver>,
}

impl Harness {
    fn answers_to(&self, name: &str) -> bool {
        match &self.source {
            Source::Driver(one) => one.plugin.manifest.answers_to(name),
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
        let (mut found, _) = found(places, Kind::Harness);
        let mut drivers = std::mem::take(&mut found.drivers);
        drivers.sort_by_key(|one| one.plugin.manifest.order());
        let drivers = drivers.into_iter().map(|one| Harness {
            id: one.id().to_owned(),
            behind: found.behind(&one).cloned().collect(),
            source: Source::Driver(Box::new(one)),
        });
        let mut known = Self(drivers.collect());
        for (name, command) in all(settings) {
            if let (None, Ok(command)) = (known.named(name), command) {
                known.0.push(Harness {
                    id: name.clone(),
                    source: Source::Added(command),
                    behind: Vec::new(),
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

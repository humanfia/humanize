//! What each account was last said to run, kept under the machine directory.

use std::path::PathBuf;
use std::sync::Arc;

use hmz_wire::harness::{DriverInfo, Model};
use serde_json::{Value, json};
use time::macros::format_description;
use time::{Duration, OffsetDateTime, PrimitiveDateTime};

use super::known::{Harness, Source};
use super::profile::UNSAID;
use super::store::{indented, name_refused};
use crate::places::{Places, atomic_write};
use crate::seam::reach::Offered;
use crate::store::secrets::utc_stamp;

/// The catalogue of the machine's own account, which is no name an account may have.
const LOCAL: &str = "_local";
/// How old an answer may be before it is asked for again unasked.
const STALE: Duration = Duration::days(7);

/// Where the catalogues are kept.
#[derive(Debug, Clone)]
pub struct Catalogue(PathBuf);

impl Catalogue {
    pub fn new(places: &Places) -> Self {
        Self(places.machine.join("models"))
    }

    fn at(&self, cli: &str, account: &str) -> Option<PathBuf> {
        let name = match account {
            "" => LOCAL,
            name if name_refused(name).is_some() => return None,
            name => name,
        };
        Some(self.0.join(cli).join(format!("{name}.json")))
    }

    fn read(&self, cli: &str, account: &str) -> Value {
        let at = self.at(cli, account);
        let said = at.and_then(|at| std::fs::read(at).ok());
        said.and_then(|said| serde_json::from_slice(&said).ok())
            .unwrap_or_default()
    }

    /// The models kept of an account, which is none for one never asked.
    pub fn kept(&self, cli: &str, account: &str) -> Vec<Model> {
        let said = self.read(cli, account);
        let models = said["models"].as_array().into_iter().flatten();
        let models = models.filter_map(|one| {
            let name = one["name"].as_str().filter(|name| !name.is_empty())?;
            let efforts = one["efforts"].as_array()?.iter();
            let text = |one: &Value| one.as_str().map_or_else(|| one.to_string(), str::to_owned);
            Some(Model {
                name: name.to_owned(),
                efforts: efforts.map(text).collect(),
                swarms: Some(one["swarms"] == true),
            })
        });
        models.collect()
    }

    /// When an account was last asked, or "" for never.
    pub fn asked(&self, cli: &str, account: &str) -> String {
        let said = self.read(cli, account);
        said["asked"].as_str().unwrap_or_default().to_owned()
    }

    /// Whether what an account was said to run is too old to go on offering, or never was.
    pub fn stale(&self, cli: &str, account: &str) -> bool {
        overdue(&self.asked(cli, account), OffsetDateTime::now_utc())
    }

    /// The models to offer: those kept, or what is known of a CLI never asked.
    pub fn offered(
        &self,
        harness: &Harness,
        info: Option<&Arc<DriverInfo>>,
        account: &str,
    ) -> Vec<Model> {
        let kept = self.kept(&harness.id, account);
        let (true, Some(info)) = (kept.is_empty(), info) else {
            return kept;
        };
        let named = match (&harness.source, &info.models) {
            // One, for an agent on it to be configured at all.
            (Source::Added(_), _) => vec![UNSAID.to_owned()],
            (Source::Driver(_), Some(listing)) => listing.advisory.clone(),
            (Source::Driver(_), None) => Vec::new(),
        };
        let at_every_effort = |name| Model {
            name,
            efforts: info.profile.efforts.clone(),
            swarms: info.profile.swarms,
        };
        named.into_iter().map(at_every_effort).collect()
    }

    /// Keeps what an account was just said to run, each model once.
    pub fn keep(&self, cli: &str, account: &str, models: &[Model]) -> Result<(), String> {
        let at = self.at(cli, account).ok_or("it is no account's name")?;
        let mut whole: Vec<Value> = Vec::new();
        for one in models {
            if one.name.is_empty() || whole.iter().any(|held| held["name"] == one.name) {
                continue;
            }
            let swarms = one.swarms == Some(true);
            whole.push(json!({"name": one.name, "efforts": one.efforts, "swarms": swarms}));
        }
        let whole = indented(&json!({"asked": utc_stamp(), "models": whole}));
        atomic_write(&at, whole.as_bytes(), 0o600).map_err(|why| format!("{why:#}"))
    }

    pub fn forget(&self, cli: &str, account: &str) {
        if let Some(at) = self.at(cli, account) {
            let _ = std::fs::remove_file(at);
        }
    }
}

impl crate::seam::reach::Models for Catalogue {
    fn offered(&self, harness: &str, account: &str) -> Option<Offered> {
        let asked = self.asked(harness, account);
        let models = self.kept(harness, account);
        let day = asked.split('T').next().unwrap_or_default().to_owned();
        (!models.is_empty()).then_some(Offered { models, asked: day })
    }
}

fn overdue(asked: &str, now: OffsetDateTime) -> bool {
    let form = format_description!("[year]-[month]-[day]T[hour]:[minute]:[second]Z");
    let asked = PrimitiveDateTime::parse(asked, form);
    asked.map_or(true, |at| now - at.assume_utc() > STALE)
}

#[cfg(test)]
mod tests {
    use time::macros::datetime;

    use super::*;

    #[test]
    fn an_answer_is_stale_after_a_week() {
        let now = datetime!(2026-03-10 12:00:00 UTC);
        assert!(!overdue("2026-03-03T12:00:00Z", now));
        assert!(overdue("2026-03-03T11:59:59Z", now));
        assert!(!overdue("2027-01-01T00:00:00Z", now));
        for never in ["", "2026-03-10", "yesterday"] {
            assert!(overdue(never, now), "{never:?}");
        }
    }
}

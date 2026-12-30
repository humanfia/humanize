//! What the settings of this machine say of every run started here.

use std::sync::LazyLock;

use crate::wire::harness::Strictness;
use regex::Regex;
use serde_json::{Value, json};

use super::budget;
use super::roles::refused;
use crate::lifecycle::logs;
use crate::places::Places;
use crate::seam::Failure;
use crate::store::settings::read_settings_json;

/// The setting that holds every finite cost limit strictly.
const STRICT: &str = "strict_cost_caps";

/// The settings of this machine, as a start reads them.
pub struct Settings {
    /// What they set: nothing, where their file cannot be read.
    pub held: Value,
    /// The file, where it cannot be read.
    unread: Option<String>,
}

impl Settings {
    pub fn read(places: &Places) -> Self {
        let at = places.settings_toml();
        match read_settings_json(&at) {
            Ok(held) => Self { held, unread: None },
            Err(_) => Self {
                held: json!({}),
                unread: Some(at.to_string_lossy().into_owned()),
            },
        }
    }

    /// How strictly a run that may spend `asked` holds its cost limit. Refused where it has one
    /// and what holds it cannot be read: a limit that was to be strict must not read as loose.
    pub fn strict(&self, asked: &budget::Asked) -> Result<Strict, Failure> {
        match &self.unread {
            Some(at) if asked.capped().is_some() => Err(refused(format!(
                "whether its cost limit is to be held strictly cannot be known: {at} cannot be \
                 read; correct or remove it, or start with budget.cost=inf"
            ))),
            _ => Ok(Strict::read(&self.held)),
        }
    }
}

/// How strictly a run holds its finite cost limits, and which layer of the settings said so.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Strict {
    pub level: Strictness,
    /// `settings`, or `default` where they say nothing.
    pub by: &'static str,
}

impl Strict {
    /// As they stand. What is none of the values there are is held exactly: a strict setting
    /// misspelt must not read as off.
    pub fn read(settings: &Value) -> Self {
        let level = match settings.get(STRICT) {
            None | Some(Value::Null) => {
                return Self {
                    level: Strictness::Off,
                    by: "default",
                };
            }
            Some(Value::Bool(false)) => Strictness::Off,
            Some(Value::Bool(true)) => Strictness::Exact,
            Some(Value::String(said)) if said == "accounted" => Strictness::Accounted,
            Some(said) => {
                logs(format_args!(
                    "{STRICT} = {said} is none of true, false or \"accounted\": \
                     finite cost limits are held exactly"
                ));
                Strictness::Exact
            }
        };
        Self {
            level,
            by: "settings",
        }
    }

    /// Whether a limit the run cannot hold refuses it, rather than being warned of.
    pub fn on(self) -> bool {
        self.level != Strictness::Off
    }

    /// As `flows.check` answers it.
    pub fn to_json(self) -> Value {
        json!({
            "on": self.on(),
            "by": self.by,
            "accounted": self.level == Strictness::Accounted,
        })
    }
}

/// The name of a backup target, where the settings hold one that can be read.
fn target(said: &Value) -> Option<&str> {
    static NAMED: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"\A[A-Za-z0-9][A-Za-z0-9_-]{0,31}\z").expect("a pattern"));
    let name = said["name"].as_str().filter(|one| NAMED.is_match(one))?;
    said["url"].as_str().filter(|one| !one.trim().is_empty())?;
    let known = |one: &Value| matches!(one.as_str(), Some("session" | "interval" | "end"));
    let policies = said["policies"].as_array();
    let whole = policies.is_none_or(|all| all.iter().all(known));
    let every = said
        .get("every")
        .is_none_or(|one| one.as_u64().is_some_and(|one| one > 0));
    (whole && every).then_some(name)
}

/// The backup targets of the names given, each once, or the default ones where none are: refused
/// for one the settings do not have.
pub fn backup(settings: &Value, given: Option<&[String]>) -> Result<Vec<String>, Failure> {
    let missing = missing(settings, given.unwrap_or_default());
    if !missing.is_empty() {
        let missing = missing.join(", ");
        return Err(refused(format!("no backup target is named {missing}")));
    }
    let held = &settings["backup"];
    let known: Vec<&str> = targets(held).collect();
    let mut chosen: Vec<String> = Vec::new();
    let defaults = held["defaults"].as_array().into_iter().flatten();
    let defaults = defaults
        .filter_map(Value::as_str)
        .filter(|one| known.contains(one));
    let all: Vec<&str> = match given {
        Some(given) => given.iter().map(String::as_str).collect(),
        None => defaults.collect(),
    };
    for one in all {
        if !chosen.iter().any(|held| held == one) {
            chosen.push(one.to_owned());
        }
    }
    Ok(chosen)
}

fn targets(held: &Value) -> impl Iterator<Item = &str> {
    held["targets"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(target)
}

/// Which of the names given are of no backup target, each once.
pub fn missing<'a>(settings: &Value, given: &'a [String]) -> Vec<&'a str> {
    let known: Vec<&str> = targets(&settings["backup"]).collect();
    let mut missing: Vec<&str> = Vec::new();
    for one in given {
        if !known.contains(&one.as_str()) && !missing.contains(&one.as_str()) {
            missing.push(one);
        }
    }
    missing
}

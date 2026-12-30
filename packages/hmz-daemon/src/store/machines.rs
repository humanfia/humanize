//! What a machine is, written down: where a flow's environments may be put.
//!
//! One entry of `machines.<driver>.<name>`: the settings its driver's `Config` reads, which only
//! that driver checks, and beside them Humanize's own `workdir`, `fallback` and `auto`.

use std::path::Path;

use crate::wire::pyjson::{self, Style, quoted};
use serde_json::{Map, Value, json};

use super::settings::{
    effective_machines, migrate_runtimes_to_machines, restored, table, update_settings,
};
use crate::rpc::RpcError;

/// Humanize's own env drivers but `local`, which has no machines.
pub const DRIVERS: [&str; 5] = ["ssh", "docker", "swarm", "apple-container", "slurm"];

/// The keys of an entry that are Humanize's, and no driver's.
pub const OWN: [&str; 3] = ["workdir", "fallback", "auto"];

/// Whether a machine may be called that.
pub fn is_name(name: &str) -> bool {
    let first = name
        .bytes()
        .next()
        .is_some_and(|one| one.is_ascii_alphanumeric());
    first
        && name
            .bytes()
            .all(|one| one.is_ascii_alphanumeric() || b"._-".contains(&one))
}

/// Whether an env driver's id may be that.
pub fn is_driver(id: &str) -> bool {
    let first = id
        .bytes()
        .next()
        .is_some_and(|one| one.is_ascii_lowercase());
    let others = |one: u8| one.is_ascii_lowercase() || one.is_ascii_digit() || one == b'-';
    first && id.bytes().all(others)
}

#[derive(Debug, Clone, PartialEq)]
pub struct Machine {
    pub driver: String,
    pub name: String,
    /// Its settings as its driver's `Config` reads them, but its name.
    pub config: Map<String, Value>,
    /// Where an `-e` naming it with no directory works, or "".
    pub workdir: String,
    /// The machines an environment moves to in turn where this one cannot hold it.
    pub fallback: Vec<String>,
    /// Whether it may be chosen without being named.
    pub auto: bool,
}

impl Machine {
    /// One machine as an entry of the settings holds it, checked as far as Humanize can: whether
    /// its driver takes its settings is not.
    pub fn new(driver: &str, name: &str, mut fields: Map<String, Value>) -> Result<Self, String> {
        let words = |one: &Value| one.as_str().map_or_else(|| one.to_string(), str::to_owned);
        let fallback = match fields.shift_remove("fallback") {
            None => Vec::new(),
            Some(Value::Array(all)) => all.iter().map(words).collect(),
            Some(other) => return Err(format!("{name}: fallback cannot be {}", spelled(&other))),
        };
        let workdir = match fields.shift_remove("workdir") {
            None => String::new(),
            Some(Value::String(said)) => said,
            Some(other) => return Err(format!("{name}: workdir cannot be {}", spelled(&other))),
        };
        let auto = fields.shift_remove("auto") == Some(Value::Bool(true));
        if DRIVERS.contains(&driver) {
            // Where a harness runs is a flow's to say now.
            for one in ["harness", "affinity"] {
                fields.shift_remove(one);
            }
        }
        let made = Self {
            driver: driver.to_owned(),
            name: name.to_owned(),
            config: fields,
            workdir,
            fallback,
            auto,
        };
        made.checked()?;
        Ok(made)
    }

    fn checked(&self) -> Result<(), String> {
        let name = &self.name;
        if !is_driver(&self.driver) {
            return Err(format!("{} is not an env driver id", quoted(&self.driver)));
        }
        if self.driver == "local" {
            return Err(format!("{name}: local has no runtimes"));
        }
        if !is_name(name) {
            return Err(format!(
                "invalid runtime name {}: must start with a letter or digit and contain only \
                 letters, digits, dots, dashes, and underscores",
                quoted(name)
            ));
        }
        let said = quoted(&self.workdir);
        if self.workdir.contains(['\n', '\r', '\0', '"']) {
            return Err(format!(
                "the workdir {said} cannot contain newlines or quotes"
            ));
        }
        let whole = self.workdir.starts_with('/') || self.workdir.starts_with("~/");
        if !self.workdir.is_empty() && self.workdir != "~" && !whole {
            return Err(format!("the workdir {said} must be absolute or under ~/"));
        }
        for (at, one) in self.fallback.iter().enumerate() {
            let named = one.split_once(':');
            let Some((driver, called)) = named.filter(|(id, name)| is_driver(id) && is_name(name))
            else {
                return Err(format!(
                    "{name}: fallback {} must be <driver>:<name>, the driver an env driver's id, \
                     as {} are",
                    quoted(one),
                    DRIVERS.join(", ")
                ));
            };
            if driver == "local" {
                return Err(format!(
                    "{name}: fallback {} names local, which has no runtimes: the machine hmz \
                     runs on is never fallen back to",
                    quoted(one)
                ));
            }
            if (driver, called) == (&self.driver, name) {
                return Err(format!("{name}: a runtime cannot fall back to itself"));
            }
            if self.fallback[..at].contains(one) {
                return Err(format!("{name}: fallback {one} is named twice"));
            }
        }
        let mut keys = self.config.keys();
        if let Some(key) = keys.find(|one| is_own(one)) {
            return Err(format!("{name}: {key} is no field of its config"));
        }
        Ok(())
    }

    /// Its settings as its driver's `Config` reads them, its name with them.
    pub fn settings(&self) -> Value {
        let mut said = self.config.clone();
        said.insert("name".into(), json!(self.name));
        Value::Object(said)
    }

    /// It as an answer says it.
    pub fn held(&self) -> Value {
        json!({
            "driver": self.driver, "name": self.name, "config": self.config,
            "workdir": self.workdir, "fallback": self.fallback, "auto": self.auto,
        })
    }

    /// It as the settings keep it.
    fn entry(&self) -> Value {
        let mut said = self.config.clone();
        if !self.workdir.is_empty() {
            said.insert("workdir".into(), json!(self.workdir));
        }
        said.insert("fallback".into(), json!(self.fallback));
        if self.auto {
            said.insert("auto".into(), json!(true));
        }
        Value::Object(said)
    }
}

/// Whether a key is no field of a driver's settings: where one is saved, or Humanize's own.
pub fn is_own(key: &str) -> bool {
    key == "driver" || key == "name" || OWN.contains(&key)
}

/// A value as a refusal of it says it: Python's `repr` of it.
pub fn spelled(value: &Value) -> String {
    match value {
        Value::Null => "None".to_owned(),
        Value::String(said) => quoted(said),
        Value::Bool(true) => "True".to_owned(),
        Value::Bool(false) => "False".to_owned(),
        Value::Number(_) => pyjson::dumps(value, Style::DEFAULT),
        Value::Array(all) => {
            let all: Vec<String> = all.iter().map(spelled).collect();
            format!("[{}]", all.join(", "))
        }
        Value::Object(all) => {
            let one = |(key, one): (&String, &Value)| format!("{}: {}", quoted(key), spelled(one));
            let all: Vec<String> = all.iter().map(one).collect();
            format!("{{{}}}", all.join(", "))
        }
    }
}

/// Every machine a reading of the settings saves, by driver and then by name. What reads as none
/// is left out.
pub fn all(held: &Value) -> Vec<Machine> {
    let mut found = Vec::new();
    for (driver, by_name) in effective_machines(held) {
        for (name, entry) in by_name {
            found.extend(read(&driver, &name, &entry));
        }
    }
    found
}

/// The machine of a driver under a name, or None.
pub fn find(held: &Value, driver: &str, name: &str) -> Option<Machine> {
    read(
        driver,
        name,
        effective_machines(held).get(driver)?.get(name)?,
    )
}

fn read(driver: &str, name: &str, entry: &Value) -> Option<Machine> {
    let mut fields = entry.as_object()?.clone();
    fields.shift_remove("driver");
    fields.shift_remove("name");
    Machine::new(driver, name, fields).ok()
}

/// Saves a machine, in place of one of its name where that is asked for.
pub async fn write(settings: &Path, one: Machine, replace: bool) -> Result<(), RpcError> {
    update_settings(settings, move |held| {
        migrate_runtimes_to_machines(held);
        if !replace && find(held, &one.driver, &one.name).is_some() {
            let name = quoted(&one.name);
            let why = format!("{} runtime {name} already exists", one.driver);
            return Err(RpcError::conflict(why));
        }
        let machines = migrate_runtimes_to_machines(held);
        let kept = table(machines, &one.driver);
        let was = kept.get(&one.name).cloned().unwrap_or_default();
        kept.insert(one.name.clone(), restored(one.entry(), &was));
        Ok(())
    })
    .await
}

/// Takes a machine out.
pub async fn remove(settings: &Path, one: Machine) -> Result<(), RpcError> {
    update_settings(settings, move |held| {
        let kept = migrate_runtimes_to_machines(held).get_mut(&one.driver);
        if let Some(kept) = kept.and_then(Value::as_object_mut) {
            kept.shift_remove(&one.name);
        }
        Ok(())
    })
    .await
}

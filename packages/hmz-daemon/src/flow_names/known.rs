//! What an `-a` or an `-e` may name on this machine: its CLIs, env drivers, machines and nous.

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::sync::LazyLock;

use hmz_wire::pyjson::quoted;
use regex::Regex;
use serde_json::{Map, Value};

use super::naming::is_verse;
use crate::accounts::known::Known as Harnesses;
use crate::nous::book::Book;
use crate::nous::routes::entry;
use crate::places::Places;
use crate::plugins::{Kind, discover_plugins, lacks, load_manifest};
use crate::store::settings::{effective_machines, read_settings_json};

/// The harness of a CLI somebody added, which is driven over this protocol.
pub const ACP: &str = "acp";
/// The one env driver no machine is saved for: the machine Humanize runs on.
pub const HERE: &str = "local";

/// A CLI, by the name it is known by.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Cli {
    pub name: String,
    pub harness: String,
}

/// What an env driver takes after its name.
#[derive(Debug, Clone, Default)]
pub struct Driver {
    /// Whether naming no machine is one here.
    pub here: bool,
    /// What the whole of an address in brackets matches, or None where it takes none.
    pub address: Option<Regex>,
}

/// What the names of a spec are read against.
pub trait Known: Send + Sync {
    /// The CLI of a name or an alias, or why the one of that name cannot be used.
    fn cli(&self, name: &str) -> Result<Option<Cli>, String>;
    /// The agent a virtual nous starts at, or why it starts at none.
    fn nous(&self, name: &str) -> Result<String, String>;
    /// The env drivers there are, by id.
    fn drivers(&self) -> BTreeMap<String, Driver>;
    /// How to install the driver of a name that is only a workspace's source, where one is, or why
    /// one of Humanize's own is not here.
    fn uninstalled(&self, kind: Kind, name: &str) -> Option<String>;
    /// The entry of a machine saved for a driver, whatever it holds.
    fn saved(&self, driver: &str, name: &str) -> Option<Value>;
}

/// What is known in a workspace, as this machine's settings and packages have it now.
pub struct Here {
    places: Places,
    workspace: PathBuf,
    settings: Value,
}

impl Here {
    pub fn new(places: &Places, workspace: &Path) -> Self {
        Self {
            places: places.clone(),
            workspace: workspace.to_owned(),
            // Settings that cannot be read set nothing.
            settings: read_settings_json(&places.settings_toml()).unwrap_or_default(),
        }
    }

    /// Whether a virtual nous is written under a name, wherever it starts.
    pub fn is_nous(&self, name: &str) -> bool {
        let all = self.settings.get("nous");
        all.is_some_and(|all| all.get(name).is_some())
    }

    fn added(&self, name: &str) -> Option<Result<(), String>> {
        let entry = self.settings.get("clis")?.get(name)?;
        let at = self.places.settings_toml();
        Some(match fault(entry) {
            None => Ok(()),
            Some(why) => Err(format!("clis.{name} in {}: {why}", at.display())),
        })
    }
}

impl Known for Here {
    fn cli(&self, name: &str) -> Result<Option<Cli>, String> {
        let found = crate::plugins::find_plugin(&self.places, Kind::Harness, name);
        if let Some(found) = found {
            let id = found.manifest.id;
            return Ok(Some(Cli {
                name: id.clone(),
                harness: id,
            }));
        }
        if self.added(name).transpose()?.is_some() {
            return Ok(Some(Cli {
                name: name.to_owned(),
                harness: ACP.to_owned(),
            }));
        }
        lacks(Kind::Harness, name).map_or(Ok(None), Err)
    }

    fn nous(&self, name: &str) -> Result<String, String> {
        // One of Humanize's own that is not here is a harness's name all the same.
        if let Some(why) = lacks(Kind::Harness, name) {
            return Err(why);
        }
        let known = Harnesses::read(&self.places);
        entry(&Book::read(&self.settings, &known), &known, name)
    }

    fn drivers(&self) -> BTreeMap<String, Driver> {
        let found = discover_plugins(&self.places, Kind::Env).into_values();
        let read = found.map(|one| {
            let said = &one.manifest.driver;
            let address = said["address"].as_str();
            let driver = Driver {
                here: said["here-default"] == Value::Bool(true),
                address: address.map(taken),
            };
            (one.manifest.id, driver)
        });
        read.collect()
    }

    fn uninstalled(&self, kind: Kind, name: &str) -> Option<String> {
        if let Some(why) = lacks(kind, name) {
            return Some(why);
        }
        let (directory, short) = match kind {
            Kind::Env => ("envdrivers", "env"),
            Kind::Harness => ("harnessdrivers", "harness"),
            Kind::Flow => return None,
        };
        let sources = std::fs::read_dir(self.workspace.join(".hmz").join(directory)).ok()?;
        let mut sources: Vec<PathBuf> = sources.flatten().map(|one| one.path()).collect();
        sources.sort();
        sources.into_iter().find_map(|at| {
            let said = load_manifest(&at, kind).ok()?;
            said.answers_to(name).then(|| {
                format!(
                    "{} runs only from an installed copy. Install or refresh it with hmz driver \
                     {short} install {}",
                    said.id,
                    shell(&at.to_string_lossy())
                )
            })
        })
    }

    fn saved(&self, driver: &str, name: &str) -> Option<Value> {
        effective_machines(&self.settings)
            .remove(driver)?
            .remove(name)
    }
}

/// A pattern the whole of a text is to match, or None for one that is no pattern here.
pub fn whole(pattern: &str) -> Option<Regex> {
    Regex::new(&format!("^(?:{pattern})$")).ok()
}

/// What an env driver's `address` takes in brackets. The pattern is Python's, and one that is none
/// here takes anything: the driver holds an address to it.
pub fn taken(address: &str) -> Regex {
    whole(address).unwrap_or_else(|| Regex::new("").expect("a pattern"))
}

/// A word as a shell takes it.
pub fn shell(word: &str) -> String {
    let plain = |one: char| one.is_ascii_alphanumeric() || "@%+=:,./-_".contains(one);
    if !word.is_empty() && word.chars().all(plain) {
        return word.to_owned();
    }
    format!("'{}'", word.replace('\'', "'\"'\"'"))
}

/// The words of a command line as a shell parts them, or None for a quote or an escape left
/// open.
pub fn words(line: &str) -> Option<Vec<String>> {
    let mut words = Vec::new();
    let mut word: Option<String> = None;
    let mut rest = line.chars();
    while let Some(one) = rest.next() {
        match one {
            ' ' | '\t' | '\r' | '\n' => words.extend(word.take()),
            '\\' => word.get_or_insert_default().push(rest.next()?),
            '\'' | '"' => {
                let word = word.get_or_insert_default();
                loop {
                    match rest.next()? {
                        end if end == one => break,
                        '\\' if one == '"' => {
                            let next = rest.next()?;
                            if !['"', '\\'].contains(&next) {
                                word.push('\\');
                            }
                            word.push(next);
                        }
                        held => word.push(held),
                    }
                }
            }
            _ => word.get_or_insert_default().push(one),
        }
    }
    words.extend(word);
    Some(words)
}

/// What is wrong with the entry of a CLI somebody added, or None for nothing.
fn fault(entry: &Value) -> Option<String> {
    let table;
    let said = match entry {
        Value::Array(_) => {
            table = Map::from_iter([("command".to_owned(), entry.clone())]);
            &table
        }
        Value::Object(said) => said,
        _ => {
            return Some(
                "expected a command as a list, such as [my-agent, --acp], or a mapping".into(),
            );
        }
    };
    let known = ["command", "hosts", "state"];
    if let Some(unknown) = said.keys().find(|one| !known.contains(&one.as_str())) {
        let unknown = quoted(unknown);
        return Some(format!(
            "unknown key {unknown}; expected command, hosts and state"
        ));
    }
    match said.get("command") {
        Some(Value::String(line)) => {
            let such = words(line).map(|words| {
                let words: Vec<String> = words.iter().map(|one| quoted(one)).collect();
                format!(", such as [{}]", words.join(", "))
            });
            return Some(format!(
                "command must be a list{}",
                such.unwrap_or_default()
            ));
        }
        Some(Value::Array(command)) if !command.is_empty() => {}
        _ => return Some("command must be a non-empty list".into()),
    }
    let wrong = ["hosts", "state"]
        .into_iter()
        .find(|key| said.get(*key).is_some_and(|one| !one.is_array()));
    wrong.map(|key| format!("{key} must be a list"))
}

/// Whether a machine may be called that.
pub fn is_machine(name: &str) -> bool {
    is_verse(name)
}

/// Whether an env driver may be called that.
pub fn is_driver(id: &str) -> bool {
    static ID: LazyLock<Regex> =
        LazyLock::new(|| Regex::new("^[a-z][a-z0-9-]*$").expect("a pattern"));
    ID.is_match(id)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::flow_names::given::parse_envs;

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
        for (id, takes) in [("odd", "address = '(?!-)[a-z]+'"), ("none", "")] {
            let package = places.data.join("envdrivers").join(id);
            std::fs::create_dir_all(&package).unwrap();
            let said = format!(
                "format = '1'\ntype = 'env-driver'\nid = '{id}'\nname = 'A'\ndescription = 'A'\n\
                 [exec]\ncommand = ['none']\n[driver]\nenv-mixins = ['cpu']\npool = 'compute'\n\
                 here-default = false\n{takes}\n"
            );
            std::fs::write(package.join("hmz.toml"), said).unwrap();
        }
        let known = Here::new(&places, root.path());
        let read = |said: &str| parse_envs(&known, &[format!("a={said}")]);

        let taken = read("odd@[north]/w").unwrap();
        assert_eq!(
            (taken[0].provider.as_str(), taken[0].workdir.as_str()),
            ("[north]", "/w")
        );
        let why = read("none@[north]/w").unwrap_err();
        assert!(why.contains("none takes no machine nobody saved"), "{why}");
    }
}

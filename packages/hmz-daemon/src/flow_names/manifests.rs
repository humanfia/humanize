//! What an `hmz.toml` says: a flow, or a ref to something that is somewhere else.

use std::collections::BTreeMap;
use std::sync::LazyLock;

use hmz_wire::pyjson::quoted;
use regex::Regex;
use serde_json::{Map, Value, json};

use super::naming::{is_identifier, is_key, stripped};
use super::refs::sourced;

pub const MANIFEST: &str = "hmz.toml";
const TYPES: [&str; 5] = ["flow", "flowverse", "env-driver", "harness-driver", "ref"];

/// A flow, as its `hmz.toml` says it.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Package {
    pub id: String,
    pub description: String,
    pub format: String,
    /// `[exec].command` of format 1.
    pub exec: Option<Vec<String>>,
    /// Each entry point's own line, by key. Format 1 may declare none, and has one called "".
    pub entries: BTreeMap<String, String>,
}

/// What an `hmz.toml` says it is.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Manifest {
    Flow(Package),
    /// Something of a type that is somewhere else.
    Ref {
        of: String,
        url: String,
    },
    /// Anything that is no flow, by its type.
    Other(String),
}

/// Reads what an `hmz.toml` says, each thing wrong with it said where it is.
pub fn read(text: &str) -> Result<Manifest, String> {
    let said: toml::Value = text
        .parse()
        .map_err(|why: toml::de::Error| format!("{MANIFEST} is not TOML: {}", why.message()))?;
    let said = crate::store::settings::toml_to_json(said);
    let one_of = TYPES.join(", ");
    let kind = match &said["type"] {
        Value::Null => return Err(format!("{MANIFEST} says no type; it is one of {one_of}")),
        Value::String(kind) if TYPES.contains(&kind.as_str()) => kind.as_str(),
        other => {
            let other = other.as_str().map_or_else(|| other.to_string(), quoted);
            return Err(format!(
                "{MANIFEST} says type = {other}; it is one of {one_of}"
            ));
        }
    };
    let mut wrong = Wrong(Vec::new());
    let read = match kind {
        "flow" => Manifest::Flow(flow(&said, &mut wrong)),
        "ref" => pointer(&said, &mut wrong),
        other => Manifest::Other(other.to_owned()),
    };
    if wrong.0.is_empty() {
        return Ok(read);
    }
    Err(format!("{MANIFEST} ({kind}): {}", wrong.0.join("; ")))
}

/// What was found wrong, each where it is.
struct Wrong(Vec<String>);

impl Wrong {
    fn at(&mut self, place: &str, why: &str) {
        self.0.push(format!("{place}: {why}"));
    }

    /// Some text, "" where it is missing or none.
    fn text(&mut self, said: &Value, within: &str, name: &str, required: bool) -> String {
        match said.get(name) {
            Some(Value::String(said)) => return said.clone(),
            Some(_) => self.at(&format!("{within}{name}"), "Input should be a valid string"),
            None if required => self.at(&format!("{within}{name}"), "Field required"),
            None => {}
        }
        String::new()
    }

    /// Whether the format is one of those taken; the format is then all that is said to be wrong.
    fn format(&mut self, said: &Value, taken: &[&str]) -> String {
        match said.get("format") {
            Some(Value::String(one)) if taken.contains(&one.as_str()) => return one.clone(),
            Some(Value::String(_)) => {
                let taken: Vec<String> = taken.iter().map(|one| quoted(one)).collect();
                self.at("format", &format!("Input should be {}", taken.join(" or ")));
            }
            None => self.at("format", "Field required"),
            Some(other) => self.0.push(format!(
                "format is the string \"0\" -- format = \"0\" -- not {other}"
            )),
        }
        String::new()
    }
}

fn flow(said: &Value, wrong: &mut Wrong) -> Package {
    static ID: LazyLock<Regex> =
        LazyLock::new(|| Regex::new("^[a-z][a-z0-9_-]*$").expect("a pattern"));
    let format = wrong.format(said, &["0", "1"]);
    if said.get("format").is_some_and(|one| !one.is_string()) {
        return Package::default();
    }
    let is_python = format != "1";
    let name = wrong.text(said, "", "name", is_python);
    if said["name"].is_string() && name.is_empty() {
        wrong.at("name", "String should have at least 1 character");
    }
    let description = wrong.text(said, "", "description", false);
    let url = wrong.text(said, "", "url", false);
    if said["url"].is_string()
        && let Err(why) = sourced(&url, false)
    {
        wrong.at("url", &why);
    }
    let id = wrong.text(said, "", "id", true);
    if said["id"].is_string() && !ID.is_match(&id) {
        wrong.at(
            "id",
            &format!("{} is not a flow id: [a-z][a-z0-9_-]*", quoted(&id)),
        );
    }
    let mut entries = entries(said, is_python, wrong);
    if entries.is_empty() {
        entries.insert(String::new(), String::new());
    }
    Package {
        id,
        description,
        exec: if is_python {
            None
        } else {
            command(said, wrong)
        },
        format,
        entries,
    }
}

fn entries(said: &Value, is_python: bool, wrong: &mut Wrong) -> BTreeMap<String, String> {
    let empty = Map::new();
    let all = match said.get("entries") {
        Some(Value::Object(all)) => all,
        Some(_) => {
            wrong.at("entries", "Input should be a valid dictionary");
            &empty
        }
        None if is_python => {
            wrong.at("entries", "Field required");
            &empty
        }
        None => &empty,
    };
    let before = wrong.0.len();
    let mut read = BTreeMap::new();
    for (key, entry) in all {
        let within = format!("entries.{key}.");
        if !entry.is_object() {
            let why = "Input should be a valid dictionary or instance of Entry";
            wrong.at(within.trim_end_matches('.'), why);
            continue;
        }
        let function = wrong.text(entry, &within, "function", is_python);
        if entry["function"].is_string() && !is_pointed(&function) {
            let why = "is not <module>:<function>, as loop:ralph is";
            wrong.at(
                &format!("{within}function"),
                &format!("{} {why}", quoted(&function)),
            );
        }
        wrong.text(entry, &within, "name", false);
        read.insert(
            key.clone(),
            wrong.text(entry, &within, "description", false),
        );
    }
    if wrong.0.len() == before {
        if all.is_empty() && is_python && said["entries"].is_object() {
            let why = "a flow declares at least one entry point, as [entries.main]";
            wrong.at("entries", why);
        } else if let Some(key) = all.keys().find(|key| !is_key(key)) {
            let why = "is not an entry key: [A-Za-z0-9_][A-Za-z0-9_.-]*";
            wrong.at("entries", &format!("{} {why}", quoted(key)));
        }
    }
    read
}

/// Whether it is `<module>:<attr>`, every part of it a name Python takes.
fn is_pointed(said: &str) -> bool {
    const KEYWORDS: [&str; 35] = [
        "False", "None", "True", "and", "as", "assert", "async", "await", "break", "class",
        "continue", "def", "del", "elif", "else", "except", "finally", "for", "from", "global",
        "if", "import", "in", "is", "lambda", "nonlocal", "not", "or", "pass", "raise", "return",
        "try", "while", "with", "yield",
    ];
    let is_name = |one: &str| is_identifier(one) && !KEYWORDS.contains(&one);
    let parts = stripped(said).split_once(':');
    parts.is_some_and(|(module, attr)| module.split('.').all(is_name) && is_name(attr))
}

fn command(said: &Value, wrong: &mut Wrong) -> Option<Vec<String>> {
    for key in said["exec"].as_object().into_iter().flat_map(Map::keys) {
        if !["command", "setup"].contains(&key.as_str()) {
            wrong.at(&format!("exec.{key}"), "Extra inputs are not permitted");
        }
    }
    if said["exec"].get("setup").is_some() {
        words(said, "setup", wrong);
    }
    words(said, "command", wrong)
}

fn words(said: &Value, name: &str, wrong: &mut Wrong) -> Option<Vec<String>> {
    let place = format!("exec.{name}");
    let words = said["exec"].get(name).map(|said| {
        let all = said.as_array()?;
        let words = all
            .iter()
            .map(|one| one.as_str().filter(|one| !one.is_empty()));
        words
            .map(|one| one.map(str::to_owned))
            .collect::<Option<Vec<_>>>()
    });
    match words {
        Some(Some(words)) if !words.is_empty() => return Some(words),
        Some(_) => wrong.at(&place, "Input should be a list of words"),
        None => wrong.at(&place, "Field required"),
    }
    None
}

fn pointer(said: &Value, wrong: &mut Wrong) -> Manifest {
    wrong.format(said, &["0", "1"]);
    let empty = json!({});
    let target = said.get("ref").unwrap_or_else(|| {
        wrong.at("ref", "Field required");
        &empty
    });
    let (mut of, mut url) = (String::new(), String::new());
    if said.get("ref").is_some() {
        of = wrong.text(target, "ref.", "of", true);
        if target["of"].is_string() && (!TYPES.contains(&of.as_str()) || of == "ref") {
            let why = "Input should be 'flow', 'flowverse', 'env-driver' or 'harness-driver'";
            wrong.at("ref.of", why);
        }
        url = stripped(&wrong.text(target, "ref.", "url", true)).to_owned();
        if let Some(Value::String(said)) = target.get("url")
            && let Err(why) = sourced(said, true)
        {
            wrong.at("ref.url", &why);
        }
    }
    Manifest::Ref { of, url }
}

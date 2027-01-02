//! What an `hmz.toml` says: a flow, a flowverse, a driver, or a ref to one that is elsewhere.
//!
//! Formats `0`, of Python, and `1`, of any program, are read here alike; the schemas of
//! `protocol/` say what each holds.

mod checked;
mod driver;
mod pattern;
pub mod requirement;

use std::fs;
use std::io::ErrorKind;
use std::path::Path;
use std::sync::LazyLock;

use regex::Regex;
use serde_json::{Value as Json, json};
use toml::{Table, Value};

use self::checked::{Checked, Faults, shown};
pub use self::driver::AGENT_MIXINS;
use super::names::quoted;
use super::source::{Source, inside};
use crate::plugins::{ExecSpec, Kind, PluginManifest};
use crate::store::settings::toml_to_json;

/// The file that says what a directory is.
pub const FILE: &str = "hmz.toml";

/// What it may say it is.
pub const TYPES: [&str; 5] = ["flow", "flowverse", "env-driver", "harness-driver", "ref"];

/// What a ref may stand for.
const OF: [&str; 3] = ["flow", "env-driver", "harness-driver"];

/// The `order` of a harness driver that gives none.
pub const ORDERLESS: i64 = 1000;

/// What an `hmz.toml` says.
#[derive(Debug, Clone)]
pub enum Manifest {
    /// A flow or a driver.
    Package(Box<PluginManifest>),
    Flowverse(Flowverse),
    Ref(Ref),
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Flowverse {
    pub name: String,
    pub description: String,
    pub url: Option<String>,
    /// The directory of its root its flows are in, `.` for the root itself.
    pub flows: String,
}

/// What stands for a flow or a driver that is somewhere else: an entry of a catalogue, or a driver
/// behind a ref.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Ref {
    /// The type of what it stands for.
    pub of: String,
    /// Of a driver: where that is, as written; "" for a flow.
    pub url: String,
    pub source: Source,
    /// Of a flow: its id; "" for a driver.
    pub id: String,
    /// One line about it.
    pub description: String,
}

impl Manifest {
    pub fn kind(&self) -> &str {
        match self {
            Self::Package(one) => &one.kind,
            Self::Flowverse(_) => "flowverse",
            Self::Ref(_) => "ref",
        }
    }

    /// What a ref `of` a type reached at `whence`, refused where it is of another, or a ref
    /// itself: a ref is followed once, and never on to another.
    pub fn followed(self, of: &str, whence: &str) -> Result<Self, String> {
        if let Self::Ref(one) = &self {
            return Err(format!(
                "{whence} is a ref to a {} itself; a ref is followed once, never on to another",
                one.of
            ));
        }
        if self.kind() != of {
            let kind = self.kind();
            return Err(format!("{whence} is a {kind}, not the {of} its ref says"));
        }
        Ok(self)
    }
}

/// Reads the `hmz.toml` at a directory's root.
pub fn read(root: &Path) -> Result<Manifest, String> {
    let held = root.join(FILE);
    let text = match fs::read(&held) {
        Ok(bytes) => {
            String::from_utf8(bytes).map_err(|_| format!("{} is not UTF-8", held.display()))?
        }
        Err(why) if matches!(why.kind(), ErrorKind::NotFound) => {
            return Err(format!("{} has no {FILE}", root.display()));
        }
        Err(why) => {
            let why = reason(&why);
            return Err(format!("{} could not be read: {why}", held.display()));
        }
    };
    loads(&text)
}

/// What the system says of a call that failed, without its number.
pub fn reason(why: &std::io::Error) -> String {
    let said = why.to_string();
    let end = said.find(" (os error").unwrap_or(said.len());
    said[..end].to_owned()
}

/// Reads the text of an `hmz.toml`.
pub fn loads(text: &str) -> Result<Manifest, String> {
    // Read as the standard says: a line ends in \r\n as it does in \n.
    let table: Table = text.parse().map_err(|why| not_toml(text, &why))?;
    let types = TYPES.join(", ");
    let kind = match table.get("type") {
        None => return Err(format!("{FILE} says no type; it is one of {types}")),
        Some(Value::String(kind)) if TYPES.contains(&kind.as_str()) => kind.clone(),
        Some(said) => {
            let said = shown(said);
            return Err(format!("{FILE} says type = {said}; it is one of {types}"));
        }
    };
    let boxed = |one| Manifest::Package(Box::new(one));
    let held = match kind.as_str() {
        "flow" => package(&table, Kind::Flow).map(boxed),
        "env-driver" => package(&table, Kind::Env).map(boxed),
        "harness-driver" => package(&table, Kind::Harness).map(boxed),
        "flowverse" => flowverse(&table).map(Manifest::Flowverse),
        _ => reference(&table).map(Manifest::Ref),
    };
    held.map_err(|why| format!("{FILE} ({kind}): {why}"))
}

fn not_toml(text: &str, why: &toml::de::Error) -> String {
    let what = why.message().trim().replace('\n', ", ");
    let Some(at) = why.span().map(|span| span.start.min(text.len())) else {
        return format!("{FILE} is not TOML: {what}");
    };
    let before = &text.as_bytes()[..at];
    let line = before.iter().filter(|one| **one == b'\n').count() + 1;
    let start = before
        .iter()
        .rposition(|one| *one == b'\n')
        .map_or(0, |one| one + 1);
    let column = String::from_utf8_lossy(&before[start..]).chars().count() + 1;
    format!("{FILE} is not TOML: {what} (at line {line}, column {column})")
}

/// The format of any of them. A number is refused at once, saying how it is written instead.
fn format(top: &mut Checked) -> Result<String, String> {
    if let Some(said) = top.table.get("format").filter(|said| !said.is_str()) {
        let meant = if said.as_integer() == Some(1) { 1 } else { 0 };
        let said = shown(said);
        return Err(format!(
            "format is the string \"{meant}\" -- format = \"{meant}\" -- not {said}"
        ));
    }
    if !top.table.contains_key("format") {
        top.wrong("format", "Field required");
    }
    Ok(top.one_of("format", &["0", "1"]).unwrap_or_default())
}

/// Where a flow, a flowverse or a driver says it is published.
fn published(top: &mut Checked) -> Option<String> {
    let said = top.text("url")?;
    if let Err(why) = Source::published(&said) {
        top.wrong("url", why);
        return None;
    }
    Some(said.trim().to_owned())
}

fn flowverse(table: &Table) -> Result<Flowverse, String> {
    let mut faults = Faults::default();
    let mut top = Checked {
        table,
        at: "",
        faults: &mut faults,
    };
    format(&mut top)?;
    let name = top.required("name");
    let description = top.text("description").unwrap_or_default();
    let url = published(&mut top);
    let mut flows = String::new();
    let said = table.get("flows").and_then(Value::as_str);
    match said.map(|said| inside(said.trim(), said)) {
        None => {
            top.required("flows");
        }
        Some(Ok(within)) => flows = within,
        Some(Err(why)) => top.wrong("flows", why),
    }
    faults.or(Flowverse {
        name,
        description,
        url,
        flows,
    })
}

fn reference(table: &Table) -> Result<Ref, String> {
    let mut faults = Faults::default();
    let mut top = Checked {
        table,
        at: "",
        faults: &mut faults,
    };
    format(&mut top)?;
    let (mut of, mut url) = (String::new(), String::new());
    let (mut id, mut description) = (String::new(), String::new());
    let mut source = Source::Path(String::new());
    if let Some(target) = within(&mut top, "ref", "Target") {
        let mut target = Checked {
            table: target,
            at: "ref.",
            faults: top.faults,
        };
        if !target.table.contains_key("of") {
            target.wrong("of", "Field required");
        }
        of = target.one_of("of", &OF).unwrap_or_default();
        description = target.text("description").unwrap_or_default();
        if of == "flow" {
            id = target.required("id").trim().to_owned();
            let is_id = matches!(
                crate::flow_refs::parse(&id),
                Ok(crate::flow_refs::FlowRef::Id { .. })
            );
            if !id.is_empty() && !is_id {
                target.wrong(
                    "id",
                    "is no id of a flow, as the rule flow-ref of hmz-run(1) has one",
                );
            }
        } else {
            let before = target.faults.count();
            url = target.required("url");
            if target.faults.count() == before {
                match Source::reached(&url) {
                    Ok(read) => source = read,
                    Err(why) => target.wrong("url", why),
                }
            }
            url = url.trim().to_owned();
        }
    }
    faults.or(Ref {
        of,
        url,
        source,
        id,
        description,
    })
}

/// A table that has to be there, of the top one.
fn within<'a>(top: &mut Checked<'a>, key: &str, what: &str) -> Option<&'a Table> {
    match top.table.get(key) {
        Some(Value::Table(table)) => return Some(table),
        Some(_) => top.wrong(
            key,
            format!("Input should be a valid dictionary or instance of {what}"),
        ),
        None => top.wrong(key, "Field required"),
    }
    None
}

/// Reads a flow or a driver.
fn package(table: &Table, kind: Kind) -> Result<PluginManifest, String> {
    static DRIVER: LazyLock<Regex> = LazyLock::new(|| pattern_of(r"[a-z][a-z0-9-]*"));
    let mut faults = Faults::default();
    let mut top = Checked {
        table,
        at: "",
        faults: &mut faults,
    };
    let format = format(&mut top)?;
    let program = format == "1";
    let name = if kind == Kind::Flow && program && !table.contains_key("name") {
        None
    } else {
        Some(top.named("name"))
    };
    let description = top.text("description").unwrap_or_default();
    // A flow is named by where it is: it says no id of its own, nor where it is published.
    let url = match kind {
        Kind::Flow => None,
        _ => published(&mut top),
    };
    let (dependencies, requires_python) = match kind {
        Kind::Flow => (flows_need(&mut top), None),
        _ if program => Default::default(),
        _ => python(&mut top),
    };
    let before = top.faults.count();
    let id = match kind {
        Kind::Flow => String::new(),
        _ => top.required("id"),
    };
    if kind != Kind::Flow && top.faults.count() == before && !DRIVER.is_match(&id) {
        let what = match kind {
            Kind::Env => "an env driver",
            _ => "a harness",
        };
        let said = quoted(&id);
        top.wrong("id", format!("{said} is not {what} id: [a-z][a-z0-9-]*"));
    }
    let exec = program.then(|| exec(&mut top, kind)).flatten();
    let mut one = PluginManifest {
        format,
        kind: kind.as_str().to_owned(),
        name: name.unwrap_or_else(|| id.clone()),
        id,
        description,
        url,
        exec,
        driver: json!({}),
        entries: json!({}),
        dependencies,
        requires_python,
    };
    if kind == Kind::Flow {
        one.entries = entries(&mut top, program);
    } else {
        one.driver = driver::read(&mut top, kind, program, &one.id);
    }
    faults.or(one)
}

fn pattern_of(whole: &str) -> Regex {
    Regex::new(&format!(r"\A(?:{whole})\z")).expect("a pattern")
}

/// What a flow needs beside `hmz-flowrt`, as it is written: a flow that loads it lists the same.
fn flows_need(top: &mut Checked) -> Vec<String> {
    let dependencies = top.words("dependencies").unwrap_or_default();
    let mut checked = dependencies.iter().map(|one| requirement::check_flows(one));
    if let Some(why) = checked.find_map(Result::err) {
        top.wrong("dependencies", why);
    }
    dependencies
}

/// What a package of Python needs beside it, and the Pythons it runs on.
fn python(top: &mut Checked) -> (Vec<String>, Option<String>) {
    let mut dependencies = top.words("dependencies").unwrap_or_default();
    let wrong = dependencies
        .iter()
        .find_map(|one| requirement::check(one).err());
    if let Some(why) = wrong {
        top.wrong("dependencies", why);
    }
    for one in &mut dependencies {
        *one = one.trim().to_owned();
    }
    let mut requires = top.text("requires-python");
    if let Some(said) = &requires
        && requirement::specifiers(said).is_err()
    {
        let said = quoted(said);
        let why = format!("{said} is no PEP 440 version specifier, as >=3.12 is");
        top.wrong("requires-python", why);
        requires = None;
    }
    let requires = requires.map(|said| said.trim().to_owned());
    (dependencies, requires)
}

fn exec(top: &mut Checked, kind: Kind) -> Option<ExecSpec> {
    let table = within(top, "exec", "Exec")?;
    let mut exec = Checked {
        table,
        at: "exec.",
        faults: top.faults,
    };
    if !table.contains_key("command") {
        exec.wrong("command", "Field required");
    }
    let command = exec.command("command");
    let mut exec_command = None;
    if kind == Kind::Env {
        exec_command = exec.command("exec-command");
        exec.no_other(&["command", "exec-command", "setup"]);
    } else {
        exec.no_other(&["command", "setup"]);
    }
    let setup = exec.command("setup");
    Some(ExecSpec {
        command: command?,
        exec_command,
        setup,
    })
}

/// Whether a text is a module and what it holds: `loop:ralph`, and `loop:Ralph.run` where `deep`.
fn pointed(said: &str, deep: bool) -> bool {
    let word = |one: &str| {
        let mut all = one.bytes();
        all.next()
            .is_some_and(|first| first.is_ascii_alphabetic() || first == b'_')
            && all.all(|one| one.is_ascii_alphanumeric() || one == b'_')
            && !KEYWORDS.contains(&one)
    };
    let Some((module, attr)) = said.split_once(':') else {
        return false;
    };
    module.split('.').all(word)
        && if deep {
            attr.split('.').all(word)
        } else {
            word(attr)
        }
}

/// The words of Python that name nothing.
const KEYWORDS: [&str; 35] = [
    "False", "None", "True", "and", "as", "assert", "async", "await", "break", "class", "continue",
    "def", "del", "elif", "else", "except", "finally", "for", "from", "global", "if", "import",
    "in", "is", "lambda", "nonlocal", "not", "or", "pass", "raise", "return", "try", "while",
    "with", "yield",
];

/// The entry points of a flow, by key.
fn entries(top: &mut Checked, program: bool) -> Json {
    static KEY: LazyLock<Regex> = LazyLock::new(|| pattern_of(r"[A-Za-z0-9_][A-Za-z0-9_.-]*"));
    let table = match top.table.get("entries") {
        Some(Value::Table(table)) => table,
        None if program => return json!({}),
        None => {
            top.wrong("entries", "Field required");
            return json!({});
        }
        Some(_) => {
            top.wrong("entries", "Input should be a valid dictionary");
            return json!({});
        }
    };
    let before = top.faults.count();
    for (key, one) in table {
        let at = format!("entries.{key}");
        let Some(one) = one.as_table() else {
            let why = "Input should be a valid dictionary or instance of Entry";
            top.faults.add(&at, why);
            continue;
        };
        for name in ["function", "name", "description"] {
            let at = format!("{at}.{name}");
            match one.get(name) {
                None if name == "function" && !program => top.faults.add(&at, "Field required"),
                None => {}
                Some(Value::String(said)) if name == "function" && !pointed(said, false) => {
                    let said = quoted(said);
                    let why = format!("{said} is not <module>:<function>, as loop:ralph is");
                    top.faults.add(&at, why);
                }
                Some(Value::String(_)) => {}
                Some(_) => top.faults.add(&at, "Input should be a valid string"),
            }
        }
    }
    if top.faults.count() == before {
        if table.is_empty() && !program {
            let why = "a flow declares at least one entry point, as [entries.main]";
            top.wrong("entries", why);
        } else if let Some(key) = table.keys().find(|key| !KEY.is_match(key)) {
            let key = quoted(key);
            let why = format!("{key} is not an entry key: [A-Za-z0-9_][A-Za-z0-9_.-]*");
            top.wrong("entries", why);
        }
    }
    toml_to_json(Value::Table(table.clone()))
}

#[cfg(test)]
mod tests;

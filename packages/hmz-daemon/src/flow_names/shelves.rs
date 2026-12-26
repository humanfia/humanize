//! The places flows are kept in, and what each one's `hmz.toml` says.

use std::collections::{BTreeMap, HashSet};
use std::fs;
use std::io::ErrorKind;
use std::path::{Path, PathBuf};
use std::sync::LazyLock;

use hmz_wire::pyjson::quoted;
use regex::Regex;
use serde_json::{Map, Value, json};

use super::naming::{LOCAL, OFFICIAL, USER, is_key, is_mine, is_verse};
use crate::places::Places;

const MANIFEST: &str = "hmz.toml";
const TYPES: [&str; 5] = ["flow", "flowverse", "env-driver", "harness-driver", "ref"];
const ARCHIVES: [&str; 5] = [".tar.gz", ".tar.xz", ".zip", ".tar", ".tgz"];

/// One place flows come from: a flowverse, or the flows of somebody's own.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Verse {
    pub name: String,
    /// Where it is fetched from, or "" for one that is fetched from nowhere.
    pub url: String,
    /// The directory its flows are run from.
    pub holds: PathBuf,
    /// Whether what it lists is on this machine.
    pub is_fetched: bool,
}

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

/// A directory or an archive passed over, and why.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Skipped {
    pub at: PathBuf,
    pub why: String,
}

/// What a directory of flows holds, in the order it was searched.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Held {
    /// Each where it is, the first of an id where two share one.
    pub flows: Vec<(PathBuf, Package)>,
    /// The refs to a flowverse, each with its URL.
    pub refs: Vec<(PathBuf, String)>,
    pub skipped: Vec<Skipped>,
}

/// What is known of the places flows are kept in. Nothing of it runs or fetches anything.
pub trait Shelves: Send + Sync {
    /// Every place, in the order its flows are offered.
    fn verses(&self, workspace: &Path) -> Vec<Verse>;
    /// What a directory holds, searched all the way down. One of somebody's own may hold refs.
    fn held(&self, under: &Path, mine: bool) -> Held;
    /// The directory of a flow: itself, or where an archive of one is unpacked.
    fn opened(&self, at: &Path) -> Result<PathBuf, String>;
    /// What the `hmz.toml` of a directory says.
    fn read(&self, at: &Path) -> Result<Manifest, String>;
    /// Whether a flowverse lists a flow, installed or not.
    fn lists(&self, verse: &Verse, flow: &str) -> bool;
}

/// The places on this machine's disk, read as they stand. An archive is told of and not opened,
/// and what a flowverse lists beside what is installed out of it is not known.
pub struct OnDisk {
    places: Places,
}

impl OnDisk {
    pub fn new(places: &Places) -> Self {
        let places = places.clone();
        Self { places }
    }

    /// The flowverses named by a ref among somebody's own flows, the user's before a workspace's.
    fn pointed(&self, workspace: &Path) -> BTreeMap<String, Verse> {
        let mut found = BTreeMap::new();
        for mine in [self.mine(USER, workspace), self.mine(LOCAL, workspace)] {
            let mut refs = self.held(&mine, true).refs;
            refs.sort_by_key(|(at, _)| (at.components().count(), at.clone()));
            for (at, url) in refs {
                let name = at
                    .file_name()
                    .unwrap_or_default()
                    .to_string_lossy()
                    .into_owned();
                if is_verse(&name) && ![OFFICIAL, LOCAL, USER].contains(&name.as_str()) {
                    found.entry(name.clone()).or_insert_with(|| {
                        let is_fetched = self.is_fetched(&name, &url, &at);
                        self.verse(name, url, is_fetched)
                    });
                }
            }
        }
        found
    }

    fn mine(&self, verse: &str, workspace: &Path) -> PathBuf {
        if verse == LOCAL {
            workspace.join(".hmz").join("flows")
        } else {
            self.places.flows_dir()
        }
    }

    fn verse(&self, name: String, url: String, is_fetched: bool) -> Verse {
        Verse {
            holds: self.places.flowverses_dir().join(&name).join("installed"),
            name,
            url,
            is_fetched,
        }
    }

    fn is_fetched(&self, name: &str, url: &str, base: &Path) -> bool {
        let kept = self.places.flowverses_dir().join(name);
        let any = |under: &str, has: &dyn Fn(&Path) -> bool| {
            children(&kept.join(under)).iter().any(|at| has(at))
        };
        if url.starts_with("git+") {
            any("clones", &|at| at.join(".git").exists())
        } else if url.contains("://") {
            any("downloads", &|at| !children(at).is_empty())
        } else {
            base.join(expanded(url)).exists()
        }
    }
}

impl Shelves for OnDisk {
    fn verses(&self, workspace: &Path) -> Vec<Verse> {
        let official = "git+https://github.com/humanfia/flowverse";
        let is_fetched = self.is_fetched(OFFICIAL, official, Path::new(""));
        let mut all = vec![self.verse(OFFICIAL.into(), official.into(), is_fetched)];
        all.extend(self.pointed(workspace).into_values());
        // One nothing names any more still has its installed flows on offer.
        for at in children(&self.places.flowverses_dir()) {
            let name = at
                .file_name()
                .unwrap_or_default()
                .to_string_lossy()
                .into_owned();
            let is_taken = all.iter().any(|one| one.name == name) || is_mine(&name);
            if at.is_dir() && !is_taken && is_verse(&name) {
                all.push(self.verse(name, String::new(), false));
            }
        }
        all.extend([LOCAL, USER].map(|name| Verse {
            name: name.to_owned(),
            url: String::new(),
            holds: self.mine(name, workspace),
            is_fetched: true,
        }));
        all
    }

    fn held(&self, under: &Path, mine: bool) -> Held {
        let mut held = Held::default();
        let root = fs::canonicalize(under).unwrap_or_else(|_| under.to_owned());
        let mut found = Vec::new();
        walk(under, &root, &mut HashSet::new(), &mut found);
        for at in found {
            let said = if at.is_dir() {
                self.read(&at)
            } else {
                Err("an archive is not read here yet".to_owned())
            };
            let why = match said {
                Err(why) => why,
                Ok(Manifest::Flow(flow)) => {
                    let first = held.flows.iter().find(|one| one.1.id == flow.id);
                    match first {
                        Some((first, _)) => {
                            format!("{} is a flow called {} already", first.display(), flow.id)
                        }
                        None => {
                            held.flows.push((at, flow));
                            continue;
                        }
                    }
                }
                Ok(Manifest::Ref { of, url }) if mine && of == "flowverse" => {
                    held.refs.push((at, url));
                    continue;
                }
                Ok(Manifest::Ref { of, .. }) if mine && of == "flow" => {
                    "a ref to a flow is followed only inside a flowverse".to_owned()
                }
                Ok(Manifest::Ref { of, .. }) => not_taken(&format!("ref to {}", a(&of)), mine),
                Ok(Manifest::Other(kind)) => not_taken(&kind, mine),
            };
            held.skipped.push(Skipped { at, why });
        }
        held
    }

    fn opened(&self, at: &Path) -> Result<PathBuf, String> {
        if at.is_dir() {
            return Ok(at.to_owned());
        }
        Err(if is_archive(at) {
            format!(
                "{} is an archive, which is not opened here yet",
                at.display()
            )
        } else {
            let kinds = ".zip, .tar, .tar.gz, .tgz, .tar.xz";
            format!(
                "{} is neither a directory nor an archive: {kinds}",
                at.display()
            )
        })
    }

    fn read(&self, at: &Path) -> Result<Manifest, String> {
        let held = at.join(MANIFEST);
        let text = fs::read_to_string(&held).map_err(|why| match why.kind() {
            ErrorKind::NotFound => format!("{} has no {MANIFEST}", at.display()),
            ErrorKind::InvalidData => format!("{} is not UTF-8", held.display()),
            _ => format!("{} could not be read: {why}", held.display()),
        })?;
        read(&text)
    }

    fn lists(&self, _verse: &Verse, _flow: &str) -> bool {
        false
    }
}

fn not_taken(what: &str, mine: bool) -> String {
    let refs = ", a ref to a flow, a ref to a flowverse";
    let refs = if mine { refs } else { "" };
    format!("{} is not taken here, only flow{refs}", a(what))
}

fn a(said: &str) -> String {
    let article = if said.starts_with(['a', 'e', 'i', 'o', 'u']) {
        "an"
    } else {
        "a"
    };
    format!("{article} {said}")
}

/// A path as it was written, `~` expanded to the home directory.
pub fn expanded(said: &str) -> PathBuf {
    match (said.strip_prefix('~'), std::env::home_dir()) {
        (Some(rest), Some(home)) if rest.is_empty() || rest.starts_with('/') => {
            home.join(rest.trim_start_matches('/'))
        }
        _ => PathBuf::from(said),
    }
}

pub fn is_archive(at: &Path) -> bool {
    let name = at
        .file_name()
        .unwrap_or_default()
        .to_string_lossy()
        .to_lowercase();
    ARCHIVES.iter().any(|one| name.ends_with(one))
}

fn children(at: &Path) -> Vec<PathBuf> {
    let within = fs::read_dir(at).into_iter().flatten().flatten();
    let mut within: Vec<PathBuf> = within.map(|one| one.path()).collect();
    within.sort();
    within
}

/// Every directory with an `hmz.toml` and every archive, by name and depth first. What is under
/// one is not searched, and a link is followed out of the root only to one.
fn walk(at: &Path, root: &Path, seen: &mut HashSet<PathBuf>, found: &mut Vec<PathBuf>) {
    for child in children(at) {
        let name = child.file_name().unwrap_or_default().to_string_lossy();
        let Ok(real) = fs::canonicalize(&child) else {
            continue;
        };
        if name.starts_with(['.', '_']) || seen.contains(&real) {
            continue;
        }
        let is_entry = if real.is_dir() {
            real.join(MANIFEST).is_file()
        } else {
            real.is_file() && is_archive(&child)
        };
        if is_entry {
            seen.insert(real);
            found.push(child);
        } else if real.is_dir() && real.starts_with(root) {
            seen.insert(real);
            walk(&child, root, seen, found);
        }
    }
}

/// Reads what an `hmz.toml` says, each thing wrong with it said where it is.
fn read(text: &str) -> Result<Manifest, String> {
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
    wrong.text(said, "", "name", is_python);
    let description = wrong.text(said, "", "description", false);
    wrong.text(said, "", "url", false);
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
    let is_name = |one: &str| super::naming::is_identifier(one) && !KEYWORDS.contains(&one);
    let parts = super::naming::stripped(said).split_once(':');
    parts.is_some_and(|(module, attr)| module.split('.').all(is_name) && is_name(attr))
}

fn command(said: &Value, wrong: &mut Wrong) -> Option<Vec<String>> {
    let words = said["exec"]["command"].as_array().map(|all| {
        let words = all
            .iter()
            .map(|one| one.as_str().filter(|one| !one.is_empty()));
        words
            .map(|one| one.map(str::to_owned))
            .collect::<Option<Vec<_>>>()
    });
    match words {
        Some(Some(words)) if !words.is_empty() => return Some(words),
        Some(_) => wrong.at("exec.command", "Input should be a list of words"),
        None => wrong.at("exec.command", "Field required"),
    }
    None
}

fn pointer(said: &Value, wrong: &mut Wrong) -> Manifest {
    wrong.format(said, &["0"]);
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
        url = super::naming::stripped(&wrong.text(target, "ref.", "url", true)).to_owned();
    }
    Manifest::Ref { of, url }
}

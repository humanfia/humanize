//! The packages installed: found by their `hmz.toml` alone, and started as processes.

mod driven;
pub mod drivers;
pub mod finding;
pub mod for_flows;
pub mod installing;
pub mod own;
mod process;
mod programs;
mod python;
pub mod site;

use std::collections::{BTreeMap, BTreeSet};
use std::path::{Path, PathBuf};

use crate::wire::flow::{EnvRole, FlowSpec};
use serde::{Deserialize, Serialize};
use serde_json::Value;

pub use driven::{Unusable, Wanted, is_unprepared};
pub use for_flows::{FILLED_IN, fills_in, takes_filled_in};
pub use process::Process;
pub use programs::{WORKS, is_our_worker, started};
pub use python::{Lacking, NAMED, Python, bare, find as python, hosted, hosted_for, named, there};

use crate::catalog::manifest::{self, Manifest, ORDERLESS};
use crate::catalog::scan::children;
use crate::catalog::verses::{INSTALLED, directories};
use crate::places::Places;
use crate::rpc::RpcError;

/// What a package is.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    Flow,
    Env,
    Harness,
}

impl Kind {
    /// The `type` of its `hmz.toml`.
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Flow => "flow",
            Self::Env => "env-driver",
            Self::Harness => "harness-driver",
        }
    }

    /// The directory packages of it are kept in, of the data directory and of a flowverse.
    pub fn dir(self) -> &'static str {
        match self {
            Self::Flow => "flows",
            Self::Env => "envdrivers",
            Self::Harness => "harnessdrivers",
        }
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ExecSpec {
    pub command: Vec<String>,
    #[serde(rename = "exec-command", default)]
    pub exec_command: Option<Vec<String>>,
    #[serde(default)]
    pub setup: Option<Vec<String>>,
}

/// What of a machine an env driver may serve, as its manifest names it, and the class of each.
pub const MACHINE_MIXINS: [(&str, &str); 4] = [
    ("cpu", "CPUEnvMixin"),
    ("memory", "MemoryEnvMixin"),
    ("gpu", "GPUEnvMixin"),
    ("image", "ImageEnvMixin"),
];

/// Whether an env mixin, by the name of its class, is one a driver's manifest tells of.
pub fn is_of_a_machine(mixin: &str) -> bool {
    MACHINE_MIXINS.iter().any(|one| one.1 == mixin)
}

/// What of a machine an env driver serves, as its package says it.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Serves {
    /// The machine mixins it lists, by the names of their classes.
    pub listed: Vec<String>,
    /// Whether it is a package of Python that does not say. The contract has that mean none, and
    /// those there are go on running where somebody names them: only what comes to a machine by
    /// itself goes by the list alone.
    pub unsaid: bool,
}

impl Serves {
    /// Which machine mixins of those a role declares it is known not to serve, as they are said.
    /// Every other mixin depends on the machine, and is known once that is reached.
    pub fn lacks(&self, declared: &[String]) -> Option<String> {
        let known = declared.iter().filter(|one| is_of_a_machine(one));
        let lacking: BTreeSet<&str> = known
            .filter(|one| !self.unsaid && !self.listed.contains(one))
            .map(String::as_str)
            .collect();
        let lacking: Vec<&str> = lacking.into_iter().collect();
        (!lacking.is_empty()).then(|| lacking.join(", "))
    }
}

/// The machine mixins of the `LocalEnv` roles of a flow that nobody gives an environment, by the
/// names of their classes: where the flow itself is put has to serve them.
pub fn left_to_the_flow(spec: &FlowSpec, is_given: impl Fn(&str) -> bool) -> BTreeSet<String> {
    let left = spec.envs.iter();
    let left = left.filter(|one| one.local && !is_given(&one.name));
    let all = left.flat_map(|one| &one.capabilities);
    all.filter(|one| is_of_a_machine(one)).cloned().collect()
}

/// What an environment that a flow itself runs in has to be: as it says, and what is left to it.
pub fn flow_env_role(spec: &FlowSpec, is_given: impl Fn(&str) -> bool) -> EnvRole {
    let mut role = spec.flow_env.clone().unwrap_or_else(|| EnvRole {
        name: "flow_env".to_owned(),
        required: false,
        local: true,
        driver: None,
        capabilities: Vec::new(),
        amounts: None,
        image: None,
        default_env: None,
    });
    role.capabilities.extend(left_to_the_flow(spec, is_given));
    role
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct PluginManifest {
    /// `0` for a Python driver, or `1` for a program that speaks the driver's contract.
    pub format: String,
    #[serde(rename = "type")]
    pub kind: String,
    pub id: String,
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub description: String,
    #[serde(default)]
    pub url: Option<String>,
    /// Of format 1 alone, which always has it.
    pub exec: Option<ExecSpec>,
    #[serde(default)]
    pub driver: Value,
    #[serde(default)]
    pub entries: Value,
    /// What a format 0 driver, or the environment of a flow's worker, is installed with: PEP 508
    /// requirements.
    #[serde(default)]
    pub dependencies: Vec<String>,
    /// The Pythons a format 0 driver runs on, as a PEP 440 version specifier.
    #[serde(default)]
    pub requires_python: Option<String>,
}

impl PluginManifest {
    /// The `<module>:<attr>` of a format 0 driver, or "".
    pub fn object(&self) -> &str {
        self.driver["object"].as_str().unwrap_or("")
    }

    /// A list of words of `[driver]`, or None where it has none of that name.
    pub fn words(&self, name: &str) -> Option<Vec<&str>> {
        let all = self.driver.get(name)?.as_array()?;
        Some(all.iter().filter_map(Value::as_str).collect())
    }

    /// What of a machine it serves, where this is an env driver's.
    pub fn serves(&self) -> Serves {
        let words = self.words("env-mixins");
        let unsaid = words.is_none() && self.format == "0";
        let words = words.unwrap_or_default();
        let listed = MACHINE_MIXINS.iter().filter(|one| words.contains(&one.0));
        Serves {
            listed: listed.map(|one| one.1.to_owned()).collect(),
            unsaid,
        }
    }

    /// The entry points of a flow, by key.
    pub fn entry_points(&self) -> Vec<EntryPoint> {
        let said = self.entries.as_object().into_iter().flatten();
        let mut all: Vec<EntryPoint> = said
            .map(|(key, one)| {
                let text = |name: &str| one[name].as_str().unwrap_or("").to_owned();
                EntryPoint {
                    key: key.clone(),
                    name: text("name"),
                    description: text("description"),
                }
            })
            .collect();
        all.sort_by(|one, other| one.key.cmp(&other.key));
        all
    }

    /// Every name `-a` or `-e` may call it by, its id first.
    pub fn names(&self) -> Vec<&str> {
        let aliases = match self.kind.as_str() {
            "harness-driver" => self.words("aliases").unwrap_or_default(),
            _ => Vec::new(),
        };
        [vec![self.id.as_str()], aliases].concat()
    }

    /// Whether `-a` or `-e` may call it that.
    pub fn answers_to(&self, name: &str) -> bool {
        self.names().contains(&name)
    }

    /// Whether a harness's turns work in an environment.
    pub fn environment(&self) -> bool {
        self.driver["environment"].as_bool().unwrap_or(true)
    }

    /// The modes of a reflective tool a harness takes. One that works nowhere has no shell.
    pub fn reflective(&self) -> Vec<&str> {
        let said = self.words("reflective");
        said.unwrap_or_else(|| {
            if self.environment() {
                vec!["cli", "mcp"]
            } else {
                vec!["mcp"]
            }
        })
    }

    /// Where a harness is offered among the others, lower first.
    pub fn order(&self) -> i64 {
        let said = &self.driver["order"];
        let whole = || said.as_f64().map(|one| one as i64);
        said.as_i64().or_else(whole).unwrap_or(ORDERLESS)
    }

    /// The pool roles an env driver fills: `accelerated`, `compute` or `none`.
    pub fn pool(&self) -> &str {
        self.driver["pool"].as_str().unwrap_or("none")
    }

    /// Whether an env driver opens a role nothing names an environment for.
    pub fn here_default(&self) -> bool {
        self.driver["here-default"].as_bool().unwrap_or(false)
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DiscoveredPlugin {
    pub manifest: PluginManifest,
    pub origin: String,
    pub root: PathBuf,
}

/// One entry point of a flow, as its manifest declares it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EntryPoint {
    /// What it is called by after the flow's id.
    pub key: String,
    /// What it is shown as, and the line about it, or "" where neither is said.
    pub name: String,
    pub description: String,
}

/// Reads and checks the `hmz.toml` of a package, which starts nothing of it.
pub fn load_manifest(dir: &Path, kind: Kind) -> Result<PluginManifest, RpcError> {
    let bad = |why| RpcError::bad_request(format!("{}: {why}", dir.display()));
    match manifest::read(dir).map_err(bad)? {
        Manifest::Package(one) if one.kind == kind.as_str() => Ok(*one),
        said => Err(bad(format!(
            "type is {}, not {}",
            said.kind(),
            kind.as_str()
        ))),
    }
}

/// The Python that drivers are hosted on, brought once one that is hosted is looked at: a program
/// needs none, and waits for none.
#[derive(Debug, Clone)]
pub enum Hosting {
    Brought(Places),
    /// The one there is, or why there is none, as it was found for all of them.
    Found(Result<Python, Lacking>),
}

impl Hosting {
    /// The one a driver would be hosted on, or why there is none for it.
    pub async fn python(&self, one: &finding::Driver) -> Result<Python, Lacking> {
        let places = match self {
            Self::Found(python) => return python.clone(),
            Self::Brought(places) => places.clone(),
        };
        if one.plugin.manifest.exec.is_some() {
            return Err("no Python was looked for, as it is a program"
                .to_owned()
                .into());
        }
        hosted(&places).await
    }
}

/// Every package of a kind installed, by id: the nearest of the user's, a flowverse's and Humanize's own.
///
/// Read off manifests alone: what Humanize's own are is known whether or not they are there yet.
pub fn discover_plugins(places: &Places, kind: Kind) -> BTreeMap<String, DiscoveredPlugin> {
    if kind != Kind::Flow {
        let found = waited(|| finding::drivers(places, kind).drivers).into_iter();
        return found.map(|one| (one.id().to_owned(), one.plugin)).collect();
    }
    let mut found = BTreeMap::new();
    let mut theirs = vec![("user", places.flows_dir())];
    let verses = directories(&places.flowverses_dir()).into_iter();
    theirs.extend(verses.map(|one| ("flowverse", one.join(INSTALLED))));
    for (origin, place) in theirs {
        for root in children(&place) {
            if let Ok(manifest) = load_manifest(&root, kind) {
                found
                    .entry(manifest.id.clone())
                    .or_insert(DiscoveredPlugin {
                        manifest,
                        origin: origin.to_owned(),
                        root,
                    });
            }
        }
    }
    found
}

/// Does what waits for the disk or for a program, as opening archives, reading whole packages, an
/// fsync or looking for a Python do, where whoever asks may be a thread that serves, whose other work
/// is taken over meanwhile.
pub(crate) fn waited<T>(does: impl FnOnce() -> T) -> T {
    use tokio::runtime::{Handle, RuntimeFlavor};
    match Handle::try_current().map(|one| one.runtime_flavor()) {
        Ok(RuntimeFlavor::MultiThread) => tokio::task::block_in_place(does),
        _ => does(),
    }
}

/// The driver a name or an alias is answered by.
pub fn find_plugin(places: &Places, kind: Kind, name: &str) -> Option<DiscoveredPlugin> {
    let found = discover_plugins(places, kind).into_values();
    let mut found = found.filter(|one| one.manifest.answers_to(name));
    found.next()
}

/// The process a driver package is reached through.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Launch {
    pub program: PathBuf,
    pub args: Vec<String>,
    /// Where it is started, or None for wherever this process stands.
    pub cwd: Option<PathBuf>,
}

/// Brings what the process of a driver is started by, for who gives the driver itself no more than a
/// while to answer. Or says why it cannot be.
pub async fn brings(places: &Places, plugin: &DiscoveredPlugin) -> Result<(), String> {
    launch(places, plugin).await.map(drop)
}

/// How a driver's process is started: a format 1 package's own command in its directory, or the
/// Python host for any other. Humanize's own, that host and its Python are brought first where they
/// are not there, and refused with why where they cannot be.
pub async fn launch(places: &Places, plugin: &DiscoveredPlugin) -> Result<Launch, String> {
    if plugin.manifest.exec.is_none() {
        // Which is on the environment made for the hosts of Humanize's own, once those are there.
        let python = hosted(places).await.map_err(|lacks| lacks.why)?;
        // It may have been looked for before there was one to ask.
        finding::runs(&plugin.manifest, || Some(python.version))?;
        return Ok(Launch {
            program: python.program,
            // `-E`: it imports nothing from where the user has Python look, which may be the
            // directory it is started in. What a driver starts has the variables as they are.
            args: ["-EPm", "hmz.drivers"].map(str::to_owned).into(),
            cwd: None,
        });
    }
    let (places, plugin) = (places.clone(), plugin.clone());
    let looks = tokio::task::spawn_blocking(move || {
        if plugin.origin == "builtin" {
            own::brought(&places)?;
        }
        let command = plugin.manifest.exec.iter().flat_map(|exec| &exec.command);
        let command: Vec<_> = command.cloned().collect();
        let (program, args) = started(&plugin.root, &command)?;
        Ok(Launch {
            program,
            args,
            cwd: Some(plugin.root),
        })
    });
    looks.await.map_err(|why| why.to_string())?
}

//! What a worker asks of what is there: the files of a flow named by an id, and what a driver
//! states.

use std::collections::HashMap;
use std::sync::{Arc, Mutex, OnceLock};

use crate::wire::flow::{
    DriverGetParams, DriverGetResult, DriverType, EnvRole, ErrorKind, FlowFetchParams,
    FlowFetchResult,
};
use serde_json::{Value, json};
use tokio::sync::OnceCell;

use super::epic::Epic;
use super::failing::failure;
use super::mixins;
use super::remote::Far;
use crate::catalog::names::plain;
use crate::flow_ids::fetching::{self, Fetched, Machine, set_up};
use crate::flow_ids::{FlowId, escaped};
use crate::flow_refs::{FlowRef, parse};
use crate::places::Places;
use crate::plugins::{Kind, PluginManifest, Serves, find_plugin, is_of_a_machine};
use crate::seam::Failure;
use crate::seam::env::EnvDriver;
use crate::seam::flow::Found;
use crate::seam::reach::Need;
use crate::session::lock;

/// The files of a flow an id named, fetched once.
type Fetching = Arc<OnceCell<FlowFetchResult>>;

/// What is there, as one worker asks of it.
pub struct Installed {
    pub places: Places,
    /// The machine of the worker, where that is another.
    pub far: OnceLock<Arc<Far>>,
    fetches: Mutex<HashMap<String, Fetching>>,
    /// What of a machine each env driver serves, read once; None for one that is not there.
    serves: Mutex<HashMap<String, Option<Arc<Serves>>>>,
    /// What was fetched for a flow named by an id and not told of yet.
    fetched: Mutex<Vec<Fetched>>,
    /// The commit each repository at each version is at in the epic, for a flow named by an id.
    commits: Mutex<HashMap<Version, String>>,
    /// Held by the one fetch of a repository at a version that finds its commit, which the
    /// others wait for.
    finding: Mutex<HashMap<Version, Arc<tokio::sync::Mutex<()>>>>,
}

/// A repository at a version: its host, its path there and the version, or none for its default
/// branch.
type Version = (String, String, Option<String>);

/// What a repository at a version is told apart by, in an epic.
fn version_of(id: &FlowId) -> Version {
    (id.host.clone(), id.repository.clone(), id.version.clone())
}

/// What `flow.fetch` is given, read: an id alone, without an entry.
fn id_of(said: &str) -> Result<FlowId, Failure> {
    match parse(said) {
        Ok(FlowRef::Id { id, entry: None }) => Ok(id),
        Ok(FlowRef::Id { .. }) => {
            let why = format!(
                "{}: flow.fetch takes an id without an entry",
                plain(&escaped(said))
            );
            Err(failure(ErrorKind::FlowRefError, why))
        }
        _ => {
            let why = format!(
                "{}: flow.fetch takes an id, and nothing else",
                plain(&escaped(said))
            );
            Err(failure(ErrorKind::FlowRefError, why))
        }
    }
}

impl Installed {
    /// What there is for the worker of a flow.
    pub fn new(places: Places, caller: &Found) -> Self {
        Self {
            places,
            far: OnceLock::new(),
            fetches: Mutex::default(),
            serves: Mutex::default(),
            fetched: Mutex::default(),
            finding: Mutex::default(),
            commits: Mutex::new(
                caller
                    .pinned
                    .iter()
                    .map(|one| (version_of(&one.fetched.id), one.fetched.commit.clone()))
                    .collect(),
            ),
        }
    }

    /// The machine a worker runs on.
    fn machine(&self) -> Machine {
        match self.far.get() {
            Some(far) => Machine::There(far.env.clone()),
            None => Machine::Here,
        }
    }

    /// The files of a flow an id names, on the machine of the worker: fetched there once, at the
    /// commit its repository has at that version in the epic, and set up where it says how.
    pub async fn fetches(&self, said: &FlowFetchParams) -> Result<FlowFetchResult, Failure> {
        let asked = said.id.trim().to_owned();
        let id = id_of(&asked)?;
        let fetching = lock(&self.fetches).entry(asked).or_default().clone();
        let fetched = fetching.get_or_try_init(|| async {
            let version = version_of(&id);
            // A repository at a version is at the one commit in an epic: the first to find it
            // finds it alone, and the others are at it.
            let finding = lock(&self.finding)
                .entry(version.clone())
                .or_default()
                .clone();
            let held = finding.lock().await;
            let commit = lock(&self.commits).get(&version).cloned();
            let machine = self.machine();
            let mut fetched = fetching::fetch(&machine, &id, commit.as_deref()).await?;
            lock(&self.commits).insert(version, fetched.commit.clone());
            drop(held);
            let manifest = fetching::declared(&machine, &fetched.at).await?;
            let setup = match manifest {
                crate::catalog::manifest::Manifest::Package(one) if one.kind == "flow" => {
                    let is_built = one.format == "1";
                    one.exec.and_then(|one| one.setup).filter(|_| is_built)
                }
                crate::catalog::manifest::Manifest::Ref(one) => {
                    let names = if one.id.is_empty() { one.url } else { one.id };
                    let why = format!(
                        "{}: its hmz.toml is a ref to {}, which is followed nowhere",
                        plain(&escaped(&said.id)),
                        plain(&escaped(&names))
                    );
                    return Err(failure(ErrorKind::FlowDefinitionError, why));
                }
                other => {
                    let why = format!(
                        "{}: its hmz.toml is a {}, not a flow",
                        escaped(&said.id),
                        other.kind()
                    );
                    return Err(failure(ErrorKind::FlowDefinitionError, why));
                }
            };
            if let Some(argv) = setup.filter(|one| !one.is_empty()) {
                fetched = set_up(&machine, &fetched, &argv).await?;
            }
            lock(&self.fetched).push(fetched.clone());
            Ok::<_, Failure>(FlowFetchResult {
                at: fetched.at,
                root: fetched.root,
                commit: fetched.commit,
            })
        });
        fetched.await.cloned()
    }

    /// Where the flow an epic runs is on the worker's machine: where it was read, or, for one read
    /// on this machine with a worker elsewhere, an id fetched there at the same commit and a path
    /// looked for at the same path there, whose files are never sent.
    /// Answers the directory of its package there, and of its checkout for one named by an id.
    pub async fn puts(&self, found: &Found) -> Result<(String, Option<String>), Failure> {
        let home = found.at.to_string_lossy().into_owned();
        let Some(far) = self.far.get().filter(|_| !found.far) else {
            return Ok((home, found.root()));
        };
        match &found.pinned {
            Some(pinned) => {
                let ((at, root), fresh) = far.fetches(pinned).await?;
                lock(&self.fetched).extend(fresh);
                Ok((at, Some(root)))
            }
            None => {
                let machine = Machine::There(far.env.clone());
                fetching::declared(&machine, &home).await?;
                Ok((home, None))
            }
        }
    }

    /// What was fetched for a flow named by an id since this was last asked: on the worker's
    /// machine, and here for a flow a worker called.
    pub fn fetched_there(&self) -> Vec<Fetched> {
        std::mem::take(&mut *lock(&self.fetched))
    }

    /// What of a machine an env driver serves, as its package said when it was first asked after:
    /// None for one that is not there.
    pub async fn serves(&self, driver: &str) -> Option<Arc<Serves>> {
        if let Some(kept) = lock(&self.serves).get(driver) {
            return kept.clone();
        }
        let (places, id) = (self.places.clone(), driver.to_owned());
        let found = move || find_plugin(&places, Kind::Env, &id);
        let found = tokio::task::spawn_blocking(found).await.ok()?;
        let found = found.map(|one| Arc::new(one.manifest.serves()));
        lock(&self.serves).insert(driver.to_owned(), found.clone());
        found
    }

    pub async fn driver(&self, said: &DriverGetParams) -> Result<DriverGetResult, Failure> {
        let kind = match said.r#type {
            DriverType::Harness => Kind::Harness,
            DriverType::Env => Kind::Env,
        };
        let (places, id) = (self.places.clone(), said.id.clone());
        // Finding the ones that come with Humanize may start a Python.
        let found = tokio::task::spawn_blocking(move || find_plugin(&places, kind, &id));
        let found = found.await.ok().flatten().ok_or_else(|| {
            let why = format!("There is no {} driver {:?}.", kind.as_str(), said.id);
            failure(ErrorKind::NotFound, why)
        })?;
        Ok(states(kind, &found.manifest))
    }
}

impl Epic {
    /// Opens the environment of a role, telling whoever watches where it was moved, and says what
    /// an `-e` spells where it is: what it was given, where it was not.
    pub async fn opens_for(
        &self,
        canonical: &str,
        spec: &str,
        role: &EnvRole,
    ) -> Result<(Arc<dyn EnvDriver>, String), Failure> {
        let used = Mutex::new(spec.to_owned());
        let moved = |line: String, at: String| {
            self.notices(&line);
            *lock(&used) = at;
        };
        let need = need(canonical, role);
        let env = self.parts.envs.open_for(spec, &need, &moved).await?;
        Ok((env, std::mem::take(&mut *lock(&used))))
    }

    /// Tells whoever watches something of the run itself.
    pub fn notices(&self, line: &str) {
        if let Some(told) = self.told.get() {
            told.noticed(line);
        }
    }
}

fn need(canonical: &str, role: &EnvRole) -> Need {
    let amounts = role.amounts.clone().unwrap_or_default();
    Need {
        flow: canonical.to_owned(),
        role: role.name.clone(),
        driver: role.driver.clone(),
        mixins: {
            let all = role.capabilities.iter();
            all.filter(|one| is_of_a_machine(one)).cloned().collect()
        },
        cpu_count: amounts.cpu_count.unwrap_or(0),
        memory: amounts.memory.unwrap_or(0),
        gpu_count: amounts.gpu_count.unwrap_or(0),
        gpu_memory: amounts.gpu_memory.unwrap_or(0),
        image: role.image.clone().unwrap_or_default(),
    }
}

/// What a driver's package states of it, each left out being what the contract says it then is.
fn states(kind: Kind, of: &PluginManifest) -> DriverGetResult {
    let read = |name: &str, or: Value| of.driver.get(name).cloned().unwrap_or(or);
    if kind == Kind::Env {
        let pool = serde_json::from_value(read("pool", json!("none")));
        return DriverGetResult::Env {
            env_mixins: serde_json::from_value(read("env-mixins", json!([]))).unwrap_or_default(),
            pool: pool.unwrap_or(crate::wire::flow::Pool::None),
        };
    }
    let named = of.words("agent-mixins").unwrap_or_default();
    let named = named.into_iter().map(str::to_owned).collect();
    DriverGetResult::Harness {
        agent_mixins: mixins::served(&named).into_iter().collect(),
        reflective: serde_json::from_value(json!(of.reflective())).unwrap_or_default(),
        environment: of.environment(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::plugins::load_manifest;

    /// Humanize's own harnesses take a flow's tools both ways and work in an environment, but the
    /// one that is no program.
    #[test]
    fn each_harness_of_humanizes_own_serves_what_its_manifest_says() {
        let builtin = concat!(env!("CARGO_MANIFEST_DIR"), "/../hmz-drivers");
        let mut found = Vec::new();
        for one in std::fs::read_dir(builtin).unwrap() {
            let at = one.unwrap().path();
            let Ok(manifest) = load_manifest(&at, Kind::Harness) else {
                continue;
            };
            let id = at.file_name().unwrap().to_str().unwrap().to_owned();
            let said = serde_json::to_value(states(Kind::Harness, &manifest)).unwrap();
            let is_model = id == "litellm";
            let modes = if is_model {
                json!(["mcp"])
            } else {
                json!(["cli", "mcp"])
            };
            assert_eq!(said["reflective"], modes, "{id}");
            assert_eq!(said["environment"], json!(!is_model), "{id}");
            if id == "claude" {
                let mixins = json!([
                    "AskUserHookAgentMixin",
                    "BlockingPreToolUseHookAgentMixin",
                    "ForkAgentMixin",
                    "ForkInPlaceAgentMixin",
                    "GoalCommandAgentMixin",
                    "LoopCommandAgentMixin",
                    "MemoryAgentMixin",
                    "PermissionRequestHookAgentMixin",
                    "SteeringAgentMixin",
                    "SubagentStartHookAgentMixin",
                    "SubagentStopHookAgentMixin",
                ]);
                assert_eq!(said["agent_mixins"], mixins);
            }
            found.push(id);
        }
        for one in ["claude", "codex", "litellm"] {
            assert!(found.iter().any(|id| id == one), "{found:?}");
        }
    }
}

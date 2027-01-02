//! What a worker asks of what is installed: flows by a ref, and what a driver states.

use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::{Arc, Mutex, OnceLock};

use crate::wire::flow::{
    DriverGetParams, DriverGetResult, DriverType, EnvRole, ErrorKind, FlowResolveParams,
    FlowResolveResult,
};
use serde_json::{Value, json};
use tokio::sync::OnceCell;

use super::epic::Epic;
use super::failing::failure;
use super::mixins;
use super::remote::Far;
use crate::catalog::manifest::FILE;
use crate::catalog::manifest::requirement::shown;
use crate::catalog::names::{plain, tilded};
use crate::flow_ids::fetching::{Fetched, Machine, set_up};
use crate::flow_ids::{self, FlowId};
use crate::places::Places;
use crate::plugins::{Kind, PluginManifest, Serves, find_plugin, is_of_a_machine};
use crate::seam::Failure;
use crate::seam::env::EnvDriver;
use crate::seam::flow::{Flows, Found, NamedBy};
use crate::seam::reach::Need;
use crate::session::lock;

/// A flow a ref named, found once.
type Resolved = Arc<OnceCell<FlowResolveResult>>;

/// What is installed, as one worker asks of it.
pub struct Installed {
    pub places: Places,
    pub flows: Arc<dyn Flows>,
    pub workspace: PathBuf,
    /// The flow the worker was started for: its directory, and all that its environment was made
    /// with.
    caller: (PathBuf, Vec<String>),
    /// The machine of the worker, where that is another.
    pub far: OnceLock<Arc<Far>>,
    /// Where each flow's directory there is on this one.
    homes: Mutex<HashMap<String, PathBuf>>,
    resolved: Mutex<HashMap<(String, Option<String>), Resolved>>,
    /// What of a machine each env driver serves, read once; None for one that is not there.
    serves: Mutex<HashMap<String, Option<Arc<Serves>>>>,
    /// What was fetched for a flow named by an id and not told of yet.
    fetched: Mutex<Vec<Fetched>>,
    /// The commit each repository at each version is at in the epic, for a flow named by an id.
    commits: Mutex<HashMap<Version, String>>,
    /// Held by the one resolve of a repository at a version that finds its commit, which the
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

impl Installed {
    /// What there is for the worker of a flow, in a workspace.
    pub fn new(places: Places, flows: Arc<dyn Flows>, workspace: PathBuf, caller: &Found) -> Self {
        Self {
            places,
            flows,
            workspace,
            caller: (caller.at.clone(), caller.dependencies.clone()),
            far: OnceLock::new(),
            homes: Mutex::default(),
            resolved: Mutex::default(),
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

    /// Where a directory of the worker's machine that a flow is in is on this one.
    pub fn home(&self, at: &str) -> PathBuf {
        let home = lock(&self.homes).get(at).cloned();
        home.unwrap_or_else(|| PathBuf::from(at))
    }

    /// Where a flow a ref names is, on the machine of the worker: the same from then on.
    pub async fn resolves(&self, said: &FlowResolveParams) -> Result<FlowResolveResult, Failure> {
        let key = (said.r#ref.clone(), said.from.clone());
        let resolved = lock(&self.resolved).entry(key).or_default().clone();
        let resolving = resolved.get_or_try_init(|| async {
            let from = said.from.as_deref().map(|from| self.home(from));
            // A repository at a version is at the one commit in an epic: the first to find it
            // finds it alone, and the others are at it.
            let version = match flow_ids::read(&said.r#ref) {
                Some(Ok((id, _))) => Some(version_of(&id)),
                _ => None,
            };
            let finding = version
                .as_ref()
                .map(|one| lock(&self.finding).entry(one.clone()).or_default().clone());
            let held = match &finding {
                Some(one) => Some(one.lock().await),
                None => None,
            };
            let commit = version.and_then(|one| lock(&self.commits).get(&one).cloned());
            let by = NamedBy::Flow(from.as_deref());
            let found = self
                .flows
                .find_at(&self.workspace, &said.r#ref, by, commit.as_deref());
            let mut found = found.await?;
            if let Some(pinned) = &found.pinned {
                let id = version_of(&pinned.fetched.id);
                lock(&self.commits).insert(id, pinned.fetched.commit.clone());
            }
            drop(held);
            self.lists(&found)?;
            if let Some(pinned) = &mut found.pinned {
                // Set up where its worker is: here, or there as it is put there.
                if let (Some(argv), None) = (&pinned.setup, self.far.get()) {
                    pinned.fetched = set_up(&Machine::Here, &pinned.fetched, argv).await?;
                    found.at = PathBuf::from(&pinned.fetched.at);
                }
            }
            let at = self.puts(&found).await?;
            // What a flow it calls was fetched as here is told as what was fetched there is.
            if let Some(pinned) = &found.pinned {
                lock(&self.fetched).push(pinned.fetched.clone());
            }
            Ok::<_, Failure>(FlowResolveResult {
                at,
                entry: found.entry,
            })
        });
        resolving.await.cloned()
    }

    /// Refuses a flow that depends on what the one it is loaded by does not say it does, whose
    /// worker it is to run in.
    fn lists(&self, found: &Found) -> Result<(), Failure> {
        let (at, listed) = &self.caller;
        let missing = found.dependencies.iter().find(|one| !listed.contains(one));
        let Some(missing) = missing else {
            return Ok(());
        };
        let why = format!(
            "{} depends on {}, which the flow that loads it does not list: name it so under \
             dependencies in {}",
            plain(&found.named),
            shown(missing),
            tilded(&at.join(FILE))
        );
        Err(failure(ErrorKind::FlowDefinitionError, why))
    }

    /// Where a flow's directory is on the worker's machine, put there where that is another: one
    /// named by an id is fetched there at the commit it was fetched at here.
    pub async fn puts(&self, found: &Found) -> Result<String, Failure> {
        let home = &found.at;
        let Some(far) = self.far.get() else {
            return Ok(home.to_string_lossy().into_owned());
        };
        let at = match &found.pinned {
            Some(pinned) => {
                let (at, fresh) = far.fetches(pinned).await?;
                lock(&self.fetched).extend(fresh);
                at
            }
            None => far.puts(home).await?,
        };
        lock(&self.homes).insert(at.clone(), home.to_owned());
        Ok(at)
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
    use crate::flow_ids::Pinned;
    use crate::plugins::load_manifest;
    use async_trait::async_trait;
    use std::path::Path;
    use std::time::Duration;

    /// Finds each id at a commit of its own each time a host is asked, as a branch that moves
    /// meanwhile would be.
    #[derive(Default)]
    struct Moving {
        /// The commit each find was told the epic has.
        told: Mutex<Vec<Option<String>>>,
    }

    #[async_trait]
    impl Flows for Moving {
        async fn find(&self, at: &Path, named: &str, by: NamedBy<'_>) -> Result<Found, Failure> {
            self.find_at(at, named, by, None).await
        }
        async fn find_at(
            &self,
            _: &Path,
            named: &str,
            _: NamedBy<'_>,
            commit: Option<&str>,
        ) -> Result<Found, Failure> {
            let asked = {
                let mut told = lock(&self.told);
                told.push(commit.map(str::to_owned));
                told.len()
            };
            // Long enough for another to be asked for meanwhile.
            tokio::time::sleep(Duration::from_millis(50)).await;
            let commit = commit.map_or_else(|| format!("{asked:040}"), str::to_owned);
            let (id, _) = flow_ids::read(named).unwrap().unwrap();
            let fetched = Fetched {
                id,
                machine: "local".to_owned(),
                commit,
                root: "/checkout".to_owned(),
                at: "/checkout/flow".to_owned(),
                first: false,
                before: None,
            };
            Ok(Found {
                named: named.to_owned(),
                at: PathBuf::from("/checkout/flow"),
                entry: "main".to_owned(),
                format: "1".to_owned(),
                pinned: Some(Pinned {
                    fetched,
                    setup: None,
                }),
                ..Found::default()
            })
        }
        async fn offered(&self, _: &Path) -> Vec<(String, String)> {
            Vec::new()
        }
    }

    /// Flows of one repository at one version that a worker asks for at once are at one commit:
    /// the first finds it, and the other is told it.
    #[tokio::test]
    async fn flows_of_a_repository_at_a_version_asked_for_at_once_are_at_one_commit() {
        let root = tempfile::tempdir().unwrap();
        let flows = Arc::new(Moving::default());
        let at = root.path().to_owned();
        let installed = Installed::new(Places::under(&at), flows.clone(), at, &Found::default());
        let asked = |named: &str| FlowResolveParams {
            r#ref: named.to_owned(),
            from: None,
        };
        let (first, second) = (
            asked("git.test/t/lib//a@main"),
            asked("git.test/t/lib//b@main"),
        );
        let (first, second) = tokio::join!(installed.resolves(&first), installed.resolves(&second));
        first.unwrap();
        second.unwrap();
        let told = lock(&flows.told).clone();
        assert_eq!(told, [None, Some(format!("{:040}", 1))]);
        let commits: Vec<_> = installed
            .fetched_there()
            .into_iter()
            .map(|one| one.commit)
            .collect();
        assert_eq!(commits, [format!("{:040}", 1), format!("{:040}", 1)]);
    }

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

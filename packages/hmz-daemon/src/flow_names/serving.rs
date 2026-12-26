//! What a client is told of the flows of a workspace, and what it sets one up with.

use std::path::{Path, PathBuf};
use std::sync::Arc;

use async_trait::async_trait;
use hmz_wire::flow::FlowSpec;
use serde_json::{Map, Value, json};
use tokio::task::spawn_blocking;

use super::fetching::Pins;
use super::finding::{Finding, Place, about};
use super::forking;
use super::given::{parse_agents, parse_envs};
use super::known::{HERE, Here, Known};
use super::naming::{plain, stripped};
use super::roles::{agent_role, env_role, pool_role, set_agents};
use super::setups::{self, Setup};
use super::shelves::{Manifest, OnDisk, Shelves};
use crate::placement::{Nous, holds_flow_env, read_flow_env};
use crate::places::Places;
use crate::rpc::RpcError;
use crate::seam::Failure;
use crate::seam::flow::{Declares, Flows, Found};
use crate::store::settings::read_settings_json;

/// The coding agents of this machine.
#[async_trait]
pub trait Installed: Send + Sync {
    /// Each CLI a workspace may use here, by name, with what its harness serves.
    fn clis(&self, workspace: &Path) -> Vec<(String, Nous)>;
    /// `clis`, `installable`, `adding` and `swarms` of `flows.backends`.
    async fn backends(&self, workspace: &Path) -> Result<Map<String, Value>, RpcError>;
}

/// The epics of this machine.
pub trait Resumable: Send + Sync {
    /// The epic a flow is picked up from in a workspace, by name, and whether it can be now.
    fn resumed(&self, workspace: &Path, flow: &str) -> Option<(String, bool)>;
}

/// Everything a start checks but whether an environment is reached.
#[async_trait]
pub trait Admission: Send + Sync {
    /// `names`, `budget`, `backup`, `unreadable`, `strict_cost_caps` and `holders` of
    /// `flows.check`, or what the start would be refused with.
    async fn check(&self, start: Start) -> Result<Map<String, Value>, RpcError>;
}

/// An epic somebody asks of: the flow found, and all it is given as `epic.start` takes it.
#[derive(Debug, Clone)]
pub struct Start {
    pub workspace: PathBuf,
    pub flow: Found,
    pub spec: FlowSpec,
    pub said: Map<String, Value>,
}

/// The flows of this machine, as clients are served them.
#[derive(Clone)]
pub struct Serving {
    pub places: Places,
    pub shelves: Arc<dyn Shelves>,
    pub flows: Arc<dyn Flows>,
    /// What of the daemon has yet to be put in place is None, and what needs it refused.
    pub declares: Option<Arc<dyn Declares>>,
    pub installed: Option<Arc<dyn Installed>>,
    pub epics: Option<Arc<dyn Resumable>>,
    pub admission: Option<Arc<dyn Admission>>,
}

/// The workspace a call is about, and whether its own flows are on offer in it.
#[derive(Debug, Clone)]
pub struct Whose {
    pub workspace: PathBuf,
    pub own: bool,
}

impl Serving {
    pub fn new(places: &Places) -> Self {
        let shelves: Arc<dyn Shelves> = Arc::new(OnDisk::new(places));
        Self {
            places: places.clone(),
            flows: Arc::new(Finding {
                shelves: shelves.clone(),
                pins: Pins::new(places),
            }),
            shelves,
            declares: None,
            installed: None,
            epics: None,
            admission: None,
        }
    }

    /// Reads files away from whatever waits on nothing.
    async fn reads<T: Send + 'static>(
        &self,
        workspace: &Path,
        what: impl FnOnce(&Self, Place<'_>) -> T + Send + 'static,
    ) -> T {
        let (serving, workspace) = (self.clone(), workspace.to_owned());
        let read = spawn_blocking(move || {
            let place = Place {
                shelves: &*serving.shelves,
                workspace: &workspace,
            };
            what(&serving, place)
        });
        read.await.expect("reading of flows does not panic")
    }

    /// Settings that cannot be read set nothing.
    fn settings(&self) -> Value {
        read_settings_json(&self.places.settings_toml()).unwrap_or_default()
    }

    /// The flows on offer, those passed over, and the one last set up. No flow is a call of this
    /// process, which is what `running` tells of.
    pub async fn listed(&self, whose: Whose) -> Value {
        let own = whose.own;
        self.reads(&whose.workspace, move |serving, place| {
            let flows = place.offers(own).into_iter();
            let flows =
                flows.map(|one| json!({"whose": one.whose, "name": one.name, "about": one.about}));
            let skipped = place.skipped(own).into_iter();
            let skipped = skipped.map(|(whose, one)| {
                json!({"whose": whose, "at": one.at.to_string_lossy(), "why": one.why})
            });
            json!({
                "flows": flows.collect::<Vec<_>>(),
                "flow": setups::flow(&serving.settings(), place.workspace),
                "skipped": skipped.collect::<Vec<_>>(),
                "running": [],
            })
        })
        .await
    }

    /// What a flow on offer declares. One a client names by path or repository is never loaded.
    pub async fn got(&self, whose: Whose, name: &str) -> Result<Value, RpcError> {
        self.is_offered(&whose, name).await?;
        let loaded = self.loaded(&whose.workspace, name).await?;
        self.declared(&whose.workspace, name, &loaded).await
    }

    async fn is_offered(&self, whose: &Whose, name: &str) -> Result<(), RpcError> {
        let (said, own) = (name.to_owned(), whose.own);
        let offered = self.reads(&whose.workspace, move |_, place| {
            place.is_offered(&said, own)
        });
        offered.await.map_err(RpcError::not_found)
    }

    /// The flow of a name, and what it declares: 404 where it is not there or will not load.
    async fn loaded(&self, workspace: &Path, name: &str) -> Result<(Found, FlowSpec), RpcError> {
        self.described(workspace, name)
            .await
            .map_err(|why| match why {
                Loading::Failed(why) => cannot(name, &why),
                Loading::Unfinished(why) => why,
            })
    }

    async fn described(&self, workspace: &Path, name: &str) -> Result<(Found, FlowSpec), Loading> {
        let found = self.flows.find(workspace, name, None).await;
        let found = found.map_err(Loading::Failed)?;
        let declares = self.declares.as_ref();
        let declares = declares.ok_or_else(|| Loading::Unfinished(not_yet("Loading a flow")))?;
        let spec = declares.describe(&found).await.map_err(Loading::Failed)?;
        Ok((found, spec))
    }

    async fn declared(
        &self,
        workspace: &Path,
        name: &str,
        (found, spec): &(Found, FlowSpec),
    ) -> Result<Value, RpcError> {
        let installed = self.installed.as_ref();
        let installed = installed.ok_or_else(|| not_yet("Listing the coding agents installed"))?;
        let mut clis = installed.clis(workspace);
        clis.sort_by(|one, other| one.0.cmp(&other.0));
        let resumed = match &self.epics {
            _ if !spec.resumable => None,
            Some(epics) => epics.resumed(workspace, &spec.r#ref),
            None => return Err(not_yet("Finding the epic a flow is picked up from")),
        };
        let (said, at, entry) = (name.to_owned(), found.at.clone(), found.entry.clone());
        let read = self.reads(workspace, move |serving, place| {
            let line = match place.shelves.read(&at) {
                Ok(Manifest::Flow(flow)) => about(&flow, &entry).to_owned(),
                _ => String::new(),
            };
            let known = Here::new(&serving.places, place.workspace);
            let settings = serving.settings();
            (
                line,
                setups::remembered(&known, &settings, place.workspace, &said),
            )
        });
        let (line, remembered) = read.await;
        let agents = spec.agents.iter().map(|role| agent_role(role, &clis));
        let envs = spec
            .envs
            .iter()
            .map(env_role)
            .chain(spec.pools.iter().map(pool_role));
        Ok(json!({
            "name": name,
            "ref": spec.r#ref,
            // The flow's own line only where its `hmz.toml` gives none.
            "description": if line.is_empty() { &spec.description } else { &line },
            "resumable": spec.resumable,
            "resumes": resumed.as_ref().is_some_and(|one| one.1),
            "resumed": resumed.map_or(String::new(), |one| one.0),
            "agents": agents.collect::<Vec<_>>(),
            "envs": envs.collect::<Vec<_>>(),
            "params": spec.params,
            "remembered": remembered,
        }))
    }

    /// Checks what a workspace is to run a flow with. Nothing is written before
    /// [`Self::remember`] is given what is answered.
    pub async fn remembers(
        &self,
        workspace: &Path,
        said: &Map<String, Value>,
    ) -> Result<(String, Setup), RpcError> {
        Ok(self.sets_up(workspace, said).await?.0)
    }

    async fn sets_up(
        &self,
        workspace: &Path,
        said: &Map<String, Value>,
    ) -> Result<((String, Setup), (Found, FlowSpec)), RpcError> {
        let flow = said
            .get("flow")
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_owned();
        let named = flow.clone();
        let offered = self.reads(workspace, move |_, place| {
            let mut offers = place.offers(true).into_iter();
            match offers.any(|one| one.name == named) {
                true => Ok(()),
                false => Err(place.not_offered(&named, true)),
            }
        });
        offered.await.map_err(RpcError::not_found)?;
        let given = match said.get("agents") {
            None | Some(Value::Null) => Map::new(),
            Some(Value::Object(given)) => given.clone(),
            Some(_) => {
                let why = "agents is an object of agents as -a spells them.";
                return Err(RpcError::bad_request(why));
            }
        };
        let loaded = self.loaded(workspace, &flow).await?;
        let known = Here::new(&self.places, workspace);
        let agents = set_agents(&known, &flow, &loaded.1.agents, given)?;
        let Some(Value::Object(budget)) = said.get("budget").filter(|one| is_limit(one)) else {
            let why = format!("{flow} needs at least one limit on what it may spend.");
            return Err(RpcError::bad_request(why));
        };
        let backup = named_targets(said.get("backup"))?;
        let there = setups::targets(&self.settings());
        let missing = backup.iter().flatten().filter(|one| !there.contains(one));
        let missing = missing.cloned().collect::<Vec<_>>().join(", ");
        if !missing.is_empty() {
            let why = format!("There is no backup target named {missing}.");
            return Err(RpcError::bad_request(why));
        }
        let table = |name: &str| said.get(name).and_then(Value::as_object).cloned();
        let is_on = |name: &str| said.get(name) == Some(&Value::Bool(true));
        let setup = Setup {
            agents,
            envs: table("envs"),
            params: table("params"),
            budget: setups::budget(budget),
            profile_flow: is_on("profile_flow"),
            profile_environment: is_on("profile_environment"),
            backup,
        };
        Ok(((flow, setup), loaded))
    }

    /// Writes down what [`Self::remembers`] checked.
    pub fn remember(&self, workspace: &Path, flow: &str, setup: Setup) -> Result<(), RpcError> {
        setups::remember(&self.places.settings_toml(), workspace, flow, setup)
    }

    pub async fn setup(
        &self,
        workspace: &Path,
        said: &Map<String, Value>,
    ) -> Result<Value, RpcError> {
        let ((flow, setup), loaded) = self.sets_up(workspace, said).await?;
        self.remember(workspace, &flow, setup)?;
        self.declared(workspace, &flow, &loaded).await
    }

    /// Checks an epic as its start would, starting nothing.
    pub async fn checked(
        &self,
        workspace: &Path,
        said: &Map<String, Value>,
    ) -> Result<Value, RpcError> {
        let flow = said.get("flow").and_then(Value::as_str).unwrap_or("");
        // Read as a ref is, spaces around it aside: a check reaches no other machine.
        if stripped(flow).starts_with("git+") {
            return Err(RpcError::bad_request(format!(
                "{} is fetched from another machine; check it once fetched.",
                plain(flow)
            )));
        }
        let is_text = |one: &Value| match one {
            Value::Array(all) => all.iter().all(Value::is_string),
            one => one.is_string(),
        };
        for (name, is_said) in [
            ("agents", &is_text as &dyn Fn(&Value) -> bool),
            ("envs", &Value::is_string),
        ] {
            let given = said.get(name).and_then(Value::as_object);
            if !given.into_iter().flatten().all(|(_, one)| is_said(one)) {
                let why = format!("{name} is each role's spec, as text.");
                return Err(RpcError::bad_request(why));
            }
        }
        let flow_env = match said.get("flow_env") {
            None | Some(Value::Null) => "",
            Some(Value::String(said)) => said,
            Some(_) => return Err(RpcError::bad_request("flow_env must be a string.")),
        };
        named_targets(said.get("backup"))?;
        // Read ahead of the flow: what is no environment at all is refused whatever it is for.
        let known = Here::new(&self.places, workspace);
        let flow_env = read_flow_env(&known, flow_env).map_err(RpcError::bad_request)?;
        let loaded = self.described(workspace, flow).await;
        let loaded = loaded.map_err(|why| match why {
            Loading::Failed(why) => RpcError::bad_request(why.message),
            Loading::Unfinished(why) => why,
        })?;
        if let (Some(role), Some(given)) = (&loaded.1.flow_env, &flow_env) {
            holds_flow_env(flow, role, given).map_err(RpcError::bad_request)?;
        }
        let admission = self.admission.as_ref();
        let admission = admission.ok_or_else(|| not_yet("Checking what an epic is given"))?;
        let start = Start {
            workspace: workspace.to_owned(),
            flow: loaded.0.clone(),
            spec: loaded.1.clone(),
            said: said.clone(),
        };
        let mut answer = admission.check(start).await?;
        answer.insert("flow".into(), json!(flow));
        answer.insert("ref".into(), json!(loaded.1.r#ref));
        let declared = self.declared(workspace, flow, &loaded).await?;
        answer.insert("declared".into(), declared);
        Ok(Value::Object(answer))
    }

    /// What a flow is set up with, as its own params class writes it back.
    pub async fn params(
        &self,
        whose: Whose,
        name: &str,
        given: Map<String, Value>,
    ) -> Result<Value, RpcError> {
        self.is_offered(&whose, name).await?;
        let (found, _) = self.loaded(&whose.workspace, name).await?;
        let declares = self.declares.as_ref();
        let declares = declares.ok_or_else(|| not_yet("Loading a flow"))?;
        match declares.params(&found, given).await {
            Ok(params) => Ok(json!({ "params": params })),
            Err(why) if why.kind == "ParamsError" => Err(RpcError::bad_request(first_of(&why))),
            Err(why) => Err(cannot(name, &why)),
        }
    }

    /// The coding agents, and what an environment may be put on.
    pub async fn backends(&self, workspace: &Path) -> Result<Value, RpcError> {
        let installed = self.installed.as_ref();
        let installed = installed.ok_or_else(|| not_yet("Listing the coding agents installed"))?;
        let mut answer = installed.backends(workspace).await?;
        let known = Here::new(&self.places, workspace);
        let mut envs: Vec<String> = known.drivers().into_keys().collect();
        // Those of Humanize's own in the order they are told of, then what was added.
        let own = [HERE, "ssh", "docker", "swarm", "apple-container", "slurm"];
        let place = |name: &str| own.iter().position(|one| *one == name);
        envs.sort_by_key(|one| place(one).unwrap_or(own.len()));
        answer.insert("envs".into(), json!(envs));
        Ok(Value::Object(answer))
    }

    /// Reads `-a` and `-e` as a run in a workspace reads them.
    pub async fn parsed(
        &self,
        workspace: &Path,
        said: &Map<String, Value>,
    ) -> Result<Value, RpcError> {
        let (agents, envs) = (texts(said, "agents")?, texts(said, "envs")?);
        self.reads(workspace, move |serving, place| {
            let known = Here::new(&serving.places, place.workspace);
            let agents = parse_agents(&known, &agents).map_err(RpcError::bad_request)?;
            let envs = parse_envs(&known, &envs).map_err(RpcError::bad_request)?;
            let agents = agents.into_iter().map(|one| {
                json!({
                    "role": one.role,
                    "harness": one.harness,
                    "provider": one.provider,
                    "model": one.model,
                    "effort": one.effort,
                    "cli": one.cli,
                    "nous": one.nous,
                })
            });
            let envs = envs.into_iter().map(|one| {
                json!({
                    "role": one.role,
                    "driver": one.driver,
                    "provider": one.provider,
                    "workdir": one.workdir,
                })
            });
            Ok(json!({
                "agents": agents.collect::<Vec<_>>(),
                "envs": envs.collect::<Vec<_>>(),
            }))
        })
        .await
    }

    /// Copies a flow among the workspace's own.
    pub async fn forked(&self, workspace: &Path, flow: &str) -> Result<Value, RpcError> {
        let named = flow.to_owned();
        let forked = self.reads(workspace, move |serving, place| {
            forking::fork(&place, &serving.places.flows_dir(), &named)
        });
        let (at, name) = forked.await.map_err(RpcError::bad_request)?;
        let at = at.to_string_lossy();
        Ok(json!({"said": format!("copied {flow} to {at}"), "at": at, "name": name}))
    }
}

/// Why a flow was not loaded.
enum Loading {
    Failed(Failure),
    Unfinished(RpcError),
}

fn not_yet(what: &str) -> RpcError {
    RpcError::internal(format!("{what} is not implemented yet."))
}

fn cannot(name: &str, why: &Failure) -> RpcError {
    RpcError::not_found(format!("{name} cannot be set up: {why}"))
}

/// The first value refused, after where it is, and the whole message where none is told apart.
fn first_of(why: &Failure) -> String {
    let first = &why.fields.get("errors").unwrap_or(&Value::Null)[0];
    let Some(message) = first["message"].as_str() else {
        return why.message.clone();
    };
    let steps = first["path"].as_array().into_iter().flatten();
    let steps = steps.map(|one| one.as_str().map_or_else(|| one.to_string(), str::to_owned));
    match steps.collect::<Vec<_>>().join(".").as_str() {
        "" => message.to_owned(),
        place => format!("{place}: {message}"),
    }
}

/// Whether a budget limits anything.
fn is_limit(budget: &Value) -> bool {
    let limits = ["cost", "duration", "output_tokens"];
    limits.into_iter().any(|one| !budget[one].is_null())
}

fn named_targets(said: Option<&Value>) -> Result<Option<Vec<String>>, RpcError> {
    let named = match said {
        None | Some(Value::Null) => return Ok(None),
        Some(said) => said.as_array(),
    };
    let named = named.and_then(|all| {
        let names = all.iter().map(|one| one.as_str().map(str::to_owned));
        names.collect::<Option<Vec<_>>>()
    });
    let why = "backup is a list of backup target names.";
    named.map(Some).ok_or_else(|| RpcError::bad_request(why))
}

fn texts(said: &Map<String, Value>, name: &str) -> Result<Vec<String>, RpcError> {
    let given = said
        .get(name)
        .and_then(Value::as_array)
        .into_iter()
        .flatten();
    let given = given.map(|one| one.as_str().map(str::to_owned));
    given.collect::<Option<_>>().ok_or_else(|| {
        let flag = &name[..1];
        RpcError::bad_request(format!("{name} is what each -{flag} was given, as text."))
    })
}

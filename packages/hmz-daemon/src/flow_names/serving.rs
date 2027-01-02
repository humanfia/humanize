//! What a client is told of a flow, what it declares, and what one is set up with.

use std::path::{Path, PathBuf};
use std::sync::Arc;

use crate::wire::flow::FlowSpec;
use async_trait::async_trait;
use serde_json::{Map, Value, json};
use tokio::task::spawn_blocking;

use super::given::{parse_agents, parse_envs};
use super::known::{HERE, Here, Known};
use super::naming::plain;
use super::reading::{Reach, reach};
use super::roles::{agent_role, env_role, pool_role, set_agents};
use super::setups::{self, Setup};
use crate::epic;
use crate::flow::Far;
use crate::placement::{Nous, holds_flow_env, read_flow_env};
use crate::places::Places;
use crate::rpc::RpcError;
use crate::seam::Failure;
use crate::seam::flow::{Declares, Flows, Found, Machine};
use crate::store::settings::read_settings_json;

/// The coding agents of this machine.
#[async_trait]
pub trait Installed: Send + Sync {
    /// Each CLI a workspace may use here, by name, with what its harness serves.
    async fn clis(&self, workspace: &Path) -> Vec<(String, Nous)>;
    /// `clis`, `installable`, `adding` and `swarms` of `flows.backends`.
    async fn backends(&self, workspace: &Path) -> Map<String, Value>;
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
    /// Its params as the flow writes them, or why it refuses them.
    pub params: Result<Map<String, Value>, Failure>,
    pub said: Map<String, Value>,
}

/// The flows of this machine, as clients are served them.
#[derive(Clone)]
pub struct Serving {
    pub places: Places,
    pub flows: Arc<dyn Flows>,
    pub declares: Loads,
    pub installed: Arc<dyn Installed>,
}

/// What asks flows what they declare, for a workspace: on the machine of a flow_env where that is
/// another.
pub type Loads = Arc<dyn Fn(&Path, Option<Arc<Far>>) -> Arc<dyn Declares> + Send + Sync>;

/// What a call about a flow names it by, and where it is read.
#[derive(Debug, Clone)]
pub struct Asked {
    /// The workspace: a relative path is taken from it where no flow_env is given.
    pub workspace: PathBuf,
    pub flow: String,
    pub flow_env: Option<String>,
}

/// A flow found, or told of, where it was read.
struct Read {
    found: Found,
    reach: Reach,
}

fn cannot(name: &str, why: &Failure) -> RpcError {
    let shown = plain(name);
    // What already begins with the reference is not told of it twice.
    let told = if why.message.starts_with(&format!("{shown}: ")) {
        why.message.clone()
    } else {
        format!("{shown}: {}", why.message)
    };
    match why.kind.as_str() {
        "FlowNotFound" => RpcError::not_found(told),
        _ => RpcError::bad_request(told),
    }
}

/// What `fetched` of an answer says: what the flow, named by an id, was fetched as, or nothing.
fn fetched(found: &Found) -> Option<Value> {
    let pinned = found.pinned.as_ref()?;
    Some(json!([pinned.fetched.said()]))
}

impl Serving {
    /// Reads files away from whatever waits on nothing.
    async fn reads<T: Send + 'static>(&self, what: impl FnOnce(&Self) -> T + Send + 'static) -> T {
        let serving = self.clone();
        let read = spawn_blocking(move || what(&serving));
        read.await.expect("reading of flows does not panic")
    }

    /// Settings that cannot be read set nothing.
    fn settings(&self) -> Value {
        read_settings_json(&self.places.settings_toml()).unwrap_or_default()
    }

    /// Where a flow is read for a call: on the machine of its flow_env, and None where that is made
    /// for the epic alone.
    async fn reached(
        &self,
        asked: &Asked,
        refused: &impl Fn(Failure) -> RpcError,
    ) -> Result<Reach, RpcError> {
        let said = asked.flow_env.as_deref();
        let reached = reach(&self.places, &asked.workspace, said).await;
        reached.map_err(|why| match why.code {
            Some(400) => RpcError::bad_request(why.message),
            _ => refused(why),
        })
    }

    /// The flow a call names: read where its flow_env is, fetched and set up where `load` is true;
    /// where that flow_env is made for the epic alone, looked at on this machine.
    async fn read(&self, asked: &Asked, load: bool) -> Result<Read, RpcError> {
        self.read_as(asked, load, &|why| cannot(&asked.flow, &why))
            .await
    }

    /// [`Self::read`], refused as `refused` has it.
    async fn read_as(
        &self,
        asked: &Asked,
        load: bool,
        refused: &impl Fn(Failure) -> RpcError,
    ) -> Result<Read, RpcError> {
        let reach = self.reached(asked, refused).await?;
        let found = match (reach.machine(), load) {
            (Some(machine), true) => {
                self.flows
                    .find(reach.from(), &asked.flow, &machine, None)
                    .await
            }
            (Some(machine), false) => self.flows.look(reach.from(), &asked.flow, &machine).await,
            (None, _) => {
                let from = &asked.workspace;
                self.flows.look(from, &asked.flow, &Machine::Here).await
            }
        };
        match found {
            Ok(found) => Ok(Read { found, reach }),
            Err(why) => {
                reach.close().await;
                Err(refused(why))
            }
        }
    }

    fn declares(&self, asked: &Asked, reach: &Reach) -> Arc<dyn Declares> {
        (self.declares)(&asked.workspace, reach.far())
    }

    /// What a flow declares: from its `hmz.toml` alone without `load`; with it, its code run in a
    /// worker where its flow_env is, or nothing run where that is made for the epic alone.
    pub async fn got(&self, asked: Asked, load: bool) -> Result<Value, RpcError> {
        let Read { found, reach } = self.read(&asked, load).await?;
        let answered = match (load, &reach) {
            (true, Reach::Unknown) | (false, _) => Ok(self.looked(&asked, &found, &reach)),
            (true, _) => {
                let described = self.declares(&asked, &reach).describe(&found).await;
                match described {
                    Ok(spec) => Ok(self.declared(&asked, &found, &spec).await),
                    Err(why) => Err(cannot(&asked.flow, &why)),
                }
            }
        };
        reach.close().await;
        answered
    }

    /// What a client is told of a flow whose code is not run: from its `hmz.toml`.
    fn looked(&self, asked: &Asked, found: &Found, reach: &Reach) -> Value {
        let mut said = self.heads(asked, found);
        for one in ["resumable", "resumes", "agents", "envs", "params"] {
            said.insert(one.into(), Value::Null);
        }
        said.insert("resumed".into(), json!(""));
        if matches!(reach, Reach::Unknown) {
            said.insert("unknown".into(), json!(true));
        }
        Value::Object(said)
    }

    /// What is said of a flow whether or not its code was run.
    fn heads(&self, asked: &Asked, found: &Found) -> Map<String, Value> {
        let known = Here::new(&self.places, &asked.workspace);
        let settings = self.settings();
        let remembered = setups::remembered(&known, &settings, &asked.workspace, &asked.flow);
        let entries = found.entries.iter().map(|(key, name, description)| {
            json!({"key": key, "name": name, "description": description})
        });
        let mut said = Map::new();
        said.insert("name".into(), json!(found.name));
        said.insert("description".into(), json!(found.description));
        said.insert("ref".into(), json!(found.reference()));
        said.insert("entries".into(), entries.collect());
        said.insert("remembered".into(), remembered);
        if let Some(fetched) = fetched(found) {
            said.insert("fetched".into(), fetched);
        }
        said
    }

    async fn declared(&self, asked: &Asked, found: &Found, spec: &FlowSpec) -> Value {
        let mut clis = self.installed.clis(&asked.workspace).await;
        clis.sort_by(|one, other| one.0.cmp(&other.0));
        let picked = spec.resumable.then(|| spec.r#ref.clone());
        let workspace = asked.workspace.clone();
        let (resumed, resumes) = self
            .reads(move |serving| {
                let places = &serving.places;
                let picked = picked.and_then(|flow| epic::resumed(places, &flow, &workspace));
                let picks_up = picked
                    .as_ref()
                    .is_some_and(|one| epic::picks_up(places, one));
                let picked = picked.map_or_else(String::new, |one| epic::name_of(&one));
                (picked, picks_up)
            })
            .await;
        let agents = spec.agents.iter().map(|role| agent_role(role, &clis));
        let envs = spec
            .envs
            .iter()
            .map(env_role)
            .chain(spec.pools.iter().map(pool_role));
        let mut said = self.heads(asked, found);
        // The entry's own name and line where its `hmz.toml` gives them, else the function's.
        if found.name.is_empty() || found.name == found.place {
            said.insert("name".into(), json!(spec.name));
        }
        if found.description.is_empty() {
            said.insert("description".into(), json!(spec.description));
        }
        said.insert("ref".into(), json!(spec.r#ref));
        said.insert("resumable".into(), json!(spec.resumable));
        said.insert("resumes".into(), json!(resumes));
        said.insert("resumed".into(), json!(resumed));
        said.insert("agents".into(), agents.collect());
        said.insert("envs".into(), envs.collect());
        said.insert(
            "params".into(),
            serde_json::to_value(&spec.params).unwrap_or_default(),
        );
        Value::Object(said)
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
        let given = match said.get("agents") {
            None | Some(Value::Null) => Map::new(),
            Some(Value::Object(given)) => given.clone(),
            Some(_) => {
                let why = "agents is an object of agents as -a spells them.";
                return Err(RpcError::bad_request(why));
            }
        };
        let asked = Asked {
            workspace: workspace.to_owned(),
            flow: flow.clone(),
            flow_env: None,
        };
        let Read { found, reach } = self.read(&asked, true).await?;
        let described = self.declares(&asked, &reach).describe(&found).await;
        reach.close().await;
        let spec = described.map_err(|why| cannot(&flow, &why))?;
        let known = Here::new(&self.places, workspace);
        let agents = set_agents(&known, &flow, &spec.agents, given)?;
        let Some(Value::Object(budget)) = said.get("budget").filter(|one| is_limit(one)) else {
            let why = format!(
                "{} needs at least one limit on what it may spend.",
                plain(&flow)
            );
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
        Ok(((flow, setup), (found, spec)))
    }

    /// Writes down what [`Self::remembers`] checked.
    pub async fn remember(
        &self,
        workspace: &Path,
        flow: &str,
        setup: Setup,
    ) -> Result<(), RpcError> {
        setups::remember(&self.places.settings_toml(), workspace, flow, setup).await
    }

    pub async fn setup(
        &self,
        workspace: &Path,
        said: &Map<String, Value>,
    ) -> Result<Value, RpcError> {
        let ((flow, setup), (found, spec)) = self.sets_up(workspace, said).await?;
        self.remember(workspace, &flow, setup).await?;
        let asked = Asked {
            workspace: workspace.to_owned(),
            flow,
            flow_env: None,
        };
        Ok(self.declared(&asked, &found, &spec).await)
    }

    /// Checks an epic as its start would, starting nothing: it reaches the flow_env given to read
    /// the flow there, and makes none.
    pub async fn checked(
        &self,
        workspace: &Path,
        said: &Map<String, Value>,
        admission: &dyn Admission,
    ) -> Result<Value, RpcError> {
        let flow = said.get("flow").and_then(Value::as_str).unwrap_or("");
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
        let flow_env_read = read_flow_env(&known, flow_env).map_err(RpcError::bad_request)?;
        let given = said.get("params").and_then(Value::as_object);
        let given = given.cloned().unwrap_or_default();
        let asked = Asked {
            workspace: workspace.to_owned(),
            flow: flow.to_owned(),
            flow_env: Some(flow_env.to_owned()).filter(|one| !one.is_empty()),
        };
        // What stands in the way of reading the flow is told in the words of a start.
        let as_started = |why: Failure| RpcError::bad_request(why.message);
        let Read { found, reach } = self.read_as(&asked, true, &as_started).await?;
        if matches!(reach, Reach::Unknown) {
            let mut answer = Map::new();
            answer.insert("flow".into(), json!(flow));
            answer.insert("ref".into(), json!(found.reference()));
            answer.insert("declared".into(), self.looked(&asked, &found, &reach));
            answer.insert("names".into(), json!({}));
            answer.insert("budget".into(), Value::Null);
            answer.insert("backup".into(), json!([]));
            answer.insert("unreadable".into(), json!(""));
            // As the settings stand: nothing of the flow is known to say more.
            let strict = crate::run::setting::Strict::read(&self.settings());
            answer.insert("strict_cost_caps".into(), strict.to_json());
            answer.insert("holders".into(), json!({}));
            answer.insert("unknown".into(), json!(true));
            return Ok(Value::Object(answer));
        }
        let both = self.declares(&asked, &reach).both(&found, given).await;
        reach.close().await;
        let (spec, params) = both.map_err(|why| RpcError::bad_request(why.message))?;
        if let (Some(role), Some(given)) = (&spec.flow_env, &flow_env_read) {
            holds_flow_env(flow, role, given).map_err(RpcError::bad_request)?;
        }
        let start = Start {
            workspace: workspace.to_owned(),
            flow: found.clone(),
            spec: spec.clone(),
            params,
            said: said.clone(),
        };
        // Both start drivers to ask, which take their time.
        let declared = async { Ok(self.declared(&asked, &found, &spec).await) };
        let (mut answer, declared) = tokio::try_join!(admission.check(start), declared)?;
        answer.insert("flow".into(), json!(flow));
        answer.insert("ref".into(), json!(spec.r#ref));
        if let Some(fetched) = fetched(&found) {
            answer.insert("fetched".into(), fetched);
        }
        answer.insert("declared".into(), declared);
        Ok(Value::Object(answer))
    }

    /// What a flow is set up with, as its own params class writes it back: read where `flow.get`
    /// with `load` reads it, and refused `409` for a flow_env made for the epic alone.
    pub async fn params(&self, asked: Asked, given: Map<String, Value>) -> Result<Value, RpcError> {
        let Read { found, reach } = self.read(&asked, true).await?;
        if matches!(reach, Reach::Unknown) {
            let why = format!(
                "{}: what the flow declares is told once an epic of it has started in that flow_env",
                plain(&asked.flow)
            );
            return Err(RpcError::conflict(why));
        }
        let declares = self.declares(&asked, &reach);
        let said = declares.params(&found, given).await;
        reach.close().await;
        let mut answer = match said {
            Ok(params) => json!({ "params": params }),
            Err(why) if why.kind == "ParamsError" => {
                return Err(RpcError::bad_request(first_of(&why)));
            }
            Err(why) => return Err(cannot(&asked.flow, &why)),
        };
        if let Some(fetched) = fetched(&found) {
            answer["fetched"] = fetched;
        }
        Ok(answer)
    }

    /// The coding agents, and what an environment may be put on.
    pub async fn backends(&self, workspace: &Path) -> Result<Value, RpcError> {
        let mut answer = self.installed.backends(workspace).await;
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
        let workspace = workspace.to_owned();
        self.reads(move |serving| {
            let known = Here::new(&serving.places, &workspace);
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

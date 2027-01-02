//! What an epic is given, checked before anything of it runs. `epic.start` and `flows.check` ask
//! the same of it, through [`check`].

use std::path::{Path, PathBuf};
use std::sync::{Arc, OnceLock};

use crate::wire::flow::FlowSpec;
use crate::wire::harness::{Access, AgentCheckResult, Permission};
use crate::wire::pyjson::quoted;
use serde_json::{Map, Value, json};
use tokio::sync::{Mutex, OnceCell};

use super::budget::{self, Asked};
use super::drivers::Machines;
pub use super::grounds::{Books, Check, Checks, Grounds, Listings};
use super::holding::{Reach, reach};
use super::resuming::{By, left, picks};
use super::roles::{Agents, Binding, labelled, openable, refused};
use super::routes::Routes;
use super::setting::{Settings, Strict, backup};
use super::specs::EnvSpec;
use super::waking::beside;
use crate::catalog::names::plain;
use crate::flow::{Printed, Ready};
use crate::flow_names::reading;
use crate::rpc::RpcError;
use crate::seam::Failure;
use crate::seam::flow::{Admitted, Found, Launch, Machine};
use crate::seam::money::{Budget, Cap};
use crate::seam::reach::{Nous, Prices, Route as Turn};

/// The permission a role declares, as a harness is asked of it.
fn permission(said: &crate::wire::flow::Permission) -> Permission {
    use crate::wire::{flow, harness};
    let grant = |one: &flow::Grant| harness::Grant {
        path: one.path.clone(),
        access: match one.access {
            flow::Access::None => Access::None,
            flow::Access::Read => Access::Read,
            flow::Access::Write => Access::Write,
        },
    };
    Permission {
        preset: match said.preset {
            flow::Preset::ReadOnly => harness::Preset::ReadOnly,
            flow::Preset::WorkspaceWrite => harness::Preset::WorkspaceWrite,
            flow::Preset::DangerFullAccess => harness::Preset::DangerFullAccess,
        },
        network: said.network,
        granular: Some(said.granular.iter().map(grant).collect()),
    }
}

/// An epic, everything it was given checked but for what is asked as it starts.
pub struct Admission {
    grounds: Grounds,
    workspace: PathBuf,
    said: Map<String, Value>,
    /// The flow, as it was named.
    named: String,
    found: Found,
    spec: FlowSpec,
    book: Arc<dyn Nous>,
    flow_env: Option<EnvSpec>,
    agents: Agents,
    envs: Vec<EnvSpec>,
    /// Where else what was given no environment may go.
    others: Vec<EnvSpec>,
    /// As the flow's own model writes them.
    params: Map<String, Value>,
    /// The worker its flow was asked in, which it is to run in.
    ready: Option<Arc<Ready>>,
    asked: Asked,
    left: Budget,
    strict: Strict,
    picked: Option<PathBuf>,
    backup: Vec<String>,
    reach: Reach,
    /// What each agent said of itself where its first turn is taken, asked nothing of the machine.
    own: Vec<AgentCheckResult>,
    routes: OnceCell<Routes>,
    unheld: OnceCell<String>,
    /// The price list as this read it as it started, once.
    prices: Arc<OnceLock<Arc<dyn Prices>>>,
    pricing: Mutex<()>,
}

fn object(said: Option<&Value>) -> Map<String, Value> {
    said.and_then(Value::as_object).cloned().unwrap_or_default()
}

/// How a flow is asked what it declares.
#[derive(Clone, Copy)]
enum Asks<'a> {
    /// In the worker its epic runs in, where that is in the workspace. What it prints as it is loaded is kept here.
    Stays(&'a Arc<Printed>),
    Afresh,
}

/// A flow that cannot be found, loaded or called so, as a start is refused.
fn turned_down(why: Failure) -> Failure {
    match why.code {
        Some(_) => why,
        None => refused(why.message),
    }
}

impl Admission {
    /// Checks what `epic.start` was given, in the order it is told of what is wrong with it.
    pub async fn new(
        grounds: Grounds,
        workspace: &Path,
        said: Map<String, Value>,
    ) -> Result<Self, Failure> {
        Self::admits(grounds, workspace, said, Asks::Afresh).await
    }

    /// The same, of an epic that starts here: it runs in the worker its flow was asked in, where
    /// it runs in the workspace. What the flow prints as it is loaded is in `printed`, whether or
    /// not this is refused.
    pub async fn starting(
        grounds: Grounds,
        workspace: &Path,
        said: Map<String, Value>,
        printed: &Arc<Printed>,
    ) -> Result<Self, Failure> {
        Self::admits(grounds, workspace, said, Asks::Stays(printed)).await
    }

    async fn admits(
        grounds: Grounds,
        workspace: &Path,
        said: Map<String, Value>,
        asks: Asks<'_>,
    ) -> Result<Self, Failure> {
        let named = said
            .get("flow")
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_owned();
        // Read on the machine of the flow_env given, where that is there before it is opened; else
        // on this one.
        let given_env = said.get("flow_env").and_then(Value::as_str);
        let given_env = given_env.filter(|one| !one.trim().is_empty());
        let on = match (given_env, &grounds.loads) {
            (Some(given), Some(_)) => reading::reach(&grounds.places, workspace, Some(given)).await,
            _ => Ok(reading::Reach::Here {
                from: workspace.to_owned(),
            }),
        };
        let on = on.map_err(turned_down)?;
        let (machine, from) = match on.machine() {
            Some(machine) => (machine, on.from().to_owned()),
            None => (Machine::Here, workspace.to_owned()),
        };
        let found = grounds.flows.find(&from, &named, &machine, None).await;
        let found = match found {
            Ok(found) => found,
            Err(why) => {
                on.close().await;
                return Err(turned_down(why));
            }
        };
        let params = object(said.get("params"));
        let declares = match (on.far(), &grounds.loads) {
            (Some(far), Some(loads)) => loads(workspace, Some(far)),
            _ => grounds.declares.clone(),
        };
        let asked = match asks {
            Asks::Stays(printed) if on.far().is_none() => {
                declares.stays(&found, params, printed).await
            }
            _ => declares.both(&found, params).await.map(|both| (both, None)),
        };
        on.close().await;
        let ((spec, params), ready) = asked.map_err(turned_down)?;
        let settings = Settings::read(&grounds.places);
        let machines = Machines::of(&settings.held);
        // Read once: a nous written meanwhile is the next run's.
        let book = grounds.books.read()?;
        let binding = Binding {
            workspace,
            named: &named,
            spec: &spec,
            drivers: &*grounds.drivers,
            book: &*book,
            accounts: &*grounds.accounts,
            machines: &machines,
        };
        let given = object(said.get("envs"));
        let (flow_env, mut others) = binding.flow_env(said.get("flow_env"), &given)?;
        let beside: Vec<EnvSpec> = flow_env.iter().chain(&others).cloned().collect();
        let agents = binding.agents(&object(said.get("agents"))).await?;
        let (envs, more) = binding.envs(&given)?;
        others.extend(more);
        let ready = ready.filter(|_| flow_env.is_none());
        let params = params.map_err(turned_down)?;
        let asked = match said.get("budget") {
            Some(Value::Object(said)) => budget::read(said)
                .map_err(|why| refused(format!("the budget is invalid: {why}")))?,
            _ => {
                let shown = plain(&named);
                return Err(refused(format!(
                    "{shown} requires a budget: specify with -p \
                     budget.cost=...,budget.duration=...,budget.output_tokens=..."
                )));
            }
        };
        let strict = settings.strict(&asked)?;
        let (picked, left) = {
            let (places, workspace) = (grounds.places.clone(), workspace.to_owned());
            let flows = [spec.r#ref.clone(), named.clone()];
            let (resumable, asked) = (spec.resumable, asked.budget);
            let resume = said.get("resume").cloned();
            let picking = tokio::task::spawn_blocking(move || {
                let by = By {
                    places: &places,
                    workspace: &workspace,
                    flows: &flows,
                };
                let picked = picks(by, resumable, resume.as_ref())?;
                let cap = Cap::new(asked, strict.level);
                let left = picked.as_ref().map_or(Ok(asked), |one| left(&cap, one))?;
                Ok::<_, Failure>((picked, left))
            });
            picking.await.map_err(|why| refused(why.to_string()))??
        };
        let targets: Option<Vec<String>> =
            said.get("backup").and_then(Value::as_array).map(|all| {
                let names = all.iter().filter_map(Value::as_str);
                names.map(str::to_owned).collect()
            });
        let backup = backup(&settings.held, targets.as_deref())?;

        let there = grounds.drivers.envs();
        let checks = &*grounds.checks;
        let reach = reach(workspace, &spec, &envs, &beside, &there, &machines, checks).await;
        let mut own = Vec::new();
        for (_, role, agent) in labelled(&agents, &spec) {
            let check = Check {
                role: agent.role.clone(),
                at: turn(agent),
                strictness: strict.level,
                permission: permission(&role.permission),
                reach: reach.of(&agent.harness),
                probe: false,
            };
            own.push(grounds.checks.agent(check).await.map_err(turned_down)?);
        }
        let pooled = |name: &str| spec.pools.iter().any(|one| one.name == name);
        let single: Vec<EnvSpec> = envs
            .iter()
            .filter(|one| !pooled(&one.role))
            .cloned()
            .collect();
        let settings_toml = grounds.places.settings_toml();
        openable(&single, &there, &machines, &settings_toml.to_string_lossy())?;
        Ok(Self {
            grounds,
            workspace: workspace.to_owned(),
            said,
            named,
            found,
            spec,
            book,
            flow_env,
            agents,
            envs,
            others,
            params,
            ready,
            asked,
            left,
            strict,
            picked,
            backup,
            reach,
            own,
            routes: OnceCell::new(),
            unheld: OnceCell::new(),
            prices: Arc::default(),
            pricing: Mutex::default(),
        })
    }

    /// Everywhere a turn of the run's agents may be taken, asked once.
    async fn routes(&self) -> Result<&Routes, Failure> {
        let asked = self.routes.get_or_try_init(|| async {
            let mut all = Routes::default();
            let own = self.own.iter();
            let roots = labelled(&self.agents, &self.spec).map(|(_, _, agent)| agent.root());
            let roots: Vec<String> = roots.collect();
            let reached = self.book.routes(&roots).await;
            let each = labelled(&self.agents, &self.spec).zip(own).zip(reached);
            for (((label, role, agent), own), reached) in each {
                let check = Check {
                    role: agent.role.clone(),
                    at: Turn::default(),
                    strictness: self.strict.level,
                    permission: permission(&role.permission),
                    reach: self.reach.of(&agent.harness),
                    probe: false,
                };
                let checks = &*self.grounds.checks;
                let read = async { all.add(&label, agent, own, check, reached?, checks).await };
                read.await
                    .map_err(|why: Failure| self.of(&label, &why.message))?;
            }
            Ok(all)
        });
        asked.await
    }

    /// What would hold each agent at each place it may take a turn, as `flows.check` answers it.
    pub async fn holders(&self) -> Result<Map<String, Value>, Failure> {
        Ok(self.routes().await?.holders())
    }

    fn of(&self, label: &str, why: &str) -> Failure {
        refused(format!("{}: {}: {why}", plain(&self.named), quoted(label)))
    }

    /// Refuses a run an agent role of which could be held to its permission nowhere it works.
    /// Without `probing`, this machine is not asked what it can fence: only what the harness
    /// itself turns down is told.
    pub async fn unheld(&self, probing: bool) -> Result<(), Failure> {
        let said = if probing {
            let asked = self.unheld.get_or_try_init(|| self.asks_holding());
            asked.await?.clone()
        } else {
            let own = labelled(&self.agents, &self.spec).zip(&self.own);
            self.unholding(own.map(|((label, ..), own)| (label, own.unheld.clone())))
        };
        if said.is_empty() {
            Ok(())
        } else {
            Err(refused(said))
        }
    }

    fn unholding(&self, all: impl Iterator<Item = (String, String)>) -> String {
        let said = all.filter(|(_, why)| !why.is_empty());
        let said = said.map(|(label, why)| self.of(&label, &why).message);
        said.collect::<Vec<_>>().join("; ")
    }

    async fn asks_holding(&self) -> Result<String, Failure> {
        let mut said = Vec::new();
        for (label, role, agent) in labelled(&self.agents, &self.spec) {
            let check = Check {
                role: agent.role.clone(),
                at: turn(agent),
                strictness: self.strict.level,
                permission: permission(&role.permission),
                reach: self.reach.of(&agent.harness),
                probe: true,
            };
            let told = self.grounds.checks.agent(check).await;
            said.push((label, told.map_err(turned_down)?.unheld));
        }
        Ok(self.unholding(said.into_iter()))
    }

    /// The price list, as this run read it as it started: brought up to date first, which only a
    /// run held to a cost waits for.
    async fn listing(&self) -> Result<Arc<dyn Prices>, Failure> {
        let _one = self.pricing.lock().await;
        if let Some(read) = self.prices.get() {
            return Ok(read.clone());
        }
        if self.asked.capped().is_some() {
            self.grounds.listings.ready().await;
        } else {
            self.grounds.listings.refresh();
        }
        let read = self.grounds.listings.read().map_err(turned_down)?;
        Ok(self.prices.get_or_init(|| read).clone())
    }

    /// Which limit nothing the run drives can hold, in words, or "": refused under strict cost
    /// caps. Without `fetching`, it is of the price list as it is kept, and reaches no machine.
    pub async fn unreadable(&self, fetching: bool) -> Result<String, Failure> {
        let listings = &self.grounds.listings;
        let listing = if fetching {
            self.listing().await?
        } else {
            listings.read().map_err(turned_down)?
        };
        let Some(cost) = self.asked.capped() else {
            return Ok(String::new());
        };
        let routes = self.routes().await?;
        // A start reads another list than this one: only what no list changes is refused of it.
        let stale = self.strict.on() && !fetching && listings.due();
        let said = routes.uncapped(&*listing, cost, self.strict.level, stale)?;
        match (said.refuses, self.strict.on()) {
            (true, true) => Err(refused(said.why)),
            _ => Ok(said.why),
        }
    }

    /// Refuses the run, as it is to start, where it could not be held to what it was given.
    pub async fn admit(&self) -> Result<(), Failure> {
        self.unheld(true).await?;
        if self.strict.on() {
            self.unreadable(true).await?;
        }
        Ok(())
    }

    /// What `flows.check` answers of it, but for `declared`: nothing is started, no other machine
    /// is reached, and this one is not asked what it can fence.
    pub async fn check(&self) -> Result<Map<String, Value>, Failure> {
        let holders = self.holders().await?;
        let held = self.unheld(false).await;
        held.map_err(|why| why.with("holders", json!(holders)))?;
        let unreadable = self.unreadable(false).await?;
        let names = labelled(&self.agents, &self.spec)
            .map(|(label, ..)| (label, json!(crate::harness::codename())));
        let said = json!({
            "flow": self.named,
            "ref": self.spec.r#ref,
            "names": names.collect::<Map<_, _>>(),
            "budget": self.said_budget(),
            "backup": self.backup,
            "unreadable": unreadable,
            "strict_cost_caps": self.strict.to_json(),
            "holders": holders,
        });
        Ok(object(Some(&said)))
    }

    /// What it declares.
    pub fn declared(&self) -> (&Found, &FlowSpec) {
        (&self.found, &self.spec)
    }

    fn said_budget(&self) -> Value {
        Asked {
            budget: self.left,
            graces: self.asked.graces,
        }
        .to_json()
    }

    /// What is to run, as it is handed to what runs it. `task` is what it is to do, and `attempt`
    /// what this start is called. What its flow `printed` as it was loaded here is told already.
    pub fn launch(&self, task: &str, attempt: &str, ai: bool, printed: Vec<String>) -> Launch {
        let flagged = |name: &str| self.said.get(name) == Some(&Value::Bool(true));
        let given = |name: &str| self.said.get(name).cloned();
        let open = |out: bool| {
            let all = self
                .spec
                .agents
                .iter()
                .filter(move |one| one.outworlder == out);
            all.map(|one| one.name.clone()).collect::<Vec<_>>()
        };
        let resume = match self.said.get("resume") {
            Some(Value::String(said)) => said.clone(),
            Some(Value::Bool(true)) => "True".to_owned(),
            _ => String::new(),
        };
        let about = json!({
            "ref": self.spec.r#ref,
            "attempt": attempt,
            "roles": open(false),
            "outworlders": open(true),
            "agents": given("agents").unwrap_or_else(|| json!({})),
            "envs": given("envs").unwrap_or_else(|| json!({})),
            "params": given("params").filter(Value::is_object).unwrap_or_else(|| json!({})),
            "profile_flow": flagged("profile_flow"),
            "profile_environment": flagged("profile_environment"),
            "backup": self.backup,
            "resume": resume,
            "fetched": self.found.pinned.iter().map(|one| one.fetched.said()).collect::<Vec<_>>(),
        });
        let spelled = |one: &dyn Fn(&super::specs::AgentSpec) -> String| {
            let all = self.agents.iter();
            let read = all.map(|(name, all)| (name.clone(), all.iter().map(one).collect()));
            read.collect::<Vec<(String, Vec<String>)>>()
        };
        let mut others: Vec<(String, Vec<String>)> = Vec::new();
        for one in &self.others {
            match others.last_mut().filter(|held| held.0 == one.role) {
                Some(held) => held.1.push(one.place()),
                None => others.push((one.role.clone(), vec![one.place()])),
            }
        }
        Launch {
            workspace: self.workspace.clone(),
            // As it was given: what it is found as may be another way to say it.
            flow: Found {
                named: self.named.clone(),
                ..self.found.clone()
            },
            spec: self.spec.clone(),
            task: task.to_owned(),
            attempt: attempt.to_owned(),
            params: object(self.said.get("params")),
            agents: spelled(&super::specs::AgentSpec::root),
            envs: self
                .envs
                .iter()
                .map(|one| (one.role.clone(), one.place()))
                .collect(),
            flow_env: self.flow_env.as_ref().map(EnvSpec::place),
            budget: self.left,
            strictly_capped: self.strict.on(),
            profile_flow: flagged("profile_flow"),
            profile_environment: flagged("profile_environment"),
            backup: self.backup.clone(),
            resume: self.picked.clone(),
            admitted: Admitted {
                cap: Cap::new(self.asked.budget, self.strict.level),
                budgets: [self.asked.to_json(), self.said_budget()],
                params: self.params.clone(),
                ready: self.ready.clone(),
                printed: Some(printed.into()),
                ai,
                concrete: spelled(&super::specs::AgentSpec::concrete),
                others,
                about: object(Some(&about)),
                nous: Some(self.book.clone()),
                prices: self.prices.clone(),
            },
        }
    }
}

/// Where the first turn of an agent is taken.
pub(super) fn turn(agent: &super::specs::AgentSpec) -> Turn {
    Turn {
        nous: super::specs::nous(
            &agent.harness.cli,
            &agent.provider,
            &agent.model,
            &agent.effort,
        ),
        harness: agent.harness.cli.clone(),
        provider: agent.provider.clone(),
        model: agent.model.clone(),
        effort: agent.effort.clone(),
    }
}

/// The code a start is refused with, for the one a part gave: what stands in its way is a conflict
/// with how things are, whoever found it, unless it is not there for now or went wrong here.
pub fn conflict(code: i64) -> i64 {
    if (400..500).contains(&code) {
        409
    } else {
        code
    }
}

/// What `flows.check` refuses an epic with, for what a start of it was refused with: what cannot
/// be read now is said as such, and the rest as a value to correct.
fn checked(why: Failure) -> RpcError {
    let mut why = RpcError::from(why);
    let unread = why.code == 503
        && why
            .data
            .as_ref()
            .is_some_and(|data| data["unreadable"] == json!(true));
    if !unread && why.code != RpcError::unfinished("").code {
        why.code = 400;
    }
    why
}

/// Checks an epic as `flows.check` does: answers what that says of it, and the epic it checked.
/// `backup`, `agents` and `envs` are of the shapes `epic.start` takes them in.
pub async fn check(
    grounds: &Grounds,
    workspace: &Path,
    said: &Map<String, Value>,
) -> Result<(Map<String, Value>, Admission), RpcError> {
    let admits = check_awake(grounds, workspace, said);
    beside(admits, grounds.wakes(said, true)).await
}

/// The same, where the drivers it is to ask were woken already.
pub async fn check_awake(
    grounds: &Grounds,
    workspace: &Path,
    said: &Map<String, Value>,
) -> Result<(Map<String, Value>, Admission), RpcError> {
    let admits = async {
        let admission = Admission::new(grounds.clone(), workspace, said.clone()).await?;
        Ok((admission.check().await?, admission))
    };
    admits.await.map_err(checked)
}

/// Admits an epic that starts here: refused as a check of it is, and then for what only a start
/// asks. It reaches no environment, and writes nothing down. What the flow prints as it is loaded
/// is in `printed`, whether or not this is refused.
pub async fn admits(
    grounds: &Grounds,
    workspace: &Path,
    said: &Map<String, Value>,
    printed: &Arc<Printed>,
) -> Result<Admission, Failure> {
    let checks = async {
        let admission =
            Admission::starting(grounds.clone(), workspace, said.clone(), printed).await?;
        admission.check().await?;
        Ok(admission)
    };
    let admission = checks.await.map_err(|why: Failure| Failure {
        code: Some(conflict(checked(why.clone()).code)),
        ..why
    })?;
    admission.admit().await?;
    Ok(admission)
}

//! `call.begin`: what a call is given held against what its flow declares, found in the journal,
//! written down and handed over.

use std::sync::{Arc, Mutex};

use crate::wire::flow::{
    AgentRole, CallBeginParams, CallBeginResult, EnvRole, ErrorKind, Given, GivenAgent, Handed,
    HandedAgent, PoolRole,
};
use crate::wire::pyjson::quoted;
use tokio::sync::{Notify, OnceCell};

use super::budget;
use super::epic::{Agent, Epic, Outside};
use super::failing::failure;
use super::held::View;
use super::mixins;
use super::pools::{Pool, PoolView};
use super::roles::{self, Grant, agent_fills, env_fills, meets, outworlder_fills, serves, shown};
use super::sessions::Line;
use super::skills::{Brought, brought, carried};
use super::tree::{Call, DEPTH, Flow, Live, Writes};
use crate::plugins::is_of_a_machine;
use crate::seam::Failure;
use crate::seam::agent::AgentDriver;
use crate::session::lock;

/// What fills an agent role, before there is a call to hand it to.
enum Filled {
    Agent {
        label: String,
        driver: Arc<dyn AgentDriver>,
        grant: Arc<Grant>,
        brought: Arc<Brought>,
    },
    Outside {
        label: String,
        asked_as: String,
    },
}

enum Filling {
    One(Filled),
    Many(Vec<Filled>),
}

/// The skills of one role of one flow, brought once for all its calls.
pub type Bringing = Arc<OnceCell<Result<Arc<Brought>, Failure>>>;

impl Epic {
    pub async fn begins(&self, said: CallBeginParams) -> Result<CallBeginResult, Failure> {
        let parent = self.call(&said.parent)?;
        let spec = &said.flow;
        let canonical = &spec.r#ref;
        parent.goes_on_for(canonical)?;
        let depth = parent.depth + 1;
        if depth > DEPTH {
            let why =
                format!("{canonical}: flows are called {depth} deep, and {DEPTH} is the most");
            return Err(failure(ErrorKind::FlowDepthExceeded, why));
        }
        let own = said.budget.as_ref().map(budget::read).transpose()?;

        let flow_env = match &said.flow_env {
            Some(id) => Some(self.env(id)?.view.clone()),
            None => match (&parent.flow_env, &spec.flow_env) {
                (Some(above), _) => Some(above.clone()),
                (None, Some(_)) => Some(self.here()),
                (None, None) => None,
            },
        };
        if let (Some(role), Some(at)) = (&spec.flow_env, &flow_env) {
            serves(canonical, role, &*at.place.driver)?;
            // What a machine has too little of is said first, as it is of any role.
            meets(canonical, role, &*at.place.driver)?;
            self.serves_of_a_machine(canonical, role, at).await?;
        }
        let mut agents = Vec::new();
        for role in &spec.agents {
            let given = said.agents.get(&role.name);
            if let Some(filling) = self.fills(canonical, role, given)? {
                agents.push((role, filling));
            }
        }
        let mut envs = Vec::new();
        for role in &spec.envs {
            let given = said.envs.get(&role.name);
            if let Some(view) = self.places(canonical, role, given, flow_env.as_ref())? {
                self.serves_of_a_machine(canonical, role, &view).await?;
                envs.push((role.name.clone(), view));
            }
        }
        let mut pools = Vec::new();
        for role in &spec.pools {
            match said.pools.get(&role.name) {
                Some(id) => pools.push((role.clone(), self.draws(canonical, role, id)?)),
                None if role.required => {
                    return Err(roles::missing(canonical, "pool", &role.name));
                }
                None => {}
            }
        }
        let default = match &said.flow_env {
            Some(_) => flow_env.clone().unwrap_or_else(|| self.here()),
            None => self.env(&said.default_env)?.view.clone(),
        }
        .bare();
        for (role, filling) in &mut agents {
            if role.skills.is_empty() {
                continue;
            }
            let found = self.brings(&spec.at, canonical, role).await?;
            filling.brought(&found);
        }
        // The run may have ended while they were brought, and its journal with it.
        parent.goes_on_for(canonical)?;
        self.tells_of_files(canonical, spec.files.as_deref());

        let (journaled, resumed, kept) = self.journals(&parent, &said);
        let writes = match (self.record.get(), &parent.flow) {
            // The flow the epic is of writes into the epic's own.
            (_, None) | (None, _) => Writes::Around,
            (Some(_), Some(_)) => {
                let above = self.written_in(&parent);
                let files = spec.files.as_deref();
                let called =
                    above.map(|one| one.called(canonical, &said.task, spec.resumable, files));
                let called = called.transpose().map_err(|why| {
                    failure(ErrorKind::FlowRuntimeError, format!("{canonical}: {why}"))
                })?;
                called.map_or(Writes::Around, Writes::Own)
            }
        };
        let since = self.parts.clock.now();
        let until = own.and_then(|one| one.duration);
        let until = until.map(|one| budget::ends(since, one.most));
        let sooner = until.filter(|one| parent.deadline.is_none_or(|above| *one < above));
        let call = Arc::new(Call {
            number: self.number(),
            parent: Some(parent.clone()),
            flow: Some(Flow::of(spec)),
            depth,
            own,
            since,
            began: crate::seam::run::mono(),
            deadline: sooner.or(parent.deadline),
            flow_env,
            journaled,
            resumed,
            writes: Mutex::new(writes),
            live: Mutex::new(Live::new()),
            moved: Notify::new(),
        });
        parent.asks_more();
        lock(&parent.live).going += 1;
        lock(&self.calls).insert(call.number, call.clone());
        lock(&self.going).insert(call.number, call.clone());
        if sooner.is_some() {
            self.arms(&call);
        }
        self.changed();
        Ok(CallBeginResult {
            call: format!("c{}", call.number),
            resumed,
            state: spec.resumable.then(|| kept.into_iter().collect()),
            agents: agents
                .into_iter()
                .map(|(role, one)| (role.name.clone(), self.hands_filled(one, &call)))
                .collect(),
            envs: envs
                .into_iter()
                .map(|(name, view)| (name, self.hands_env(&view, &call)))
                .collect(),
            pools: pools
                .into_iter()
                .map(|(role, pool)| {
                    (
                        role.name.clone(),
                        self.hands_pool(PoolView::new(pool, role, &call)),
                    )
                })
                .collect(),
            default_env: self.hands_env(&default, &call),
        })
    }

    /// Refuses an environment whose driver does not serve a machine mixin a role declares, which
    /// its package says of it.
    async fn serves_of_a_machine(
        &self,
        canonical: &str,
        role: &EnvRole,
        at: &View,
    ) -> Result<(), Failure> {
        if !role.capabilities.iter().any(|one| is_of_a_machine(one)) {
            return Ok(());
        }
        let driver = &*at.place.driver;
        let package = self.installed.serves(driver.driver()).await;
        package.map_or(Ok(()), |package| {
            roles::serves_of_a_machine(canonical, role, driver, &package)
        })
    }

    /// What fills an agent role with what a caller gave for it; None for an optional role it
    /// left out.
    fn fills(
        &self,
        canonical: &str,
        role: &AgentRole,
        given: Option<&GivenAgent>,
    ) -> Result<Option<Filling>, Failure> {
        let missing = || Err(roles::missing(canonical, "agent", &role.name));
        let name = quoted(&role.name);
        if role.multiple {
            let all = match given {
                None if role.required => return missing(),
                None => return Ok(None),
                Some(GivenAgent::Many(all)) => all,
                Some(GivenAgent::One(one)) => {
                    let one = self.shows(one);
                    let why =
                        format!("{canonical}: {name} expects a sequence of agents, not {one}");
                    return Err(failure(ErrorKind::RequirementError, why));
                }
            };
            if all.is_empty() && role.required {
                return missing();
            }
            let filled = all.iter().enumerate().map(|(at, one)| {
                let label = format!("{}[{at}]", role.name);
                self.fills_one(canonical, role, one, label)
            });
            return Ok(Some(Filling::Many(filled.collect::<Result<_, _>>()?)));
        }
        match given {
            None if role.outworlder => Ok(Some(Filling::One(Filled::Outside {
                label: role.name.clone(),
                asked_as: role.name.clone(),
            }))),
            None if role.required => missing(),
            None => Ok(None),
            Some(GivenAgent::One(one)) => {
                let filled = self.fills_one(canonical, role, one, role.name.clone())?;
                Ok(Some(Filling::One(filled)))
            }
            Some(GivenAgent::Many(all)) => {
                let all: Vec<String> = all.iter().map(|one| self.shows(one)).collect();
                Err(not_handed(
                    canonical,
                    &name,
                    &format!("[{}]", all.join(", ")),
                    "an agent",
                ))
            }
        }
    }

    fn fills_one(
        &self,
        canonical: &str,
        role: &AgentRole,
        given: &Given,
        label: String,
    ) -> Result<Filled, Failure> {
        if let Given::Id(id) = given {
            if let Ok(agent) = self.agent(id) {
                let shown = shown(&agent.role, &*agent.driver);
                let held = (shown.as_str(), &*agent.driver, &*agent.grant);
                let grant = agent_fills(canonical, role, held)?;
                return Ok(Filled::Agent {
                    label,
                    driver: agent.driver.clone(),
                    grant: self.grants.kept(grant),
                    brought: Arc::default(),
                });
            }
            let Ok(outside) = self.outside(id) else {
                let shown = self.shows(given);
                return Err(not_handed(
                    canonical,
                    &quoted(&role.name),
                    &shown,
                    "an agent",
                ));
            };
            outworlder_fills(canonical, role)?;
            return Ok(Filled::Outside {
                label,
                asked_as: outside.asked_as.clone(),
            });
        }
        // One of the worker's own, which is asked nothing here.
        outworlder_fills(canonical, role)?;
        Ok(Filled::Outside {
            label,
            asked_as: String::new(),
        })
    }

    fn shows(&self, given: &Given) -> String {
        match given {
            Given::Made { .. } => "<outworlder>".to_owned(),
            Given::Id(id) => {
                if let Ok(agent) = self.agent(id) {
                    shown(&agent.role, &*agent.driver)
                } else if let Ok(outside) = self.outside(id) {
                    format!("<outworlder {}>", outside.role)
                } else {
                    quoted(id)
                }
            }
        }
    }

    /// Where an environment role works, with what it is granted there.
    pub(super) fn places(
        &self,
        canonical: &str,
        role: &EnvRole,
        given: Option<&String>,
        flow_env: Option<&View>,
    ) -> Result<Option<View>, Failure> {
        let narrowed = |view: &View| {
            let granted = env_fills(canonical, role, &*view.place.driver, &view.granted)?;
            Ok(Some(View {
                granted: self.mixins.kept(granted),
                role: role.name.clone(),
                ..view.clone()
            }))
        };
        if let Some(id) = given {
            let Ok(env) = self.env(id) else {
                let name = quoted(&role.name);
                return Err(not_handed(canonical, &name, &quoted(id), "an environment"));
            };
            return narrowed(&env.view);
        }
        if !role.local {
            if role.required {
                return Err(roles::missing(canonical, "environment", &role.name));
            }
            return Ok(None);
        }
        let elsewhere = flow_env.filter(|one| !Arc::ptr_eq(&one.place, &self.up().workspace));
        let here = self.here();
        let at = elsewhere.unwrap_or(&here);
        if mixins::lacking(&mixins::declared(&role.capabilities), &at.granted).is_some() {
            // What it lacks is the machine's to say, not a grant's.
            serves(canonical, role, &*at.place.driver)?;
        }
        let view = narrowed(at)?;
        if let (None, Some(view)) = (elsewhere, &view) {
            lock(&self.held).names(&self.up().workspace, &role.name, &view.granted);
        }
        Ok(view)
    }

    fn draws(&self, canonical: &str, role: &PoolRole, id: &str) -> Result<Arc<Pool>, Failure> {
        let Ok(given) = self.pool(id) else {
            return Err(not_handed(
                canonical,
                &quoted(&role.name),
                &quoted(id),
                "a pool",
            ));
        };
        Ok(given.pool.clone())
    }

    /// Says, once for each, that the files of a flow named by a path are not those the last call
    /// of it found in the epic this one resumes: they are used as they are.
    fn tells_of_files(&self, canonical: &str, files: Option<&str>) {
        let (Some(files), Some(resumed)) = (files, &self.launch.resume) else {
            return;
        };
        let Some(before) = crate::epic::reading::files_of(resumed, canonical) else {
            return;
        };
        if before != files && lock(&self.changed).insert(canonical.to_owned()) {
            let (place, _) = canonical.rsplit_once(':').unwrap_or((canonical, ""));
            self.notices(&format!(
                "{place} changed since the epic this one resumes last ran it: it goes on with \
                 its files as they are now"
            ));
        }
    }

    /// The skills one role of a flow names, found or fetched once.
    async fn brings(
        &self,
        at: &str,
        canonical: &str,
        role: &AgentRole,
    ) -> Result<Arc<Brought>, Failure> {
        let key = (format!("{canonical}\0{at}"), role.name.clone());
        let bringing: Bringing = lock(&self.skills).entry(key).or_default().clone();
        let me = self.own();
        let (canonical, role) = (canonical.to_owned(), role.clone());
        let home = std::path::PathBuf::from(at);
        let at = at.to_owned();
        // Whoever asked first giving up does not have the next ask again.
        let brings = tokio::spawn(async move {
            let brings = bringing.get_or_init(|| async {
                let places = &me.installed.places;
                // A flow whose files are on another machine has its own skills read there.
                let home = match me.installed.far.get() {
                    Some(far) => {
                        let kept = places.machine.join("carried-skills");
                        carried(&canonical, &far.env, &at, &kept).await?
                    }
                    None => home,
                };
                let cache = places.machine.join("skills");
                brought(&canonical, &home, &role, &cache)
                    .await
                    .map(Arc::new)
            });
            brings.await.clone()
        });
        brings
            .await
            .unwrap_or_else(|why| Err(Failure::unanswered(&why)))
    }

    /// Finds a call in what the epic picked up holds, or writes a new one down: its number
    /// there, whether it was found, and the state it goes on with.
    fn journals(
        &self,
        parent: &Call,
        said: &CallBeginParams,
    ) -> (u64, bool, Vec<(String, String)>) {
        let Some(journal) = self.journal.get() else {
            return (0, false, Vec::new());
        };
        let digest = said.digest.as_deref().unwrap_or("");
        // Held until it is written down: the calls of one digest are read back in this order.
        let mut live = lock(&parent.live);
        let count = live.counts.entry(digest.to_owned()).or_default();
        let seq = *count;
        *count += 1;
        let past = self.loaded.past.as_ref();
        let kept = past.and_then(|past| {
            if parent.flow.is_none() {
                past.root.and_then(|root| past.call(root))
            } else if parent.resumed {
                past.claim(parent.journaled, digest, seq)
            } else {
                None
            }
        });
        if let Some(kept) = kept {
            let state = kept.state().into_iter();
            let state = state.map(|(key, value)| (key.to_owned(), value.to_owned()));
            return (kept.id, true, state.collect());
        }
        let id = self.journals_next();
        journal.call(id, parent.journaled, digest, seq, &said.flow.r#ref);
        (id, false, Vec::new())
    }

    fn hands_filled(&self, filling: Filling, call: &Arc<Call>) -> HandedAgent {
        let one = |filled| match filled {
            Filled::Outside { label, asked_as } if asked_as.is_empty() => {
                Handed::Outworlder(crate::wire::flow::OutworlderHandle {
                    outworlder: None,
                    role: label,
                    made: true,
                })
            }
            Filled::Outside { label, asked_as } => {
                Handed::Outworlder(self.hands_outside(Outside {
                    role: label,
                    asked_as,
                    call: call.clone(),
                }))
            }
            Filled::Agent {
                label,
                driver,
                grant,
                brought,
            } => {
                let agent = self.hands_agent(|id| Agent {
                    id,
                    role: label,
                    driver,
                    grant,
                    call: call.clone(),
                    line: Arc::new(Line::default()),
                    brought,
                });
                Handed::Agent(agent.handle())
            }
        };
        match filling {
            Filling::One(filled) => HandedAgent::One(one(filled)),
            Filling::Many(all) => HandedAgent::Many(all.into_iter().map(one).collect()),
        }
    }
}

impl Filling {
    fn brought(&mut self, found: &Arc<Brought>) {
        let all = match self {
            Self::One(one) => std::slice::from_mut(one),
            Self::Many(all) => all,
        };
        for one in all {
            if let Filled::Agent { brought, .. } = one {
                brought.clone_from(found);
            }
        }
    }
}

fn not_handed(canonical: &str, name: &str, given: &str, what: &str) -> Failure {
    let why =
        format!("{canonical}: {name} was given {given}, which is not {what} the run handed out");
    failure(ErrorKind::RequirementError, why)
}

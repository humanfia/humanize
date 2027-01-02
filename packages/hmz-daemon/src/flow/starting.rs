//! How an epic begins: its worker started, its record made, and its flow's first call handed what
//! its roles were filled with.

use std::path::Path;
use std::sync::Arc;

use crate::wire::flow::{
    ErrorKind, FlowParamsParams, FlowParamsResult, FlowRunParams, Given, GivenAgent, Members,
    WorkerCall, method,
};
use serde_json::{Map, Value, json};

use super::calls::away;
use super::declares::reads;
use super::epic::{Agent, above};
use super::failing::{answered, failure};
use super::held::{Place, View};
use super::journal::Journal;
use super::loading::refused;
use super::mixins;
use super::pools::{Pool, PoolView};
use super::ready::Reloads;
use super::remote::Far;
use super::roles::Grant;
use super::running::Flowing;
use super::sessions::Line;
use super::talk::Dispatch;
use super::worker::{Prints, Worker, unstarted};
use crate::epic::origin;
use crate::flow_ids::fetching::Fetched;
use crate::harness::spec::Spec;
use crate::seam::Failure;
use crate::seam::record::EpicBegins;
use crate::session::lock;

/// Where the files of an epic's flow are on its worker's machine: the directory of its package,
/// and of its checkout for one named by an id.
pub type Placed = (String, Option<String>);

impl Flowing {
    /// Starts the worker where the flow is to run, and answers where the flow's files are there.
    pub(super) async fn starts(&self) -> Result<(Worker, Placed), Failure> {
        let epic = &self.epic;
        let (flow, clock) = (&epic.launch.flow, epic.parts.clock.clone());
        let canonical = epic.canonical().to_owned();
        let told = epic.told.get().cloned();
        let prints = Arc::new(move |line: &str| {
            if let Some(told) = &told {
                told.printed(line);
            }
        });
        let dispatch: Arc<dyn Dispatch> = epic.clone();
        if let Some(pinned) = &flow.pinned {
            epic.notices(&pinned.fetched.notice());
        }
        let here = || (flow.at.to_string_lossy().into_owned(), flow.root());
        let ready = epic.launch.admitted.ready.as_ref();
        if let Some(ready) = ready.filter(|_| epic.launch.flow_env.is_none())
            && let Some(kept) = ready.taken().await
        {
            let _ = epic.talk.set(kept.talk.clone());
            return Ok((kept.serves(dispatch, prints), here()));
        }
        let mut prints: Prints = prints;
        if let Some(printed) = &epic.launch.admitted.printed {
            let reloads = Reloads::new(printed, prints.clone());
            let _ = self.reloads.set(reloads.clone());
            prints = Arc::new(move |line| reloads.prints(line));
        }
        let with = (epic.talk().clone(), dispatch);
        let workers = &*self.workers;
        let elsewhere = epic.up().flow_env.as_ref();
        let elsewhere = elsewhere.filter(|one| one.placement().spot.anchor.is_some());
        let Some(env) = elsewhere else {
            let own = epic.up().flow_env.as_ref();
            let own = own.map(|one| Path::new(one.workdir()));
            let at = own.unwrap_or(&epic.launch.workspace);
            let places = (&epic.installed.places, clock);
            // What its flow depends on may be installed first, which a stop waits for no more than
            // it does for that of another machine.
            let worker = tokio::select! {
                biased;
                worker = Worker::here(flow, Some(at), places, with, prints, workers) => worker?,
                () = epic.stopping.cancelled() => {
                    return Err(failure(ErrorKind::FlowCancelled, "The run was told to stop."));
                }
            };
            return Ok((worker, here()));
        };
        let controller = self.controller.clone().ok_or_else(|| {
            unstarted(format!(
                "{canonical}: its flow_env is another machine, and there is no coganchor \
                 controller to start its worker there"
            ))
        })?;
        let far = Far::new(env.clone(), epic.stopping.clone());
        let _ = epic.installed.far.set(far.clone());
        let at = epic.installed.puts(flow).await;
        for one in epic.installed.fetched_there() {
            epic.notices(&one.notice());
        }
        let at = at.map_err(|why| match why.kind.as_str() {
            // A path that is not there is one the flow is not found at, as the epic ends.
            "FlowNotFound" => why,
            _ => unstarted(why),
        })?;
        let by = (controller, clock);
        let worker = Worker::far(&far, (flow, &at.0), by, with, prints, workers).await?;
        Ok((worker, at))
    }

    /// The params as the flow's own model writes them, which its record says.
    pub(super) async fn params(&self, at: &Placed) -> Result<Map<String, Value>, Failure> {
        let call = FlowParamsParams {
            at: at.0.clone(),
            entry: self.epic.launch.flow.entry.clone(),
            place: self.epic.launch.flow.id_place(),
            root: at.1.clone(),
            params: self.epic.launch.params.clone(),
        };
        let said = self.epic.talk().asks(WorkerCall::FlowParams(call)).await;
        let said = said.map_err(|why| refused(answered(why)))?;
        let said: FlowParamsResult = reads(method::FLOW_PARAMS, said)?;
        Ok(said.params)
    }

    fn begins(&self, params: Map<String, Value>) -> EpicBegins {
        let (launch, loaded) = (&self.epic.launch, &self.epic.loaded);
        let (up, admitted) = (self.epic.up(), &launch.admitted);
        let agents = loaded.agents.iter().flat_map(|(role, drivers)| {
            let many = self.is_many(role);
            let concrete = admitted.concrete.iter().find(|one| one.0 == *role);
            drivers.iter().enumerate().map(move |(at, one)| {
                // Where its first turn is taken, whatever virtual nous it is named by.
                let starts = concrete.and_then(|all| all.1.get(at));
                let starts = starts.and_then(|said| Spec::read(said, &|_| Ok(true)).ok());
                let starts = starts.unwrap_or_else(|| Spec {
                    harness: one.cli().to_owned(),
                    provider: one.provider().to_owned(),
                    model: one.model().to_owned(),
                    effort: one.effort().to_owned(),
                });
                let said = starts.recorded(&labeled(role, at, many), one.name());
                json!({
                    "agent": said.role,
                    "backend": said.backend,
                    "model": said.model,
                    "effort": said.effort,
                    "provider": said.provider,
                    "name": said.name,
                })
            })
        });
        let used = launch.envs.iter().map(|(role, given)| {
            let opened = up.used.iter().find(|one| one.0 == *role);
            let used = opened.map_or(given, |one| &one.1);
            format!("{role}={used}")
        });
        let envs = launch.envs.iter();
        // As it was asked for: what its line spent before it is said beside it.
        let asked = &launch.admitted.cap.budget;
        let mut budget = launch.admitted.budgets[0].clone();
        budget["duration"] = json!(asked.duration.map(|one| one.most));
        EpicBegins {
            flow: launch.flow.named.clone(),
            task: launch.task.clone(),
            workspace: launch.workspace.clone(),
            git_ref: launch.spec.r#ref.clone(),
            attempt: launch.attempt.clone(),
            agents: agents.collect(),
            envs: envs
                .map(|(role, given)| format!("{role}={given}"))
                .collect(),
            used: Some(used.collect()),
            params: Value::Object(params),
            budget: Some(budget),
            resumable: launch.spec.resumable,
            profile_flow: launch.profile_flow,
            profile_environment: launch.profile_environment,
            backup: launch.backup.clone(),
            ai: admitted.ai,
            resumes: launch.resume.clone(),
            cap: launch.admitted.cap.clone(),
            commits: launch
                .flow
                .pinned
                .iter()
                .map(|one| committed(&one.fetched))
                .collect(),
            files: launch.spec.files.clone(),
        }
    }

    pub(super) fn is_many(&self, role: &str) -> bool {
        let mut roles = self.epic.launch.spec.agents.iter();
        roles.any(|one| one.name == role && one.multiple)
    }

    /// Puts the record in place, and what the epic keeps of its progress in it.
    pub(super) async fn records(&self, params: Map<String, Value>) -> Result<(), Failure> {
        let epic = &self.epic;
        let (begins, me) = (self.begins(params), epic.clone());
        // It waits on the disk, and for an epic picked up on `git`.
        let made = away(move || -> Result<(), Failure> {
            let record = me.parts.records.epic(begins).map_err(refused)?;
            let _ = me.record.set(record.clone());
            // While those it goes on from are there to say it.
            let _ = me.origin.set(origin(record.path()));
            if me.launch.spec.resumable {
                let journal = Journal::open(record.path(), me.loaded.past.as_ref());
                let journal = journal.map_err(|why| {
                    let why = format!("The journal of the epic cannot be made: {why}");
                    failure(ErrorKind::FlowRuntimeError, why)
                })?;
                let _ = me.journal.set(journal);
            }
            Ok(())
        });
        made.await??;
        let _ = epic.root.set(above(epic));
        let root = epic.root.get().expect("just set").clone();
        lock(&epic.calls).insert(0, root);
        Ok(())
    }

    /// What `flow.run` is told: what the epic's roles are filled with, handed to its own call.
    pub(super) fn hands(&self, (at, checkout): Placed) -> FlowRunParams {
        let epic = &self.epic;
        let (launch, loaded, up) = (&epic.launch, &epic.loaded, epic.up());
        let root = epic.root.get().expect("begun").clone();
        let agents = loaded.agents.iter().filter_map(|(role, drivers)| {
            let declared = launch.spec.agents.iter().find(|one| one.name == *role)?;
            let ids = drivers.iter().enumerate().map(|(at, driver)| {
                let agent = epic.hands_agent(|id| Agent {
                    id,
                    role: labeled(role, at, declared.multiple),
                    driver: driver.clone(),
                    grant: Arc::new(Grant::of(declared)),
                    call: root.clone(),
                    line: Arc::new(Line::default()),
                    brought: Arc::default(),
                });
                Given::Id(agent.id.clone())
            });
            let mut ids: Vec<Given> = ids.collect();
            let given = if declared.multiple {
                GivenAgent::Many(ids)
            } else {
                GivenAgent::One(ids.pop()?)
            };
            Some((role.clone(), given))
        });
        let agents = agents.collect();
        let mut roots = Vec::new();
        let envs = up.envs.iter().filter_map(|(role, driver)| {
            let declared = launch.spec.envs.iter().find(|one| one.name == *role)?;
            let place = Place::new(epic.number(), driver.clone());
            let view = View {
                chain: place.root_chain(),
                place,
                granted: Arc::new(mixins::declared(&declared.capabilities)),
                role: role.clone(),
            };
            lock(&epic.held).hands(role, driver);
            let env = epic.hands_env(&view, &root).env;
            roots.push((view, true));
            Some((role.clone(), env))
        });
        let envs: Members<_> = envs.collect();
        let pools = launch.spec.pools.iter().filter_map(|declared| {
            let given = launch.envs.iter().find(|one| one.0 == declared.name)?;
            let mut on = vec![given.1.clone()];
            on.extend(launch.others(&declared.name).map(str::to_owned));
            let pool = Pool::new(declared.clone(), on);
            let view = PoolView::new(pool, declared.clone(), &root);
            Some((declared.name.clone(), epic.hands_pool(view).pool))
        });
        let pools = pools.collect();
        let flow_env = up.flow_env.as_ref().map(|driver| {
            let place = if Arc::ptr_eq(driver, &up.workspace.driver) {
                up.workspace.clone()
            } else {
                Place::new(epic.number(), driver.clone())
            };
            View {
                chain: place.root_chain(),
                granted: Arc::new(mixins::declared(
                    &driver.capabilities().into_iter().collect::<Vec<_>>(),
                )),
                place,
                role: String::new(),
            }
        });
        // Named from the start, which the flow's own call is a while after: what is refused of a
        // role is refused there.
        let mut here = None;
        let left = launch.spec.envs.iter();
        for role in left.filter(|one| one.local && envs.get(&one.name).is_none()) {
            let placed = epic.places(epic.canonical(), role, None, flow_env.as_ref());
            if let Ok(Some(view)) = placed {
                lock(&epic.held).hands(&role.name, &view.place.driver);
                if Arc::ptr_eq(&view.place, &up.workspace) {
                    here.get_or_insert((view, true));
                } else {
                    roots.push((view, true));
                }
            }
        }
        roots.push(here.unwrap_or_else(|| {
            let mut view = epic.here();
            "workspace".clone_into(&mut view.role);
            (view, false)
        }));
        epic.lists(&roots);
        let default = flow_env.clone().unwrap_or_else(|| epic.here()).bare();
        FlowRunParams {
            at,
            entry: launch.flow.entry.clone(),
            place: launch.flow.id_place(),
            root: checkout,
            call: "c0".to_owned(),
            attempt: launch.attempt.clone(),
            task: launch.task.clone(),
            params: launch.params.clone(),
            agents,
            envs,
            pools,
            flow_env: flow_env.map(|view| epic.hands_env(&view, &root).env),
            default_env: epic.hands_env(&default, &root).env,
            profile: launch.profile_flow,
        }
    }
}

/// What an agent of a role is called: with its place, where the role takes several.
pub fn labeled(role: &str, at: usize, many: bool) -> String {
    if many {
        format!("{role}[{at}]")
    } else {
        role.to_owned()
    }
}

/// What the record of an epic says of a repository it fetched a flow of.
fn committed(fetched: &Fetched) -> Value {
    let id = &fetched.id;
    json!({
        "repository": format!("{}/{}", id.host, id.repository),
        "version": id.version,
        "commit": fetched.commit,
    })
}

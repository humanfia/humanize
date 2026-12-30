//! The environments an epic runs with, brought up once it runs: that may take as long as a queue
//! or a download does, and a stop is to reach it.

use std::sync::Arc;

use crate::wire::flow::EnvRole;
use crate::wire::pyjson::quoted;
use futures_util::future::try_join_all;

use super::epic::Epic;
use super::held::Place;
use super::roles::{meets, serves};
use crate::plugins::left_to_the_flow;
use crate::seam::Failure;
use crate::seam::env::EnvDriver;
use crate::session::lock;

/// Whether a machine cannot hold an environment, where another might: it cannot be reached, has
/// not the directory, or is smaller than its role asks for.
pub fn is_of_the_machine(why: &Failure) -> bool {
    why.kind.starts_with("Env") || why.kind == "ResourceUnmet"
}

/// Whether two environments are one directory of this machine, reached alike.
fn is_same(one: &Arc<dyn EnvDriver>, other: &Arc<dyn EnvDriver>) -> bool {
    let (at, there) = (one.placement().wire, other.placement().wire);
    at.anchor.is_none()
        && there.anchor.is_none()
        && (at.driver, at.provider) == (there.driver, there.provider)
        && one.workdir() == other.workdir()
}

/// An environment that is up, and why it does not serve what its role needs, where it does not.
struct Up {
    env: Arc<dyn EnvDriver>,
    /// Where it is, as an `-e` spells it.
    used: String,
    lacks: Option<Failure>,
}

/// What an epic runs with, every one of them up.
pub struct Opened {
    /// The environment of each role that is no pool's.
    pub envs: Vec<(String, Arc<dyn EnvDriver>)>,
    /// Where each of those is, as an `-e` spells it.
    pub used: Vec<(String, String)>,
    pub workspace: Arc<Place>,
    /// Where the flow runs, where that was said.
    pub flow_env: Option<Arc<dyn EnvDriver>>,
    /// Why the flow is not to be called, where an environment does not serve what it needs. The
    /// epic is made all the same, and ends with it: whoever lists epics sees that one failed.
    pub lacks: Option<Failure>,
}

impl Epic {
    /// Brings up what the epic was given, each held to what the flow declares of it. Whatever
    /// came up is in `brought`, however this ends: given up, what was still coming up is too.
    pub async fn brings_all_up(&self) -> Result<Opened, Failure> {
        let (launch, spec) = (&self.launch, &self.launch.spec);
        let canonical = &spec.r#ref;
        let workspace = self.parts.envs.local(&launch.workspace).await?;
        lock(&self.brought).push(workspace.clone());
        // All at once: bringing one up may be waiting on a queue.
        let opening = launch.envs.iter().filter_map(|(name, given)| {
            let role = spec.envs.iter().find(|one| one.name == *name)?;
            let opened = self.first_opened(name, given, role);
            Some(async move { Ok::<_, Failure>((name.clone(), opened.await?)) })
        });
        let mut lacks = None;
        let (mut envs, mut used) = (Vec::new(), Vec::new());
        for (name, up) in try_join_all(opening).await? {
            lacks = lacks.or(up.lacks);
            used.push((name.clone(), up.used));
            envs.push((name, up.env));
        }
        let flow_env = match (&launch.flow_env, &spec.flow_env) {
            (Some(given), role) => {
                let any = EnvRole {
                    name: "flow_env".to_owned(),
                    required: false,
                    local: true,
                    driver: None,
                    capabilities: Vec::new(),
                    amounts: None,
                    image: None,
                    default_env: None,
                };
                let mut role = role.clone().unwrap_or(any);
                let is_given = |name: &str| launch.envs.iter().any(|one| one.0 == name);
                role.capabilities.extend(left_to_the_flow(spec, is_given));
                let up = self.first_opened("flow_env", given, &role).await?;
                // Its worker runs there: in one that lacks what it needs, none is started.
                if let Some(why) = up.lacks {
                    return Err(why);
                }
                // Another of the same directory would be listed as a second environment.
                if is_same(&up.env, &workspace) {
                    self.closes(&up.env).await;
                    Some(workspace.clone())
                } else {
                    Some(up.env)
                }
            }
            (None, Some(role)) => {
                let held = serves(canonical, role, &*workspace);
                let held = held.and_then(|()| meets(canonical, role, &*workspace));
                lacks = lacks.or(held.err());
                None
            }
            (None, None) => None,
        };
        Ok(Opened {
            envs,
            used,
            workspace: Place::new(0, workspace),
            flow_env,
            lacks,
        })
    }

    /// The environment of a role, or, where nobody gave it one and what it was put on cannot hold
    /// it, the first of the others there are that can.
    async fn first_opened(&self, name: &str, given: &str, role: &EnvRole) -> Result<Up, Failure> {
        let mut left = self.launch.others(name);
        let (mut at, mut refused) = (given, Vec::new());
        loop {
            let mut opened = self.opened(at, role).await;
            let why = match &mut opened {
                Ok(Up { lacks: None, .. }) => None,
                Ok(Up { lacks, .. }) => lacks.as_mut(),
                Err(why) if is_of_the_machine(why) => Some(why),
                Err(_) => return opened,
            };
            let Some(why) = why else {
                if !refused.is_empty() {
                    self.notices(&format!("{}; using {at}", refused.join("; ")));
                }
                return opened;
            };
            let next = left.next();
            if next.is_some() || !refused.is_empty() {
                refused.push(format!("{at} cannot hold {}: {why}", quoted(name)));
            }
            let Some(next) = next else {
                // Of the last refusal's kind, and naming each that was tried and why.
                if !refused.is_empty() {
                    why.message = refused.join("; ");
                }
                return opened;
            };
            if let Ok(up) = opened {
                self.closes(&up.env).await;
            }
            at = next;
        }
    }

    async fn opened(&self, given: &str, role: &EnvRole) -> Result<Up, Failure> {
        let canonical = self.canonical();
        let (env, used) = self.opens_for(canonical, given, role).await?;
        lock(&self.brought).push(env.clone());
        if let Err(why) = meets(canonical, role, &*env) {
            self.closes(&env).await;
            return Err(why);
        }
        let lacks = serves(canonical, role, &*env).err();
        Ok(Up { env, used, lacks })
    }

    /// Closes one that is not to be used, to its end though whoever waits for that is gone: a stop
    /// comes while it does, or another role is refused.
    async fn closes(&self, env: &Arc<dyn EnvDriver>) {
        let env = env.clone();
        lock(&self.brought).retain(|one| !Arc::ptr_eq(one, &env));
        let _ = self.reaps(async move { env.close().await }).await;
    }

    /// What it runs with. Nothing asks before its flow is run.
    pub fn up(&self) -> &Opened {
        self.opened.get().expect("brought up before the flow runs")
    }
}

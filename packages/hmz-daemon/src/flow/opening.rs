//! The environments an epic runs with, brought up once it runs: that may take as long as a queue
//! or a download does, and a stop is to reach it.

use std::sync::Arc;

use futures_util::future::try_join_all;
use hmz_wire::flow::EnvRole;

use super::epic::Epic;
use super::held::Place;
use super::roles::{meets, serves};
use crate::seam::Failure;
use crate::seam::env::EnvDriver;
use crate::session::lock;

/// Whether an environment came up and is not what its role asks for.
fn is_short(why: &Failure) -> bool {
    ["ResourceUnmet", "CapabilityMissing"].contains(&why.kind.as_str())
}

/// What an epic runs with, every one of them up.
pub struct Opened {
    /// The environment of each role that is no pool's.
    pub envs: Vec<(String, Arc<dyn EnvDriver>)>,
    pub workspace: Arc<Place>,
    /// Where the flow runs, where that was said.
    pub flow_env: Option<Arc<dyn EnvDriver>>,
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
        let envs = try_join_all(opening).await?;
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
                let role = role.as_ref().unwrap_or(&any);
                Some(self.first_opened("flow_env", given, role).await?)
            }
            (None, Some(role)) => {
                serves(canonical, role, &*workspace)?;
                meets(canonical, role, &*workspace)?;
                None
            }
            (None, None) => None,
        };
        Ok(Opened {
            envs,
            workspace: Place::new(0, workspace),
            flow_env,
        })
    }

    /// The environment of a role, or, where nobody gave it one and what it was put on falls short
    /// of what it asks for, the first of the others there are that does not.
    async fn first_opened(
        &self,
        name: &str,
        given: &str,
        role: &EnvRole,
    ) -> Result<Arc<dyn EnvDriver>, Failure> {
        let others = self.launch.admitted.others.iter();
        let others = others.filter(|one| one.0 == name).flat_map(|one| &one.1);
        let mut opened = self.opened(given, role).await;
        for one in others {
            match &opened {
                Err(why) if is_short(why) => opened = self.opened(one, role).await,
                _ => break,
            }
        }
        opened
    }

    async fn opened(&self, given: &str, role: &EnvRole) -> Result<Arc<dyn EnvDriver>, Failure> {
        let canonical = self.canonical();
        let env = self.opens_for(canonical, given, role).await?;
        lock(&self.brought).push(env.clone());
        let held = serves(canonical, role, &*env).and_then(|()| meets(canonical, role, &*env));
        if held.is_err() {
            lock(&self.brought).retain(|one| !Arc::ptr_eq(one, &env));
            env.close().await;
        }
        held.map(|()| env)
    }

    /// What it runs with. Nothing asks before its flow is run.
    pub fn up(&self) -> &Opened {
        self.opened.get().expect("brought up before the flow runs")
    }
}

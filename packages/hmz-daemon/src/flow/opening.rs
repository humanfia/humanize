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
            Some(async move { Ok::<_, Failure>((name.clone(), self.opened(given, role).await?)) })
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
                Some(self.opened(given, role.as_ref().unwrap_or(&any)).await?)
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

    async fn opened(&self, given: &str, role: &EnvRole) -> Result<Arc<dyn EnvDriver>, Failure> {
        let canonical = self.canonical();
        let env = self.opens_for(canonical, given, role).await?;
        lock(&self.brought).push(env.clone());
        serves(canonical, role, &*env)?;
        meets(canonical, role, &*env)?;
        Ok(env)
    }

    /// What it runs with. Nothing asks before its flow is run.
    pub fn up(&self) -> &Opened {
        self.opened.get().expect("brought up before the flow runs")
    }
}

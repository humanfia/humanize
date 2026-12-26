//! Makes an epic ready: what its roles are given opened, and held to what its flow declares.

use std::path::Path;
use std::sync::Arc;

use async_trait::async_trait;
use futures_util::future::join_all;
use hmz_wire::flow::{EnvRole, ErrorKind, FlowSpec};

use super::epic::{Epic, Loaded};
use super::failing::failure;
use super::journal::Past;
use super::resolving::{Installed, need};
use super::roles::{agents_serve, are_given, meets, serves};
use super::running::Flowing;
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::agent::AgentDriver;
use crate::seam::env::EnvDriver;
use crate::seam::flow::{Engine, Flows, Launch};
use crate::seam::reach::{Controller, Driving, Parts};
use crate::seam::run::{Outworlder, Running};
use crate::session::lock;

/// Runs flows, each in a worker process of its own.
#[derive(Clone)]
pub struct Epics {
    pub places: Places,
    pub parts: Parts,
    pub flows: Arc<dyn Flows>,
    /// What starts a worker on another machine, or None where this can start none there.
    pub controller: Option<Arc<dyn Controller>>,
}

/// What was opened so far, closed again where the loading fails.
#[derive(Default)]
struct Opened {
    agents: std::sync::Mutex<Vec<Arc<dyn AgentDriver>>>,
    envs: std::sync::Mutex<Vec<Arc<dyn EnvDriver>>>,
}

/// A refusal before anything ran, as a start is refused.
pub fn refused(why: Failure) -> Failure {
    Failure {
        code: why.code.or(Some(400)),
        ..why
    }
}

impl Epics {
    async fn env(
        &self,
        canonical: &str,
        spec: &str,
        role: &EnvRole,
        (opened, notices): (&Opened, &std::sync::Mutex<Vec<String>>),
    ) -> Result<Arc<dyn EnvDriver>, Failure> {
        let moved = |line: String| lock(notices).push(line);
        let need = need(canonical, role);
        let env = self.parts.envs.open_for(spec, &need, &moved).await?;
        lock(&opened.envs).push(env.clone());
        serves(canonical, role, &*env)?;
        meets(canonical, role, &*env)?;
        Ok(env)
    }

    async fn agents(
        &self,
        spec: &FlowSpec,
        given: &[(String, Vec<String>)],
        opened: &Opened,
    ) -> Result<Vec<(String, Vec<Arc<dyn AgentDriver>>)>, Failure> {
        let mut agents = Vec::new();
        for (name, specs) in given {
            let mut drivers = Vec::new();
            for spec in specs {
                let driver = self.parts.agents.open(spec, Driving::default()).await?;
                lock(&opened.agents).push(driver.clone());
                drivers.push(driver);
            }
            let role = spec.agents.iter().find(|one| one.name == *name);
            if let Some(role) = role {
                agents_serve(&spec.r#ref, role, &drivers)?;
            }
            agents.push((name.clone(), drivers));
        }
        Ok(agents)
    }

    async fn opens(&self, launch: &Launch, opened: &Opened) -> Result<Loaded, Failure> {
        let spec = &launch.spec;
        let canonical = &spec.r#ref;
        let pools: Vec<String> = spec.pools.iter().map(|one| one.name.clone()).collect();
        let (drawn, envs): (Vec<_>, Vec<_>) =
            launch.envs.iter().partition(|one| pools.contains(&one.0));
        let agents: Vec<&str> = launch.agents.iter().map(|one| one.0.as_str()).collect();
        let places: Vec<&str> = envs.iter().map(|one| one.0.as_str()).collect();
        let drawn: Vec<&str> = drawn.iter().map(|one| one.0.as_str()).collect();
        are_given(spec, &agents, &places, &drawn)?;
        let past = launch.resume.as_deref().map(Past::of).transpose()?;

        let notices = std::sync::Mutex::default();
        let agents = self.agents(spec, &launch.agents, opened).await?;
        let workspace = self.workspace(&launch.workspace, opened);
        let workspace = workspace.await?;
        // All at once: bringing one up may be waiting on a queue.
        let opening = envs.iter().filter_map(|(name, given)| {
            let role = spec.envs.iter().find(|one| one.name == *name)?;
            let env = self.env(canonical, given, role, (opened, &notices));
            Some(async move { Ok::<_, Failure>((name.clone(), env.await?)) })
        });
        // Every one waited for, so that each that came up is there to be closed.
        let envs = join_all(opening).await;
        let envs = envs.into_iter().collect::<Result<_, _>>()?;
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
                Some(self.env(canonical, given, role, (opened, &notices)).await?)
            }
            (None, Some(role)) => {
                serves(canonical, role, &*workspace)?;
                meets(canonical, role, &*workspace)?;
                None
            }
            (None, None) => None,
        };
        Ok(Loaded {
            agents,
            envs,
            workspace,
            flow_env,
            past,
            notices: notices.into_inner().unwrap_or_default(),
        })
    }

    async fn workspace(&self, at: &Path, opened: &Opened) -> Result<Arc<dyn EnvDriver>, Failure> {
        let env = self.parts.envs.local(at).await?;
        lock(&opened.envs).push(env.clone());
        Ok(env)
    }
}

impl Opened {
    async fn closes(self) {
        let agents = std::mem::take(&mut *lock(&self.agents));
        let envs = std::mem::take(&mut *lock(&self.envs));
        for one in agents {
            one.close().await;
        }
        for one in envs {
            one.close().await;
        }
    }
}

impl Epics {
    async fn loads(
        &self,
        launch: Launch,
        outworlder: Arc<dyn Outworlder>,
    ) -> Result<Arc<Flowing>, Failure> {
        let opened = Opened::default();
        let loaded = match self.opens(&launch, &opened).await {
            Ok(loaded) => loaded,
            Err(why) => {
                opened.closes().await;
                return Err(refused(why));
            }
        };
        let installed = Installed::new(
            self.places.clone(),
            self.flows.clone(),
            launch.workspace.clone(),
        );
        let epic = Epic::new(launch, loaded, self.parts.clone(), installed, outworlder);
        Ok(Flowing::new(epic, self.controller.clone()))
    }
}

#[async_trait]
impl Engine for Epics {
    async fn load(
        &self,
        launch: Launch,
        outworlder: Arc<dyn Outworlder>,
    ) -> Result<Arc<dyn Running>, Failure> {
        let me = self.clone();
        // A task of its own: given up, what it opens is opened all the same, and closed.
        let loads = tokio::spawn(async move { me.loads(launch, outworlder).await });
        let loaded = loads
            .await
            .unwrap_or_else(|why| Err(failure(ErrorKind::InternalError, why.to_string())))?;
        Ok(loaded)
    }
}

//! Makes an epic ready: the agents of its roles opened, and what it is given held to what its
//! flow declares. Its environments are brought up once it runs.

use std::sync::{Arc, Mutex};

use crate::wire::flow::ErrorKind;
use async_trait::async_trait;

use super::calls::away;
use super::epic::{Epic, Loaded};
use super::journal::Past;
use super::resolving::Installed;
use super::roles::{agents_serve, are_given};
use super::running::Flowing;
use super::workers::Workers;
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::agent::AgentDriver;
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
    pub workers: Arc<Workers>,
}

/// A refusal before anything ran, as a start is refused. What went wrong here is none.
pub fn refused(why: Failure) -> Failure {
    let went_wrong = why.kind == ErrorKind::InternalError.as_str();
    Failure {
        code: why.code.or((!went_wrong).then_some(400)),
        ..why
    }
}

impl Epics {
    async fn agents(
        &self,
        launch: &Launch,
        opened: &Mutex<Vec<Arc<dyn AgentDriver>>>,
    ) -> Result<Vec<(String, Vec<Arc<dyn AgentDriver>>)>, Failure> {
        let spec = &launch.spec;
        // Told before anything it runs is asked what it costs.
        let admitted = &launch.admitted;
        let driving = Driving {
            strictness: launch.strictly_capped.then_some(admitted.cap.level),
            nous: admitted.nous.clone(),
            prices: Some(admitted.prices.clone()),
            ..Driving::default()
        };
        let mut agents = Vec::new();
        for (name, specs) in &launch.agents {
            let mut drivers = Vec::new();
            for spec in specs {
                let driver = self.parts.agents.open(spec, driving.clone()).await?;
                lock(opened).push(driver.clone());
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

    async fn opens(
        &self,
        launch: &Launch,
        opened: &Mutex<Vec<Arc<dyn AgentDriver>>>,
    ) -> Result<Loaded, Failure> {
        let spec = &launch.spec;
        let pools: Vec<String> = spec.pools.iter().map(|one| one.name.clone()).collect();
        let (drawn, envs): (Vec<_>, Vec<_>) =
            launch.envs.iter().partition(|one| pools.contains(&one.0));
        let agents: Vec<&str> = launch.agents.iter().map(|one| one.0.as_str()).collect();
        let places: Vec<&str> = envs.iter().map(|one| one.0.as_str()).collect();
        let drawn: Vec<&str> = drawn.iter().map(|one| one.0.as_str()).collect();
        are_given(spec, &agents, &places, &drawn)?;
        let past = match launch.resume.clone() {
            Some(epic) => Some(away(move || Past::of(&epic)).await??),
            None => None,
        };
        let agents = self.agents(launch, opened).await?;
        Ok(Loaded { agents, past })
    }

    pub(super) async fn loads(
        &self,
        launch: Launch,
        outworlder: Arc<dyn Outworlder>,
    ) -> Result<Arc<Flowing>, Failure> {
        let opened = Mutex::default();
        let loaded = match self.opens(&launch, &opened).await {
            Ok(loaded) => loaded,
            Err(why) => {
                let opened = std::mem::take(&mut *lock(&opened));
                for one in opened {
                    one.close().await;
                }
                return Err(refused(why));
            }
        };
        let installed = Installed::new(
            self.places.clone(),
            self.flows.clone(),
            launch.workspace.clone(),
            &launch.flow,
        );
        let epic = Epic::new(launch, loaded, self.parts.clone(), installed, outworlder);
        Ok(Flowing::new(
            epic,
            self.controller.clone(),
            self.workers.clone(),
        ))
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
            .unwrap_or_else(|why| Err(Failure::unanswered(&why)))?;
        Ok(loaded)
    }
}

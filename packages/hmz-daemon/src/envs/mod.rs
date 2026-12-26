//! The environments flows, chats and the desk work in: directories of this machine, of machines
//! reached through coganchor, and of ones an env driver brings up.

mod brought;
mod driver;
mod drivers;
mod far;
mod here;
mod holds;
mod machine;
mod making;
mod names;
mod paths;
mod scripts;
mod spec;
#[cfg(test)]
mod tests;
mod trouble;
mod words;

use std::path::Path;
use std::sync::Arc;

use async_trait::async_trait;
use hmz_wire::env::Owner;

use crate::places::Places;
use crate::seam::Failure;
use crate::seam::env::EnvDriver;
use crate::seam::reach::{Controller, Envs, Need};

use brought::{Bringing, Brought};
use driver::Env;
use drivers::{Drivers, Host};
use here::Here;
use machine::{Machine, Shared};
use spec::{Chosen, Spec};
use trouble::{error, kind, unavailable};

/// Opens environments, the drivers of their machines in processes of their own.
#[derive(Clone)]
pub struct Environments {
    places: Places,
    drivers: Arc<Drivers>,
    /// What reaches other machines, where this process has one.
    controller: Option<Arc<dyn Controller>>,
}

impl Environments {
    /// Opens environments for `owner`, which is this process.
    pub fn new(places: Places, owner: Owner, controller: Option<Arc<dyn Controller>>) -> Self {
        Self {
            places,
            drivers: Drivers::new(owner),
            controller,
        }
    }

    /// Ends the process of every env driver. The environments are closed before it.
    pub async fn close(&self) {
        self.drivers.close().await;
    }

    fn here(&self, workdir: &str, seen: bool) -> Result<Arc<Env>, Failure> {
        let at = std::path::absolute(here::homed(workdir));
        let at = at.map_err(|why| error(format!("{workdir}: {why}")))?;
        // As written, so that a workspace reached through a link keeps the name it was given.
        let at = paths::normal(&at.to_string_lossy());
        if !Path::new(&at).is_dir() {
            let why = format!("there is no directory {at} on this machine");
            return Err(unavailable(why));
        }
        let here = Here::new(&self.places.state, Arc::<Shared>::default());
        Ok(Env::new(Arc::new(here), at, seen.then_some(true)))
    }

    /// The environment at a spec, nothing asked of its machine yet.
    fn at(&self, spec: &Spec, need: &Need) -> Result<Arc<Env>, Failure> {
        let (plugin, config, address) = match spec.choose(&self.places)? {
            Chosen::Here => return self.here(&spec.workdir, false),
            Chosen::Driver {
                plugin,
                config,
                address,
            } => (plugin, config, address),
        };
        let workdir = paths::tidy(&spec.workdir).map_err(unavailable)?;
        let bringing = Bringing {
            host: Host {
                plugin: Arc::new(plugin),
                drivers: self.drivers.clone(),
            },
            provider: spec.provider.clone(),
            config,
            address,
            workdir: workdir.clone(),
            controller: self.controller.clone(),
            state: self.places.state.to_string_lossy().into_owned(),
        };
        let machine: Arc<dyn Machine> = Brought::new(bringing, need);
        Ok(Env::new(machine, workdir, None))
    }

    /// Opens an environment on one machine, held to what is needed of it.
    async fn holds(&self, spec: &Spec, need: &Need) -> Result<Arc<Env>, Failure> {
        let (me, spec, asked) = (self.clone(), spec.clone(), need.clone());
        // Off the runtime's threads: it reads the settings and the packages there are.
        let opened = tokio::task::spawn_blocking(move || me.at(&spec, &asked)).await;
        let opened = opened.unwrap_or_else(|why| Err(error(why.to_string())));
        let mut opening = Opening(Some(opened?));
        let env = opening.0.as_ref().expect("held until it is opened");
        let held = env.probe().await.and_then(|()| meets(need, &**env));
        let env = opening.0.take().expect("held until it is opened");
        match held {
            Ok(()) => Ok(env),
            Err(why) => {
                // On a task of its own, which goes on to its end whoever asked is gone.
                let _ = tokio::spawn(async move { env.close().await }).await;
                Err(why)
            }
        }
    }
}

/// An environment being opened, closed where whoever asked for it is gone.
struct Opening(Option<Arc<Env>>);

impl Drop for Opening {
    fn drop(&mut self) {
        if let Some(env) = self.0.take() {
            tokio::spawn(async move { env.close().await });
        }
    }
}

/// Refuses a machine smaller than a role asks for.
fn meets(need: &Need, env: &dyn EnvDriver) -> Result<(), Failure> {
    let asked = [need.cpu_count, need.memory, need.gpu_count, need.gpu_memory];
    if asked == [0; 4] {
        return Ok(());
    }
    let there = env.hardware();
    let has = [
        (u64::from(there.cpus), "CPUs"),
        (there.memory, "bytes of memory"),
        (u64::from(there.gpus), "GPUs"),
        (there.gpu_memory, "bytes of memory per GPU"),
    ];
    match asked
        .into_iter()
        .zip(has)
        .find(|(asked, has)| has.0 < *asked)
    {
        None => Ok(()),
        Some((asked, (has, what))) => {
            let (flow, role) = (&need.flow, words::repr(&need.role));
            let why =
                format!("{flow}: {role} needs {asked} {what}, and the environment given has {has}");
            Err(Failure::new(kind::UNMET, why))
        }
    }
}

#[async_trait]
impl Envs for Environments {
    async fn local(&self, workdir: &Path) -> Result<Arc<dyn EnvDriver>, Failure> {
        Ok(self.here(&workdir.to_string_lossy(), true)?)
    }

    async fn open(&self, spec: &str) -> Result<Arc<dyn EnvDriver>, Failure> {
        let spec = Spec::read(&self.places, spec)?;
        Ok(self.holds(&spec, &Need::default()).await?)
    }

    async fn open_for(
        &self,
        spec: &str,
        need: &Need,
        moved: &(dyn Fn(String) + Send + Sync),
    ) -> Result<Arc<dyn EnvDriver>, Failure> {
        let spec = Spec::read(&self.places, spec)?;
        let mut onward = spec.fallbacks(&self.places)?;
        if let Some(driver) = &need.driver {
            onward.retain(|one| one.driver == *driver);
        }
        let falls = !onward.is_empty();
        let mut refused: Vec<String> = Vec::new();
        let mut last = None;
        for one in [spec].into_iter().chain(onward) {
            match self.holds(&one, need).await {
                Ok(env) => {
                    if !refused.is_empty() {
                        moved(format!("{}; using {}", refused.join("; "), one.machine()));
                    }
                    return Ok(env);
                }
                Err(why) if !falls || why.is_cancelled() => return Err(why),
                Err(why) => {
                    let role = words::repr(&need.role);
                    refused.push(format!("{} cannot hold {role}: {why}", one.machine()));
                    last = Some(why);
                }
            }
        }
        let last = last.expect("one machine is tried at the least");
        // Of the last refusal's kind, and naming every machine tried and why.
        Err(Failure {
            message: refused.join("; "),
            ..last
        })
    }
}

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
pub(crate) mod paths;
mod same;
mod scripts;
mod spec;
#[cfg(test)]
mod tests;
mod trouble;
mod words;
mod work;

use std::path::Path;
use std::sync::Arc;

use crate::wire::env::{Capability, Owner};
use async_trait::async_trait;
use serde_json::Value;
use tokio_util::sync::CancellationToken;

use crate::places::Places;
use crate::plugins::{Kind, find_plugin};
use crate::seam::Failure;
use crate::seam::env::{Entry, EnvDriver};
use crate::seam::reach::{Controller, Envs, Need};

use brought::{Bringing, Brought};
use driver::Env;
pub(crate) use driver::taken_now;
use drivers::{Drivers, Host};
use here::Here;
pub(crate) use here::is_program;
use machine::{Machine, Shared};
pub use spec::read as read_env;
use spec::{Chosen, Spec, choose, machine};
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
            drivers: Drivers::new(&places, owner),
            places,
            controller,
        }
    }

    /// The directory a spec names, absolute as its machine says it, and what is in it, unless it is
    /// `given_up` before.
    pub async fn listed(
        &self,
        spec: &str,
        given_up: &CancellationToken,
    ) -> Result<(String, Vec<Entry>), Failure> {
        let (me, said) = (self.clone(), spec.to_owned());
        // Off the runtime's threads: it reads the settings and the packages there are.
        let opened = tokio::task::spawn_blocking(move || {
            let (spec, _) = spec::read(&me.places, "", &said)?;
            me.at(&spec, &Need::default())
        });
        let env = opened
            .await
            .unwrap_or_else(|why| Err(error(why.to_string())))?;
        let found = tokio::select! {
            found = env.listed() => found,
            () = given_up.cancelled() => Err(error(format!("listing {spec} was given up"))),
        };
        env.close().await;
        found
    }

    /// The environment a spec names, opened for looking at its files, its workdir, absolute as its
    /// machine says it, and the home of its user there where that is said. Whoever asks closes it.
    pub async fn looked_at(
        &self,
        spec: &str,
    ) -> Result<(Arc<dyn EnvDriver>, String, Option<String>), Failure> {
        let (me, said) = (self.clone(), spec.to_owned());
        let opened = tokio::task::spawn_blocking(move || {
            let (spec, _) = spec::read(&me.places, "", &said)?;
            me.at(&spec, &Need::default())
        });
        let env = opened
            .await
            .unwrap_or_else(|why| Err(error(why.to_string())))?;
        match env.listed().await {
            Ok((whole, _)) => {
                let home = env.home().await.ok();
                Ok((env, whole, home))
            }
            Err(why) => {
                env.close().await;
                Err(why)
            }
        }
    }

    /// Whether no env driver was asked anything.
    pub fn is_unused(&self) -> bool {
        self.drivers.is_unused()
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
        let (plugin, config, address) = match choose(&self.places, spec)? {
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
                plugin,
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
        let mut opening = Opening(Some(opened?), self.drivers.clone());
        let env = opening.0.as_ref().expect("held until it is opened");
        let held = env.probe().await.and_then(|()| meets(need, &**env));
        let env = opening.0.take().expect("held until it is opened");
        match held {
            Ok(()) => Ok(env),
            Err(why) => {
                let _ = self.drivers.later(async move { env.close().await }).await;
                Err(why)
            }
        }
    }
}

/// An environment being opened, closed where whoever asked for it is gone.
struct Opening(Option<Arc<Env>>, Arc<Drivers>);

impl Drop for Opening {
    fn drop(&mut self) {
        if let Some(env) = self.0.take() {
            drop(self.1.later(async move { env.close().await }));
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
    async fn unfenced(&self, driver: &str, name: &str, saved: &Value) -> Option<bool> {
        let (places, driver) = (self.places.clone(), driver.to_owned());
        let found = move || find_plugin(&places, Kind::Env, &driver);
        let found = tokio::task::spawn_blocking(found).await.ok()??;
        let host = Host {
            plugin: Arc::new(found),
            drivers: self.drivers.clone(),
        };
        match host.can(Capability::Unfenced).await {
            Ok(true) => host.unfenced(&drivers::config(name, saved)).await,
            _ => None,
        }
    }

    async fn local(&self, workdir: &Path) -> Result<Arc<dyn EnvDriver>, Failure> {
        Ok(self.here(&workdir.to_string_lossy(), true)?)
    }

    async fn open(&self, spec: &str) -> Result<Arc<dyn EnvDriver>, Failure> {
        let (spec, _) = spec::read(&self.places, "", spec)?;
        Ok(self.holds(&spec, &Need::default()).await?)
    }

    async fn open_for(
        &self,
        spec: &str,
        need: &Need,
        moved: &(dyn Fn(String, String) + Send + Sync),
    ) -> Result<Arc<dyn EnvDriver>, Failure> {
        let (spec, mut onward) = spec::read(&self.places, &need.role, spec)?;
        if let Some(driver) = &need.driver {
            onward.retain(|one| one.driver == *driver);
        }
        if !need.mixins.is_empty() {
            onward.retain(|one| {
                let found = find_plugin(&self.places, Kind::Env, &one.driver);
                // One that is not there says so itself, once it is tried.
                found.is_none_or(|one| one.manifest.serves().lacks(&need.mixins).is_none())
            });
        }
        let falls = !onward.is_empty();
        let mut refused: Vec<String> = Vec::new();
        let mut last = None;
        for one in [spec].into_iter().chain(onward) {
            match self.holds(&one, need).await {
                Ok(env) => {
                    if !refused.is_empty() {
                        let line = format!("{}; using {}", refused.join("; "), machine(&one));
                        moved(
                            line,
                            driver::spelled(&one.driver, &one.provider, &one.workdir),
                        );
                    }
                    return Ok(env);
                }
                Err(why) if !falls || why.is_cancelled() => return Err(why),
                Err(why) => {
                    let role = words::repr(&need.role);
                    refused.push(format!("{} cannot hold {role}: {why}", machine(&one)));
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

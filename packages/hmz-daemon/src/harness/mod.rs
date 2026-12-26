//! The coding agents: each a session in the process of its harness driver.

mod added;
mod answers;
mod check;
mod driver;
mod hooks;
mod meter;
mod names;
mod plan;
mod process;
mod rounds;
mod seat;
mod session;
pub mod spec;
#[cfg(test)]
mod tests;
mod tools;
mod turn;
mod walk;

use std::collections::HashMap;
use std::path::Path;
use std::sync::{Arc, Mutex};

use async_trait::async_trait;
use futures_util::future::BoxFuture;
use hmz_wire::harness::{Account, DriverInfo, ErrorKind, Owner, Permission, Preset};
use serde::Serialize;
use serde::de::DeserializeOwned;

use crate::places::Places;
use crate::plugins::{DiscoveredPlugin, Kind, find_plugin};
use crate::seam::Failure;
use crate::seam::agent::AgentDriver;
use crate::seam::reach::{
    Accounts, Agents, Clock, Driving as How, Models, Nous, Prices, Route, SystemClock,
};
use crate::session::lock;

pub use check::Asking;
use driver::Driver;
pub use names::codename;
use plan::{Plan, Who};
use process::Driving;
use spec::Spec;

/// A harness as a name finds it: the package that drives it, the command of one that was added,
/// and what it is called.
type Found = (DiscoveredPlugin, Option<Vec<String>>, String);

fn finds(places: &Places, name: &str) -> Result<Option<Found>, String> {
    if let Some(plugin) = find_plugin(places, Kind::Harness, name) {
        let harness = plugin.manifest.id.clone();
        return Ok(Some((plugin, None, harness)));
    }
    let Some(command) = added::added(places, name)? else {
        return Ok(None);
    };
    let plugin = find_plugin(places, Kind::Harness, added::DRIVER);
    let none = || format!("no harness driver named {} runs {name}", added::DRIVER);
    let plugin = plugin.ok_or_else(none)?;
    Ok(Some((plugin, Some(command), name.to_owned())))
}

/// Whether there is a harness of a name, or an alias; or why the driver of one cannot be used.
pub fn known(places: &Places, name: &str) -> Result<bool, String> {
    Ok(finds(places, name)?.is_some())
}

/// Reads what an agent is opened with as it stands then, which it keeps from there on.
pub type Reads<T> = Arc<dyn Fn() -> Result<Arc<T>, Failure> + Send + Sync>;

/// Reads the nous book for an agent opened at a nous, by its name, asking what the drivers say of
/// their harnesses of the processes it is opened in.
pub type ReadsNous = Arc<
    dyn Fn(Arc<Harnesses>, String) -> BoxFuture<'static, Result<Arc<dyn Nous>, Failure>>
        + Send
        + Sync,
>;

/// What agents are driven by beyond their harness drivers. Without a book, an agent has its own
/// route alone; without accounts, only whoever this machine's CLI is signed in as.
#[derive(Clone)]
pub struct Means {
    pub prices: Option<Reads<dyn Prices>>,
    pub nous: Option<ReadsNous>,
    pub accounts: Option<Arc<dyn Accounts>>,
    pub models: Option<Arc<dyn Models>>,
    pub clock: Arc<dyn Clock>,
}

impl Default for Means {
    fn default() -> Self {
        Self {
            prices: None,
            nous: None,
            accounts: None,
            models: None,
            clock: Arc::new(SystemClock),
        }
    }
}

/// The processes of the harness drivers in use, one to a package.
pub struct Harnesses {
    places: Places,
    owner: Owner,
    means: Means,
    held: Mutex<HashMap<String, Slot>>,
}

/// Where the process of one package is held, which whoever needs it started waits at.
type Slot = Arc<tokio::sync::Mutex<Option<Arc<Driving>>>>;

fn bad(why: impl Into<String>) -> Failure {
    Failure::refused(400, why)
}

impl Harnesses {
    /// Drives agents for `owner`, which is this process.
    pub fn new(places: Places, owner: Owner, means: Means) -> Arc<Self> {
        Arc::new(Self {
            places,
            owner,
            means,
            held: Mutex::default(),
        })
    }

    fn finds(&self, name: &str) -> Result<Option<Found>, String> {
        finds(&self.places, name)
    }

    /// The account a route is taken as: None for whoever this machine's CLI is signed in as.
    fn account(&self, harness: &str, name: &str) -> Result<Option<Account>, Failure> {
        let found = match &self.means.accounts {
            Some(accounts) => accounts.find(harness, name)?,
            None if name.is_empty() => None,
            None => {
                let why = "an agent on a saved account is not implemented yet.";
                return Err(Failure::refused(-32603, why));
            }
        };
        if found.is_none() && !name.is_empty() {
            return Err(bad(format!("{harness} has no account called {name}.")));
        }
        Ok(found)
    }

    /// The route an agent takes its own turns at, and the nous it is walked from, by the name of
    /// one a person wrote or as `-a` spells an agent.
    fn entry(&self, spec: &str, nous: Option<&dyn Nous>) -> Result<(Route, bool), Failure> {
        let named = spec.trim();
        let cli = named.split([':', '@']).next().unwrap_or_default().trim();
        if let Some(nous) = nous
            && !named.contains('/')
            && !known(&self.places, cli).map_err(bad)?
        {
            return Ok((nous.entry(named)?, true));
        }
        let read = Spec::read(spec, &|name| known(&self.places, name)).map_err(bad)?;
        let route = Route {
            nous: String::new(),
            harness: read.harness,
            provider: read.provider,
            model: read.model,
            effort: read.effort,
        };
        Ok((route, false))
    }

    /// The process of a package, started where it does not run.
    async fn driving(&self, plugin: &DiscoveredPlugin) -> Result<Arc<Driving>, Failure> {
        let id = plugin.manifest.id.clone();
        let slot = lock(&self.held).entry(id).or_default().clone();
        let mut held = slot.lock().await;
        if let Some(driving) = held.as_ref().filter(|one| !one.is_closed()) {
            return Ok(driving.clone());
        }
        let driving = Arc::new(Driving::start(plugin, &self.owner).await?);
        *held = Some(driving.clone());
        Ok(driving)
    }

    /// What the driver of a package says it is.
    pub async fn info(&self, plugin: &DiscoveredPlugin) -> Result<Arc<DriverInfo>, Failure> {
        let driving = self.driving(plugin).await?;
        Ok(Arc::new(driving.info().await?.clone()))
    }

    /// Asks the driver of a package something that is of no session.
    pub async fn ask<T: DeserializeOwned>(
        &self,
        plugin: &DiscoveredPlugin,
        method: &'static str,
        params: &impl Serialize,
    ) -> Result<T, Failure> {
        self.driving(plugin).await?.call(method, params).await
    }

    /// Asks the driver of a harness, by its name, something that is of no session.
    pub async fn asks<T: DeserializeOwned>(
        &self,
        harness: &str,
        method: &'static str,
        params: &impl Serialize,
    ) -> Result<T, Failure> {
        let found = self.finds(harness).map_err(bad)?;
        let none = || bad(format!("{harness} is no harness."));
        self.ask(&found.ok_or_else(none)?.0, method, params).await
    }

    /// Ends every process.
    pub async fn close(&self) {
        let held: Vec<Slot> = lock(&self.held).drain().map(|one| one.1).collect();
        let ending = held.into_iter().map(|slot| {
            tokio::spawn(async move {
                if let Some(driving) = slot.lock().await.take() {
                    driving.close().await;
                }
            })
        });
        for one in ending.collect::<Vec<_>>() {
            let _ = one.await;
        }
    }
}

#[async_trait]
impl Agents for Arc<Harnesses> {
    async fn open(&self, spec: &str, how: How) -> Result<Arc<dyn AgentDriver>, Failure> {
        let prices = self.means.prices.as_ref().map(|one| one()).transpose()?;
        let nous = match (&how.nous, &self.means.nous) {
            (Some(read), _) => Some(read.clone()),
            (None, Some(reads)) => Some(reads(self.clone(), spec.trim().to_owned()).await?),
            (None, None) => None,
        };
        let (route, named) = self.entry(spec, nous.as_deref())?;
        let none = || bad(format!("{} is no harness.", route.harness));
        let found = self.finds(&route.harness).map_err(bad)?;
        let (plugin, command, harness) = found.ok_or_else(none)?;
        let account = self.account(&harness, &route.provider).map_err(|mut why| {
            why.message = format!("{spec}: {}", why.message);
            why
        })?;
        let own = Plan {
            plugin,
            harness,
            command,
            provider: route.provider,
            account,
            model: route.model,
            effort: Some(route.effort)
                .filter(|one| one != spec::AUTO)
                .unwrap_or_default(),
        };
        let name = if how.name.is_empty() {
            codename()
        } else {
            how.name.clone()
        };
        let who = Who {
            harnesses: self.clone(),
            name,
            how,
            root: if named {
                spec.trim().to_owned()
            } else {
                own.route().nous
            },
            written: named,
            // The rung a book gives its entry is that entry's alone.
            effort: if named {
                String::new()
            } else {
                own.effort.clone()
            },
            own: Arc::new(own),
            nous,
            prices,
        };
        let plainly = walk::plainly(Permission {
            preset: Preset::WorkspaceWrite,
            network: true,
            granular: None,
        });
        let told = walk::admits(&who, &who.own, (&who.own.model, &who.own.effort), &plainly).await;
        told.map_err(|why| {
            let drives = why.kind == ErrorKind::HarnessUnrecoverable.as_str();
            let message = format!("{spec}: {}", why.message);
            if drives {
                Failure { message, ..why }
            } else {
                why
            }
        })?;
        Ok(Arc::new(Driver {
            who: Arc::new(who),
            open: Mutex::new(Some(Vec::new())),
        }))
    }
}

fn said(at: &Path) -> String {
    at.to_string_lossy().into_owned()
}

/// Where the conversations of a session are kept, or None for one whose are not to be.
fn kept(sessions: &Path) -> Option<&Path> {
    Some(sessions).filter(|one| !one.as_os_str().is_empty())
}

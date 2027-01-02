//! The coding agents: each a session in the process of its harness driver.

pub mod added;
mod admitting;
mod answers;
mod beside;
mod check;
pub(crate) mod composing;
mod crossing;
mod driver;
mod efforts;
pub mod fence;
mod hooks;
mod keeping;
mod landing;
mod meter;
mod names;
mod placing;
mod plan;
mod process;
mod programs;
mod rounds;
mod seat;
mod session;
mod site;
pub mod spec;
#[cfg(test)]
mod tests;
mod tools;
pub(crate) mod trusting;
mod turn;
mod walk;

use std::path::Path;
use std::sync::{Arc, Mutex, Weak};

use crate::wire::harness::{Account, DriverInfo, ErrorKind, Permission, Preset};
use async_trait::async_trait;

use crate::places::Places;
use crate::plugins::drivers::{Drivers, Using};
use crate::plugins::{self, DiscoveredPlugin, Hosting, Kind, Unusable, Wanted, finding, waited};
use crate::seam::Failure;
use crate::seam::agent::AgentDriver;
use crate::seam::reach::{
    Accounts, Agents, Books, Clock, Controller, Driving as How, Models, Nous, Prices, Route,
    SystemClock,
};

pub use check::Asking;
use driver::Driver;
pub use names::codename;
use plan::{Plan, Who};
pub use process::Driving;
pub(crate) use process::Owning;
pub(crate) use programs::OURS;
use seat::given_as;
use session::Talk;
use spec::Spec;

/// A harness as a name finds it: the package that drives it, the command of one that was added,
/// and what it is called.
pub type Found<T> = (T, Option<Vec<String>>, String);

/// The nearest package of the harness a name is of.
fn named<'a>(
    places: &Places,
    found: &'a finding::Found,
    name: &str,
) -> Result<Option<Found<&'a finding::Driver>>, String> {
    if let Some(driver) = found.find(name) {
        return Ok(Some((driver, None, driver.id().to_owned())));
    }
    let Some(command) = added::added(places, name)? else {
        return Ok(None);
    };
    let none = || format!("no harness driver named {} runs {name}", added::DRIVER);
    let driver = found.find(added::DRIVER).ok_or_else(none)?;
    Ok(Some((driver, Some(command), name.to_owned())))
}

/// The harness a name or an alias is of, by the nearest package that drives it.
pub fn finds(places: &Places, name: &str) -> Result<Option<Found<DiscoveredPlugin>>, String> {
    let found = waited(|| finding::drivers(places, Kind::Harness));
    let one = named(places, &found, name)?;
    Ok(one.map(|(driver, command, harness)| (driver.plugin.clone(), command, harness)))
}

/// Whether there is a harness of a name, or an alias; or why the driver of one cannot be used.
pub fn known(places: &Places, name: &str) -> Result<bool, String> {
    Ok(finds(places, name)?.is_some())
}

/// Reads what an agent is opened with as it stands then, which it keeps from there on.
pub type Reads<T> = Arc<dyn Fn() -> Result<Arc<T>, Failure> + Send + Sync>;

/// What agents are driven by beyond their harness drivers. Without a book, an agent has its own
/// route alone; without accounts, only whoever this machine's CLI is signed in as.
#[derive(Clone)]
pub struct Means {
    pub prices: Option<Reads<dyn Prices>>,
    pub nous: Option<Arc<dyn Books>>,
    pub accounts: Option<Arc<dyn Accounts>>,
    pub models: Option<Arc<dyn Models>>,
    /// What tells whether this machine can supervise a CLI, which Linux is taken to without it.
    pub controller: Option<Arc<dyn Controller>>,
    pub clock: Arc<dyn Clock>,
}

impl Default for Means {
    fn default() -> Self {
        Self {
            prices: None,
            nous: None,
            accounts: None,
            models: None,
            controller: None,
            clock: Arc::new(SystemClock),
        }
    }
}

/// What drives agents, in the processes of the harness drivers.
pub struct Harnesses {
    places: Places,
    drivers: Drivers,
    means: Means,
    supervising: keeping::Supervising,
    /// What the machines said of the CLIs there, which every session goes by.
    machines: Arc<placing::Machines>,
    /// Every session open, which a copy of its agent may fork.
    open: Mutex<Vec<Weak<Talk>>>,
}

fn bad(why: impl Into<String>) -> Failure {
    Failure::refused(400, why)
}

impl Harnesses {
    /// Drives agents in the processes of `drivers`, which whoever else asks of them shares.
    pub fn new(places: Places, drivers: Drivers, means: Means) -> Arc<Self> {
        Arc::new(Self {
            places,
            drivers,
            supervising: keeping::Supervising::new(means.controller.clone()),
            means,
            machines: Arc::default(),
            open: Mutex::default(),
        })
    }

    /// The harness of a name, by the package it is driven by. One to drive an agent by whose
    /// dependencies cannot be installed fails for that: to go on would only try it again.
    async fn finds(
        &self,
        name: &str,
        wanted: Wanted,
    ) -> Result<Option<Found<DiscoveredPlugin>>, Failure> {
        let found = waited(|| finding::drivers(&self.places, Kind::Harness));
        let one = named(&self.places, &found, name).map_err(bad)?;
        let Some((nearest, command, harness)) = one else {
            return Ok(None);
        };
        let places = &self.places;
        let behind: Vec<_> = found.behind(nearest).collect();
        let python = Hosting::Brought(places.clone());
        let driven = self.drivers.first(places, nearest, behind, &python, wanted);
        let (driver, said) = driven.await;
        if let Err(Unusable::Uninstalled(why)) = said {
            return Err(why);
        }
        Ok(Some((driver.plugin.clone(), command, harness)))
    }

    /// Whether what the driver of a harness depends on is still to be installed, which whoever
    /// drives it does first.
    pub async fn is_unprepared(&self, name: &str) -> bool {
        let found = plugins::waited(|| finding::drivers(&self.places, Kind::Harness));
        let Some((driver, ..)) = named(&self.places, &found, name).ok().flatten() else {
            return false;
        };
        let python = Hosting::Brought(self.places.clone()).python(driver).await;
        plugins::is_unprepared(&self.places, driver, &python)
    }

    /// The package a harness is driven by; None for one that was added, or for none.
    pub async fn driver(&self, name: &str) -> Option<DiscoveredPlugin> {
        let (plugin, command, _) = self.finds(name, Wanted::Known).await.ok()??;
        command.is_none().then_some(plugin)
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
    async fn driving(&self, plugin: &DiscoveredPlugin) -> Result<Using, Failure> {
        self.drivers.using(plugin).await
    }

    /// What the driver of a package says it is, or None where it does not.
    async fn info(&self, plugin: &DiscoveredPlugin) -> Option<Arc<DriverInfo>> {
        self.drivers.info(plugin).await.ok()?
    }

    /// What it said last, which nobody waits for.
    fn known(&self, plugin: &DiscoveredPlugin) -> Option<Arc<DriverInfo>> {
        self.drivers.known(plugin)
    }

    /// What reaches other machines, and starts the CLIs of every driver.
    fn controller(&self) -> Option<&Arc<dyn Controller>> {
        self.means.controller.as_ref()
    }

    /// Ends the processes nobody uses, and the others once nobody does.
    pub fn rests(&self) {
        self.drivers.rests();
    }

    /// Ends every process.
    pub async fn close(&self) {
        self.drivers.close().await;
    }
}

#[async_trait]
impl Agents for Arc<Harnesses> {
    async fn open(&self, spec: &str, how: How) -> Result<Arc<dyn AgentDriver>, Failure> {
        let prices = self.means.prices.as_ref().map(|one| one()).transpose()?;
        let nous = match (&how.nous, &self.means.nous) {
            (Some(nous), _) => Some(nous.clone()),
            (None, Some(books)) => Some(books.read()?),
            (None, None) => None,
        };
        let (route, named) = self.entry(spec, nous.as_deref())?;
        let refused = |why: Failure| {
            if why.kind != ErrorKind::HarnessUnrecoverable.as_str() {
                return why;
            }
            let message = format!("{spec}: {}", why.message);
            Failure { message, ..why }
        };
        let none = || bad(format!("{} is no harness.", route.harness));
        let found = self.finds(&route.harness, Wanted::Driven).await;
        let found = found.map_err(refused)?;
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
            taken_as: std::sync::Mutex::default(),
        };
        let plainly = walk::plainly(Permission {
            preset: Preset::WorkspaceWrite,
            network: true,
            granular: None,
        });
        let told = walk::admits(&who, &who.own, (&who.own.model, &who.own.effort), &plainly).await;
        told.map_err(|why| {
            let is_named = why.message.starts_with(&format!("{}=", who.name));
            if is_named {
                given_as(&who, &who.how.role, why)
            } else {
                refused(why)
            }
        })?;
        Ok(Arc::new(Driver::of(who)))
    }
}

fn said(at: &Path) -> String {
    at.to_string_lossy().into_owned()
}

/// Where the conversations of a session are kept, or None for one whose are not to be.
fn kept(sessions: &Path) -> Option<&Path> {
    Some(sessions).filter(|one| !one.as_os_str().is_empty())
}

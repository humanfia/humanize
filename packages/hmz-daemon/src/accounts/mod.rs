//! The accounts agents run as: what each CLI's driver says of making one, the store of those
//! made, and what each was last said to run.

pub mod drivers;
pub mod known;
pub mod login;
pub mod models;
pub mod profile;
pub mod store;

use std::sync::Arc;

use hmz_wire::harness::{Account, Model, Way};

use crate::api::{DaemonApp, Part};
use crate::places::Places;
use crate::rpc::RpcError;
use crate::seam::{Failure, reach};

use drivers::{Drivers, Told};
use known::Known;
use models::Catalogue;
use profile::ways;
use store::{Saved, Store, Variables};

/// The accounts of this machine, as its daemon keeps them.
pub struct Accounts {
    places: Places,
    pub drivers: Arc<Drivers>,
    pub store: Store,
    pub catalogue: Catalogue,
    /// Held while an account is written, so that of two making one, one finds it made.
    pub writing: tokio::sync::Mutex<()>,
}

impl Part for Accounts {
    fn new(app: &DaemonApp) -> Self {
        Self::over(app.places.clone())
    }
}

impl reach::Accounts for Accounts {
    fn find(&self, harness: &str, name: &str) -> Result<Option<Account>, Failure> {
        reach::Accounts::find(&self.store, harness, name)
    }
}

impl reach::Models for Accounts {
    fn offered(&self, harness: &str, account: &str) -> Option<reach::Offered> {
        reach::Models::offered(&self.catalogue, harness, account)
    }
}

impl Accounts {
    pub fn over(places: Places) -> Self {
        Self {
            drivers: Drivers::new(places.clone()),
            store: Store::new(places.clone()),
            catalogue: Catalogue::new(&places),
            writing: tokio::sync::Mutex::default(),
            places,
        }
    }

    pub fn known(&self) -> Known {
        Known::read(&self.places)
    }

    /// Every harness and what its driver says of it, in order.
    pub async fn told(&self) -> Vec<Told> {
        self.drivers.told(&self.known()).await
    }

    /// The harness of a name, and what its driver says of it, or None where there is none.
    pub async fn harness(&self, name: &str) -> Result<Option<Told>, RpcError> {
        let known = self.known();
        let Some(harness) = known.named(name) else {
            return Ok(None);
        };
        let info = self.drivers.info(harness).await?;
        Ok(Some(Told {
            harness: harness.clone(),
            info: Some(info),
        }))
    }

    /// Asks a harness what it runs as an account, "" for the machine's own, and keeps the answer.
    /// Why it would not say holds nothing the account does. What one gone or corrected meanwhile
    /// runs is not kept.
    pub async fn ask(&self, one: &Told, account: &Saved) -> Result<Vec<Model>, String> {
        let kept = self.catalogue.kept(one.id(), &account.name);
        let handed = self.store.handed(account);
        let models = self.drivers.models(one, handed, !kept.is_empty()).await;
        let models = models.map_err(|why| hushed(&why.message, &account.env))?;
        let _writing = self.writing.lock().await;
        let same = self.store.find(one.id(), &account.name).as_ref() == Some(account);
        if let (Some(models), true) = (models, same) {
            self.catalogue.keep(one.id(), &account.name, &models)?;
        }
        Ok(self.catalogue.kept(one.id(), &account.name))
    }
}

/// The way in of a name a harness offers.
pub fn way_of(one: &Told, name: &str) -> Option<Way> {
    let info = one.info.as_ref()?;
    let ways = ways(&info.profile, info.accounts.as_ref());
    ways.into_iter().find(|way| way.name == name)
}

/// The other harnesses an account could be run as, in order.
pub fn serves<'a>(env: &Variables, cli: &str, told: &'a [Told]) -> Vec<&'a str> {
    let others = told.iter().filter(|one| one.id() != cli);
    let others = others.filter(|one| {
        let profile = one.profile();
        profile.is_some_and(|profile| profile::serves(env, profile).is_some())
    });
    others.map(Told::id).collect()
}

/// A line without what the variables of an account hold.
fn hushed(said: &str, env: &Variables) -> String {
    /// One shorter stands in words that are nobody's secret.
    const TELLING: usize = 4;
    let mut held: Vec<&str> = env.iter().map(|one| one.1).collect();
    held.retain(|value| value.len() >= TELLING);
    held.sort_by_key(|value| std::cmp::Reverse(value.len()));
    held.iter()
        .fold(said.to_owned(), |said, value| said.replace(value, "***"))
}

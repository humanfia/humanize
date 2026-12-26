//! The accounts agents run as: what each CLI's driver says of making one, the store of those
//! made, and what each was last said to run.

pub mod drivers;
pub mod known;
pub mod login;
pub mod profile;
pub mod store;

use std::sync::Arc;
use std::time::SystemTime;

use hmz_wire::harness::{Account, Model, Way};

use crate::api::{DaemonApp, Part};
use crate::catalogue::models::{self, Catalogue};
use crate::places::Places;
use crate::rpc::RpcError;
use crate::seam::{Failure, reach};

use drivers::{Drivers, Told};
use known::{Known, Source};
use profile::{UNSAID, ways};
use store::{Saved, Store, Variables};

/// The accounts of this machine, as its daemon keeps them.
pub struct Accounts {
    places: Places,
    pub drivers: Arc<Drivers>,
    pub store: Store,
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
        let kept = models::kept(&self.places, harness, account);
        let asked = kept.asked.split('T').next().unwrap_or_default().to_owned();
        (!kept.models.is_empty()).then_some(reach::Offered {
            models: kept.models,
            asked,
        })
    }
}

impl Accounts {
    pub fn over(places: Places) -> Self {
        Self::told_by(places, Arc::new(reach::SystemClock))
    }

    /// Those whose drivers are waited for by `clock`.
    pub fn told_by(places: Places, clock: Arc<dyn reach::Clock>) -> Self {
        Self {
            drivers: Drivers::over(places.clone(), clock),
            store: Store::new(places.clone()),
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
            let there = known.there(name).map_err(RpcError::bad_request);
            return there.map(|_| None);
        };
        let info = self.drivers.info(harness).await?;
        Ok(Some(Told {
            harness: harness.clone(),
            info: Some(info),
            pending: false,
            passing: false,
        }))
    }

    /// Asks a harness what it runs as an account, "" for the machine's own, and keeps the answer.
    /// Why it would not say holds nothing the account does. What one gone or corrected meanwhile
    /// runs is not kept.
    pub async fn ask(&self, one: &Told, account: &Saved) -> Result<Vec<Model>, String> {
        let places = &self.places;
        let kept = models::kept(places, one.id(), &account.name).models;
        let handed = self.store.handed(account);
        let models = self.drivers.models(one, handed, !kept.is_empty()).await;
        let models = models.map_err(|why| hushed(&why.message, &account.env))?;
        let _writing = self.writing.lock().await;
        let same = self.store.find(one.id(), &account.name).as_ref() == Some(account);
        if let (Some(models), true) = (models, same) {
            let now = SystemTime::now();
            let keeping = models::keep(places, one.id(), &account.name, Some(models), now);
            keeping.map_err(|why| why.to_string())?;
        }
        Ok(models::kept(places, one.id(), &account.name).models)
    }

    /// What an account may be run at, and when it was last asked: the models it said, or what is
    /// known of a harness never asked.
    pub fn offered(&self, one: &Told, account: &str) -> Catalogue {
        let mut kept = models::kept(&self.places, one.id(), account);
        if let Some(info) = &one.info {
            let named = match (&one.harness.source, &info.models) {
                // One, for an agent on it to be configured at all.
                (Source::Added(_), _) => &[UNSAID.to_owned()][..],
                (Source::Driver(_), Some(listing)) => &listing.advisory,
                (Source::Driver(_), None) => &[],
            };
            let swarms = info.profile.swarms == Some(true);
            kept.models = kept.offered(named, &info.profile.efforts, swarms);
        }
        kept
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

//! The nous book as it was once read, with what the drivers of the harnesses it names say.

use std::collections::BTreeMap;
use std::sync::Arc;

use hmz_wire::harness::Usage;

use super::book::Book;
use super::names::{parts, reads};
use super::routes::{Profiles, entry, harnesses, reachable};
use super::seen::Seen;
use super::turn::Turn;
use super::walk::{Means, Walk};
use crate::accounts::Accounts;
use crate::accounts::drivers::{Told, added};
use crate::accounts::known::{Harness, Known, Source};
use crate::api::{DaemonApp, Part};
use crate::harness;
use crate::harness::spec::{AUTO, parted};
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::reach::{self, Clock, Picked, Prices, Route, SystemClock};
use crate::session::lock;
use crate::store::settings;

/// Reads the book, and holds what this process has seen of each nous for every reading.
pub struct Reader {
    accounts: Arc<Accounts>,
    seen: Arc<Seen>,
    clock: Arc<dyn Clock>,
}

/// What agents are driven by in a process of their own: the book, the accounts and what those were
/// offered, as each stands when an agent is opened.
pub fn driven(places: Places) -> harness::Means {
    let accounts = Arc::new(Accounts::over(places));
    let (store, catalogue) = (accounts.store.clone(), accounts.catalogue.clone());
    let reader = Arc::new(Reader::over(accounts, Arc::new(SystemClock)));
    harness::Means {
        nous: Some(reader.reads(None)),
        accounts: Some(Arc::new(store)),
        models: Some(Arc::new(catalogue)),
        ..harness::Means::default()
    }
}

impl Part for Reader {
    fn new(app: &DaemonApp) -> Self {
        Self::over(app.part(), Arc::new(SystemClock))
    }
}

impl Reader {
    pub fn over(accounts: Arc<Accounts>, clock: Arc<dyn Clock>) -> Self {
        Self {
            accounts,
            seen: Arc::default(),
            clock,
        }
    }

    /// Reads the book for each agent as it is opened. `prices` is what [`Self::read`] is given.
    pub fn reads(self: Arc<Self>, prices: Option<Arc<dyn Prices>>) -> harness::ReadsNous {
        Arc::new(move |harnesses, root| {
            let (reader, prices) = (self.clone(), prices.clone());
            Box::pin(async move {
                let said = async |known: Known| {
                    let all = known.iter().map(|one| tells(&harnesses, one));
                    futures_util::future::join_all(all).await
                };
                let read = reader.reading(&[&root], prices, said).await;
                Ok(Arc::new(read) as Arc<dyn reach::Nous>)
            })
        })
    }

    /// The book as it is written now: nothing for settings that cannot be read.
    pub fn book(&self, known: &Known) -> Book {
        let settings = settings::read(&self.accounts.store.places().settings_toml());
        Book::read(&settings, known)
    }

    /// Reads the book for turns at `roots`, asking the driver of every harness they may come to
    /// what it is. `prices` is what the `cost` strategy goes by, as they stand now: a list that
    /// may change says of no quote that it is all of it.
    pub async fn read(&self, roots: &[&str], prices: Option<Arc<dyn Prices>>) -> Reading {
        let told = async |known: Known| self.accounts.drivers.told(&known).await;
        self.reading(roots, prices, told).await
    }

    async fn reading(
        &self,
        roots: &[&str],
        prices: Option<Arc<dyn Prices>>,
        told: impl AsyncFnOnce(Known) -> Vec<Told>,
    ) -> Reading {
        let prices = prices.map(|one| one.pinned().unwrap_or(one));
        let known = self.accounts.known();
        let book = self.book(&known);
        let named = harnesses(&book, &known, roots);
        let named = known.iter().filter(|one| named.contains(&one.id)).cloned();
        let told = told(Known::new(named.collect())).await;
        let told = told.into_iter().filter_map(|one| {
            let info = one.info?;
            Some((one.harness.id, info))
        });
        Reading {
            book: Arc::new(book),
            known: Arc::new(known),
            profiles: Arc::new(Profiles(told.collect())),
            means: Means {
                seen: self.seen.clone(),
                clock: self.clock.clone(),
                draws: Arc::new(rand::random),
                price: Arc::new(move |name| price(prices.as_deref()?, name)),
            },
        }
    }
}

/// What the driver of a harness says of it, asked in these processes.
async fn tells(harnesses: &harness::Harnesses, harness: &Harness) -> Told {
    let info = match &harness.source {
        Source::Driver(plugin) => harnesses.info(plugin).await.ok(),
        Source::Added(_) => Some(Arc::new(added(&harness.id))),
    };
    let harness = harness.clone();
    Told { harness, info }
}

/// What a million tokens in and as many out cost at a nous, or None where that is not known.
fn price(prices: &dyn Prices, name: &str) -> Option<f64> {
    let (_, rest) = name.split_once('/')?;
    let each = ["input", "output"].map(|kind| (kind.to_owned(), 1_000_000.0));
    let tokens = Usage {
        kinds: BTreeMap::from(each),
        ..Usage::default()
    };
    let quote = prices.quote(parted(rest).0, &tokens).ok()?;
    quote.complete.then_some(quote.dollars)
}

#[derive(Clone)]
pub struct Reading {
    pub book: Arc<Book>,
    pub known: Arc<Known>,
    pub profiles: Arc<Profiles>,
    pub means: Means,
}

/// A concrete nous as a route: its effort is the one it names, "" for none.
pub fn route(name: &str) -> Route {
    let one = parts(name);
    let effort = if one.effort == AUTO { "" } else { one.effort };
    Route {
        nous: name.to_owned(),
        harness: one.harness.to_owned(),
        provider: one.account.to_owned(),
        model: one.model.to_owned(),
        effort: effort.to_owned(),
    }
}

fn refused(why: String) -> Failure {
    Failure::refused(400, why)
}

impl reach::Nous for Reading {
    fn walk(&self, root: &str) -> Result<Box<dyn reach::Walk>, Failure> {
        self.carries(root, &Picked::default())
    }

    fn carries(&self, root: &str, picked: &Picked) -> Result<Box<dyn reach::Walk>, Failure> {
        entry(&self.book, &self.known, root).map_err(refused)?;
        let root = reads(&self.known, root).unwrap_or_else(|| root.to_owned());
        let landed = lock(&picked.0).clone();
        let walk = Walk::new(&root, self.book.clone(), self.means.clone(), landed);
        Ok(Box::new(Turn::new(
            self.means.clone(),
            walk,
            picked.clone(),
        )))
    }

    fn routes(&self, root: &str) -> Result<Vec<Route>, Failure> {
        let found = reachable(&self.book, &self.known, &self.profiles, root).map_err(refused)?;
        let routes = found.iter().map(|name| route(name));
        Ok(routes.collect())
    }
}

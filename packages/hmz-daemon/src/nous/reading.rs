//! The nous book as it was once read, with what the drivers of the harnesses it names say.

use std::collections::{BTreeMap, BTreeSet};
use std::os::unix::fs::MetadataExt;
use std::path::Path;
use std::sync::{Arc, Mutex};

use crate::wire::harness::Usage;
use async_trait::async_trait;
use serde_json::Value;

use super::book::Book;
use super::names::{parts, reads};
use super::routes::{Profiles, entry, harnesses, passed, reachable};
use super::seen::Seen;
use super::turn::Turn;
use super::walk::{Means, Walk};
use crate::accounts::Accounts;
use crate::accounts::known::Known;
use crate::api::{DaemonApp, Part};
use crate::harness;
use crate::harness::spec::{AUTO, parted};
use crate::seam::Failure;
use crate::seam::reach::{self, Clock, Picked, Prices, Reached, Route, SystemClock};
use crate::session::lock;
use crate::store::settings;

/// Reads the book, and holds what this process has seen of each nous for every reading.
pub struct Reader {
    accounts: Arc<Accounts>,
    seen: Arc<Seen>,
    clock: Arc<dyn Clock>,
    /// The settings as they were last read, and the file they were read of.
    settings: Mutex<Option<(Option<Written>, Arc<Value>)>>,
}

/// Which file the settings were, and as of when: any that is written differs.
type Written = (u64, u64, (i64, i64), (i64, i64));

fn written(at: &Path) -> Option<Written> {
    let held = at.metadata().ok()?;
    let changed = (held.ctime(), held.ctime_nsec());
    Some((
        held.ino(),
        held.len(),
        (held.mtime(), held.mtime_nsec()),
        changed,
    ))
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
            settings: Mutex::default(),
        }
    }

    /// What agents are driven by in this process: the book, the accounts and what those were
    /// offered, each as it stands when it is asked.
    pub fn means(self: &Arc<Self>) -> harness::Means {
        harness::Means {
            nous: Some(self.clone()),
            accounts: Some(self.accounts.clone()),
            models: Some(self.accounts.clone()),
            clock: self.clock.clone(),
            ..harness::Means::default()
        }
    }

    /// The settings, read again only where they were written since: nothing for ones that cannot
    /// be read.
    fn settings(&self) -> Arc<Value> {
        let at = self.accounts.store.places().settings_toml();
        // Before they are read: what is written meanwhile is read again.
        let now = written(&at);
        let mut held = lock(&self.settings);
        if let Some((_, read)) = held.as_ref().filter(|one| one.0 == now) {
            return read.clone();
        }
        let read = Arc::new(settings::read(&at));
        *held = Some((now, read.clone()));
        read
    }

    /// The book as it is written now.
    pub fn book(&self, known: &Known) -> Book {
        Book::read(&self.settings(), known)
    }

    /// Reads the book, asking nobody anything.
    pub fn read(&self) -> Reading {
        let known = Known::of(self.accounts.store.places(), &self.settings());
        Reading {
            book: Arc::new(self.book(&known)),
            known: Arc::new(known),
            accounts: self.accounts.clone(),
            means: Means {
                seen: self.seen.clone(),
                clock: self.clock.clone(),
                draws: Arc::new(rand::random),
                price: Arc::new(|_| None),
            },
        }
    }
}

impl reach::Books for Reader {
    fn read(&self) -> Result<Arc<dyn reach::Nous>, Failure> {
        Ok(Arc::new(Self::read(self)))
    }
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
    /// Whose drivers say what the harnesses it names are.
    pub accounts: Arc<Accounts>,
    pub means: Means,
}

impl Reading {
    /// What the driver of every harness a turn at any of `roots` may come to says of it.
    async fn profiles(&self, roots: &[String]) -> Profiles {
        let named = roots
            .iter()
            .flat_map(|root| harnesses(&self.book, &self.known, root));
        let named: BTreeSet<_> = named.collect();
        let named = self.known.iter().filter(|one| named.contains(&one.id));
        let named = Known::new(named.cloned().collect());
        let mut said = Profiles::default();
        for one in self.accounts.drivers.told(&named).await {
            match one.info {
                Some(info) => {
                    said.known.insert(one.harness.id, info);
                }
                None if one.passing => {
                    said.unsaid.insert(one.harness.id);
                }
                None => {}
            }
        }
        said
    }

    /// Everywhere a turn at `root` may be taken, where that is what the drivers say.
    pub fn among(&self, profiles: &Profiles, root: &str) -> Result<Vec<Reached>, Failure> {
        let found = reachable(&self.book, &self.known, profiles, root).map_err(refused)?;
        let reached = found.iter().map(|name| {
            let route = route(name);
            let unsaid = profiles.unsaid.contains(&route.harness);
            Reached { route, unsaid }
        });
        Ok(reached.collect())
    }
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

#[async_trait]
impl reach::Nous for Reading {
    fn walk(&self, root: &str) -> Result<Box<dyn reach::Walk>, Failure> {
        self.carries(root, &Picked::default(), None)
    }

    /// One nobody wrote down, or taken away since, is walked nowhere.
    fn carries(
        &self,
        root: &str,
        picked: &Picked,
        prices: Option<Arc<dyn Prices>>,
    ) -> Result<Box<dyn reach::Walk>, Failure> {
        let root = reads(&self.known, root).unwrap_or_else(|| root.to_owned());
        let landed = lock(&picked.0).clone();
        let mut means = self.means.clone();
        if let Some(prices) = prices {
            // As they stand now: a list that may change says of no quote that it is all of it.
            let prices = prices.pinned().unwrap_or(prices);
            means.price = Arc::new(move |name| price(&*prices, name));
        }
        let walk = Walk::new(&root, self.book.clone(), means.clone(), landed);
        Ok(Box::new(Turn::new(means, walk, picked.clone())))
    }

    async fn routes(&self, roots: &[String]) -> Vec<Result<Vec<Reached>, Failure>> {
        let profiles = self.profiles(roots).await;
        let each = roots.iter().map(|root| self.among(&profiles, root));
        each.collect()
    }

    fn entry(&self, root: &str) -> Result<Route, Failure> {
        let first = entry(&self.book, &self.known, root).map_err(refused)?;
        Ok(route(&first))
    }

    fn candidates(&self, root: &str) -> Result<Vec<Route>, Failure> {
        let found = passed(&self.book, &self.known, root);
        Ok(found.iter().map(|name| route(name)).collect())
    }
}

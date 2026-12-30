//! The price list this machine keeps: fetched, refreshed, and read.

use std::collections::HashMap;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use crate::wire::harness::Usage as Tokens;
use crate::wire::pyjson;
use serde_json::Value;
use tokio::sync::watch;
use tokio_util::sync::CancellationToken;

use super::published::{PriceError, kept, trimmed};
use super::source::{Answer, Reading, named};
use super::{Listing, fresh, loose};
use crate::harness::Reads;
use crate::places::{Places, atomic_write};
use crate::seam::Failure;
use crate::seam::money::Counting;
use crate::seam::reach::{Clock, Prices, Quote};
use crate::session::lock;
use crate::watch::bill::{Kinds, Priced, Pricing};

/// The one file OpenLLMPrices is over.
const SOURCE: &str = "https://openllmprices.com/data/prices.json";
/// The setting that names another source, or turns fetching off.
const SETTING: &str = "prices";
/// How long a fetch may take, and how long a run held to a cost waits for one.
const WAITING: Duration = Duration::from_secs(20);
/// How long a source is left alone once it was asked.
const LEFT_ALONE: Duration = Duration::from_secs(3600);
/// How old a copy beside the list must be to be of a process that died writing it.
const ABANDONED: Duration = Duration::from_secs(600);

const READING: Reading = Reading {
    patience: WAITING,
    most: 64 << 20,
    plain: false,
};

/// The list as this process fetches and reads it, one to a process.
///
/// Fetching never stands in a run's way: what goes wrong with it leaves what is kept serving. Save
/// a list that gives a price that is no finite number: it is not kept, and nothing is priced
/// until its source says something else.
pub struct PriceList {
    places: Places,
    clock: Arc<dyn Clock>,
    reading: Reading,
    state: Mutex<State>,
    /// Whether a fetch is under way.
    fetching: watch::Sender<bool>,
}

#[derive(Default)]
struct State {
    /// When each source was last asked.
    tried: HashMap<String, Instant>,
    /// Why the list each source last gave was refused.
    refused: HashMap<String, PriceError>,
    read: Option<Read>,
}

/// What was last read off the disk, and when that was written.
struct Read(Option<SystemTime>, Result<Arc<Listing>, PriceError>);

/// A fetch under way, over once this is dropped.
struct Going(watch::Sender<bool>);

impl Drop for Going {
    fn drop(&mut self) {
        self.0.send_replace(false);
    }
}

impl PriceList {
    pub fn new(places: Places, clock: Arc<dyn Clock>) -> Arc<Self> {
        Self::reading(places, clock, READING)
    }

    fn reading(places: Places, clock: Arc<dyn Clock>, reading: Reading) -> Arc<Self> {
        Arc::new(Self {
            places,
            clock,
            reading,
            state: Mutex::default(),
            fetching: watch::Sender::new(false),
        })
    }

    fn source(&self) -> Option<String> {
        named(&self.places, SETTING, SOURCE)
    }

    fn is_fresh(&self) -> bool {
        fresh(&self.places.prices_json(), self.clock.wall())
    }

    /// Whether the list kept is stale or missing, and may be fetched: what a check that fetches
    /// nothing says of prices is then not what a start would be priced by.
    pub fn due(&self) -> bool {
        !self.is_fresh() && self.source().is_some()
    }

    /// Fetches the list in the background where what is kept is stale, each source at most once
    /// an hour, or sooner where the list it gave was refused.
    pub fn refresh(self: &Arc<Self>) {
        if !self.is_fresh()
            && let Some((source, going)) = self.begins()
        {
            let list = self.clone();
            tokio::spawn(async move {
                list.fetch(&source).await;
                drop(going);
            });
        }
    }

    /// Fetches the list now, however new what is kept is, and says whether what is kept is now
    /// what its source says.
    pub async fn fetched(&self) -> bool {
        let Some((source, _going)) = self.begins() else {
            return false;
        };
        self.fetch(&source).await
    }

    /// Takes up a fetch, where fetching is not turned off, under way, or too soon again.
    fn begins(&self) -> Option<(String, Going)> {
        let source = self.source()?;
        let now = self.clock.now();
        let mut state = lock(&self.state);
        let tried = state.tried.get(&source);
        let is_soon = tried.is_some_and(|at| now.duration_since(*at) < LEFT_ALONE);
        if *self.fetching.borrow() || is_soon && !state.refused.contains_key(&source) {
            return None;
        }
        state.tried.insert(source.clone(), now);
        self.fetching.send_replace(true);
        Some((source, Going(self.fetching.clone())))
    }

    /// Brings a stale or missing list up to date for a run that a cost is to hold, which waits
    /// for as long as the fetch may take and until it is `stopped`; says whether there is a list
    /// to price by.
    pub async fn ready(self: &Arc<Self>, stopped: &CancellationToken) -> Result<bool, PriceError> {
        if self.due() {
            self.refresh();
            let mut fetching = self.fetching.subscribe();
            tokio::select! {
                _ = fetching.wait_for(|one| !one) => {}
                () = self.clock.sleep(WAITING) => {}
                () = stopped.cancelled() => {}
            }
        }
        Ok(!self.read()?.is_empty())
    }

    /// The reading a run is priced by for as long as it goes: of a list brought up to date first
    /// where a cost is to hold it (`capped`), and else as it is kept, a stale one fetched
    /// meanwhile.
    pub async fn for_run(
        self: &Arc<Self>,
        capped: bool,
        stopped: &CancellationToken,
    ) -> Result<Arc<Listing>, PriceError> {
        if capped {
            self.ready(stopped).await?;
        } else {
            self.refresh();
        }
        self.read()
    }

    /// The list as it is kept now, which reaches for nothing. Empty where none is.
    pub fn read(&self) -> Result<Arc<Listing>, PriceError> {
        let source = self.source().unwrap_or_default();
        let at = self.places.prices_json();
        let written = std::fs::metadata(&at).and_then(|one| one.modified()).ok();
        let mut state = lock(&self.state);
        if let Some(why) = state.refused.get(&source) {
            return Err(why.clone());
        }
        if let Some(Read(when, read)) = &state.read
            && *when == written
        {
            return read.clone();
        }
        let read = kept(&self.held(), &at).map(Arc::new);
        state.read = Some(Read(written, read.clone()));
        read
    }

    /// The list as it is kept now, whatever is fetched since; None where there is none.
    pub fn pinned(&self) -> Option<Arc<dyn Prices>> {
        let listing = self.read().ok().filter(|one| !one.is_empty())?;
        Some(listing)
    }

    /// Gives each agent the list as it is kept when it is opened, by which its drivers mark its
    /// requests; and where there is none yet, whatever there is as it is asked.
    pub fn reads(self: &Arc<Self>) -> Reads<dyn Prices> {
        let list = self.clone();
        Arc::new(move || Ok(list.pinned().unwrap_or_else(|| list.clone())))
    }

    /// The file as it was written, or nothing.
    fn held(&self) -> Value {
        let read = std::fs::read(self.places.prices_json()).ok();
        read.and_then(|said| loose::read(&said)).unwrap_or_default()
    }

    /// Reads the source and keeps what it says, or leaves what is kept as it was.
    async fn fetch(&self, source: &str) -> bool {
        self.sweeps();
        let held = self.held();
        // Asked by the tag of its own answer alone: another source's would date that one's
        // prices forward as this one's.
        let of = |key: &str| held.get(key).and_then(Value::as_str).unwrap_or("");
        let etag = if of("source") == source {
            of("etag")
        } else {
            ""
        };
        let at = self.places.prices_json();
        let (said, etag) = match self.reading.read(source, etag).await {
            Ok(Answer::Said(said, etag)) => (said, etag),
            Ok(Answer::Unchanged) => {
                let kept = std::fs::File::options().write(true).open(&at);
                let _ = kept.and_then(|one| one.set_modified(self.clock.wall()));
                lock(&self.state).refused.remove(source);
                return true;
            }
            Err(_) => return false,
        };
        let since = self.clock.wall().duration_since(UNIX_EPOCH);
        let fetched = since.map_or(0.0, |one| one.as_secs_f64());
        let Some(said) = loose::read(&said) else {
            return false;
        };
        let kept = match trimmed(&said, source, &etag, fetched) {
            Ok(Some(kept)) => kept,
            Ok(None) => return false,
            Err(why) => {
                let why = PriceError(format!("the price list at {source} {why}"));
                lock(&self.state).refused.insert(source.to_owned(), why);
                return false;
            }
        };
        let kept = pyjson::dumps(&kept, pyjson::Style::DEFAULT);
        let mut state = lock(&self.state);
        state.refused.remove(source);
        // Whatever the time of the file says, the next read is of this one.
        state.read = None;
        atomic_write(&at, kept.as_bytes(), 0o600).is_ok()
    }

    /// Takes away the copies a process that died writing the list left beside it.
    fn sweeps(&self) {
        let beside = std::fs::read_dir(&self.places.machine);
        for one in beside.into_iter().flatten().flatten() {
            let name = one.file_name();
            let name = name.to_string_lossy();
            let is_copy = name.starts_with("prices.json.")
                || name.starts_with(".prices.json.")
                    && (name.ends_with(".new") || name.ends_with(".hmz-tmp"));
            let written = one.metadata().and_then(|one| one.modified());
            let age = written.map(|at| self.clock.wall().duration_since(at));
            if is_copy && matches!(age, Ok(Ok(age)) if age > ABANDONED) {
                let _ = std::fs::remove_file(one.path());
            }
        }
    }
}

/// The list as it stands whenever it is asked, for an agent no run drives.
impl Prices for PriceList {
    fn quote(&self, model: &str, tokens: &Tokens) -> Result<Quote, Failure> {
        match self.read() {
            // A floor at best: the requests may have been marked by another list, or by none.
            Ok(listing) => Ok(Quote {
                complete: false,
                counting: Counting::Unknown,
                ..listing.quote(model, tokens)?
            }),
            // What nobody can read a price of is more than any limit on it.
            Err(_) => Ok(Quote {
                dollars: f64::INFINITY,
                complete: false,
                counting: Counting::Unknown,
            }),
        }
    }

    fn sheet(&self) -> Value {
        self.read().unwrap_or_default().sheet()
    }

    fn pinned(&self) -> Option<Arc<dyn Prices>> {
        // The method of the list itself.
        Self::pinned(self)
    }
}

/// The list as it stands whenever it is asked, for a figure that is only shown.
impl Pricing for PriceList {
    fn now(&self) -> Arc<dyn Priced> {
        match self.read() {
            Ok(listing) => listing,
            Err(_) => Arc::new(Unread),
        }
    }
}

impl Priced for Listing {
    fn tiered(&self, request: &Kinds, model: &str, hour: f64, tier: &str) -> Kinds {
        let request = request.iter().map(|(kind, one)| (kind.as_str(), *one));
        let request: Vec<_> = request.collect();
        let marked = Self::tiered(self, &request, model, hour, tier, "");
        marked.into_iter().collect()
    }

    fn cost(&self, model: &str, tokens: &Tokens) -> Option<f64> {
        let came = self.reckon(model, &tokens.into());
        came.priced.then_some(came.dollars)
    }
}

/// The prices of a list that cannot be read, by which nobody can say what anything came to.
struct Unread;

impl Priced for Unread {
    fn tiered(&self, _request: &Kinds, _model: &str, _hour: f64, _tier: &str) -> Kinds {
        Kinds::new()
    }

    fn cost(&self, _model: &str, _tokens: &Tokens) -> Option<f64> {
        Some(f64::INFINITY)
    }
}

impl From<PriceError> for Failure {
    fn from(why: PriceError) -> Self {
        Self::refused(400, why.0)
    }
}

#[cfg(test)]
mod tests;

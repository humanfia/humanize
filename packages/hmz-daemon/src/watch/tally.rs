//! What a run has cost, read from the logs the CLIs it drives keep.
//!
//! A harness says what a turn cost as the turn ends, and a turn is minutes long; its CLI writes
//! each request down as it goes. What is read is all that was spent, so that a log read twice
//! counts nothing twice.

use std::collections::{BTreeMap, BTreeSet, HashMap};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use crate::wire::harness::{DriverInfo, ErrorKind, TallyEntry};
use tokio::time::Instant;

use super::bill::{Bill, Kinds, Priced, Pricing, Source, Total, Unpriced};
use super::logs;
use crate::session::lock;
use crate::trace::drivers::{Logs, home};

/// The kind that stands for one-hour cache writes, which are part of the cache writes and differ
/// from the rest only in their price.
const HOUR: &str = "1h";
/// How much of a log that is unless told otherwise, in bytes.
const AT_ONCE: usize = 1 << 20;
/// How often in a row a driver may fail to read some rows before each is asked of apart.
const PATIENCE: u32 = 3;
/// How long a driver that did not start is left alone.
const AGAIN: Duration = Duration::from_secs(60);

/// One session of a run, and what its logs are found by.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Seen {
    /// What the run names it, `<agent>/<n>`.
    pub key: String,
    /// The agent whose it is.
    pub agent: String,
    pub harness: String,
    /// What it runs at, for a row that does not say.
    pub model: String,
    /// The kinds of token its harness counts.
    pub counts: BTreeSet<String>,
    /// What the harness has called it so far, each a log to read.
    pub idents: BTreeSet<String>,
    /// The directory its logs are kept in, laid out as its CLI's home, or "" for that home.
    pub kept: String,
    /// When the run opened it, in epoch seconds. What a log holds of before is of another run,
    /// which this conversation was carried on from.
    pub since: f64,
}

/// Counts by kind; kinds priced at another tier among them, by the
/// names of the price list.
type Counts = BTreeMap<String, u64>;

fn adds(to: &mut Counts, more: &Counts) {
    for (kind, count) in more {
        *to.entry(kind.clone()).or_default() += count;
    }
}

#[derive(Default)]
struct Reading {
    path: PathBuf,
    at: u64,
    /// By model, in the order each was first spent on.
    spent: Vec<(String, Counts)>,
    /// The request the last row was of, for a harness whose names for one say only that a row is
    /// the one before it said again.
    last: Option<String>,
    /// How often in a row its driver would not read what comes next.
    failed: u32,
}

/// The logs of a run's sessions, as far as they were read.
pub struct Tally {
    pub sessions: Arc<Mutex<Vec<Seen>>>,
    prices: Arc<dyn Pricing>,
    /// About how much of a log is read and handed to its driver at once.
    pub at_once: usize,
    read: Vec<Reading>,
    /// Of each request whose name holds across every log, by harness: the most any row said of
    /// it, and the service tier the first row to name one gave.
    requests: HashMap<(String, String), (Counts, String)>,
    /// Which agents a log was opened of.
    reading: BTreeSet<String>,
    /// What each harness is, or when its driver last could not say.
    known: HashMap<String, Result<DriverInfo, Instant>>,
}

impl Tally {
    pub fn new(prices: Arc<dyn Pricing>) -> Self {
        Self {
            sessions: Arc::default(),
            prices,
            at_once: AT_ONCE,
            read: Vec::new(),
            requests: HashMap::new(),
            reading: BTreeSet::new(),
            known: HashMap::new(),
        }
    }

    /// Reads what was appended since, and says what it all comes to. What cannot be read now is
    /// left for the next time: what a run costs is no reason for anything to fail.
    pub async fn reads(&mut self, logs: &dyn Logs, bill: &Mutex<Bill>, now: impl Fn() -> f64) {
        let sessions = lock(&self.sessions).clone();
        for seen in sessions {
            let Some(info) = self.info(logs, &seen.harness).await else {
                continue;
            };
            let Some(tallying) = info.tally else { continue };
            let under = match seen.kept.as_str() {
                "" => home(&info.profile, |name| std::env::var_os(name)),
                kept => PathBuf::from(kept),
            };
            let (profile, idents) = (info.profile, seen.idents.clone());
            let found = tokio::task::spawn_blocking(move || {
                // Its own links are followed, and none below it.
                let under = under.canonicalize().ok()?;
                let each = idents.iter();
                let each = each.flat_map(|one| logs::found(&under, &profile, one));
                Some(each.collect::<Vec<_>>())
            });
            let mut opened = false;
            for path in found.await.ok().flatten().unwrap_or_default() {
                opened |= self.takes(logs, &seen, &path, tallying.everywhere).await;
            }
            if opened && self.reading.insert(seen.agent.clone()) {
                // Said once a log is being read: what a log never seen would say is no figure.
                let logged = tallying.kinds.iter().map(|one| one.0.clone());
                let kinds = seen.counts.iter().cloned().chain(logged);
                lock(bill).reports(&seen.agent, kinds.collect());
            }
        }
        self.says(bill, now());
    }

    /// Reads as `reads` does, of a run that is over: there is no later look to leave anything to.
    ///
    /// A driver that did not start is asked again, and a log whose driver fails on it is read
    /// again at once, until each of its rows was asked of apart.
    pub async fn ends(&mut self, logs: &dyn Logs, bill: &Mutex<Bill>, now: impl Fn() -> f64) {
        self.known.retain(|_, one| one.is_ok());
        for _ in 0..=PATIENCE {
            self.reads(logs, bill, &now).await;
            if self.read.iter().all(|one| one.failed == 0) {
                return;
            }
        }
    }

    /// What a harness is, asked of its driver once: one that does not start is started again only
    /// after a while, and not at every look.
    async fn info(&mut self, logs: &dyn Logs, harness: &str) -> Option<DriverInfo> {
        match self.known.get(harness) {
            Some(Ok(info)) => return Some(info.clone()),
            Some(Err(asked)) if asked.elapsed() < AGAIN => return None,
            _ => {}
        }
        let info = logs.info(harness).await;
        let known = info.clone().ok_or_else(Instant::now);
        self.known.insert(harness.to_owned(), known);
        info
    }

    fn says(&self, bill: &Mutex<Bill>, now: f64) {
        let mut totals: Vec<(&str, Counts)> = Vec::new();
        for (model, counts) in self.read.iter().flat_map(|one| &one.spent) {
            match totals.iter_mut().find(|one| one.0 == model) {
                Some(one) => adds(&mut one.1, counts),
                None => totals.push((model, counts.clone())),
            }
        }
        let mut bill = lock(bill);
        for (model, mut counts) in totals {
            let hour = counts.remove(HOUR).unwrap_or(0);
            let (tiered, kinds): (Counts, Counts) =
                counts.into_iter().partition(|one| one.0.contains('>'));
            let floats = |of: Counts| of.into_iter().map(|(kind, one)| (kind, one as f64));
            let total = Total {
                tokens: kinds.values().sum(),
                kinds: Some(floats(kinds).collect()),
                hour: hour as f64,
                tiered: floats(tiered).collect(),
            };
            bill.counts(Source::Read, model, total, now);
        }
    }

    /// Reads one log on, and answers whether it was there to read.
    async fn takes(&mut self, logs: &dyn Logs, seen: &Seen, path: &Path, everywhere: bool) -> bool {
        let at = self.read.iter().position(|one| one.path == path);
        let at = at.unwrap_or_else(|| {
            self.read.push(Reading {
                path: path.to_owned(),
                ..Reading::default()
            });
            self.read.len() - 1
        });
        // One row it cannot read is passed over, and is no reason to read nothing after it.
        let alone = self.read[at].failed >= PATIENCE;
        let (mut from, mut entries, mut more) = (self.read[at].at, Vec::new(), true);
        let mut opened = false;
        while more {
            let (path, prices) = (path.to_owned(), self.prices.clone());
            let at_once = self.at_once;
            // Apart from what serves: the prices are read of files too, once for many rows.
            let read = tokio::task::spawn_blocking(move || {
                let read = logs::since(&path, from, at_once).ok()?;
                let prices: Arc<dyn Priced> = match read.rows.as_slice() {
                    [] => Arc::new(Unpriced),
                    _ => prices.now(),
                };
                Some((read, prices))
            });
            let Ok(Some((read, prices))) = read.await else {
                return opened;
            };
            opened = true;
            let parts = if alone {
                read.rows.into_iter().map(|one| vec![one]).collect()
            } else {
                vec![read.rows]
            };
            (from, more) = (read.at, read.more);
            let mut answered = !alone;
            for some in parts.into_iter().filter(|one| !one.is_empty()) {
                match logs.tally(&seen.harness, some).await {
                    Ok(some) => {
                        answered = true;
                        entries.extend(some);
                    }
                    Err(why) if why.kind == ErrorKind::HarnessMissing.as_str() => return true,
                    Err(_) if alone => {}
                    Err(_) => {
                        self.read[at].failed += 1;
                        return true;
                    }
                }
            }
            if !answered {
                // It is the driver that fails, or there is nothing yet after what it fails on:
                // no further than what it last answered for, unless it does for what follows.
                continue;
            }
            // Counted only once every row is answered for, so that none is counted twice.
            self.read[at].at = from;
            self.read[at].failed = 0;
            for entry in entries.drain(..) {
                self.counts(at, seen, entry, everywhere, &*prices);
            }
        }
        true
    }

    fn counts(
        &mut self,
        at: usize,
        seen: &Seen,
        row: TallyEntry,
        everywhere: bool,
        prices: &dyn Priced,
    ) {
        if row.tokens == 0 {
            return;
        }
        let model = row.model.as_deref().filter(|one| !one.is_empty());
        let model = model.unwrap_or(&seen.model);
        let kinds = row.kinds.iter();
        let mut counted: Counts = kinds
            .map(|(kind, one)| (kind.clone(), *one as u64))
            .collect();
        // What the kinds do not account for is of no kind, rather than guessed to be of one.
        let rest = row
            .tokens
            .saturating_sub(row.kinds.values().sum::<f64>() as u64);
        if rest > 0 {
            *counted.entry(String::new()).or_default() += rest;
        }
        if row.hour > 0 {
            counted.insert(HOUR.to_owned(), row.hour);
        }
        match row.request {
            Some(request) if everywhere => {
                // Said on several rows, it counts for the most any of them said, and its marks
                // are read off all of that.
                let key = (seen.harness.clone(), request);
                let (before, tier) = self.requests.entry(key).or_default();
                let kinds = before.iter().filter(|one| !one.0.contains('>'));
                for (kind, count) in kinds {
                    let held = counted.entry(kind.clone()).or_default();
                    *held = (*held).max(*count);
                }
                if tier.is_empty() {
                    tier.clone_from(&row.tier);
                }
                let marks = marked(prices, &counted, model, tier);
                adds(&mut counted, &marks);
                let mut grown = counted;
                for (kind, count) in &mut grown {
                    let held = before.entry(kind.clone()).or_default();
                    let whole = *count;
                    *count = whole.saturating_sub(*held);
                    *held = whole.max(*held);
                }
                counted = grown;
            }
            request => {
                let marks = marked(prices, &counted, model, &row.tier);
                adds(&mut counted, &marks);
                if request.is_some() {
                    if request == self.read[at].last {
                        return;
                    }
                    self.read[at].last = request;
                }
            }
        }
        // Once its request is noted: a row of this run may say one of an earlier run's again.
        if row.written.is_some_and(|when| when < seen.since) {
            return;
        }
        counted.retain(|_, count| *count > 0);
        let spent = &mut self.read[at].spent;
        match spent.iter_mut().find(|one| one.0 == model) {
            Some(one) => adds(&mut one.1, &counted),
            None => spent.push((model.to_owned(), counted)),
        }
    }
}

/// One request's tokens again, under the names of the tiers it was priced at.
fn marked(prices: &dyn Priced, request: &Counts, model: &str, tier: &str) -> Counts {
    let kinds = request.iter();
    let kinds = kinds.filter(|(kind, _)| !kind.is_empty() && *kind != HOUR);
    let kinds: Kinds = kinds
        .map(|(kind, one)| (kind.clone(), *one as f64))
        .collect();
    let hour = request.get(HOUR).copied().unwrap_or(0);
    let marks = prices.tiered(&kinds, model, hour as f64, tier).into_iter();
    marks.map(|(mark, one)| (mark, one as u64)).collect()
}

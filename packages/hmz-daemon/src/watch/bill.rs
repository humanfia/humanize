//! What each model of a run has cost, as the harnesses report it and as their logs do.

use std::collections::{BTreeMap, BTreeSet, VecDeque};
use std::sync::Arc;

use crate::wire::harness::Usage;

/// Tokens by what they went on. The kind "" is of those nobody said the kind of.
pub type Kinds = BTreeMap<String, f64>;

/// How far back the rate is measured, in seconds: enough to carry across the gaps between turns,
/// and little enough that a run gone quiet reads as quiet.
const WINDOW: f64 = 300.0;
/// How long the rate and the money stand while nothing moves them, in seconds.
const FIGURED: f64 = 5.0;
/// Under how much of a token a difference is none: a turn over two models is divided, and a
/// division leaves a remainder.
const DUST: f64 = 1.0;
/// The kinds there are, in the order a reader is shown them.
const KINDS: [&str; 5] = ["input", "output", "cache_read", "cache_write", "reasoning"];

const CACHE_WRITE: &str = "cache_write";
/// What a price list calls a cache write kept for an hour.
const HOUR: &str = "cache_write_1h";

/// Where the prices are kept.
pub trait Pricing: Send + Sync {
    /// The prices as they stand now, which many requests are priced by at once.
    fn now(&self) -> Arc<dyn Priced>;
}

/// The prices of one moment.
pub trait Priced: Send + Sync {
    /// Which of one request's tokens the list prices at another tier than the standard one, by
    /// the names it gives them: `<kind>><tier>`, or `<kind>><line>` past a long-context line.
    fn tiered(&self, request: &Kinds, model: &str, hour: f64, tier: &str) -> Kinds;
    /// What some tokens came to in dollars: None where nobody prices the model, and infinite
    /// where its price cannot be read.
    fn cost(&self, model: &str, tokens: &Usage) -> Option<f64>;
}

/// A price list with nothing in it.
pub struct Unpriced;

impl Pricing for Unpriced {
    fn now(&self) -> Arc<dyn Priced> {
        Arc::new(Unpriced)
    }
}

impl Priced for Unpriced {
    fn tiered(&self, _request: &Kinds, _model: &str, _hour: f64, _tier: &str) -> Kinds {
        Kinds::new()
    }
    fn cost(&self, _model: &str, _tokens: &Usage) -> Option<f64> {
        None
    }
}

/// Who says what was spent. The two count the same tokens, so what was spent is what the one
/// that has seen more says, never the sum.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Source {
    /// The harness, as each turn reports.
    Told,
    /// The logs its CLI keeps.
    Read,
}

/// All that one source has seen spent on one model.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Total {
    pub tokens: u64,
    pub kinds: Option<Kinds>,
    /// How many of the cache writes went to a cache kept for an hour.
    pub hour: f64,
    pub tiered: Kinds,
}

/// What one model has cost.
#[derive(Debug, Clone, PartialEq)]
pub struct Spend {
    pub model: String,
    pub tokens: u64,
    pub kinds: Kinds,
    /// Output tokens a second, over the last five minutes or the run where it is younger.
    pub rate: f64,
    /// None where nobody prices it, which is not nothing spent.
    pub dollars: Option<f64>,
}

/// What a run has spent on one kind of token, over every model.
#[derive(Debug, Clone, PartialEq)]
pub struct Counted {
    pub kind: String,
    pub tokens: f64,
    /// False where some of it may be missing, which makes the figure a floor.
    pub whole: bool,
}

struct Model {
    name: String,
    /// In the order each source first said anything.
    said: Vec<(Source, Total)>,
    spent: u64,
    /// The fullest breakdown any one source gave: one whole, since a kind of one beside a kind
    /// of another would be the same tokens counted twice.
    parts: Option<Kinds>,
    rate: f64,
    dollars: Option<f64>,
}

impl Model {
    fn fullest(&self) -> Option<&Kinds> {
        let mut best = None;
        for (_, one) in &self.said {
            let Some(kinds) = &one.kinds else { continue };
            let named = kinds.iter().filter(|(kind, _)| !kind.is_empty());
            let told: f64 = named.map(|one| one.1).sum();
            let better = |was: &(f64, u64, &Kinds)| (told, one.tokens) > (was.0, was.1);
            if best.as_ref().is_none_or(better) {
                best = Some((told, one.tokens, kinds));
            }
        }
        best.map(|one| one.2)
    }

    /// What it came to. An hour's writes and a tier's tokens are the most any source said, and no
    /// more than the tokens priced.
    fn priced(&self, prices: &dyn Priced) -> Option<f64> {
        let kinds = self.parts.as_ref().filter(|one| !one.is_empty())?;
        let most = self.said.iter().map(|one| one.1.hour);
        let writes = kinds.get(CACHE_WRITE).copied().unwrap_or(0.0);
        let hour = most.fold(0.0, f64::max).min(writes);
        let mut tiered = Kinds::new();
        for (mark, tokens) in self.said.iter().flat_map(|one| &one.1.tiered) {
            let kind = mark.split('>').next().unwrap_or(mark);
            let most = match kind {
                HOUR => hour,
                kind => kinds.get(kind).copied().unwrap_or(0.0),
            };
            let held = tiered.entry(mark.clone()).or_insert(0.0);
            *held = tokens.min(most).max(*held);
        }
        let tokens = Usage {
            kinds: kinds.clone(),
            hour: (hour > 0.0).then_some(hour),
            tiered: (!tiered.is_empty()).then_some(tiered),
        };
        prices.cost(&self.name, &tokens)
    }
}

/// What a run has cost so far.
pub struct Bill {
    began: f64,
    until: Option<f64>,
    /// In the order each was first spent on, which does not change as one overtakes another.
    models: Vec<Model>,
    /// The kinds each agent's harness counts at all.
    reports: BTreeMap<String, BTreeSet<String>>,
    /// What output was written lately: when, of which model, and how much.
    recent: VecDeque<(f64, String, f64)>,
    /// When the rate and the money were last worked out.
    figured: Option<f64>,
    /// Whether anything has moved since.
    astir: bool,
}

impl Bill {
    pub fn new(began: f64) -> Self {
        Self {
            began,
            until: None,
            models: Vec::new(),
            reports: BTreeMap::new(),
            recent: VecDeque::new(),
            figured: None,
            astir: false,
        }
    }

    /// Ends the clock the rate is over, as the run ends.
    pub fn stops(&mut self, now: f64) {
        self.until = Some(now);
        self.figured = None;
    }

    /// Notes that something happened, so that the rate is worked out again though no token was
    /// counted.
    pub fn stirs(&mut self) {
        self.astir = true;
    }

    pub fn reports(&mut self, agent: &str, kinds: BTreeSet<String>) {
        self.reports.insert(agent.to_owned(), kinds);
    }

    /// Adds what a harness has just said a turn spent.
    pub fn told(&mut self, model: &str, tokens: u64, kinds: Option<&Kinds>, now: f64) {
        if tokens == 0 {
            return;
        }
        let mut total = self.said(model, Source::Told).cloned().unwrap_or_default();
        total.tokens += tokens;
        let mut broken = total.kinds.take().unwrap_or_default();
        let mut named = 0.0;
        for (kind, spent) in kinds.into_iter().flatten() {
            *broken.entry(kind.clone()).or_default() += spent;
            named += spent;
        }
        let rest = tokens as f64 - named;
        if rest >= DUST {
            *broken.entry(String::new()).or_default() += rest;
        }
        total.kinds = (!broken.is_empty()).then_some(broken);
        // The harness's own word says nothing of the hour or the tier.
        self.counts(Source::Told, model, total, now);
    }

    fn said(&self, model: &str, source: Source) -> Option<&Total> {
        let model = self.models.iter().find(|one| one.name == model)?;
        let said = model.said.iter().find(|one| one.0 == source)?;
        Some(&said.1)
    }

    /// Takes all that one source has now seen spent on a model, in place of what it said before.
    pub fn counts(&mut self, source: Source, model: &str, mut total: Total, now: f64) {
        let was = self.said(model, source).cloned();
        total.kinds = total.kinds.filter(|one| !one.is_empty());
        let seen = was.as_ref().map_or(0, |one| one.tokens);
        let before = was.unwrap_or_default();
        let moved = (&total.kinds, total.hour, &total.tiered)
            != (&before.kinds, before.hour, &before.tiered);
        if total.tokens <= seen && !moved {
            return;
        }
        // A log read again from the top says less than it did, and nothing was given back.
        total.tokens = total.tokens.max(seen);
        let at = self.models.iter().position(|one| one.name == model);
        let at = at.unwrap_or_else(|| {
            self.models.push(Model {
                name: model.to_owned(),
                said: Vec::new(),
                spent: 0,
                parts: None,
                rate: 0.0,
                dollars: None,
            });
            self.models.len() - 1
        });
        let held = &mut self.models[at];
        match held.said.iter_mut().find(|one| one.0 == source) {
            Some(one) => one.1 = total,
            None => held.said.push((source, total)),
        }
        self.astir |= moved;
        let fullest = held.fullest().cloned();
        let before = held.parts.take().unwrap_or_default();
        let grown = |kind: &str, tokens: f64| tokens - before.get(kind).copied().unwrap_or(0.0);
        let mut rises = fullest.iter().flatten();
        let any = rises.any(|(kind, tokens)| grown(kind, *tokens) > 0.0);
        let output = fullest.as_ref().and_then(|one| one.get("output"));
        let output = output.map_or(0.0, |tokens| grown("output", *tokens).max(0.0));
        held.parts = fullest;
        let seen = held.said.iter().map(|one| one.1.tokens).max();
        let seen = seen.unwrap_or(0);
        if seen <= held.spent && !any {
            return;
        }
        if held.spent == 0 && seen > 0 {
            // Listed from when it is first spent on, and not from when it is first heard of.
            let held = self.models.remove(at);
            self.models.push(held);
        }
        let held = self.models.iter_mut().find(|one| one.name == model);
        let held = held.expect("held above");
        held.spent = held.spent.max(seen);
        self.recent.push_back((now, model.to_owned(), output));
        self.astir = true;
    }

    /// What each model has cost, and how fast.
    pub fn spending(&mut self, now: f64, prices: &dyn Pricing) -> Vec<Spend> {
        // One that is over is read at its own end.
        let now = self.until.map_or(now, |until| now.min(until));
        let mut aged = false;
        while self.recent.front().is_some_and(|one| one.0 < now - WINDOW) {
            self.recent.pop_front();
            aged = true;
        }
        let stale = self.figured.is_none_or(|at| now - at >= FIGURED);
        if aged || stale || self.astir {
            let over = WINDOW.min(now - self.began);
            let prices = prices.now();
            for model in &mut self.models {
                let recent = self.recent.iter().filter(|one| one.1 == model.name);
                // Not `sum`, which makes a negative nought of nothing.
                let lately = recent.fold(0.0, |all, one| all + one.2);
                model.rate = if over > 0.0 { lately / over } else { 0.0 };
                model.dollars = model.priced(&*prices);
            }
            self.figured = Some(now);
            self.astir = false;
        }
        let spent = self.models.iter().filter(|one| one.spent > 0);
        let each = spent.map(|one| Spend {
            model: one.name.clone(),
            tokens: one.spent,
            kinds: one.parts.clone().unwrap_or_default(),
            rate: one.rate,
            dollars: one.dollars,
        });
        each.collect()
    }

    /// What the run has spent kind by kind: of every kind an agent's harness counts, and of any
    /// other something was spent on.
    pub fn reckoning(&self, spending: &[Spend]) -> Vec<Counted> {
        let mut counted = Kinds::new();
        let mut unnamed = false;
        for spend in spending {
            for (kind, tokens) in &spend.kinds {
                if kind.is_empty() {
                    unnamed |= *tokens >= DUST;
                } else {
                    *counted.entry(kind.clone()).or_default() += tokens;
                }
            }
            unnamed |= spend.tokens as f64 - spend.kinds.values().sum::<f64>() >= DUST;
        }
        // Where nothing said what it counts, there is nothing for a figure to be short of.
        let told: Vec<&BTreeSet<String>> = self.reports.values().collect();
        let every = |kind: &str| told.iter().all(|one| one.contains(kind));
        let any = |kind: &str| told.iter().any(|one| one.contains(kind));
        let known = KINDS
            .into_iter()
            .filter(|kind| any(kind) || counted.get(*kind).is_some_and(|one| *one != 0.0));
        let others = counted.keys().map(String::as_str);
        let others = others.filter(|kind| !KINDS.contains(kind));
        let each = known.chain(others).map(|kind| Counted {
            kind: kind.to_owned(),
            tokens: counted.get(kind).copied().unwrap_or(0.0),
            whole: every(kind) && !unnamed,
        });
        each.collect()
    }
}

#[cfg(test)]
mod tests {
    use std::sync::Mutex;

    use super::*;
    use crate::session::lock;

    fn kinds(of: &[(&str, f64)]) -> Kinds {
        of.iter().map(|one| (one.0.to_owned(), one.1)).collect()
    }

    fn said(tokens: u64, of: &[(&str, f64)]) -> Total {
        Total {
            tokens,
            kinds: Some(kinds(of)),
            ..Total::default()
        }
    }

    #[test]
    fn no_tokens_and_what_a_division_leaves_over_are_no_spending() {
        let mut bill = Bill::new(0.0);
        bill.told("m", 0, Some(&kinds(&[("input", 3.0)])), 1.0);
        assert!(bill.spending(1.0, &Unpriced).is_empty());

        bill.reports("ada", ["input".to_owned(), "output".to_owned()].into());
        bill.told(
            "m",
            10,
            Some(&kinds(&[("input", 4.6), ("output", 4.6)])),
            2.0,
        );
        let spending = bill.spending(2.0, &Unpriced);
        assert_eq!((spending.len(), spending[0].tokens), (1, 10));
        assert!(!spending[0].kinds.contains_key(""));
        // None of it a floor: a token of no kind would make every one so.
        assert!(bill.reckoning(&spending).iter().all(|one| one.whole));
        bill.told("m", 10, Some(&kinds(&[("input", 9.0)])), 3.0);
        let spending = bill.spending(3.0, &Unpriced);
        assert_eq!(spending[0].kinds[""], 1.0);
        assert!(!bill.reckoning(&spending).iter().any(|one| one.whole));
    }

    #[test]
    fn a_log_that_got_shorter_takes_nothing_back() {
        let mut bill = Bill::new(0.0);
        bill.counts(Source::Read, "m", said(100, &[("output", 100.0)]), 1.0);
        bill.counts(Source::Read, "m", said(40, &[("output", 40.0)]), 2.0);
        assert_eq!(bill.spending(2.0, &Unpriced)[0].tokens, 100);
    }

    /// What it was asked the price of.
    #[derive(Clone, Default)]
    struct Asked(Arc<Mutex<Vec<Usage>>>);

    impl Pricing for Asked {
        fn now(&self) -> Arc<dyn Priced> {
            Arc::new(self.clone())
        }
    }

    impl Priced for Asked {
        fn tiered(&self, _request: &Kinds, _model: &str, _hour: f64, _tier: &str) -> Kinds {
            Kinds::new()
        }
        fn cost(&self, _model: &str, tokens: &Usage) -> Option<f64> {
            lock(&self.0).push(tokens.clone());
            None
        }
    }

    #[test]
    fn no_more_is_priced_apart_than_was_spent() {
        let mut bill = Bill::new(0.0);
        let mut total = said(15, &[("input", 5.0), ("cache_write", 10.0)]);
        total.hour = 25.0;
        total.tiered = kinds(&[("input>fast", 9.0), ("cache_write_1h>272000", 30.0)]);
        bill.counts(Source::Read, "m", total, 1.0);
        let asked = Asked::default();
        bill.spending(1.0, &asked);
        let asked = lock(&asked.0);
        assert_eq!(asked[0].hour, Some(10.0));
        let marks = kinds(&[("input>fast", 5.0), ("cache_write_1h>272000", 10.0)]);
        assert_eq!(asked[0].tiered, Some(marks));
    }

    /// A harness that says more tokens says nothing of the hour or the tier: what the logs say of
    /// them stands, and is priced so.
    #[test]
    fn what_one_source_says_of_the_hour_and_the_tier_is_priced_whichever_says_more() {
        let mut bill = Bill::new(0.0);
        let mut read = said(1000, &[("cache_write", 1000.0)]);
        read.hour = 400.0;
        read.tiered = kinds(&[("cache_write>9", 60.0)]);
        bill.counts(Source::Read, "m", read, 1.0);
        let told = kinds(&[("cache_write", 1000.0), ("output", 10.0)]);
        bill.told("m", 1010, Some(&told), 2.0);
        let asked = Asked::default();
        bill.spending(2.0, &asked);
        let priced = Usage {
            kinds: told,
            hour: Some(400.0),
            tiered: Some(kinds(&[("cache_write>9", 60.0)])),
        };
        assert_eq!(*lock(&asked.0), [priced]);
    }
}

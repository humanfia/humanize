//! What tokens come to in US dollars, by one reading of the price list.

use std::collections::{BTreeMap, HashMap};
use std::sync::Arc;

use crate::wire::harness::Usage as Tokens;
use serde_json::Value;

use super::multiples::{placed, served};
use super::spelling::{keys, squashed};
use crate::seam::Failure;
use crate::seam::money::Counting;
use crate::seam::reach::{Prices, Quote};

/// US dollars per million tokens, by the kind of token.
pub type Rates = BTreeMap<String, f64>;

/// What the rate of a write to a cache kept for an hour goes by, beside `cache_write`, which is
/// one to a cache kept for five minutes. Not a kind: such a write is counted as a `cache_write`.
pub const HOUR: &str = "cache_write_1h";

/// The kinds a price is put against.
const PRICED: [&str; 5] = ["input", "output", "cache_read", "cache_write", "reasoning"];

/// What a tier is marked as whose name reads as a line, or as a tier past one.
const OTHER: &str = "other";

const MILLION: f64 = 1e6;

/// What one model costs.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Price {
    /// As the list names it.
    pub model: String,
    pub name: String,
    pub provider: String,
    /// A kind absent is one this model has no price for, which is not a free one.
    pub per_million: Rates,
    /// What a request whose prompt is longer than a line costs instead, by the line in tokens. A
    /// kind absent costs what it does at the line below.
    pub tiers: BTreeMap<i64, Rates>,
}

/// Some tokens to be priced, each kind once.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Spending<'a> {
    pub usage: Vec<(&'a str, f64)>,
    /// How many of the cache writes, of this or of an earlier reckoning, went to a cache kept
    /// for an hour.
    pub hour: f64,
    /// Which of the tokens a dearer price applies to, as [`Listing::tiered`] names them.
    pub tiered: Vec<(&'a str, f64)>,
}

impl<'a> From<&'a Tokens> for Spending<'a> {
    fn from(said: &'a Tokens) -> Self {
        let each = |one: (&'a String, &f64)| (one.0.as_str(), *one.1);
        Self {
            usage: said.kinds.iter().map(each).collect(),
            hour: said.hour.unwrap_or(0.0),
            tiered: said.tiered.iter().flatten().map(each).collect(),
        }
    }
}

/// What some tokens came to, and whether that is all they came to.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Reckoning {
    /// What the tokens that have a price came to: all of it where `complete`, and else less.
    pub dollars: f64,
    /// Whether every token was priced as itself, at a rate the list gives its kind.
    pub complete: bool,
    /// What was not, by the name it was counted under.
    pub missing: Vec<String>,
    /// Whether anything was priced: where nothing was, `dollars` is no figure to show.
    pub priced: bool,
}

/// One reading of the price list, which nothing changes: what a run prices by to its end.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Listing {
    pub date: String,
    models: Vec<Arc<Price>>,
    /// Every model under each spelling of it, squashed.
    index: HashMap<String, Arc<Price>>,
}

impl Listing {
    pub fn new(date: String, models: impl IntoIterator<Item = Price>) -> Self {
        let models: Vec<_> = models.into_iter().map(Arc::new).collect();
        let mut index = HashMap::new();
        for one in &models {
            // An id wins over a name: two models are not one for being displayed alike.
            index.insert(squashed(&one.model), one.clone());
            index
                .entry(squashed(&one.name))
                .or_insert_with(|| one.clone());
        }
        index.remove("");
        Self {
            date,
            models,
            index,
        }
    }

    pub fn is_empty(&self) -> bool {
        self.index.is_empty()
    }

    pub fn models(&self) -> impl Iterator<Item = &Price> {
        self.models.iter().map(|one| &**one)
    }

    /// What a model costs, however it is spelled; None where the list does not have it. A near
    /// miss is a miss.
    pub fn price(&self, model: &str) -> Option<&Price> {
        let found = keys(model).iter().find_map(|key| self.index.get(key));
        found.map(|one| &**one)
    }

    /// What a model costs per million tokens in and per million out, added up; None where the
    /// list does not price both.
    pub fn dearness(&self, model: &str) -> Option<f64> {
        let per = &self.price(model)?.per_million;
        Some(per.get("input")? + per.get("output")?)
    }

    /// Which of one request's tokens are priced at anything but the standard rate, to be handed
    /// to [`Listing::reckon`] beside the kinds they are counted in.
    ///
    /// Each kind goes under `<kind>><line>` for every long-context line the prompt is past; for
    /// a request served at a `tier`, under `<kind>><tier>`, or `<kind>><tier>><line>` past a
    /// line, instead; and under `<kind>>@<place>` too for one served from a `place` that costs
    /// more. Only ever of one request: of a sum, nobody can tell how long any one prompt was.
    pub fn tiered(
        &self,
        request: &[(&str, f64)],
        model: &str,
        hour: f64,
        tier: &str,
        place: &str,
    ) -> Vec<(String, f64)> {
        let Some(listed) = self.price(model) else {
            return Vec::new();
        };
        let of = |kind| {
            let found = request.iter().find(|one| one.0 == kind);
            found.map_or(0.0, |one| one.1)
        };
        let prompt = of("input") + of("cache_read") + of("cache_write");
        let past = listed.tiers.keys().filter(|line| prompt > **line as f64);
        let lines = past.map(i64::to_string);
        let tier = if tier.is_empty() || is_tier(tier) && !tier.contains('>') {
            tier
        } else {
            OTHER
        };
        let mut marks: Vec<String> = if tier.is_empty() {
            lines.collect()
        } else {
            lines.map(|line| format!("{tier}>{line}")).collect()
        };
        if !tier.is_empty() && marks.is_empty() {
            marks.push(tier.to_owned());
        }
        if !place.is_empty() {
            marks.push(format!("@{place}"));
        }
        let mut marked = Vec::new();
        for mark in marks {
            let spent = request
                .iter()
                .filter(|(kind, tokens)| PRICED.contains(kind) && *tokens > 0.0);
            marked.extend(spent.map(|(kind, tokens)| (format!("{kind}>{mark}"), *tokens)));
            if hour > 0.0 {
                marked.push((format!("{HOUR}>{mark}"), hour));
            }
        }
        marked
    }

    /// What some tokens came to at a model's price. A model nobody lists comes to nothing, and
    /// is not known.
    pub fn reckon(&self, model: &str, spending: &Spending<'_>) -> Reckoning {
        match self.price(model) {
            Some(listed) => Counted::new(listed, spending).reckons(),
            None => {
                let missing = spent(spending);
                Reckoning {
                    complete: missing.is_empty(),
                    missing,
                    ..Reckoning::default()
                }
            }
        }
    }
}

impl Prices for Listing {
    fn quote(&self, model: &str, tokens: &Tokens) -> Result<Quote, Failure> {
        let reckoned = self.reckon(model, &tokens.into());
        Ok(Quote {
            dollars: reckoned.dollars,
            complete: reckoned.complete,
            counting: if reckoned.complete {
                Counting::Exact
            } else {
                Counting::Unknown
            },
        })
    }

    fn sheet(&self) -> Value {
        super::published::sheet(self)
    }
}

/// Everything that spent anything, by the name it was counted under.
fn spent(spending: &Spending<'_>) -> Vec<String> {
    let some = |one: &&(&str, f64)| one.1 > 0.0;
    let mut names: Vec<String> = Vec::new();
    names.extend(spending.usage.iter().filter(some).map(|one| one.0.into()));
    names.extend((spending.hour > 0.0).then(|| HOUR.into()));
    names.extend(spending.tiered.iter().filter(some).map(|one| one.0.into()));
    names
}

/// Whether what a mark is past is a service tier, which a word names, and not a line.
fn is_tier(mark: &str) -> bool {
    mark.chars().next().is_some_and(char::is_alphabetic)
}

/// The line a mark is of, or None where it names none.
fn line_of(mark: &str) -> Option<i64> {
    let digits = !mark.is_empty() && mark.bytes().all(|one| one.is_ascii_digit());
    digits.then(|| mark.parse().ok())?
}

/// Tokens at a rate per million, multiplied first, as a budget counts them, but where that is
/// past what a float holds.
fn dollars(tokens: f64, rate: f64) -> f64 {
    let product = tokens * rate;
    if product.is_finite() {
        product / MILLION
    } else {
        tokens * (rate / MILLION)
    }
}

/// What a write to a cache kept for an hour costs beyond one kept for five minutes.
fn surcharge(per: &Rates) -> Option<f64> {
    Some(per.get(HOUR)? - per.get("cache_write")?)
}

/// What a kind is billed as: reasoning counted beside the output is output.
fn billed(kind: &str) -> &str {
    if kind == "reasoning" { "output" } else { kind }
}

/// What a kind is priced as at some rates. A cache write with no rate of its own is at least an
/// input token; a cache read is no such thing, being a tenth of one.
fn named<'a>(per: &Rates, kind: &'a str) -> &'a str {
    match billed(kind) {
        one if per.contains_key(one) => one,
        "cache_write" => "input",
        _ => "",
    }
}

/// The most of some counts.
fn most(counts: &[(&str, f64)]) -> f64 {
    let first = counts.first().map_or(0.0, |one| one.1);
    let larger = |most: f64, one: &(&str, f64)| if one.1 > most { one.1 } else { most };
    counts.iter().fold(first, larger)
}

/// What is held under a key, in the order the keys came, as Python's dictionaries hold it.
fn entry<K: PartialEq, V: Default>(held: &mut Vec<(K, V)>, key: K) -> &mut V {
    let at = held.iter().position(|one| one.0 == key).unwrap_or_else(|| {
        held.push((key, V::default()));
        held.len() - 1
    });
    &mut held[at].1
}

/// Tokens by the line they were marked past.
type ByLine<'a> = Vec<(&'a str, f64)>;

/// One reckoning under way, at one model's price.
struct Counted<'a> {
    listed: &'a Price,
    spending: &'a Spending<'a>,
    /// What was served at a tier nothing here prices this model at, by kind: priced at nothing,
    /// since its standard price is no floor under it, a batch request costing half.
    unserved: Vec<(&'a str, f64)>,
    /// What was served at a tier past a line, by kind and tier, then by line. A request is marked
    /// at every line it is past, so the most at any of them is all of it.
    lined: Vec<((&'a str, &'a str), ByLine<'a>)>,
    /// The marks of each place requests were served from.
    places: Vec<(&'a str, Vec<&'a str>)>,
    /// What each kind costs at each line.
    at: BTreeMap<i64, Rates>,
    total: f64,
    priced: bool,
    missing: Vec<String>,
}

impl<'a> Counted<'a> {
    fn new(listed: &'a Price, spending: &'a Spending<'a>) -> Self {
        let mut held = listed.per_million.clone();
        let at = listed.tiers.iter().map(|(line, tier)| {
            held.extend(tier.iter().map(|one| (one.0.clone(), *one.1)));
            (*line, held.clone())
        });
        Self {
            listed,
            spending,
            unserved: Vec::new(),
            lined: Vec::new(),
            places: Vec::new(),
            at: at.collect(),
            total: 0.0,
            priced: false,
            missing: Vec::new(),
        }
    }

    fn reckons(mut self) -> Reckoning {
        self.sorts();
        self.standard();
        self.hours();
        let past = self.tiers();
        self.tiers_past_lines();
        self.lines(&past);
        self.multiplied();
        Reckoning {
            dollars: self.total,
            // A sum past what a float holds is no sum of dollars.
            complete: self.missing.is_empty() && self.total.is_finite(),
            missing: self.missing,
            priced: self.priced,
        }
    }

    fn adds(&mut self, tokens: f64, rate: f64) {
        self.priced = true;
        self.total += dollars(tokens, rate);
    }

    /// The rate a kind was counted at: of the hour, what it costs beyond a write of five minutes.
    fn rate(&self, per: &Rates, kind: &str) -> Option<f64> {
        if kind == HOUR {
            return surcharge(per);
        }
        per.get(named(&self.listed.per_million, kind)).copied()
    }

    fn unserved(&self, kind: &str) -> f64 {
        let found = self.unserved.iter().find(|one| one.0 == kind);
        found.map_or(0.0, |one| one.1)
    }

    /// Sorts the marks by what they say.
    fn sorts(&mut self) {
        for &(marked, tokens) in &self.spending.tiered {
            let (kind, mark) = marked.split_once('>').unwrap_or((marked, ""));
            if let Some(place) = mark.strip_prefix('@') {
                entry(&mut self.places, place).push(marked);
                continue;
            }
            if tokens <= 0.0 || !is_tier(mark) {
                continue;
            }
            match mark.split_once('>') {
                Some((tier, line)) if !line.is_empty() => {
                    entry(&mut self.lined, (kind, tier)).push((line, tokens));
                }
                said => {
                    let tier = said.map_or(mark, |one| one.0);
                    if served(&self.listed.model, tier).is_none() {
                        *entry(&mut self.unserved, kind) += tokens;
                    }
                }
            }
        }
        for ((kind, tier), lines) in &self.lined {
            if served(&self.listed.model, tier).is_none() {
                *entry(&mut self.unserved, *kind) += most(lines);
            }
        }
    }

    /// Every token at the standard rate of its kind.
    fn standard(&mut self) {
        let per = &self.listed.per_million;
        for &(kind, tokens) in &self.spending.usage {
            if tokens <= 0.0 {
                continue;
            }
            if !per.contains_key(billed(kind)) {
                self.missing.push(kind.to_owned());
            }
            let counted = tokens - self.unserved(kind);
            if let Some(rate) = per.get(named(per, kind))
                && counted > 0.0
            {
                self.adds(counted, *rate);
            }
        }
    }

    /// What the writes to a cache kept for an hour cost beyond those kept for five minutes.
    fn hours(&mut self) {
        let hour = self.spending.hour;
        if hour <= 0.0 {
            return;
        }
        if let Some(surcharge) = surcharge(&self.listed.per_million) {
            // As many as were served at a tier nothing prices, marked so or not, are not priced.
            let unpriced = self.unserved("cache_write").max(self.unserved(HOUR));
            if hour - unpriced > 0.0 {
                self.adds(hour - unpriced, surcharge);
            }
            return;
        }
        // Every write past a line is marked past the lowest, so the most past any is all of them:
        // what those cost, the tier says.
        let past = self.spending.tiered.iter().filter(|one| {
            let (kind, mark) = one.0.split_once('>').unwrap_or((one.0, ""));
            kind == HOUR && !mark.is_empty() && mark.bytes().all(|one| one.is_ascii_digit())
        });
        if hour > most(&past.copied().collect::<Vec<_>>()) {
            self.missing.push(HOUR.to_owned());
        }
    }

    /// What was served at a dearer tier under every line, beyond what it was counted at; what is
    /// past each line the list has a tier at is answered, by kind.
    fn tiers(&mut self) -> Vec<(&'a str, BTreeMap<i64, f64>)> {
        let mut past = Vec::new();
        for &(marked, tokens) in &self.spending.tiered {
            let (kind, mark) = marked.split_once('>').unwrap_or((marked, ""));
            if mark.starts_with('@') || mark.contains('>') {
                continue;
            }
            if let Some(line) = line_of(mark).filter(|line| self.at.contains_key(line)) {
                entry::<_, BTreeMap<_, _>>(&mut past, kind).insert(line, tokens);
                continue;
            }
            let Some(served) = served(&self.listed.model, mark) else {
                if tokens > 0.0 {
                    self.missing.push(marked.to_owned());
                }
                continue;
            };
            // A kind with no rate of its own is missing already.
            let rate = self.rate(&self.listed.per_million, kind);
            if let Some(rate) = rate.filter(|_| tokens > 0.0) {
                self.adds(tokens, (served.multiple - 1.0) * rate);
            }
        }
        past
    }

    /// The same of what was served at a dearer tier past a line, by its provider's rule.
    fn tiers_past_lines(&mut self) {
        for ((kind, tier), lines) in std::mem::take(&mut self.lined) {
            let mark = |line: &dyn std::fmt::Display| format!("{kind}>{tier}>{line}");
            let Some(served) = served(&self.listed.model, tier) else {
                self.missing.extend(lines.iter().map(|one| mark(&one.0)));
                continue;
            };
            let standard = self.rate(&self.listed.per_million, kind);
            if !served.of_line {
                if let Some(standard) = standard {
                    self.adds(most(&lines), (served.multiple - 1.0) * standard);
                }
                continue;
            }
            let mut known = BTreeMap::new();
            for &(said, tokens) in &lines {
                match line_of(said).filter(|line| self.at.contains_key(line)) {
                    Some(line) => {
                        known.insert(line, tokens);
                    }
                    None => self.missing.push(mark(&said)),
                }
            }
            for (line, band) in bands(&known, known.keys()) {
                let rate = self.rate(&self.at[&line], kind);
                match (rate, standard) {
                    (Some(rate), Some(standard)) => {
                        self.adds(band, served.multiple * rate - standard);
                    }
                    _ => self.missing.push(mark(&line)),
                }
            }
        }
    }

    /// What each line charges beyond the standard rate.
    fn lines(&mut self, past: &[(&str, BTreeMap<i64, f64>)]) {
        for (kind, marked) in past {
            for (line, band) in bands(marked, self.at.keys()) {
                let mut standard = self.rate(&self.listed.per_million, kind);
                let dearer = self.rate(&self.at[&line], kind);
                if *kind == HOUR {
                    standard = standard.or(Some(0.0));
                    if dearer.is_none() {
                        // Sold for an hour neither past the line nor under it.
                        self.missing.push(format!("{kind}>{line}"));
                    }
                }
                if let (Some(dearer), Some(standard)) = (dearer, standard) {
                    self.adds(band, dearer - standard);
                }
            }
        }
    }

    /// All of it, at the multiple of the one place it was served from.
    fn multiplied(&mut self) {
        let places = std::mem::take(&mut self.places);
        let multiple = match &places[..] {
            [] => return,
            [(place, _)] => placed(&self.listed.model, place),
            _ => None,
        };
        match multiple {
            Some(multiple) => self.total *= multiple,
            None => {
                let marks = places.iter().flat_map(|one| &one.1);
                self.missing.extend(marks.map(|one| (*one).to_owned()));
            }
        }
    }
}

/// What ended past each line and short of the next, nothing left out but where that is none: a
/// request is marked past every line its prompt is past.
fn bands<'a>(marked: &BTreeMap<i64, f64>, lines: impl Iterator<Item = &'a i64>) -> Vec<(i64, f64)> {
    let lines: Vec<i64> = lines.copied().collect();
    let of = |line: Option<&i64>| line.and_then(|one| marked.get(one)).copied();
    let each = lines.iter().enumerate().map(|(nth, line)| {
        let above = of(lines.get(nth + 1)).unwrap_or(0.0);
        (*line, of(Some(line)).unwrap_or(0.0) - above)
    });
    each.filter(|one| one.1 != 0.0).collect()
}

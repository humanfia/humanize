//! What epics and chats spent, as their records say it.
//!
//! A record says what it has spent as it goes (`spending`), and once more as it closes (`usage`);
//! one opened again says it for each opening. A figure says its `cost` only where that is all
//! there was, and one known only as accounted apart, as `accounted_cost`. A cost not known is
//! never counted as nought.

use std::borrow::Borrow;

use serde_json::{Map, Value, json};
use time::{Date, Duration, Month, OffsetDateTime};

use super::json::truthy;
use super::reading::Had;
use super::{ending, going};
use crate::seam::money::Counting;

/// Where a figure says a cost that is accounted rather than exact, in place of `cost`.
pub const ACCOUNTED_COST: &str = "accounted_cost";

/// What was spent, in US dollars, and how well that is known: exact, or accounted.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Spent {
    pub cost: f64,
    pub counting: Counting,
}

impl Spent {
    /// Adds what else was spent, or None where they come to no sum of dollars.
    pub(super) fn and(self, more: Self) -> Self {
        Self {
            cost: self.cost + more.cost,
            counting: self.counting.min(more.counting),
        }
    }

    pub(super) const NOTHING: Self = Self {
        cost: 0.0,
        counting: Counting::Exact,
    };

    pub(super) fn counted(self) -> Option<Self> {
        self.cost.is_finite().then_some(self)
    }
}

/// What each opening of a record spent, oldest first: its last `usage`, else its last
/// `spending`, else None, which is not nothing.
pub fn figures(events: &[Map<String, Value>]) -> Vec<Option<&Map<String, Value>>> {
    let mut openings = vec![(None, false)];
    for one in events {
        let last = openings.last_mut().expect("there is one from the first");
        match one.get("event").and_then(Value::as_str) {
            Some("reopened") => openings.push((None, false)),
            Some("usage") => *last = (Some(one), true),
            Some("spending") if !last.1 => last.0 = Some(one),
            _ => {}
        }
    }
    openings.into_iter().map(|(one, _)| one).collect()
}

/// What one figure says its opening cost, by the one rule every reader reads: None where it says
/// neither cost, both, or one that is no sum of dollars.
pub fn charged(figure: Option<&Map<String, Value>>) -> Option<Spent> {
    let figure = figure?;
    let (cost, counting) = match (figure.get("cost"), figure.get(ACCOUNTED_COST)) {
        (Some(cost), None) => (cost, Counting::Exact),
        (None, Some(cost)) => (cost, Counting::Accounted),
        _ => return None,
    };
    let cost = dollars(Some(cost))?;
    Some(Spent { cost, counting })
}

/// What a record's openings spent together, or None where that of one is not known.
pub fn owed(events: &[Map<String, Value>]) -> Option<Spent> {
    let all = figures(events).into_iter().map(charged);
    let whole = all.sum::<Option<Spent>>()?;
    whole.counted()
}

impl std::iter::Sum for Spent {
    fn sum<I: Iterator<Item = Self>>(all: I) -> Self {
        all.fold(Self::NOTHING, Self::and)
    }
}

/// A sum of US dollars as a record writes one: a finite number not below zero.
pub fn dollars(said: Option<&Value>) -> Option<f64> {
    let said = said?.as_f64()?;
    (said.is_finite() && said >= 0.0).then_some(said)
}

/// What figures come to, as `cost`, `output_tokens` and `seconds`: a cost only where every one
/// says one exactly.
pub fn tallied(figures: &[Option<&Map<String, Value>>]) -> Map<String, Value> {
    let mut held = Map::new();
    let exact = |one: &Option<&Map<String, Value>>| {
        let spent = charged(*one)?;
        (spent.counting == Counting::Exact).then_some(spent.cost)
    };
    let costs: Option<Vec<f64>> = figures.iter().map(exact).collect();
    if let Some(costs) = costs.filter(|costs| !costs.is_empty()) {
        let whole = summed(&costs);
        if whole.is_finite() {
            held.insert("cost".into(), json!(whole));
        }
    }
    let said = |name| {
        figures
            .iter()
            .flatten()
            .filter_map(move |one| one.get(name))
    };
    let counts: Vec<u64> = said("output_tokens").filter_map(Value::as_u64).collect();
    if !counts.is_empty() {
        let whole: u128 = counts.into_iter().map(u128::from).sum();
        let whole = u64::try_from(whole).map_or_else(|_| json!(whole as f64), |one| json!(one));
        held.insert("output_tokens".into(), whole);
    }
    let lasted: Vec<f64> = said("seconds")
        .filter_map(|one| dollars(Some(one)))
        .collect();
    let whole = summed(&lasted);
    if !lasted.is_empty() && whole.is_finite() {
        held.insert("seconds".into(), json!(whole));
    }
    held
}

/// A sum of floats as Python's `sum` adds them, which keeps what each addition loses.
fn summed(all: &[f64]) -> f64 {
    let (mut high, mut low) = (0.0_f64, 0.0_f64);
    for one in all {
        let next = high + one;
        low += if high.abs() >= one.abs() {
            (high - next) + one
        } else {
            (one - next) + high
        };
        high = next;
    }
    if low != 0.0 && low.is_finite() {
        high + low
    } else {
        high
    }
}

/// What some runs spent: `runs`, `cost`, `cost_complete`, `output_tokens` and `seconds`.
#[derive(Clone)]
struct Tally {
    runs: u64,
    cost: f64,
    complete: bool,
    output_tokens: u64,
    seconds: f64,
}

impl Tally {
    const NOTHING: Self = Self {
        runs: 0,
        cost: 0.0,
        complete: true,
        output_tokens: 0,
        seconds: 0.0,
    };

    fn adds(&mut self, spent: Option<&Map<String, Value>>) {
        let said = |name| spent.and_then(|one| one.get(name));
        self.runs += 1;
        match dollars(said("cost")).map(|cost| self.cost + cost) {
            Some(whole) if whole.is_finite() => self.cost = whole,
            // Not known, or past counting: what was counted before it is not exact.
            _ => self.complete = false,
        }
        let tokens = said("output_tokens").and_then(Value::as_u64);
        self.output_tokens = self.output_tokens.saturating_add(tokens.unwrap_or(0));
        let whole = self.seconds + said("seconds").and_then(Value::as_f64).unwrap_or(0.0);
        if whole.is_finite() {
            self.seconds = whole;
        }
    }

    fn said(&self, name: &str, of: &str) -> Value {
        let mut said = Map::new();
        if !name.is_empty() {
            said.insert(name.into(), json!(of));
        }
        said.insert("runs".into(), json!(self.runs));
        said.insert("cost".into(), json!(self.cost));
        said.insert("cost_complete".into(), json!(self.complete));
        said.insert("output_tokens".into(), json!(self.output_tokens));
        said.insert("seconds".into(), json!(self.seconds));
        Value::Object(said)
    }
}

/// The day a moment written in ISO 8601 is of, where it is said.
fn day(said: &str) -> Option<Date> {
    static WRITTEN: std::sync::LazyLock<regex::Regex> = std::sync::LazyLock::new(|| {
        let written = concat!(
            r"^(\d{4})-(\d\d)-(\d\d)",
            r"(?:.([01]\d|2[0-3])(?::[0-5]\d(?::[0-5]\d(?:[.,]\d+)?)?)?",
            r"(?:Z|[+-]([01]\d|2[0-3])(?::?[0-5]\d(?::?[0-5]\d(?:\.\d+)?)?)?)?)?$",
        );
        regex::Regex::new(written).expect("a pattern")
    });
    let found = WRITTEN.captures(said)?;
    let month = Month::try_from(found[2].parse::<u8>().ok()?).ok()?;
    let (year, day) = (found[1].parse().ok()?, found[3].parse().ok()?);
    Date::from_calendar_date(year, month, day)
        .ok()
        .filter(|_| year > 0)
}

/// What the runs of the last few `days` spent, today among them: `days`, the oldest first,
/// `flows`, the costliest first, `ended`, how many went each way, and `whole`.
///
/// A run whose cost is not known leaves the sums it is in not `cost_complete`.
pub fn spending(runs: &[impl Borrow<Had>], days: u32, now: OffsetDateTime) -> Value {
    let today = now.to_offset(time::UtcOffset::UTC).date();
    let first = today - Duration::days(i64::from(days) - 1);
    let mut by_day: Vec<(Date, Tally)> = (0..days)
        .map(|step| (first + Duration::days(step.into()), Tally::NOTHING))
        .collect();
    let mut by_flow: Vec<(String, Tally)> = Vec::new();
    let mut ended = Map::new();
    let mut whole = Tally::NOTHING;
    for ran in runs.iter().map(Borrow::borrow) {
        let Some(when) = day(&ran.began).filter(|when| *when >= first) else {
            continue;
        };
        let spent = ran.spent.as_ref();
        // A chat, which has no flow, as what it is.
        let flow = if ran.flow.is_empty() {
            ran.kind()
        } else {
            &ran.flow
        };
        tally(&mut by_day, when).adds(spent);
        tally(&mut by_flow, flow.to_owned()).adds(spent);
        whole.adds(spent);
        let how = ending(ran, going(&ran.at)).to_owned();
        let count = ended.get(&how).and_then(Value::as_u64).unwrap_or(0);
        ended.insert(how, json!(count + 1));
    }
    by_day.sort_by_key(|one| one.0);
    by_flow.sort_by(|one, other| {
        let costs = other.1.cost.total_cmp(&one.1.cost);
        costs.then_with(|| one.0.cmp(&other.0))
    });
    let days = by_day
        .iter()
        .map(|(day, one)| one.said("day", &day.to_string()));
    let flows = by_flow.iter().map(|(flow, one)| one.said("flow", flow));
    json!({
        "days": days.collect::<Vec<_>>(), "flows": flows.collect::<Vec<_>>(),
        "ended": ended, "whole": whole.said("", ""),
    })
}

fn tally<K: PartialEq>(all: &mut Vec<(K, Tally)>, key: K) -> &mut Tally {
    let at = all.iter().position(|one| one.0 == key).unwrap_or_else(|| {
        all.push((key, Tally::NOTHING));
        all.len() - 1
    });
    &mut all[at].1
}

/// Whether a member of a record says something.
pub(super) fn says(said: &Map<String, Value>, name: &str) -> bool {
    said.get(name).is_some_and(truthy)
}

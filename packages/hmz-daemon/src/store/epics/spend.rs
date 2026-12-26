//! What epics spent, as their records say it, and what several come to.

use std::collections::BTreeMap;

use serde_json::{Map, Value, json};
use time::{Date, Duration, OffsetDateTime};

use super::figures::{lasting, money, thousands};
use super::framed::Event;
use super::read::is;
use super::{Kind, Liveness, Ran, liveness};

/// Sums as Python sums floats: what each addition rounds off is added back at the end.
#[derive(Default, Clone, Copy)]
struct Sum(f64, f64);

impl Sum {
    fn add(&mut self, one: f64) {
        let whole = self.0 + one;
        self.1 += if self.0.abs() >= one.abs() {
            (self.0 - whole) + one
        } else {
            (one - whole) + self.0
        };
        self.0 = whole;
    }

    fn total(self) -> f64 {
        if self.1.is_finite() {
            self.0 + self.1
        } else {
            self.0
        }
    }
}

/// A sum of US dollars as a record writes one: finite, and not below nought.
fn dollars(said: Option<&Value>) -> Option<f64> {
    said.and_then(Value::as_f64)
        .filter(|one| one.is_finite() && *one >= 0.0)
}

/// What each time a record was opened spent, oldest first: its last `usage`, else its last
/// `spending`, else None, which is not nothing spent.
fn figures(events: &[Event]) -> Vec<Option<&Event>> {
    let mut held = vec![(None, false)];
    for one in events {
        let last = held.last_mut().expect("one opening at least");
        if is(one, "reopened") {
            held.push((None, false));
        } else if is(one, "usage") {
            *last = (Some(one), true);
        } else if is(one, "spending") && !last.1 {
            last.0 = Some(one);
        }
    }
    held.into_iter().map(|(one, _)| one).collect()
}

/// What a whole record says its run spent, or None where it says no figure. A cost only where
/// every opening says one exactly: what is not known is no sum of the rest.
pub(super) fn spent(events: &[Event]) -> Option<Map<String, Value>> {
    let figures = figures(events);
    if figures.iter().all(Option::is_none) {
        return None;
    }
    let mut held = Map::new();
    let costs: Option<Vec<f64>> = figures
        .iter()
        .map(|one| {
            let one = one.filter(|one| !one.contains_key("accounted_cost"))?;
            dollars(one.get("cost"))
        })
        .collect();
    let summed = |all: Vec<f64>| {
        let mut sum = Sum::default();
        all.into_iter().for_each(|one| sum.add(one));
        sum.total()
    };
    if let Some(cost) = costs.map(summed).filter(|cost| cost.is_finite()) {
        held.insert("cost".into(), json!(cost));
    }
    let said = |name| {
        figures
            .iter()
            .flatten()
            .filter_map(move |one| one.get(name))
    };
    let tokens: Vec<u64> = said("output_tokens").filter_map(Value::as_u64).collect();
    if !tokens.is_empty() {
        let tokens = tokens.into_iter().fold(0_u64, u64::saturating_add);
        held.insert("output_tokens".into(), json!(tokens));
    }
    let seconds: Vec<f64> = said("seconds")
        .filter_map(|one| dollars(Some(one)))
        .collect();
    if !seconds.is_empty() {
        held.insert("seconds".into(), json!(summed(seconds)));
    }
    Some(held)
}

/// What a `began` says its line spent before it, where it says so exactly.
pub(super) fn before(began: &Event) -> Option<f64> {
    if began.contains_key("spent_before_accounted") {
        return None;
    }
    dollars(began.get("spent_before"))
}

/// What a run spent, each figure said in words beside it: a cost not known in none.
pub fn labelled(spent: &Map<String, Value>) -> Map<String, Value> {
    let number = |name: &str| spent.get(name).and_then(Value::as_f64);
    let complete = spent.get("cost_complete") != Some(&json!(false));
    let cost = number("cost").map(|cost| money(cost, complete));
    let mut held = spent.clone();
    held.insert("money".into(), json!(cost.unwrap_or_default()));
    let tokens = number("output_tokens").map(thousands);
    held.insert("tokens".into(), json!(tokens.unwrap_or_default()));
    let worked = number("seconds").map(lasting);
    held.insert("worked".into(), json!(worked.unwrap_or_default()));
    held
}

/// What some runs spent together.
#[derive(Clone, Copy)]
struct Spent {
    runs: u64,
    cost: f64,
    complete: bool,
    tokens: u64,
    seconds: f64,
}

impl Spent {
    const NOTHING: Self = Self {
        runs: 0,
        cost: 0.0,
        complete: true,
        tokens: 0,
        seconds: 0.0,
    };

    fn counts(&mut self, spent: Option<&Map<String, Value>>) {
        let said = |name: &str| spent.and_then(|one| one.get(name));
        self.runs += 1;
        match dollars(said("cost")).map(|cost| self.cost + cost) {
            Some(cost) if cost.is_finite() => self.cost = cost,
            _ => self.complete = false,
        }
        let tokens = said("output_tokens").and_then(Value::as_u64).unwrap_or(0);
        self.tokens = self.tokens.saturating_add(tokens);
        self.seconds += said("seconds").and_then(Value::as_f64).unwrap_or(0.0);
    }

    fn told(&self) -> Map<String, Value> {
        let held = json!({
            "runs": self.runs, "cost": self.cost, "cost_complete": self.complete,
            "output_tokens": self.tokens, "seconds": self.seconds,
        });
        labelled(held.as_object().expect("an object"))
    }
}

/// What the runs of the last `days` days spent, today's among them: by day, oldest first, by
/// flow, costliest first, and whole; and how many ended each way.
pub fn spending(runs: &[impl AsRef<Ran>], days: u64, now: OffsetDateTime) -> Value {
    let today = now.date();
    let first = today
        .checked_sub(Duration::days(days.saturating_sub(1) as i64))
        .unwrap_or(Date::MIN);
    let mut by_day = BTreeMap::new();
    let mut day = first;
    while day <= today {
        by_day.insert(day, Spent::NOTHING);
        match day.next_day() {
            Some(next) => day = next,
            None => break,
        }
    }
    let mut by_flow: BTreeMap<&str, Spent> = BTreeMap::new();
    let mut ended: Map<String, Value> = Map::new();
    let mut whole = Spent::NOTHING;
    for ran in runs {
        let ran = ran.as_ref();
        let Some(when) = moment(&ran.began).map(OffsetDateTime::date) else {
            continue;
        };
        if when < first {
            continue;
        }
        let flow = match ran.kind {
            Kind::Chat => "chat",
            Kind::Epic if ran.flow.is_empty() => "flow",
            Kind::Epic => &ran.flow,
        };
        let spent = ran.spent.as_ref();
        by_day.entry(when).or_insert(Spent::NOTHING).counts(spent);
        by_flow.entry(flow).or_insert(Spent::NOTHING).counts(spent);
        whole.counts(spent);
        let how = ending(ran, liveness(&ran.at) != Liveness::Stopped);
        let count = ended.get(how).and_then(Value::as_u64).unwrap_or(0) + 1;
        ended.insert(how.to_owned(), json!(count));
    }
    let named = |name: &str, said: String, spent: &Spent| {
        let mut held = Map::new();
        held.insert(name.to_owned(), json!(said));
        held.extend(spent.told());
        held
    };
    let mut flows: Vec<_> = by_flow.into_iter().collect();
    flows.sort_by(|one, other| other.1.cost.total_cmp(&one.1.cost));
    let flows: Vec<_> = flows
        .iter()
        .map(|(flow, spent)| named("flow", (*flow).to_owned(), spent))
        .collect();
    let by_day: Vec<_> = by_day
        .iter()
        .map(|(day, spent)| named("day", day.to_string(), spent))
        .collect();
    json!({
        "days_back": days, "days": by_day, "flows": flows, "ended": ended, "whole": whole.told(),
    })
}

/// How an epic went, as a list of them is searched by: `running` while it may be going.
pub fn ending(ran: &Ran, going: bool) -> &str {
    if going {
        "running"
    } else if ran.how.is_empty() {
        "unfinished"
    } else {
        &ran.how
    }
}

/// A moment as a record writes one.
pub fn moment(said: &str) -> Option<OffsetDateTime> {
    OffsetDateTime::parse(said, &time::format_description::well_known::Rfc3339).ok()
}

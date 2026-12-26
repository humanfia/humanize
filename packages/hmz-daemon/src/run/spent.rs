//! What a line of epics spent, as their records say it. A cost not known is never counted as none.

use std::path::{Path, PathBuf};

use serde_json::Value;

use super::record::{JOURNAL, Line, first, is, named, recorded};
use crate::seam::money::Counting;

/// The rule what an epic spent is written under, as its `began` says under `cost_accounting`.
/// Raised whenever it comes to count more than it did.
pub const ACCOUNTING: i64 = 4;
/// Where a figure says a cost that is accounted rather than exact, in place of `cost`.
pub const ACCOUNTED_COST: &str = "accounted_cost";
/// Where a `began` says what its line spent before it, some of it accounted.
pub const SPENT_BEFORE_ACCOUNTED: &str = "spent_before_accounted";

/// What epics spent, in dollars, and how well that is known: exact, or accounted.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Spent {
    pub cost: f64,
    pub counting: Counting,
}

/// A sum of dollars as a record writes one, or None for what is none.
fn dollars(said: Option<&Value>) -> Option<f64> {
    let said = said.and_then(Value::as_f64);
    said.filter(|one| one.is_finite() && *one >= 0.0)
}

/// What each opening of a record spent: its final `usage`, else its last `spending`, else None.
fn figures(events: &[Line]) -> Vec<Option<&Line>> {
    let (mut openings, mut last) = (vec![None], false);
    for one in events {
        if is(one, "reopened") {
            openings.push(None);
            last = false;
        } else if is(one, "usage") || (is(one, "spending") && !last) {
            last = is(one, "usage") || last;
            openings.pop();
            openings.push(Some(one));
        }
    }
    openings
}

/// What one figure says its opening cost: exactly, or accounted, but never both.
fn charged(figure: Option<&Line>) -> Option<Spent> {
    let figure = figure?;
    let counting = match (
        figure.contains_key("cost"),
        figure.contains_key(ACCOUNTED_COST),
    ) {
        (true, false) => Counting::Exact,
        (false, true) => Counting::Accounted,
        _ => return None,
    };
    let name = if counting == Counting::Exact {
        "cost"
    } else {
        ACCOUNTED_COST
    };
    let cost = dollars(figure.get(name))?;
    Some(Spent { cost, counting })
}

/// What a record's openings spent, or None where one of them does not say.
fn owed(events: &[Line]) -> Option<Spent> {
    let mut whole = Spent {
        cost: 0.0,
        counting: Counting::Exact,
    };
    for one in figures(events) {
        whole.adds(charged(one)?);
    }
    whole.cost.is_finite().then_some(whole)
}

impl Spent {
    fn adds(&mut self, more: Self) {
        self.cost += more.cost;
        self.counting = self.counting.min(more.counting);
    }
}

fn says_before(began: &Line) -> bool {
    began.contains_key("spent_before") || began.contains_key(SPENT_BEFORE_ACCOUNTED)
}

/// What a `began` says its line spent before it.
pub fn before(began: &Line) -> Option<Spent> {
    let said = began.get("spent_before");
    let (value, counting) = match began.get(SPENT_BEFORE_ACCOUNTED) {
        None => (said, Counting::Exact),
        some if said.is_some_and(Value::is_null) => (some, Counting::Accounted),
        Some(_) => return None,
    };
    let cost = dollars(value)?;
    Some(Spent { cost, counting })
}

/// The epics an epic's spend is counted over, newest first; whether they end the count; and why
/// its line is not one, or "".
struct Back {
    over: Vec<PathBuf>,
    counted: bool,
    why: &'static str,
}

/// Walks a line back as far as each epic of it can be read, to the first that says what its line
/// spent before it or that began its line.
fn back(epic: &Path) -> Back {
    let mut said = Back {
        over: Vec::new(),
        counted: false,
        why: "",
    };
    let (mut at, mut seen) = (epic.to_owned(), Vec::new());
    let mut workspace = None;
    while let Ok(Some(began)) = first(&at) {
        let ran_in = began.get("workspace").cloned();
        if !seen.is_empty() && ran_in != workspace {
            said.why = "it goes on from an epic of another workspace";
            return said;
        }
        workspace = ran_in;
        seen.push(super::record::name(&at));
        if !said.counted {
            said.over.push(at.clone());
        }
        let picked = began.get("picked_up");
        let says = picked.is_some_and(says_something);
        let previous = named(picked);
        if says && previous.is_empty() {
            said.why = "it says it goes on from no epic it could";
            return said;
        }
        if seen.iter().any(|one| one == previous) {
            said.why = "it goes on from itself";
            return said;
        }
        said.counted |= says_before(&began) || !says;
        if !says {
            return said;
        }
        at = at.with_file_name(previous);
    }
    said
}

/// Whether a value says anything, as Python reads its truth.
fn says_something(said: &Value) -> bool {
    match said {
        Value::Null => false,
        Value::Bool(one) => *one,
        Value::Number(one) => one.as_f64() != Some(0.0),
        Value::String(one) => !one.is_empty(),
        Value::Array(one) => !one.is_empty(),
        Value::Object(one) => !one.is_empty(),
    }
}

/// Why the line an epic is of is not one, or "".
pub fn unlined(epic: &Path) -> &'static str {
    back(epic).why
}

/// What a line of epics spent up to one, it included; None where that cannot be counted.
pub fn outlay(epic: &Path) -> Option<Spent> {
    let said = back(epic);
    if !said.why.is_empty() || !said.counted {
        return None;
    }
    let mut whole = Spent {
        cost: 0.0,
        counting: Counting::Exact,
    };
    let mut last = Line::new();
    for at in said.over {
        let mut events = recorded(&std::fs::read(at.join(JOURNAL)).ok()?).ok()?;
        whole.adds(owed(&events)?);
        last = if events.is_empty() {
            Line::new()
        } else {
            events.swap_remove(0)
        };
    }
    if says_before(&last) {
        whole.adds(before(&last)?);
    }
    whole.cost.is_finite().then_some(whole)
}

/// Whether what a line of epics spent up to one is counted under the rule in force.
pub fn certified(epic: &Path) -> bool {
    let said = back(epic);
    let ruled = |at: &PathBuf| {
        let began = first(at).ok().flatten();
        let rule = began.and_then(|mut one| one.shift_remove("cost_accounting"));
        rule.is_some_and(|one| !one.is_f64() && one.as_i64() == Some(ACCOUNTING))
    };
    said.why.is_empty() && said.counted && said.over.iter().all(ruled)
}

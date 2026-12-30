//! What a call may spend: every budget over it taken together, and what was spent under each.

use std::time::{Duration, Instant};

use crate::wire::flow::{self as wire, ErrorKind, Num};

use super::failing::failure;
use super::tree::Call;
use crate::seam::Failure;
use crate::seam::agent::Limits;
use crate::seam::money::{Budget, Counting, Limit, Usage};
use crate::session::lock;

/// The longest a deadline is counted for, which no run lasts.
const AGES: f64 = 1e10;

/// A budget as the wire says it.
pub fn read(said: &wire::Budget) -> Result<Budget, Failure> {
    let bad = |why: &str| Err(failure(ErrorKind::ValueError, why));
    if said
        .duration
        .is_some_and(|one| !one.is_finite() || one < 0.0)
    {
        return bad("a budget's duration is 0 seconds or more");
    }
    if said.cost.is_some_and(|one| one.0.is_nan() || one.0 < 0.0) {
        return bad("a budget's cost is 0 dollars or more");
    }
    let grace = said.graceful.clone().unwrap_or(wire::Graceful {
        duration: true,
        cost: true,
        output_tokens: true,
    });
    Ok(Budget {
        duration: said.duration.map(|most| Limit {
            most,
            graceful: grace.duration,
        }),
        cost: said.cost.map(|most| Limit {
            most: most.0,
            graceful: grace.cost,
        }),
        output_tokens: said.output_tokens.map(|most| Limit {
            most,
            graceful: grace.output_tokens,
        }),
    })
}

/// When a duration beginning at a moment is over.
pub fn ends(since: Instant, seconds: f64) -> Instant {
    since + Duration::from_secs_f64(seconds.clamp(0.0, AGES))
}

/// The least a limit leaves of all those met, and whether it is hard: as hard as the hardest of
/// those that leave as little.
#[derive(Clone, Copy)]
struct Least<T> {
    left: Option<T>,
    hard: bool,
}

impl<T: PartialOrd + Copy> Least<T> {
    fn none() -> Self {
        Self {
            left: None,
            hard: false,
        }
    }

    fn meets(&mut self, left: T, hard: bool) {
        match self.left {
            Some(least) if left > least => {}
            Some(least) if left == least => self.hard |= hard,
            _ => (self.left, self.hard) = (Some(left), hard),
        }
    }
}

/// What refuses a turn of a flow, or stops it, where a budget over it is spent.
pub fn out_of(canonical: &str, kind: ErrorKind) -> Failure {
    let what = match kind {
        ErrorKind::DurationExceeded => "duration is",
        ErrorKind::OutputTokensExceeded => "output tokens are",
        _ => "cost is",
    };
    failure(kind, format!("{canonical}: its budget's {what} spent"))
}

/// What a turn is held to: by its driver, and by the engine itself, which holds it to a hard
/// deadline due after the graceful one its driver is told of. A hard cost or number of tokens is
/// held the same way, by [`super::cutting`].
#[derive(Debug, Clone, Copy)]
pub struct Held {
    pub limits: Limits,
    pub cut: Option<Instant>,
}

impl Call {
    /// What a cap of dollars on this call leaves it.
    fn leaves(&self, cost: f64) -> f64 {
        let live = lock(&self.live);
        if live.peak < cost {
            cost - live.spent.cost
        } else {
            0.0
        }
    }

    fn tokens_left(&self, most: u64) -> u64 {
        most.saturating_sub(lock(&self.live).spent.output_tokens)
    }

    /// The first call around this one whose finite cost cannot count what was spent under it,
    /// and that cost.
    pub fn uncounted(&self, holds: Counting) -> Option<f64> {
        self.around().find_map(|one| {
            let cost = finite(one)?;
            (lock(&one.live).spent.counting < holds).then_some(cost)
        })
    }

    /// What a turn of this call may spend now, `budget` being its own.
    ///
    /// `strict` is how well spending is to be known for a finite cost to hold it.
    pub fn limits(
        &self,
        budget: Option<&Budget>,
        now: Instant,
        strict: Counting,
    ) -> Result<Held, Failure> {
        let canonical = self.canonical();
        self.goes_on()?;
        if let Some(cost) = self.uncounted(strict) {
            let why = format!(
                "{canonical}: what has been spent cannot be counted, so cost={} can hold no \
                 further turn",
                general(cost)
            );
            return Err(failure(ErrorKind::CostUnknown, why));
        }
        if self
            .around()
            .any(|one| !lock(&one.live).spent.cost.is_finite())
        {
            let why = format!("{canonical}: what has been spent cannot be counted");
            return Err(failure(ErrorKind::CostExceeded, why));
        }
        let (mut cost, mut tokens, mut until) = (Least::none(), Least::none(), Least::none());
        let mut cut: Option<Instant> = None;
        for one in self.around() {
            let Some(own) = &one.own else { continue };
            if let Some(most) = own.cost {
                cost.meets(one.leaves(most.most), !most.graceful);
            }
            if let Some(most) = own.output_tokens {
                tokens.meets(one.tokens_left(most.most), !most.graceful);
            }
            if let Some(most) = own.duration {
                let ends = ends(one.since, most.most);
                until.meets(ends, !most.graceful);
                if !most.graceful {
                    cut = Some(cut.map_or(ends, |cut| cut.min(ends)));
                }
            }
        }
        let spent = |kind| Err(out_of(canonical, kind));
        if until.left.is_some_and(|until| now >= until) {
            return spent(ErrorKind::DurationExceeded);
        }
        if cost.left.is_some_and(|left| left <= 0.0) {
            return spent(ErrorKind::CostExceeded);
        }
        if tokens.left == Some(0) {
            return spent(ErrorKind::OutputTokensExceeded);
        }
        if let Some(budget) = budget {
            if let Some(most) = budget.cost {
                cost.meets(most.most, !most.graceful);
            }
            if let Some(most) = budget.output_tokens {
                tokens.meets(most.most, !most.graceful);
            }
            if let Some(most) = budget.duration {
                let ends = ends(now, most.most);
                until.meets(ends, !most.graceful);
                if !most.graceful {
                    cut = Some(cut.map_or(ends, |cut| cut.min(ends)));
                }
            }
        }
        let limits = Limits {
            cost: cost.left.filter(|one| one.is_finite()),
            output_tokens: tokens.left,
            deadline: until.left,
            cost_graceful: !cost.hard,
            output_tokens_graceful: !tokens.hard,
            deadline_graceful: !until.hard,
        };
        Ok(Held {
            limits,
            cut: cut.filter(|_| !until.hard),
        })
    }

    /// Counts what was spent in this call and in every one around it, and answers how well it is
    /// known: not at all where a sum it is added to is no number of dollars any more.
    pub fn spends(&self, more: Usage) -> Counting {
        let mut worst = more.counting;
        for one in self.around() {
            let mut live = lock(&one.live);
            live.spent.add(more);
            live.peak = live.peak.max(live.spent.cost);
            if !live.spent.cost.is_finite() {
                live.spent.counting = Counting::Unknown;
                worst = Counting::Unknown;
            }
        }
        worst
    }

    pub fn usage(&self) -> Usage {
        lock(&self.live).spent
    }

    /// What this call may spend in all, whichever budgets hold it.
    pub fn budget(&self) -> wire::Budget {
        let spent = self.usage();
        let (mut cost, mut tokens): (Option<f64>, Option<u64>) = (None, None);
        let mut grace = wire::Graceful {
            duration: true,
            cost: true,
            output_tokens: true,
        };
        for one in self.around() {
            let Some(own) = &one.own else { continue };
            if let Some(most) = own.cost {
                let left = one.leaves(most.most) + spent.cost;
                let left = if left.is_nan() { 0.0 } else { left };
                cost = Some(cost.map_or(left, |cost| cost.min(left)));
                grace.cost &= most.graceful;
            }
            if let Some(most) = own.output_tokens {
                let before = lock(&one.live).spent.output_tokens;
                let left = (most.most + spent.output_tokens).saturating_sub(before);
                tokens = Some(tokens.map_or(left, |tokens| tokens.min(left)));
                grace.output_tokens &= most.graceful;
            }
            if let Some(most) = own.duration {
                grace.duration &= most.graceful;
            }
        }
        let duration = self
            .deadline
            .map(|until| until.saturating_duration_since(self.since).as_secs_f64());
        let limited = tokens.is_some() || duration.is_some_and(|one| one > 0.0);
        wire::Budget {
            duration,
            // A cost of no limit is said only of a budget that has no other.
            cost: match cost.filter(|one| one.is_finite()) {
                None if limited => None,
                None => Some(Num(f64::INFINITY)),
                Some(cost) => Some(Num(cost)),
            },
            output_tokens: tokens,
            graceful: Some(grace),
        }
    }
}

/// A call's own cost, where that is a limit.
pub fn finite(call: &Call) -> Option<f64> {
    let cost = call.own.as_ref()?.cost?.most;
    cost.is_finite().then_some(cost)
}

/// What was spent as the flow API says it.
pub fn said(spent: Usage) -> wire::Usage {
    let finite = spent.cost.is_finite();
    // Never more than the whole, which a correction of one alone may leave it.
    let part = spent.api_equivalent.max(0.0).min(spent.cost.max(0.0));
    wire::Usage {
        duration: spent.duration.max(0.0),
        cost: Num(spent.cost),
        output_tokens: spent.output_tokens,
        cost_complete: spent.counting == Counting::Exact && finite,
        cost_accounted: spent.counting >= Counting::Accounted && finite,
        api_equivalent: Num(part),
    }
}

/// `format(number, "g")`.
pub fn general(number: f64) -> String {
    if number == 0.0 || !number.is_finite() {
        return if number == 0.0 { "0" } else { "inf" }.to_owned();
    }
    let said = format!("{number:.5e}");
    let (digits, power) = said.split_once('e').unwrap_or((&said, "0"));
    let power: i32 = power.parse().unwrap_or(0);
    let bare = |text: &str| {
        if text.contains('.') {
            text.trim_end_matches('0').trim_end_matches('.').to_owned()
        } else {
            text.to_owned()
        }
    };
    if (-4..6).contains(&power) {
        let places = usize::try_from(5 - power).unwrap_or(0);
        return bare(&format!("{number:.places$}"));
    }
    let sign = if power < 0 { '-' } else { '+' };
    format!("{}e{sign}{:02}", bare(digits), power.abs())
}

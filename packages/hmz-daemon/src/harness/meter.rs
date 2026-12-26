//! What a session's turns spend: each attempt priced whole as it grows, and its turn held to its
//! limits.

use std::collections::{BTreeMap, HashMap};
use std::sync::{Arc, Mutex};
use std::time::Instant;

use hmz_wire::harness::{Billing, Charge, Usage as Tokens};
use serde_json::{Map, Value, json};

use crate::seam::Failure;
use crate::seam::agent::{Limits, Said};
use crate::seam::money::{Counting, Usage, UsageSink};
use crate::seam::reach::{Clock, Prices};
use crate::session::lock;

/// The limit a turn reached first.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Over {
    Cost,
    OutputTokens,
    Deadline,
}

/// Which turn of the session an attempt is of.
type Number = u64;

struct Turn {
    number: Number,
    sink: Arc<dyn UsageSink>,
    limits: Limits,
    cost: f64,
    tokens: u64,
    over: Option<Over>,
}

/// What an attempt has been counted as so far.
struct Attempt {
    turn: Number,
    sink: Arc<dyn UsageSink>,
    models: BTreeMap<String, Tokens>,
    cost: f64,
    equivalent: f64,
    /// The most tokens it was ever said to have written.
    written: f64,
    counting: Counting,
}

struct State {
    usage: Usage,
    /// Tokens written, of which `usage` holds the whole ones.
    written: f64,
    /// How far the time of the turn in flight is counted.
    last: Instant,
    turn: Option<Turn>,
    turns: Number,
    attempts: HashMap<String, Attempt>,
}

pub struct Meter {
    clock: Arc<dyn Clock>,
    prices: Option<Arc<dyn Prices>>,
    /// Held while a spend is on its way to its sink: a turn is over only once all of its is there.
    booking: Mutex<()>,
    state: Mutex<State>,
}

/// How far a sum moved, a sum no number counts staying one.
fn moved(from: &mut f64, to: f64) -> f64 {
    if from.is_infinite() {
        return 0.0;
    }
    to - std::mem::replace(from, to)
}

fn counted(one: hmz_wire::harness::Counting) -> Counting {
    use hmz_wire::harness::Counting as Said;
    match one {
        Said::Exact => Counting::Exact,
        Said::Accounted => Counting::Accounted,
        Said::Unknown => Counting::Unknown,
    }
}

fn wrote(tokens: &Tokens) -> f64 {
    let of = |kind| tokens.kinds.get(kind).copied().unwrap_or(0.0);
    of("output") + of("reasoning")
}

/// Refuses a turn given nothing to spend.
pub fn afford(limits: &Limits, now: Instant) -> Result<(), Failure> {
    let (kind, why) = if limits.deadline.is_some_and(|one| one <= now) {
        ("DurationExceeded", "the turn's deadline has passed")
    } else if limits.cost.is_some_and(|one| one <= 0.0) {
        ("CostExceeded", "the turn has no money left to spend")
    } else if limits.output_tokens == Some(0) {
        (
            "OutputTokensExceeded",
            "the turn has no output tokens left to write",
        )
    } else {
        return Ok(());
    };
    Err(Failure::new(kind, why))
}

impl Meter {
    pub fn new(clock: Arc<dyn Clock>, prices: Option<Arc<dyn Prices>>) -> Self {
        let state = State {
            usage: Usage::default(),
            written: 0.0,
            last: clock.now(),
            turn: None,
            turns: 0,
            attempts: HashMap::new(),
        };
        Self {
            clock,
            prices,
            booking: Mutex::default(),
            state: Mutex::new(state),
        }
    }

    pub fn usage(&self) -> Usage {
        lock(&self.state).usage
    }

    /// Starts counting a turn.
    pub fn begin(&self, sink: Arc<dyn UsageSink>, limits: Limits) {
        let mut state = lock(&self.state);
        state.turns += 1;
        state.last = self.clock.now();
        state.turn = Some(Turn {
            number: state.turns,
            sink,
            limits,
            cost: 0.0,
            tokens: 0,
            over: None,
        });
    }

    /// Opens an attempt of the turn in flight, which what is charged to `turn_id` is of.
    pub fn opens(&self, turn_id: &str) {
        let mut state = lock(&self.state);
        let Some(turn) = &state.turn else { return };
        let attempt = Attempt {
            turn: turn.number,
            sink: turn.sink.clone(),
            models: BTreeMap::new(),
            cost: 0.0,
            equivalent: 0.0,
            written: 0.0,
            counting: Counting::Exact,
        };
        state.attempts.insert(turn_id.to_owned(), attempt);
    }

    /// What tokens come to, each model's at its own price, and how well that is known. What has no
    /// price counts as no money and is not all of it; a list that cannot be read makes any
    /// spending more than a limit affords.
    fn priced(&self, charged: &BTreeMap<String, Tokens>) -> (f64, Counting) {
        let (mut cost, mut known) = (0.0, Counting::Exact);
        for (model, tokens) in charged {
            let Some(prices) = &self.prices else {
                known = Counting::Unknown;
                continue;
            };
            match prices.quote(model, tokens) {
                // No limit affords what is no number.
                Ok(quote) if quote.dollars.is_nan() => {
                    return (f64::INFINITY, Counting::Unknown);
                }
                Ok(quote) => {
                    cost += quote.dollars;
                    known = known.min(quote.counting);
                    if !quote.complete {
                        known = Counting::Unknown;
                    }
                }
                Err(_) => return (f64::INFINITY, Counting::Unknown),
            }
        }
        (cost, known)
    }

    /// Counts what an attempt has now been charged in all, in place of what it was before, and
    /// says which limit that took its turn past, where it is the first. A report that comes once
    /// its turn is over is still that turn's, and is held to no other's limits.
    pub fn charged(&self, charge: Charge) -> Option<Over> {
        let (cost, known) = self.priced(&charge.models);
        let written: f64 = charge.models.values().map(wrote).sum();
        let _booking = lock(&self.booking);
        let (sink, more, over) = {
            let mut state = lock(&self.state);
            let state = &mut *state;
            let attempt = state.attempts.get_mut(&charge.turn_id)?;
            attempt.counting = attempt.counting.min(counted(charge.counting));
            let quality = attempt.counting.min(known);
            let equivalent = match charge.billing {
                Billing::Subscribed => cost,
                Billing::Metered => 0.0,
            };
            let dollars = moved(&mut attempt.cost, cost);
            let equivalent = moved(&mut attempt.equivalent, equivalent);
            let wrote = (written - attempt.written).max(0.0);
            attempt.written = attempt.written.max(written);
            attempt.models = charge.models;
            let before = state.written as u64;
            state.written += wrote;
            let mut more = Usage {
                cost: dollars,
                api_equivalent: equivalent,
                output_tokens: state.written as u64 - before,
                duration: 0.0,
                counting: quality,
            };
            let mut over = None;
            if let Some(turn) = state.turn.as_mut().filter(|one| one.number == attempt.turn) {
                let now = self.clock.now();
                more.duration = (now - std::mem::replace(&mut state.last, now)).as_secs_f64();
                turn.cost += more.cost;
                turn.tokens += more.output_tokens;
                let limits = &turn.limits;
                let hard = |graceful: bool, past: bool| !graceful && past;
                let reached = if hard(
                    limits.cost_graceful,
                    limits.cost.is_some_and(|one| turn.cost >= one),
                ) {
                    Some(Over::Cost)
                } else if hard(
                    limits.output_tokens_graceful,
                    limits.output_tokens.is_some_and(|one| turn.tokens >= one),
                ) {
                    Some(Over::OutputTokens)
                } else {
                    None
                };
                if turn.over.is_none() {
                    turn.over = reached;
                    over = reached;
                }
            }
            state.usage.add(more);
            (attempt.sink.clone(), more, over)
        };
        sink.add(more);
        over
    }

    /// The tokens an attempt has been charged so far, of every model and kind.
    pub fn tokens(&self, turn_id: &str) -> u64 {
        let state = lock(&self.state);
        let models = state.attempts.get(turn_id).map(|one| one.models.values());
        let kinds = models
            .into_iter()
            .flatten()
            .flat_map(|one| one.kinds.values());
        kinds.sum::<f64>() as u64
    }

    /// Says that what an attempt spent is not known, whatever is told after.
    pub fn unknown(&self, turn_id: &str) {
        let _booking = lock(&self.booking);
        let more = Usage {
            counting: Counting::Unknown,
            ..Usage::default()
        };
        let sink = {
            let mut state = lock(&self.state);
            state.usage.add(more);
            let Some(attempt) = state.attempts.get_mut(turn_id) else {
                return;
            };
            attempt.counting = Counting::Unknown;
            attempt.sink.clone()
        };
        sink.add(more);
    }

    /// Notes that the turn in flight ran to its deadline, where it had reached no limit before.
    pub fn expires(&self) -> bool {
        let mut state = lock(&self.state);
        let turn = state.turn.as_mut().filter(|one| one.over.is_none());
        turn.map(|one| one.over = Some(Over::Deadline)).is_some()
    }

    /// Whether the turn in flight is past one of its limits.
    pub fn is_over(&self) -> bool {
        let state = lock(&self.state);
        state.turn.as_ref().is_some_and(|one| one.over.is_some())
    }

    /// Stops counting the turn in flight, once all it was charged is counted, and says which limit
    /// it is past.
    pub fn ends(&self) -> Result<(), Failure> {
        let _booking = lock(&self.booking);
        let (turn, more) = {
            let mut state = lock(&self.state);
            let Some(turn) = state.turn.take() else {
                return Ok(());
            };
            let now = self.clock.now();
            let last = std::mem::replace(&mut state.last, now);
            let more = Usage {
                duration: (now - last).as_secs_f64(),
                ..Usage::default()
            };
            state.usage.add(more);
            (turn, more)
        };
        turn.sink.add(more);
        let limits = &turn.limits;
        Err(match turn.over {
            None => return Ok(()),
            Some(Over::Cost) => {
                let (spent, most) = (turn.cost, limits.cost.unwrap_or_default());
                let why = format!("the turn spent ${spent:.4} of ${most:.4}");
                Failure::new("CostExceeded", why)
            }
            Some(Over::OutputTokens) => {
                let (wrote, most) = (turn.tokens, limits.output_tokens.unwrap_or_default());
                let why = format!("the turn wrote {wrote} of {most} output tokens");
                Failure::new("OutputTokensExceeded", why)
            }
            Some(Over::Deadline) => {
                Failure::new("DurationExceeded", "the turn ran past its deadline")
            }
        })
    }

    /// How a turn an attempt landed is said to have ended, with what the attempt spent.
    pub fn result(&self, text: String, turn_id: Option<&str>) -> Said {
        let mut said = Said {
            kind: "result".into(),
            text,
            ..Said::default()
        };
        let state = lock(&self.state);
        let Some(attempt) = turn_id.and_then(|one| state.attempts.get(one)) else {
            return said;
        };
        let mut spent = BTreeMap::<&str, f64>::new();
        for (model, tokens) in &attempt.models {
            let all = count(tokens.kinds.values().sum());
            said.tokens.insert(model.clone(), all);
            for (kind, some) in &tokens.kinds {
                *spent.entry(kind).or_default() += some;
            }
        }
        let spent = spent
            .into_iter()
            .map(|(kind, some)| (kind.to_owned(), json!(some)));
        said.spent = spent.collect::<Map<_, _>>();
        if !attempt.models.values().any(spends) {
            return said;
        }
        let whole = attempt.counting.min(self.priced(&attempt.models).1) > Counting::Unknown;
        if whole {
            said.cost = Some(attempt.cost);
        }
        if whole || attempt.cost > 0.0 {
            said.money = money(attempt.cost, whole);
        }
        said
    }
}

/// Whether any token was spent.
fn spends(tokens: &Tokens) -> bool {
    let tiered = tokens.tiered.iter().flat_map(BTreeMap::values);
    let mut all = tokens.kinds.values().chain(&tokens.hour).chain(tiered);
    all.any(|one| *one > 0.0)
}

/// A bill as a person reads it: to four places while it is under a cent, and with a `+` where it is
/// not all that was spent. One that is no number nobody can read.
fn money(dollars: f64, whole: bool) -> String {
    if !dollars.is_finite() {
        return "$?".into();
    }
    let more = if whole { "" } else { "+" };
    if dollars >= 100.0 {
        let digits = format!("{dollars:.0}");
        let mut said = String::new();
        for (at, one) in digits.chars().enumerate() {
            if at > 0 && (digits.len() - at).is_multiple_of(3) {
                said.push(',');
            }
            said.push(one);
        }
        return format!("${said}{more}");
    }
    let places = if dollars > 0.0 && dollars < 0.01 {
        4
    } else {
        2
    };
    format!("${:.places$}{more}", dollars.max(0.0))
}

/// A count as Python writes one: a whole number as one.
fn count(one: f64) -> Value {
    if one.fract() == 0.0 && one.abs() < 9e15 {
        json!(one as i64)
    } else {
        json!(one)
    }
}

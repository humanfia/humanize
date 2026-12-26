//! One turn's walk, as whoever takes the turn is led through it: each concrete nous with the
//! tries of its own.

use std::time::{Duration, Instant};

use super::answers::{Answer, answers, owed};
use super::reading::route;
use super::walk::{Means, Next, Run, Walk};
use crate::seam::reach::{self, Again, Picked, Step};
use crate::session::lock;

/// The turn being taken at one concrete nous.
struct Taking {
    run: Run,
    /// It, after what every balance node on the way picked.
    names: Vec<String>,
    since: Instant,
    /// Which go it is, the first being 1.
    attempt: i64,
    tokens: u64,
}

enum At {
    Fresh,
    Taking(Taking),
    /// Waiting to be taken again there.
    Resting(Taking),
    /// Waiting for a virtual nous to be walked again.
    Between,
    Over,
}

pub struct Turn {
    means: Means,
    walk: Walk,
    picked: Picked,
    at: At,
    /// What the last go failed with, "" before one did.
    fault: String,
    again: Option<Again>,
}

fn count(said: i64) -> u32 {
    u32::try_from(said).unwrap_or(u32::MAX)
}

impl Turn {
    pub fn new(means: Means, walk: Walk, picked: Picked) -> Self {
        Self {
            means,
            walk,
            picked,
            at: At::Fresh,
            fault: String::new(),
            again: None,
        }
    }

    /// How long to wait for the next go at the same concrete nous, or None where it has none left.
    fn rests(&mut self, taking: &mut Taking, answer: &Answer) -> Option<Duration> {
        let Run { rule, deadline } = &taking.run;
        let goes = if answer.held {
            0
        } else {
            rule.tries.max(answer.tries)
        };
        if taking.attempt > goes {
            return None;
        }
        let next = taking.attempt + 1;
        let waiting = owed(answer, &rule.policy, next, || (self.means.draws)());
        let lasting = Duration::from_secs_f64(waiting);
        let ends = self.means.clock.now() + lasting;
        let limit = Duration::try_from_secs_f64(rule.timeout).unwrap_or(Duration::MAX);
        if (rule.timeout > 0.0 && ends - taking.since > limit)
            || deadline.is_some_and(|deadline| ends > deadline)
        {
            return None;
        }
        self.again = Some(Again::Route {
            taken: count(taking.attempt),
            goes: count(goes),
        });
        taking.attempt = next;
        Some(lasting)
    }

    fn finishes(&self, taking: &Taking, fault: Option<&str>) {
        let now = self.means.clock.now();
        let lasted = now - taking.since;
        let seen = &self.means.seen;
        seen.finished(&taking.names, lasted, taking.tokens, fault, now);
    }

    fn goes_on(&mut self, step: Option<Next>) -> Step {
        match step {
            None => Step::Spent,
            Some(Next::Wait { lasting, again }) => {
                self.at = At::Between;
                self.again = Some(again);
                Step::Wait(lasting)
            }
            Some(Next::Run(run)) => {
                let route = route(&run.rule.name);
                let picks = self.walk.picks().into_iter().map(|one| one.1);
                let names: Vec<_> = picks.chain([run.rule.name.clone()]).collect();
                self.means.seen.started(&names);
                self.at = At::Taking(Taking {
                    run,
                    names,
                    since: self.means.clock.now(),
                    attempt: 1,
                    tokens: 0,
                });
                Step::Take(route)
            }
        }
    }
}

impl reach::Walk for Turn {
    fn next(&mut self, fault: Option<&str>, skipped: bool) -> Step {
        self.again = None;
        let step = match std::mem::replace(&mut self.at, At::Over) {
            At::Over => return Step::Spent,
            At::Fresh => self.walk.next("", false),
            At::Between => self.walk.next(&self.fault, false),
            At::Resting(taking) => {
                let route = route(&taking.run.rule.name);
                self.at = At::Taking(taking);
                return Step::Take(route);
            }
            At::Taking(taking) if skipped => {
                // One that was tried and failed there already is no less tried.
                let tried = taking.attempt > 1;
                self.finishes(&taking, Some(if tried { &self.fault } else { "" }));
                let fault = match &*self.fault {
                    "" => "missing",
                    fault => fault,
                };
                self.walk.next(fault, !tried)
            }
            At::Taking(mut taking) => {
                fault.unwrap_or_default().clone_into(&mut self.fault);
                if let Some(lasting) = self.rests(&mut taking, &answers(&self.fault)) {
                    self.at = At::Resting(taking);
                    return Step::Wait(lasting);
                }
                self.finishes(&taking, Some(&self.fault));
                self.walk.next(&self.fault, false)
            }
        };
        self.goes_on(step)
    }

    fn again(&self) -> Option<Again> {
        self.again.clone()
    }

    fn landed(&mut self) {
        if let At::Taking(taking) = std::mem::replace(&mut self.at, At::Over) {
            self.finishes(&taking, None);
            lock(&self.picked.0).extend(self.walk.picks());
        }
    }

    fn spent(&mut self, tokens: u64) {
        if let At::Taking(taking) = &mut self.at {
            taking.tokens += tokens;
        }
    }
}

impl Drop for Turn {
    /// A turn cut off is no longer being taken, and failed at nothing.
    fn drop(&mut self) {
        if let At::Taking(taking) | At::Resting(taking) = &self.at {
            self.finishes(taking, None);
        }
    }
}

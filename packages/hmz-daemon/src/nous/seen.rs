//! What this process has seen of each nous lately, which the strategies of a balance node pick by.

use std::collections::{HashMap, VecDeque};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use crate::session::lock;

/// How far back tokens and a rate limit are remembered.
const LATELY: Duration = Duration::from_secs(60);

/// One nous a balance node may pick.
#[derive(Debug, Clone, PartialEq)]
pub struct Member {
    pub name: String,
    pub weight: i64,
    /// How many turns are being taken at it now.
    busy: i64,
    /// How long its turns have lately taken to answer, in seconds, 0 for none yet.
    latency: f64,
    /// What its turns spent in the last minute.
    tokens: u64,
    /// Whether it was rate-limited or out of quota in the last minute.
    pub cooling: bool,
}

#[derive(Default)]
struct Stats {
    busy: HashMap<String, i64>,
    latency: HashMap<String, f64>,
    tokens: HashMap<String, VecDeque<(Instant, u64)>>,
    cooling: HashMap<String, Instant>,
    turned: HashMap<String, HashMap<String, i64>>,
}

#[derive(Default)]
pub struct Seen(Mutex<Stats>);

/// The names, each once: a concrete nous a balance node picked is named twice.
fn once(names: &[String]) -> impl Iterator<Item = &String> {
    let first = |(at, name): &(usize, &String)| !names[..*at].contains(name);
    names.iter().enumerate().filter(first).map(|one| one.1)
}

impl Seen {
    /// Counts a turn begun at each of these nous.
    pub fn started(&self, names: &[String]) {
        let mut stats = lock(&self.0);
        for name in once(names) {
            *stats.busy.entry(name.clone()).or_default() += 1;
        }
    }

    /// Counts a turn ended at each of these nous, the concrete one last: `fault` for one that
    /// failed.
    pub fn finished(
        &self,
        names: &[String],
        lasted: Duration,
        tokens: u64,
        fault: Option<&str>,
        now: Instant,
    ) {
        let mut stats = lock(&self.0);
        for name in once(names) {
            let busy = stats.busy.entry(name.clone()).or_default();
            *busy = (*busy - 1).max(0);
            if fault.is_none() {
                let lasted = lasted.as_secs_f64();
                let latency = stats.latency.entry(name.clone());
                latency
                    .and_modify(|was| *was = 0.7 * *was + 0.3 * lasted)
                    .or_insert(lasted);
            }
            if tokens > 0 {
                let spent = stats.tokens.entry(name.clone()).or_default();
                spent.push_back((now, tokens));
                // As it goes: nobody may ever ask of one that no balance node names.
                while spent.front().is_some_and(|one| one.0 + LATELY < now) {
                    spent.pop_front();
                }
            }
        }
        // Only the concrete one failed so: a pick above it may yet answer elsewhere.
        if let (Some(name), Some("throttled" | "spent")) = (names.last(), fault) {
            stats.cooling.insert(name.clone(), now + LATELY);
        }
    }

    /// Leaves a nous for last for a while.
    pub fn cools(&self, name: &str, now: Instant) {
        lock(&self.0).cooling.insert(name.to_owned(), now + LATELY);
    }

    /// The members of a balance node as a strategy is shown them.
    pub fn members(&self, among: &[(String, i64)], now: Instant) -> Vec<Member> {
        let mut stats = lock(&self.0);
        let mut found = Vec::with_capacity(among.len());
        for (name, weight) in among {
            let spent = stats.tokens.get_mut(name).map_or(0, |spent| {
                spent.retain(|one| one.0 + LATELY >= now);
                spent.iter().map(|one| one.1).sum()
            });
            found.push(Member {
                name: name.clone(),
                weight: *weight,
                busy: stats.busy.get(name).copied().unwrap_or(0),
                latency: stats.latency.get(name).copied().unwrap_or(0.0),
                tokens: spent,
                cooling: stats.cooling.get(name).is_some_and(|until| *until > now),
            });
        }
        found
    }

    /// The member a strategy picks. `key` is the balance node, by the way walked to it; `draw`
    /// gives a number from 0 up to 1, and `price` what a member's model costs.
    pub fn picks<'a>(
        &self,
        how: &str,
        key: &str,
        members: &'a [Member],
        draw: impl FnOnce() -> f64,
        price: impl Fn(&str) -> Option<f64>,
    ) -> &'a str {
        let weight = |one: &Member| one.weight.max(1);
        let least = |by: &dyn Fn(&Member) -> (f64, i64)| {
            let mut all = members.iter();
            let first = all.next().expect("a balance node picks out of some");
            // The first of those alike, as they are written.
            all.fold(
                first,
                |best, one| if by(one) < by(best) { one } else { best },
            )
        };
        let picked = match how {
            "round-robin" => {
                // Each gains its weight, and the one furthest ahead gives all of them back.
                let mut stats = lock(&self.0);
                let turned = stats.turned.entry(key.to_owned()).or_default();
                for one in members {
                    *turned.entry(one.name.clone()).or_default() += weight(one);
                }
                let best = least(&|one| (0.0, -turned[&one.name]));
                let whole: i64 = members.iter().map(weight).sum();
                *turned.get_mut(&best.name).expect("just counted") -= whole;
                best
            }
            "least-busy" => least(&|one| (one.busy as f64, -one.weight)),
            "latency" => least(&|one| (one.latency, -one.weight)),
            "usage" => least(&|one| (one.tokens as f64 / weight(one) as f64, 0)),
            "cost" => least(&|one| (price(&one.name).unwrap_or(f64::INFINITY), 0)),
            _ => {
                let whole: i64 = members.iter().map(weight).sum();
                let drawn = draw() * whole as f64;
                let mut upto = 0;
                let mut all = members.iter();
                let picked = all.find(|one| {
                    upto += weight(one);
                    drawn < upto as f64
                });
                picked.or(members.last()).expect("one of some")
            }
        };
        &picked.name
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// One no balance node ever picks is remembered for no longer than the others.
    #[test]
    fn a_day_of_turns_is_not_remembered() {
        let (seen, began, name) = (Seen::default(), Instant::now(), ["claude/m".to_owned()]);
        for minute in 0..24 * 60 {
            let now = began + Duration::from_secs(minute * 60);
            seen.started(&name);
            seen.finished(&name, Duration::from_secs(1), 10, None, now);
        }
        assert!(lock(&seen.0).tokens["claude/m"].len() <= 2);
    }
}

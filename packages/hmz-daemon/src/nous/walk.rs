//! One turn's walk of a nous: the concrete nous to try, in order, and the waits between.
//!
//! The walk is written as it is walked, each step given to whoever carries it out and waited for,
//! as a future nothing but [`Walk::next`] polls.

use std::collections::HashMap;
use std::future::{Future, poll_fn};
use std::pin::Pin;
use std::sync::{Arc, Mutex};
use std::task::{Context, Poll, Waker};
use std::time::{Duration, Instant};

use super::answers::{answers, owed};
use super::book::Book;
use super::graph::{Graph, Node, Nous};
use super::seen::Seen;
use crate::seam::reach::{Again, Clock};
use crate::session::lock;

/// How deep one nous may name another before a walk goes no further in, which only a book written
/// by hand does.
pub const DEEPEST: usize = 32;

/// What a concrete nous's model costs for a million tokens in and out, where that is known.
pub type Price = dyn Fn(&str) -> Option<f64> + Send + Sync;

/// What a walk is made with.
#[derive(Clone)]
pub struct Means {
    pub seen: Arc<Seen>,
    pub clock: Arc<dyn Clock>,
    /// Gives numbers from 0 up to 1, at random.
    pub draws: Arc<dyn Fn() -> f64 + Send + Sync>,
    pub price: Arc<Price>,
}

/// A turn to take at one concrete nous, with that nous's own tries.
#[derive(Debug, Clone, PartialEq)]
pub struct Run {
    /// It, and what is written down about it.
    pub rule: Nous,
    /// When no other try of it is begun.
    pub deadline: Option<Instant>,
}

#[derive(Debug, Clone, PartialEq)]
pub enum Next {
    Run(Run),
    /// A wait before a virtual nous is walked again.
    Wait {
        lasting: Duration,
        again: Again,
    },
}

/// What a walk hands whoever carries it out, and is handed back.
#[derive(Default)]
struct Hands {
    next: Option<Next>,
    fault: Option<String>,
    /// What the balance nodes walked into are now at, outermost first, by the way to each.
    picks: Vec<(String, String)>,
    /// How many turns were taken, whatever came of them.
    taken: u64,
}

struct Walking {
    book: Arc<Book>,
    means: Means,
    /// What each balance node picked the last time a turn of this conversation landed.
    landed: HashMap<String, String>,
    hands: Mutex<Hands>,
}

/// What a nous or a graph failed with, and whether what ended it was a deadline.
type Failed = (String, bool);

pub struct Walk {
    walking: Arc<Walking>,
    going: Pin<Box<dyn Future<Output = Failed> + Send>>,
    over: bool,
}

impl Walk {
    pub fn new(root: &str, book: Arc<Book>, means: Means, landed: HashMap<String, String>) -> Self {
        let walking = Arc::new(Walking {
            book,
            means,
            landed,
            hands: Mutex::default(),
        });
        let going = Box::pin({
            let (walking, root) = (walking.clone(), root.to_owned());
            async move { walking.nous(&root, &[], None, String::new()).await }
        });
        Self {
            walking,
            going,
            over: false,
        }
    }

    /// The next step, the last having failed with `fault`: None once there is nowhere left.
    /// A turn `skipped` before anything was asked spends no try of a balance node.
    pub fn next(&mut self, fault: &str, skipped: bool) -> Option<Next> {
        if self.over {
            return None;
        }
        {
            let mut hands = lock(&self.walking.hands);
            if let Some(Next::Run(_)) = hands.next.take()
                && !skipped
            {
                hands.taken += 1;
            }
            hands.fault = Some(fault.to_owned());
        }
        let mut context = Context::from_waker(Waker::noop());
        self.over = self.going.as_mut().poll(&mut context).is_ready();
        lock(&self.walking.hands).next.clone()
    }

    /// The members the balance nodes walked into are now at, outermost first.
    pub fn picks(&self) -> Vec<(String, String)> {
        lock(&self.walking.hands).picks.clone()
    }
}

impl Walking {
    /// Hands out a step, and waits for what it failed with.
    async fn steps(&self, next: Next) -> String {
        {
            let mut hands = lock(&self.hands);
            hands.next = Some(next);
            hands.fault = None;
        }
        poll_fn(|_| match lock(&self.hands).fault.take() {
            Some(fault) => Poll::Ready(fault),
            None => Poll::Pending,
        })
        .await
    }

    fn now(&self) -> Instant {
        self.means.clock.now()
    }

    fn past(&self, deadline: Option<Instant>) -> bool {
        deadline.is_some_and(|deadline| self.now() >= deadline)
    }

    /// Walks one nous: its body as it is tried again, then its `then`. `before` is what the turn
    /// failed with last, which is what one no time is left to begin fails with.
    fn nous<'a>(
        &'a self,
        name: &'a str,
        above: &'a [String],
        deadline: Option<Instant>,
        before: String,
    ) -> Pin<Box<dyn Future<Output = Failed> + Send + 'a>> {
        Box::pin(async move {
            let missing = || ("missing".to_owned(), false);
            if above.iter().any(|one| one == name) || above.len() >= DEEPEST {
                return missing();
            }
            let own = self.book.ruled(name);
            if !name.contains('/') && own.graph.is_none() {
                return missing();
            }
            let inside = [above, &[name.to_owned()]].concat();
            let (mut fault, mut expired) = (before, false);
            if let Some(graph) = &own.graph {
                (fault, expired) = self.tries(&own, graph, &inside, deadline, fault).await;
            } else {
                if self.past(deadline) {
                    return (fault, true);
                }
                let rule = own.clone();
                fault = self.steps(Next::Run(Run { rule, deadline })).await;
            }
            if let Some(then) = &own.then {
                (fault, expired) = self.graph(then, &inside, deadline, fault).await;
            }
            (fault, expired)
        })
    }

    /// Walks the graph of a virtual nous, again for as many tries as it has.
    async fn tries(
        &self,
        own: &Nous,
        graph: &Graph,
        inside: &[String],
        deadline: Option<Instant>,
        before: String,
    ) -> Failed {
        let since = self.now();
        let limit = Some(own.timeout).filter(|one| *one > 0.0);
        let limit = limit.and_then(|one| Duration::try_from_secs_f64(one).ok());
        let ends = limit.and_then(|limit| since.checked_add(limit));
        let inner = match (ends, deadline) {
            (Some(ends), Some(deadline)) => Some(ends.min(deadline)),
            (ends, deadline) => ends.or(deadline),
        };
        let mut failed = (before, false);
        let mut attempt = 0;
        loop {
            attempt += 1;
            if attempt > 1 {
                let answer = answers(&failed.0);
                if answer.held || attempt - 1 > own.tries {
                    return failed;
                }
                let unpaced = super::answers::Answer {
                    paced: false,
                    ..answer
                };
                let waiting = owed(&unpaced, &own.policy, attempt, || (self.means.draws)());
                let lasting = Duration::from_secs_f64(waiting);
                let over = self.now() + lasting;
                if ends.is_some_and(|ends| over > ends)
                    || deadline.is_some_and(|deadline| over > deadline)
                {
                    return failed;
                }
                let again = Again::Nous {
                    name: own.name.clone(),
                    taken: u32::try_from(attempt - 1).unwrap_or(u32::MAX),
                    goes: u32::try_from(own.tries).unwrap_or(u32::MAX),
                };
                self.steps(Next::Wait { lasting, again }).await;
            }
            failed = self.graph(graph, inside, inner, failed.0).await;
        }
    }

    /// Walks one graph from its start.
    async fn graph(
        &self,
        graph: &Graph,
        above: &[String],
        deadline: Option<Instant>,
        before: String,
    ) -> Failed {
        let mut failed = (before, false);
        let mut at = graph.node(&graph.start);
        for _ in 0..=graph.nodes.len() {
            let Some(node) = at else { break };
            failed = if node.uses.is_empty() {
                self.balance(node, above, deadline, failed.0).await
            } else {
                self.nous(&node.uses, above, deadline, failed.0).await
            };
            at = node.after(&failed.0).and_then(|to| graph.node(to));
        }
        failed
    }

    /// Tries the members of a balance node, picked by its strategy, until as many as it says
    /// have failed.
    async fn balance(
        &self,
        node: &Node,
        above: &[String],
        deadline: Option<Instant>,
        before: String,
    ) -> Failed {
        let key = [above, std::slice::from_ref(&node.id)].concat().join(">");
        let mut left = node.among.clone();
        let limit = if node.spread > 0 {
            usize::try_from(node.spread).unwrap_or(usize::MAX)
        } else {
            left.len()
        };
        let mut fault = before;
        let (mut tried, mut expired) = (0, false);
        if left.is_empty() && self.past(deadline) {
            return (fault, true);
        }
        while !left.is_empty() && tried < limit {
            // Past the deadline none is begun, so none is picked or cooled.
            if self.past(deadline) {
                expired = true;
                break;
            }
            let pick = self.picks(node, &key, &left);
            left.retain(|one| one.0 != pick);
            let taken = {
                let mut hands = lock(&self.hands);
                hands.picks.push((key.clone(), pick.clone()));
                hands.taken
            };
            let (got, hit) = self.nous(&pick, above, deadline, fault.clone()).await;
            let took = {
                let mut hands = lock(&self.hands);
                hands.picks.pop();
                hands.taken > taken
            };
            if !took {
                if hit {
                    expired = true;
                    if tried == 0 {
                        fault = got;
                    }
                }
                continue;
            }
            fault = got;
            tried += 1;
            if ["throttled", "spent"].contains(&&*fault) {
                self.means.seen.cools(&pick, self.now());
            }
        }
        match (tried, expired) {
            (0, false) => ("missing".to_owned(), false),
            (tried, expired) => (fault, expired && tried == 0),
        }
    }

    /// The member to try next: the one this conversation landed on last, or the strategy's. One
    /// rate-limited lately is the likeliest to be again, and is left until no other is.
    fn picks(&self, node: &Node, key: &str, left: &[(String, i64)]) -> String {
        let seen = &self.means.seen;
        let members = seen.members(left, self.now());
        let warm: Vec<_> = members.iter().filter(|one| !one.cooling).cloned().collect();
        let warm = if warm.is_empty() { members } else { warm };
        if let Some(kept) = self.landed.get(key)
            && warm.iter().any(|one| one.name == *kept)
        {
            return kept.clone();
        }
        let draw = || (self.means.draws)();
        let price = |name: &str| (self.means.price)(name);
        seen.picks(&node.balance, key, &warm, draw, price)
            .to_owned()
    }
}

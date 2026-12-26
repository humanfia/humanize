//! How the epic of one host stands, worked out of the messages it sends a frontend.

use std::collections::{BTreeSet, HashMap};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use serde_json::{Map, Value, json};
use tokio_util::sync::CancellationToken;

use super::bill::{Bill, Kinds, Pricing};
use super::graph::Graph;
use super::said::{lasting, tallied, tenths};
use super::tally::{Seen, Tally};
use crate::seam::money::spelled;
use crate::seam::run::mono;
use crate::session::lock;
use crate::trace::drivers::Logs;

/// How often the logs of a run are looked at, and how often its figures are told at most.
const EVERY: Duration = Duration::from_secs(1);

/// One run, from when it was heard to have started.
#[derive(Clone)]
struct Counting {
    bill: Arc<Mutex<Bill>>,
    sessions: Arc<Mutex<Vec<Seen>>>,
    over: CancellationToken,
}

struct State {
    /// The run in front, as its host numbers runs, or 0 before any.
    run: u64,
    began: f64,
    until: Option<f64>,
    agents: Graph,
    sessions: Graph,
    bill: Arc<Mutex<Bill>>,
    /// Every run not over yet: one stopped and still unwinding behind the next is counted until
    /// it ends, which is when its last turn's tokens are in.
    going: HashMap<u64, Counting>,
}

/// The epic a frontend of a host follows.
pub struct Following {
    logs: Arc<dyn Logs>,
    prices: Arc<dyn Pricing>,
    state: Mutex<State>,
}

fn text<'a>(of: &'a Value, name: &str) -> &'a str {
    of[name].as_str().unwrap_or("")
}

fn number(of: &Value, name: &str) -> u64 {
    of[name].as_u64().unwrap_or(0)
}

impl Following {
    /// `logs` reads the logs of the sessions, and `prices` says what their tokens came to.
    pub fn new(logs: Arc<dyn Logs>, prices: Arc<dyn Pricing>) -> Self {
        Self {
            logs,
            prices,
            state: Mutex::new(State {
                run: 0,
                began: 0.0,
                until: None,
                agents: Graph::default(),
                sessions: Graph::default(),
                bill: Arc::new(Mutex::new(Bill::new(0.0))),
                going: HashMap::new(),
            }),
        }
    }

    /// Takes one message of the subscription.
    pub fn told(&self, message: &Value) {
        match text(message, "type") {
            "started" => self.started(message),
            "run" if text(message, "state") == "running" => {
                // Of a run whose start is no longer kept.
                if number(message, "run") > lock(&self.state).run {
                    self.started(message);
                }
            }
            "opened" => self.opened(message),
            "event" => self.heard(message),
            "ended" => {
                // When it did, which for one read back is long before now.
                let at = message["mono"].as_f64().unwrap_or_else(mono);
                self.ended(number(message, "run"), at);
            }
            _ => {}
        }
    }

    /// Takes a run that has started as the one in front, and answers what reads its logs.
    fn begins(&self, said: &Value) -> (Tally, Counting) {
        let (run, began) = (number(said, "run"), said["began"].as_f64());
        let began = began.unwrap_or_else(mono);
        let tally = Tally::new(self.prices.clone());
        let counting = Counting {
            bill: Arc::new(Mutex::new(Bill::new(began))),
            sessions: tally.sessions.clone(),
            over: CancellationToken::new(),
        };
        let mut state = lock(&self.state);
        state.run = run;
        state.began = began;
        state.until = None;
        state.agents = Graph::new(began);
        state.sessions = Graph::new(began);
        state.bill = counting.bill.clone();
        if let Some(before) = state.going.insert(run, counting.clone()) {
            before.over.cancel();
        }
        (tally, counting)
    }

    fn started(&self, said: &Value) {
        let (mut tally, counting) = self.begins(said);
        let logs = self.logs.clone();
        tokio::spawn(async move {
            loop {
                let over = tokio::time::timeout(EVERY, counting.over.cancelled()).await;
                if over.is_ok() {
                    // Once more, for what the last turn wrote on its way out.
                    return tally.ends(&*logs, &counting.bill, mono).await;
                }
                tally.reads(&*logs, &counting.bill, mono).await;
            }
        });
    }

    fn opened(&self, said: &Value) {
        // A person holds no conversation to count.
        if said["person"] == true {
            return;
        }
        let state = lock(&self.state);
        let Some(counting) = state.going.get(&number(said, "run")) else {
            return;
        };
        let counts = said["counts"].as_array().into_iter().flatten();
        let counts = counts.filter_map(Value::as_str).map(str::to_owned);
        let seen = Seen {
            key: text(said, "key").to_owned(),
            agent: text(said, "agent").to_owned(),
            harness: text(said, "cli").to_owned(),
            model: text(said, "model").to_owned(),
            counts: counts.collect(),
            idents: BTreeSet::new(),
            kept: text(said, "kept").to_owned(),
            since: said["wall"].as_f64().unwrap_or(0.0),
        };
        // Before its first turn: a kind nothing was spent on is told from one never counted.
        lock(&counting.bill).reports(&seen.agent, seen.counts.clone());
        lock(&counting.sessions).push(seen);
    }

    fn heard(&self, said: &Value) {
        let mut state = lock(&self.state);
        let state = &mut *state;
        let (agent, now) = (text(said, "agent"), said["mono"].as_f64());
        let now = now.unwrap_or_else(mono);
        // One unwinding behind the next numbers its conversations as that one does, so what it
        // says is its agent's alone.
        let ours = number(said, "run") == state.run;
        let session = Some(text(said, "session")).filter(|one| ours && !one.is_empty());
        spends(state, said, agent, session, now);
        lock(&state.bill).stirs();
        if let (Some(session), Some(counting)) = (session, state.going.get(&state.run)) {
            let ident = text(said, "ident");
            let mut sessions = lock(&counting.sessions);
            let seen = sessions.iter_mut().rfind(|one| one.key == session);
            if let Some(seen) = seen.filter(|_| !ident.is_empty()) {
                seen.idents.insert(ident.to_owned());
            }
        }
        let (kind, whose) = (text(said, "kind"), text(said, "whose"));
        let said = text(said, "text");
        let (named, about) = said.split_once(' ').unwrap_or((said, ""));
        let about = if about.is_empty() { named } else { about };
        let graphs = [
            Some((&mut state.agents, agent)),
            session.map(|one| (&mut state.sessions, one)),
        ];
        for (graph, name) in graphs.into_iter().flatten() {
            match kind {
                "begins" => graph.begins(name, now),
                "ends" => graph.ends(name, now),
                "subagent" => graph.started(name, whose, about),
                "subagent-ends" => graph.finished(name, whose, about),
                _ => {}
            }
        }
    }

    fn ended(&self, run: u64, now: f64) {
        let mut state = lock(&self.state);
        let Some(counting) = state.going.remove(&run) else {
            return;
        };
        counting.over.cancel();
        lock(&counting.bill).stops(now);
        if Arc::ptr_eq(&counting.bill, &state.bill) {
            state.until = Some(now);
        }
    }

    /// The `figures` of the epic at a moment, or None before it has started.
    pub fn figures(&self, now: f64) -> Option<Value> {
        let state = lock(&self.state);
        if state.run == 0 {
            return None;
        }
        let now = state.until.unwrap_or(now);
        let elapsed = (now - state.began).max(0.0);
        let (handovers, latest) = state.agents.handovers();
        let mut bill = lock(&state.bill);
        let spending = bill.spending(now, &*self.prices);
        let reckoning = bill.reckoning(&spending);
        drop(bill);
        let spent = spending.iter().map(|one| {
            json!({
                "model": one.model, "tokens": one.tokens, "rate": tenths(one.rate),
                "dollars": one.dollars.map(finite), "money": one.dollars.map_or(String::new(), |one| spelled(one, true)),
                "kinds": one.kinds,
            })
        });
        let counted = reckoning.iter();
        let counted =
            counted.map(|one| json!({"kind": one.kind, "tokens": one.tokens, "whole": one.whole}));
        Some(json!({
            "type": "figures", "run": state.run, "elapsed": tenths(elapsed),
            "lasting": lasting(elapsed), "ended": state.until.is_some(),
            "agents": state.agents.nodes(now), "sessions": state.sessions.nodes(now),
            "handovers": handovers, "latest": latest,
            "spending": spent.collect::<Vec<_>>(), "reckoning": counted.collect::<Vec<_>>(),
            "tally": tallied(&spending, &reckoning),
        }))
    }

    /// Hands `sends` the figures where they have changed, once a second, until it answers that
    /// nobody is told them any more.
    pub async fn tells(&self, sends: impl Fn(Option<Value>) -> bool) {
        let mut last = None;
        loop {
            let figures = self
                .figures(mono())
                .filter(|one| last.as_ref() != Some(one));
            if figures.is_some() {
                last.clone_from(&figures);
            }
            if !sends(figures) {
                return;
            }
            tokio::time::sleep(EVERY).await;
        }
    }
}

impl Drop for Following {
    fn drop(&mut self) {
        for (_, one) in lock(&self.state).going.drain() {
            one.over.cancel();
        }
    }
}

/// A sum of money as every message says one.
fn finite(dollars: f64) -> Value {
    if dollars.is_finite() {
        json!(dollars)
    } else {
        json!("Infinity")
    }
}

/// Counts what a turn spent, by the model it was spent on.
fn spends(state: &mut State, said: &Value, agent: &str, session: Option<&str>, now: f64) {
    let counted = |of: &Map<String, Value>| -> Vec<(String, f64)> {
        let each = of.iter();
        each.filter_map(|(name, one)| Some((name.clone(), one.as_f64()?)))
            .collect()
    };
    let tokens = said["tokens"].as_object().map(counted).unwrap_or_default();
    let spent = said["spent"].as_object().map(counted).unwrap_or_default();
    let whole: f64 = tokens.iter().map(|one| one.1).sum();
    let models = tokens.len();
    for (model, count) in tokens {
        if count <= 0.0 {
            continue;
        }
        // A turn over two models says the kinds of both together, which are divided by what each
        // took: dropped, they would be missing from every figure.
        let kinds = spent.iter();
        let kinds: Kinds = kinds
            .map(|(kind, one)| {
                let one = if models == 1 {
                    *one
                } else {
                    one * count / whole
                };
                (kind.clone(), one)
            })
            .collect();
        let count = count as u64;
        state.agents.used(agent, count);
        if let Some(session) = session {
            state.sessions.used(session, count);
        }
        let kinds = Some(&kinds).filter(|one| !one.is_empty());
        lock(&state.bill).told(&model, count, kinds, now);
    }
}

#[cfg(test)]
#[path = "failing_tests.rs"]
mod failing;

#[cfg(test)]
#[path = "following_tests.rs"]
mod tests;

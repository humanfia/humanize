//! What a run has spent, by the model that took it and by kind of token, and how fast.

use std::collections::{BTreeSet, VecDeque};
use std::sync::Arc;

use hmz_wire::harness::Usage as Tokens;
use serde_json::{Map, Value, json};

use super::listed::Listed;
use super::words::{tenths, thousands};
use crate::seam::money::spelled;
use crate::seam::reach::Prices;

/// How far back the rate is measured, in seconds.
const WINDOW: f64 = 300.0;
/// How long what is worked out may stand while nothing happens, in seconds: a rate falls on the
/// clock alone.
const FIGURED: f64 = 5.0;
/// Under how much of a token a difference is what a division left over.
const DUST: f64 = 1.0;
/// Every kind of token counted everywhere, in the order it is drawn. Any other comes after.
const KINDS: [&str; 5] = ["input", "output", "cache_read", "cache_write", "reasoning"];
const DOT: &str = " · ";

type Kinds = Listed<String, f64>;

/// What went on one model, and what was last worked out of it.
#[derive(Debug, Clone, Default)]
struct Spent {
    tokens: u64,
    /// By kind, and under "" what no kind was said of, which no price can be put on.
    kinds: Kinds,
    rate: f64,
    dollars: Option<f64>,
}

#[derive(Default)]
pub struct Bill {
    prices: Option<Arc<dyn Prices>>,
    models: Listed<String, Spent>,
    /// When output was last counted, on what and how much, for as long as the window.
    recent: VecDeque<(f64, String, f64)>,
    /// The kinds each agent's harness reports: a kind it never says is not one it spent none of.
    reports: Listed<String, BTreeSet<String>>,
    /// Whether anything happened since what is worked out was.
    astir: bool,
    figured: f64,
}

impl Bill {
    pub fn new(prices: Option<Arc<dyn Prices>>) -> Self {
        Self {
            prices,
            ..Self::default()
        }
    }

    pub fn reporting(&mut self, agent: &str, kinds: BTreeSet<String>) {
        *self.reports.or_default(&agent.to_owned()) = kinds;
    }

    pub fn stirs(&mut self) {
        self.astir = true;
    }

    /// Counts tokens spent on a model, by kind where that was said.
    pub fn spend(&mut self, model: &str, tokens: u64, kinds: &[(String, f64)], now: f64) {
        let model = model.to_owned();
        let spent = self.models.or_default(&model);
        spent.tokens += tokens;
        for (kind, count) in kinds {
            *spent.kinds.or_default(kind) += count;
        }
        let rest = tokens as f64 - kinds.iter().map(|one| one.1).sum::<f64>();
        if rest >= DUST {
            *spent.kinds.or_default(&String::new()) += rest;
        }
        let output = kinds.iter().filter(|one| one.0 == "output");
        let output = output.fold(0.0, |all, one| all + one.1.max(0.0));
        self.recent.push_back((now, model, output));
        self.astir = true;
    }

    /// Works out afresh how fast each model is written to and what it came to.
    fn figures(&mut self, began: f64, now: f64) {
        let before = self.recent.len();
        while self.recent.front().is_some_and(|one| one.0 < now - WINDOW) {
            self.recent.pop_front();
        }
        let aged = self.recent.len() < before;
        if !aged && !self.astir && now - self.figured < FIGURED {
            return;
        }
        (self.astir, self.figured) = (false, now);
        let over = (now - began).min(WINDOW);
        let models: Vec<String> = self.models.iter().map(|one| one.0.clone()).collect();
        for model in models {
            let lately = self.recent.iter().filter(|one| one.1 == model);
            // Folded, as the sum of nothing is below nothing.
            let lately = lately.fold(0.0, |all, one| all + one.2);
            let spent = self.models.or_default(&model);
            // Output alone: the input of a turn is its whole conversation said again.
            spent.rate = if over > 0.0 { lately / over } else { 0.0 };
            spent.dollars = dollars(self.prices.as_deref(), &model, &spent.kinds);
        }
    }

    /// What went on each kind over every model, and whether that is all that did.
    fn reckoning(&self) -> Vec<(String, f64, bool)> {
        let mut counted = Kinds::default();
        let mut unnamed = false;
        for (_, spent) in self.models.iter() {
            for (kind, tokens) in spent.kinds.iter() {
                if kind.is_empty() {
                    unnamed |= *tokens >= DUST;
                } else {
                    *counted.or_default(kind) += tokens;
                }
            }
        }
        let told: Vec<&BTreeSet<String>> = self.reports.iter().map(|one| one.1).collect();
        let whole = |kind: &str| told.iter().all(|one| one.contains(kind));
        // Of a run whose agents said nothing of what they report, what was counted is all.
        let known = |kind: &str| told.iter().any(|one| one.contains(kind));
        let spent = |kind: &str| counted.get(&kind.to_owned()).copied().unwrap_or(0.0);
        let mut held: Vec<String> = KINDS
            .iter()
            .filter(|kind| {
                known(kind)
                    || spent(kind) > 0.0
                    || told.is_empty() && counted.get(&(**kind).to_owned()).is_some()
            })
            .map(|kind| (*kind).to_owned())
            .collect();
        let others = counted.iter().map(|one| one.0.clone());
        let others: BTreeSet<String> = others.filter(|one| !KINDS.contains(&&**one)).collect();
        held.extend(others);
        held.into_iter()
            .map(|kind| {
                let (tokens, whole) = (spent(&kind), whole(&kind) && !unnamed);
                (kind, tokens, whole)
            })
            .collect()
    }

    /// What was spent as it is said: `spending`, `reckoning` and `tally`.
    pub fn said(&mut self, began: f64, now: f64) -> Map<String, Value> {
        self.figures(began, now);
        let reckoning = self.reckoning();
        let spending = self.models.iter().map(|(model, spent)| {
            let kinds = spent.kinds.iter();
            let kinds: Map<String, Value> = kinds.map(|(k, n)| (k.clone(), json!(n))).collect();
            json!({
                "model": model,
                "tokens": spent.tokens,
                "rate": tenths(spent.rate),
                "dollars": spent.dollars.map(finite),
                "money": spent.dollars.map_or(String::new(), |one| spelled(one, true)),
                "kinds": kinds,
            })
        });
        let spending: Vec<Value> = spending.collect();
        let said = |(kind, tokens, whole): &(String, f64, bool)| json!({"kind": kind, "tokens": tokens, "whole": whole});
        let mut told = Map::new();
        told.insert("spending".into(), json!(spending));
        let counted: Vec<Value> = reckoning.iter().map(said).collect();
        told.insert("reckoning".into(), json!(counted));
        told.insert("tally".into(), json!(self.tally(&reckoning)));
        told
    }

    /// The two lines a run's spending is drawn in: by kind, then the bill and the rate. A figure
    /// some of which could not be counted is marked `+`.
    fn tally(&self, reckoning: &[(String, f64, bool)]) -> Vec<String> {
        let spent = || self.models.iter().map(|one| one.1);
        let tokens: u64 = spent().map(|one| one.tokens).sum();
        if tokens == 0 {
            return Vec::new();
        }
        let billed: Vec<f64> = spent().filter_map(|one| one.dollars).collect();
        let costing = if billed.is_empty() {
            String::new()
        } else {
            let short = billed.len() < spent().count();
            let short = if short { "+" } else { "" };
            format!("{}{short}{DOT}", spelled(billed.iter().sum(), true))
        };
        let kinds = reckoning.iter().map(|(kind, tokens, whole)| {
            let short = if *whole { "" } else { "+" };
            format!("{kind} {}{short}", thousands(*tokens))
        });
        let mut kinds = kinds.collect::<Vec<_>>().join(DOT);
        if kinds.is_empty() {
            kinds = format!("{} tokens", thousands(tokens as f64));
        }
        let rate = spent().fold(0.0, |all, one| all + one.rate);
        vec![kinds, format!("{costing}{rate:.0} out/s")]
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

/// What the kinds of one model's tokens came to: None where nobody prices it, and no number
/// where the list says none. Tokens of no kind are left out, so that it is a floor under them.
fn dollars(prices: Option<&dyn Prices>, model: &str, kinds: &Kinds) -> Option<f64> {
    if kinds.is_empty() {
        return None;
    }
    let named = kinds.iter().filter(|one| !one.0.is_empty());
    let tokens = Tokens {
        kinds: named.map(|(kind, count)| (kind.clone(), *count)).collect(),
        ..Tokens::default()
    };
    match prices?.quote(model, &tokens) {
        Ok(quote) if quote.dollars == 0.0 && !quote.complete => None,
        Ok(quote) => Some(quote.dollars),
        Err(_) => Some(f64::INFINITY),
    }
}

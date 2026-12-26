//! What an epic has done and spent, worked out of the records its host tells, for a frontend
//! that attached with `figures`.

mod bill;
mod graph;
mod listed;
pub mod words;

use std::sync::Arc;

use serde_json::{Map, Value, json};

use crate::seam::reach::Prices;
use bill::Bill;
use graph::Graph;
use words::{lasting, tenths};

/// The run in front of one frontend, followed. Every moment is of the machine's own clock, in
/// seconds, as the records say theirs.
#[derive(Default)]
pub struct Figures {
    prices: Option<Arc<dyn Prices>>,
    /// The run, as its host numbers it, or 0 before any.
    run: u64,
    began: f64,
    ended: Option<f64>,
    agents: Graph,
    sessions: Graph,
    bill: Bill,
}

fn text<'a>(said: &'a Value, name: &str) -> &'a str {
    said[name].as_str().unwrap_or("")
}

impl Figures {
    pub fn new(prices: Option<Arc<dyn Prices>>) -> Self {
        Self {
            prices,
            ..Self::default()
        }
    }

    /// Takes what one message of the host means for them.
    pub fn follows(&mut self, message: &Value, now: f64) {
        let run = message["run"].as_u64().unwrap_or(0);
        match text(message, "type") {
            "started" => self.starts(message, run),
            // Its `started` was not kept for this frontend, or not asked for.
            "run" if message["state"] == "running" && run > self.run => self.starts(message, run),
            "opened" if run == self.run && message["person"] != true => {
                let kinds = message["counts"].as_array().into_iter().flatten();
                let kinds = kinds.filter_map(Value::as_str).map(ToOwned::to_owned);
                self.bill.reporting(text(message, "agent"), kinds.collect());
            }
            "event" => self.hears(message, run == self.run),
            "ended" if run == self.run && self.ended.is_none() => {
                self.ended = Some(message["mono"].as_f64().unwrap_or(now));
                self.bill.stirs();
            }
            _ => {}
        }
    }

    fn starts(&mut self, message: &Value, run: u64) {
        let prices = self.prices.clone();
        *self = Self {
            run,
            began: message["began"].as_f64().unwrap_or(0.0),
            bill: Bill::new(prices.clone()),
            prices,
            ..Self::default()
        };
    }

    /// Takes one thing a turn said. One of a run still unwinding behind the one in front numbers
    /// its sessions as that one does, so that it is told of its agent alone.
    fn hears(&mut self, said: &Value, ours: bool) {
        let agent = text(said, "agent");
        let session = Some(text(said, "session")).filter(|one| ours && !one.is_empty());
        let now = said["mono"].as_f64().unwrap_or(0.0);
        self.spends(said, agent, session, now);
        self.bill.stirs();
        let about = text(said, "text");
        let nodes = [
            (&mut self.agents, Some(agent)),
            (&mut self.sessions, session),
        ];
        for (graph, name) in nodes {
            let Some(name) = name else { continue };
            match text(said, "kind") {
                "begins" => graph.begins(name, now),
                "ends" => graph.ends(name, now),
                kind @ ("subagent" | "subagent-ends") => {
                    let (named, about) = about.split_once(' ').unwrap_or((about, ""));
                    let about = if about.is_empty() { named } else { about };
                    graph.fleet(name, text(said, "whose"), about, kind == "subagent");
                }
                _ => {}
            }
        }
    }

    /// Counts what a turn says it spent. Its kinds are of the whole turn, so that of one that
    /// spanned two models each is given its share of every kind.
    fn spends(&mut self, said: &Value, agent: &str, session: Option<&str>, now: f64) {
        let tokens = said["tokens"].as_object().into_iter().flatten();
        let tokens: Vec<(&String, u64)> = tokens
            .map(|(model, count)| (model, count.as_f64().unwrap_or(0.0).max(0.0) as u64))
            .collect();
        let spent = said["spent"].as_object().into_iter().flatten();
        let spent: Vec<(&String, f64)> = spent
            .map(|(kind, count)| (kind, count.as_f64().unwrap_or(0.0)))
            .collect();
        let whole: u64 = tokens.iter().map(|one| one.1).sum();
        for (model, count) in &tokens {
            if *count == 0 {
                continue;
            }
            let share = |kind: f64| match tokens.len() {
                1 => kind,
                _ => kind * *count as f64 / whole as f64,
            };
            let kinds = spent
                .iter()
                .map(|(kind, one)| ((*kind).clone(), share(*one)));
            let kinds: Vec<(String, f64)> = kinds.collect();
            self.agents.spend(agent, *count);
            if let Some(session) = session {
                self.sessions.spend(session, *count);
            }
            self.bill.spend(model, *count, &kinds, now);
        }
    }

    /// The `figures` message, or None before any run.
    pub fn said(&mut self, now: f64) -> Option<Value> {
        if self.run == 0 {
            return None;
        }
        let now = self.ended.unwrap_or(now);
        let elapsed = (now - self.began).max(0.0);
        let mut said = Map::new();
        for (key, one) in [
            ("type", json!("figures")),
            ("run", json!(self.run)),
            ("elapsed", json!(tenths(elapsed))),
            ("lasting", json!(lasting(elapsed))),
            ("ended", json!(self.ended.is_some())),
            ("agents", json!(self.agents.nodes(self.began, now))),
            ("sessions", json!(self.sessions.nodes(self.began, now))),
            ("handovers", json!(self.agents.handovers())),
            ("latest", self.agents.latest()),
        ] {
            said.insert(key.to_owned(), one);
        }
        said.extend(self.bill.said(self.began, now));
        Some(Value::Object(said))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::seam::Failure;
    use crate::seam::money::Counting;
    use crate::seam::reach::Quote;
    use hmz_wire::harness::Usage as Tokens;

    /// Prices input and output alone, and nothing of a model called `unlisted`.
    struct List;

    impl Prices for List {
        fn quote(&self, model: &str, tokens: &Tokens) -> Result<Quote, Failure> {
            let of = |kind: &str| tokens.kinds.get(kind).copied().unwrap_or(0.0);
            let listed = model != "unlisted";
            Ok(Quote {
                dollars: if listed {
                    of("input") * 1e-6 + of("output") * 5e-6
                } else {
                    0.0
                },
                complete: listed,
                counting: Counting::Exact,
            })
        }

        fn sheet(&self) -> Value {
            json!({})
        }
    }

    fn close(left: &Value, right: &Value) -> bool {
        match (left, right) {
            (Value::Number(left), Value::Number(right)) => {
                let (left, right) = (left.as_f64().unwrap(), right.as_f64().unwrap());
                (left - right).abs() <= 1e-9 * left.abs().max(1.0)
            }
            (Value::Array(left), Value::Array(right)) => {
                left.len() == right.len() && left.iter().zip(right).all(|(a, b)| close(a, b))
            }
            (Value::Object(left), Value::Object(right)) => {
                left.keys().eq(right.keys()) && left.iter().zip(right).all(|(a, b)| close(a.1, b.1))
            }
            (left, right) => left == right,
        }
    }

    /// Each run of `golden.json` is records with the moment each came, and between them what the
    /// Python daemon worked out of those so far at the moment it was asked.
    #[test]
    fn figures_are_worked_out_as_they_were() {
        let runs: Value = serde_json::from_str(include_str!("golden.json")).unwrap();
        for (at, run) in runs.as_array().unwrap().iter().enumerate() {
            let mut figures = Figures::new(Some(Arc::new(List)));
            for step in run.as_array().unwrap() {
                let now = step["now"].as_f64().unwrap();
                if let Some(message) = step.get("told") {
                    figures.follows(message, now);
                    continue;
                }
                let mut said = figures.said(now).unwrap_or(Value::Null);
                if let Value::Object(said) = &mut said {
                    said.shift_remove("type");
                }
                assert!(
                    close(&said, &step["figures"]),
                    "run {at} at {now}:\n{said}\n{}",
                    step["figures"]
                );
            }
        }
    }

    #[test]
    fn nothing_is_said_before_any_run() {
        let mut figures = Figures::new(None);
        figures.follows(&json!({"type": "run", "state": "idle", "run": 0}), 1.0);
        assert_eq!(figures.said(1.0), None);
        let run = json!({"type": "run", "state": "running", "run": 2, "began": 1.0});
        figures.follows(&run, 1.0);
        let said = figures.said(3.0).unwrap();
        assert_eq!((&said["run"], &said["elapsed"]), (&json!(2), &json!(2.0)));
    }
}

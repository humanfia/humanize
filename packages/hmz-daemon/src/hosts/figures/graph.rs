//! Who has worked in a run, who is working, and who handed on to whom.

use std::collections::HashMap;

use serde_json::{Value, json};

use super::listed::Listed;
use super::words::{lasting, tenths, thousands};

/// An agent one of the run's own started, as its harness said it.
#[derive(Debug, Clone, Default)]
struct Under {
    about: String,
    working: bool,
}

/// What one agent, or one session of one, has done.
#[derive(Debug, Clone, Default)]
struct Node {
    turns: u64,
    /// How many turns it has open: one agent may hold two sessions.
    working: u64,
    /// When the first of the turns it has open began.
    opened: Option<f64>,
    /// When its last turn ended, from when a stopped one's clock counts.
    rested: Option<f64>,
    used: u64,
    under: Listed<String, Under>,
}

/// A run as a graph, a node to an agent or to a session of one.
#[derive(Debug, Clone, Default)]
pub struct Graph {
    nodes: HashMap<String, Node>,
    /// Every node that has taken a turn, in the order of their first.
    turned: Vec<String>,
    handovers: Listed<(String, String), u64>,
    latest: Option<(String, String)>,
    /// Whose turn ended last, which is who the next is handed on from.
    last: Option<String>,
}

impl Graph {
    fn node(&mut self, name: &str) -> &mut Node {
        self.nodes.entry(name.to_owned()).or_default()
    }

    pub fn begins(&mut self, name: &str, now: f64) {
        let node = self.node(name);
        if node.working == 0 {
            node.opened = Some(now);
        }
        node.working += 1;
        node.turns += 1;
        if node.turns == 1 {
            self.turned.push(name.to_owned());
        }
        if let Some(last) = self.last.as_ref().filter(|last| *last != name) {
            let handed = (last.clone(), name.to_owned());
            *self.handovers.or_default(&handed) += 1;
            self.latest = Some(handed);
        }
    }

    pub fn ends(&mut self, name: &str, now: f64) {
        let node = self.node(name);
        node.working = node.working.saturating_sub(1);
        if node.working == 0 {
            node.opened = None;
            node.rested = Some(now);
        }
        self.last = Some(name.to_owned());
    }

    /// Notes that one of its own that `name` started has started, or has come back: kept then
    /// too, and as it was described when it started.
    pub fn fleet(&mut self, name: &str, whose: &str, about: &str, working: bool) {
        let under = self.node(name).under.or_default(&whose.to_owned());
        if working || under.about.is_empty() {
            about.clone_into(&mut under.about);
        }
        under.working = working;
    }

    pub fn spend(&mut self, name: &str, tokens: u64) {
        self.node(name).used += tokens;
    }

    /// Each node that has taken a turn, its clock read at a moment of a run that began at one.
    pub fn nodes(&self, began: f64, now: f64) -> Vec<Value> {
        let said = |name: &String| {
            let node = &self.nodes[name];
            let since = node.opened.or(node.rested).unwrap_or(began);
            let since = (now - since).max(0.0);
            let under = node.under.iter().map(
                |(whose, one)| json!({"whose": whose, "about": one.about, "working": one.working}),
            );
            json!({
                "name": name,
                "turns": node.turns,
                "working": node.working > 0,
                "since": tenths(since),
                "lasting": lasting(since),
                "used": node.used,
                "tokens": thousands(node.used as f64),
                "under": under.collect::<Vec<_>>(),
            })
        };
        self.turned.iter().map(said).collect()
    }

    pub fn handovers(&self) -> Vec<Value> {
        let said = |((from, to), count): (&(String, String), &u64)| json!({"from": from, "to": to, "count": count});
        self.handovers.iter().map(said).collect()
    }

    pub fn latest(&self) -> Value {
        json!(self.latest)
    }
}

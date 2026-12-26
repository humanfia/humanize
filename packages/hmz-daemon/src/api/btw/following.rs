//! The run in front of one host, worked out from what the host tells a frontend of it, as far
//! as a side question is told of it.

use std::collections::{BTreeMap, BTreeSet, HashMap, VecDeque};

use serde_json::{Map, Value};

use super::prompts::{Counted, Observation, Progress, Snapshot, Spent, observed};

/// How much of what a run did is kept, the newest.
const OBSERVED: usize = 80;
/// How far back a rate is measured, in seconds.
const WINDOW: f64 = 300.0;
/// The kinds of token, in the order they are said; any other goes after them.
const KINDS: [&str; 5] = ["input", "output", "cache_read", "cache_write", "reasoning"];
/// What a turn says that shows the run getting somewhere, and not what an agent thinks.
const SHOWN: [&str; 8] = [
    "begins", "ends", "failed", "asks", "notice", "tool", "text", "result",
];

/// What one model spent on this run.
#[derive(Default)]
struct Bill {
    model: String,
    tokens: f64,
    /// By kind, "" for tokens nothing said the kind of.
    kinds: BTreeMap<String, f64>,
    /// None once a turn on it said no price of its own.
    dollars: Option<f64>,
    /// Its output tokens, by when they were said.
    lately: VecDeque<(f64, f64)>,
}

/// One session the run opened.
struct Seen {
    key: String,
    agent: String,
    model: String,
    role: String,
}

/// The run in front.
#[derive(Default)]
pub struct Following {
    run: u64,
    /// When it began and ended, by the machine's monotonic clock.
    began: f64,
    until: Option<f64>,
    seen: Vec<Seen>,
    /// The kinds of token each agent's harness counts, of those that say.
    counts: HashMap<String, BTreeSet<String>>,
    turns: HashMap<String, u64>,
    working: HashMap<String, u64>,
    /// Whose turn ended last, and who has handed on to whom.
    last: Option<String>,
    handovers: BTreeMap<(String, String), u64>,
    observed: VecDeque<Observation>,
    bills: Vec<Bill>,
    /// How everything stands, by the kind of message that says so.
    standing: HashMap<String, Value>,
}

fn text(said: &Value, name: &str) -> String {
    said[name].as_str().unwrap_or("").to_owned()
}

fn counted(said: &Value) -> impl Iterator<Item = (&String, f64)> {
    let said: Option<&Map<String, Value>> = said.as_object();
    said.into_iter()
        .flatten()
        .map(|(name, count)| (name, count.as_f64().unwrap_or(0.0)))
}

impl Following {
    /// Takes one message of the host.
    pub fn told(&mut self, message: &Value) {
        match message["type"].as_str().unwrap_or("") {
            "started" => self.starts(message, message["began"].as_f64()),
            "opened" if self.is_ours(message) => self.opened(message),
            "event" if self.is_ours(message) => self.heard(message),
            "ended" if self.is_ours(message) => self.until = message["mono"].as_f64(),
            "printed" => {
                let said = text(message, "text");
                if !said.trim().is_empty() {
                    self.observes("", "flow", &said);
                }
            }
            "welcome" | "live" | "gone" | "" => {}
            kind if message.get("seq").is_none() => {
                self.standing.insert(kind.to_owned(), message.clone());
            }
            _ => {}
        }
    }

    fn starts(&mut self, message: &Value, began: Option<f64>) {
        *self = Self {
            run: message["run"].as_u64().unwrap_or(0),
            began: began.unwrap_or_else(crate::seam::run::mono),
            standing: std::mem::take(&mut self.standing),
            ..Self::default()
        };
    }

    /// Whether a record is of the run in front, which one whose start was not kept long enough
    /// to be told becomes by it.
    fn is_ours(&mut self, message: &Value) -> bool {
        let run = message["run"].as_u64().unwrap_or(0);
        if run > self.run {
            self.starts(message, message["mono"].as_f64());
        }
        run == self.run
    }

    fn opened(&mut self, message: &Value) {
        if message["person"] == true {
            return;
        }
        let agent = text(message, "agent");
        let counts = message["counts"].as_array().into_iter().flatten();
        let counts: BTreeSet<_> = counts
            .filter_map(|one| Some(one.as_str()?.to_owned()))
            .collect();
        if !counts.is_empty() {
            self.counts.insert(agent.clone(), counts);
        }
        self.seen.push(Seen {
            key: text(message, "key"),
            agent,
            model: text(message, "model"),
            role: text(message, "role"),
        });
    }

    fn heard(&mut self, message: &Value) {
        let (agent, kind) = (text(message, "agent"), text(message, "kind"));
        self.spends(message);
        match kind.as_str() {
            "begins" => {
                *self.working.entry(agent.clone()).or_default() += 1;
                *self.turns.entry(agent.clone()).or_default() += 1;
                if let Some(last) = self.last.clone().filter(|last| *last != agent) {
                    *self.handovers.entry((last, agent.clone())).or_default() += 1;
                }
            }
            "ends" => {
                match self.working.get_mut(&agent) {
                    Some(open) if *open > 1 => *open -= 1,
                    _ => drop(self.working.remove(&agent)),
                }
                self.last = Some(agent.clone());
            }
            _ => {}
        }
        if SHOWN.contains(&kind.as_str()) {
            let said = text(message, "text");
            let said = match kind.as_str() {
                // What the prompt asks, without the lines said meanwhile that go after it.
                "begins" => said.split("\n\n").next().unwrap_or(""),
                "ends" => "turn ended",
                _ => &said,
            };
            self.observes(&agent, &kind, said);
        }
    }

    fn observes(&mut self, agent: &str, kind: &str, said: &str) {
        self.observed.push_back(Observation {
            agent: agent.to_owned(),
            kind: kind.to_owned(),
            text: observed(said),
        });
        if self.observed.len() > OBSERVED {
            self.observed.pop_front();
        }
    }

    /// Adds up what a turn says it spent. The kinds of a turn on several models are those of
    /// all of them together, and are taken to go as their tokens do; its price is nobody's.
    fn spends(&mut self, message: &Value) {
        let models: Vec<_> = counted(&message["tokens"]).collect();
        let whole: f64 = models.iter().map(|one| one.1).sum();
        let at = message["mono"].as_f64().unwrap_or(0.0);
        let cost = message["cost"].as_f64().filter(|_| models.len() == 1);
        for (model, tokens) in &models {
            if *tokens <= 0.0 {
                continue;
            }
            let found = self.bills.iter().position(|one| one.model == **model);
            let bill = found.unwrap_or_else(|| {
                self.bills.push(Bill {
                    model: (*model).clone(),
                    dollars: Some(0.0),
                    ..Bill::default()
                });
                self.bills.len() - 1
            });
            let bill = &mut self.bills[bill];
            bill.tokens += tokens;
            bill.dollars = bill.dollars.zip(cost).map(|(had, more)| had + more);
            let mut unsaid = *tokens;
            for (kind, count) in counted(&message["spent"]) {
                let share = count * tokens / whole;
                *bill.kinds.entry(kind.clone()).or_default() += share;
                unsaid -= share;
                if kind == "output" {
                    bill.lately.push_back((at, share));
                }
            }
            // Under a whole token is what dividing leaves over.
            if unsaid >= 1.0 {
                *bill.kinds.entry(String::new()).or_default() += unsaid;
            }
            while bill.lately.front().is_some_and(|one| one.0 < at - WINDOW) {
                bill.lately.pop_front();
            }
        }
    }

    /// Whether the run has opened a session, as `<agent>/<n>`.
    pub fn knows(&self, key: &str) -> bool {
        let open = self.standing.get("sessions");
        let open = open.and_then(|one| one["open"].as_array());
        self.seen.iter().any(|one| one.key == key)
            || open.is_some_and(|open| open.iter().any(|one| one == key))
    }

    /// How the run stands at a moment of the monotonic clock.
    pub fn snapshot(&self, workspace: &str, now: f64) -> Snapshot {
        let none = Value::Null;
        let stands = |kind: &str| self.standing.get(kind).unwrap_or(&none);
        let many = |said: &Value| said.as_array().map_or(0, Vec::len) as u64;
        let (run, waiting) = (stands("run"), stands("waiting"));
        let calls = stands("calls")["calls"].as_array().into_iter().flatten();
        let calls: Vec<_> = calls.map(|one| text(one, "name")).collect();
        let listens = |one: &Value| one["mode"] == "listen";
        let pending = stands("pending")["pending"].as_array();
        let now = self.until.map_or(now, |until| until.min(now));
        // One of each agent, however many sessions it opened, as the last of them says it.
        let mut agents: Vec<Progress> = Vec::new();
        for one in self.seen.iter().filter(|one| !one.agent.is_empty()) {
            let said = Progress {
                agent: one.agent.clone(),
                model: one.model.clone(),
                turns: self.turns.get(&one.agent).copied().unwrap_or(0),
                working: self.working.contains_key(&one.agent),
                role: one.role.clone(),
            };
            match agents.iter_mut().find(|had| had.agent == one.agent) {
                Some(had) => *had = said,
                None => agents.push(said),
            }
        }
        let handovers = self.handovers.iter();
        Snapshot {
            flow: if calls.is_empty() {
                text(run, "flow")
            } else {
                calls.join(" ▸ ")
            },
            task: text(run, "task"),
            workspace: workspace.to_owned(),
            elapsed: now - self.began,
            finished: matches!(run["state"].as_str(), None | Some("idle")),
            agents,
            handovers: handovers
                .map(|((from, to), count)| (from.clone(), to.clone(), *count))
                .collect(),
            observations: self.observed.iter().cloned().collect(),
            waiting: many(&waiting["queued"]) + many(&waiting["given"]),
            spent: self.bills.iter().map(|one| self.spent(one, now)).collect(),
            kinds: self.kinds(),
            waiting_for_input: pending.is_some_and(|one| one.iter().any(listens)),
        }
    }

    fn spent(&self, bill: &Bill, now: f64) -> Spent {
        let over = (now - self.began).min(WINDOW);
        let lately = bill.lately.iter().filter(|one| one.0 >= now - WINDOW);
        let lately: f64 = lately.map(|one| one.1).sum();
        Spent {
            model: bill.model.clone(),
            tokens: bill.tokens as u64,
            rate: if over > 0.0 { lately / over } else { 0.0 },
            dollars: bill.dollars,
        }
    }

    /// What went on each kind of token, over every model: short of all of it where a harness
    /// does not count the kind, or some tokens were said to be of none.
    fn kinds(&self) -> Vec<Counted> {
        let mut spent: BTreeMap<&str, f64> = BTreeMap::new();
        let mut unsaid = false;
        for (kind, tokens) in self.bills.iter().flat_map(|one| &one.kinds) {
            if kind.is_empty() {
                unsaid = true;
            } else {
                *spent.entry(kind).or_default() += tokens;
            }
        }
        let some = |kind: &str| self.counts.values().any(|one| one.contains(kind));
        let every = |kind: &str| self.counts.values().all(|one| one.contains(kind));
        let known = KINDS.into_iter().filter(|kind| {
            some(kind)
                || spent
                    .get(kind)
                    .is_some_and(|one| self.counts.is_empty() || *one > 0.0)
        });
        let others = spent.keys().copied().filter(|one| !KINDS.contains(one));
        let said = |kind: &str| Counted {
            kind: kind.to_owned(),
            tokens: spent.get(kind).copied().unwrap_or(0.0),
            whole: every(kind) && !unsaid,
        };
        known.chain(others).map(said).collect()
    }
}

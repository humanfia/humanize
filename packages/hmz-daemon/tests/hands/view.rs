//! What one subscription was told, held to the order and the counting the contract states.

use std::collections::{BTreeMap, HashSet};

use serde_json::Value;

/// The snapshots every attach is told, each once.
const SNAPSHOTS: [&str; 11] = [
    "clients", "claims", "away", "run", "sessions", "calls", "waiting", "pending", "usage",
    "board", "envs",
];
/// The records that say what became of a line, and the member that says which.
const SETTLED: [(&str, &str); 3] = [("said", "text"), ("unsaid", "text"), ("answered", "text")];

#[derive(Clone, Copy, PartialEq, Debug)]
enum Stage {
    Greeting,
    Before,
    Snapshots,
    Live,
    Gone,
}

pub struct View {
    stage: Stage,
    /// The epoch and seq it was attached with, where it was with any.
    since: Option<(String, u64)>,
    pub epoch: String,
    /// The last record told.
    pub seq: Option<u64>,
    pub records: Vec<Value>,
    pub snapshots: BTreeMap<String, Value>,
    pub gone: Option<String>,
    /// The texts something has become of, and the questions no longer open.
    settled: HashSet<String>,
}

impl View {
    pub fn new(since: Option<(String, u64)>) -> Self {
        Self {
            stage: Stage::Greeting,
            since,
            epoch: String::new(),
            seq: None,
            records: Vec::new(),
            snapshots: BTreeMap::new(),
            gone: None,
            settled: HashSet::new(),
        }
    }

    pub fn is_live(&self) -> bool {
        self.stage == Stage::Live
    }

    /// From where another attach may go on.
    pub fn last(&self) -> Option<(String, u64)> {
        let seq = self.seq.or(self.goes_on());
        Some((self.epoch.clone(), seq?))
    }

    /// Takes one message in, which the contract has to allow here.
    pub fn told(&mut self, message: Value) {
        let kind = message["type"].as_str().unwrap().to_owned();
        let at = self.stage;
        assert_ne!(at, Stage::Gone, "told after it was gone: {message}");
        if kind == "gone" {
            self.stage = Stage::Gone;
            self.gone = Some(message["why"].as_str().unwrap().to_owned());
            return;
        }
        if at == Stage::Greeting {
            assert_eq!(kind, "welcome", "{message}");
            message["epoch"]
                .as_str()
                .unwrap()
                .clone_into(&mut self.epoch);
            self.stage = Stage::Before;
            return;
        }
        if kind == "live" {
            self.goes_live(&message);
        } else if let Some(seq) = message["seq"].as_u64() {
            assert_ne!(
                at,
                Stage::Snapshots,
                "a record among the snapshots: {message}"
            );
            self.counts(seq, &message);
            self.settles(&kind, &message);
            self.records.push(message);
        } else {
            if at == Stage::Before {
                self.stage = Stage::Snapshots;
            }
            let was = self.snapshots.insert(kind.clone(), message);
            if at != Stage::Live {
                assert!(was.is_none(), "{kind} was told twice before `live`");
            }
            self.is_open(&kind);
        }
    }

    /// Whether it goes on from the epoch it was attached with.
    fn goes_on(&self) -> Option<u64> {
        let since = self.since.as_ref().filter(|one| one.0 == self.epoch);
        since.map(|one| one.1)
    }

    fn counts(&mut self, seq: u64, message: &Value) {
        if let Some(last) = self.seq {
            assert_eq!(seq, last + 1, "one was missed or told again: {message}");
        } else if let Some(since) = self.goes_on() {
            assert!(seq > since, "told again after {since}: {message}");
        }
        self.seq = Some(seq);
    }

    fn goes_live(&mut self, message: &Value) {
        let told: Vec<&str> = self.snapshots.keys().map(String::as_str).collect();
        let mut all = SNAPSHOTS;
        all.sort_unstable();
        assert_eq!(told, all, "the snapshots before `live`");
        let seq = message["seq"].as_u64().unwrap();
        let first = self.records.first();
        if let Some(since) = self.goes_on() {
            // Where any after it are kept no more, it is told the whole of what is.
            let from = first.map_or(seq + 1, |one| one["seq"].as_u64().unwrap());
            let is_whole = from == since + 1
                || message["elided"] != 0
                || first.is_some_and(|one| one["type"] == "started");
            assert!(
                is_whole,
                "of what came after {since}, it was told from {from}"
            );
        }
        let last = self.seq.or(self.goes_on());
        assert!(
            last.is_none_or(|last| last == seq),
            "live at {seq} after {last:?}"
        );
        self.seq = Some(seq);
        self.stage = Stage::Live;
    }

    fn settles(&mut self, kind: &str, message: &Value) {
        let texts = |one: &Value| one.as_str().map(ToOwned::to_owned);
        for (settled, member) in SETTLED {
            if settled == kind {
                self.settled.extend(texts(&message[member]));
            }
        }
        match kind {
            "unheld" => {
                let all = message["texts"].as_array().unwrap();
                self.settled.extend(all.iter().filter_map(texts));
            }
            "answered" | "withdrawn" => {
                self.settled.extend(texts(&message["question"]));
            }
            "dropped" => {
                let all = ["given", "queued"].map(|one| message[one].as_array().unwrap());
                let all = all.into_iter().flatten();
                self.settled
                    .extend(all.filter_map(|one| texts(&one["text"])));
            }
            _ => {}
        }
    }

    /// Nothing that is over is said to wait still.
    fn is_open(&self, kind: &str) {
        let open = |of: &str, member: &str| {
            for one in self.snapshots[kind][of].as_array().unwrap() {
                let is_over = self.settled.contains(one[member].as_str().unwrap());
                assert!(!is_over, "it is over, and waits still in {of}: {one}");
            }
        };
        match kind {
            "waiting" => {
                open("queued", "text");
                open("given", "text");
            }
            "pending" => open("pending", "question"),
            _ => {}
        }
    }
}

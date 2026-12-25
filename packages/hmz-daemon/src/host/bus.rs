//! What every frontend is told: the records of what happened, and the snapshots of how it stands.

use std::sync::Arc;

use serde_json::{Map, Value, json};

use super::{Host, State, members};
use crate::rpc::PROTOCOL_VERSION;
use crate::seam::money::Usage;
use crate::session::lock;

/// How long one text in a message may be, in characters, before the rest is counted instead.
const LONGEST: usize = 256 * 1024;
/// How much of a run is kept for a frontend that arrives late, in bytes as it is written.
const KEPT: usize = 32 << 20;

/// What each message for one frontend is handed to, which never waits.
pub type Heard = Arc<dyn Fn(Value) + Send + Sync>;

/// The `epoch` and `seq` of the last record a frontend attaching again was told.
pub type Since = (String, u64);

pub(super) struct Frontend {
    pub client: String,
    pub name: String,
    pub kind: String,
    heard: Heard,
}

/// A value with any text too long to carry cut, and the rest of it counted. In a message that
/// `shows` something, the `schema` and `context` it shows are carried whole.
fn clipped(said: Value, shows: bool) -> Value {
    match said {
        Value::String(text) if text.len() > LONGEST => {
            let Some((at, _)) = text.char_indices().nth(LONGEST) else {
                return Value::String(text);
            };
            let more = text[at..].chars().count();
            Value::String(format!("{}… ({more} more characters)", &text[..at]))
        }
        Value::Array(some) => some.into_iter().map(|one| clipped(one, shows)).collect(),
        Value::Object(said) => said
            .into_iter()
            .map(|(key, value)| {
                let whole = shows && matches!(key.as_str(), "schema" | "context");
                let value = if whole { value } else { clipped(value, shows) };
                (key, value)
            })
            .collect(),
        said => said,
    }
}

fn shows(kind: &str) -> bool {
    matches!(kind, "asked" | "shown" | "pending")
}

/// What was spent as a message says it: `usage`, and what is said of it beside.
pub(super) fn spending(usage: Option<Usage>) -> Map<String, Value> {
    let dollars = |said: f64| {
        if said.is_finite() {
            json!(said)
        } else {
            json!("Infinity")
        }
    };
    members(match usage {
        None => json!({
            "usage": null, "cost_complete": null, "cost_accounted": null,
            "api_equivalent": null,
        }),
        Some(usage) => {
            use crate::seam::money::{Counting, lasting};
            let known = |least| usage.counting >= least && usage.cost.is_finite();
            json!({
                "usage": {
                    "cost": dollars(usage.cost),
                    "output_tokens": usage.output_tokens,
                    "duration": lasting(usage.duration),
                },
                "cost_complete": known(Counting::Exact),
                "cost_accounted": known(Counting::Accounted),
                "api_equivalent": dollars(usage.api_equivalent),
            })
        }
    })
}

impl State {
    /// Says something to one frontend alone, and keeps none of it.
    pub fn tells(&self, client: &str, message: Value) {
        if let Some(one) = self.frontends.values().find(|one| one.client == client) {
            (one.heard)(message);
        }
    }

    fn tells_all(&self, message: &Value, but: Option<u64>) {
        for (id, one) in &self.frontends {
            if Some(*id) != but {
                (one.heard)(message.clone());
            }
        }
    }

    /// Says one thing that happened, and keeps it for whoever arrives later.
    pub fn records(&mut self, kind: &str, said: Value) {
        self.seq += 1;
        let mut message = members(json!({"type": kind, "seq": self.seq}));
        message.extend(members(said));
        let message = clipped(Value::Object(message), shows(kind));
        let size = message.to_string().len();
        self.tells_all(&message, None);
        self.history.push_back((message, size));
        self.kept += size;
        while self.kept > KEPT && self.history.len() > 1 {
            let (_, size) = self.history.pop_front().expect("more than one");
            self.kept -= size;
            self.elided += 1;
        }
    }

    /// Lets go of the records of the run before: a frontend arriving now reads this one.
    pub fn forgets(&mut self) {
        self.history.clear();
        self.kept = 0;
        self.elided = 0;
    }

    /// Says how one thing stands now, where that has changed since it was last said.
    pub fn snap(&mut self, kind: &'static str, said: Value) {
        self.snap_but(kind, said, None);
    }

    fn snap_but(&mut self, kind: &'static str, said: Value, but: Option<u64>) {
        let mut message = members(json!({"type": kind}));
        message.extend(members(said));
        let message = clipped(Value::Object(message), shows(kind));
        match self.snapshots.iter_mut().find(|one| one.0 == kind) {
            Some((_, last)) if *last == message => return,
            Some((_, last)) => last.clone_from(&message),
            None => self.snapshots.push((kind, message.clone())),
        }
        self.tells_all(&message, but);
    }

    pub fn clients_of(&self) -> Vec<Value> {
        let said =
            |one: &Frontend| json!({"client": one.client, "name": one.name, "kind": one.kind});
        self.frontends.values().map(said).collect()
    }

    pub fn snap_clients(&mut self, but: Option<u64>) {
        self.snap_but("clients", json!({"clients": self.clients_of()}), but);
    }

    pub fn snap_usage(&mut self, run: u64, usage: Option<Usage>, budget: Value) {
        let mut said = members(json!({"run": run}));
        said.extend(spending(usage));
        said.insert("budget".into(), budget);
        self.snap("usage", Value::Object(said));
    }

    /// Takes a frontend off, with its claims, and tells it why last.
    pub fn lets_go(&mut self, id: u64, why: &str) {
        let Some(gone) = self.frontends.remove(&id) else {
            return;
        };
        (gone.heard)(json!({"type": "gone", "why": why}));
        self.claims.retain(|_, owner| *owner != *gone.client);
        self.snap_clients(None);
        self.snap_claims();
        self.listened();
    }
}

impl Host {
    /// Takes a frontend on, and tells it everything it needs to read the runs from here: who it
    /// is, the run so far, how everything stands, and `live`. None where this has closed.
    pub fn attach(
        &self,
        name: &str,
        kind: &str,
        heard: Heard,
        replay: bool,
        since: Option<Since>,
    ) -> Option<String> {
        let mut state = lock(&self.state);
        if state.closed {
            return None;
        }
        state.clients += 1;
        let id = state.clients;
        let client = format!("c{id}");
        let wanted = match name {
            "" => format!("{}@{kind}", self.places.user()),
            name => name.to_owned(),
        };
        let taken = |name: &str| state.frontends.values().any(|one| one.name == name);
        let named = (1..)
            .map(|count| match count {
                1 => wanted.clone(),
                count => format!("{wanted}#{count}"),
            })
            .find(|name| !taken(name))
            .expect("one is free");
        // A finished run kept for one frontend to come and read: this is that one.
        state.keeps = false;
        heard(json!({
            "type": "welcome", "client": client, "name": named, "kind": kind,
            "workspace": state.workspace, "slot": state.slot, "pid": std::process::id(),
            "protocol": PROTOCOL_VERSION, "epoch": state.epoch,
        }));
        let after = since.as_ref().and_then(|(epoch, seq)| {
            let first = state.history.front();
            let first = first.map_or(state.seq + 1, |one| one.0["seq"].as_u64().unwrap_or(0));
            let known = *epoch == state.epoch && first <= seq + 1 && *seq <= state.seq;
            known.then_some(*seq)
        });
        if replay || since.is_some() {
            for (message, _) in &state.history {
                if message["seq"].as_u64() > after {
                    heard(message.clone());
                }
            }
        }
        let frontend = Frontend {
            client: client.clone(),
            name: named,
            kind: kind.to_owned(),
            heard: heard.clone(),
        };
        // Everybody else hears of it now, and this one with the rest of the state.
        state.frontends.insert(id, frontend);
        state.snap_clients(Some(id));
        for (_, message) in &state.snapshots {
            heard(message.clone());
        }
        heard(json!({"type": "live", "seq": state.seq, "elided": state.elided}));
        Some(client)
    }

    /// Lets one frontend go.
    pub fn detach(&self, client: &str) {
        let mut state = lock(&self.state);
        let found = state.frontends.iter().find(|one| one.1.client == client);
        if let Some(id) = found.map(|one| *one.0) {
            state.lets_go(id, "let go");
        }
        drop(state);
        self.desk.lets_go(client);
    }

    /// Lets every frontend go, and answers how many there were.
    pub fn detach_all(&self) -> usize {
        let mut state = lock(&self.state);
        let every: Vec<_> = state
            .frontends
            .iter()
            .map(|(id, one)| (*id, one.client.clone()))
            .collect();
        for (id, _) in &every {
            state.lets_go(*id, "let go");
        }
        drop(state);
        for (_, client) in &every {
            self.desk.lets_go(client);
        }
        every.len()
    }

    /// Says something printed where the runs are, to every frontend.
    pub fn printed(&self, text: &str) {
        let mut state = lock(&self.state);
        if !state.closed {
            state.records("printed", json!({ "text": text }));
        }
    }
}

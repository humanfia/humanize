//! What every frontend is told: the records of what happened, and the snapshots of how it stands.

use std::sync::Arc;

use hmz_wire::flow::Num;
use serde_json::{Map, Value, json};
use tokio_util::sync::CancellationToken;

use super::{Host, State, members};
use crate::seam::money::Usage;
use crate::session::lock;

/// How long one text in a message may be, in characters, before the rest is counted instead.
pub(super) const LONGEST: usize = 256 * 1024;
/// How much of a run is kept for a frontend that arrives late, in bytes as it is written.
const KEPT: usize = 32 << 20;

/// What each message for one frontend is handed to, which never waits: it is called under the
/// host's lock.
pub type Heard = Arc<dyn Fn(Value) + Send + Sync>;

/// The `epoch` and `seq` of the last record a frontend attaching again was told.
pub type Since = (String, u64);

pub(super) struct Frontend {
    pub client: String,
    pub name: String,
    pub kind: String,
    pub heard: Heard,
    pub left: Left,
}

/// Says that a frontend has gone, however it is let go of.
#[derive(Default)]
pub(super) struct Left(pub CancellationToken);

impl Drop for Left {
    fn drop(&mut self) {
        self.0.cancel();
    }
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
                    "cost": Num(usage.cost),
                    "output_tokens": usage.output_tokens,
                    "duration": lasting(usage.duration),
                },
                "cost_complete": known(Counting::Exact),
                "cost_accounted": known(Counting::Accounted),
                "api_equivalent": Num(usage.api_equivalent),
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
        self.asides.lets_go(Some(&gone.client));
        self.claims.retain(|_, owner| *owner != *gone.client);
        self.snap_clients(None);
        self.snap_claims();
        self.listened();
    }
}

impl Host {
    /// Says something printed where the runs are, to every frontend.
    pub fn printed(&self, text: &str) {
        let mut state = lock(&self.state);
        if !state.closed {
            state.records("printed", json!({ "text": text }));
        }
    }
}

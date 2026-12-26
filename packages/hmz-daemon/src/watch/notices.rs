//! What happened to the runs of this machine worth telling somebody about, as notices.
//!
//! Every host is asked how it stands every couple of seconds, by nothing that would keep one
//! that would otherwise go, and what is new since the last look is a notice. What stood at the
//! first look is where it starts from.

use std::collections::{HashMap, VecDeque};
use std::sync::{Arc, Mutex};
use std::time::{Duration, SystemTime};

use serde_json::{Value, json};
use tokio::sync::watch;

use crate::api::{DaemonApp, Part};
use crate::hosts::Key;
use crate::seam::reach::{Clock, SystemClock};
use crate::session::lock;
use crate::trace::when::moment;

/// How often how the runs stand is asked.
const EVERY: Duration = Duration::from_secs(2);
/// How many notices are kept.
const KEPT: usize = 200;

/// The notices of this machine's runs.
pub struct Notices {
    clock: Arc<dyn Clock>,
    /// When the watching began, in epoch seconds, before any host was asked: what stood then is
    /// no news.
    began: f64,
    state: Mutex<State>,
    /// `last` of the state, told once that notice is kept.
    last: watch::Sender<i64>,
}

#[derive(Default)]
struct State {
    kept: VecDeque<Value>,
    /// The id of the newest ever kept, or 0 for none.
    last: i64,
    /// How each host last stood, where it said. None before the first look.
    stood: Option<HashMap<Key, Value>>,
}

impl Part for Notices {
    fn new(_app: &DaemonApp) -> Self {
        Self::by(Arc::new(SystemClock))
    }
}

impl Notices {
    pub fn by(clock: Arc<dyn Clock>) -> Self {
        let began = clock.wall().duration_since(SystemTime::UNIX_EPOCH);
        Self {
            clock,
            began: began.unwrap_or_default().as_secs_f64(),
            state: Mutex::default(),
            last: watch::Sender::new(0),
        }
    }

    /// Looks for as long as the daemon runs.
    pub fn begins(app: &Arc<DaemonApp>) {
        let app = app.clone();
        tokio::spawn(async move {
            let notices = app.part::<Self>();
            loop {
                let statuses = stands(&app).await;
                notices.look(statuses);
                notices.clock.sleep(EVERY).await;
            }
        });
    }

    /// Takes how each host stands now, and answers the notices that made, oldest first.
    pub fn look(&self, statuses: Vec<(Key, Value)>) -> Vec<Value> {
        let now = self.clock.wall().duration_since(SystemTime::UNIX_EPOCH);
        let now = now.unwrap_or_default();
        let mut state = lock(&self.state);
        let first = state.stood.is_none();
        let began = self.began;
        let mut stood = state.stood.take().unwrap_or_default();
        let mut made = Vec::new();
        for (key, status) in statuses {
            // One that would not answer has no state: it is unknown, rather than idle.
            let said = ["pending", "ended"]
                .iter()
                .all(|one| status.get(one).is_some());
            if !said || status.get("state") == Some(&Value::Null) {
                continue;
            }
            // A host left running by the daemon before this one may come back, or answer, only
            // after the first look, and what it stood at is no news then either.
            // When it started is said in whole seconds.
            let started = status["started"].as_str().and_then(moment);
            let old = started.is_some_and(|one| one < began.floor());
            let left;
            let was = match stood.get(&key) {
                Some(was) => was,
                None if first || old => {
                    left = before(&status, began);
                    &left
                }
                None => &Value::Null,
            };
            noticed(&key, was, &status, (began, now.as_secs_f64()), &mut made);
            stood.insert(key, status);
        }
        state.stood = Some(stood);
        for one in &mut made {
            state.last = (state.last + 1).max(now.as_millis() as i64);
            one["id"] = json!(state.last);
            state.kept.push_back(one.clone());
        }
        let over = state.kept.len().saturating_sub(KEPT);
        state.kept.drain(..over);
        let last = state.last;
        drop(state);
        if !made.is_empty() {
            self.last.send_replace(last);
        }
        made
    }

    /// Changes once there are notices not told of before.
    pub fn told(&self) -> watch::Receiver<i64> {
        self.last.subscribe()
    }

    /// The id of the newest, or 0 for none.
    pub fn last(&self) -> i64 {
        lock(&self.state).last
    }

    /// Those kept after an id, oldest first, and the id of the newest there is as they are read.
    pub fn since(&self, after: i64) -> (Vec<Value>, i64) {
        let state = lock(&self.state);
        let kept = state.kept.iter();
        let kept = kept.filter(|one| one["id"].as_i64() > Some(after));
        (kept.cloned().collect(), state.last)
    }
}

/// How a host left running stood before the watching began, by how it stands: its
/// questions waited already, and its epic had ended, but where it says it was since.
fn before(status: &Value, began: f64) -> Value {
    let mut stood = status.clone();
    let mut turned = false;
    if let Some(pending) = stood["pending"].as_array_mut() {
        pending.retain(|one| {
            // A runner of an earlier release does not say when.
            let since = one["at"].as_f64().is_some_and(|at| at >= began);
            turned |= since && one["mode"] == "listen";
            !since
        });
    }
    // One that has taken no turn waits for its first line, which ends none.
    if turned && !unspent(&status["usage"]) {
        stood["turn"] = json!("running");
    }
    if status["ended"]["at"].as_f64().is_some_and(|at| at >= began) {
        stood["ended"] = Value::Null;
    }
    stood
}

/// How every host stands, and how each that went since this was last asked stood as it went.
async fn stands(app: &DaemonApp) -> Vec<(Key, Value)> {
    let held = app.hosts.listed().into_iter();
    let held = held.map(|one| async move { (one.key(), one.waits().await) });
    let held = futures_util::future::join_all(held).await;
    both(app.hosts.left(), held)
}

/// One that went is looked at before the one that took its place; where the two are one host,
/// what it said as it went is the later.
fn both(left: Vec<(Key, Value)>, mut held: Vec<(Key, Value)>) -> Vec<(Key, Value)> {
    let host = |of: &(Key, Value)| (of.0.clone(), of.1["pid"].clone(), of.1["started"].clone());
    let went: Vec<_> = left.iter().map(host).collect();
    held.retain(|one| !went.contains(&host(one)));
    left.into_iter().chain(held).collect()
}

fn text(of: &Value, name: &str) -> String {
    of[name].as_str().unwrap_or("").to_owned()
}

/// The kind of notice an epic that ended so is.
fn how(ended: &str) -> &'static str {
    match ended {
        "done" => "done",
        "stopped" => "stopped",
        _ => "failed",
    }
}

/// Whether what a host says it spent is nothing, as of one that has taken no turn.
fn unspent(usage: &Value) -> bool {
    let spent = usage.as_object().filter(|one| !one.is_empty());
    spent.is_some_and(|one| {
        let mut each = one.values();
        each.all(|one| one.as_f64() == Some(0.0) || one == "PT0S" || *one == false)
    })
}

/// What is news in how a host stands now against how it last did. `began` is when the watching
/// did, and `at` when this look is.
fn noticed(key: &Key, was: &Value, now: &Value, (began, at): (f64, f64), made: &mut Vec<Value>) {
    let chat = now["epic_kind"] == "chat";
    let or = |one: String, other: String| if one.is_empty() { other } else { one };
    let mut makes = |kind: &str, of: &Value, flow: String, task: String, role, text, at: f64| {
        made.push(json!({
            "id": 0, "kind": kind, "workspace": key.0, "slot": key.1,
            "epic": self::text(of, "epic"), "chat": self::text(of, "chat"),
            "flow": if chat { "chat".to_owned() } else { flow },
            "task": task, "role": role, "text": text, "at": at,
        }));
    };
    let ended = &now["ended"];
    let when = ended["at"].as_f64().filter(|one| *one != 0.0);
    if ended.is_object() && *ended != was["ended"] && when.unwrap_or(began) >= began {
        let mut kind = how(ended["how"].as_str().unwrap_or(""));
        if chat && now["run"] == ended["run"] && kind != "failed" {
            // A chat ending is no news but where it ended in a turn not told of yet.
            kind = if was["turn"] == "done" { "" } else { "done" };
        }
        if !kind.is_empty() {
            // Of a crash, the last line of its traceback.
            let why = text(ended, "why");
            let why = why.trim().lines().next_back().unwrap_or("").to_owned();
            let flow = or(text(ended, "flow"), text(now, "flow"));
            let task = or(text(ended, "task"), text(now, "task"));
            makes(
                kind,
                ended,
                flow,
                task,
                String::new(),
                why,
                when.unwrap_or(at),
            );
        }
    }
    // Another host of the same place numbers its questions afresh.
    let same = !was.is_null() && (&was["pid"], &was["started"]) == (&now["pid"], &now["started"]);
    let asked = was["pending"].as_array().filter(|_| same);
    let asked = |one: &Value| {
        let mut asked = asked.into_iter().flatten();
        asked.any(|was| was["question"] == one["question"])
    };
    for one in now["pending"].as_array().into_iter().flatten() {
        let mut kind = match one["mode"].as_str() {
            Some("ask") => "asked",
            Some("listen") => "listening",
            _ => continue,
        };
        if asked(one) {
            continue;
        }
        if chat && kind == "listening" {
            // Waiting for its next line is a chat's turn done, but where it has taken none since
            // it last was: after a `!` command, or on a host that came up carrying it on.
            let idle = if same {
                was["turn"] == "done" && now["usage"] == was["usage"]
            } else {
                unspent(&now["usage"])
            };
            if idle {
                continue;
            }
            kind = "done";
        }
        let (flow, task) = (text(now, "flow"), text(now, "task"));
        makes(
            kind,
            now,
            flow,
            task,
            text(one, "role"),
            text(one, "text"),
            at,
        );
    }
}

/// Every kind of notice there is.
pub const KINDS: [&str; 5] = ["done", "failed", "stopped", "asked", "listening"];

/// Which notices are wanted, by what `settings.toml` holds: every one, where it says nothing.
pub fn preferences(held: &Value) -> Value {
    let wanted = &held["notifications"];
    let kinds = KINDS.map(|kind| (kind.to_owned(), json!(wanted["kinds"][kind] != false)));
    json!({
        "kinds": Value::Object(kinds.into_iter().collect()),
        "system": wanted["system"] != false,
    })
}

#[cfg(test)]
mod tests;

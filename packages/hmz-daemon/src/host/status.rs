//! How a host stands, as `epic.status` and a list of hosts say it, and as its snapshots do.

use std::time::Duration;

use crate::wire::flow::Num;
use serde_json::{Map, Value, json};
use tokio::time::Instant;

use super::bus::spending;
use super::runs::Run;
use super::{Host, State, members};
use crate::seam::run::{LiveCall, mono};
use crate::session::lock;

/// How often what a run has spent is said, at most.
const SPENDING: Duration = Duration::from_secs(1);

/// One flow call as it is said, `parent` being where the call it is of is in the same list.
fn call(one: &LiveCall, parent: Option<usize>, now: Option<f64>) -> Value {
    let mut said = members(json!({
        "ref": one.canonical, "name": one.name, "depth": one.depth, "id": one.id,
        "resumable": one.resumable,
        "parent": parent, "done": one.done.map(Num), "total": one.total.map(Num),
    }));
    match now {
        None => said.insert("since".into(), json!(one.since)),
        Some(now) => {
            let lasted = ((now - one.since) * 1e3).round() / 1e3;
            said.insert("seconds".into(), json!(lasted))
        }
    };
    Value::Object(said)
}

impl State {
    pub fn shown(&self) -> Option<&Run> {
        self.held
            .get(&self.current.or(self.stopping).or(self.last)?)
    }

    pub fn going(&self) -> Option<&Run> {
        self.held.get(&self.current?)
    }

    pub fn going_mut(&mut self) -> Option<&mut Run> {
        self.held.get_mut(&self.current?)
    }

    fn stands(&self) -> &'static str {
        match (self.current, self.stopping) {
            (Some(_), _) => "running",
            (None, Some(_)) => "stopping",
            _ => "idle",
        }
    }

    /// Where a chat is in its turn, and where it works: nothing for a flow.
    pub fn turn(&self, shown: Option<&Run>) -> Map<String, Value> {
        let Some((run, chat)) = shown.and_then(|run| Some((run, run.driven.chat()?))) else {
            return Map::new();
        };
        let listening = |one: &super::Question| one.run == run.number && one.listens;
        let done = self.current != Some(run.number)
            || chat.between()
            || self.questions.iter().any(listening);
        members(json!({"turn": if done { "done" } else { "running" }, "env": chat.env()}))
    }

    pub fn snap_run(&mut self) {
        let shown = self
            .current
            .or(self.last)
            .and_then(|one| self.held.get(&one));
        let mut said = members(json!({"state": self.stands()}));
        match shown {
            Some(run) => said.extend(run.started.clone()),
            None => {
                said.insert("run".into(), json!(0));
            }
        }
        let named = |kind| shown.map_or(String::new(), |run| run.driven.named(kind));
        said.extend(members(json!({
            "stopping": self.stopping, "epic": named("flow"), "chat": named("chat"),
            "slot": self.slot,
        })));
        said.extend(self.turn(shown));
        self.snap("run", Value::Object(said));
    }

    pub fn snap_sessions(&mut self, shown: Option<u64>) {
        let seats = shown.and_then(|one| self.held.get(&one));
        let seats = seats.map_or(&[][..], |run| &run.seats);
        let open: Vec<&str> = seats.iter().map(|one| one.key.as_str()).collect();
        let working = seats.iter().filter(|one| one.working);
        let working: Vec<&str> = working.map(|one| one.key.as_str()).collect();
        let said = json!({"run": shown.unwrap_or(0), "open": open, "working": working});
        self.snap("sessions", said);
    }

    /// Every flow call going, the oldest run's first: since when, or, asked at a moment, for how
    /// long.
    fn calls(&self, now: Option<f64>) -> Vec<Value> {
        let mut said = Vec::new();
        for run in self.held.values().filter(|run| run.going) {
            let calls = run.driven.running().calls();
            let before = said.len();
            let at = |number: u64| calls.iter().position(|one| one.number == number);
            said.extend(calls.iter().map(|one| {
                let parent = one.parent.and_then(at);
                call(one, parent.map(|at| before + at), now)
            }));
        }
        said
    }

    pub fn snap_calls(&mut self) {
        let calls = self.calls(None);
        self.snap("calls", json!({ "calls": calls }));
    }

    /// Says what the run going has spent, once a second at most, and at once where what it is
    /// held to changed.
    pub fn snap_spending(&mut self) {
        let Some(run) = self.going().map(|run| (run.number, run.driven.running())) else {
            return;
        };
        let budget = run.1.budget().unwrap_or(Value::Null);
        let lately = self.spent_at.is_some_and(|at| at.elapsed() < SPENDING);
        if !lately || budget != self.budgeted {
            self.spent_at = Some(Instant::now());
            self.budgeted.clone_from(&budget);
            self.snap_usage(run.0, Some(run.1.usage()), budget);
        }
    }
}

impl Host {
    /// Says of each question that waits when it was asked, in epoch seconds, as `at`.
    pub fn when_asked(&self, pending: &mut Value) {
        let state = lock(&self.state);
        for said in pending.as_array_mut().into_iter().flatten() {
            let one = state
                .questions
                .iter()
                .find(|one| said["question"] == one.id);
            if let Some(one) = one {
                said["at"] = json!(one.at);
            }
        }
    }

    /// What there is to say about the runs here, for somebody asking from outside them.
    pub fn status(&self) -> Map<String, Value> {
        self.stood().0
    }

    /// How it stands, as [`Host::status`], and how many turns the chat it shows had ended then.
    pub fn stood(&self) -> (Map<String, Value>, Option<u64>) {
        let state = lock(&self.state);
        let shown = state.shown();
        let clients = state.clients_of();
        let pending = |one: &super::Question| {
            json!({
                "question": one.id, "role": one.role, "text": one.text, "mode": one.mode(),
            })
        };
        let unnamed = |run: &Option<u64>| {
            let run = run.and_then(|one| state.held.get(&one));
            run.is_none_or(|run| run.driven.running().at().is_none())
        };
        let starting = state.unsettled.iter().filter(|one| unnamed(&one.1));
        let calls = state.calls(Some(mono()));
        let running = shown.map(|run| run.driven.running());
        let named = |kind| shown.map_or(String::new(), |run| run.driven.named(kind));
        let mut said = members(json!({
            "attached": clients.len(),
            "clients": clients,
            "slot": state.slot,
            "state": state.stands(),
            "run": shown.map_or(0, |run| run.number),
            "epic_kind": running.as_ref().map_or("", |run| run.kind()),
            "flow": running.as_ref().map_or("", |run| run.flow()),
            "epic": named("flow"),
            "chat": named("chat"),
            "starting": starting.map(|one| &one.0).collect::<Vec<_>>(),
            "task": shown.and_then(|run| run.started.get("task")).unwrap_or(&json!("")),
            "pending": state.questions.iter().map(pending).collect::<Vec<_>>(),
            "ended": state.ended,
        }));
        said.extend(state.turn(shown));
        let going = state.going().map(|run| run.driven.running());
        said.insert(
            "budget".into(),
            json!(going.as_ref().and_then(|run| run.budget())),
        );
        said.extend(spending(going.map(|run| run.usage())));
        let refs: Vec<&Value> = calls.iter().map(|one| &one["ref"]).collect();
        said.insert("flows".into(), json!(refs));
        said.insert("calls".into(), json!(calls));
        let chat = shown.and_then(|run| run.driven.chat());
        (said, chat.map(|one| one.turns()))
    }
}

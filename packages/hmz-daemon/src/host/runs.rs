//! The runs a host drives: started, followed as they go, stopped, and said to have ended.

use std::collections::HashMap;
use std::path::Path;
use std::sync::Arc;
use std::time::{Duration, Instant, SystemTime};

use async_trait::async_trait;
use serde_json::{Map, Value, json};

use super::bus::spending;
use super::questions::Outside;
use super::{By, Done, FOLD, Host, No, State, members};
use crate::run::ending::{End, ending};
use crate::seam::Failure;
use crate::seam::agent::{AgentSession, Opened, Said, Watch};
use crate::seam::env::Placement;
use crate::seam::run::{Chatting, EpicSpec, LiveCall, Running, Told, mono};
use crate::session::lock;

/// How often what a run has spent is said, at most.
const SPENDING: Duration = Duration::from_secs(1);

#[derive(Clone)]
pub(super) enum Driven {
    Flow(Arc<dyn Running>),
    Chat(Arc<dyn Chatting>),
}

impl Driven {
    pub fn running(&self) -> Arc<dyn Running> {
        match self {
            Self::Flow(run) => run.clone(),
            Self::Chat(run) => run.clone(),
        }
    }

    pub fn chat(&self) -> Option<&Arc<dyn Chatting>> {
        match self {
            Self::Flow(_) => None,
            Self::Chat(run) => Some(run),
        }
    }

    /// The name of its record, where it has one and is of a kind.
    fn named(&self, kind: &str) -> String {
        let run = self.running();
        let at = run.at().filter(|_| run.kind() == kind);
        let name = at.as_deref().and_then(Path::file_name);
        name.map_or(String::new(), |one| one.to_string_lossy().into_owned())
    }
}

/// One session of a run still open.
pub(super) struct Seat {
    pub key: String,
    pub session: Arc<dyn AgentSession>,
    pub about: Opened,
    pub working: bool,
}

/// One run this host started, and what it keeps about it.
pub(super) struct Run {
    pub number: u64,
    pub driven: Driven,
    pub started: Map<String, Value>,
    /// Its open sessions, in the order they were opened.
    pub seats: Vec<Seat>,
    /// How many sessions each agent opened, which numbers them.
    counted: HashMap<String, u32>,
    stopped: bool,
    /// Whether what drives it has yet to return.
    pub going: bool,
    /// Of a chat, whether an empty next message was said, which its next wait answers.
    pub ending: bool,
    /// Of a chat, whether anything has been said to it since it started.
    pub spoken: bool,
    /// What it ended with, where it failed: for whoever waits for the start it ended before.
    pub failed: Option<Failure>,
}

impl Run {
    fn seat(&mut self, session: &Arc<dyn AgentSession>) -> Option<&mut Seat> {
        let mut seats = self.seats.iter_mut();
        seats.find(|one| Arc::ptr_eq(&one.session, session))
    }

    pub fn is_chat(&self) -> bool {
        self.driven.chat().is_some()
    }
}

pub(super) fn wall() -> f64 {
    let since = SystemTime::now().duration_since(SystemTime::UNIX_EPOCH);
    since.map_or(0.0, |one| one.as_secs_f64())
}

/// Where a session works, as a frontend is told it.
fn placed(at: Option<&Placement>) -> Value {
    at.map_or(Value::Null, |at| {
        json!({
            "role": at.wire.env.as_deref().unwrap_or(""), "kind": at.wire.driver,
            "target": at.wire.provider, "workdir": at.wire.workdir,
            "anchored": at.wire.anchor.is_some(),
        })
    })
}

/// What `started` says of a run, in the order it says it.
const STARTED: [&str; 21] = [
    "run",
    "kind",
    "flow",
    "ref",
    "attempt",
    "task",
    "by",
    "client",
    "roles",
    "names",
    "outworlders",
    "agents",
    "envs",
    "params",
    "budget",
    "profile_flow",
    "profile_environment",
    "backup",
    "resume",
    "began",
    "at",
];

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

    /// Every flow call going: since when, or, asked at a moment, for how long.
    fn calls(&self, now: Option<f64>) -> Vec<Value> {
        let going = self.current.or(self.stopping);
        let run = going.and_then(|one| self.held.get(&one));
        let calls = run.map_or(Vec::new(), |run| run.driven.running().calls());
        let at = |id: &String| calls.iter().position(|one| one.id == *id);
        let said = |one: &LiveCall| {
            let mut said = members(json!({
                "ref": one.canonical, "name": one.name, "depth": one.depth, "id": one.id,
                "parent": one.parent.as_ref().and_then(at),
                "done": one.done, "total": one.total,
            }));
            match now {
                None => said.insert("since".into(), json!(one.since)),
                Some(now) => {
                    let lasted = ((now - one.since) * 1e3).round() / 1e3;
                    said.insert("seconds".into(), json!(lasted))
                }
            };
            Value::Object(said)
        };
        calls.iter().map(said).collect()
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

    /// Folds a chat away that has been between turns with nobody attached for long enough, as
    /// an empty next message ends it.
    pub fn folds(&mut self) {
        let waits = !self.slot.is_empty()
            && !self.folded
            && self.frontends.is_empty()
            && self.going().is_some_and(Run::is_chat)
            && self.turn(self.going()).get("turn") == Some(&json!("done"));
        if !waits {
            self.alone = None;
            return;
        }
        if self.alone.get_or_insert_with(Instant::now).elapsed() < FOLD {
            return;
        }
        self.folded = true;
        self.away_all = true;
        self.away_of.clear();
        self.goes_away();
    }

    /// Takes a run off as the one going, as stopping it does.
    fn stops(&mut self, number: u64, by: &By) {
        self.current = None;
        self.stopping = Some(number);
        if let Some(run) = self.held.get_mut(&number) {
            run.stopped = true;
        }
        let said = json!({"run": number, "by": by.name, "client": by.client});
        self.records("stopping", said);
        self.releases(number);
        self.drops(number, "stopped");
        self.snap_run();
        self.wakes();
    }

    /// Lets go of every run nothing shows and nothing drives.
    fn sweeps(&mut self) {
        let kept = [self.current, self.stopping, self.last];
        self.held
            .retain(|number, run| run.going || kept.contains(&Some(*number)));
    }
}

impl Host {
    /// Loads a flow and starts it.
    pub(super) async fn start(self: &Arc<Self>, by: &By, mut said: Map<String, Value>) -> Done {
        said.shift_remove("do");
        let text = |name: &str| {
            said.get(name)
                .and_then(Value::as_str)
                .unwrap_or("")
                .to_owned()
        };
        let (flow, task, attempt) = (text("flow"), text("task"), text("attempt"));
        if flow.is_empty() {
            return Err(No::new("a flow to start is named"));
        }
        let named = |all: &Vec<Value>| all.iter().all(Value::is_string);
        let backup = said.get("backup").filter(|one| !one.is_null());
        if backup.is_some_and(|one| !one.as_array().is_some_and(named)) {
            return Err(No::new("backup is a list of backup target names"));
        }
        let (number, workspace, ai) = {
            let mut state = lock(&self.state);
            let why = if state.closed {
                "this host has closed"
            } else if state.slot.starts_with("chat:") {
                "a chat is started with chat.start"
            } else if state.current.is_some() {
                "a flow is already running"
            } else if state.starting {
                "a flow is already starting"
            } else if state.slot.starts_with("exec:") && state.numbered > 0 {
                "an exec host runs one epic"
            } else if !state.frontends.contains_key(&by.id) {
                "this frontend is not attached"
            } else {
                ""
            };
            if !why.is_empty() {
                return Err(No::new(why));
            }
            state.starting = true;
            if !attempt.is_empty() {
                state.unsettled.insert(attempt.clone(), None);
            }
            let ai = state.slot.starts_with("ai:");
            (state.numbered + 1, state.workspace.clone(), ai)
        };
        let starting = Starting::of(self, &attempt);
        let spec = EpicSpec {
            workspace: workspace.into(),
            said,
            ai,
        };
        let outside = Arc::new(Outside {
            host: Arc::downgrade(self),
            run: number,
        });
        let run = self.runs.epic(spec, outside).await?;
        let mut all = run.about();
        all.extend(members(json!({
            "run": number, "kind": run.kind(), "flow": flow, "task": task, "by": by.name,
            "client": by.client, "budget": run.budget(), "began": mono(), "at": wall(),
        })));
        let told = STARTED
            .iter()
            .filter_map(|name| all.shift_remove_entry(*name));
        let mut started: Map<String, Value> = told.collect();
        started.extend(all);
        let attempt = started.get("attempt").cloned().unwrap_or(Value::Null);
        self.begins(starting, number, Driven::Flow(run), started)?;
        Ok(members(json!({"run": number, "attempt": attempt})))
    }

    /// Takes on a run made to start, and drives it; 409 where this has closed meanwhile.
    pub(super) fn begins(
        self: &Arc<Self>,
        mut starting: Starting<'_>,
        number: u64,
        driven: Driven,
        started: Map<String, Value>,
    ) -> Result<(), No> {
        let mut state = lock(&self.state);
        // Under the lock its run is taken on under: no other start comes between the two.
        starting.ends(&mut state);
        if state.closed {
            return Err(No::with(409, "this host has closed"));
        }
        let attempt = started.get("attempt").and_then(Value::as_str).unwrap_or("");
        if !attempt.is_empty() {
            state.unsettled.insert(attempt.to_owned(), Some(number));
        }
        let budget = started.get("budget").cloned().unwrap_or(Value::Null);
        let run = Run {
            number,
            driven: driven.clone(),
            started: started.clone(),
            seats: Vec::new(),
            counted: HashMap::new(),
            stopped: false,
            going: true,
            ending: false,
            spoken: false,
            failed: None,
        };
        state.held.insert(number, run);
        state.numbered = number;
        state.current = Some(number);
        state.last = Some(number);
        state.keeps = false;
        state.sweeps();
        // One run's history: a frontend arriving now reads this run, not the last.
        state.forgets();
        state.queue.clear();
        state.given.clear();
        state.claimed_lines.clear();
        state.handed = false;
        state.records("started", Value::Object(started));
        state.snap_run();
        state.snap_sessions(Some(number));
        state.snap_waiting();
        state.snap("board", json!({"items": null}));
        state.budgeted.clone_from(&budget);
        state.snap_usage(number, None, budget);
        // Its first word waits for this lock, and so for its `started`.
        tokio::spawn(self.clone().drives(number, driven.running()));
        Ok(())
    }

    /// Drives one run to its end, and says how it ended.
    async fn drives(self: Arc<Self>, number: u64, run: Arc<dyn Running>) {
        let telling = Arc::new(Telling {
            host: self.clone(),
            run: number,
        });
        // On a task of its own, so that one that panics has ended too.
        let said = tokio::spawn(run.clone().run(telling)).await;
        let said = said.unwrap_or_else(|why| Err(Failure::new("InternalError", why.to_string())));
        let failed = said.as_ref().err().cloned();
        let End {
            how,
            why,
            error,
            fields,
            result,
        } = ending(said);
        let (usage, budget) = (run.usage(), run.budget().unwrap_or(Value::Null));
        let mut state = lock(&self.state);
        let is_exec = state.slot.starts_with("exec:");
        state.unsettled.retain(|_, one| *one != Some(number));
        if state.stopping == Some(number) {
            state.stopping = None;
        }
        let Some(ended) = state.held.get_mut(&number) else {
            return;
        };
        ended.going = false;
        ended.seats.clear();
        ended.failed = failed;
        let (stopped, chat) = (ended.stopped, ended.is_chat());
        let task = ended.started.get("task").cloned();
        let named = ["flow", "chat"].map(|kind| ended.driven.named(kind));
        if state.current == Some(number) {
            state.current = None;
            state.releases(number);
            state.drops(number, "ended");
            // Nobody was there to see it end, and nobody asked for it to: the next to arrive is
            // the one it ended for.
            if state.frontends.is_empty() && !stopped && !chat && !is_exec {
                state.keeps = true;
            }
        }
        let last = members(json!({
            "how": how, "why": why, "error": error, "fields": fields, "epic": named[0],
            "chat": named[1], "at": wall(), "run": number, "kind": run.kind(),
            "flow": run.flow(), "task": task,
        }));
        state.ended = Some(Value::Object(last));
        // Said before it is said to have ended, which whoever waits for its end reads it by.
        if state.last == Some(number) && !state.closed {
            state.snap_usage(number, Some(usage), budget);
        }
        state.records(
            "ended",
            json!({
                "run": number, "how": how, "why": why, "error": error, "fields": fields,
                "mono": mono(), "result": result,
            }),
        );
        state.snap_run();
        let shown = state.current.or(state.stopping).unwrap_or(number);
        state.snap_sessions(Some(shown));
        state.sweeps();
        state.wakes();
        drop(state);
        self.lists_envs();
    }

    pub(super) fn stop(&self, by: &By) -> Done {
        let mut state = lock(&self.state);
        let Some(run) = state.going() else {
            return Err(No::new(if state.stopping.is_some() {
                "the flow is already stopping: it is closing out the turn it was in"
            } else {
                "no flow is running, so there is nothing to stop"
            }));
        };
        if run.is_chat() {
            // A chat's open turn alone, the chat going on.
            drop(state);
            return self.chat_stop();
        }
        let (number, running) = (run.number, run.driven.running());
        state.stops(number, by);
        drop(state);
        running.stop();
        Ok(Map::new())
    }

    pub(super) fn force(&self, by: &By) -> Done {
        let mut state = lock(&self.state);
        let going = state.current;
        if let Some(number) = going {
            state.stops(number, by);
        }
        let Some(number) = state.stopping.take() else {
            return Err(No::new("no flow is running, so there is nothing to stop"));
        };
        // It reads as over from here, whatever is still unwinding behind it.
        let (mut closed, mut running) = (0, None);
        if let Some(run) = state.held.get_mut(&number) {
            running = Some(run.driven.running());
            for seat in run.seats.iter_mut().filter(|one| one.working) {
                seat.working = false;
                closed += 1;
            }
        }
        state.snap_run();
        let shown = state.current.unwrap_or(number);
        state.snap_sessions(Some(shown));
        drop(state);
        if let Some(running) = running {
            if going.is_some() {
                running.stop();
            }
            running.force();
        }
        self.lists_envs();
        Ok(members(json!({ "closed": closed })))
    }

    /// What there is to say about the runs here, for somebody asking from outside them.
    pub fn status(&self) -> Map<String, Value> {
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
        let starting = state.unsettled.iter().filter(|one| unnamed(one.1));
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
            "starting": starting.map(|one| one.0).collect::<Vec<_>>(),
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
        said
    }
}

/// A start under way, over once this is dropped, however it went.
pub(super) struct Starting<'a> {
    host: &'a Host,
    attempt: String,
    over: bool,
}

impl<'a> Starting<'a> {
    pub fn of(host: &'a Host, attempt: &str) -> Self {
        Self {
            host,
            attempt: attempt.to_owned(),
            over: false,
        }
    }

    fn ends(&mut self, state: &mut State) {
        self.over = true;
        state.starting = false;
        state.unsettled.remove(&self.attempt);
    }
}

impl Drop for Starting<'_> {
    fn drop(&mut self) {
        if !self.over {
            let host = self.host;
            self.ends(&mut lock(&host.state));
        }
    }
}

/// What a run tells of itself, said to every frontend.
struct Telling {
    host: Arc<Host>,
    run: u64,
}

#[async_trait]
impl Watch for Telling {
    fn opened(&self, session: &Arc<dyn AgentSession>, about: &Opened) {
        let mut state = lock(&self.host.state);
        let Some(run) = state.held.get_mut(&self.run) else {
            return;
        };
        // Numbered in the order the run opens them, whichever role each fills.
        let counted = run.counted.entry(about.agent.clone()).or_default();
        *counted += 1;
        let key = format!("{}/{counted}", about.agent);
        run.seats.push(Seat {
            key: key.clone(),
            session: session.clone(),
            about: about.clone(),
            working: false,
        });
        state.records(
            "opened",
            json!({
                "run": self.run, "role": about.role, "key": key, "agent": about.agent,
                "cli": about.cli, "model": about.model, "counts": about.counts,
                "forks": about.forks, "person": false, "kept": about.kept,
                "env": placed(about.placement.as_ref()), "harness": about.harness,
                "mono": mono(), "wall": wall(),
            }),
        );
        state.snap_sessions(Some(self.run));
    }

    fn said(&self, session: &Arc<dyn AgentSession>, said: &Said) {
        let (ident, (model, _)) = (session.id().unwrap_or_default(), session.runs_at());
        let mut state = lock(&self.host.state);
        let ours = state.current == Some(self.run);
        let run = state.held.get_mut(&self.run);
        let Some(seat) = run.and_then(|run| run.seat(session)) else {
            return;
        };
        match said.kind.as_str() {
            "begins" => seat.working = true,
            "ends" => seat.working = false,
            _ => {}
        }
        let (key, agent) = (seat.key.clone(), seat.about.agent.clone());
        let said_so = json!({
            "run": self.run, "key": key, "session": key, "agent": agent,
            "cli": seat.about.cli,
            "model": if model.is_empty() { &seat.about.model } else { &model },
            "ident": ident, "kind": said.kind, "text": said.text, "whose": said.whose,
            "tokens": said.tokens, "spent": said.spent, "cost": said.cost,
            "money": said.money, "at": wall(), "mono": mono(),
        });
        state.records("event", said_so);
        let handing = match said.kind.as_str() {
            "begins" => {
                state.snap_sessions(Some(self.run));
                ours
            }
            "ends" => {
                state.snap_sessions(Some(self.run));
                if ours {
                    state.unholds(self.run, &agent, &key);
                }
                false
            }
            "took" => ours && state.took(self.run, &agent, &key, &said.text),
            _ => false,
        };
        drop(state);
        if handing {
            self.host.hands_over();
        }
    }

    fn closed(&self, session: &Arc<dyn AgentSession>) {
        let mut state = lock(&self.host.state);
        if let Some(run) = state.held.get_mut(&self.run) {
            run.seats.retain(|one| !Arc::ptr_eq(&one.session, session));
        }
    }

    async fn waiting(&self, session: &Arc<dyn AgentSession>) -> Vec<String> {
        self.host.folds_in(self.run, session).await
    }
}

impl Told for Telling {
    fn began(&self, _at: &Path) {
        let mut state = lock(&self.host.state);
        state.snap_run();
        state.wakes();
    }

    fn noticed(&self, text: &str) {
        let mut state = lock(&self.host.state);
        if !state.closed {
            state.records("notice", json!({"run": self.run, "text": text}));
        }
    }

    fn printed(&self, text: &str) {
        self.host.printed(text);
    }

    fn changed(&self) {
        lock(&self.host.state).snap_calls();
        self.host.lists_envs();
    }
}

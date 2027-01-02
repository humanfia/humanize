//! The runs a host drives: started, followed as they go, stopped, and said to have ended.

use std::collections::HashMap;
use std::path::Path;
use std::sync::Arc;
use std::time::SystemTime;

use crate::wire::flow::Num;
use async_trait::async_trait;
use serde_json::{Map, Value, json};
use tokio::time::Instant;
use tokio_util::sync::CancellationToken;

use super::questions::Outside;
use super::{By, Done, FOLD, Host, No, State, UNATTACHED, members};
use crate::epic::HOST_LOG;
use crate::hosts::CLOSED;
use crate::lifecycle::telemetry::{self, Crash};
use crate::lifecycle::{adds, logs};
use crate::run::ending::{End, ending};
use crate::seam::Failure;
use crate::seam::agent::{AgentSession, Opened, Said, Watch};
use crate::seam::env::Placement;
use crate::seam::run::{Chatting, EpicSpec, Others, Running, Told, mono};
use crate::session::lock;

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
    pub fn named(&self, kind: &str) -> String {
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
    pub fn seat(&mut self, session: &Arc<dyn AgentSession>) -> Option<&mut Seat> {
        let mut seats = self.seats.iter_mut();
        seats.find(|one| Arc::ptr_eq(&one.session, session))
    }

    /// The epic or chat it is, as a person reads it: by its record, where that is in place.
    pub fn of(&self) -> String {
        let run = self.driven.running();
        let kind = if self.is_chat() { "chat" } else { "epic" };
        let named = self.driven.named(run.kind());
        match (named.as_str(), run.flow()) {
            ("", "") => format!("another {kind}"),
            ("", flow) => format!("an epic of {flow}"),
            (name, _) => format!("the {kind} {name}"),
        }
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
            "role": at.spot.env.as_deref().unwrap_or(""), "kind": at.spot.driver,
            "target": at.spot.provider, "workdir": at.spot.workdir,
            "anchored": at.spot.anchor.is_some(),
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
    /// Why this takes no start of an epic now, or "" where it does.
    fn takes_a_start(&self) -> &'static str {
        if self.closed {
            "this host has closed"
        } else if self.slot.starts_with("chat:") {
            "a chat is started with chat.start"
        } else if self.current.is_some() {
            "a flow is already running"
        } else if self.starting {
            "a flow is already starting"
        } else if self.slot.starts_with("exec:") && self.numbered > 0 {
            "an exec host runs one epic"
        } else {
            ""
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

    /// Gives up an epic that is not admitted yet, asked for by `client` or by anybody.
    pub fn gives_up(&self, client: Option<&str>) {
        let asked = self.admitting.as_ref();
        if let Some((_, left)) = asked.filter(|one| client.is_none_or(|client| one.0 == client)) {
            left.cancel();
        }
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
        let (number, workspace, ai, left) = {
            let mut state = lock(&self.state);
            let why = state.takes_a_start();
            if !why.is_empty() {
                return Err(No::new(why));
            }
            if !state.frontends.contains_key(&by.id) {
                return Err(No::new(UNATTACHED));
            }
            let left = CancellationToken::new();
            state.admitting = Some((by.client.clone(), left.clone()));
            state.starting = true;
            if !attempt.is_empty() {
                state.unsettled.push((attempt.clone(), None));
            }
            let ai = state.slot.starts_with("ai:");
            (state.numbered + 1, state.workspace.clone(), ai, left)
        };
        let starting = Starting::new(self, attempt);
        let spec = EpicSpec {
            workspace: workspace.into(),
            said,
            ai,
            left,
        };
        let outside = Arc::new(Outside {
            host: Arc::downgrade(self),
            run: number,
        });
        let run = self.runs.epic(spec, outside).await.map_err(|why| {
            // Whoever a closing host let go of is told that it closed, as where it was too late.
            if why.message == UNATTACHED && lock(&self.state).closed {
                return No::with(409, CLOSED);
            }
            why.into()
        })?;
        let mut all = run.about();
        // What was fetched is the caller's to be told, not the started run's.
        let fetched = all.shift_remove("fetched").filter(|one| one != &json!([]));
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
        let mut answer = members(json!({"run": number, "attempt": attempt}));
        if let Some(fetched) = fetched {
            answer.insert("fetched".into(), fetched);
        }
        Ok(answer)
    }

    /// Takes on a run made to start, and drives it; 409 where this has closed meanwhile.
    pub(super) fn begins(
        self: &Arc<Self>,
        starting: Starting<'_>,
        number: u64,
        driven: Driven,
        started: Map<String, Value>,
    ) -> Result<(), No> {
        let mut state = lock(&self.state);
        if state.closed {
            return Err(No::with(409, CLOSED));
        }
        starting.settles(&mut state);
        let attempt = started.get("attempt").and_then(Value::as_str).unwrap_or("");
        if !attempt.is_empty() {
            state.unsettled.push((attempt.to_owned(), Some(number)));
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
        state.told_at = None;
        state.sweeps();
        // One run's history: a frontend arriving now reads this run, not the last.
        state.forgets();
        state.queue.clear();
        state.given.clear();
        state.claimed_lines.clear();
        state.asides.lets_go(None);
        state.handed = false;
        state.records("started", Value::Object(started));
        state.snap_run();
        state.snap_sessions(Some(number));
        state.snap_waiting();
        state.snap_board();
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
        let (runs, driven) = (self.runs.clone(), run.clone());
        let said = tokio::spawn(async move { runs.drives(driven, telling).await }).await;
        let said = said.unwrap_or_else(|why| {
            Err(Failure {
                told: why.is_panic(),
                ..Failure::new("InternalError", why.to_string())
            })
        });
        let failed = said.as_ref().err().cloned();
        let End {
            how,
            why,
            error,
            fields,
            result,
        } = ending(said);
        if let Some(why) = failed.as_ref().filter(|why| how == "crashed" && !why.told) {
            let doing = format!("a {}", run.kind());
            telemetry::crash(&Crash::from(why), &[("doing", &doing)]);
        }
        if !why.is_empty() {
            // Before anybody is told, and there though nobody is: its record has the class alone.
            let kind = if run.kind() == "flow" { "epic" } else { "chat" };
            let said = format!("the {kind} ended {how}: {why}");
            match run.at() {
                Some(at) => adds(
                    &at.join(HOST_LOG),
                    format!("hmz-daemon: {said}\n").as_bytes(),
                ),
                None => logs(said),
            }
        }
        let (usage, budget) = (run.usage(), run.budget().unwrap_or(Value::Null));
        let mut state = lock(&self.state);
        let is_exec = state.slot.starts_with("exec:");
        state.unsettled.retain(|one| one.1 != Some(number));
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
            if !stopped && !chat && !is_exec {
                state.keeps = state.frontends.is_empty();
                state.told_at = (!state.keeps).then(Instant::now);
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
        // Told before what it asks is let go of, which it would else take for nobody being there.
        running.stop();
        state.stops(number, by);
        Ok(Map::new())
    }

    pub(super) fn force(&self, by: &By) -> Done {
        let mut state = lock(&self.state);
        let going = state.current;
        if let Some(run) = state.going() {
            run.driven.running().stop();
        }
        if let Some(number) = going {
            state.stops(number, by);
        }
        // It is stopping until it has ended: its flow has a while to unwind.
        let Some(number) = state.stopping else {
            return Err(No::new("no flow is running, so there is nothing to stop"));
        };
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
            running.force();
        }
        self.lists_envs();
        Ok(members(json!({ "closed": closed })))
    }
}

/// A start under way, over once this is dropped, however it went.
pub(super) struct Starting<'a> {
    host: &'a Host,
    /// What it is called, or "".
    attempt: String,
    settled: bool,
}

impl<'a> Starting<'a> {
    pub fn new(host: &'a Host, attempt: String) -> Self {
        Self {
            host,
            attempt,
            settled: false,
        }
    }

    fn ends(&self, state: &mut State) {
        state.starting = false;
        state.admitting = None;
        state.unsettled.retain(|one| one.0 != self.attempt);
    }

    /// Ends it under the lock its run is taken on under, so that nobody sees neither.
    fn settles(mut self, state: &mut State) {
        self.settled = true;
        self.ends(state);
    }
}

impl Drop for Starting<'_> {
    fn drop(&mut self) {
        if !self.settled {
            self.ends(&mut lock(&self.host.state));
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
        if state.last == Some(self.run) {
            state.asides.knows(&key, session, about);
        }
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
        let (ident, model) = (session.id().unwrap_or_default(), session.set_to());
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
            "tokens": said.tokens, "spent": said.spent, "cost": said.cost.map(Num),
            "money": said.money, "at": wall(), "mono": mono(),
        });
        state.records("event", said_so);
        let mut holding = None;
        let handing = match said.kind.as_str() {
            "begins" => {
                state.snap_sessions(Some(self.run));
                ours
            }
            "ends" => {
                state.snap_sessions(Some(self.run));
                if ours {
                    holding = state.unholds(self.run, &agent, &key);
                }
                state.unfolds(self.run, &key)
            }
            "took" => ours && state.took(self.run, &agent, &key, &said.text),
            _ => false,
        };
        drop(state);
        if let Some(until) = holding {
            self.host.looks_again(until);
        }
        if handing {
            self.host.hands_over();
        }
    }

    fn wrote(&self, _session: &Arc<dyn AgentSession>, line: &str) {
        let mut state = lock(&self.host.state);
        // The line names no run. A CLI may outlive its epic, or be stopping still as the next starts,
        // and is not heard of in that one.
        if !state.closed && state.last == Some(self.run) {
            state.records("printed", json!({ "text": line }));
        }
    }

    fn closed(&self, session: &Arc<dyn AgentSession>) {
        let mut state = lock(&self.host.state);
        let Some((_, key)) = state.whose(self.run, session) else {
            return;
        };
        if let Some(run) = state.held.get_mut(&self.run) {
            run.seats.retain(|one| one.key != key);
        }
        // One closed before its turn could end.
        let unfolded = state.unfolds(self.run, &key);
        drop(state);
        if unfolded {
            self.host.hands_over();
        }
    }

    async fn may_begin(&self, session: &Arc<dyn AgentSession>, takes: bool) -> Vec<String> {
        self.host.may_begin(self.run, session, takes).await
    }

    fn given(&self, session: &Arc<dyn AgentSession>) {
        self.host.folded(self.run, session);
    }
}

#[async_trait]
impl Told for Telling {
    fn began(&self, _at: &Path) {
        let mut state = lock(&self.host.state);
        state.snap_run();
        state.wakes();
        drop(state);
        // From now on a chat has where it works, which a first turn may be over before a poll finds.
        self.host.lists_envs();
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
        let mut state = lock(&self.host.state);
        state.snap_calls();
        if state.last == Some(self.run) {
            state.snap_board();
        }
        drop(state);
        self.host.lists_envs();
    }

    async fn rewinds(&self, at: &Placement) -> Result<Others, Failure> {
        self.host.rewinds(self.run, at).await
    }
}

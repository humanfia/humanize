//! The chat itself, as the host that holds it runs it: its turns, from the first message to the
//! empty one.

use std::path::PathBuf;
use std::sync::{Arc, Mutex};

use async_trait::async_trait;
use hmz_wire::flow::{Hook as HookKind, Moment, Verdict};
use hmz_wire::harness::{NativeCommand, Permission};
use serde_json::{Map, Value, json};
use tokio_util::sync::CancellationToken;

use super::{ASSISTANT, Kind, PERMISSION, assistant, preferred, preset, resolve};
use crate::epic::{Agent, note};
use crate::lifecycle::logs;
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::agent::{AgentDriver, AgentSession, Hook, HookTable, Opening, TurnRequest};
use crate::seam::env::EnvDriver;
use crate::seam::money::{Counting, Usage, UsageSink};
use crate::seam::reach::{Driving, Parts};
use crate::seam::record::{ChatBegins, Ending, Record};
use crate::seam::run::{ChatChange, ChatSpec, Chatting, HeldEnv, Outcome, Person, Running, Told};
use crate::session::lock;

/// What a turn stopped by the person is answered with, the conversation going on.
const STOPPED: &str = "That turn was stopped.";

/// What a chat has spent, added up as its turns spend it.
#[derive(Default)]
struct Spending(Mutex<Usage>);

impl UsageSink for Spending {
    fn add(&self, more: Usage) {
        lock(&self.0).add(more);
    }
}

/// How a chat stands.
struct State {
    prefer: Option<String>,
    permission: String,
    /// The assistant, as the record says it now.
    agent: Agent,
    record: Option<Arc<dyn Record>>,
    ended: bool,
    local: Option<Arc<dyn EnvDriver>>,
    session: Option<Arc<dyn AgentSession>>,
    natives: Vec<NativeCommand>,
    /// Whether a turn has been taken, by when the harness has listed all it takes.
    taken: bool,
    turning: bool,
    between: bool,
    /// Whether the person stopped the turn going.
    interrupted: bool,
}

pub struct Chat {
    places: Places,
    parts: Parts,
    spec: ChatSpec,
    person: Arc<dyn Person>,
    spending: Arc<Spending>,
    ends: CancellationToken,
    state: Mutex<State>,
}

/// Puts what the assistant asks mid-turn to the person.
struct Asks(Arc<dyn Person>);

#[async_trait]
impl Hook for Asks {
    async fn fire(&self, _: Arc<dyn AgentSession>, moment: Moment) -> Result<Verdict, Failure> {
        let Moment::AskUser { question, options } = moment else {
            return Err(Failure::new("InternalError", "nothing hangs there"));
        };
        let answer = self.0.ask(&question, &options).await;
        let answer = answer.filter(|one| !one.is_empty());
        Ok(Verdict::AskUser { answer })
    }
}

fn unfinished(what: &str) -> Failure {
    Failure::refused(-32603, format!("{what} is not implemented yet."))
}

/// A failure before anything is written down, which the start is refused with. What went wrong
/// here turned nothing down, and is given no code: the chat crashed.
fn refused(mut why: Failure) -> Failure {
    if why.kind != "InternalError" {
        why.code.get_or_insert(400);
    }
    why
}

impl Chat {
    /// Sets a chat up; nothing is started until it is run.
    pub fn new(
        places: Places,
        parts: Parts,
        spec: ChatSpec,
        person: Arc<dyn Person>,
    ) -> Result<Arc<Self>, Failure> {
        let bad = |why: String| Failure::refused(400, why);
        for (asked, what) in [
            (spec.resume.is_some(), "Carrying a chat on"),
            (spec.worktree, "A chat in a new worktree"),
            (!spec.env.is_empty(), "A chat in an environment"),
            (spec.role.is_some(), "Ai-chan"),
        ] {
            if asked {
                return Err(unfinished(what));
            }
        }
        let agent = assistant(&places, &spec.agent).map_err(bad)?;
        let permission = spec.permission.as_deref().unwrap_or(PERMISSION);
        let state = State {
            prefer: spec.prefer.clone(),
            permission: permission.to_owned(),
            agent: agent.recorded(ASSISTANT, ""),
            record: None,
            ended: false,
            local: None,
            session: None,
            natives: Vec::new(),
            taken: false,
            turning: false,
            between: spec.task.is_empty(),
            interrupted: false,
        };
        Ok(Arc::new(Self {
            places,
            parts,
            spec,
            person,
            spending: Arc::default(),
            ends: CancellationToken::new(),
            state: Mutex::new(state),
        }))
    }

    /// Writes what the chat is set to now, where it goes on.
    fn sets(&self, state: &State, said: Map<String, Value>) -> std::io::Result<()> {
        // Not once it has ended, whose record says so last.
        if state.ended || said.is_empty() {
            return Ok(());
        }
        match (&state.record, &self.spec.resume) {
            (Some(record), _) => record.write("set", said),
            (None, Some(at)) => note(at, "set", said),
            (None, None) => Ok(()),
        }
    }

    fn granted(&self) -> Permission {
        let permission = lock(&self.state).permission.clone();
        Permission {
            preset: preset(&json!(permission)).expect("checked as it was set"),
            network: true,
            granular: None,
        }
    }

    async fn opens(
        &self,
        driver: &Arc<dyn AgentDriver>,
        local: &Arc<dyn EnvDriver>,
        record: &Arc<dyn Record>,
        told: &Arc<dyn Told>,
    ) -> Result<Arc<dyn AgentSession>, Failure> {
        let hooks = Arc::new(HookTable::default());
        if driver.capabilities().contains("ask-user-hook") {
            let asks = Arc::new(Asks(self.person.clone()));
            hooks.set(HookKind::AskUser, Some(asks));
        }
        let opening = Opening {
            role: ASSISTANT.to_owned(),
            placement: local.placement(),
            permission: self.granted(),
            skills: Vec::new(),
            hooks,
            tools: Vec::new(),
            fork_of: None,
            carry_on: None,
            sessions: record.path().join(crate::epic::SESSIONS),
            memory: None,
            watch: told.clone(),
            record: record.clone(),
        };
        let session = driver.open(opening).await?;
        let natives = session.natives().await;
        let mut state = lock(&self.state);
        state.session = Some(session.clone());
        state.natives = natives;
        Ok(session)
    }

    async fn turn(
        &self,
        session: &Arc<dyn AgentSession>,
        prompt: &str,
        native: bool,
    ) -> Result<String, Failure> {
        {
            let mut state = lock(&self.state);
            // One that landed as the last turn ended stopped nothing, and stops nothing now.
            state.interrupted = false;
            state.turning = true;
            state.between = false;
        }
        let request = TurnRequest {
            prompt: prompt.to_owned(),
            native,
            ..TurnRequest::default()
        };
        let answered = session.turn(request, self.spending.clone()).await;
        let mut state = lock(&self.state);
        state.turning = false;
        state.between = true;
        answered.map(|one| one.text())
    }

    /// Has every turn of the conversation, from the first message to the empty one.
    async fn had(
        &self,
        driver: &Arc<dyn AgentDriver>,
        local: &Arc<dyn EnvDriver>,
        record: &Arc<dyn Record>,
        told: &Arc<dyn Told>,
    ) -> Result<(), Failure> {
        let session = self.opens(driver, local, record, told).await?;
        let mut opening = true;
        let mut message = self.spec.task.clone();
        while !message.is_empty() {
            let line = message.trim().to_owned();
            let (natives, listed) = self.natives();
            let prefer = self.prefer().unwrap_or_else(|| preferred(&self.places));
            let read = resolve(&line, &natives, &[], &prefer, listed);
            let native = match read.kind {
                Kind::Refused(why) => {
                    message = self.person.next(&why).await;
                    continue;
                }
                Kind::Native(entry) if entry.how == hmz_wire::harness::How::Emulate => {
                    let why = format!("{line}: this is not implemented yet.");
                    message = self.person.next(&why).await;
                    continue;
                }
                Kind::Native(_) => true,
                Kind::Reserved | Kind::Flow | Kind::Prose => false,
            };
            let answered = match self.turn(&session, &line, native).await {
                Ok(answered) => {
                    lock(&self.state).taken = true;
                    let natives = session.natives().await;
                    lock(&self.state).natives = natives;
                    answered
                }
                Err(_) if std::mem::take(&mut lock(&self.state).interrupted) => STOPPED.to_owned(),
                Err(why) if opening => return Err(why),
                Err(why) => format!("That turn could not be taken: {why}"),
            };
            opening = false;
            message = self.person.next(&answered).await;
        }
        Ok(())
    }

    /// Writes what this opening of the chat spent, which lasts a crash of the machine.
    fn spent(&self, record: &Arc<dyn Record>) {
        let usage = self.usage();
        let mut said = Map::new();
        if usage.counting > Counting::Unknown && usage.cost.is_finite() && usage.cost >= 0.0 {
            let exact = usage.counting == Counting::Exact;
            let name = if exact { "cost" } else { "accounted_cost" };
            said.insert(name.into(), json!(usage.cost));
        }
        said.insert("output_tokens".into(), json!(usage.output_tokens));
        said.insert("seconds".into(), json!(usage.duration));
        if let Err(why) = record.keep("usage", said) {
            logs(format_args!("what a chat spent cannot be written: {why}"));
        }
    }
}

#[async_trait]
impl Running for Chat {
    fn kind(&self) -> &'static str {
        "chat"
    }

    fn about(&self) -> Map<String, Value> {
        Map::new()
    }

    fn usage(&self) -> Usage {
        *lock(&self.spending.0)
    }

    fn at(&self) -> Option<PathBuf> {
        let state = lock(&self.state);
        let record = state.record.as_ref().map(|one| one.path().to_owned());
        record.or_else(|| self.spec.resume.clone())
    }

    fn envs(&self) -> Vec<HeldEnv> {
        let state = lock(&self.state);
        let local = state.local.iter().filter(|_| !state.ended);
        let held = local.map(|driver| HeldEnv {
            id: "workspace".to_owned(),
            role: "workspace".to_owned(),
            driver: driver.clone(),
        });
        held.collect()
    }

    async fn run(self: Arc<Self>, told: Arc<dyn Told>) -> Result<Outcome, Failure> {
        let driver = self.parts.agents.open(&self.spec.agent, Driving::default());
        let driver = driver.await.map_err(refused)?;
        let local = match self.parts.envs.local(&self.spec.workspace).await {
            Ok(local) => local,
            Err(why) => {
                driver.close().await;
                return Err(refused(why));
            }
        };
        let made = {
            let mut state = lock(&self.state);
            state.agent.name = driver.name().to_owned();
            state.local = Some(local.clone());
            let begins = ChatBegins {
                task: self.spec.task.clone(),
                workspace: self.spec.workspace.clone(),
                agent: state.agent.to_json(),
                prefer: state.prefer.clone(),
                permission: Some(state.permission.clone()).filter(|one| one != PERMISSION),
                ..ChatBegins::default()
            };
            let made = self.parts.records.chat(begins);
            made.inspect(|one| state.record = Some(one.clone()))
        };
        let record = match made {
            Ok(record) => record,
            Err(why) => {
                local.close().await;
                driver.close().await;
                return Err(refused(why));
            }
        };
        told.began(record.path());
        let ended = tokio::select! {
            had = self.had(&driver, &local, &record, &told) => had,
            () = self.ends.cancelled() => Ok(()),
        };
        // What it runs is let go of before its record says it is over.
        let session = lock(&self.state).session.take();
        if let Some(session) = session {
            session.close().await;
        }
        driver.close().await;
        local.close().await;
        self.spent(&record);
        lock(&self.state).ended = true;
        let how = match &ended {
            Ok(()) => Ending::Stopped,
            Err(_) => Ending::Failed(String::new()),
        };
        if let Err(why) = record.end(how) {
            logs(format_args!("a chat's end cannot be written: {why}"));
        }
        ended.map(|()| Outcome::Stopped)
    }

    fn stop(&self) {
        self.ends.cancel();
    }
}

#[async_trait]
impl Chatting for Chat {
    fn agent(&self) -> String {
        lock(&self.state).agent.spec()
    }

    fn permission(&self) -> Option<String> {
        Some(lock(&self.state).permission.clone())
    }

    fn prefer(&self) -> Option<String> {
        lock(&self.state).prefer.clone()
    }

    fn between(&self) -> bool {
        lock(&self.state).between
    }

    fn env(&self) -> String {
        String::new()
    }

    fn natives(&self) -> (Vec<NativeCommand>, bool) {
        let state = lock(&self.state);
        (state.natives.clone(), state.taken)
    }

    async fn admits(&self, _: &str) -> Result<(), Failure> {
        Err(unfinished("Carrying a chat on"))
    }

    async fn change(&self, change: ChatChange) -> Result<(), Failure> {
        let mut state = lock(&self.state);
        if change.agent.is_some() {
            return Err(unfinished("Another model or effort for a chat"));
        }
        if change.permission.is_some_and(|one| one != state.permission) {
            return Err(unfinished("Another permission for a chat"));
        }
        let mut said = Map::new();
        if let Some(prefer) = change.prefer {
            said.insert("prefer".into(), json!(prefer));
            state.prefer = Some(prefer);
        }
        let written = self.sets(&state, said);
        // Before anything is logged: what reads this process's log asks for this chat's state.
        drop(state);
        if let Err(why) = written {
            logs(format_args!("a chat's record cannot be written: {why}"));
        }
        Ok(())
    }

    async fn relocate(&self, _: &str, _: Option<&str>) -> Result<String, Failure> {
        Err(unfinished("Moving a chat"))
    }

    fn interrupt(&self) -> bool {
        let session = {
            let mut state = lock(&self.state);
            let going = state.session.clone().filter(|_| state.turning);
            state.interrupted |= going.is_some();
            going
        };
        session.inspect(|one| one.interrupt()).is_some()
    }
}

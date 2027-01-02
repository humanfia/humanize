//! Doubles of the traits here, for a part's tests to run it against.
//!
//! Each does what its trait promises, kept in memory, and remembers what it was asked.

use std::collections::{BTreeSet, VecDeque};
use std::io;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex, Weak};
use std::time::{Duration, Instant, SystemTime};

use crate::wire::flow::{Hook, Moment};
use crate::wire::harness::{Kept, NativeCommand};
use async_trait::async_trait;
use serde_json::{Map, Value};
use tokio::sync::{Notify, watch};

use super::agent::{
    AgentDriver, AgentSession, Answer, Confined, Opened, Opening, Rung, Said, TurnRequest, Watch,
};
use super::env::Placement;
use super::failure::Failure;
use super::money::{Usage, UsageSink};
use super::reach::{Agents, Clock, Driving};
use super::record::{ChatBegins, Ending, EpicBegins, Record, Records, SessionLine};
use super::run::{Ask, Checks, Face, Others, Outworlder, Person, Running, Told};
use super::spot::Spot;
use crate::session::lock;

/// A directory of this machine, as an agent is placed in it.
pub fn placed(workdir: &str) -> Placement {
    Placement {
        spot: Spot {
            driver: "local".to_owned(),
            provider: String::new(),
            workdir: workdir.to_owned(),
            anchor: None,
            env: None,
            harness: None,
            unfenced: None,
            machine_id: None,
            uid: None,
        },
        env: String::new(),
        machine: None,
    }
}

/// What one turn of a [`FakeAgent`] comes to.
#[derive(Debug, Clone)]
pub enum Takes {
    /// Answers, having spent that much.
    Answers(String, Usage),
    /// Answers, having told each of these as it was spent: one may take some of another back.
    Spends(Vec<Usage>),
    /// Answers a value.
    Values(Value),
    Fails(Failure),
    /// Reaches a moment, and fails with what the hook hung there does.
    Fires(Moment),
    /// Works until it is steered, whose word it answers, or interrupted.
    Waits,
}

/// What every session of one [`FakeAgent`] shares.
#[derive(Default)]
struct Script {
    turns: Mutex<VecDeque<Takes>>,
    /// Every turn asked for, with the session it was asked of.
    asked: Mutex<Vec<(String, TurnRequest)>>,
    opened: Mutex<Vec<String>>,
    /// Where each later turn was to work.
    relocated: Mutex<Vec<Placement>>,
    closed: Mutex<Vec<String>>,
    /// Those whose harness was ended, to be kept or gone on with yet.
    rested: Mutex<Vec<String>>,
    /// Every turn at an effort of its own it was asked about.
    rungs: Mutex<Vec<Rung>>,
    /// Whether its sessions can be kept by nobody.
    unkept: AtomicBool,
    /// Whether its sessions fire their `session_end` as they close.
    tells: AtomicBool,
    over: AtomicBool,
    /// The commands of the harness's own that each session lists.
    natives: Mutex<Vec<NativeCommand>>,
    /// Whether its sessions say that nothing holds them, where else they cannot say what does.
    freed: AtomicBool,
    /// Whether no session of its opens yet.
    shut: watch::Sender<bool>,
    /// Whether no word put into a turn of its lands yet.
    held: watch::Sender<bool>,
}

/// An agent whose turns are written ahead: past the last, each answers its prompt.
///
/// It has no word for the effort `bogus`, and no route that takes a turn at `unmet`.
pub struct FakeAgent {
    name: String,
    harness: String,
    reflective: BTreeSet<String>,
    capabilities: BTreeSet<String>,
    script: Arc<Script>,
}

impl FakeAgent {
    pub fn new(name: &str, turns: impl IntoIterator<Item = Takes>) -> Arc<Self> {
        Self::serving(name, &[], turns)
    }

    /// One that serves these agent mixins.
    pub fn serving(
        name: &str,
        capabilities: &[&str],
        turns: impl IntoIterator<Item = Takes>,
    ) -> Arc<Self> {
        let script = Script {
            turns: Mutex::new(turns.into_iter().collect()),
            ..Script::default()
        };
        Arc::new(Self {
            name: name.to_owned(),
            harness: "fake".to_owned(),
            reflective: ["cli", "mcp"].map(str::to_owned).into(),
            capabilities: capabilities.iter().map(|one| (*one).to_owned()).collect(),
            script: Arc::new(script),
        })
    }

    /// One of a harness that takes these modes of reflective tool.
    pub fn of(harness: &str, reflective: &[&str]) -> Arc<Self> {
        Arc::new(Self {
            name: "Fake1".to_owned(),
            harness: harness.to_owned(),
            reflective: reflective.iter().map(|one| (*one).to_owned()).collect(),
            capabilities: BTreeSet::new(),
            script: Arc::default(),
        })
    }

    /// Has sessions wait to be open, or lets them be.
    pub fn shuts(&self, shut: bool) {
        self.script.shut.send_replace(shut);
    }

    /// Has words wait to land in its turns, whether or not those go on, or lets them.
    pub fn holds(&self, held: bool) {
        self.script.held.send_replace(held);
    }

    /// Has its sessions be held to nothing.
    pub fn frees(&self) {
        self.script.freed.store(true, Ordering::SeqCst);
    }

    /// Has no session of its be kept from here on.
    pub fn keeps_none(&self) {
        self.script.unkept.store(true, Ordering::SeqCst);
    }

    /// Has its sessions fire their `session_end` as they close, and wait for its answer.
    pub fn tells_its_end(&self) {
        self.script.tells.store(true, Ordering::SeqCst);
    }

    pub fn is_closed(&self) -> bool {
        self.script.over.load(Ordering::SeqCst)
    }

    /// The prompts of its turns, with the session each was asked of.
    pub fn asked(&self) -> Vec<(String, String)> {
        let asked = lock(&self.script.asked);
        let asked = asked
            .iter()
            .map(|one| (one.0.clone(), one.1.prompt.clone()));
        asked.collect()
    }

    /// Every turn as it was asked for.
    pub fn relocated(&self) -> Vec<Placement> {
        lock(&self.script.relocated).clone()
    }

    pub fn requests(&self) -> Vec<TurnRequest> {
        lock(&self.script.asked)
            .iter()
            .map(|one| one.1.clone())
            .collect()
    }

    /// The turns at an effort of their own it was asked about before they were taken.
    pub fn rungs(&self) -> Vec<Rung> {
        lock(&self.script.rungs).clone()
    }

    /// Has every session list these commands of its harness's own.
    pub fn lists(&self, natives: Vec<NativeCommand>) {
        *lock(&self.script.natives) = natives;
    }

    /// The sessions whose harness was ended while they were open.
    pub fn rested(&self) -> Vec<String> {
        lock(&self.script.rested).clone()
    }

    /// The sessions opened, and those closed.
    pub fn sessions(&self) -> (Vec<String>, Vec<String>) {
        let opened = lock(&self.script.opened).clone();
        (opened, lock(&self.script.closed).clone())
    }
}

#[async_trait]
impl AgentDriver for FakeAgent {
    fn name(&self) -> &str {
        &self.name
    }
    fn harness(&self) -> &str {
        &self.harness
    }
    fn model(&self) -> &str {
        "model"
    }
    fn effort(&self) -> &str {
        ""
    }
    fn provider(&self) -> &str {
        ""
    }
    fn capabilities(&self) -> BTreeSet<String> {
        self.capabilities.clone()
    }
    fn reflective(&self) -> BTreeSet<String> {
        self.reflective.clone()
    }

    async fn words(&self, effort: &str) -> Result<(), Failure> {
        if effort != "bogus" {
            return Ok(());
        }
        let why = "fake cannot be asked to think at 'bogus'; expected one of high, low";
        Err(Failure::new("ValueError", why))
    }

    async fn reaches(&self, asked: &Rung) -> Result<(), Failure> {
        lock(&self.script.rungs).push(asked.clone());
        if asked.effort != "unmet" {
            return Ok(());
        }
        let why = "fake/model has no model for effort 'unmet'.";
        Err(Failure::new("HarnessMissing", why))
    }

    async fn open(&self, opening: Opening) -> Result<Arc<dyn AgentSession>, Failure> {
        let mut shut = self.script.shut.subscribe();
        let _ = shut.wait_for(|shut| !shut).await;
        let ident = {
            let mut opened = lock(&self.script.opened);
            let ident = format!("{}-{}", self.name, opened.len() + 1);
            opened.push(ident.clone());
            ident
        };
        let about = Opened {
            role: opening.role.clone(),
            agent: self.name.clone(),
            cli: self.harness().to_owned(),
            model: self.model().to_owned(),
            forks: self.capabilities.contains("fork"),
            placement: Some(opening.placement.clone()),
            permission: Some(opening.permission.clone()),
            ..Opened::default()
        };
        let session = Arc::new_cyclic(|me| FakeSession {
            me: me.clone(),
            ident,
            script: self.script.clone(),
            capabilities: self.capabilities.clone(),
            placement: Mutex::new(opening.placement.clone()),
            opening,
            turning: tokio::sync::Mutex::new(()),
            working: AtomicBool::new(false),
            steered: Mutex::default(),
            moved: Notify::new(),
            interrupted: AtomicBool::new(false),
            closed: AtomicBool::new(false),
            usage: Mutex::default(),
        });
        let line = SessionLine {
            agent: self.name.clone(),
            backend: self.harness().to_owned(),
            ident: session.ident.clone(),
            ..SessionLine::default()
        };
        let written = session.opening.record.session(&line);
        written.map_err(|why| Failure::new("InternalError", why.to_string()))?;
        let as_said: Arc<dyn AgentSession> = session.clone();
        session.opening.watch.opened(&as_said, &about);
        Ok(session)
    }

    async fn close(&self) {
        self.script.over.store(true, Ordering::SeqCst);
    }
}

/// A session of a [`FakeAgent`].
pub struct FakeSession {
    me: std::sync::Weak<Self>,
    ident: String,
    script: Arc<Script>,
    capabilities: BTreeSet<String>,
    opening: Opening,
    placement: Mutex<Placement>,
    turning: tokio::sync::Mutex<()>,
    working: AtomicBool,
    steered: Mutex<VecDeque<String>>,
    moved: Notify,
    interrupted: AtomicBool,
    closed: AtomicBool,
    usage: Mutex<Usage>,
}

impl FakeSession {
    fn says(&self, kind: &str, text: &str) {
        let me: Arc<dyn AgentSession> = self.me.upgrade().expect("held by whoever asks it");
        let said = Said {
            kind: kind.to_owned(),
            text: text.to_owned(),
            ..Said::default()
        };
        self.opening.watch.said(&me, &said);
    }

    async fn waits(&self) -> Result<Answer, Failure> {
        loop {
            let moved = self.moved.notified();
            if self.interrupted.swap(false, Ordering::SeqCst) {
                return Err(Failure::new("Cancelled", "The turn was interrupted."));
            }
            if let Some(word) = lock(&self.steered).pop_front() {
                self.says("took", &word);
                return Ok(Answer::Text(word));
            }
            moved.await;
        }
    }
}

/// Says a turn is over, however it is left.
struct Working<'a>(&'a FakeSession);

impl Drop for Working<'_> {
    fn drop(&mut self) {
        self.0.working.store(false, Ordering::SeqCst);
        self.0.says("ends", "");
    }
}

#[async_trait]
impl AgentSession for FakeSession {
    fn id(&self) -> Option<String> {
        Some(self.ident.clone())
    }

    fn usage(&self) -> Usage {
        *lock(&self.usage)
    }

    async fn turn(
        &self,
        request: TurnRequest,
        sink: Arc<dyn UsageSink>,
    ) -> Result<Answer, Failure> {
        let _turning = self.turning.lock().await;
        if self.closed.load(Ordering::SeqCst) {
            return Err(Failure::new("SessionError", "The session is closed."));
        }
        let me: Arc<dyn AgentSession> = self.me.upgrade().expect("held by whoever asks it");
        let mut request = request;
        for one in self.opening.watch.may_begin(&me, true).await {
            request.prompt = format!("{}\n\n{one}", request.prompt);
        }
        lock(&self.script.asked).push((self.ident.clone(), request.clone()));
        self.interrupted.store(false, Ordering::SeqCst);
        self.working.store(true, Ordering::SeqCst);
        self.says("begins", &request.prompt);
        self.opening.watch.given(&me);
        let _working = Working(self);
        let takes = lock(&self.script.turns).pop_front();
        let takes = takes.unwrap_or(Takes::Answers(request.prompt, Usage::default()));
        let answered = match takes {
            Takes::Answers(text, spent) => {
                lock(&self.usage).add(spent);
                sink.add(spent);
                Ok(Answer::Text(text))
            }
            Takes::Spends(all) => {
                for spent in all {
                    lock(&self.usage).add(spent);
                    sink.add(spent);
                }
                Ok(Answer::Text("ok".to_owned()))
            }
            Takes::Values(value) => Ok(Answer::Value(value)),
            Takes::Fails(why) => Err(why),
            Takes::Fires(moment) => match self.opening.hooks.get(moment.hook()) {
                Some(hook) => {
                    let fired = hook.fire(me, moment).await;
                    fired.map(|_| Answer::Text(String::new()))
                }
                None => Ok(Answer::Text(String::new())),
            },
            Takes::Waits => self.waits().await,
        };
        if let Ok(answer) = &answered {
            self.says("result", &answer.clone().text());
        }
        answered
    }

    async fn steer(&self, text: &str, _queued: bool) -> Result<(), Failure> {
        let mut held = self.script.held.subscribe();
        let _ = held.wait_for(|held| !held).await;
        if !self.working.load(Ordering::SeqCst) {
            let why = Failure::new("SessionError", "No turn is open to put that into.");
            return Err(why.with("refusal", "no-turn".into()));
        }
        lock(&self.steered).push_back(text.to_owned());
        self.moved.notify_waiters();
        Ok(())
    }

    async fn interject(&self, text: &str) -> Result<(), Failure> {
        self.steer(text, true).await
    }

    async fn keep(&self, sessions: &Path) -> Result<Kept, Failure> {
        if self.script.unkept.load(Ordering::SeqCst) {
            return Err(Failure::new("UnsupportedOperation", "it keeps none"));
        }
        Ok(Kept {
            harness: "fake".to_owned(),
            id: self.ident.clone(),
            at: sessions.join("fake").to_string_lossy().into_owned(),
        })
    }

    async fn relocate(&self, placement: Placement) -> Result<bool, Failure> {
        lock(&self.script.relocated).push(placement.clone());
        *lock(&self.placement) = placement;
        Ok(false)
    }

    fn placement(&self) -> Option<Placement> {
        Some(lock(&self.placement).clone())
    }

    async fn natives(&self) -> Result<Vec<NativeCommand>, Failure> {
        Ok(lock(&self.script.natives).clone())
    }

    fn runs_at(&self) -> (String, String) {
        ("model".to_owned(), String::new())
    }

    fn set_to(&self) -> String {
        self.runs_at().0
    }

    fn forks(&self) -> bool {
        self.capabilities.contains("fork")
    }

    fn copies(&self, name: &str) -> Arc<dyn AgentDriver> {
        let able: Vec<&str> = self.capabilities.iter().map(String::as_str).collect();
        FakeAgent::serving(name, &able, Vec::new())
    }

    async fn fence(&self) -> Result<Option<Confined>, Failure> {
        if self.script.freed.load(Ordering::SeqCst) {
            return Ok(None);
        }
        let why = "what holds this session cannot be said";
        Err(Failure::new("UnsupportedOperation", why))
    }

    fn interrupt(&self) {
        if self.working.load(Ordering::SeqCst) {
            self.interrupted.store(true, Ordering::SeqCst);
            self.moved.notify_waiters();
        }
    }

    async fn rests(&self) {
        self.interrupt();
        lock(&self.script.rested).push(self.ident.clone());
    }

    async fn close(&self) {
        self.interrupt();
        if !self.closed.swap(true, Ordering::SeqCst) {
            lock(&self.script.closed).push(self.ident.clone());
            if let Some(me) = self.me.upgrade() {
                let me: Arc<dyn AgentSession> = me;
                if self.script.tells.load(Ordering::SeqCst)
                    && let Some(hook) = self.opening.hooks.get(Hook::SessionEnd)
                {
                    let _ = hook.fire(me.clone(), Moment::SessionEnd {}).await;
                }
                self.opening.watch.closed(&me);
            }
        }
    }
}

/// Opens the one agent it holds, whatever is asked for.
pub struct FakeAgents(pub Arc<FakeAgent>);

#[async_trait]
impl Agents for FakeAgents {
    async fn open(&self, _spec: &str, _driving: Driving) -> Result<Arc<dyn AgentDriver>, Failure> {
        Ok(self.0.clone())
    }
}

/// A record kept in memory.
#[derive(Default)]
pub struct FakeRecord {
    path: PathBuf,
    lines: Mutex<Vec<(String, Map<String, Value>)>>,
    sessions: Mutex<Vec<SessionLine>>,
    called: Mutex<Vec<Arc<FakeRecord>>>,
    ended: Mutex<Option<Ending>>,
    full: AtomicBool,
}

impl FakeRecord {
    pub fn at(path: impl Into<PathBuf>) -> Arc<Self> {
        Arc::new(Self {
            path: path.into(),
            ..Self::default()
        })
    }

    /// Has nothing more be kept in it: there is no room.
    pub fn fills(&self) {
        self.full.store(true, Ordering::SeqCst);
    }

    /// Has room again.
    pub fn frees(&self) {
        self.full.store(false, Ordering::SeqCst);
    }

    /// Every line written, by its event.
    pub fn lines(&self) -> Vec<(String, Map<String, Value>)> {
        lock(&self.lines).clone()
    }

    pub fn sessions(&self) -> Vec<SessionLine> {
        lock(&self.sessions).clone()
    }

    /// The records of what it called.
    pub fn calls(&self) -> Vec<Arc<Self>> {
        lock(&self.called).clone()
    }

    pub fn ended(&self) -> Option<Ending> {
        lock(&self.ended).clone()
    }
}

impl Record for FakeRecord {
    fn path(&self) -> &Path {
        &self.path
    }

    fn write(&self, event: &str, said: Map<String, Value>) -> io::Result<()> {
        lock(&self.lines).push((event.to_owned(), said));
        Ok(())
    }

    fn keep(&self, event: &str, said: Map<String, Value>) -> io::Result<()> {
        if self.full.load(Ordering::SeqCst) {
            return Err(io::Error::other("no room"));
        }
        self.write(event, said)
    }

    fn session(&self, line: &SessionLine) -> io::Result<()> {
        lock(&self.sessions).push(line.clone());
        Ok(())
    }

    fn held(&self, line: &SessionLine) -> io::Result<()> {
        if self.full.load(Ordering::SeqCst) {
            return Err(io::Error::other("no room"));
        }
        self.session(line)
    }

    fn called(
        &self,
        flow: &str,
        _task: &str,
        _resumable: bool,
        _files: Option<&str>,
    ) -> io::Result<Arc<dyn Record>> {
        let mut called = lock(&self.called);
        let made = Self::at(self.path.join(format!("{}-{flow}", called.len() + 1)));
        called.push(made.clone());
        Ok(made)
    }

    fn end(&self, how: Ending) -> io::Result<()> {
        lock(&self.ended).get_or_insert(how);
        Ok(())
    }
}

/// Makes records in memory, all of one directory.
#[derive(Default)]
pub struct FakeRecords {
    pub under: PathBuf,
    pub made: Mutex<Vec<Arc<FakeRecord>>>,
}

impl FakeRecords {
    fn makes(&self) -> Arc<dyn Record> {
        let mut made = lock(&self.made);
        let one = FakeRecord::at(self.under.join(format!("run-{}", made.len() + 1)));
        made.push(one.clone());
        one
    }
}

impl Records for FakeRecords {
    fn chat(&self, _begins: ChatBegins) -> Result<Arc<dyn Record>, Failure> {
        Ok(self.makes())
    }
    fn reopen(&self, chat: &Path, _task: &str) -> Result<Arc<dyn Record>, Failure> {
        let one = FakeRecord::at(chat);
        lock(&self.made).push(one.clone());
        Ok(one)
    }
    fn epic(&self, _begins: EpicBegins) -> Result<Arc<dyn Record>, Failure> {
        Ok(self.makes())
    }
}

/// Whoever is told what a run does, which it writes down in order.
#[derive(Default)]
pub struct Heard {
    all: Mutex<Vec<(String, String)>>,
    /// What the next turn is told besides its prompt.
    pub lines: Mutex<Vec<String>>,
    /// What the turn going was told so, until an agent has it.
    folded: Mutex<Vec<String>>,
    /// How many turns an agent was given.
    pub given: AtomicUsize,
    /// The kind of thing the next of which has it panic.
    pub panics: Mutex<Option<&'static str>>,
    /// The kinds of token the CLI of each session opened counts.
    pub counts: Mutex<Vec<Vec<String>>>,
    /// What each turn that ended is told to have spent, by kind of token.
    pub spent: Mutex<Vec<Value>>,
    /// What each session opened is.
    pub about: Mutex<Vec<Opened>>,
    /// The run whose environments are looked at as it says that it changed: their roles are its
    /// words then.
    pub looks: Mutex<Option<Weak<dyn Running>>>,
    /// The turns other runs have open where this is to rewind, and what is dropped as they may
    /// begin more.
    pub others: Mutex<Vec<crate::desk::Working>>,
    pub waits: Mutex<Option<Box<dyn Send + Sync>>>,
}

impl Heard {
    fn hears(&self, kind: &str, text: &str) {
        let panics = lock(&self.panics).take_if(|one| *one == kind);
        assert!(panics.is_none(), "{kind} is not to be heard");
        lock(&self.all).push((kind.to_owned(), text.to_owned()));
    }

    /// Every kind of thing heard, with its words.
    pub fn all(&self) -> Vec<(String, String)> {
        lock(&self.all).clone()
    }
}

#[async_trait]
impl Watch for Heard {
    fn opened(&self, _session: &Arc<dyn AgentSession>, about: &Opened) {
        lock(&self.about).push(about.clone());
        self.hears("opened", &about.role);
    }
    fn said(&self, _session: &Arc<dyn AgentSession>, said: &Said) {
        if said.kind == "ends" {
            let folded = std::mem::take(&mut *lock(&self.folded));
            lock(&self.lines).splice(..0, folded);
        }
        if said.kind == "result" {
            lock(&self.spent).push(Value::Object(said.spent.clone()));
        }
        self.hears(&said.kind, &said.text);
    }
    fn wrote(&self, _session: &Arc<dyn AgentSession>, line: &str) {
        self.hears("wrote", line);
    }
    fn closed(&self, session: &Arc<dyn AgentSession>) {
        self.hears("closed", &session.id().unwrap_or_default());
    }
    async fn may_begin(&self, _session: &Arc<dyn AgentSession>, takes: bool) -> Vec<String> {
        if !takes {
            return Vec::new();
        }
        let lines = std::mem::take(&mut *lock(&self.lines));
        lock(&self.folded).clone_from(&lines);
        lines
    }
    fn given(&self, _session: &Arc<dyn AgentSession>) {
        lock(&self.folded).clear();
        self.given.fetch_add(1, Ordering::SeqCst);
    }
}

#[async_trait]
impl Told for Heard {
    fn began(&self, at: &Path) {
        self.hears("began", &at.to_string_lossy());
    }
    fn noticed(&self, text: &str) {
        self.hears("notice", text);
    }
    fn printed(&self, text: &str) {
        self.hears("printed", text);
    }
    fn changed(&self) {
        let run = lock(&self.looks).as_ref().and_then(Weak::upgrade);
        let envs = run.map(|run| run.envs()).unwrap_or_default();
        let roles: Vec<_> = envs.into_iter().map(|one| one.role).collect();
        self.hears("changed", &roles.join(" "));
    }
    async fn rewinds(&self, at: &Placement) -> Result<Others, Failure> {
        self.hears("rewinds", &at.spot.workdir);
        Ok(Others {
            working: lock(&self.others).clone(),
            waits: lock(&self.waits).take(),
        })
    }
}

/// Adds up what is spent into it.
#[derive(Default)]
pub struct Spent(pub Mutex<Usage>);

impl UsageSink for Spent {
    fn add(&self, more: Usage) {
        lock(&self.0).add(more);
    }
}

/// A clock that stands still but for what is waited on it, or [`FakeClock::passes`].
pub struct FakeClock {
    began: (Instant, SystemTime),
    passed: Mutex<Duration>,
    /// What the time of day is set to beside that, where somebody set it.
    set: Mutex<Option<SystemTime>>,
    moved: Notify,
    /// How long each who waits on it is to wait, and until when.
    waited: Mutex<Vec<(Duration, Duration)>>,
    /// Whether a wait is over at once, the clock moving on by it.
    pub skips: bool,
}

impl FakeClock {
    pub fn new(skips: bool) -> Arc<Self> {
        Arc::new(Self {
            began: (Instant::now(), SystemTime::UNIX_EPOCH),
            passed: Mutex::default(),
            set: Mutex::default(),
            moved: Notify::new(),
            waited: Mutex::default(),
            skips,
        })
    }

    /// Moves the clock on.
    pub fn passes(&self, lasting: Duration) {
        *lock(&self.passed) += lasting;
        self.moved.notify_waiters();
    }

    /// Sets the time of day, back or forward, as a person does, and as it is found once the machine
    /// has slept: no time has passed for whoever waits.
    pub fn sets(&self, wall: SystemTime) {
        *lock(&self.set) = Some(wall);
    }

    /// How long it has moved since it was made.
    pub fn passed(&self) -> Duration {
        *lock(&self.passed)
    }

    /// Whether somebody waits on it for just so long, and has some of that left.
    pub fn is_waited(&self, lasting: Duration) -> bool {
        self.waiting(lasting) > 0
    }

    /// How many do.
    pub fn waiting(&self, lasting: Duration) -> usize {
        let passed = self.passed();
        let waited = lock(&self.waited).clone().into_iter();
        waited
            .filter(|one| one.0 == lasting && one.1 > passed)
            .count()
    }
}

#[async_trait]
impl Clock for FakeClock {
    fn now(&self) -> Instant {
        self.began.0 + self.passed()
    }
    fn wall(&self) -> SystemTime {
        lock(&self.set).unwrap_or(self.began.1 + self.passed())
    }
    async fn sleep(&self, lasting: Duration) {
        if self.skips {
            self.passes(lasting);
            return tokio::task::yield_now().await;
        }
        if lasting.is_zero() {
            // As a real one, which is over at its next tick and never at once.
            return tokio::task::yield_now().await;
        }
        let until = self.passed() + lasting;
        let _waits = Waits::on(self, (lasting, until));
        loop {
            let moved = self.moved.notified();
            if self.passed() >= until {
                return;
            }
            moved.await;
        }
    }
}

/// One who waits on a clock.
struct Waits<'a>(&'a FakeClock, (Duration, Duration));

impl<'a> Waits<'a> {
    fn on(clock: &'a FakeClock, one: (Duration, Duration)) -> Self {
        lock(&clock.waited).push(one);
        Self(clock, one)
    }
}

impl Drop for Waits<'_> {
    fn drop(&mut self) {
        let mut waited = lock(&self.0.waited);
        let at = waited.iter().position(|one| *one == self.1);
        waited.swap_remove(at.expect("it waits"));
    }
}

/// A person who says what was written ahead, and then leaves.
#[derive(Default)]
pub struct FakePerson {
    pub says: Mutex<VecDeque<String>>,
    /// What each question is answered with; nothing once there is no more.
    pub answers: Mutex<VecDeque<String>>,
    /// Every answer they were shown.
    pub shown: Mutex<Vec<String>>,
}

#[async_trait]
impl Person for FakePerson {
    async fn next(&self, answered: &str) -> String {
        lock(&self.shown).push(answered.to_owned());
        lock(&self.says).pop_front().unwrap_or_default()
    }
    async fn ask(&self, _question: &str, _options: &[String]) -> Option<String> {
        lock(&self.answers).pop_front()
    }
    fn shell(&self, command: &str, _out: &str, _err: &str, _status: i32) {
        lock(&self.shown).push(format!("!{command}"));
    }
}

/// Whoever is outside a flow, answering what was written ahead, or away once there is no more.
#[derive(Default)]
pub struct FakeOutworlder {
    pub answers: Mutex<VecDeque<Value>>,
    /// Every question asked, with its role.
    pub asked: Mutex<Vec<(String, Ask)>>,
    /// What was wrong with each answer that was refused.
    pub refused: Mutex<Vec<Vec<Value>>>,
    pub shown: Mutex<Vec<Value>>,
    pub faces: Mutex<Vec<Face>>,
    pub printed: Mutex<Vec<String>>,
}

#[async_trait]
impl Outworlder for FakeOutworlder {
    fn away_for(&self, _role: &str) -> bool {
        lock(&self.answers).is_empty()
    }
    async fn run(&self, ask: Ask, role: &str) -> Result<Value, Failure> {
        lock(&self.asked).push((role.to_owned(), ask));
        let answer = lock(&self.answers).pop_front();
        answer.ok_or_else(|| Failure::new("OutworlderAway", format!("Nobody is there as {role}.")))
    }
    async fn checked(
        &self,
        ask: Ask,
        role: &str,
        checks: Arc<dyn Checks>,
    ) -> Result<Value, Failure> {
        let mut answer = self.run(ask, role).await?;
        loop {
            let wrong = checks.check(&answer).await?;
            if wrong.is_empty() {
                return Ok(answer);
            }
            lock(&self.refused).push(wrong);
            let next = lock(&self.answers).pop_front();
            answer = next.ok_or_else(|| Failure::new("OutworlderAway", "Nobody is there."))?;
        }
    }
    fn show(&self, context: Vec<Value>, _session: &str, _role: &str) {
        lock(&self.shown).extend(context);
    }
    fn printed(&self, line: &str) {
        lock(&self.printed).push(line.to_owned());
    }
    fn mount(&self, face: Face) {
        lock(&self.faces).push(face);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::seam::agent::HookTable;
    use crate::wire::harness::{Permission, Preset};

    fn opening(watch: Arc<Heard>, record: Arc<FakeRecord>) -> Opening {
        Opening {
            role: "worker".to_owned(),
            placement: placed("/work"),
            permission: Permission {
                preset: Preset::WorkspaceWrite,
                network: true,
                granular: None,
            },
            skills: Vec::new(),
            hooks: Arc::new(HookTable::default()),
            tools: Vec::new(),
            fork_of: None,
            carry_on: None,
            sessions: "/run/sessions".into(),
            memory: None,
            watch,
            record,
        }
    }

    fn asks(prompt: &str) -> TurnRequest {
        TurnRequest {
            prompt: prompt.to_owned(),
            ..TurnRequest::default()
        }
    }

    #[tokio::test]
    async fn a_double_is_told_of_as_a_session_is() {
        let spent = Usage {
            cost: 0.5,
            output_tokens: 7,
            ..Usage::default()
        };
        let turns = [Takes::Answers("one".into(), spent), Takes::Waits];
        let agent = FakeAgent::new("Fake1", turns);
        let (heard, record) = (Arc::new(Heard::default()), FakeRecord::at("/run"));
        lock(&heard.lines).push("and this".into());
        let session = agent.open(opening(heard.clone(), record.clone())).await;
        let session = session.unwrap();
        let sink = Arc::new(Spent::default());

        let answer = session.turn(asks("first"), sink.clone()).await;
        assert_eq!(answer.unwrap(), Answer::Text("one".into()));
        assert_eq!(*lock(&sink.0), spent);
        assert!(session.steer("late", false).await.is_err());

        let steers = async {
            while session.steer("a word", false).await.is_err() {
                tokio::task::yield_now().await;
            }
        };
        let (answer, ()) = tokio::join!(session.turn(asks("second"), sink), steers);
        assert_eq!(answer.unwrap(), Answer::Text("a word".into()));
        session.close().await;

        let asked: Vec<_> = agent.asked().into_iter().map(|one| one.1).collect();
        assert_eq!(asked, ["first\n\nand this", "second"]);
        let kinds: Vec<_> = heard.all().into_iter().map(|one| one.0).collect();
        let turn = ["begins", "result", "ends"];
        let steered = ["begins", "took", "result", "ends"];
        let whole = [&["opened"][..], &turn, &steered, &["closed"]].concat();
        assert_eq!(kinds, whole);
        assert_eq!(record.sessions()[0].ident, "Fake1-1");
    }

    #[tokio::test]
    async fn a_clock_moves_as_it_is_told() {
        let clock = FakeClock::new(false);
        let waits = tokio::spawn({
            let clock = clock.clone();
            async move { clock.sleep(Duration::from_secs(60)).await }
        });
        tokio::task::yield_now().await;
        clock.passes(Duration::from_secs(59));
        tokio::task::yield_now().await;
        assert!(!waits.is_finished());
        clock.passes(Duration::from_secs(1));
        waits.await.unwrap();
        FakeClock::new(true).sleep(Duration::from_secs(3600)).await;
    }
}

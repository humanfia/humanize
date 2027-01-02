//! An agent and a record that say each moment of a turn and of a call as it comes, so that a test
//! does something at just that one.

use std::collections::{BTreeSet, HashSet};
use std::io;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, OnceLock};
use std::time::Duration;

use crate::wire::harness::{Kept, NativeCommand};
use async_trait::async_trait;
use serde_json::{Map, Value};
use tokio::sync::Notify;

use crate::seam::Failure;
use crate::seam::agent::{
    AgentDriver, AgentSession, Answer, Confined, Limits, Opening, TurnRequest,
};
use crate::seam::env::Placement;
use crate::seam::money::{Usage, UsageSink};
use crate::seam::reach::{Agents, Clock, Driving};
use crate::seam::record::{ChatBegins, Ending, EpicBegins, Record, Records, SessionLine};
use crate::session::lock;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Moment {
    /// The call the turn is of is written down, and not answered.
    Begun,
    /// The session of the turn is opened.
    Opening,
    /// The turn is asked of the agent, which has not taken it.
    Asked,
    /// It has.
    UnderWay,
    /// It has answered, and what it spent is counted.
    Answered,
    /// What was spent so far is about to be written down, by the name of that event.
    Keeping,
    /// The turn is written down as over, and its answer is not on its way to the flow.
    Counted,
    /// The end of the call is written down, and not answered.
    Over,
}

type Does = Box<dyn Fn(Moment, &str) -> Then + Send + Sync>;

/// What becomes of the turn once something was done at a moment of it.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Then {
    GoesOn,
    /// It gets no further until it is interrupted, steered or let go.
    Holds,
}

#[derive(Default)]
struct State {
    asked: Vec<String>,
    gone: HashSet<String>,
    spent: Usage,
    opened: usize,
    closed: usize,
    /// The turn that answered last, until its end is written down.
    answered: Option<String>,
    /// How long a turn that was held takes to let go.
    lag: Duration,
    /// Whether one that is cut off says what it spent only then, once it is let go; and those cut
    /// off so far.
    owes: bool,
    cut: Vec<String>,
}

/// What every session of one agent, and the records of one epic, share.
pub struct Steps {
    does: OnceLock<Does>,
    clock: OnceLock<Arc<dyn Clock>>,
    costs: fn(&str) -> f64,
    state: Mutex<State>,
    moved: Notify,
}

impl Steps {
    /// One whose turns spend what `costs` says by their prompts, and a token each.
    pub fn new(costs: fn(&str) -> f64) -> Arc<Self> {
        Arc::new(Self {
            does: OnceLock::new(),
            clock: OnceLock::new(),
            costs,
            state: Mutex::default(),
            moved: Notify::new(),
        })
    }

    /// What is done at each moment, by the prompt of the turn or the task of the call.
    pub fn at(&self, does: impl Fn(Moment, &str) -> Then + Send + Sync + 'static) {
        assert!(self.does.set(Box::new(does)).is_ok(), "said once");
    }

    /// Has each turn held to its deadline by a clock, as a harness holds it: refused where that
    /// has passed as it is taken, and cut off where it passes meanwhile and is hard.
    pub fn times(&self, clock: Arc<dyn Clock>) {
        assert!(self.clock.set(clock).is_ok(), "said once");
    }

    fn is_late(&self, limits: &Limits) -> bool {
        let now = self.clock.get().map(|one| one.now());
        now.is_some_and(|now| limits.deadline.is_some_and(|one| one <= now))
    }

    fn does(&self, moment: Moment, of: &str) -> Then {
        self.does
            .get()
            .map_or(Then::GoesOn, |does| does(moment, of))
    }

    /// Has every turn that was held take that long to let go, however it does.
    pub fn lags(&self, lag: Duration) {
        lock(&self.state).lag = lag;
    }

    /// Has every turn that is cut off say what it spent only then, and once it is let go.
    pub fn owes(&self) {
        lock(&self.state).owes = true;
    }

    /// The prompts of the turns cut off that way, in order.
    pub fn cut(&self) -> Vec<String> {
        lock(&self.state).cut.clone()
    }

    /// Waits until a turn is let go, which is told to stop already.
    async fn is_gone(&self, prompt: &str) {
        loop {
            let moved = self.moved.notified();
            tokio::pin!(moved);
            moved.as_mut().enable();
            if lock(&self.state).gone.contains(prompt) {
                return;
            }
            moved.await;
        }
    }

    /// The prompts of the turns the agent took, in order.
    pub fn asked(&self) -> Vec<String> {
        lock(&self.state).asked.clone()
    }

    pub fn spent(&self) -> Usage {
        lock(&self.state).spent
    }

    /// Whether every session it opened was closed.
    pub fn is_closed(&self) -> bool {
        let state = lock(&self.state);
        state.opened == state.closed
    }

    pub fn lets_go(&self, prompt: &str) {
        lock(&self.state).gone.insert(prompt.to_owned());
        self.moved.notify_waiters();
    }

    /// Spends what a turn does, or what its limits leave of that where they are hard, and
    /// answers the limit it ran into.
    fn spends(&self, prompt: &str, limits: &Limits, sink: &dyn UsageSink) -> Result<(), Failure> {
        let mut spent = Usage {
            cost: (self.costs)(prompt),
            output_tokens: 1,
            ..Usage::default()
        };
        let most = limits.cost.filter(|_| !limits.cost_graceful);
        let over = most.filter(|most| spent.cost >= *most);
        if let Some(most) = over {
            spent.cost = most;
        }
        lock(&self.state).spent.add(spent);
        sink.add(spent);
        let why = || Failure::new("CostExceeded", "it reached a limit of its turn");
        over.map_or(Ok(()), |_| Err(why()))
    }
}

/// The agent of one [`Steps`].
pub struct Stepped(pub Arc<Steps>);

#[async_trait]
impl Agents for Stepped {
    async fn open(&self, _: &str, _: Driving) -> Result<Arc<dyn AgentDriver>, Failure> {
        Ok(Arc::new(Self(self.0.clone())))
    }
}

#[async_trait]
impl AgentDriver for Stepped {
    fn name(&self) -> &'static str {
        "Fake1"
    }
    fn harness(&self) -> &'static str {
        "fake"
    }
    fn model(&self) -> &'static str {
        "model"
    }
    fn effort(&self) -> &'static str {
        ""
    }
    fn provider(&self) -> &'static str {
        ""
    }
    fn capabilities(&self) -> BTreeSet<String> {
        BTreeSet::from(["steering".to_owned()])
    }
    fn reflective(&self) -> BTreeSet<String> {
        BTreeSet::new()
    }

    async fn open(&self, opening: Opening) -> Result<Arc<dyn AgentSession>, Failure> {
        let nth = lock(&self.0.state).opened;
        if self.0.does(Moment::Opening, &nth.to_string()) == Then::Holds {
            // It is not told to stop: whoever asked for it gives it up.
            std::future::pending::<()>().await;
        }
        lock(&self.0.state).opened += 1;
        let line = SessionLine {
            agent: self.name().to_owned(),
            backend: self.harness().to_owned(),
            ident: format!("Fake1-{nth}"),
            ..SessionLine::default()
        };
        opening.record.session(&line).unwrap();
        Ok(Arc::new(Session {
            steps: self.0.clone(),
            ident: line.ident,
            working: AtomicBool::new(false),
            interrupted: AtomicBool::new(false),
            closed: AtomicBool::new(false),
            word: Mutex::default(),
        }))
    }

    async fn close(&self) {}
}

struct Session {
    steps: Arc<Steps>,
    ident: String,
    working: AtomicBool,
    interrupted: AtomicBool,
    closed: AtomicBool,
    word: Mutex<Option<String>>,
}

impl Session {
    /// Waits until the turn is let go, and answers the word it was steered with meanwhile.
    async fn holds(&self, prompt: &str) -> Result<Option<String>, Failure> {
        let _lags = Lags(lock(&self.steps.state).lag);
        loop {
            let moved = self.steps.moved.notified();
            tokio::pin!(moved);
            moved.as_mut().enable();
            if self.interrupted.load(Ordering::SeqCst) {
                return Err(Failure::new("Cancelled", "The turn was interrupted."));
            }
            if let Some(word) = lock(&self.word).take() {
                return Ok(Some(word));
            }
            if lock(&self.steps.state).gone.contains(prompt) {
                return Ok(None);
            }
            moved.await;
        }
    }

    async fn at(&self, moment: Moment, prompt: &str) -> Result<Option<String>, Failure> {
        match self.steps.does(moment, prompt) {
            Then::GoesOn => Ok(lock(&self.word).take()),
            Then::Holds => self.holds(prompt).await,
        }
    }
}

/// Keeps whoever drops it waiting, as a busy machine does.
struct Lags(Duration);

impl Drop for Lags {
    fn drop(&mut self) {
        std::thread::sleep(self.0);
    }
}

/// No word goes into a turn that is over, however it ended.
struct Working<'a>(&'a AtomicBool);

impl Drop for Working<'_> {
    fn drop(&mut self) {
        self.0.store(false, Ordering::SeqCst);
    }
}

#[async_trait]
impl AgentSession for Session {
    fn id(&self) -> Option<String> {
        Some(self.ident.clone())
    }
    fn usage(&self) -> Usage {
        Usage::default()
    }

    async fn turn(
        &self,
        request: TurnRequest,
        sink: Arc<dyn UsageSink>,
    ) -> Result<Answer, Failure> {
        let prompt = request.prompt.as_str();
        self.interrupted.store(false, Ordering::SeqCst);
        self.at(Moment::Asked, prompt).await?;
        let late = |why| Err(Failure::new("DurationExceeded", why));
        if self.steps.is_late(&request.limits) {
            return late("the turn's deadline has passed");
        }
        self.working.store(true, Ordering::SeqCst);
        let working = Working(&self.working);
        lock(&self.steps.state).asked.push(prompt.to_owned());
        let word = match self.at(Moment::UnderWay, prompt).await {
            Err(why) if lock(&self.steps.state).owes => {
                lock(&self.steps.state).cut.push(prompt.to_owned());
                self.steps.is_gone(prompt).await;
                self.steps.spends(prompt, &Limits::default(), &*sink)?;
                return Err(why);
            }
            word => word?,
        };
        drop(working);
        if self.steps.is_late(&request.limits) && !request.limits.deadline_graceful {
            return late("the turn ran past its deadline");
        }
        self.steps.spends(prompt, &request.limits, &*sink)?;
        lock(&self.steps.state).answered = Some(prompt.to_owned());
        self.at(Moment::Answered, prompt).await?;
        Ok(Answer::Text(word.unwrap_or(format!("did {prompt}"))))
    }

    async fn steer(&self, text: &str, _queued: bool) -> Result<(), Failure> {
        if !self.working.load(Ordering::SeqCst) {
            let why = Failure::new("SessionError", "No turn is open to put that into.");
            return Err(why.with("refusal", "no-turn".into()));
        }
        *lock(&self.word) = Some(text.to_owned());
        self.steps.moved.notify_waiters();
        Ok(())
    }

    async fn interject(&self, text: &str) -> Result<(), Failure> {
        self.steer(text, true).await
    }

    async fn keep(&self, _: &Path) -> Result<Kept, Failure> {
        Err(Failure::new("SessionError", "Nothing of it is kept."))
    }
    async fn relocate(&self, _: Placement) -> Result<bool, Failure> {
        Ok(false)
    }
    fn placement(&self) -> Option<Placement> {
        None
    }
    async fn natives(&self) -> Result<Vec<NativeCommand>, Failure> {
        Ok(Vec::new())
    }
    fn runs_at(&self) -> (String, String) {
        ("model".to_owned(), String::new())
    }
    fn set_to(&self) -> String {
        self.runs_at().0
    }
    fn forks(&self) -> bool {
        false
    }
    fn copies(&self, _: &str) -> Arc<dyn AgentDriver> {
        unreachable!("nothing is asked beside it")
    }

    async fn fence(&self) -> Result<Option<Confined>, Failure> {
        let why = "what holds this session cannot be said";
        Err(Failure::new("UnsupportedOperation", why))
    }

    fn interrupt(&self) {
        self.interrupted.store(true, Ordering::SeqCst);
        self.steps.moved.notify_waiters();
    }
    async fn rests(&self) {
        self.interrupt();
    }
    async fn close(&self) {
        self.interrupt();
        if !self.closed.swap(true, Ordering::SeqCst) {
            lock(&self.steps.state).closed += 1;
        }
    }
}

/// Records made elsewhere, whose moments are said.
pub struct Said(pub Arc<dyn Records>, pub Arc<Steps>);

struct Of {
    record: Arc<dyn Record>,
    /// What the call it is of was asked, or "" for the epic.
    task: String,
    steps: Arc<Steps>,
}

impl Records for Said {
    fn chat(&self, begins: ChatBegins) -> Result<Arc<dyn Record>, Failure> {
        self.0.chat(begins)
    }
    fn reopen(&self, chat: &Path, task: &str) -> Result<Arc<dyn Record>, Failure> {
        self.0.reopen(chat, task)
    }
    fn epic(&self, begins: EpicBegins) -> Result<Arc<dyn Record>, Failure> {
        Ok(Arc::new(Of {
            record: self.0.epic(begins)?,
            task: String::new(),
            steps: self.1.clone(),
        }))
    }
}

impl Record for Of {
    fn path(&self) -> &Path {
        self.record.path()
    }
    fn file(&self) -> PathBuf {
        self.record.file()
    }
    fn write(&self, event: &str, said: Map<String, Value>) -> io::Result<()> {
        self.record.write(event, said)
    }
    fn keep(&self, event: &str, said: Map<String, Value>) -> io::Result<()> {
        self.steps.does(Moment::Keeping, event);
        self.record.keep(event, said)?;
        let answered = lock(&self.steps.state).answered.take();
        if let Some(prompt) = answered {
            self.steps.does(Moment::Counted, &prompt);
        }
        Ok(())
    }
    fn session(&self, line: &SessionLine) -> io::Result<()> {
        self.record.session(line)
    }
    fn held(&self, line: &SessionLine) -> io::Result<()> {
        self.record.held(line)
    }
    fn called(
        &self,
        flow: &str,
        task: &str,
        resumable: bool,
        files: Option<&str>,
    ) -> io::Result<Arc<dyn Record>> {
        let record = self.record.called(flow, task, resumable, files)?;
        self.steps.does(Moment::Begun, task);
        Ok(Arc::new(Self {
            record,
            task: task.to_owned(),
            steps: self.steps.clone(),
        }))
    }
    fn end(&self, how: Ending) -> io::Result<()> {
        self.record.end(how)?;
        if !self.task.is_empty() {
            self.steps.does(Moment::Over, &self.task);
        }
        Ok(())
    }
}

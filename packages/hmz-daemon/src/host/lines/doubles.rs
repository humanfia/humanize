//! A run that does nothing of its own, its sessions, and a frontend told of them, for the tests
//! of what a host does between the two.

use std::collections::VecDeque;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};

use crate::wire::harness::{Kept, NativeCommand};
use async_trait::async_trait;
use serde_json::{Map, Value, json};
use tokio::sync::{oneshot, watch};
use tokio_util::sync::CancellationToken;

use crate::host::{Board, Host, answered};
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::agent::{AgentDriver, AgentSession, Answer, Opened, Said, TurnRequest};
use crate::seam::env::{EnvDriver, Placement};
use crate::seam::fake::placed;
use crate::seam::money::{Usage, UsageSink};
use crate::seam::reach::Parts;
use crate::seam::run::{
    ChatSpec, Chatting, EpicSpec, HeldEnv, LiveCall, Outcome, Outworlder, Person, Running, Runs,
    Told,
};
use crate::session::lock;

/// Makes another agent, of a name, like the one a session is of.
pub type Copies = Arc<dyn Fn(&Seated, &str) -> Arc<dyn AgentDriver> + Send + Sync>;

/// A flow that goes on until it is stopped, or [`Flow::ends`].
pub struct Flow {
    told: watch::Sender<Option<Arc<dyn Told>>>,
    over: CancellationToken,
    stopped: CancellationToken,
    /// What looks at how things stand as it is told to stop.
    pub at_stop: Mutex<Option<Box<dyn FnMut() + Send>>>,
    pub outworlder: Arc<dyn Outworlder>,
    pub board: Option<Arc<Board>>,
    copies: Option<Copies>,
}

impl Flow {
    /// What it tells its host by, once it runs.
    pub async fn told(&self) -> Arc<dyn Told> {
        let mut told = self.told.subscribe();
        let told = told.wait_for(Option::is_some).await.unwrap();
        told.clone().unwrap()
    }

    pub fn ends(&self) {
        self.over.cancel();
    }

    /// Opens a session of an agent.
    pub async fn opens(&self, agent: &str) -> Arc<Seated> {
        self.opened(agent, Opened::default()).await
    }

    pub async fn opened(&self, agent: &str, about: Opened) -> Arc<Seated> {
        let session = Arc::new(Seated {
            ident: format!("{agent}-ident"),
            forks: about.forks,
            copies: self.copies.clone(),
            ..Seated::default()
        });
        let about = Opened {
            role: "builder".into(),
            agent: agent.into(),
            cli: "fake".into(),
            model: "model".into(),
            placement: Some(placed("/work")),
            ..about
        };
        let told = self.told().await;
        told.opened(&(session.clone() as Arc<dyn AgentSession>), &about);
        session
    }

    /// Has a session say something.
    pub async fn says(&self, session: &Arc<Seated>, kind: &str, text: &str) {
        let said = Said {
            kind: kind.into(),
            text: text.into(),
            ..Said::default()
        };
        let told = self.told().await;
        told.said(&(session.clone() as Arc<dyn AgentSession>), &said);
    }

    /// Starts a turn its agent is given, and answers what was said meanwhile that it is told too.
    pub async fn begins(&self, session: &Arc<Seated>) -> Vec<String> {
        let words = self.folds(session).await;
        self.gives(session).await;
        words
    }

    /// Starts one whose prompt no agent has yet.
    pub async fn folds(&self, session: &Arc<Seated>) -> Vec<String> {
        let told = self.told().await;
        let as_said: Arc<dyn AgentSession> = session.clone();
        let words = told.may_begin(&as_said, true).await;
        self.says(session, "begins", "").await;
        words
    }

    /// Has the agent of a session have the prompt of its turn.
    pub async fn gives(&self, session: &Arc<Seated>) {
        let told = self.told().await;
        told.given(&(session.clone() as Arc<dyn AgentSession>));
    }

    pub async fn closes(&self, session: &Arc<Seated>) {
        let told = self.told().await;
        told.closed(&(session.clone() as Arc<dyn AgentSession>));
    }
}

#[async_trait]
impl Running for Flow {
    fn kind(&self) -> &'static str {
        "flow"
    }
    fn flow(&self) -> &str {
        "ralph"
    }
    fn about(&self) -> Map<String, Value> {
        Map::new()
    }
    fn budget(&self) -> Option<Value> {
        None
    }
    fn usage(&self) -> Usage {
        Usage::default()
    }
    fn at(&self) -> Option<PathBuf> {
        None
    }
    fn envs(&self) -> Vec<HeldEnv> {
        Vec::new()
    }
    fn roots(&self) -> Vec<(String, Arc<dyn EnvDriver>)> {
        Vec::new()
    }
    fn calls(&self) -> Vec<LiveCall> {
        Vec::new()
    }
    fn board(&self) -> Option<Arc<Board>> {
        self.board.clone()
    }
    async fn run(self: Arc<Self>, told: Arc<dyn Told>) -> Result<Outcome, Failure> {
        self.told.send_replace(Some(told));
        let ended = tokio::select! {
            () = self.stopped.cancelled() => Outcome::Stopped,
            () = self.over.cancelled() => Outcome::Done(Value::Null),
        };
        self.told.send_replace(None);
        Ok(ended)
    }
    fn stop(&self) {
        if let Some(looks) = lock(&self.at_stop).as_mut() {
            looks();
        }
        self.stopped.cancel();
    }
    fn force(&self) {
        self.stop();
    }
}

/// Makes a [`Flow`] of whatever is started.
#[derive(Default)]
pub struct Flows {
    pub made: Mutex<Vec<Arc<Flow>>>,
    pub board: Option<Arc<Board>>,
    pub parts: Option<Parts>,
    pub copies: Option<Copies>,
}

#[async_trait]
impl Runs for Flows {
    fn parts(&self) -> Option<Parts> {
        self.parts.clone()
    }
    fn chat(&self, _: ChatSpec, _: Arc<dyn Person>) -> Result<Arc<dyn Chatting>, Failure> {
        Err(Failure::new("InternalError", "no chat is had here"))
    }
    async fn epic(
        &self,
        _spec: EpicSpec,
        outworlder: Arc<dyn Outworlder>,
    ) -> Result<Arc<dyn Running>, Failure> {
        let made = Arc::new(Flow {
            told: watch::Sender::new(None),
            over: CancellationToken::new(),
            stopped: CancellationToken::new(),
            at_stop: Mutex::default(),
            outworlder,
            board: self.board.clone(),
            copies: self.copies.clone(),
        });
        lock(&self.made).push(made.clone());
        Ok(made)
    }
}

/// How a word put into a turn went, said by whoever writes the test.
pub type Lands = oneshot::Sender<Result<(), Failure>>;

/// A session whose turns are the test's to begin and end, and whose words are its to land.
#[derive(Default)]
pub struct Seated {
    pub ident: String,
    forks: bool,
    copies: Option<Copies>,
    /// Where it was moved to, if it was.
    pub moved: Mutex<Option<Placement>>,
    /// Each word being put into its turn.
    pub landing: Mutex<VecDeque<(String, Lands)>>,
}

#[async_trait]
impl AgentSession for Seated {
    fn id(&self) -> Option<String> {
        Some(self.ident.clone())
    }
    fn usage(&self) -> Usage {
        Usage::default()
    }
    async fn turn(&self, _: TurnRequest, _: Arc<dyn UsageSink>) -> Result<Answer, Failure> {
        Err(Failure::new("InternalError", "the test takes its turns"))
    }
    async fn steer(&self, text: &str, _queued: bool) -> Result<(), Failure> {
        let (lands, landed) = oneshot::channel();
        lock(&self.landing).push_back((text.to_owned(), lands));
        landed.await.expect("the test lands every word")
    }
    async fn interject(&self, text: &str) -> Result<(), Failure> {
        self.steer(text, true).await
    }
    async fn keep(&self, _: &Path) -> Result<Kept, Failure> {
        Err(Failure::new("UnsupportedOperation", "nothing is kept"))
    }
    async fn relocate(&self, to: Placement) -> Result<bool, Failure> {
        *lock(&self.moved) = Some(to);
        Ok(true)
    }
    fn placement(&self) -> Option<Placement> {
        let moved = lock(&self.moved).clone();
        Some(moved.unwrap_or_else(|| placed("/work")))
    }
    async fn natives(&self) -> Result<Vec<NativeCommand>, Failure> {
        Ok(Vec::new())
    }
    fn runs_at(&self) -> (String, String) {
        ("model".into(), "high".into())
    }
    fn set_to(&self) -> String {
        self.runs_at().0
    }
    fn forks(&self) -> bool {
        self.forks
    }
    fn copies(&self, name: &str) -> Arc<dyn AgentDriver> {
        self.copies.as_ref().expect("the test makes agents")(self, name)
    }
    async fn fence(&self) -> Result<Option<Map<String, Value>>, Failure> {
        let why = "what holds this session cannot be said";
        Err(Failure::new("UnsupportedOperation", why))
    }
    fn interrupt(&self) {}
    async fn rests(&self) {}
    async fn close(&self) {}
}

/// A host over [`Flows`], in places of its own.
pub struct Held {
    pub host: Arc<Host>,
    pub flows: Arc<Flows>,
    pub root: tempfile::TempDir,
}

impl Held {
    pub fn new(flows: Flows) -> Self {
        Self::on("", flows)
    }

    /// The host of a slot.
    pub fn on(slot: &str, flows: Flows) -> Self {
        let root = tempfile::tempdir().unwrap();
        let flows = Arc::new(flows);
        let places = Places::under(root.path());
        let host = Host::new(places, "/work", slot, flows.clone());
        Self { host, flows, root }
    }

    pub fn client(&self, name: &str) -> Client {
        let heard = Arc::new(Mutex::new(Vec::new()));
        let hears = heard.clone();
        let hears = Arc::new(move |message| lock(&hears).push(message));
        let id = self.host.attach(name, "cli", hears, true, None).unwrap();
        Client {
            host: self.host.clone(),
            id,
            heard,
        }
    }

    /// Starts a flow for a client.
    pub async fn started(&self, by: &Client) -> Arc<Flow> {
        let said = by.asks("start", json!({"flow": "ralph", "task": "fix it"}));
        assert_eq!(said.await["ok"], json!(true));
        let made = lock(&self.flows.made).last().unwrap().clone();
        made.told().await;
        made
    }
}

/// One frontend, and everything it was told.
pub struct Client {
    pub host: Arc<Host>,
    pub id: String,
    pub heard: Arc<Mutex<Vec<Value>>>,
}

impl Client {
    pub async fn asks(&self, does: &str, said: Value) -> Value {
        let Value::Object(mut said) = said else {
            panic!("a request is an object");
        };
        said.insert("do".into(), json!(does));
        answered(self.host.asked(&self.id, said).await)
    }

    /// Every message of a kind, in order.
    pub fn of(&self, kind: &str) -> Vec<Value> {
        let heard = lock(&self.heard);
        let of = heard.iter().filter(|one| one["type"] == kind);
        of.cloned().collect()
    }

    /// The last message of a kind.
    pub fn last(&self, kind: &str) -> Value {
        self.of(kind).pop().unwrap_or(Value::Null)
    }
}

/// Lets every task that can go on do so.
pub async fn settles() {
    for _ in 0..32 {
        tokio::task::yield_now().await;
    }
}

/// Runs a test's own future on a runtime whose clock moves only when nothing else can.
pub fn paused<T>(doing: impl Future<Output = T>) -> T {
    let runtime = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .start_paused(true)
        .build();
    runtime.unwrap().block_on(doing)
}

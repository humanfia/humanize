//! An engine whose runs do as a test says, and a host that drives them.

use std::path::PathBuf;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use async_trait::async_trait;
use serde_json::{Map, Value, json};
use tokio::sync::{Semaphore, mpsc, watch};

use super::bench::{Bench, flow};
use super::doubles::Book;
use super::epic::Epics;
use super::readied::Readied;
use crate::host::{Board, Done, Host};
use crate::lifecycle::telemetry;
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::env::EnvDriver;
use crate::seam::flow::{Engine, Launch};
use crate::seam::money::Usage;
use crate::seam::run::{
    ChatSpec, Chatting, EpicSpec, HeldEnv, LiveCall, Outcome, Outworlder, Person, Running, Runs,
    Told, apart, rooted,
};
use crate::session::lock;

/// One run: loaded, and ending as the test has it end.
pub struct Acting {
    pub launch: Launch,
    /// How it ends, once a test has said: a failure of the kind `Panicked` is a panic.
    ends: watch::Sender<Option<Result<Outcome, Failure>>>,
    /// Whether it unwinds of itself as it is stopped.
    pub unwinds: bool,
    pub told: Mutex<Option<Arc<dyn Told>>>,
    at: Mutex<Option<PathBuf>>,
    /// `run`, `stop` and `force`, as each was asked of it.
    pub asked: Mutex<Vec<&'static str>>,
    /// The environments it holds.
    pub held: Mutex<Vec<HeldEnv>>,
    /// The flow calls going in it.
    pub calling: Mutex<Vec<LiveCall>>,
    /// More names than those of what it holds.
    pub named: Mutex<Vec<(String, Arc<dyn EnvDriver>)>>,
}

impl Acting {
    pub fn ends(&self, how: Result<Outcome, Failure>) {
        self.ends.send_replace(Some(how));
    }

    /// Puts its record in place.
    pub fn settles(&self, name: &str) {
        let at = self.launch.workspace.join(name);
        *lock(&self.at) = Some(at.clone());
        let told = lock(&self.told).clone();
        told.expect("it runs").began(&at);
    }

    fn stops(&self, how: &'static str) {
        lock(&self.asked).push(how);
        if self.unwinds {
            self.ends(Ok(Outcome::Stopped));
        }
    }
}

#[async_trait]
impl Running for Acting {
    fn kind(&self) -> &'static str {
        "flow"
    }
    fn flow(&self) -> &str {
        &self.launch.flow.named
    }
    fn about(&self) -> Map<String, Value> {
        json!({"names": {"coder": "ada"}})
            .as_object()
            .unwrap()
            .clone()
    }
    fn budget(&self) -> Option<Value> {
        Some(self.launch.told())
    }
    fn usage(&self) -> Usage {
        Usage::default()
    }
    fn at(&self) -> Option<PathBuf> {
        lock(&self.at).clone()
    }
    fn envs(&self) -> Vec<HeldEnv> {
        lock(&self.held).clone()
    }
    fn roots(&self) -> Vec<(String, Arc<dyn EnvDriver>)> {
        let mut roots = rooted(self.envs());
        roots.extend(lock(&self.named).iter().cloned());
        roots
    }
    fn calls(&self) -> Vec<LiveCall> {
        lock(&self.calling).clone()
    }
    fn board(&self) -> Option<Arc<Board>> {
        None
    }

    async fn run(self: Arc<Self>, told: Arc<dyn Told>) -> Result<Outcome, Failure> {
        lock(&self.asked).push("run");
        *lock(&self.told) = Some(told);
        let mut ends = self.ends.subscribe();
        apart(async move {
            let said = ends.wait_for(Option::is_some).await.unwrap();
            let said = said.clone().unwrap();
            if let Err(why) = &said {
                assert_ne!(why.kind, "Panicked", "{}", why.message);
            }
            said
        })
        .await
    }
    fn stop(&self) {
        self.stops("stop");
    }
    fn force(&self) {
        self.stops("force");
    }
}

/// Loads runs, each once it may.
pub struct Stage {
    pub loaded: Mutex<Vec<Arc<Acting>>>,
    /// How many more may be loaded.
    pub may: Semaphore,
    pub unwinds: bool,
    /// What it refuses to load with.
    pub refuses: Mutex<Option<Failure>>,
}

#[async_trait]
impl Engine for Stage {
    async fn load(
        &self,
        launch: Launch,
        _: Arc<dyn Outworlder>,
    ) -> Result<Arc<dyn Running>, Failure> {
        self.may.acquire().await.unwrap().forget();
        if let Some(why) = lock(&self.refuses).clone() {
            return Err(why);
        }
        let run = Arc::new(Acting {
            launch,
            ends: watch::Sender::new(None),
            unwinds: self.unwinds,
            told: Mutex::default(),
            at: Mutex::default(),
            asked: Mutex::default(),
            held: Mutex::default(),
            calling: Mutex::default(),
            named: Mutex::default(),
        });
        lock(&self.loaded).push(run.clone());
        Ok(run)
    }
}

/// What makes the runs of the host.
struct Made(Epics);

#[async_trait]
impl Runs for Made {
    fn chat(&self, _: ChatSpec, _: Arc<dyn Person>) -> Result<Arc<dyn Chatting>, Failure> {
        unreachable!("no chat is started here")
    }
    async fn readies(&self, spec: EpicSpec) {
        self.0.readies(spec).await;
    }
    async fn epic(
        &self,
        spec: EpicSpec,
        outworlder: Arc<dyn Outworlder>,
    ) -> Result<Arc<dyn Running>, Failure> {
        self.0.epic(spec, outworlder).await
    }
}

/// A frontend attached to the host, and what it was told.
pub struct Client {
    host: Arc<Host>,
    pub id: String,
    told: mpsc::UnboundedReceiver<Value>,
}

impl Client {
    pub async fn asks(&self, said: Value) -> Done {
        let said = said.as_object().unwrap().clone();
        self.host.asked(&self.id, said).await
    }

    /// Starts an epic of the flow `one`, `more` said besides.
    pub async fn starts(&self, more: Value) -> Done {
        let mut said = json!({
            "do": "start", "flow": "one", "task": "it", "agents": {"coder": "claude/opus:high"},
            "budget": {"duration": 60},
        });
        let all = said.as_object_mut().unwrap();
        all.extend(more.as_object().unwrap().clone());
        self.asks(said).await
    }

    /// Why a request was refused.
    pub async fn refused(&self, said: Value) -> String {
        self.asks(said).await.unwrap_err().why
    }

    /// The next message of a kind, passing the others over.
    pub async fn hears(&mut self, kind: &str) -> Value {
        let heard = async {
            loop {
                let one = self.told.recv().await.expect("the host is there");
                if one["type"] == kind {
                    return one;
                }
            }
        };
        let said = tokio::time::timeout(Duration::from_secs(20), heard).await;
        said.unwrap_or_else(|_| panic!("no {kind} was heard"))
    }

    /// How many messages of a kind it was told and has not read.
    pub fn left(&mut self, kind: &str) -> usize {
        let mut count = 0;
        while let Ok(one) = self.told.try_recv() {
            count += usize::from(one["type"] == kind);
        }
        count
    }
}

/// A workspace, its host, and the engine behind it.
pub struct House {
    root: tempfile::TempDir,
    pub bench: Arc<Bench>,
    pub stage: Arc<Stage>,
    pub host: Arc<Host>,
}

impl House {
    /// A host of a slot, whose machine's settings say `settings`. `unwinds` is whether its runs
    /// end of themselves as they are stopped.
    pub fn new(slot: &str, settings: &str, unwinds: bool) -> Self {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(&root.path().canonicalize().unwrap());
        let at = places.settings_toml();
        std::fs::create_dir_all(at.parent().unwrap()).unwrap();
        std::fs::write(at, settings).unwrap();
        let bench = bench();
        let stage = Arc::new(Stage {
            loaded: Mutex::default(),
            may: Semaphore::new(Semaphore::MAX_PERMITS),
            unwinds,
            refuses: Mutex::default(),
        });
        let runs = Made(telemetry::watched(Epics {
            grounds: bench.grounds(&places),
            engine: stage.clone(),
            readied: Readied::default(),
        }));
        let workspace = root.path().canonicalize().unwrap();
        let workspace = workspace.to_string_lossy();
        let host = Host::new(places, &workspace, slot, Arc::new(runs));
        Self {
            root,
            bench,
            stage,
            host,
        }
    }

    /// The workspace, and where the files of its machine are.
    pub fn places(&self) -> (PathBuf, Places) {
        let root = self.root.path().canonicalize().unwrap();
        (root.clone(), Places::under(&root))
    }

    pub fn attaches(&self) -> Client {
        let (tells, told) = mpsc::unbounded_channel();
        let heard = Arc::new(move |one| {
            let _ = tells.send(one);
        });
        let id = self.host.attach("", "test", heard, false, None);
        Client {
            host: self.host.clone(),
            id: id.expect("it is open"),
            told,
        }
    }

    pub fn run(&self, at: usize) -> Arc<Acting> {
        lock(&self.stage.loaded)[at].clone()
    }
}

/// What the flows here are checked against: `one`, whose one role is `coder`, and `many`, which
/// can be picked up.
pub fn bench() -> Arc<Bench> {
    let role = |name: &str, more: Value| {
        let mut said = json!({
            "name": name, "required": true, "multiple": false, "outworlder": false,
            "capabilities": [], "skills": [], "tools": [],
            "permission": {"preset": "workspace-write", "network": false, "granular": []},
        });
        let all = said.as_object_mut().unwrap();
        all.extend(more.as_object().unwrap().clone());
        said
    };
    let said = |name: &str, resumable: bool, agents: Value| {
        flow(json!({
            "ref": format!("team/{name}:F"), "name": name, "description": "", "hidden": false,
            "resumable": resumable, "at": "/f", "params": {"type": "object"}, "agents": agents,
            "envs": [], "pools": [],
        }))
    };
    let person = json!({"outworlder": true});
    let several = json!({"multiple": true});
    let spare = json!({"multiple": true, "required": false});
    Arc::new(Bench {
        flows: vec![
            said(
                "one",
                false,
                json!([role("coder", json!({})), role("person", person)]),
            ),
            said(
                "many",
                true,
                json!([
                    role("lead", json!({})),
                    role("crew", several),
                    role("spare", spare),
                    role("eye", json!({"required": false})),
                ]),
            ),
        ],
        book: Book(
            vec![
                ("fast", vec!["claude/opus:high", "codex/m"]),
                ("slow", vec!["codex/n"]),
            ],
            Vec::new(),
        ),
        broken: vec!["broken"],
        ..Bench::default()
    })
}

//! The daemon's side of an agent, over the double of a harness driver in processes of its own.

mod agents;
mod beside;
mod books;
pub(super) mod callbacks;
mod carved;
mod composed;
mod efforts;
mod given_up;
mod held;
mod limits;
mod lost;
mod metering;
mod orders;
pub(super) mod placed;
pub(super) mod programs;
mod regained;
mod serving;
mod sessions;
mod spoken;
mod stated;
mod tailing;
mod turns;
mod walks;

use std::collections::{BTreeMap, HashMap};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use crate::seam::spot::{Anchor, Runtime};
use crate::wire::flow::{Hook as HookKind, Moment, Verdict};
use crate::wire::harness::{Account, HarnessAt, Owner, Preset, Usage as Tokens};
use async_trait::async_trait;
use serde_json::json;

use super::*;
use crate::coganchor::fake::FakeController;
use crate::seam::agent::{
    AgentSession, Answer, Hook, HookTable, Limits, Opening, Tool, TurnRequest,
};
use crate::seam::fake::{FakeClock, FakeRecord, Heard, Spent, placed};
use crate::seam::money::{Counting, Usage};
use crate::seam::reach::{Again, Offered, Quote, Reached, Step, Walk};
use crate::session::lock;

/// A nous written ahead: where each root is walked, and what is done of each fault.
#[derive(Default)]
struct Book {
    roots: HashMap<&'static str, Vec<Step>>,
    /// Every fault a walk was told, with whether its route was skipped.
    told: Arc<Mutex<Vec<(String, bool)>>>,
    /// Which walks landed.
    landed: Arc<Mutex<u32>>,
    again: Option<Again>,
}

struct Walks {
    steps: std::vec::IntoIter<Step>,
    told: Arc<Mutex<Vec<(String, bool)>>>,
    landed: Arc<Mutex<u32>>,
    again: Option<Again>,
}

impl Walk for Walks {
    fn next(&mut self, fault: Option<&str>, skipped: bool) -> Step {
        let fault = fault.unwrap_or("-").to_owned();
        lock(&self.told).push((fault, skipped));
        self.steps.next().unwrap_or(Step::Spent)
    }
    fn again(&self) -> Option<Again> {
        self.again.clone()
    }
    fn landed(&mut self) {
        *lock(&self.landed) += 1;
    }
}

/// What reads one book, whatever is asked of it.
struct Held(Arc<Book>);

impl Books for Held {
    fn read(&self) -> Result<Arc<dyn Nous>, Failure> {
        Ok(self.0.clone())
    }
}

impl Book {
    fn reaches(&self, root: &str) -> Result<Vec<Reached>, Failure> {
        let steps = self.roots.get(root).cloned().unwrap_or_default();
        let routes = steps.into_iter().filter_map(|one| match one {
            Step::Take(route) => Some(Reached {
                route,
                unsaid: false,
            }),
            _ => None,
        });
        let routes: Vec<_> = routes.collect();
        if routes.is_empty() && !root.contains('/') {
            return Err(bad(format!("there is no nous {root}")));
        }
        Ok(routes)
    }
}

#[async_trait]
impl Nous for Book {
    fn walk(&self, root: &str) -> Result<Box<dyn Walk>, Failure> {
        let steps = self.roots.get(root).cloned();
        let steps = steps.unwrap_or_else(|| vec![Step::Take(route(root))]);
        Ok(Box::new(Walks {
            steps: steps.into_iter(),
            told: self.told.clone(),
            landed: self.landed.clone(),
            again: self.again.clone(),
        }))
    }
    async fn routes(&self, roots: &[String]) -> Vec<Result<Vec<Reached>, Failure>> {
        roots.iter().map(|root| self.reaches(root)).collect()
    }
    fn entry(&self, root: &str) -> Result<Route, Failure> {
        let taken = self.roots.get(root).into_iter().flatten();
        let mut taken = taken.filter_map(|one| match one {
            Step::Take(route) => Some(route.clone()),
            _ => None,
        });
        let first = taken.next();
        first.ok_or_else(|| bad(format!("there is no nous {root}")))
    }
    fn candidates(&self, root: &str) -> Result<Vec<Route>, Failure> {
        let routes = self.reaches(root)?.into_iter().map(|one| one.route);
        let routes: Vec<_> = routes.collect();
        Ok(if routes.is_empty() {
            vec![route(root)]
        } else {
            routes
        })
    }
}

/// A route, as `-a` spells it.
fn route(spec: &str) -> Route {
    let read = Spec::read(spec, &|_| Ok(true)).unwrap();
    Route {
        nous: spec.to_owned(),
        harness: read.harness,
        provider: read.provider,
        model: read.model,
        effort: read.effort,
    }
}

fn take(spec: &str) -> Step {
    Step::Take(route(spec))
}

fn wait(secs: u64) -> Step {
    Step::Wait(Duration::from_secs(secs))
}

/// A dollar for each token written at `m`, two at any other model, and none known at `free`.
struct List;

impl Prices for List {
    fn quote(&self, model: &str, tokens: &Tokens) -> Result<Quote, Failure> {
        let written = tokens.kinds.get("output").copied().unwrap_or_default();
        let each = match model {
            "broken" => return Err(Failure::new("InternalError", "no list")),
            "m" => 1.0,
            "free" => 0.0,
            "odd" => f64::NAN,
            _ => 2.0,
        };
        Ok(Quote {
            dollars: written * each,
            complete: model != "free",
            counting: Counting::Exact,
        })
    }
    fn sheet(&self) -> serde_json::Value {
        json!({"m": {"output": 1.0}})
    }
}

/// The accounts called `work` and `spare`.
struct Saved;

impl Accounts for Saved {
    fn find(&self, harness: &str, name: &str) -> Result<Option<Account>, Failure> {
        Ok(["work", "spare"].contains(&name).then(|| {
            let said = json!({"name": name, "cli": harness, "way": "subscription"});
            serde_json::from_value(said).unwrap()
        }))
    }
}

/// The models of `list`, offered whoever asks.
struct Offers(Offered);

impl Models for Offers {
    fn offered(&self, _harness: &str, _account: &str) -> Option<Offered> {
        Some(self.0.clone())
    }
}

type Answers = Box<dyn Fn(Moment) -> Result<Verdict, Failure> + Send + Sync>;

/// A hook that answers as it is told to, and keeps every moment it was asked of.
struct Hung {
    answers: Answers,
    asked: Mutex<Vec<Moment>>,
    /// What each answer waits for a permit of, where it waits.
    gate: Option<tokio::sync::Semaphore>,
}

impl Hung {
    /// Has one answer more be given.
    fn opens(&self) {
        self.gate.as_ref().unwrap().add_permits(1);
    }

    /// Waits until it was asked that many times.
    async fn asked_of(&self, times: usize) {
        waited("the hook", || lock(&self.asked).len() >= times).await;
    }
}

/// Waits until something is so.
async fn waited(what: &str, is_so: impl Fn() -> bool) {
    let waits = async {
        while !is_so() {
            tokio::time::sleep(Duration::from_millis(5)).await;
        }
    };
    let waited = tokio::time::timeout(Duration::from_secs(20), waits).await;
    waited.unwrap_or_else(|_| panic!("no {what}"));
}

#[async_trait]
impl Hook for Hung {
    async fn fire(&self, _: Arc<dyn AgentSession>, moment: Moment) -> Result<Verdict, Failure> {
        lock(&self.asked).push(moment.clone());
        if let Some(gate) = &self.gate {
            gate.acquire().await.unwrap().forget();
        }
        (self.answers)(moment)
    }
}

/// A home with doubles installed in it, and what agents are driven by there.
struct Bench {
    home: tempfile::TempDir,
    means: Means,
    clock: Arc<FakeClock>,
    heard: Arc<Heard>,
    record: Arc<FakeRecord>,
    hooks: Arc<HookTable>,
    spent: Arc<Spent>,
    drivers: Drivers,
    held: Mutex<Option<Arc<Harnesses>>>,
}

impl Bench {
    /// One with the harness `double`, whose waits are over at once.
    fn new() -> Self {
        let clock = FakeClock::new(true);
        let owner = Owner {
            pid: std::process::id().into(),
            started: "20260101000000000000".into(),
            run: None,
        };
        let bench = Self {
            home: tempfile::tempdir().unwrap(),
            means: Means {
                prices: Some(Arc::new(|| Ok(Arc::new(List)))),
                clock: clock.clone(),
                ..Means::default()
            },
            clock,
            heard: Arc::default(),
            record: FakeRecord::at("/run"),
            hooks: Arc::default(),
            spent: Arc::default(),
            drivers: Drivers::of(&Places::nowhere(), owner, None),
            held: Mutex::default(),
        };
        for one in ["work", "beside", "nowhere", "unfenced"] {
            std::fs::create_dir(bench.home.path().join(one)).unwrap();
        }
        bench.installs("double", |said| said);
        bench
    }

    /// Its clock moves only as it is told to.
    fn still(mut self) -> Self {
        self.clock = FakeClock::new(false);
        self.means.clock = self.clock.clone();
        self
    }

    fn walked(mut self, book: Book) -> Self {
        let book = Arc::new(book);
        self.means.nous = Some(Arc::new(Held(book)));
        self
    }

    /// Its machines are reached by this.
    fn reaching(mut self, far: &Arc<FakeController>) -> Self {
        self.means.controller = Some(far.clone());
        self.drivers = self.drivers.clone().reaching(far.clone());
        self
    }

    fn package(&self, id: &str) -> PathBuf {
        let places = Places::under(self.home.path());
        places.harnessdrivers_dir().join(id)
    }

    /// Installs the double under an id, its manifest changed as said.
    fn installs(&self, id: &str, change: impl Fn(String) -> String) {
        let double = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/doubles/harness");
        let at = self.package(id);
        std::fs::create_dir_all(&at).unwrap();
        for one in ["harness_driver.py", "host.py"] {
            std::fs::copy(double.join(one), at.join(one)).unwrap();
        }
        let said = std::fs::read_to_string(double.join("hmz.toml")).unwrap();
        let said = said.replace("id = \"double\"", &format!("id = \"{id}\""));
        let said = said.replace("[\"dbl\"]", &format!("[\"{id}-alias\"]"));
        std::fs::write(at.join("hmz.toml"), change(said)).unwrap();
    }

    /// Installs one that serves these agent mixins.
    fn serving(&self, id: &str, mixins: &str) {
        let had = r#"["ask-user-hook", "steering", "fork"]"#;
        self.installs(id, |said| said.replace(had, mixins));
    }

    fn harnesses(&self) -> Arc<Harnesses> {
        let made = || {
            let places = Places::under(self.home.path());
            Harnesses::new(places, self.drivers.clone(), self.means.clone())
        };
        lock(&self.held).get_or_insert_with(made).clone()
    }

    async fn agent(&self, spec: &str) -> Arc<dyn AgentDriver> {
        let how = How {
            name: "Ada".into(),
            ..How::default()
        };
        self.harnesses().open(spec, how).await.unwrap()
    }

    fn opening(&self) -> Opening {
        Opening {
            role: "worker".into(),
            placement: placed(&self.at("work")),
            permission: Permission {
                preset: Preset::WorkspaceWrite,
                network: true,
                granular: None,
            },
            skills: Vec::new(),
            hooks: self.hooks.clone(),
            tools: Vec::new(),
            fork_of: None,
            carry_on: None,
            sessions: self.at("sessions").into(),
            memory: None,
            watch: self.heard.clone(),
            record: self.record.clone(),
        }
    }

    /// What the driver the bench has of the double is told of a session of it by.
    async fn route(&self, session: &str) -> Arc<dyn super::process::Route> {
        let harnesses = self.harnesses();
        let found = harnesses.finds("double", Wanted::Known).await.unwrap();
        let driving = harnesses.driving(&found.unwrap().0).await.unwrap();
        driving.route(session).unwrap()
    }

    /// A session of `double/m:high`.
    async fn session(&self) -> Arc<dyn AgentSession> {
        let agent = self.agent("double/m:high").await;
        agent.open(self.opening()).await.unwrap()
    }

    /// A path of the home.
    fn at(&self, name: &str) -> String {
        said(&self.home.path().join(name))
    }

    async fn turn(&self, of: &Arc<dyn AgentSession>, prompt: &str) -> Result<Answer, Failure> {
        of.turn(asks(prompt), self.spent.clone()).await
    }

    /// A turn taken on a task of its own, once the agent has said something of a kind in it.
    async fn takes(
        &self,
        of: &Arc<dyn AgentSession>,
        asked: TurnRequest,
        kind: &str,
    ) -> tokio::task::JoinHandle<Result<Answer, Failure>> {
        let before = self.count(kind);
        let (of, sink) = (of.clone(), self.spent.clone());
        let taken = tokio::spawn(async move { of.turn(asked, sink).await });
        self.until(kind, before + 1).await;
        taken
    }

    fn count(&self, kind: &str) -> usize {
        self.heard.all().iter().filter(|one| one.0 == kind).count()
    }

    /// Waits until something was said that many times.
    async fn until(&self, kind: &str, times: usize) {
        let waits = async {
            while self.count(kind) < times {
                tokio::time::sleep(Duration::from_millis(5)).await;
            }
        };
        let waited = tokio::time::timeout(Duration::from_secs(20), waits).await;
        waited.unwrap_or_else(|_| panic!("no {kind}: {:?}", self.heard.all()));
    }

    /// Hangs a hook that answers so.
    fn hangs(
        &self,
        kind: HookKind,
        answers: impl Fn(Moment) -> Result<Verdict, Failure> + Send + Sync + 'static,
    ) -> Arc<Hung> {
        self.hung(kind, Box::new(answers), None)
    }

    /// Hangs a hook that answers so, each time only once it is let to.
    fn holds(
        &self,
        kind: HookKind,
        answers: impl Fn(Moment) -> Result<Verdict, Failure> + Send + Sync + 'static,
    ) -> Arc<Hung> {
        let gate = tokio::sync::Semaphore::new(0);
        self.hung(kind, Box::new(answers), Some(gate))
    }

    fn hung(
        &self,
        kind: HookKind,
        answers: Answers,
        gate: Option<tokio::sync::Semaphore>,
    ) -> Arc<Hung> {
        let hook = Arc::new(Hung {
            answers,
            asked: Mutex::default(),
            gate,
        });
        self.hooks.set(kind, Some(hook.clone()));
        hook
    }

    /// Every message a harness's processes heard.
    fn messages(&self, id: &str) -> Vec<serde_json::Value> {
        let heard = std::fs::read_to_string(self.package(id).join("heard.jsonl"));
        let heard = heard.unwrap_or_default();
        let all = heard.lines().map(|one| serde_json::from_str(one).unwrap());
        all.collect()
    }

    /// The parameters of every call of a method that a harness's processes heard.
    fn asked(&self, id: &str, method: &str) -> Vec<serde_json::Value> {
        let all = self.messages(id).into_iter();
        let asked = all.filter(|one| one["method"] == method);
        asked.map(|one| one["params"].clone()).collect()
    }

    /// The answer a harness's process is given that holds these words, once it is.
    async fn verdict(&self, id: &str, words: &str) -> serde_json::Value {
        let holds = |one: &serde_json::Value| {
            one.get("method").is_none() && one.to_string().contains(words)
        };
        waited(words, || self.messages(id).iter().any(holds)).await;
        self.messages(id).into_iter().find(holds).unwrap()
    }

    /// The prompts of every attempt a harness was asked for.
    fn prompts(&self, id: &str) -> Vec<String> {
        let asked = self.asked(id, "turn.start");
        let prompts = asked.iter().map(|one| one["prompt"].as_str().unwrap());
        prompts.map(str::to_owned).collect()
    }

    /// What was said of a kind.
    fn said(&self, kind: &str) -> Vec<String> {
        let all = self.heard.all().into_iter().filter(|one| one.0 == kind);
        all.map(|one| one.1).collect()
    }

    fn spent(&self) -> Usage {
        *lock(&self.spent.0)
    }
}

impl Drop for Bench {
    fn drop(&mut self) {
        let installed = Places::under(self.home.path()).harnessdrivers_dir();
        for one in std::fs::read_dir(installed).into_iter().flatten() {
            let id = one.unwrap().file_name();
            let heard = self.messages(&id.to_string_lossy());
            if !std::thread::panicking() {
                heard.iter().for_each(stated::holds);
            }
        }
    }
}

fn asks(prompt: &str) -> TurnRequest {
    TurnRequest {
        prompt: prompt.to_owned(),
        ..TurnRequest::default()
    }
}

/// A prompt that has the double take these steps.
fn does(steps: serde_json::Value) -> String {
    format!("do {steps}")
}

fn text(said: &str) -> Result<Answer, Failure> {
    Ok(Answer::Text(said.to_owned()))
}

fn why(answer: Result<Answer, Failure>) -> (String, String) {
    let why = answer.unwrap_err();
    (why.kind, why.message)
}

fn failing(fault: &str) -> serde_json::Value {
    json!({"fail": "HarnessError", "why": format!("it was {fault}"), "data": {"fault": fault}})
}

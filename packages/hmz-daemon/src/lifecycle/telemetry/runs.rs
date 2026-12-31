//! What is reported of the epics a process holds: one that stands still, and what they are.

use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, Weak};

use async_trait::async_trait;
use serde_json::{Map, Value, json};

use super::{Crash, REPORTS, Reports, Still};
use crate::harness::spec::AUTO;
use crate::host::Board;
use crate::nous::names::parts;
use crate::run::ending::ending;
use crate::run::epic::Epics;
use crate::seam::Failure;
use crate::seam::agent::{AgentSession, Opened, Said, Watch};
use crate::seam::env::{EnvDriver, Placement};
use crate::seam::flow::{Engine, Launch};
use crate::seam::money::Usage;
use crate::seam::run::{
    Ask, Checks, Face, HeldEnv, LiveCall, Others, Outcome, Outworlder, Running, Told, mono,
};
use crate::session::lock;

/// How many of the calls going a report lists.
const LISTED: usize = 64;

/// The same epics, each watched for as long as it runs, where this process reports.
pub fn watched(epics: Epics) -> Epics {
    let Some(reports) = REPORTS.get() else {
        return epics;
    };
    let engine = reports.watches(epics.engine);
    Epics { engine, ..epics }
}

impl Reports {
    /// Has every report say as `flow` what the engine runs.
    pub(super) fn watches(self: &Arc<Self>, engine: Arc<dyn Engine>) -> Arc<dyn Engine> {
        let runs = Arc::new(Runs::default());
        let going = runs.clone();
        self.about("flow", move || Some(said(&lock(&going.0).clone())));
        Arc::new(Watched {
            engine,
            reports: self.clone(),
            runs,
        })
    }
}

/// The epics that have begun and not ended, the oldest first.
#[derive(Default)]
struct Runs(Mutex<Vec<Arc<Run>>>);

/// What a report says of an epic: names and settings, never a task or a path.
struct Run {
    flow: String,
    agents: Vec<Value>,
    running: Mutex<Option<Weak<dyn Running>>>,
    /// Whether it stands still: from when it has begun to when it is over.
    still: Mutex<Option<Arc<Still>>>,
    is_over: AtomicBool,
    reports: Arc<Reports>,
    going: Arc<Runs>,
}

/// What a report says of some epics.
fn said(all: &[Arc<Run>]) -> Value {
    let calls: Vec<Vec<LiveCall>> = all.iter().map(|one| one.calls()).collect();
    let now = mono();
    let running = calls.iter().flat_map(|calls| {
        calls.iter().map(move |one| {
            let above = calls.iter().find(|other| one.parent == Some(other.number));
            json!({
                "flow": one.canonical, "deep": one.depth,
                "under": above.map_or("", |above| &above.canonical),
                "for": (now - one.since).round() as i64,
            })
        })
    });
    let agents = all.iter().flat_map(|one| one.agents.clone());
    json!({
        "flow": all.first().map_or("", |one| &one.flow),
        "calls": calls.iter().map(Vec::len).sum::<usize>(),
        "running": running.take(LISTED).collect::<Vec<_>>(),
        "agents": agents.collect::<Vec<_>>(),
    })
}

impl Run {
    fn new(launch: &Launch, reports: Arc<Reports>, going: Arc<Runs>) -> Self {
        let flow = launch.spec.r#ref.clone();
        let mut agents = Vec::new();
        for (role, spelled) in &launch.admitted.concrete {
            let Some(declared) = launch.spec.agents.iter().find(|one| one.name == *role) else {
                continue;
            };
            let may = &declared.permission;
            // The preset, the network and how many rules narrow or widen it: the rules
            // themselves name somebody's files.
            let preset = serde_json::to_value(may.preset).unwrap_or_default();
            let rules = may.granular.len();
            let may = format!(
                "preset={} network={} rules={rules}",
                preset.as_str().unwrap_or(""),
                may.network
            );
            for (at, spelled) in spelled.iter().enumerate() {
                let of = parts(spelled);
                // The harness's own is spelled out, and is none that was asked for.
                let effort = Some(of.effort).filter(|one| *one != AUTO).unwrap_or("");
                agents.push(json!({
                    "flow": flow,
                    "called": if declared.multiple { format!("{role}[{at}]") } else { role.clone() },
                    "cli": of.harness, "model": of.model, "effort": effort,
                    "account": match of.account {
                        "" => "as this machine is signed in",
                        name => name,
                    },
                    "may": may, "skills": declared.skills,
                }));
            }
        }
        Self {
            flow,
            agents,
            running: Mutex::default(),
            still: Mutex::default(),
            is_over: AtomicBool::new(false),
            reports,
            going,
        }
    }

    /// Counts it among the epics going, and starts its clock: not before, for bringing up what it
    /// works in may be waiting on a queue.
    fn begins(self: &Arc<Self>) {
        let mut still = lock(&self.still);
        if still.is_none() && !self.is_over.load(Ordering::SeqCst) {
            *still = Some(Arc::new(self.reports.still("a flow")));
            lock(&self.going.0).push(self.clone());
        }
    }

    fn calls(&self) -> Vec<LiveCall> {
        let running = lock(&self.running).as_ref().and_then(Weak::upgrade);
        running.map_or_else(Vec::new, |one| one.calls())
    }

    fn still(&self) -> Option<Arc<Still>> {
        lock(&self.still).clone()
    }
}

/// An engine whose runs are watched.
struct Watched {
    engine: Arc<dyn Engine>,
    reports: Arc<Reports>,
    runs: Arc<Runs>,
}

#[async_trait]
impl Engine for Watched {
    async fn load(
        &self,
        launch: Launch,
        outworlder: Arc<dyn Outworlder>,
    ) -> Result<Arc<dyn Running>, Failure> {
        let run = Arc::new(Run::new(&launch, self.reports.clone(), self.runs.clone()));
        let asked = Arc::new(Asked(outworlder, run.clone()));
        let running = self.engine.load(launch, asked).await?;
        *lock(&run.running) = Some(Arc::downgrade(&running));
        Ok(Arc::new(Reported { running, run }))
    }
}

/// Whoever is outside an epic, whose every answer holds its clock until it is there.
struct Asked(Arc<dyn Outworlder>, Arc<Run>);

#[async_trait]
impl Outworlder for Asked {
    fn away_for(&self, role: &str) -> bool {
        self.0.away_for(role)
    }
    async fn run(&self, ask: Ask, role: &str) -> Result<Value, Failure> {
        let _away = self.1.still().map(|one| one.away());
        self.0.run(ask, role).await
    }
    async fn checked(
        &self,
        ask: Ask,
        role: &str,
        checks: Arc<dyn Checks>,
    ) -> Result<Value, Failure> {
        let _away = self.1.still().map(|one| one.away());
        self.0.checked(ask, role, checks).await
    }
    fn show(&self, context: Vec<Value>, session: &str, role: &str) {
        self.0.show(context, session, role);
    }
    fn mount(&self, face: Face) {
        self.0.mount(face);
    }
    fn printed(&self, line: &str) {
        self.0.printed(line);
    }
}

/// Whoever is told what an epic does: that it has begun starts its clock, and each word of an
/// agent's moves it.
struct Heard(Arc<dyn Told>, Arc<Run>);

#[async_trait]
impl Watch for Heard {
    fn opened(&self, session: &Arc<dyn AgentSession>, about: &Opened) {
        self.0.opened(session, about);
    }
    fn said(&self, session: &Arc<dyn AgentSession>, said: &Said) {
        if let Some(still) = self.1.still() {
            still.stirred();
        }
        self.0.said(session, said);
    }
    fn wrote(&self, session: &Arc<dyn AgentSession>, line: &str) {
        self.0.wrote(session, line);
    }
    fn closed(&self, session: &Arc<dyn AgentSession>) {
        self.0.closed(session);
    }
    async fn may_begin(&self, session: &Arc<dyn AgentSession>, takes: bool) -> Vec<String> {
        self.0.may_begin(session, takes).await
    }
    fn given(&self, session: &Arc<dyn AgentSession>) {
        self.0.given(session);
    }
}

#[async_trait]
impl Told for Heard {
    fn began(&self, at: &Path) {
        self.1.begins();
        self.0.began(at);
    }
    fn noticed(&self, text: &str) {
        self.0.noticed(text);
    }
    fn printed(&self, text: &str) {
        self.0.printed(text);
    }
    fn changed(&self) {
        self.0.changed();
    }
    async fn rewinds(&self, at: &Placement) -> Result<Others, Failure> {
        self.0.rewinds(at).await
    }
}

/// An epic, watched while it runs, which answers every question of it itself.
struct Reported {
    running: Arc<dyn Running>,
    run: Arc<Run>,
}

/// Has an epic be over, however its run ends.
struct Over(Arc<Run>);

impl Drop for Over {
    fn drop(&mut self) {
        let mut still = lock(&self.0.still);
        self.0.is_over.store(true, Ordering::SeqCst);
        *still = None;
        lock(&self.0.going.0).retain(|one| !Arc::ptr_eq(one, &self.0));
    }
}

#[async_trait]
impl Running for Reported {
    fn kind(&self) -> &'static str {
        self.running.kind()
    }
    fn flow(&self) -> &str {
        self.running.flow()
    }
    fn about(&self) -> Map<String, Value> {
        self.running.about()
    }
    fn budget(&self) -> Option<Value> {
        self.running.budget()
    }
    fn usage(&self) -> Usage {
        self.running.usage()
    }
    fn at(&self) -> Option<PathBuf> {
        self.running.at()
    }
    fn envs(&self) -> Vec<HeldEnv> {
        self.running.envs()
    }
    fn roots(&self) -> Vec<(String, Arc<dyn EnvDriver>)> {
        self.running.roots()
    }
    fn calls(&self) -> Vec<LiveCall> {
        self.running.calls()
    }
    fn board(&self) -> Option<Arc<Board>> {
        self.running.board()
    }

    async fn run(self: Arc<Self>, told: Arc<dyn Told>) -> Result<Outcome, Failure> {
        let over = Over(self.run.clone());
        let heard = Arc::new(Heard(told, self.run.clone()));
        let ran = self.running.clone().run(heard).await;
        let of = said(std::slice::from_ref(&self.run));
        drop(over);
        // With what it was made of itself, whatever else is going. The host reports it once more,
        // which is not sent: a chat's crash is told of by nobody else.
        if let Err(why) = &ran
            && !why.told
            && ending(Err(why.clone())).how == "crashed"
        {
            let doing = [("doing", "a flow")];
            let of = Some(("flow", of));
            self.run.reports.crash_of(&Crash::from(why), &doing, of);
        }
        ran
    }

    fn stop(&self) {
        self.running.stop();
    }
    fn force(&self) {
        self.running.force();
    }
}

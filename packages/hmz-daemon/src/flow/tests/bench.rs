//! An epic whose worker is this test: a process that only hands over how it calls back, and a
//! client that speaks the wire in its place.

use std::sync::{Arc, Mutex};
use std::time::Duration;

use crate::wire::flow::FlowSpec;
use serde_json::{Map, Value, json};
use tempfile::TempDir;

use super::doubles::{Envs, Installed, Kept, Opened, Opens};
use super::ending::until;
use super::nearby::Nearby;
pub use super::wire::{Said, Wire};
pub use crate::flow::descent::is_running as runs;
use crate::flow::running::Flowing;
use crate::flow::{Epics, Workers};
use crate::places::{Places, ensure_own_dir};
use crate::seam::Failure;
use crate::seam::agent::Opening;
use crate::seam::fake::{FakeAgent, FakeClock, FakeOutworlder, FakeRecord, Heard};
use crate::seam::flow::{Admitted, Found, Launch};
use crate::seam::money::Budget;
use crate::seam::reach::{Agents, Controller, Driving, Parts};
use crate::seam::record::Records;
use crate::seam::run::{Outcome, Running};
use crate::session::lock;

/// Prints a line, hands over how it calls back, by which it is answered for, and goes with the
/// status it is told to: or once its directory is gone, where its test ended without a word.
pub const STANDS: &str = r#"
rm -f gone; echo $$ > pid
echo "worker up"
printf %s "$HMZ_FLOW_CALLBACK" > said; mv said cb
while test ! -e gone; do test -d "$PWD" || exit 9; sleep 0.02; done
exit "$(cat gone)"
"#;

/// Waits until somebody waits on a clock for just so long.
pub async fn waited(clock: &FakeClock, seconds: u64) {
    let lasting = Duration::from_secs(seconds);
    until("the clock is waited on", || clock.is_waited(lasting)).await;
}

/// Has a wait of just so long on a clock run out, once somebody waits it.
pub async fn runs_out(clock: &FakeClock, seconds: u64) {
    waited(clock, seconds).await;
    clock.passes(Duration::from_secs(seconds + 1));
}

pub struct Bench {
    pub home: TempDir,
    pub clock: Arc<FakeClock>,
    pub agent: Arc<FakeAgent>,
    /// What each session was opened with.
    pub openings: Arc<Mutex<Vec<Opening>>>,
    /// How each agent was to be driven.
    pub driven: Arc<Mutex<Vec<Driving>>>,
    pub opened: Arc<Opened>,
    pub envs: Arc<Envs>,
    pub kept: Arc<Kept>,
    pub installed: Arc<Installed>,
    pub person: Arc<FakeOutworlder>,
    pub told: Arc<Heard>,
    pub launch: Launch,
    pub controller: Option<Arc<dyn Controller>>,
    /// What opens its agents instead of `agent`.
    pub agents: Option<Arc<dyn Agents>>,
    pub workers: Arc<Workers>,
    /// What starts its workers on this machine.
    pub nearby: Nearby,
    /// Where its record is made instead of in `kept`.
    pub records: Option<Arc<dyn Records>>,
}

/// What a flow declares, said short: what a spec needs besides is as little as it can be.
pub fn spec(said: Value) -> FlowSpec {
    let mut whole = json!({
        "ref": "local/top:FLOW", "name": "top", "description": "", "hidden": false,
        "resumable": false, "at": "", "params": {}, "agents": [], "envs": [], "pools": [],
    });
    let Value::Object(said) = said else {
        panic!("a spec is an object")
    };
    for (key, value) in said {
        whole[key] = value;
    }
    serde_json::from_value(whole).unwrap()
}

/// An agent role, said short.
pub fn agent(name: &str, more: Value) -> Value {
    let whole = json!({
        "name": name, "required": true, "multiple": false, "outworlder": false,
        "capabilities": [], "skills": [], "tools": [],
        "permission": {"preset": "workspace-write", "network": true, "granular": []},
    });
    over(whole, more)
}

pub fn env(name: &str, capabilities: &[&str], more: Value) -> Value {
    let whole = json!({
        "name": name, "required": true, "local": false, "capabilities": capabilities,
    });
    over(whole, more)
}

pub fn over(mut whole: Value, more: Value) -> Value {
    if let Value::Object(more) = more {
        for (key, value) in more {
            whole[key] = value;
        }
    }
    whole
}

impl Bench {
    pub fn new(said: Value) -> Self {
        Self::with(said, FakeAgent::new("Fake1", []))
    }

    pub fn with(said: Value, agent: Arc<FakeAgent>) -> Self {
        // Under the cache of whoever runs it, whose path is short enough for a socket's.
        let home = tempfile::Builder::new().prefix("hf").tempdir().unwrap();
        for one in ["flow", "work", "epics", "there"] {
            std::fs::create_dir(home.path().join(one)).unwrap();
        }
        ensure_own_dir(&home.path().join("m")).unwrap();
        let spec = spec(said);
        let agents = spec.agents.iter().filter(|one| !one.outworlder);
        let agents = agents.map(|one| (one.name.clone(), vec!["fake/model".to_owned()]));
        let flow = Found {
            named: "top".to_owned(),
            at: home.path().join("flow"),
            entry: "FLOW".to_owned(),
            format: "1".to_owned(),
            exec: Some(["/bin/sh", "-c", STANDS].map(str::to_owned).into()),
            ..Found::default()
        };
        let envs = spec.envs.iter().filter(|one| one.required && !one.local);
        let envs = envs.map(|one| (one.name.clone(), one.name.clone()));
        let pools = spec.pools.iter();
        let envs = envs.chain(pools.map(|one| (one.name.clone(), one.name.clone())));
        let launch = Launch {
            workspace: home.path().join("work"),
            flow,
            task: "do it".to_owned(),
            attempt: "attempt-1".to_owned(),
            params: Map::new(),
            agents: agents.collect(),
            envs: envs.collect(),
            flow_env: None,
            budget: Budget::default(),
            strictly_capped: false,
            profile_flow: false,
            profile_environment: false,
            backup: Vec::new(),
            resume: None,
            admitted: Admitted::default(),
            spec,
        };
        let nearby = Nearby::default();
        Self {
            clock: FakeClock::new(false),
            agent,
            openings: Arc::default(),
            driven: Arc::default(),
            opened: Arc::default(),
            envs: Envs::under(home.path()),
            kept: Kept::under(home.path().join("epics")),
            installed: Arc::default(),
            person: Arc::default(),
            told: Arc::default(),
            launch,
            controller: None,
            agents: None,
            workers: Arc::new(Workers::through(Arc::new(nearby.clone()))),
            nearby,
            records: None,
            home,
        }
    }

    /// The same, its workers started without the controller, each on a socket of its own: as those of
    /// a daemon are, which only asks what flows declare.
    pub fn on_sockets(mut self) -> Self {
        self.workers = Arc::default();
        self
    }

    /// The process of the worker.
    pub fn worker(&self) -> i32 {
        let pid = std::fs::read_to_string(self.launch.flow.at.join("pid")).unwrap();
        pid.trim().parse().unwrap()
    }

    /// Whether the process of the worker is there.
    pub fn is_up(&self) -> bool {
        runs(self.worker())
    }

    pub fn places(&self) -> Places {
        let under = |name: &str| self.home.path().join(name);
        Places {
            config: under("config"),
            data: under("data"),
            state: under("state"),
            cache: under("cache"),
            machine: under("m"),
        }
    }

    pub fn engine(&self) -> Epics {
        Epics {
            places: self.places(),
            parts: Parts {
                agents: match &self.agents {
                    Some(agents) => agents.clone(),
                    None => Arc::new(Opens(
                        self.agent.clone(),
                        self.openings.clone(),
                        self.driven.clone(),
                        self.opened.clone(),
                    )),
                },
                envs: self.envs.clone(),
                records: match &self.records {
                    Some(records) => records.clone(),
                    None => self.kept.clone(),
                },
                clock: self.clock.clone(),
            },
            flows: self.installed.clone(),
            controller: self.controller.clone(),
            workers: self.workers.clone(),
        }
    }

    pub async fn loads(&self) -> Result<Arc<dyn Running>, Failure> {
        Ok(self.flowing().await?)
    }

    pub async fn flowing(&self) -> Result<Arc<Flowing>, Failure> {
        let engine = self.engine();
        let mut launch = self.launch.clone();
        if launch.admitted.budgets[0].is_null() {
            let said = launch.budget.to_json();
            launch.admitted.cap.budget = launch.budget;
            launch.admitted.budgets = [said.clone(), said];
        }
        engine.loads(launch, self.person.clone()).await
    }

    /// The record of the epic last run.
    pub fn record(&self) -> Arc<FakeRecord> {
        lock(&self.kept.made).last().expect("one was made").clone()
    }

    /// Runs the epic, its flow being what is given here.
    pub async fn runs<Fut>(&self, flow: impl FnOnce(Wire) -> Fut) -> Result<Outcome, Failure>
    where
        Fut: Future<Output = Said>,
    {
        self.runs_with(Wire::default(), flow).await
    }

    pub async fn runs_with<Fut>(
        &self,
        wire: Wire,
        flow: impl FnOnce(Wire) -> Fut,
    ) -> Result<Outcome, Failure>
    where
        Fut: Future<Output = Said>,
    {
        let running = self.loads().await?;
        self.drives(running, wire, flow).await
    }

    pub async fn drives<Fut>(
        &self,
        running: Arc<dyn Running>,
        wire: Wire,
        flow: impl FnOnce(Wire) -> Fut,
    ) -> Result<Outcome, Failure>
    where
        Fut: Future<Output = Said>,
    {
        let ran = running.run(self.told.clone());
        let works = wire.works(self.launch.flow.at.clone(), flow);
        let both = async { tokio::join!(ran, works).0 };
        let ran = tokio::time::timeout(Duration::from_secs(60), both).await;
        ran.expect("the epic ended")
    }

    /// Waits until somebody waits on the clock for just so long, which a clock moved on before
    /// that would leave waiting.
    pub async fn is_waited(&self, seconds: u64) {
        waited(&self.clock, seconds).await;
    }

    /// Has a wait of just so long run out, once somebody waits it.
    pub async fn runs_out(&self, seconds: u64) {
        runs_out(&self.clock, seconds).await;
    }

    /// Has the clock move on by a while.
    pub async fn passes(&self, seconds: u64) {
        tokio::time::sleep(Duration::from_millis(100)).await;
        self.clock.passes(Duration::from_secs(seconds));
    }
}

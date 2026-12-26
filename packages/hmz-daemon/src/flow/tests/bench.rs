//! An epic whose worker is this test: a process that only hands over how it calls back, and a
//! client that speaks the wire in its place.

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use hmz_wire::Fault;
use hmz_wire::flow::FlowSpec;
use serde_json::{Map, Value, json};
use tempfile::TempDir;
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::net::UnixStream;
use tokio::sync::{Notify, oneshot};

use super::doubles::{Envs, Installed, Kept, Opens};
use crate::flow::Epics;
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::agent::Opening;
use crate::seam::fake::{FakeAgent, FakeClock, FakeOutworlder, FakeRecord, Heard};
use crate::seam::flow::{Engine, Found, Launch};
use crate::seam::money::Budget;
use crate::seam::reach::{Clock, Controller, Parts};
use crate::seam::run::{Outcome, Running};
use crate::session::lock;

/// Hands over how it calls back, and goes with the status it is told to: or once its directory
/// is gone, where its test ended without a word.
const STANDS: &str = r#"
rm -f gone; echo $$ > pid
printf %s "$HMZ_FLOW_CALLBACK" > said; mv said cb
echo "worker up"
while test ! -e gone; do test -d "$PWD" || exit 9; sleep 0.02; done
exit "$(cat gone)"
"#;

pub type Said = Result<Value, Fault>;
type Answers = Box<dyn Fn(Value) -> Said + Send + Sync>;

pub struct Bench {
    pub home: TempDir,
    pub clock: Arc<FakeClock>,
    pub agent: Arc<FakeAgent>,
    /// What each session was opened with.
    pub openings: Arc<Mutex<Vec<Opening>>>,
    pub envs: Arc<Envs>,
    pub kept: Arc<Kept>,
    pub installed: Arc<Installed>,
    pub person: Arc<FakeOutworlder>,
    pub told: Arc<Heard>,
    pub launch: Launch,
    pub controller: Option<Arc<dyn Controller>>,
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

fn over(mut whole: Value, more: Value) -> Value {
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
        for one in ["flow", "work", "m", "epics", "there"] {
            std::fs::create_dir(home.path().join(one)).unwrap();
        }
        let spec = spec(said);
        let agents = spec.agents.iter().filter(|one| !one.outworlder);
        let agents = agents.map(|one| (one.name.clone(), vec!["fake/model".to_owned()]));
        let flow = Found {
            named: "top".to_owned(),
            at: home.path().join("flow"),
            entry: "FLOW".to_owned(),
            format: "1".to_owned(),
            exec: Some(["/bin/sh", "-c", STANDS].map(str::to_owned).into()),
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
            spec,
        };
        Self {
            clock: FakeClock::new(false),
            agent,
            openings: Arc::default(),
            envs: Envs::under(home.path()),
            kept: Kept::under(home.path().join("epics")),
            installed: Arc::default(),
            person: Arc::default(),
            told: Arc::default(),
            launch,
            controller: None,
            home,
        }
    }

    /// Whether the process of the worker is there.
    pub fn is_up(&self) -> bool {
        let pid = std::fs::read_to_string(self.launch.flow.at.join("pid")).unwrap();
        Path::new("/proc").join(pid.trim()).exists()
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
                agents: Arc::new(Opens(self.agent.clone(), self.openings.clone())),
                envs: self.envs.clone(),
                records: self.kept.clone(),
                clock: self.clock.clone(),
            },
            flows: self.installed.clone(),
            controller: self.controller.clone(),
        }
    }

    pub async fn loads(&self) -> Result<Arc<dyn Running>, Failure> {
        let engine = self.engine();
        engine.load(self.launch.clone(), self.person.clone()).await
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

    /// Has the clock move on by a while, once what waits on it does.
    pub async fn passes(&self, seconds: u64) {
        tokio::time::sleep(Duration::from_millis(100)).await;
        self.clock.passes(Duration::from_secs(seconds));
    }

    pub fn now(&self) -> std::time::Instant {
        self.clock.now()
    }
}

/// The worker's end of the wire.
#[derive(Clone, Default)]
pub struct Wire(Arc<End>);

#[derive(Default)]
struct End {
    /// The token and the socket.
    at: Mutex<(String, PathBuf)>,
    /// What `flow.run` said.
    pub run: Mutex<Value>,
    answers: Mutex<HashMap<String, Answers>>,
    /// Every call taken but `flow.run`, by its method.
    taken: Mutex<Vec<(String, Value)>>,
    moved: Notify,
    counted: std::sync::atomic::AtomicU64,
    /// What the first `worker.take` says it speaks, or "" for the contract's own.
    pub protocol: Mutex<String>,
}

/// One connection.
pub struct Line {
    from: BufReader<tokio::net::unix::OwnedReadHalf>,
    to: tokio::net::unix::OwnedWriteHalf,
}

impl Line {
    pub async fn says(&mut self, line: &str) -> std::io::Result<()> {
        self.to.write_all(format!("{line}\n").as_bytes()).await
    }

    /// The next line, or None where the connection closed.
    pub async fn hears(&mut self) -> Option<Value> {
        let mut line = String::new();
        let read = self.from.read_line(&mut line).await.unwrap_or(0);
        (read > 0).then(|| serde_json::from_str(&line).unwrap())
    }

    pub async fn asks(&mut self, id: &str, method: &str, params: Value) -> Said {
        let call = json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params});
        let gone = || Fault::new(0, "the connection closed");
        self.says(&call.to_string()).await.map_err(|_| gone())?;
        let mut said = self.hears().await.ok_or_else(gone)?;
        assert_eq!(said["id"], json!(id), "{said}");
        if let Some(why) = said.get("error") {
            return Err(Fault {
                code: why["code"].as_i64().unwrap(),
                message: why["message"].as_str().unwrap().to_owned(),
                data: why.get("data").cloned(),
            });
        }
        Ok(said["result"].take())
    }
}

impl Wire {
    /// One of a worker that started already.
    pub fn reaches(token: &str, socket: &str) -> Self {
        let wire = Self::default();
        *lock(&wire.0.at) = (token.to_owned(), PathBuf::from(socket));
        wire
    }

    /// Answers every call of one method that is not `flow.run`.
    pub fn answers(
        self,
        method: &str,
        with: impl Fn(Value) -> Said + Send + Sync + 'static,
    ) -> Self {
        lock(&self.0.answers).insert(method.to_owned(), Box::new(with));
        self
    }

    pub fn speaks(self, protocol: &str) -> Self {
        protocol.clone_into(&mut lock(&self.0.protocol));
        self
    }

    pub fn run(&self) -> Value {
        lock(&self.0.run).clone()
    }

    pub fn socket(&self) -> PathBuf {
        lock(&self.0.at).1.clone()
    }

    /// What was taken of one method.
    pub fn taken(&self, method: &str) -> Vec<Value> {
        let taken = lock(&self.0.taken);
        let taken = taken.iter().filter(|one| one.0 == method);
        taken.map(|one| one.1.clone()).collect()
    }

    /// Waits until something of a method was taken, and answers the first.
    pub async fn takes(&self, method: &str) -> Value {
        loop {
            let moved = self.0.moved.notified();
            if let Some(one) = self.taken(method).first() {
                return one.clone();
            }
            moved.await;
        }
    }

    pub async fn connects(&self, token: Option<&str>) -> Line {
        self.reached(token).await.unwrap()
    }

    /// Connects, where the daemon still listens.
    async fn reached(&self, token: Option<&str>) -> std::io::Result<Line> {
        let (own, at) = lock(&self.0.at).clone();
        let (from, to) = UnixStream::connect(at).await?.into_split();
        let mut line = Line {
            from: BufReader::new(from),
            to,
        };
        let token = token.unwrap_or(&own);
        let hello = json!({
            "jsonrpc": "2.0", "method": "callback.hello", "params": {"token": token},
        });
        line.says(&hello.to_string()).await?;
        Ok(line)
    }

    pub fn id(&self) -> String {
        let one = &self.0.counted;
        format!(
            "w{}",
            one.fetch_add(1, std::sync::atomic::Ordering::Relaxed) + 1
        )
    }

    pub async fn call(&self, method: &str, params: Value) -> Said {
        self.calls(&self.id(), method, params).await
    }

    /// Makes a call under an id, on a connection of its own.
    pub async fn calls(&self, id: &str, method: &str, params: Value) -> Said {
        let line = self.reached(None).await;
        let mut line = line.map_err(|_| Fault::new(0, "the connection closed"))?;
        line.asks(id, method, params).await
    }

    /// Gives up a call by its id.
    pub async fn cancels(&self, id: &str) {
        let mut line = self.connects(None).await;
        let said = json!({"jsonrpc": "2.0", "method": "rpc.cancel", "params": {"id": id}});
        line.says(&said.to_string()).await.unwrap();
    }

    /// Begins the epic's top call as the real worker does: with what `flow.run` handed it.
    pub async fn begins(&self, spec: &FlowSpec) -> Said {
        let run = self.run();
        let mut said = json!({
            "parent": run["call"], "flow": spec, "task": run["task"], "digest": "top",
            "agents": run["agents"], "envs": run["envs"], "pools": run["pools"],
            "default_env": run["default_env"],
        });
        if let Some(at) = run.get("flow_env") {
            said["flow_env"] = at.clone();
        }
        self.call("call.begin", said).await
    }

    pub async fn ends(&self, call: &Value, ok: bool) -> Said {
        let id = call.get("call").unwrap_or(call);
        self.call("call.end", json!({"call": id, "ok": ok})).await
    }

    /// Opens a session of an agent, and answers its id.
    pub async fn opens(&self, agent: &Value) -> Result<Value, Fault> {
        let said = self.call("session.open", json!({"agent": agent})).await?;
        Ok(said["session"].clone())
    }

    /// Takes a turn of a session, in the default environment of a call.
    pub async fn turns(
        &self,
        call: &Value,
        (agent, session): (&Value, &Value),
        more: Value,
    ) -> Said {
        let whole = json!({
            "agent": agent, "session": session, "prompt": "p",
            "default_env": call["default_env"]["env"],
        });
        self.call("agent.run", over(whole, more)).await
    }

    /// Works for one question, with a flow that is never run.
    pub async fn serves(&self, at: &Path) {
        let never = |_| async { panic!("no flow is run") };
        self.works(at.to_owned(), never).await;
    }

    async fn works<Fut>(&self, at: PathBuf, flow: impl FnOnce(Self) -> Fut)
    where
        Fut: Future<Output = Said>,
    {
        let said = loop {
            if let Ok(said) = std::fs::read_to_string(at.join("cb")) {
                break said;
            }
            tokio::time::sleep(Duration::from_millis(5)).await;
        };
        let _ = std::fs::remove_file(at.join("cb"));
        let (token, socket) = said.split_once(':').unwrap();
        *lock(&self.0.at) = (token.to_owned(), PathBuf::from(socket));
        let (runs, run) = oneshot::channel();
        let (cancels, cancelled) = oneshot::channel::<()>();
        let me = self.clone();
        let taking = tokio::spawn(async move { me.takes_all(runs, cancels).await });
        if let Ok(id) = run.await {
            let done = tokio::select! {
                biased;
                _ = cancelled => Err(Fault::cancelled()),
                done = flow(self.clone()) => done,
            };
            self.done(&id, done).await;
        }
        let status = taking.await.unwrap();
        std::fs::write(at.join("said"), status).unwrap();
        std::fs::rename(at.join("said"), at.join("gone")).unwrap();
    }

    async fn done(&self, id: &Value, done: Said) {
        let mut said = json!({"id": id});
        match done {
            Ok(result) => said["result"] = result,
            Err(why) => said["error"] = why.to_json(),
        }
        let _ = self.call("worker.done", said).await;
    }

    /// Takes calls until told to stop, and answers the status to go with.
    async fn takes_all(
        &self,
        runs: oneshot::Sender<Value>,
        cancels: oneshot::Sender<()>,
    ) -> &'static str {
        let (mut runs, mut cancels) = (Some(runs), Some(cancels));
        let mut line = self.connects(None).await;
        let mut running = Value::Null;
        let mut unanswered: Vec<Value> = Vec::new();
        let protocol = lock(&self.0.protocol).clone();
        let protocol = Some(protocol).filter(|one| !one.is_empty());
        let mut said = json!({"protocol": protocol.as_deref().unwrap_or("1"), "wait": 25});
        loop {
            let Ok(taken) = line.asks(&self.id(), "worker.take", said).await else {
                return "3";
            };
            said = json!({"protocol": "1", "wait": 25});
            for call in taken["calls"].as_array().unwrap() {
                let (method, params) = (call["method"].as_str().unwrap(), &call["params"]);
                if method == "flow.run" {
                    *lock(&self.0.run) = params.clone();
                    running = call["id"].clone();
                    if let Some(runs) = runs.take() {
                        let _ = runs.send(running.clone());
                    }
                    continue;
                }
                lock(&self.0.taken).push((method.to_owned(), params.clone()));
                self.0.moved.notify_waiters();
                if method == "rpc.cancel" && params["id"] == running {
                    cancels.take().map(|one| one.send(()));
                }
                if method == "rpc.cancel" && unanswered.contains(&params["id"]) {
                    self.done(&params["id"], Err(Fault::cancelled())).await;
                }
                if call.get("id").is_none() {
                    continue;
                }
                let answer = lock(&self.0.answers)
                    .get(method)
                    .map(|one| one(params.clone()));
                let answer = answer.or_else(|| {
                    let params = &params["params"];
                    (method == "flow.params").then(|| Ok(json!({"params": params})))
                });
                match answer {
                    Some(answer) => self.done(&call["id"], answer).await,
                    None => unanswered.push(call["id"].clone()),
                }
            }
            if taken["stop"] == true {
                return "0";
            }
        }
    }
}

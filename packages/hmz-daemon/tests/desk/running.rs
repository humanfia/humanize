//! A run that holds what a test gives it, driven by a host of its own, and frontends of it.

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use async_trait::async_trait;
use hmz_daemon::host::{Board, Host, answered};
use hmz_daemon::places::Places;
use hmz_daemon::seam::Failure;
use hmz_daemon::seam::agent::{
    AgentDriver, AgentSession, Answer, Confined, Opened, Said, TurnRequest,
};
use hmz_daemon::seam::env::{EnvDriver, Placement};
use hmz_daemon::seam::money::{Usage, UsageSink};
use hmz_daemon::seam::run::{
    ChatSpec, Chatting, Derived, EpicSpec, HeldEnv, LiveCall, Outcome, Outworlder, Person, Running,
    Runs, Told, rooted,
};
use hmz_daemon::wire::harness::{Kept, NativeCommand};
use serde_json::{Map, Value, json};
use tokio_util::sync::CancellationToken;

use crate::common::contract;
use crate::machine::Machine;

/// How long anything here is waited for.
const PATIENCE: Duration = Duration::from_secs(20);

/// A run that does nothing but hold its environments.
#[derive(Default)]
pub struct Doing {
    held: Mutex<Vec<(HeldEnv, Arc<Machine>)>>,
    told: Mutex<Option<Arc<dyn Told>>>,
    ended: CancellationToken,
}

impl Doing {
    pub fn machine(&self, n: usize) -> Arc<Machine> {
        self.held.lock().unwrap()[n].1.clone()
    }

    pub fn holds(&self, role: &str, chain: &str, parent: Option<&str>, machine: Machine) {
        let machine = Arc::new(machine);
        let mut held = self.held.lock().unwrap();
        let env = HeldEnv {
            id: format!("e{}", held.len()),
            role: role.to_owned(),
            driver: machine.clone(),
            derived: Derived {
                chain: chain.to_owned(),
                parent: parent.map(str::to_owned),
                declared: ["GitEnvMixin".to_owned()].into(),
            },
        };
        held.push((env, machine));
        drop(held);
        self.changed();
    }

    /// Gives an environment held to another role too.
    pub fn shares(&self, n: usize, role: &str) {
        let mut held = self.held.lock().unwrap();
        let mut one = held[n].clone();
        one.0.role = role.to_owned();
        held.push(one);
        drop(held);
        self.changed();
    }

    pub fn named(&self, n: usize, role: &str) {
        self.held.lock().unwrap()[n].0.role = role.to_owned();
        self.changed();
    }

    pub fn drops(&self, n: usize) {
        self.held.lock().unwrap().remove(n);
        self.changed();
    }

    fn changed(&self) {
        if let Some(told) = self.told() {
            told.changed();
        }
    }

    fn told(&self) -> Option<Arc<dyn Told>> {
        self.told.lock().unwrap().clone()
    }

    pub fn ends(&self) {
        self.ended.cancel();
    }

    /// Opens a session that works where a machine is.
    pub fn opens(&self, role: &str, machine: &Machine) -> Arc<dyn AgentSession> {
        let session: Arc<dyn AgentSession> = Arc::new(Idle(Mutex::new(machine.placement())));
        let about = Opened {
            role: role.to_owned(),
            agent: role.to_owned(),
            placement: Some(machine.placement()),
            ..Opened::default()
        };
        self.told().unwrap().opened(&session, &about);
        session
    }

    /// Waits until a session's next turn may begin.
    pub async fn may_begin(&self, session: &Arc<dyn AgentSession>) {
        let told = self.told().unwrap();
        told.may_begin(session, true).await;
    }

    /// Has a session begin a turn, or end one.
    pub fn says(&self, session: &Arc<dyn AgentSession>, kind: &str) {
        let said = Said {
            kind: kind.to_owned(),
            ..Said::default()
        };
        self.told().unwrap().said(session, &said);
    }
}

#[async_trait]
impl Running for Doing {
    fn kind(&self) -> &'static str {
        "flow"
    }
    fn flow(&self) -> &str {
        ""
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
        let held = self.held.lock().unwrap();
        held.iter().map(|one| one.0.clone()).collect()
    }
    fn roots(&self) -> Vec<(String, Arc<dyn EnvDriver>)> {
        rooted(self.envs())
    }
    fn calls(&self) -> Vec<LiveCall> {
        Vec::new()
    }
    fn board(&self) -> Option<Arc<Board>> {
        None
    }
    async fn run(self: Arc<Self>, told: Arc<dyn Told>) -> Result<Outcome, Failure> {
        told.changed();
        *self.told.lock().unwrap() = Some(told);
        self.ended.cancelled().await;
        *self.told.lock().unwrap() = None;
        Ok(Outcome::Done(Value::Null))
    }
    fn stop(&self) {
        self.ends();
    }
    fn force(&self) {
        self.stop();
    }
}

struct Makes(Arc<Doing>);

#[async_trait]
impl Runs for Makes {
    fn chat(&self, _: ChatSpec, _: Arc<dyn Person>) -> Result<Arc<dyn Chatting>, Failure> {
        unreachable!("no chat is started here")
    }
    async fn epic(&self, _: EpicSpec, _: Arc<dyn Outworlder>) -> Result<Arc<dyn Running>, Failure> {
        Ok(self.0.clone())
    }
}

/// A session that takes no turn, where it works now.
struct Idle(Mutex<Placement>);

#[async_trait]
impl AgentSession for Idle {
    fn id(&self) -> Option<String> {
        None
    }
    fn usage(&self) -> Usage {
        Usage::default()
    }
    async fn turn(&self, _: TurnRequest, _: Arc<dyn UsageSink>) -> Result<Answer, Failure> {
        unreachable!("it takes no turn")
    }
    async fn steer(&self, _: &str, _: bool) -> Result<(), Failure> {
        Ok(())
    }
    async fn interject(&self, text: &str) -> Result<(), Failure> {
        self.steer(text, true).await
    }
    async fn keep(&self, _: &Path) -> Result<Kept, Failure> {
        unreachable!("it is not kept")
    }
    async fn relocate(&self, placement: Placement) -> Result<bool, Failure> {
        *self.0.lock().unwrap() = placement;
        Ok(false)
    }
    fn placement(&self) -> Option<Placement> {
        Some(self.0.lock().unwrap().clone())
    }
    async fn natives(&self) -> Result<Vec<NativeCommand>, Failure> {
        Ok(Vec::new())
    }
    fn runs_at(&self) -> (String, String) {
        Default::default()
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
    fn interrupt(&self) {}
    async fn rests(&self) {}
    async fn close(&self) {}
}

/// One frontend of a host.
pub struct Client {
    pub host: Arc<Host>,
    client: String,
    heard: Arc<Mutex<Vec<Value>>>,
    /// All each terminal was said to print.
    drew: Arc<Mutex<HashMap<String, Vec<u8>>>>,
}

/// A host whose run holds one environment, as the role `repo`, with alice attached.
pub async fn going(machine: Machine) -> (Arc<Doing>, Client) {
    let doing = Arc::new(Doing::default());
    doing.holds("repo", "", None, machine);
    let alice = hosting(doing.clone());
    let started = alice
        .asked("start", json!({"flow": "ralph", "task": "fix it"}))
        .await;
    assert_eq!(started["ok"], true, "{started}");
    alice.envs(|envs| !envs.is_empty()).await;
    let told = async {
        while doing.told().is_none() {
            tokio::time::sleep(Duration::from_millis(5)).await;
        }
    };
    let told = tokio::time::timeout(PATIENCE, told).await;
    told.expect("the run is told whom to tell");
    (doing, alice)
}

/// A host of a run not started yet, with alice attached.
pub fn hosting(doing: Arc<Doing>) -> Client {
    let nowhere = || PathBuf::from("/nonexistent");
    let places = Places {
        config: nowhere(),
        data: nowhere(),
        state: nowhere(),
        cache: nowhere(),
        machine: nowhere(),
    };
    let host = Host::new(places, "/nonexistent", "", Arc::new(Makes(doing)));
    Client::of(host, "alice")
}

impl Client {
    fn of(host: Arc<Host>, name: &str) -> Self {
        let heard: Arc<Mutex<Vec<Value>>> = Arc::default();
        let drew: Arc<Mutex<HashMap<String, Vec<u8>>>> = Arc::default();
        let (hears, draws) = (heard.clone(), drew.clone());
        let hears = Arc::new(move |message: Value| {
            if message["type"] == "term" {
                let term = message["term"].as_str().unwrap().to_owned();
                let data = crate::bytes(&message["data"]);
                draws.lock().unwrap().entry(term).or_default().extend(data);
            }
            hears.lock().unwrap().push(message);
        });
        let client = host.attach(name, "sdk", hears, true, None).unwrap();
        Self {
            host,
            client,
            heard,
            drew,
        }
    }

    /// Another frontend of the same host.
    pub fn beside(&self, name: &str) -> Self {
        Self::of(self.host.clone(), name)
    }

    pub fn leaves(&self) {
        self.host.detach(&self.client);
    }

    pub fn falls_behind(&self) {
        self.host.falls_behind(&self.client);
    }

    /// The id of the first environment listed.
    pub fn env(&self) -> String {
        let heard = self.heard();
        let envs = heard.iter().rfind(|one| one["type"] == "envs").unwrap();
        envs["envs"][0]["id"].as_str().unwrap().to_owned()
    }

    /// Params about that environment.
    pub fn here(&self, mut said: Value) -> Value {
        said["env"] = json!(self.env());
        said
    }

    /// Asks as the runner's link does, and answers what it carries back.
    pub async fn asked(&self, method: &str, mut said: Value) -> Value {
        said["do"] = json!(method);
        let Value::Object(said) = said else {
            unreachable!()
        };
        let mut answer = answered(self.host.asked(&self.client, said).await);
        if method.starts_with("env.") {
            held_to(method, &mut answer);
        }
        answer
    }

    /// What a request that is done answers.
    pub async fn does(&self, method: &str, said: Value) -> Value {
        let mut answer = self.asked(method, said).await;
        assert_eq!(answer["ok"], true, "{method}: {answer}");
        answer.as_object_mut().unwrap().shift_remove("ok");
        answer
    }

    /// The same, of the first environment.
    pub async fn asks(&self, method: &str, said: Value) -> Value {
        self.does(method, self.here(said)).await
    }

    /// Why a request is not done.
    pub async fn no(&self, method: &str, said: Value) -> String {
        let answer = self.asked(method, said).await;
        assert_eq!(answer["ok"], false, "{method}: {answer}");
        assert!(answer.get("data").is_none(), "{answer}");
        assert_eq!(answer.get("code").unwrap_or(&json!(409)), 409, "{answer}");
        answer["why"].as_str().unwrap().to_owned()
    }

    /// The same, of the first environment.
    pub async fn refused(&self, method: &str, said: Value) -> String {
        self.no(method, self.here(said)).await
    }

    /// Asks one `hosts.env.*` of the host.
    pub async fn outside(&self, does: &str, mut said: Value) -> Value {
        let method = format!("hosts.env.{does}");
        said["do"] = json!(method);
        let Value::Object(said) = said else {
            unreachable!()
        };
        let mut answer = answered(self.host.env(said).await);
        held_to(&method, &mut answer);
        answer
    }

    /// Every message so far, each held to the contract.
    pub fn heard(&self) -> Vec<Value> {
        self.heard.lock().unwrap().clone()
    }

    /// The first message that is what is wanted, once there is one.
    pub async fn told(&self, is_it: impl Fn(&Value) -> bool) -> Value {
        self.until(|heard| heard.iter().find(|one| is_it(one)).cloned())
            .await
    }

    /// The environments last listed, once they are as wanted.
    pub async fn envs(&self, are_they: impl Fn(&[Value]) -> bool) -> Vec<Value> {
        self.until(|heard| {
            let said = heard.iter().rfind(|one| one["type"] == "envs")?;
            let envs = said["envs"].as_array().unwrap();
            are_they(envs).then(|| envs.clone())
        })
        .await
    }

    /// All a terminal was said to print.
    pub fn drew(&self, term: &Value) -> Vec<u8> {
        let drew = self.drew.lock().unwrap();
        drew.get(term.as_str().unwrap())
            .cloned()
            .unwrap_or_default()
    }

    pub async fn drawn(&self, term: &Value, is_it: impl Fn(&[u8]) -> bool) {
        self.until(|_| is_it(&self.drew(term)).then_some(())).await;
    }

    async fn until<T>(&self, found: impl Fn(&[Value]) -> Option<T>) -> T {
        let waited = async {
            loop {
                let heard = self.heard();
                if let Some(found) = found(&heard) {
                    return found;
                }
                tokio::time::sleep(Duration::from_millis(5)).await;
            }
        };
        let found = tokio::time::timeout(PATIENCE, waited).await;
        found.unwrap_or_else(|_| {
            let heard = self.heard();
            let last = &heard[heard.len().saturating_sub(5)..];
            panic!(
                "it never came; last: {}",
                json!(last)
                    .to_string()
                    .chars()
                    .take(3000)
                    .collect::<String>()
            )
        })
    }
}

impl Drop for Client {
    fn drop(&mut self) {
        for message in self.heard() {
            if std::thread::panicking() {
                return;
            }
            let params = json!({"sub": "s1", "message": message});
            contract::told(&json!({"method": "epic.event", "params": params}));
        }
    }
}

/// Holds an answer to what the contract states of its method.
fn held_to(method: &str, answer: &mut Value) {
    let said = if answer["ok"] == true {
        let mut result = answer.clone();
        result.as_object_mut().unwrap().shift_remove("ok");
        json!({ "result": result })
    } else {
        let code = answer.get("code").cloned().unwrap_or(json!(409));
        json!({"error": {"code": code, "message": answer["why"]}})
    };
    contract::answered(method, &said);
}

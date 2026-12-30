//! The worker's end of the wire, spoken by a test.

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use crate::wire::Fault;
use crate::wire::flow::FlowSpec;
use serde_json::{Value, json};
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::net::UnixStream;
use tokio::sync::{Notify, oneshot};

use super::bench::over;
use crate::session::lock;

pub type Said = Result<Value, Fault>;
type Answers = Box<dyn Fn(Value) -> Said + Send + Sync>;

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
    /// The id and the params of each of them that nothing here answers.
    unanswered: Mutex<Vec<(Value, Value)>>,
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

fn greets(token: &str) -> String {
    json!({"jsonrpc": "2.0", "method": "callback.hello", "params": {"token": token}}).to_string()
}

impl Wire {
    /// One of a worker that started already.
    pub fn reaches(token: &str, socket: &str) -> Self {
        let wire = Self::default();
        *lock(&wire.0.at) = (token.to_owned(), PathBuf::from(socket));
        wire
    }

    /// Answers every call of one method that is not `flow.run`. What it answers to one that
    /// takes no answer goes nowhere.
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

    /// Answers a call taken long ago, the one whose params are these.
    pub async fn settles(&self, is: impl Fn(&Value) -> bool, said: Said) {
        let found = lock(&self.0.unanswered)
            .iter()
            .find(|one| is(&one.1))
            .map(|one| one.0.clone());
        self.done(&found.expect("it was taken"), said).await;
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
        line.says(&greets(token.unwrap_or(&own))).await?;
        Ok(line)
    }

    /// The first line of a connection.
    pub fn hello(&self) -> String {
        greets(&lock(&self.0.at).0)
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

    pub async fn works<Fut>(&self, at: PathBuf, flow: impl FnOnce(Self) -> Fut)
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
                let held = |id: &Value| lock(&self.0.unanswered).iter().any(|one| one.0 == *id);
                if method == "rpc.cancel" && held(&params["id"]) {
                    self.done(&params["id"], Err(Fault::cancelled())).await;
                }
                let answer = lock(&self.0.answers)
                    .get(method)
                    .map(|one| one(params.clone()));
                if call.get("id").is_none() {
                    continue;
                }
                let answer = answer.or_else(|| {
                    let params = &params["params"];
                    (method == "flow.params").then(|| Ok(json!({"params": params})))
                });
                match answer {
                    Some(answer) => self.done(&call["id"], answer).await,
                    None => {
                        let one = (call["id"].clone(), params.clone());
                        lock(&self.0.unanswered).push(one);
                    }
                }
            }
            if taken["stop"] == true {
                return "0";
            }
        }
    }
}

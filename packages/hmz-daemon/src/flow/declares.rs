//! What a flow declares, and its params as its own model writes them, asked of a worker started
//! for the question.

use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::Duration;

use async_trait::async_trait;
use hmz_wire::Fault;
use hmz_wire::flow::{
    DriverGetParams, ErrorKind, FlowDescribeParams, FlowParamsParams, FlowParamsResult,
    FlowResolveParams, FlowSpec, RequestId, WorkerCall, method,
};
use serde::de::DeserializeOwned;
use serde_json::{Map, Value};
use tokio::sync::oneshot;

use super::checked::Loads;
use super::failing::{answered, failure, fault};
use super::ready::{Hands, Kept, Printed, Ready};
use super::resolving::Installed;
use super::rpc::{read, written};
use super::talk::{Dispatch, Speaker, Talk};
use super::worker::{DRAINING, Worker, unstarted};
use super::workers::{Workers, over};
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::flow::{Both, Declares, Flows, Found};
use crate::seam::reach::Clock;

/// How long a worker is given to answer a question: to load its flow, and what that imports.
const ANSWERING: Duration = Duration::from_secs(300);

/// Asks the flows a workspace may use.
pub struct Declaring {
    pub places: Places,
    pub flows: Arc<dyn Flows>,
    pub workspace: PathBuf,
    pub clock: Arc<dyn Clock>,
    pub workers: Arc<Workers>,
}

/// What a worker that runs no flow may ask: what its flows refer to as they are loaded.
struct Loading {
    installed: Installed,
    /// Where it loads from, where that is asked.
    loads: Option<Arc<Loads>>,
}

#[async_trait]
impl Dispatch for Loading {
    async fn call(
        &self,
        _: &RequestId,
        method: &str,
        params: Value,
        _: &Speaker,
    ) -> Result<Value, Fault> {
        match method {
            method::FLOW_RESOLVE => {
                let said: FlowResolveParams = read(params)?;
                let found = self.installed.resolves(&said).await.map_err(fault)?;
                if let Some(loads) = &self.loads {
                    loads.adds(Path::new(&found.at)).await;
                }
                written(found)
            }
            method::DRIVER_GET => {
                let said: DriverGetParams = read(params)?;
                written(self.installed.driver(&said).await.map_err(fault)?)
            }
            _ => {
                let why = format!("{method} is served to a worker that runs a flow alone.");
                Err(ErrorKind::MethodNotFound.fault(why))
            }
        }
    }
}

/// An answer of a worker, read as what it is to be.
pub fn reads<T: DeserializeOwned>(method: &str, said: Value) -> Result<T, Failure> {
    serde_json::from_value(said).map_err(|why| {
        let why = format!("The worker of the flow answered {method} with what is no answer: {why}");
        failure(ErrorKind::FlowRuntimeError, why)
    })
}

/// What was answered, up to the first refusal, and the worker where it stays.
type Answers = Result<(Vec<Result<Value, Failure>>, Option<Arc<Ready>>), Failure>;

impl Declaring {
    async fn declares(
        &self,
        flow: &Found,
        given: Map<String, Value>,
        stays: Option<Arc<Printed>>,
        loads: Option<Arc<Loads>>,
    ) -> Result<(Both, Option<Arc<Ready>>), Failure> {
        let calls = vec![describes(flow), takes(flow, given)];
        let (said, ready) = self.asks(flow, calls, stays, loads).await?;
        let mut said = said.into_iter();
        let mut next = || said.next().expect("a question is answered or refused");
        let spec = reads(method::FLOW_DESCRIBE, next()?)?;
        let params = next().and_then(|said| reads(method::FLOW_PARAMS, said));
        let params = params.map(|said: FlowParamsResult| said.params);
        Ok(((spec, params), ready))
    }

    /// Asks questions of a worker started for them, one after another until one is refused. It is
    /// told to stop once it answered, is out of time, is not waited for any more, or the workers
    /// of this process are over. One that `stays`, in the workspace, is answered too where it
    /// refused nothing, and what it printed by then is there however it answered.
    async fn asks(
        &self,
        flow: &Found,
        calls: Vec<WorkerCall>,
        stays: Option<Arc<Printed>>,
        loads: Option<Arc<Loads>>,
    ) -> Answers {
        let (places, clock) = (self.places.clone(), self.clock.clone());
        let installed = Installed::new(places, self.flows.clone(), self.workspace.clone());
        let (flow, workers) = (flow.clone(), self.workers.clone());
        let (mut tells, told) = oneshot::channel();
        let workspace = stays.is_some().then(|| self.workspace.clone());
        let asking = async move {
            let talk = Talk::new();
            let places = installed.places.clone();
            let hands = Hands::new(Arc::new(Loading { installed, loads }));
            let is_kept = stays.is_some();
            let printed = stays.unwrap_or_default();
            let prints = printed.clone();
            let prints = Arc::new(move |line: &str| prints.prints(line));
            let worker = Worker::here(
                &flow,
                workspace.as_deref(),
                (&places, clock.clone()),
                (talk.clone(), hands.clone()),
                prints,
                &workers,
            );
            let worker = match worker.await {
                Ok(worker) => worker,
                Err(why) => {
                    let _ = tells.send(Err(why));
                    return;
                }
            };
            let answers = async {
                worker.takes().await?;
                let mut all = Vec::new();
                for call in calls {
                    let method = call.method();
                    let said = tokio::select! {
                        said = talk.asks(call) => said.map_err(answered),
                        () = clock.sleep(ANSWERING) => {
                            let named = &flow.named;
                            let why = format!("{named}: it did not answer {method} within 5 min");
                            Err(unstarted(why))
                        }
                    };
                    let is_refused = said.is_err();
                    all.push(said);
                    if is_refused {
                        break;
                    }
                }
                Ok(all)
            };
            let said = tokio::select! {
                said = answers => said,
                () = tells.closed() => Err(failure(ErrorKind::Cancelled, "Nobody waits for it.")),
                () = workers.over() => Err(over()),
            };
            if is_kept {
                tokio::select! {
                    () = worker.catches_up() => {}
                    () = tells.closed() => {}
                    () = workers.over() => {}
                    // One that prints faster than it is read: the rest is told as it comes.
                    () = clock.sleep(DRAINING) => {}
                }
            }
            if is_kept
                && let Ok(all) = &said
                && all.iter().all(Result::is_ok)
            {
                let (ready, asked) = Ready::new();
                // Let go of, it ends: nobody may wait for it any more.
                let _ = tells.send(said.map(|all| (all, Some(ready))));
                let kept = Kept {
                    worker,
                    talk,
                    hands,
                    printed,
                };
                return kept.stays(asked, workers).await;
            }
            // What its flow started may keep it from going for long.
            let _ = tells.send(said.map(|all| (all, None)));
            worker.ends().await;
        };
        tokio::spawn(asking);
        told.await.unwrap_or_else(|_| {
            let why = "What the flow declares was not asked.";
            Err(failure(ErrorKind::InternalError, why))
        })
    }

    async fn asks_one<T: DeserializeOwned>(
        &self,
        flow: &Found,
        call: WorkerCall,
    ) -> Result<T, Failure> {
        let method = call.method();
        let said = self.asks(flow, vec![call], None, None).await?.0.pop();
        reads(method, said.expect("a question is answered or refused")?)
    }
}

fn describes(flow: &Found) -> WorkerCall {
    WorkerCall::FlowDescribe(FlowDescribeParams {
        at: flow.at.to_string_lossy().into_owned(),
        entry: flow.entry.clone(),
    })
}

fn takes(flow: &Found, given: Map<String, Value>) -> WorkerCall {
    WorkerCall::FlowParams(FlowParamsParams {
        at: flow.at.to_string_lossy().into_owned(),
        entry: flow.entry.clone(),
        params: given,
    })
}

#[async_trait]
impl Declares for Declaring {
    async fn describe(&self, flow: &Found) -> Result<FlowSpec, Failure> {
        self.asks_one(flow, describes(flow)).await
    }

    async fn params(
        &self,
        flow: &Found,
        given: Map<String, Value>,
    ) -> Result<Map<String, Value>, Failure> {
        let said: FlowParamsResult = self.asks_one(flow, takes(flow, given)).await?;
        Ok(said.params)
    }

    async fn both(&self, flow: &Found, given: Map<String, Value>) -> Result<Both, Failure> {
        let loads = Arc::new(Loads::of(flow).await);
        let asked = self.declares(flow, given.clone(), None, Some(loads.clone()));
        let said = asked.await?.0;
        if let (spec, Ok(params)) = &said {
            let checked = &self.workers.checked;
            checked.keeps(self, flow, given, &loads, (spec.clone(), params.clone()));
        }
        Ok(said)
    }

    async fn told(&self, flow: &Found, given: &Map<String, Value>) -> Option<Both> {
        let (spec, params) = self.workers.checked.told(self, flow, given).await?;
        Some((spec, Ok(params)))
    }

    async fn stays(
        &self,
        flow: &Found,
        given: Map<String, Value>,
        printed: &Arc<Printed>,
    ) -> Result<(Both, Option<Arc<Ready>>), Failure> {
        let printed = Some(printed.clone());
        self.declares(flow, given, printed, None).await
    }
}

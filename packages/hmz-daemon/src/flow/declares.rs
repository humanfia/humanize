//! What a flow declares, and its params as its own model writes them, asked of a worker that has
//! that one question alone.

use std::path::PathBuf;
use std::sync::Arc;
use std::time::Duration;

use crate::wire::Fault;
use crate::wire::flow::{
    DriverGetParams, ErrorKind, FlowDescribeParams, FlowFetchParams, FlowParamsParams,
    FlowParamsResult, FlowSpec, RequestId, WorkerCall, method,
};
use async_trait::async_trait;
use serde::de::DeserializeOwned;
use serde_json::{Map, Value};
use tokio::sync::oneshot;

use super::failing::{answered, failure, fault};
use super::ready::{Hands, Kept, Printed, Ready};
use super::remote::Far;
use super::resolving::Installed;
use super::rpc::{read, written};
use super::spare::After;
use super::talk::{Dispatch, Speaker, Talk};
use super::worker::{DRAINING, Prints, Worker, unstarted};
use super::workers::{Workers, over};
use crate::catalog::names::plain;
use crate::lifecycle::logs;
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::flow::{Both, Declares, Found};
use crate::seam::reach::Clock;

/// How long a worker is given to answer a question: to load its flow, and what that imports.
const ANSWERING: Duration = Duration::from_secs(300);

/// Asks the flows a workspace may use.
pub struct Declaring {
    pub places: Places,
    pub workspace: PathBuf,
    pub clock: Arc<dyn Clock>,
    pub workers: Arc<Workers>,
    /// The machine of the flow_env its flows are read on, where that is another.
    pub far: Option<Arc<Far>>,
}

/// What a worker that runs no flow may ask: what its flows refer to as they are loaded.
struct Loading {
    installed: Installed,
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
            method::FLOW_FETCH => {
                let said: FlowFetchParams = read(params)?;
                let found = self.installed.fetches(&said).await.map_err(fault)?;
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
    ) -> Result<(Both, Option<Arc<Ready>>), Failure> {
        let calls = vec![describes(flow), takes(flow, given)];
        let (said, ready) = self.asks(flow, calls, stays).await?;
        let mut said = said.into_iter();
        let mut next = || said.next().expect("a question is answered or refused");
        let spec = reads(method::FLOW_DESCRIBE, next()?)?;
        let params = next().and_then(|said| reads(method::FLOW_PARAMS, said));
        let params = params.map(|said: FlowParamsResult| said.params);
        Ok(((spec, params), ready))
    }

    /// Asks questions of a worker in the workspace, one after another until one is refused: the one
    /// that was started ahead for just this, or else one started for them. It is told to stop once
    /// it answered, is out of time, is not waited for any more, or the workers of this process are
    /// over. One that `stays` is answered too where it refused nothing, and what it printed by then
    /// is there however it answered.
    async fn asks(
        &self,
        flow: &Found,
        calls: Vec<WorkerCall>,
        stays: Option<Arc<Printed>>,
    ) -> Answers {
        let (places, clock) = (self.places.clone(), self.clock.clone());
        let installed = Installed::new(places.clone(), flow);
        if let Some(far) = &self.far {
            let _ = installed.far.set(far.clone());
        }
        let workers = self.workers.clone();
        let (mut tells, told) = oneshot::channel();
        let is_kept = stays.is_some();
        let asks = Asks {
            flow: flow.clone(),
            // Whatever is asked, for a check to find what a start does.
            workspace: Some(self.workspace.clone()).filter(|at| at.is_dir()),
            loading: Arc::new(Loading { installed }),
            far: self.far.clone(),
            printed: stays.unwrap_or_default(),
            places,
            clock: clock.clone(),
            workers: workers.clone(),
        };
        let asking = async move {
            let mut may_wait = true;
            let (kept, said) = loop {
                // What the flow depends on may be installed first.
                let readied = tokio::select! {
                    readied = asks.readies(may_wait) => readied,
                    () = tells.closed() => return,
                };
                let (kept, has_waited) = match readied {
                    Ok(readied) => readied,
                    Err(why) => {
                        let _ = tells.send(Err(why));
                        return;
                    }
                };
                let said = tokio::select! {
                    said = asks.answers(&kept, &calls) => said,
                    () = tells.closed() => Err(failure(ErrorKind::Cancelled, "Nobody waits for it.")),
                    () = workers.over() => Err(over()),
                };
                // It may have gone before it was asked anything, which is nothing of the flow's. A
                // flow that ends its worker as it is loaded does so again.
                let has_answered = matches!(&said, Ok(all) if all.iter().any(Result::is_ok));
                if has_waited && !has_answered && kept.talk.is_lost() {
                    kept.worker.ends(false).await;
                    // Nobody is told twice what the flow prints.
                    asks.printed.takes().iter().for_each(logs);
                    may_wait = false;
                    continue;
                }
                break (kept, said);
            };
            let has_answered = matches!(&said, Ok(all) if all.iter().all(Result::is_ok));
            if is_kept {
                tokio::select! {
                    () = asks.printed.catches_up(has_answered) => {}
                    () = tells.closed() => {}
                    () = workers.over() => {}
                    // One that prints faster than it is read: the rest is told as it comes.
                    () = clock.sleep(DRAINING) => {}
                }
            }
            if is_kept && has_answered {
                let (ready, asked) = Ready::new();
                // Let go of, it ends: nobody may wait for it any more.
                let _ = tells.send(said.map(|all| (all, Some(ready))));
                return kept.stays(asked, workers).await;
            }
            // What its flow started may keep it from going for long.
            let _ = tells.send(said.map(|all| (all, None)));
            // Once it is answered, which this takes no time from; and not after a refusal, whose
            // like may be all that comes of the next.
            if has_answered
                && workers.starts_after(After::Questions)
                && let Some(again) = kept.worker.again()
            {
                workers.starts_ahead(again, clock);
            }
            kept.worker.ends(false).await;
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
        let said = self.asks(flow, vec![call], None).await?.0.pop();
        reads(method, said.expect("a question is answered or refused")?)
    }
}

/// What a worker is asked with.
struct Asks {
    flow: Found,
    far: Option<Arc<Far>>,
    workspace: Option<PathBuf>,
    loading: Arc<dyn Dispatch>,
    printed: Arc<Printed>,
    places: Places,
    clock: Arc<dyn Clock>,
    workers: Arc<Workers>,
}

impl Asks {
    /// The worker to ask, and whether it was started before: only where it `may_have` been.
    async fn readies(&self, may_have: bool) -> Result<(Kept, bool), Failure> {
        let printed = self.printed.clone();
        if let Some(far) = &self.far {
            // On the machine of the flow_env: where its files are, none sent there.
            let prints: Prints = Arc::new(move |line| printed.prints(line));
            let (talk, hands) = (Talk::new(), Hands::new(self.loading.clone()));
            let at = self.flow.at.to_string_lossy().into_owned();
            let by = (self.workers.controller.clone(), self.clock.clone());
            let serves: (Arc<Talk>, Arc<dyn Dispatch>) = (talk.clone(), hands.clone());
            let worker =
                Worker::far(far, (&self.flow, &at), by, serves, prints, &self.workers).await?;
            let printed = self.printed.clone();
            let kept = Kept {
                worker,
                talk,
                hands,
                printed,
            };
            return Ok((kept, false));
        }
        let held = self.workers.hold()?;
        let workspace = self.workspace.as_deref();
        let launching = self.workers.launches(&self.flow, workspace, &self.places);
        let launch = launching.await?;
        let printed = self.printed.clone();
        let prints: Prints = Arc::new(move |line| printed.prints(line));
        if may_have && let Some(mut kept) = self.workers.takes_ahead(&launch).await {
            kept.worker.counts_as(held);
            kept.hands.loads(self.loading.clone());
            kept.printed.goes_to(prints);
            let printed = self.printed.clone();
            return Ok((Kept { printed, ..kept }, true));
        }
        let (talk, hands) = (Talk::new(), Hands::new(self.loading.clone()));
        let worker = Worker::starts(
            (&self.flow.named, &launch),
            self.clock.clone(),
            (talk.clone(), hands.clone()),
            prints,
            (&self.workers, held),
        )
        .await?;
        let printed = self.printed.clone();
        let kept = Kept {
            worker,
            talk,
            hands,
            printed,
        };
        Ok((kept, false))
    }

    /// What a worker answers, up to the first refusal, or why it takes no call.
    async fn answers(
        &self,
        kept: &Kept,
        calls: &[WorkerCall],
    ) -> Result<Vec<Result<Value, Failure>>, Failure> {
        kept.worker.takes().await?;
        let mut all = Vec::new();
        for call in calls {
            let method = call.method();
            let said = tokio::select! {
                said = kept.talk.asks(call.clone()) => said.map_err(answered),
                () = self.clock.sleep(ANSWERING) => {
                    let named = plain(&self.flow.named);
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
    }
}

fn describes(flow: &Found) -> WorkerCall {
    WorkerCall::FlowDescribe(FlowDescribeParams {
        at: flow.at.to_string_lossy().into_owned(),
        entry: flow.entry.clone(),
        place: flow.id_place(),
        root: flow.root(),
    })
}

fn takes(flow: &Found, given: Map<String, Value>) -> WorkerCall {
    WorkerCall::FlowParams(FlowParamsParams {
        at: flow.at.to_string_lossy().into_owned(),
        entry: flow.entry.clone(),
        place: flow.id_place(),
        root: flow.root(),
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
        Ok(self.declares(flow, given, None).await?.0)
    }

    async fn stays(
        &self,
        flow: &Found,
        given: Map<String, Value>,
        printed: &Arc<Printed>,
    ) -> Result<(Both, Option<Arc<Ready>>), Failure> {
        self.declares(flow, given, Some(printed.clone())).await
    }
}

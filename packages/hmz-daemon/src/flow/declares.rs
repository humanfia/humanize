//! What a flow declares, and its params as its own model writes them, asked of a worker started
//! for the question.

use std::path::PathBuf;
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

use super::failing::{answered, failure, fault};
use super::resolving::Installed;
use super::rpc::{read, written};
use super::talk::{Dispatch, Speaker, Talk};
use super::worker::{Worker, unstarted};
use crate::lifecycle::logs;
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::flow::{Declares, Flows, Found};
use crate::seam::reach::Clock;

/// How long a worker is given to answer a question: to load its flow, and what that imports.
const ANSWERING: Duration = Duration::from_secs(300);

/// Asks the flows a workspace may use.
pub struct Declaring {
    pub places: Places,
    pub flows: Arc<dyn Flows>,
    pub workspace: PathBuf,
    pub clock: Arc<dyn Clock>,
}

/// What a worker that runs no flow may ask: what its flows refer to as they are loaded.
struct Loading(Installed);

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
                written(self.0.resolves(&said).await.map_err(fault)?)
            }
            method::DRIVER_GET => {
                let said: DriverGetParams = read(params)?;
                written(self.0.driver(&said).await.map_err(fault)?)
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

impl Declaring {
    /// Asks one question of a worker started for it, which ends once it answered, is out of
    /// time, or is not waited for any more.
    async fn asks<T>(&self, flow: &Found, call: WorkerCall) -> Result<T, Failure>
    where
        T: DeserializeOwned + Send + 'static,
    {
        let method = call.method();
        let (places, clock) = (self.places.clone(), self.clock.clone());
        let installed = Installed::new(places, self.flows.clone(), self.workspace.clone());
        let flow = flow.clone();
        let (mut tells, told) = oneshot::channel();
        let asking = async move {
            let talk = Talk::new();
            let prints = Arc::new(|line: &str| logs(format_args!("{line}")));
            let places = installed.places.clone();
            let worker = Worker::here(
                &flow,
                None,
                (&places, clock.clone()),
                (talk.clone(), Arc::new(Loading(installed))),
                prints,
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
                talk.asks(call).await.map_err(answered)
            };
            let said = tokio::select! {
                said = answers => said,
                () = clock.sleep(ANSWERING) => {
                    let why = format!("{}: it did not answer {method} within 5 min", flow.named);
                    Err(unstarted(why))
                }
                () = tells.closed() => Err(failure(ErrorKind::Cancelled, "Nobody waits for it.")),
            };
            worker.ends().await;
            let _ = tells.send(said.and_then(|said| reads(method, said)));
        };
        tokio::spawn(asking);
        told.await.unwrap_or_else(|_| {
            let why = format!("{method} was not carried out.");
            Err(failure(ErrorKind::InternalError, why))
        })
    }
}

#[async_trait]
impl Declares for Declaring {
    async fn describe(&self, flow: &Found) -> Result<FlowSpec, Failure> {
        let call = FlowDescribeParams {
            at: flow.at.to_string_lossy().into_owned(),
            entry: flow.entry.clone(),
        };
        self.asks(flow, WorkerCall::FlowDescribe(call)).await
    }

    async fn params(
        &self,
        flow: &Found,
        given: Map<String, Value>,
    ) -> Result<Map<String, Value>, Failure> {
        let call = FlowParamsParams {
            at: flow.at.to_string_lossy().into_owned(),
            entry: flow.entry.clone(),
            params: given,
        };
        let said: FlowParamsResult = self.asks(flow, WorkerCall::FlowParams(call)).await?;
        Ok(said.params)
    }
}

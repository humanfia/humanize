//! What a flow declares, and its params as its own model writes them, asked of a worker started
//! for the question.

use std::path::PathBuf;
use std::sync::Arc;

use async_trait::async_trait;
use hmz_wire::Fault;
use hmz_wire::flow::{
    DriverGetParams, ErrorKind, FlowDescribeParams, FlowParamsParams, FlowParamsResult,
    FlowResolveParams, FlowSpec, RequestId, WorkerCall, method,
};
use serde::de::DeserializeOwned;
use serde_json::{Map, Value};

use super::failing::{answered, failure, fault};
use super::resolving::Installed;
use super::rpc::{read, written};
use super::talk::{Dispatch, Talk};
use super::worker::Worker;
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::flow::{Declares, Flows, Found};
use crate::seam::reach::Clock;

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
    async fn call(&self, _: &RequestId, method: &str, params: Value) -> Result<Value, Fault> {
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
    /// Asks one question of a worker started for it. It ends whether or not this is waited for.
    async fn asks<T>(&self, flow: &Found, call: WorkerCall) -> Result<T, Failure>
    where
        T: DeserializeOwned + Send + 'static,
    {
        let method = call.method();
        let (places, clock) = (self.places.clone(), self.clock.clone());
        let installed = Installed::new(places, self.flows.clone(), self.workspace.clone());
        let flow = flow.clone();
        let asking = tokio::spawn(async move {
            let talk = Talk::new();
            let prints = Arc::new(|line: &str| eprintln!("{line}"));
            let places = installed.places.clone();
            let worker = Worker::here(
                &flow,
                None,
                (&places, clock),
                (talk.clone(), Arc::new(Loading(installed))),
                prints,
            );
            let worker = worker.await?;
            let said = match worker.takes().await {
                Ok(()) => talk.asks(call).await.map_err(answered),
                Err(why) => Err(why),
            };
            worker.ends().await;
            said.and_then(|said| reads(method, said))
        });
        asking
            .await
            .unwrap_or_else(|why| Err(failure(ErrorKind::InternalError, why.to_string())))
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

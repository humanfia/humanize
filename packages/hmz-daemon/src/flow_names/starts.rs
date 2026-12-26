//! What `flows.check` holds a start to, which is what the start itself is held to.

use std::path::Path;
use std::sync::Arc;

use async_trait::async_trait;
use hmz_wire::flow::FlowSpec;
use serde_json::{Map, Value};

use super::serving::{Admission, Loads, Start};
use crate::rpc::RpcError;
use crate::run::admission::{Grounds, check};
use crate::seam::Failure;
use crate::seam::flow::{Declares, Flows, Found};

/// Holds a start to the grounds of its workspace, of the flow found and loaded already.
pub struct Starts {
    pub grounds: Grounds,
    pub declares: Loads,
}

#[async_trait]
impl Admission for Starts {
    async fn check(&self, start: Start) -> Result<Map<String, Value>, RpcError> {
        let loaded = Arc::new(Loaded {
            flow: start.flow,
            spec: start.spec,
            declares: (self.declares)(&start.workspace),
        });
        let grounds = Grounds {
            flows: loaded.clone(),
            declares: loaded,
            ..self.grounds.clone()
        };
        Ok(check(&grounds, &start.workspace, &start.said).await?.0)
    }
}

/// The one flow a check is of, which is neither found nor loaded again.
struct Loaded {
    flow: Found,
    spec: FlowSpec,
    declares: Arc<dyn Declares>,
}

#[async_trait]
impl Flows for Loaded {
    async fn find(&self, _: &Path, _: &str, _: Option<&Path>) -> Result<Found, Failure> {
        Ok(self.flow.clone())
    }

    async fn offered(&self, _: &Path) -> Vec<(String, String)> {
        Vec::new()
    }
}

#[async_trait]
impl Declares for Loaded {
    async fn describe(&self, _: &Found) -> Result<FlowSpec, Failure> {
        Ok(self.spec.clone())
    }

    async fn params(
        &self,
        flow: &Found,
        given: Map<String, Value>,
    ) -> Result<Map<String, Value>, Failure> {
        self.declares.params(flow, given).await
    }
}

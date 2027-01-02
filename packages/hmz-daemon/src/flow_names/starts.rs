//! What `flows.check` holds a start to, which is what the start itself is held to.

use std::path::Path;
use std::sync::Arc;

use crate::wire::flow::FlowSpec;
use async_trait::async_trait;
use serde_json::{Map, Value};

use super::serving::{Admission, Start};
use crate::rpc::RpcError;
use crate::run::admission::{Grounds, check_awake};
use crate::seam::Failure;
use crate::seam::flow::{Both, Declares, Flows, Found, Machine};

/// Holds a start to the grounds of its workspace, of the flow found and loaded already, whose
/// drivers whoever asks wakes.
pub struct Starts {
    pub grounds: Grounds,
}

#[async_trait]
impl Admission for Starts {
    async fn check(&self, start: Start) -> Result<Map<String, Value>, RpcError> {
        let loaded = Arc::new(Loaded {
            flow: start.flow,
            both: (start.spec, start.params),
        });
        let grounds = Grounds {
            flows: loaded.clone(),
            declares: loaded,
            // Read where it was: it is not read again.
            loads: None,
            ..self.grounds.clone()
        };
        let said = check_awake(&grounds, &start.workspace, &start.said).await?;
        Ok(said.0)
    }
}

/// The one flow a check is of, which is neither found nor loaded again.
struct Loaded {
    flow: Found,
    both: Both,
}

#[async_trait]
impl Flows for Loaded {
    async fn find(
        &self,
        _: &Path,
        _: &str,
        _: &Machine,
        _: Option<&str>,
    ) -> Result<Found, Failure> {
        Ok(self.flow.clone())
    }

    async fn look(&self, _: &Path, _: &str, _: &Machine) -> Result<Found, Failure> {
        Ok(self.flow.clone())
    }
}

#[async_trait]
impl Declares for Loaded {
    async fn describe(&self, _: &Found) -> Result<FlowSpec, Failure> {
        Ok(self.both.0.clone())
    }

    async fn params(
        &self,
        _: &Found,
        _: Map<String, Value>,
    ) -> Result<Map<String, Value>, Failure> {
        self.both.1.clone()
    }
}

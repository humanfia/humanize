//! The environments a run holds, and what a frontend does in one.

use std::sync::Arc;

use serde_json::{Map, Value};

use super::{By, Done, Host, No};
use crate::session::lock;

impl Host {
    /// Says the environments of the run in view as they stand.
    pub(super) fn lists_envs(&self) {}

    /// Does one `env.*` of a frontend's.
    pub(super) async fn env_asked(
        self: &Arc<Self>,
        _by: &By,
        method: &str,
        _said: &Map<String, Value>,
    ) -> Done {
        Self::env_unfinished(method)
    }

    /// Does one `hosts.env.*` on an environment of the run going here, attaching nobody.
    pub async fn env(self: &Arc<Self>, said: Map<String, Value>) -> Done {
        if lock(&self.state).going().is_none() {
            return Err(No::with(409, "no flow is running, so no env is open"));
        }
        let method = said.get("do").and_then(Value::as_str).unwrap_or("env");
        Self::env_unfinished(method)
    }
}

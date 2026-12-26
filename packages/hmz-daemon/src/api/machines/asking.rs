//! One env driver asked something, in a process that ends once this is dropped.

use std::sync::{Arc, LazyLock};
use std::time::Duration;

use hmz_wire::env::{HelloParams, HelloResult, Owner, Protocol, method};
use hmz_wire::peer::Nothing;
use serde::de::DeserializeOwned;
use serde_json::{Value, json};

use crate::plugins::{DiscoveredPlugin, Overdue, Process};

/// How long a process is given to say hello.
const HELLO: Duration = Duration::from_secs(60);

pub struct Asking(Option<Process>);

impl Asking {
    /// Starts the process of a driver, and says hello to it.
    pub async fn start(plugin: &DiscoveredPlugin) -> Result<Self, String> {
        static STARTED: LazyLock<String> = LazyLock::new(|| {
            let mut now = crate::epic::now();
            now.replace_range(now.len() - ".000Z".len().., "Z");
            now
        });
        let asking = Self(Some(Process::start(
            plugin,
            Arc::new(Nothing),
            Overdue::Killed,
        )?));
        let of = serde_json::from_value(Process::plugin(plugin)).map_err(|why| why.to_string())?;
        let hello = HelloParams {
            protocol: Protocol::V1,
            owner: Owner {
                pid: std::process::id().into(),
                started: STARTED.clone(),
                run: None,
            },
            plugin: of,
        };
        let hello = asking.call::<HelloResult>(method::DRIVER_HELLO, json!(hello));
        match tokio::time::timeout(HELLO, hello).await {
            Ok(said) => said.map(|_| asking),
            Err(_) => {
                asking.process().kill();
                Err(format!(
                    "the env driver {} did not say hello",
                    plugin.manifest.id
                ))
            }
        }
    }

    fn process(&self) -> &Process {
        self.0.as_ref().expect("until it is dropped")
    }

    /// Asks it one thing. Refused with what it says of why, or of how it ended.
    pub async fn call<T: DeserializeOwned>(
        &self,
        method: &str,
        params: Value,
    ) -> Result<T, String> {
        let process = self.process();
        let said = match process.peer.call(method, params).await {
            Ok(said) => said,
            Err(why) => {
                return Err(process
                    .lost(why)
                    .await
                    .unwrap_or_else(|fault| fault.message));
            }
        };
        serde_json::from_value(said).map_err(|why| {
            format!(
                "the env driver {} answered {method} wrongly: {why}",
                process.id
            )
        })
    }
}

impl Drop for Asking {
    fn drop(&mut self) {
        if let Some(process) = self.0.take() {
            // It is given a while to end what it started, which nobody waits for.
            tokio::spawn(async move { process.close().await });
        }
    }
}

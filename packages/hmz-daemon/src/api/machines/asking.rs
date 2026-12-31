//! One env driver asked something, in a process that ends once this is dropped.

use std::sync::{Arc, LazyLock};
use std::time::Duration;

use crate::wire::env::{HelloParams, HelloResult, Owner, Protocol, method};
use crate::wire::peer::Nothing;
use serde::de::DeserializeOwned;
use serde_json::{Value, json};

use crate::places::Places;
use crate::plugins::{DiscoveredPlugin, Process};

/// How long a process is given to say hello.
const HELLO: Duration = Duration::from_secs(60);

pub struct Asking {
    /// Until this is dropped.
    process: Option<Process>,
    /// Whether it said hello.
    greeted: bool,
}

impl Asking {
    /// Starts the process of a driver, and says hello to it.
    pub async fn start(places: &Places, plugin: &DiscoveredPlugin) -> Result<Self, String> {
        static STARTED: LazyLock<String> = LazyLock::new(|| {
            let mut now = crate::epic::now();
            now.replace_range(now.len() - ".000Z".len().., "Z");
            now
        });
        let mut asking = Self {
            process: Some(Process::start(places, plugin, Arc::new(Nothing)).await?),
            greeted: false,
        };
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
            Ok(said) => {
                said?;
                asking.greeted = true;
                Ok(asking)
            }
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
        self.process.as_ref().expect("until it is dropped")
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
        let Some(process) = self.process.take() else {
            return;
        };
        if self.greeted {
            // It takes as long as it needs to end what it started, which nobody waits for.
            process.peer.flush_then_close();
        } else {
            tokio::spawn(async move { process.close_within(Process::ENDING).await });
        }
    }
}

#[cfg(test)]
mod tests {
    use std::path::Path;

    use tempfile::TempDir;

    use super::super::described;
    use super::super::known::Known;
    use super::*;
    use crate::plugins::{Kind, load_manifest};

    /// The double of `tests/doubles/env`, in a directory of its own with these files beside it.
    fn double(beside: &[&str]) -> (TempDir, DiscoveredPlugin) {
        let held = TempDir::new().unwrap();
        let source = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/doubles/env");
        for one in std::fs::read_dir(source).unwrap().map(Result::unwrap) {
            std::fs::copy(one.path(), held.path().join(one.file_name())).unwrap();
        }
        for name in beside {
            std::fs::write(held.path().join(name), "").unwrap();
        }
        let plugin = DiscoveredPlugin {
            manifest: load_manifest(held.path(), Kind::Env).unwrap(),
            origin: "user".to_owned(),
            root: held.path().to_owned(),
        };
        (held, plugin)
    }

    async fn until(what: &str, holds: impl Fn() -> bool) {
        let until = std::time::Instant::now() + Duration::from_secs(20);
        while !holds() {
            assert!(std::time::Instant::now() < until, "{what}");
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
    }

    /// Has a while pass for whoever waits, at once.
    async fn passes(a_while: Duration) {
        tokio::time::pause();
        tokio::time::sleep(a_while).await;
        tokio::time::resume();
    }

    /// REQ-ENVDRV-020: one asked something takes as long as it needs to go once its input ended.
    #[tokio::test]
    async fn one_asked_something_is_let_finish() {
        let (held, plugin) = double(&["closing"]);
        let asking = Asking::start(&Places::nowhere(), &plugin).await.unwrap();

        drop(asking);

        until("its input did not end", || {
            held.path().join("began").exists()
        })
        .await;
        passes(Process::ENDING * 2).await;
        std::fs::remove_file(held.path().join("closing")).unwrap();
        until("it was ended", || held.path().join("closed").exists()).await;
    }

    /// REQ-DAEMON-016: a driver that does not say what it is in thirty seconds is told of without
    /// a schema and with why, and nobody waits for it any longer.
    #[tokio::test]
    async fn one_that_does_not_say_what_it_is_is_waited_for_thirty_seconds() {
        let (held, plugin) = double(&["silent"]);
        let heard = || std::fs::read_to_string(held.path().join("heard.jsonl")).unwrap_or_default();
        let known = Known::default();
        let told = tokio::spawn(async move { described(&Places::nowhere(), &known, plugin).await });
        until("it was not asked", || heard().contains("driver.info")).await;

        passes(Duration::from_secs(28)).await;
        assert!(!told.is_finished());
        passes(Duration::from_secs(3)).await;
        until("it is waited for still", || told.is_finished()).await;

        let said = told.await.unwrap();
        assert_eq!(said["schema"], Value::Null);
        assert_eq!(said["error"], "it did not answer within 30s");
        until("it was not given up", || heard().contains("rpc.cancel")).await;
    }

    /// REQ-DAEMON-008: one that never said hello is not left behind by who no longer waits.
    #[tokio::test]
    async fn one_that_says_no_hello_is_ended() {
        let (held, plugin) = double(&["mute", "closing"]);
        let heard = || std::fs::read_to_string(held.path().join("heard.jsonl")).unwrap_or_default();
        let nowhere = Places::nowhere();
        tokio::select! {
            _ = Asking::start(&nowhere, &plugin) => panic!("it said hello"),
            () = until("it was not started", || heard().ends_with('\n')) => {}
        }
        let said: Value = serde_json::from_str(heard().lines().next().unwrap()).unwrap();
        let pid = i32::try_from(said["pid"].as_i64().unwrap()).unwrap();

        passes(Process::ENDING * 2).await;

        // SAFETY: a question of a process by its number.
        until("it was left running", || unsafe { libc::kill(pid, 0) } != 0).await;
    }
}

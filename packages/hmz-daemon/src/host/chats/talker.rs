//! The person a chat is had with, as the host has whoever is attached speak for them.

use std::sync::Weak;

use async_trait::async_trait;
use serde_json::json;

use crate::host::Host;
use crate::host::questions::Shaped;
use crate::seam::run::Person;
use crate::session::lock;

/// The role the person of a chat is outside it as.
const PERSON: &str = "human";

/// The person a chat here is had with: whoever is at any frontend attached.
pub(super) struct Talker {
    pub host: Weak<Host>,
    pub run: u64,
}

#[async_trait]
impl Person for Talker {
    async fn next(&self, answered: &str) -> String {
        let Some(host) = self.host.upgrade() else {
            return String::new();
        };
        let shaped = Shaped::default();
        let said = host.waits(self.run, PERSON, answered, &[], Some(true), shaped);
        said.await.unwrap_or_default()
    }

    async fn ask(&self, question: &str, options: &[String]) -> Option<String> {
        let host = self.host.upgrade()?;
        let shaped = Shaped::default();
        host.waits(self.run, PERSON, question, options, Some(false), shaped)
            .await
    }

    async fn landed(&self) {
        let Some(host) = self.host.upgrade() else {
            return;
        };
        let mut spoke = lock(&host.state).spoke.subscribe();
        // Whoever stops holding the next line back says so, at the latest once its time is over.
        while lock(&host.state).is_landing(self.run) && spoke.changed().await.is_ok() {}
    }

    fn again(&self) {
        let Some(host) = self.host.upgrade() else {
            return;
        };
        let mut state = lock(&host.state);
        if state.current == Some(self.run) {
            state.handed = true;
        }
    }

    fn shell(&self, command: &str, out: &str, err: &str, status: i32) {
        let Some(host) = self.host.upgrade() else {
            return;
        };
        let mut state = lock(&host.state);
        if state.closed || state.current != Some(self.run) {
            return;
        }
        let seat = state.going().and_then(|run| run.seats.last());
        let key = seat.map_or(String::new(), |one| one.key.clone());
        let said = json!({
            "run": self.run, "key": key, "command": command, "out": out, "err": err,
            "status": status,
        });
        state.records("shell", said);
    }
}

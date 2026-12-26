//! The environments a run holds, and what a frontend does in one.

use std::sync::Arc;

use serde_json::{Map, Value, json};

use super::{By, Done, Host, No, members};
use crate::desk::{Machine, Tells, Working, outside};
use crate::session::lock;

impl Host {
    /// Says the environments of the run in view as they stand.
    pub(super) fn lists_envs(&self) {
        let _one = lock(&self.desk.listing);
        let (number, going) = {
            let state = lock(&self.state);
            let going = state.current.or(state.stopping);
            let Some(shown) = going.or(state.last) else {
                return;
            };
            let run = going.and_then(|one| state.held.get(&one));
            (shown, run.map(|run| (run.driven.running(), run.is_chat())))
        };
        // A chat holds one as soon as it has begun, and none is one it is past holding.
        let held = going.as_ref().map(|(run, _)| run.envs());
        let is_chat = going.as_ref().is_some_and(|one| one.1);
        let held = held.filter(|held| !(is_chat && held.is_empty()));
        let envs = self.desk.refresh(number, held, going.is_some());
        let mut state = lock(&self.state);
        if !state.closed {
            state.snap("envs", json!({ "envs": envs }));
        }
    }

    /// Does one `env.*` of a frontend's.
    pub(super) async fn env_asked(&self, by: &By, method: &str, said: &Map<String, Value>) -> Done {
        let done = self.desk.asked(&by.client, &by.name, method, said).await;
        done.map_err(No::from)
    }

    /// The machine an environment listed here is on, for the daemon to ask its other hosts who
    /// works there.
    pub fn env_on(&self, env: &str) -> Done {
        let on = self.desk.machine(env)?;
        Ok(members(json!({ "on": on })))
    }

    /// Does one `hosts.env.*` on an environment of the run going here, attaching nobody.
    pub async fn env(self: &Arc<Self>, said: Map<String, Value>) -> Done {
        let (number, run, mut spoke) = {
            let state = lock(&self.state);
            let going = state.current.or(state.stopping);
            let run = going.and_then(|one| state.held.get(&one));
            let run = run.ok_or_else(|| No::with(409, outside::NO_FLOW))?;
            (run.number, run.driven.running(), state.spoke.subscribe())
        };
        let over = async {
            let going = || {
                lock(&self.state)
                    .held
                    .get(&number)
                    .is_some_and(|run| run.going)
            };
            while going() && spoke.changed().await.is_ok() {}
        };
        let envs = outside::roots(run.roots());
        // Each holds its workspace from its start on.
        if envs.is_empty() {
            return Err(No::with(409, outside::NO_FLOW));
        }
        outside::carried(envs, &said, over).await.map_err(No::from)
    }
}

impl Tells for Host {
    fn tells(&self, client: &str, message: Value) {
        lock(&self.state).tells(client, message);
    }

    fn used(&self, said: Value) {
        let mut state = lock(&self.state);
        if !state.closed {
            state.records("env_used", said);
        }
    }

    fn is_attached(&self, client: &str) -> bool {
        let state = lock(&self.state);
        state.frontends.values().any(|one| one.client == client)
    }

    fn holds(&self, hold: &str, on: Option<Machine>) -> Vec<Working> {
        Self::holds(self, hold, on)
    }

    fn unholds(&self, hold: &str) {
        Self::unholds(self, hold);
    }
}

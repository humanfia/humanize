//! A flow's worker on another machine, which calls back through the controller alone.

use std::collections::BTreeMap;
use std::sync::Arc;

use serde_json::{Value, json};

use super::anchor::{Anchor, given};
use super::running::{Fenced, Of, Running, Status, Stream};
use super::{carried, failure};
use crate::seam::Failure;
use crate::seam::reach::ControllerSession;

/// A worker to start.
#[derive(Debug, Clone)]
pub struct Starting {
    /// The machine, as a target spells it.
    pub target: String,
    /// What a `tcp://` target asks for.
    pub token: Option<String>,
    pub argv: Vec<String>,
    pub cwd: Option<String>,
    /// All of its environment but what it calls back by, or None for the machine's own.
    pub env: Option<BTreeMap<String, String>>,
    /// [`super::fence::Fence::told`], or a whole `Fence` of the controller's.
    pub fence: Value,
    /// What [`ControllerSession::answers`] answered: the worker's lines go to it, of kind `flow`
    /// and of this worker's handle.
    pub callbacks: String,
}

/// A worker running. Dropped before it ended, it is stopped.
pub struct Worker {
    session: Arc<dyn ControllerSession>,
    running: Running,
    /// Which machine it is on, and the user there.
    pub machine: (String, u32),
    /// Its process there, where that was said.
    pub pid: Option<i32>,
    /// What put its fence up: `open` for nothing, or "" where that was not said.
    pub backend: String,
}

/// What a worker reaches another machine's environment by.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Granted {
    pub grant: String,
    pub edge: String,
    pub scope: String,
    pub authority: String,
}

impl Worker {
    pub async fn start(
        session: &Arc<dyn ControllerSession>,
        starting: Starting,
    ) -> Result<Self, Failure> {
        const METHOD: &str = "flows.start";
        let mut params = json!({
            "target": starting.target, "argv": starting.argv, "fence": starting.fence,
            "callbacks": starting.callbacks,
        });
        given(&mut params, "env", starting.env.map(|one| json!(one)));
        given(&mut params, "cwd", starting.cwd.map(Value::from));
        given(&mut params, "token", starting.token.map(Value::from));
        let session = session.clone();
        carried(async move {
            let said = session.call(METHOD, params).await?;
            let running = Running::started(session.clone(), Of::Flow, false, &said)?;
            let machine = said["machine_id"].as_str().map(str::to_owned);
            let uid = said["uid"].as_u64().and_then(|one| one.try_into().ok());
            Ok(Self {
                session,
                running,
                machine: machine
                    .zip(uid)
                    .ok_or_else(|| failure::unreadable(METHOD))?,
                pid: said["pid"].as_i64().and_then(|one| one.try_into().ok()),
                backend: said["backend"].as_str().unwrap_or_default().to_owned(),
            })
        })
        .await
    }

    /// Its handle, which its lines come as from.
    pub fn id(&self) -> &str {
        self.running.id()
    }

    /// What it printed next; None once it has ended and all is read.
    pub async fn read(&self) -> Option<(Stream, Vec<u8>)> {
        self.running.read().await
    }

    pub async fn wait(&self) -> Status {
        self.running.wait().await
    }

    pub fn status(&self) -> Option<Status> {
        self.running.status()
    }

    /// What its fence was put up with, as its machine has said so far.
    pub fn fenced(&self) -> Vec<Fenced> {
        self.running.fenced()
    }

    /// Ends it and all it started, and what it was granted.
    pub async fn stop(&self) -> Result<(), Failure> {
        self.running.kill().await
    }

    /// Lets it work in what an anchor exports, over a connection between the two machines.
    pub async fn grant(&self, anchor: &Anchor) -> Result<Granted, Failure> {
        const METHOD: &str = "flows.grant_scope";
        let params = json!({ "flow": self.id(), "anchor": anchor.id() });
        let said = self.session.call(METHOD, params).await?;
        let text = |name: &str| said[name].as_str().map(str::to_owned);
        let granted = || {
            Some(Granted {
                grant: text("grant")?,
                edge: text("edge")?,
                scope: text("scope")?,
                authority: text("authority")?,
            })
        };
        granted().ok_or_else(|| failure::unreadable(METHOD))
    }
}

//! A coding agent's command, run as a turn of the machine it is on.

use std::collections::BTreeMap;
use std::sync::Arc;

use serde_json::{Map, Value, json};

use super::anchor::given;
use super::carried;
use super::running::{Of, Running};
use crate::seam::Failure;
use crate::seam::reach::ControllerSession;

/// A turn to take.
#[derive(Debug, Clone, Default)]
pub struct Taking {
    pub argv: Vec<String>,
    pub cwd: Option<String>,
    /// All of its environment, or None for the controller's own.
    pub env: Option<BTreeMap<String, String>>,
    /// Runs it on a terminal of its own, of this many rows and columns.
    pub tty: Option<(u16, u16)>,
    /// The turn options of coganchor.1 that say where its work is and what holds it; empty for a
    /// plain one of this machine.
    pub cog: Map<String, Value>,
    /// A plain one's `Wrap` and `Cred`.
    pub fence: Option<Value>,
    pub cred: Option<Value>,
    /// The virtual home a plain one's program is started in, as the turn option `--home` takes it.
    pub home: Option<Value>,
    /// Whether all it writes is kept until it is read, it being held meanwhile.
    pub whole: bool,
    /// What [`ControllerSession::answers`] answered, which its commands' lines go to.
    pub callbacks: Option<String>,
    /// With `callbacks`: the names of the commands it is given that send a line back.
    pub clis: Vec<String>,
    /// With `callbacks`: the variable that tells a Node program what to load to send one back.
    pub preload: Option<String>,
}

/// A turn being taken: what it writes is its log. Dropped before it ended, it is killed.
pub struct Turn {
    session: Arc<dyn ControllerSession>,
    pub running: Running,
    /// Its process, where that is of this machine.
    pub pid: Option<i32>,
    /// What put its fence up on the machine it was started on, or "" for none there.
    pub backend: String,
}

impl Turn {
    pub async fn start(
        session: &Arc<dyn ControllerSession>,
        taking: Taking,
    ) -> Result<Self, Failure> {
        let mut params = json!({ "argv": taking.argv, "tty": taking.tty.is_some() });
        given(&mut params, "cwd", taking.cwd.map(Value::from));
        given(&mut params, "env", taking.env.map(|one| json!(one)));
        given(&mut params, "winsize", taking.tty.map(|one| json!(one)));
        let cog = Some(taking.cog).filter(|one| !one.is_empty());
        given(&mut params, "cog", cog.map(Value::from));
        given(&mut params, "fence", taking.fence);
        given(&mut params, "cred", taking.cred);
        given(&mut params, "home", taking.home);
        given(&mut params, "callbacks", taking.callbacks.map(Value::from));
        let clis = Some(taking.clis).filter(|one| !one.is_empty());
        given(&mut params, "clis", clis.map(Value::from));
        given(&mut params, "preload", taking.preload.map(Value::from));
        let (session, whole) = (session.clone(), taking.whole);
        carried(async move {
            let said = session.call("turns.start", params).await?;
            let running = Running::started(session.clone(), Of::Turn, whole, &said)?;
            Ok(Self {
                session,
                running,
                pid: said["pid"].as_i64().and_then(|one| one.try_into().ok()),
                backend: said["backend"].as_str().unwrap_or_default().to_owned(),
            })
        })
        .await
    }

    /// Copies what the agent kept of it to another machine that agents run on, and answers how
    /// many files that was.
    pub async fn migrate(&self, harness: &str) -> Result<u64, Failure> {
        let params = json!({ "turn": self.running.id(), "to_harness": harness });
        let said = self.session.call("sessions.migrate", params).await?;
        Ok(said["files"].as_u64().unwrap_or_default())
    }
}

//! A rewind of files that a session of any host may be working on.
//!
//! The host asked to rewind knows its own sessions. Before it is asked, every other host here
//! has its turns wait to begin on that machine, and says which are open there already.

use std::path::PathBuf;
use std::sync::Arc;
use std::time::Duration;

use crate::wire::peer::CallError;
use futures_util::future::join_all;
use serde_json::{Value, json};
use tokio::time::{Instant, timeout_at};

use super::hosted::{ANSWERING, accepted};
use super::{Hosted, Hosts, recorded, running};
use crate::desk::{Working, new_hold};
use crate::rpc::RpcError;
use crate::session::lock;

/// How long one that has just gone, or dials again, is let be before it is looked for once more.
const LOOKING: Duration = Duration::from_millis(50);

/// One rewind going: what names it, the machine it is on, or null where it may be any, and every
/// host told of it.
pub(super) struct Hold {
    hold: String,
    on: Value,
    told: Vec<Arc<Hosted>>,
}

impl Hold {
    fn said(&self) -> Value {
        json!({"hold": self.hold, "on": self.on})
    }

    /// Tells a host just taken on, before anything can be started there.
    pub fn tells(&mut self, hosted: &Arc<Hosted>) {
        let _ = hosted.peer.notify("hold", self.said());
        self.told.push(hosted.clone());
    }
}

/// How the turns of one host stand.
enum Stands {
    Working(Vec<Working>),
    /// Its link closed first: it has gone, or dials again.
    Gone,
}

/// A rewind that turns wait for, until this is dropped.
pub struct Rewinding {
    hosts: Arc<Hosts>,
    hold: String,
    /// The turns open on its machine, of every host but the one that rewinds.
    pub working: Value,
}

impl Drop for Rewinding {
    fn drop(&mut self) {
        let mut state = lock(&self.hosts.state);
        let ended = state.holds.iter().position(|one| one.hold == self.hold);
        for one in ended
            .map(|at| state.holds.remove(at).told)
            .into_iter()
            .flatten()
        {
            let _ = one.peer.notify("unhold", json!({ "hold": self.hold }));
        }
    }
}

impl Hosts {
    /// Has every host but the one that is to rewind an environment of its own hold its turns
    /// there: refused with 409 where one cannot say whether it has one open.
    pub async fn rewinds(
        self: &Arc<Self>,
        by: &Arc<Hosted>,
        env: &str,
    ) -> Result<Rewinding, RpcError> {
        let on = match by.peer.call("env_on", json!({ "env": env })).await {
            Ok(said) => accepted(said)?["on"].clone(),
            // Of an earlier release, which does not say: it may be any machine.
            Err(CallError::Refused(_)) => Value::Null,
            Err(CallError::Unsent | CallError::Closed) => {
                return Err(RpcError::conflict(super::CLOSED));
            }
        };
        let hold = new_hold();
        lock(&self.state).holds.push(Hold {
            hold: hold.clone(),
            on: on.clone(),
            told: Vec::new(),
        });
        // From here on it is let go of however this ends.
        let mut rewinding = Rewinding {
            hosts: self.clone(),
            hold,
            working: Value::Null,
        };
        let working = self.works_elsewhere(by, &rewinding.hold).await?;
        if let Some(one) = working.first().filter(|_| on.is_null()) {
            return Err(RpcError::conflict(format!(
                "The host (pid {}) runs an earlier release of hmz, which cannot tell whether {} \
                 of another host is working here; rewind once that turn has ended.",
                by.said["pid"], one.role
            )));
        }
        rewinding.working = json!(working);
        Ok(rewinding)
    }

    /// The turns the other hosts have open, those that dial again meanwhile among them.
    async fn works_elsewhere(
        &self,
        by: &Arc<Hosted>,
        hold: &str,
    ) -> Result<Vec<Working>, RpcError> {
        let until = Instant::now() + ANSWERING;
        let mut heard = vec![by.record.clone()];
        let mut working = Vec::new();
        loop {
            let (said, hosts) = {
                let mut state = lock(&self.state);
                let hosts = state.held.iter().filter(|one| !heard.contains(&one.record));
                let hosts: Vec<_> = hosts.cloned().collect();
                let own = state.holds.iter_mut().find(|one| one.hold == hold);
                let own = own.expect("kept until it is let go of");
                own.told.extend(hosts.iter().cloned());
                (own.said(), hosts)
            };
            let stand = join_all(hosts.iter().map(|one| one.holds(said.clone(), until))).await;
            for (one, stands) in hosts.iter().zip(stand) {
                if let Stands::Working(more) = stands? {
                    working.extend(more);
                    heard.push(one.record.clone());
                }
            }
            let Some(silent) = self.unheard(&heard) else {
                return Ok(working);
            };
            if Instant::now() > until {
                let said = recorded(&silent);
                return Err(unknown(&said["workspace"], &said["pid"]));
            }
            tokio::time::sleep(LOOKING).await;
        }
    }

    /// The record of a runner still running that nothing was heard of; none being started, which
    /// is told as it dials.
    fn unheard(&self, heard: &[PathBuf]) -> Option<PathBuf> {
        let starting: Vec<PathBuf> = {
            let state = lock(&self.state);
            let starting = state.starting.keys();
            let starting = starting.map(|key| self.places.host_record(&key.0, &key.1));
            starting.collect()
        };
        let all = std::fs::read_dir(self.places.machine.join("hosts"));
        let all = all.into_iter().flatten().flatten().map(|one| one.path());
        all.filter(|one| one.extension().is_some_and(|kind| kind == "json"))
            .filter(|one| !heard.contains(one) && !starting.contains(one) && running(one))
            // One an earlier build's process holds never dials here.
            .find(|one| recorded(one).get("workspace").is_some())
    }
}

impl Hosted {
    /// Has its turns wait for a rewind, and answers those open on its machine.
    async fn holds(&self, said: Value, until: Instant) -> Result<Stands, RpcError> {
        let silent = || unknown(&json!(self.workspace), &self.said["pid"]);
        let answered = timeout_at(until, self.peer.call("hold", said)).await;
        match answered.map_err(|_| silent())? {
            Ok(said) => {
                let working = serde_json::from_value(said["working"].clone());
                working.map(Stands::Working).map_err(|_| silent())
            }
            Err(CallError::Unsent | CallError::Closed) => Ok(Stands::Gone),
            Err(CallError::Refused(_)) => self.stands_still().await,
        }
    }

    /// Of a runner of an earlier release, which says no more than whether something is going.
    async fn stands_still(&self) -> Result<Stands, RpcError> {
        let status = self.status().await;
        match (status["state"].as_str(), status["turn"].as_str()) {
            (None, _) => Err(unknown(&json!(self.workspace), &self.said["pid"])),
            (Some("idle"), _) | (_, Some("done")) => Ok(Stands::Working(Vec::new())),
            _ => Err(RpcError::conflict(format!(
                "The host of {} (pid {}) runs an earlier release of hmz, which cannot tell \
                 whether a turn of its is open here; rewind once what it runs has ended.",
                self.workspace, self.said["pid"]
            ))),
        }
    }
}

fn unknown(workspace: &Value, pid: &Value) -> RpcError {
    let workspace = workspace.as_str().unwrap_or("");
    RpcError::conflict(format!(
        "The host of {workspace} (pid {pid}) does not answer, so whether a turn of its is open \
         here is not known, and nothing is rewound."
    ))
}

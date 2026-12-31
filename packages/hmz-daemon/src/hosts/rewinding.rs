//! A rewind of files that a session of any host may be working on.
//!
//! The host asked to rewind knows its own sessions. Before it is asked, every other host here
//! has its turns wait to begin on that machine, and says which are open there already.

use std::path::PathBuf;
use std::sync::Arc;
use std::time::Duration;

use crate::wire::Call;
use crate::wire::peer::{CallError, Pending};
use futures_util::future::join_all;
use serde_json::{Value, json};
use tokio::task::AbortHandle;
use tokio::time::{Instant, timeout_at};

use super::hosted::{ANSWERING, accepted};
use super::{Hosted, Hosts, recorded, running};
use crate::desk::{Working, new_hold};
use crate::rpc::RpcError;
use crate::session::lock;

/// How long one that has just gone, or dials again, is let be before it is looked for once more.
const LOOKING: Duration = Duration::from_millis(50);

/// How often the hosts are told that one is still going: each gives it up after a while.
const RENEWING: Duration = Duration::from_secs(100);

/// How long after its end a host may be waiting for one still: no longer than it waits at all.
const LONGEST: Duration = Duration::from_secs(300);
/// How often a runner that has gone is looked for, whose flow was at one.
const GOING: Duration = Duration::from_secs(1);

/// What is answered of one that is over.
const ENDED: &str = "That rewind is over.";

/// One rewind going: what names it, the machine it is on, or null where it may be any, and every
/// host told of it.
pub(super) struct Hold {
    /// Its own, where the same rewind is told of twice.
    id: String,
    hold: String,
    on: Value,
    /// The record of the host that rewinds, which is told nothing of it.
    by: PathBuf,
    told: Vec<Arc<Hosted>>,
}

impl Hold {
    fn said(&self) -> Value {
        json!({"hold": self.hold, "on": self.on})
    }

    /// Tells a host just taken on, before anything can be started there.
    pub fn tells(&mut self, hosted: &Arc<Hosted>) {
        if hosted.record == self.by {
            return;
        }
        let _ = hosted.peer.notify("hold", self.said());
        self.told.push(hosted.clone());
    }
}

/// A rewind that ended of late.
struct Ended {
    hold: String,
    at: Instant,
    /// Whether its runner said so, and not only went.
    said: bool,
}

/// The rewinds that ended of late, which a host that was dialling did not hear of.
#[derive(Default)]
pub(super) struct Over(Vec<Ended>);

impl Over {
    fn ends(&mut self, hold: &str, said: bool) {
        self.0
            .retain(|one| one.hold != hold && one.at.elapsed() < LONGEST);
        self.0.push(Ended {
            hold: hold.to_owned(),
            at: Instant::now(),
            said,
        });
    }

    /// Whether one is over for good. One that is not goes on, as its runner says.
    fn has(&mut self, hold: &str) -> bool {
        self.0.retain(|one| one.said || one.hold != hold);
        self.0.iter().any(|one| one.hold == hold)
    }

    /// Tells a host just taken on.
    pub fn tells(&self, hosted: &Hosted) {
        for one in self.0.iter().filter(|one| one.at.elapsed() < LONGEST) {
            let _ = hosted.peer.notify("unhold", json!({ "hold": one.hold }));
        }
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
    id: String,
    /// The turns open on its machine, of every host but the one that rewinds.
    pub working: Value,
    /// Has the hosts wait on for one that takes long.
    renews: AbortHandle,
}

impl Drop for Rewinding {
    fn drop(&mut self) {
        self.renews.abort();
        let mut state = lock(&self.hosts.state);
        let Some(at) = state.holds.iter().position(|one| one.id == self.id) else {
            return;
        };
        let ended = state.holds.remove(at);
        // Told of again since, it goes on, and whoever heard of it hears of its end then.
        if let Some(on) = state.holds.iter_mut().find(|one| one.hold == ended.hold) {
            return on.told.extend(ended.told);
        }
        state.over.ends(&ended.hold, false);
        for one in ended.told {
            let _ = one.peer.notify("unhold", json!({ "hold": ended.hold }));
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
        // From here on it is let go of however this ends.
        let mut rewinding = self.holds(by, new_hold(), on.clone());
        let working = self.works_elsewhere(by, &rewinding.id).await?;
        rewinding.working = json!(working);
        if let Some(one) = working.first().filter(|_| on.is_null()) {
            return Err(RpcError::conflict(format!(
                "The host (pid {}) runs an earlier release of hmz, which cannot tell whether {} \
                 of another host is working here; rewind once that turn has ended.",
                by.said["pid"], one.role
            )));
        }
        Ok(rewinding)
    }

    /// Has each host taken on from now on hold its turns on a machine, and every one that
    /// [`Self::works_elsewhere`] asks, until what this answers is dropped.
    fn holds(self: &Arc<Self>, by: &Hosted, hold: String, on: Value) -> Rewinding {
        let id = new_hold();
        lock(&self.state).holds.push(Hold {
            id: id.clone(),
            hold,
            on,
            by: by.record.clone(),
            told: Vec::new(),
        });
        let (hosts, renewed) = (Arc::downgrade(self), id.clone());
        let renews = tokio::spawn(async move {
            loop {
                tokio::time::sleep(RENEWING).await;
                let Some(hosts) = hosts.upgrade() else { return };
                hosts.renews(&renewed);
            }
        });
        Rewinding {
            hosts: self.clone(),
            id,
            working: Value::Null,
            renews: renews.abort_handle(),
        }
    }

    fn renews(&self, id: &str) {
        let state = lock(&self.state);
        for one in state.holds.iter().filter(|one| one.id == id) {
            for host in &one.told {
                let _ = host.peer.notify("hold", one.said());
            }
        }
    }

    /// Takes what a runner says of a rewind that a flow of its own asks for: `rewinding` as it is
    /// to begin, and again down each link after that while it goes on; and `rewound` once it is
    /// over, however far it came.
    pub fn rewinds_for(self: &Arc<Self>, by: &Arc<Hosted>, call: Call) {
        let hold = call.params.get("hold").and_then(Value::as_str);
        let hold = hold.unwrap_or("").to_owned();
        if call.method == "rewound" {
            let known = lock(&self.rewinding).remove(&hold);
            let is_known = known.is_some();
            drop(known);
            let mut state = lock(&self.state);
            state.over.ends(&hold, true);
            if !is_known {
                // Begun under a daemon before this one, which had the hosts wait.
                for one in &state.held {
                    let _ = one.peer.notify("unhold", json!({ "hold": hold }));
                }
            }
            drop(state);
            return call.answer(json!({}));
        }
        // Read off a link before the one that its end came down.
        if lock(&self.state).over.has(&hold) {
            return call.fail(RpcError::conflict(ENDED).into());
        }
        let on = call.params.get("on").cloned().unwrap_or(Value::Null);
        let rewinding = self.holds(by, hold.clone(), on);
        let id = rewinding.id.clone();
        let before = lock(&self.rewinding).insert(hold, (by.clone(), rewinding));
        drop(before);
        let (hosts, by) = (self.clone(), by.clone());
        tokio::spawn(async move {
            let working = hosts.works_elsewhere(&by, &id).await;
            let answer = working.map(|working| json!({ "working": working }));
            call.settled(answer.map_err(Into::into));
        });
    }

    /// Has the others wait on for the rewinds of a host whose link has closed, which goes on with
    /// them and dials again; but not once its runner has gone.
    pub(super) fn rewinds_on(self: &Arc<Self>, by: &Arc<Hosted>) {
        let has_any = |hosts: &Self, by: &Arc<Hosted>| {
            let rewinding = lock(&hosts.rewinding);
            rewinding.values().any(|one| Arc::ptr_eq(&one.0, by))
        };
        if !has_any(self, by) {
            return;
        }
        let (hosts, by) = (self.clone(), by.clone());
        tokio::spawn(async move {
            let goes_on = || running(&by.record) && recorded(&by.record)["pid"] == by.said["pid"];
            while has_any(&hosts, &by) && goes_on() {
                tokio::time::sleep(GOING).await;
            }
            // But those it has told of again down another link.
            let over: Vec<_> = {
                let mut rewinding = lock(&hosts.rewinding);
                let its = rewinding.extract_if(|_, one| Arc::ptr_eq(&one.0, &by));
                its.collect()
            };
            drop(over);
        });
    }

    /// The turns the other hosts have open, those that dial again meanwhile among them.
    async fn works_elsewhere(&self, by: &Arc<Hosted>, id: &str) -> Result<Vec<Working>, RpcError> {
        let until = Instant::now() + ANSWERING;
        let mut heard = vec![by.record.clone()];
        let mut working = Vec::new();
        loop {
            let (hosts, asked): (Vec<_>, Vec<_>) = {
                let mut state = lock(&self.state);
                let hosts = state.held.iter().filter(|one| !heard.contains(&one.record));
                let hosts: Vec<_> = hosts.cloned().collect();
                let own = state.holds.iter_mut().find(|one| one.id == id);
                let own = own.ok_or_else(|| RpcError::conflict(ENDED))?;
                own.told.extend(hosts.iter().cloned());
                // Before it can be over, so that no host hears of it after its end.
                let asks = |one: Arc<Hosted>| {
                    let asked = one.peer.request("hold", own.said());
                    (one, asked)
                };
                hosts.into_iter().map(asks).unzip()
            };
            let stand = hosts.iter().zip(asked);
            let stand = join_all(stand.map(|(one, asked)| one.answered(asked, until))).await;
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
    /// What it answers, asked to have its turns wait for a rewind: those open on its machine.
    async fn answered(
        &self,
        asked: Result<Pending, CallError>,
        until: Instant,
    ) -> Result<Stands, RpcError> {
        let silent = || unknown(&json!(self.workspace), &self.said["pid"]);
        let said = timeout_at(until, async { asked?.wait().await }).await;
        match said.map_err(|_| silent())? {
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

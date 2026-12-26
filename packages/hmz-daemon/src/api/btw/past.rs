//! An epic or a chat no host holds, as a side question about it is asked: what ran in it, and
//! where each of its sessions is kept.

use serde_json::{Map, Value, json};
use time::OffsetDateTime;
use time::format_description::well_known::Rfc3339;

use super::prompts::{Progress, Snapshot};
use crate::epic::{
    Agent, Had, chatted, historical, looked_up, read_chat_some, read_some, where_kept,
};
use crate::places::Places;
use crate::rpc::RpcError;

/// One epic or chat that was.
pub struct Past {
    had: Had,
    snapshot: Snapshot,
}

/// How many seconds since the epoch a moment written down is.
fn moment(said: &str) -> Option<f64> {
    let at = OffsetDateTime::parse(said, &Rfc3339).ok()?;
    Some(at.unix_timestamp_nanos() as f64 / 1e9)
}

impl Past {
    /// The one of a name, whichever workspace it ran in: 404 where there is none.
    pub fn find(places: &Places, name: &str) -> Result<Self, RpcError> {
        let none = || RpcError::not_found(format!("There is no epic {name}."));
        if name.is_empty() || name.starts_with('.') || name.contains(['/', '\0']) {
            return Err(none());
        }
        let kept = |chat: bool| looked_up(places, name, chat).ok().flatten();
        // A chat kept as an epic is neither until it is moved.
        let epic = kept(false).filter(|at| !chatted(at));
        let had = epic.and_then(|at| read_some(places, &at));
        let had = had.or_else(|| kept(true).and_then(|at| read_chat_some(&at)));
        had.map(Self::new).ok_or_else(none)
    }

    fn new(had: Had) -> Self {
        let elapsed = moment(&had.ended).zip(moment(&had.began));
        let progress = |one: &Agent| Progress {
            agent: called(one).to_owned(),
            model: one.model.clone(),
            role: one.role.clone(),
            ..Progress::default()
        };
        let snapshot = Snapshot {
            // A chat has no flow to name, and says what it is instead.
            flow: if had.chat {
                "chat".to_owned()
            } else {
                had.flow.clone()
            },
            task: had.task.clone(),
            workspace: had.workspace.clone(),
            elapsed: elapsed.map_or(0.0, |(ended, began)| (ended - began).max(0.0)),
            finished: true,
            agents: had.agents.iter().map(progress).collect(),
            ..Snapshot::default()
        };
        Self { had, snapshot }
    }

    pub fn snapshot(&self) -> &Snapshot {
        &self.snapshot
    }

    /// What a side conversation about a session of it is opened with, as `<agent>/<n>`.
    pub fn opening(&self, key: &str) -> Result<Map<String, Value>, RpcError> {
        let (had, name) = (&self.had, self.had.name());
        if historical(&had.at) {
            let why = format!("{name} was copied as history by hmz migrate.");
            return Err(RpcError::conflict(why));
        }
        let (agent, number) = key.rsplit_once('/').unwrap_or((key, ""));
        let mut opened = had.sessions.iter().filter(|one| one.agent == agent);
        let at = number.parse::<usize>().ok();
        let session = at
            .and_then(|one| opened.nth(one.checked_sub(1)?))
            .ok_or_else(|| RpcError::not_found(format!("{name} opened no session {key}.")))?;
        let ran = had.agents.iter().rfind(|one| called(one) == agent);
        let runs = ran.ok_or_else(|| {
            RpcError::not_found(format!("{name} says nothing of what {agent} ran as."))
        })?;
        let said = json!({
            "runs": runs.spec(), "recall": session.ident, "kept": where_kept(&had.at, session),
            "cwd": had.workspace,
        });
        Ok(said.as_object().cloned().unwrap_or_default())
    }
}

/// What a run calls an agent: its own name, or its role before each had one.
fn called(one: &Agent) -> &str {
    if one.name.is_empty() {
        &one.role
    } else {
        &one.name
    }
}

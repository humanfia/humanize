//! What a chat writes down of itself: how it begins or is gone on in, what it is set to, and what
//! it spent.

use std::path::Path;
use std::sync::{Arc, MutexGuard};

use serde_json::{Map, Value, json};

use super::talk::{Chat, State};
use super::{PERMISSION, preset};
use crate::backup::Keeping;
use crate::epic::{CHATTED, Had, note, unwritten as unsaid};
use crate::lifecycle::logs;
use crate::seam::Failure;
use crate::seam::agent::AgentSession;
use crate::seam::money::Counting;
use crate::seam::record::{ChatBegins, Record};
use crate::seam::run::Running;
use crate::session::lock;

pub(super) fn unwritten(why: &std::io::Error) {
    logs(format_args!("a chat's record cannot be written: {why}"));
}

/// The permission a chat carried on had.
pub(super) fn recorded(before: &Had) -> &str {
    match preset(&json!(before.permission)) {
        Ok(_) => &before.permission,
        Err(_) => PERMISSION,
    }
}

impl Chat {
    /// Writes what the chat is set to now, where it goes on, or logs that it cannot. It takes the
    /// state, let go of before anything is logged: what reads this process's log may ask for this
    /// chat's state.
    pub(super) fn sets(&self, mut state: MutexGuard<'_, State>, said: Map<String, Value>) {
        let said = self.says(&mut state, said);
        drop(state);
        if let Err(why) = said {
            logs(format_args!("a chat's record cannot be written: {why}"));
        }
    }

    /// The same, or says why it is not written, which the state keeps: to be set to it again is
    /// then to have it written.
    pub(super) fn says(&self, state: &mut State, said: Map<String, Value>) -> Result<(), String> {
        // Not once it has ended, whose record says so last.
        if state.ended || said.is_empty() {
            return Ok(());
        }
        let keys: Vec<String> = said.keys().cloned().collect();
        let (written, at) = match (&state.record, &self.spec.resume) {
            (Some(record), _) => (record.write("set", said), record.path()),
            (None, Some(at)) => (note(at, "set", said), at.as_path()),
            (None, None) => return Ok(()),
        };
        let written = written.map_err(|why| unsaid(&why, &at.join(CHATTED)));
        if written.is_ok() {
            state.unsaid.retain(|one| !keys.contains(one));
        } else {
            state.unsaid.extend(keys);
        }
        written
    }

    /// The record of the chat, made or gone on in, and what it was before.
    pub(super) fn written(
        &self,
        task: &str,
        workdir: String,
        before: Option<&Had>,
    ) -> Result<Arc<dyn Record>, Failure> {
        let mut state = lock(&self.state);
        if state.prefer.is_none() {
            let had = before.map(|one| one.prefer.clone());
            state.prefer = had.filter(|one| !one.is_empty());
        }
        // Those of the settings now, whichever a chat carried on was begun with.
        let backup = self.backups.chosen(None).unwrap_or_default();
        let keeps = |at: &Path| Keeping::new(&self.backups, at, &backup, &self.parts.clock);
        let Some(before) = before else {
            let permission = Some(state.permission.clone());
            let role = self.spec.role.is_some();
            // Ai-chan's say so in what is kept of her conversations, and not in their records.
            let record = self.parts.records.chat(ChatBegins {
                task: task.to_owned(),
                workspace: self.spec.workspace.clone(),
                agent: state.agent.to_json(),
                backup: backup.clone(),
                ai: false,
                prefer: state.prefer.clone(),
                permission: permission.filter(|one| !role && one != PERMISSION),
                workdir,
                env: state.env.clone(),
            })?;
            state.keeping = Some(keeps(record.path()));
            state.record = Some(record.clone());
            return Ok(record);
        };
        let record = self.parts.records.reopen(&before.at, task)?;
        state.keeping = Some(keeps(record.path()));
        state.record = Some(record.clone());
        state.standing = false;
        let mut said = Map::new();
        if before
            .agents
            .last()
            .is_none_or(|one| one.spec() != state.agent.spec())
        {
            said.insert("agents".into(), json!([state.agent.to_json()]));
        }
        if let Some(prefer) = state.prefer.as_ref().filter(|one| **one != before.prefer) {
            said.insert("prefer".into(), json!(prefer));
        }
        if self.spec.role.is_none() && state.permission != recorded(before) {
            said.insert("permission".into(), json!(state.permission));
        }
        if !state.env.is_empty() && state.env != before.env {
            said.insert("env".into(), json!(state.env));
        }
        self.sets(state, said);
        Ok(record)
    }

    /// Closes a conversation, which is a session closed for the chat's backups.
    pub(super) async fn closes(&self, session: &Arc<dyn AgentSession>) {
        session.close().await;
        if let Some(keeping) = &lock(&self.state).keeping {
            keeping.closed();
        }
    }

    /// Writes what this opening of the chat spent, which lasts a crash of the machine.
    pub(super) fn spent(&self, record: &Arc<dyn Record>) {
        let usage = self.usage();
        let mut said = Map::new();
        if usage.counting > Counting::Unknown && usage.cost.is_finite() && usage.cost >= 0.0 {
            let exact = usage.counting == Counting::Exact;
            let name = if exact { "cost" } else { "accounted_cost" };
            said.insert(name.into(), json!(usage.cost));
        }
        said.insert("output_tokens".into(), json!(usage.output_tokens));
        said.insert("seconds".into(), json!(usage.duration));
        if let Err(why) = record.keep("usage", said) {
            unwritten(&why);
        }
    }
}

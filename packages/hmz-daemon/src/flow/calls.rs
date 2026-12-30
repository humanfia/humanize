//! What a call does beside its agents and environments: ends, runs out of time, keeps state,
//! says how far it is, and registers files.

use std::io::Write;
use std::sync::Arc;
use std::time::Duration;

use crate::wire::flow::{
    ArtifactAddParams, CallEndParams, CallExpireParams, CallProgressParams, Cause, ErrorKind,
    ProfileWriteParams, WorkerCall,
};
use serde_json::{Map, json};

use super::artifacts::Artifact;
use super::epic::Epic;
use super::failing::failure;
use super::scan;
use super::tree::{Call, Writes};
use crate::epic::unwritten;
use crate::lifecycle::logs;
use crate::seam::Failure;
use crate::seam::record::Ending;
use crate::session::lock;

/// How long the end of a call, or of the epic, waits for what is let go of.
pub const REAP: Duration = Duration::from_secs(30);
/// Where a flow was as it ran, in the epic's directory.
const PROFILE: &str = "flow-profile.jsonl";

fn lost(canonical: &str, why: impl std::fmt::Display) -> Failure {
    failure(ErrorKind::FlowRuntimeError, format!("{canonical}: {why}"))
}

/// Does what waits on a disk where nothing else waits for it.
pub async fn away<T: Send + 'static>(
    work: impl FnOnce() -> T + Send + 'static,
) -> Result<T, Failure> {
    let done = tokio::task::spawn_blocking(work).await;
    done.map_err(|why| Failure::unanswered(&why))
}

/// How deep a value kept may be nested: within the line that holds it, no deeper than whoever
/// picks the epic up reads.
const DEEPEST: usize = crate::epic::DEEPEST - 1;

impl Epic {
    pub async fn ends(&self, said: &CallEndParams) -> Result<(), Failure> {
        let call = self.call(&said.call)?;
        let Some(flow) = &call.flow else {
            let why = "The run's own call is not a flow's to end.";
            return Err(failure(ErrorKind::Conflict, why));
        };
        if !self.ended(&call) {
            if self.ending.is_cancelled() {
                // Ended for the flow, as the run was: it is as the worker asks.
                return Ok(());
            }
            let why = format!("{}: the call has ended already", flow.canonical);
            return Err(failure(ErrorKind::Conflict, why));
        }
        self.closes_out(&call, said.ok, said.cause);
        self.changed();
        let (me, ended) = (self.own(), call.clone());
        let releasing = self.reaps(async move {
            me.over(&ended).await;
            me.cleaned(&ended).await;
        });
        tokio::select! {
            _ = releasing => {}
            () = self.parts.clock.sleep(REAP) => {
                let canonical = &flow.canonical;
                logs(format_args!("{canonical}: cleaning up took longer than 30 s; it goes on"));
            }
        }
        Ok(())
    }

    /// Writes down that a call is over, and what one that did not return ended by: as its worker
    /// says, or else by what is known of it here.
    pub fn closes_out(&self, call: &Call, ok: bool, cause: Option<Cause>) {
        if let Some(journal) = self.journal.get() {
            journal.end(call.journaled, ok);
        }
        let out = !ok
            && cause.map_or_else(
                || {
                    let live = lock(&call.live);
                    live.expired || live.spent_out
                },
                |cause| cause == Cause::Spent,
            );
        let gave_up = match cause {
            None => self.stopping.is_cancelled(),
            Some(cause) => cause == Cause::Cancelled,
        };
        // Whoever called it meets the same, and ends by it where nothing of its own catches it.
        if let Some(above) = call.parent.as_ref().filter(|_| out) {
            above.runs_out();
        }
        let Writes::Own(record) = lock(&call.writes).clone() else {
            return;
        };
        let how = if ok {
            Ending::Done
        } else if out || gave_up {
            Ending::Stopped
        } else {
            // What it raised is the worker's own, which says only that it did.
            Ending::Failed(String::new())
        };
        if let Err(why) = record.end(how) {
            logs(format_args!(
                "the end of a flow could not be written down: {why}"
            ));
        }
    }

    /// Has the worker told once a call's own deadline passes: at once, or, where that is
    /// graceful, once no turn under the call is under way.
    pub fn arms(&self, call: &Arc<Call>) {
        let own = call.own.as_ref().and_then(|own| own.duration);
        let (Some(own), Some(until)) = (own, call.deadline) else {
            return;
        };
        let canonical = match &call.flow {
            Some(flow) => flow.canonical.clone(),
            None => self.canonical().to_owned(),
        };
        let (clock, talk, call) = (self.parts.clock.clone(), self.talk().clone(), call.clone());
        tokio::spawn(async move {
            let left = until.saturating_duration_since(clock.now());
            let mut passing = clock.sleep(left);
            let mut passed = false;
            loop {
                let moved = call.moved.notified();
                tokio::pin!(moved);
                moved.as_mut().enable();
                {
                    let mut live = lock(&call.live);
                    if live.ended {
                        return;
                    }
                    if passed && (!own.graceful || live.turns == 0) {
                        live.expired = true;
                        break;
                    }
                }
                tokio::select! {
                    () = &mut passing, if !passed => passed = true,
                    () = moved => {}
                }
            }
            talk.tells(WorkerCall::CallExpire(CallExpireParams {
                call: format!("c{}", call.number),
                message: format!("{canonical}: its budget's duration is spent"),
            }));
        });
    }

    pub fn progresses(&self, said: &CallProgressParams) -> Result<(), Failure> {
        let call = self.call(&said.call)?;
        {
            let mut live = lock(&call.live);
            live.done = Some(said.done.0);
            if let Some(total) = said.total {
                live.total = Some(total.0);
            }
        }
        self.changed();
        Ok(())
    }

    /// Keeps a value of a call's state, or deletes one: on disk once this answers. A call that
    /// is over may still say what it leaves behind, until the epic is.
    pub async fn state(&self, id: &str, key: String, value: Option<String>) -> Result<(), Failure> {
        let call = self.call(id)?;
        let canonical = call.canonical();
        if self.root.get().is_none_or(|root| lock(&root.live).ended) {
            let why = format!("{canonical}: the run has ended");
            return Err(failure(ErrorKind::FlowCancelled, why));
        }
        if !call.flow.as_ref().is_some_and(|flow| flow.resumable) {
            return Err(lost(canonical, "it is not resumable, and keeps no state"));
        }
        let value = value.map(|value| {
            // One line of the journal holds it: a line break in JSON is only ever between two
            // parts of it, where a space says the same.
            let value = value.replace(['\n', '\r'], " ");
            scan::is_json(&value).then_some(value)
        });
        if let Some(Some(value)) = &value
            && scan::depth(value) > DEEPEST
        {
            // Kept, it would keep every later run from going on from this one.
            let why = format!("the value of {key:?} is nested deeper than {DEEPEST}");
            return Err(lost(canonical, why));
        }
        let value = match value {
            Some(None) => return Err(lost(canonical, format!("the value of {key:?} is no JSON"))),
            Some(value) => value,
            None => None,
        };
        // An epic that cannot be picked up keeps none, for a flow that could be.
        let Some(journal) = self.journal.get().cloned() else {
            return Ok(());
        };
        let id = call.journaled;
        away(move || match value {
            Some(value) => journal.set(id, &key, &value),
            None => journal.delete(id, &key),
        })
        .await?
    }

    pub async fn registers(&self, said: ArtifactAddParams) -> Result<(), Failure> {
        let call = self.call(&said.call)?;
        call.goes_on()?;
        let canonical = call.canonical().to_owned();
        let data = said.data.decode();
        let data = data.map_err(|why| failure(ErrorKind::InvalidParams, why.to_string()))?;
        let (Some(run), Some(record)) = (self.record.get().cloned(), self.written_in(&call)) else {
            let why = "this run keeps nothing, so it can register no files";
            return Err(lost(&canonical, why));
        };
        let me = self.own();
        away(move || {
            let records = |one: &Artifact| {
                let mut line = Map::new();
                line.insert("name".to_owned(), json!(one.name));
                line.insert("size".to_owned(), json!(one.size));
                line.insert("digest".to_owned(), json!(one.digest));
                let wrote = record.write("artifact", line);
                wrote.map_err(|why| unwritten(&why, &record.file()))
            };
            let mut artifacts = lock(&me.artifacts);
            let kept = artifacts.keeps(run.path(), &said.name, &data, records);
            kept.map_err(|why| lost(&canonical, why))
        })
        .await?
    }

    pub async fn profiles(&self, said: ProfileWriteParams) -> Result<(), Failure> {
        let unasked = || lost(self.canonical(), "no profile of it was asked for");
        let run = self.record.get().filter(|_| self.launch.profile_flow);
        let at = run.ok_or_else(unasked)?.path().join(PROFILE);
        let canonical = self.canonical().to_owned();
        away(move || {
            let mut out = Vec::new();
            for one in &said.samples {
                let line = json!({"t": one.t, "dt": one.dt, "stack": one.stack});
                let line = crate::wire::pyjson::dumps(&line, crate::wire::pyjson::Style::DEFAULT);
                out.extend_from_slice(line.as_bytes());
                out.push(b'\n');
            }
            let file = std::fs::OpenOptions::new()
                .create(true)
                .append(true)
                .open(at);
            let wrote = file.and_then(|mut file| file.write_all(&out));
            wrote.map_err(|why| lost(&canonical, why))
        })
        .await?
    }
}

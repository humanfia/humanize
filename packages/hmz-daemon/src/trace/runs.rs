//! The traces and timelines of the epics of this machine, as clients ask for them.

use std::collections::VecDeque;
use std::io::Write;
use std::path::PathBuf;
use std::sync::{Arc, Mutex};

use hmz_wire::pyjson::{Style, dumps};
use serde_json::{Map, Value, json};
use time::OffsetDateTime;
use time::macros::format_description;

use super::collector::{ALWAYS, Gathered, Window, gather};
use super::drivers::Drivers;
use super::record;
use super::timeline::Timeline;
use super::{chrome, profile, timeline, when};
use crate::api::{DaemonApp, Part};
use crate::epic::{self, Had, Kept, TRACES, strerror};
use crate::places::Places;
use crate::rpc::RpcError;
use crate::seam::Failure;
use crate::session::lock;

/// How many epics' transcripts are kept read, and how many timelines laid out.
const KEPT: usize = 4;

/// The last few of something read of an epic, each with the stamp its records had.
struct Last<T>(VecDeque<(PathBuf, Option<Vec<i64>>, Arc<T>)>);

impl<T> Default for Last<T> {
    fn default() -> Self {
        Self(VecDeque::new())
    }
}

impl<T> Last<T> {
    fn keep(&mut self, at: PathBuf, stamp: Option<Vec<i64>>, held: Arc<T>) {
        self.0.retain(|one| one.0 != at);
        self.0.push_back((at, stamp, held));
        while self.0.len() > KEPT {
            self.0.pop_front();
        }
    }

    fn last(&self, of: &Had) -> Option<Arc<T>> {
        let found = self.0.iter().find(|one| one.0 == of.at);
        found.map(|one| one.2.clone())
    }

    /// What was read of an epic whose records are as they were.
    fn of(&self, of: &Had, stamp: Option<&Vec<i64>>) -> Option<Arc<T>> {
        let found = self.0.iter().find(|one| one.0 == of.at);
        let found = found.filter(|one| stamp.is_some() && one.1.as_ref() == stamp);
        found.map(|one| one.2.clone())
    }
}

/// What is drawn of the epics, read again only where their records have changed.
pub struct Runs {
    places: Places,
    drivers: Arc<Drivers>,
    transcripts: Mutex<Last<Value>>,
    timelines: Mutex<Last<Timeline>>,
}

/// A trace, as it is written.
pub struct Traced {
    pub filename: String,
    pub text: String,
    /// Where the epic keeps it, for one to be kept.
    pub at: Option<PathBuf>,
}

impl Part for Runs {
    fn new(app: &DaemonApp) -> Self {
        Self {
            places: app.places.clone(),
            drivers: app.part(),
            transcripts: Mutex::default(),
            timelines: Mutex::default(),
        }
    }
}

fn unread(why: &Failure) -> RpcError {
    RpcError::internal(why.message.clone())
}

/// Carries out what takes a while on a thread that may.
async fn apart<T: Send + 'static>(
    does: impl FnOnce() -> T + Send + 'static,
) -> Result<T, RpcError> {
    let done = tokio::task::spawn_blocking(does).await;
    done.map_err(|why| RpcError::internal(why.to_string()))
}

impl Runs {
    /// An epic by its name, of whichever workspace it ran in.
    pub async fn named(&self, name: &str) -> Result<Had, RpcError> {
        let (places, of) = (self.places.clone(), name.to_owned());
        let found = apart(move || record::find(&places, &of));
        match found.await? {
            Ok(Some(ran)) => Ok(ran),
            Ok(None) => Err(RpcError::not_found(format!("There is no epic {name}."))),
            Err(why) => {
                let why = strerror(&why);
                let why = format!("The record of epic {name} cannot be read: {why}.");
                Err(RpcError::with_data(503, why, json!({"unreadable": true})))
            }
        }
    }

    /// An epic's trace, of the times asked for, and whether no harness was left out of it.
    async fn gathered(&self, ran: &Had, window: Window) -> Result<(Value, bool), RpcError> {
        let kept = record::kept(ran, &self.places.data);
        let sessions = gather(&self.drivers.reading(), ran, &kept, window).await;
        let Gathered { sessions, whole } = sessions.map_err(|why| unread(&why))?;
        let ran = ran.clone();
        let trace = apart(move || {
            let (since, until) = window;
            let mut programs = profile::programs(&ran.at);
            programs.retain(|one| one.ended >= since && one.began <= until);
            let mut samples = profile::samples(&ran.at);
            samples.retain(|one| one.t + one.dt >= since && one.t <= until);
            let names = record::opened(&ran).into_iter().flat_map(|one| one.1);
            let names: Vec<String> = names.collect();
            chrome::build(&sessions, &names, &programs, &samples)
        });
        Ok((trace.await?, whole))
    }

    /// What each session of an epic, or of a chat, said and did.
    pub async fn transcripts(&self, ran: &Had) -> Result<Arc<Value>, RpcError> {
        Ok(self.transcribed(ran).await?.0)
    }

    /// The same, and whether no harness was left out of it.
    pub async fn transcribed(&self, ran: &Had) -> Result<(Arc<Value>, bool), RpcError> {
        let stamp = record::stamp(&ran.at);
        if let Some(held) = lock(&self.transcripts).of(ran, stamp.as_ref()) {
            return Ok((held, true));
        }
        let (trace, whole) = self.gathered(ran, ALWAYS).await?;
        let held = Arc::new(transcribed(&trace));
        // The logs of one that goes on are still being written, and a harness that was left out
        // may be read the next time.
        if whole && !ran.ended.is_empty() {
            lock(&self.transcripts).keep(ran.at.clone(), stamp, held.clone());
        }
        Ok((held, whole))
    }

    /// What a session that nobody opened here said and did, and each subagent of it, by the logs
    /// in its harness's own home.
    pub async fn session(&self, harness: &str, ident: &str) -> Result<Value, RpcError> {
        let one = Kept {
            backend: harness.to_owned(),
            ident: ident.to_owned(),
            agent: harness.to_owned(),
            ..Kept::default()
        };
        let of = Had {
            sessions: vec![one],
            ..Had::default()
        };
        let sessions = gather(&self.drivers.reading(), &of, &[], ALWAYS).await;
        let Gathered { sessions, .. } = sessions.map_err(|why| unread(&why))?;
        let names = [ident.to_owned()];
        apart(move || transcribed(&chrome::build(&sessions, &names, &[], &[]))).await
    }

    /// An epic's trace of some times, in the words of whoever asks, and where it is to be kept.
    pub async fn traced(
        &self,
        ran: &Had,
        (start, end): (&str, &str),
        keep: bool,
    ) -> Result<Traced, RpcError> {
        let said = [start, end].into_iter().filter(|one| !one.is_empty());
        let said: Vec<&str> = said.collect();
        let read = when::read(&said).await.map_err(RpcError::internal)?;
        let mut read = said.iter().zip(read);
        let mut bound = |said: &str, none: f64| {
            let Some((said, at)) = (!said.is_empty()).then(|| read.next()).flatten() else {
                return Ok(none);
            };
            let why = || RpcError::bad_request(format!("Cannot parse time: {said}."));
            at.ok_or_else(why)
        };
        let window = (bound(start, ALWAYS.0)?, bound(end, ALWAYS.1)?);
        let (trace, _) = self.gathered(ran, window).await?;
        let text = apart(move || dumps(&trace, Style::TEXT)).await?;
        let stamp = format_description!("[year][month][day]T[hour][minute][second]Z");
        let stamp = OffsetDateTime::now_utc().format(stamp).unwrap_or_default();
        let name = if keep { stamp } else { ran.name() };
        let filename = format!("{name}.trace.json");
        Ok(Traced {
            at: keep.then(|| ran.at.join(TRACES).join(&filename)),
            filename,
            text,
        })
    }

    /// Writes a trace where the epic keeps it.
    pub fn keeps(traced: &Traced) -> Result<(), RpcError> {
        let Some(at) = &traced.at else { return Ok(()) };
        // Written whole or not at all, and read by whom the umask lets.
        let part = format!(".{}.hmz-tmp", uuid::Uuid::new_v4().simple());
        let part = at.with_file_name(part);
        let dir = at.parent().expect("a directory of its epic's");
        let kept = std::fs::create_dir_all(dir)
            .and_then(|()| std::fs::File::create_new(&part))
            .and_then(|mut to| {
                to.write_all(traced.text.as_bytes())?;
                to.sync_all()
            })
            .and_then(|()| std::fs::rename(&part, at));
        kept.map_err(|why| {
            let _ = std::fs::remove_file(&part);
            RpcError::internal(format!("{}: {why}", at.display()))
        })
    }

    /// An epic's timeline, laid out again for one that goes on.
    ///
    /// The last laid out is kept either way: it is what a span's id is an id in.
    pub async fn timeline(&self, ran: &Had) -> Result<Arc<Timeline>, RpcError> {
        let stamp = record::stamp(&ran.at);
        if !ran.ended.is_empty()
            && let Some(held) = lock(&self.timelines).of(ran, stamp.as_ref())
        {
            return Ok(held);
        }
        let kept = record::kept(ran, &self.places.data);
        let sessions = gather(&self.drivers.reading(), ran, &kept, ALWAYS).await;
        let Gathered { sessions, whole } = sessions.map_err(|why| unread(&why))?;
        let of = ran.clone();
        let laid = apart(move || {
            let calls = epic::tree(&of.at);
            let (programs, samples) = (profile::programs(&of.at), profile::samples(&of.at));
            timeline::build(&sessions, &of, &calls, &programs, &samples)
        });
        let laid = Arc::new(laid.await?);
        // With no stamp it is laid out again when next asked for.
        let stamp = stamp.filter(|_| whole);
        lock(&self.timelines).keep(ran.at.clone(), stamp, laid.clone());
        Ok(laid)
    }

    /// One span of the timeline of an epic last laid out, or of one laid out now, where that is
    /// the one it was seen in.
    pub async fn span(&self, ran: &Had, id: &str, layout: &str) -> Result<Value, RpcError> {
        let held = lock(&self.timelines).last(ran);
        let laid = match held {
            Some(laid) => laid,
            None => self.timeline(ran).await?,
        };
        let name = ran.name();
        if !layout.is_empty() && laid.layout() != layout {
            let why = format!("Epic {name} has been laid out again; read it again.");
            return Err(RpcError::conflict(why));
        }
        let span = id.trim().parse().ok().and_then(|id| laid.span(id));
        span.ok_or_else(|| RpcError::not_found(format!("Epic {name} has no span {id}.")))
    }
}

/// What each session of a trace said and did, in the order each first did anything.
pub(super) fn transcribed(trace: &Value) -> Value {
    let events = trace["traceEvents"].as_array().into_iter().flatten();
    let mut agents = Map::new();
    let mut held: Vec<(&str, Value, Vec<Value>)> = Vec::new();
    for event in events {
        let pid = event["pid"].to_string();
        if event["name"] == "process_name" && event["ph"] == "M" {
            agents.insert(pid, event["args"]["name"].clone());
            continue;
        }
        let Some(key) = event["args"]["session"].as_str() else {
            continue;
        };
        if event["ph"] != "X" || event["cat"] == "session" || event["cat"] == "process" {
            continue;
        }
        let mut args = event["args"].as_object().cloned().unwrap_or_default();
        args.shift_remove("session");
        let at = args.shift_remove("at");
        let seconds = |name: &str| event[name].as_i64().unwrap_or(0) as f64 / 1e6;
        let action = json!({
            "category": event["cat"], "name": event["name"], "at": at,
            "start": seconds("ts"), "seconds": seconds("dur"), "args": args,
        });
        match held.iter_mut().find(|one| one.0 == key) {
            Some(one) => one.2.push(action),
            None => {
                let agent = agents.get(&pid).cloned().unwrap_or_else(|| json!(""));
                held.push((key, agent, vec![action]));
            }
        }
    }
    let start = |one: &Value| one["start"].as_f64().unwrap_or(0.0);
    for one in &mut held {
        one.2
            .sort_by(|one, other| start(one).total_cmp(&start(other)));
    }
    held.sort_by(|one, other| start(&one.2[0]).total_cmp(&start(&other.2[0])));
    held.into_iter()
        .map(|(key, agent, actions)| json!({"key": key, "agent": agent, "actions": actions}))
        .collect()
}

//! How the records of runs and chats are made, gone on in, and ended.
//!
//! A new one is made whole where nothing lists it, its lock held and what it began as on disk,
//! and then moved into place: so none is ever there half made, and one going on from another is
//! either there, saying so and claiming it, or not at all.

use std::fs::OpenOptions;
use std::io::{self, ErrorKind, Write};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};

use serde_json::{Map, Value, json};

use super::files::{
    Locked, appended, guard, hold, hold_from_readers, makes, strerror, synced, unwritten,
};
use super::lineage::{ACCOUNTING, SPENT_BEFORE_ACCOUNTED};
use super::reading::SPELLING;
use super::replay::HEADER;
use super::taking::{Taking, Uncarried, claims, taking, unclaimed};
use super::{
    CHATTED, Calls, HELD, JOURNAL, LOCAL, RESUME, SESSIONS, called, event, name_of, named_now,
    under,
};
use crate::api::workspace::resolved;
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::money::Counting;
use crate::seam::record::{ChatBegins, Ending, EpicBegins, Record, Records, SessionLine};
use crate::session::lock;

/// Where the records of this machine are made.
pub struct Making(pub Places);

/// One file of a record, written to by whichever thread a turn runs on.
struct Written {
    at: PathBuf,
    record: String,
    workspace: String,
    /// Shared with the record of every call it makes, however deep.
    calls: Arc<Calls>,
    writing: Mutex<()>,
}

impl Written {
    fn new(at: PathBuf, record: &str, workspace: String) -> Self {
        Self {
            at,
            record: record.to_owned(),
            workspace,
            calls: Arc::new(Calls::new()),
            writing: Mutex::default(),
        }
    }

    fn writes(&self, name: &str, said: Map<String, Value>, lasts: bool) -> io::Result<()> {
        let _alone = lock(&self.writing);
        std::fs::create_dir_all(&self.at)?;
        let said = event(name, said);
        appended(&self.at.join(&self.record), &said, false, lasts)
    }
}

/// A record being written, of a run or a chat, or of a flow a run called.
struct Writing {
    own: Arc<Written>,
    /// Its lock while it goes, or None where it has none; and whether it has ended.
    held: Mutex<(Option<Locked>, bool)>,
    /// The record of what called this flow, and the flow.
    caller: Option<(Arc<Written>, String)>,
}

impl Record for Writing {
    fn path(&self) -> &Path {
        &self.own.at
    }

    fn file(&self) -> PathBuf {
        self.own.at.join(&self.own.record)
    }

    fn write(&self, event: &str, said: Map<String, Value>) -> io::Result<()> {
        self.own.writes(event, said, false)
    }

    fn keep(&self, event: &str, said: Map<String, Value>) -> io::Result<()> {
        self.own.writes(event, said, true)
    }

    fn session(&self, one: &SessionLine) -> io::Result<()> {
        let at = self.path();
        let own = at.join(SESSIONS).join(&one.backend);
        let kept = one.kept.as_ref().unwrap_or(&own);
        // Said from the record's directory for one kept in it, which may be moved whole.
        let kept = match kept.strip_prefix(at) {
            Ok(within) if within.as_os_str().is_empty() => Path::new("."),
            Ok(within) => within,
            Err(_) => kept,
        };
        let provider = if one.provider.is_empty() {
            LOCAL
        } else {
            &one.provider
        };
        let mut said = Map::new();
        said.insert("agent".into(), json!(one.agent));
        said.insert("backend".into(), json!(one.backend));
        said.insert("provider".into(), json!(provider));
        said.insert("session".into(), json!(one.ident));
        let name = called(&one.agent, &one.backend, &one.provider, &one.ident);
        said.insert("name".into(), json!(name));
        said.insert("where".into(), json!(kept.to_string_lossy()));
        for (key, value) in [("parent", &one.parent), ("harness", &one.harness)] {
            if !value.is_empty() {
                said.insert(key.into(), json!(value));
            }
        }
        if let Some(holder) = &one.holder {
            said.insert("holder".into(), holder.clone());
        }
        self.write("opened", said)
    }

    fn held(&self, one: &SessionLine) -> io::Result<()> {
        // The line says a holder: one that cannot be said has none to write.
        let Some(holder) = &one.holder else {
            return Ok(());
        };
        let name = called(&one.agent, &one.backend, &one.provider, &one.ident);
        let mut said = Map::new();
        said.insert("name".into(), json!(name));
        said.insert("holder".into(), holder.clone());
        self.write("held", said)
    }

    fn called(
        &self,
        flow: &str,
        task: &str,
        resumable: bool,
        files: Option<&str>,
    ) -> io::Result<Arc<dyn Record>> {
        if self.own.record == CHATTED {
            return Err(io::Error::other("a chat calls no flow"));
        }
        // Of the flow and of this call of it: one called twice is two runs of it.
        let record = self.own.calls.named(flow);
        let mut said = Map::new();
        said.insert("flow".into(), json!(flow));
        said.insert("task".into(), json!(task));
        said.insert("epic".into(), json!(record));
        self.write("called", said)?;
        let (at, workspace) = (self.own.at.clone(), self.own.workspace.clone());
        let own = Written {
            calls: self.own.calls.clone(),
            ..Written::new(at, &record, workspace)
        };
        let mut began = Map::new();
        began.insert("flow".into(), json!(flow));
        began.insert("task".into(), json!(task));
        began.insert("workspace".into(), json!(own.workspace));
        began.insert("resumable".into(), json!(resumable));
        began.insert("under".into(), json!(self.own.record));
        if let Some(files) = files {
            began.insert("files".into(), json!(files));
        }
        own.writes("began", began, false)?;
        Ok(Arc::new(Self {
            own: Arc::new(own),
            held: Mutex::default(),
            caller: Some((self.own.clone(), flow.to_owned())),
        }))
    }

    fn end(&self, how: Ending) -> io::Result<()> {
        let mut held = lock(&self.held);
        if held.1 {
            return Ok(());
        }
        held.1 = true;
        let (how, error) = match how {
            Ending::Done => ("done", String::new()),
            Ending::Stopped => ("stopped", String::new()),
            Ending::Exceeded(error) => ("stopped", error),
            Ending::Failed(error) => ("failed", error),
        };
        let mut said = Map::new();
        said.insert("how".into(), json!(how));
        // Which error a call ended with is its caller's to say, which may go on after it.
        if !error.is_empty() && self.caller.is_none() {
            said.insert("error".into(), json!(error));
        }
        let ended = self.write("ended", said);
        // Let go of once it says how it ended, and however that went.
        held.0 = None;
        let Some((caller, flow)) = &self.caller else {
            return ended;
        };
        ended?;
        let mut said = Map::new();
        said.insert("flow".into(), json!(flow));
        said.insert("epic".into(), json!(self.own.record));
        caller.writes("returned", said, false)
    }
}

fn unmade(why: &io::Error, at: &Path) -> Failure {
    let why = unwritten(why, at);
    Failure::new("InternalError", format!("The record cannot be made: {why}"))
}

/// Why a record was not made.
enum Unmade {
    Failed(io::Error),
    Refused(Uncarried),
}

impl From<io::Error> for Unmade {
    fn from(why: io::Error) -> Self {
        Self::Failed(why)
    }
}

impl Making {
    /// Makes a new record of `began`, in the directory `kept` those of its workspace are in.
    fn made(
        &self,
        kept: &Path,
        record: &str,
        workspace: String,
        began: Map<String, Value>,
        from: Option<&Taking>,
    ) -> Result<Writing, Unmade> {
        let name = named_now();
        let which = hex::encode(rand::random::<[u8; 4]>());
        // One level down in a directory named with a dot, which nothing lists.
        let staging = kept.join(format!(".{name}.{which}"));
        let (at, place) = (staging.join(&name), kept.join(&name));
        makes(kept, 0o777)?;
        std::fs::create_dir(&staging)?;
        let mut held = None;
        let made = staged(&at, record, began, from, &mut held).and_then(|()| {
            std::fs::rename(&at, &place)?;
            let placed = lasts(kept, &name, from);
            // Taken out of place again before anything ran in it, unless it is claimed for, or
            // may be: then it is the epic going on from that one.
            if placed.is_err() && from.is_none_or(|one| unclaimed(&one.source, &name)) {
                let _ = std::fs::rename(&place, &at);
            }
            placed
        });
        if let Err(why) = made {
            drop(held);
            let _ = std::fs::remove_dir_all(&staging);
            return Err(why);
        }
        let _ = std::fs::remove_dir(&staging);
        Ok(Writing {
            own: Arc::new(Written::new(place, record, workspace)),
            held: Mutex::new((held, false)),
            caller: None,
        })
    }

    /// Makes a new epic's record as [`Records::epic`] does. One that picks another up asks
    /// `holds` first, of that one as it was found and while no other can pick it up: whatever it
    /// refuses leaves nothing of the new one, and that one as it was.
    pub fn epic_where(
        &self,
        begins: EpicBegins,
        holds: impl FnOnce(&Taking) -> Result<(), Failure>,
    ) -> Result<Arc<dyn Record>, Failure> {
        let here = resolved(&begins.workspace);
        let from = match &begins.resumes {
            None => None,
            Some(source) => {
                let mut flows = vec![begins.git_ref.clone(), begins.flow.clone()];
                flows.retain(|one| !one.is_empty());
                let from = taking(&self.0, source, Path::new(&here), &flows)?;
                holds(&from)?;
                Some(from)
            }
        };
        let began = began(&begins, &here, from.as_ref());
        let kept = under(&self.0.epics_dir(), Path::new(&here));
        let made = self.made(&kept, JOURNAL, here, began, from.as_ref());
        match (made, from) {
            (Ok(made), _) => Ok(Arc::new(made)),
            (Err(Unmade::Refused(why)), _) => Err(why.into()),
            (Err(Unmade::Failed(why)), None) => Err(unmade(&why, &kept)),
            (Err(Unmade::Failed(why)), Some(from)) => {
                let why = format!(
                    "{} cannot be resumed: the epic going on from it could not be made ({})",
                    name_of(&from.source),
                    strerror(&why)
                );
                Err(Uncarried::Stands(why).into())
            }
        }
    }
}

/// Writes a new record in the directory it is made in, its lock held in `held`.
fn staged(
    at: &Path,
    record: &str,
    mut began: Map<String, Value>,
    from: Option<&Taking>,
    held: &mut Option<Locked>,
) -> Result<(), Unmade> {
    std::fs::create_dir(at)?;
    *held = hold(&at.join(HELD), true)?;
    let resumable = began.get("resumable") == Some(&Value::Bool(true));
    let begins = match from {
        Some(_) if held.is_none() => return Err(unholdable(from)),
        Some(from) => Some(from.journal.as_slice()),
        // From the first, saving nothing yet: so that one which is not there is progress lost,
        // and never progress none was saved of.
        None => (record == JOURNAL && resumable).then_some(HEADER),
    };
    if let Some(begins) = begins {
        let mut journal = OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(at.join(RESUME))?;
        journal.write_all(begins)?;
        journal.sync_all()?;
    }
    if record == JOURNAL
        && let Some(lock) = held
    {
        match guard(lock) {
            Ok(said) => {
                began.insert("held".into(), Value::Object(said));
            }
            // One that cannot say which file its lock is has none.
            Err(_) => {
                *held = None;
                match std::fs::remove_file(at.join(HELD)) {
                    Err(why) if why.kind() != ErrorKind::NotFound => return Err(why.into()),
                    _ if from.is_some() => return Err(unholdable(from)),
                    _ => {}
                }
            }
        }
    }
    let to = at.join(record);
    appended(&to, &event("began", began), false, false)?;
    if record == JOURNAL {
        // One that says nothing of what it spent is never read as having spent nothing.
        let mut spent = Map::new();
        spent.insert("cost".into(), json!(0.0));
        spent.insert("output_tokens".into(), json!(0));
        spent.insert("seconds".into(), json!(0.0));
        appended(&to, &event("spending", spent), false, false)?;
    }
    synced(&to)?;
    synced(at)?;
    Ok(())
}

/// Makes a record in place last a crash, and claims the epic it goes on from.
fn lasts(kept: &Path, name: &str, from: Option<&Taking>) -> Result<(), Unmade> {
    let lasts = synced(kept);
    let Some(from) = from else {
        // Whether or not its name lasts a crash, the run is had.
        return Ok(());
    };
    // Before the claim: none may name an epic a crash took away.
    lasts?;
    if claims(&from.source, name)? {
        return Ok(());
    }
    let why = format!(
        "{} cannot be resumed: it was picked up already, as this was",
        name_of(&from.source)
    );
    Err(Unmade::Refused(Uncarried::Stands(why)))
}

fn unholdable(from: Option<&Taking>) -> Unmade {
    let name = from.map_or(String::new(), |one| name_of(&one.source));
    Unmade::Refused(Uncarried::Stands(format!(
        "{name} cannot be resumed: the epic going on from it cannot hold its lock, so nothing \
         could tell whether it goes on"
    )))
}

/// What an epic's `began` says, but for which file its lock is.
fn began(begins: &EpicBegins, workspace: &str, from: Option<&Taking>) -> Map<String, Value> {
    let mut said = Map::new();
    let mut say = |name: &str, value: Value| {
        said.insert(name.to_owned(), value);
    };
    say("kind", json!("flow"));
    say("flow", json!(begins.flow));
    say("task", json!(begins.task));
    say("workspace", json!(workspace));
    say("pid", json!(std::process::id()));
    say("resumable", json!(begins.resumable));
    if !begins.attempt.is_empty() {
        say("attempt", json!(begins.attempt));
    }
    if !begins.git_ref.is_empty() {
        say("ref", json!(begins.git_ref));
    }
    if let Some(from) = from {
        say("picked_up", json!(name_of(&from.source)));
        let exact = from.spent.filter(|one| one.counting == Counting::Exact);
        say("spent_before", json!(exact.map(|one| one.cost)));
        let accounted = from.spent.filter(|one| one.counting == Counting::Accounted);
        if let Some(accounted) = accounted {
            say(SPENT_BEFORE_ACCOUNTED, json!(accounted.cost));
        }
    }
    if from.is_none_or(|one| one.certified) {
        say("cost_accounting", json!(ACCOUNTING));
    }
    say("agents", json!(begins.agents));
    say("envs", json!(begins.envs));
    if let Some(used) = begins.used.as_ref().filter(|used| **used != begins.envs) {
        say("used", json!(used));
    }
    let params = begins.params.as_object();
    say("params", json!(params.cloned().unwrap_or_default()));
    if let Some(budget) = &begins.budget {
        say("budget", budget.clone());
    }
    for (name, set) in [
        ("profile_flow", begins.profile_flow),
        ("profile_environment", begins.profile_environment),
    ] {
        if set {
            say(name, json!(true));
        }
    }
    if !begins.backup.is_empty() {
        say("backup", json!(begins.backup));
    }
    if !begins.commits.is_empty() {
        say("commits", json!(begins.commits));
    }
    if let Some(files) = &begins.files {
        say("files", json!(files));
    }
    if begins.ai {
        say("ai", json!(true));
    }
    say("spelling", json!(SPELLING));
    said
}

impl Records for Making {
    fn chat(&self, begins: ChatBegins) -> Result<Arc<dyn Record>, Failure> {
        let here = resolved(&begins.workspace);
        let mut began = Map::new();
        began.insert("task".into(), json!(begins.task));
        began.insert("workspace".into(), json!(here));
        began.insert("pid".into(), json!(std::process::id()));
        began.insert("agents".into(), json!([begins.agent]));
        if !begins.backup.is_empty() {
            began.insert("backup".into(), json!(begins.backup));
        }
        if begins.ai {
            began.insert("ai".into(), json!(true));
        }
        for (key, value) in [
            ("prefer", begins.prefer.as_deref().unwrap_or("")),
            ("permission", begins.permission.as_deref().unwrap_or("")),
            ("workdir", &begins.workdir),
            ("env", &begins.env),
        ] {
            if !value.is_empty() {
                began.insert(key.into(), json!(value));
            }
        }
        let kept = under(&self.0.chats_dir(), Path::new(&here));
        match self.made(&kept, CHATTED, here, began, None) {
            Ok(made) => Ok(Arc::new(made)),
            Err(Unmade::Failed(why)) => Err(unmade(&why, &kept)),
            Err(Unmade::Refused(why)) => Err(why.into()),
        }
    }

    fn reopen(&self, chat: &Path, task: &str) -> Result<Arc<dyn Record>, Failure> {
        let name = name_of(chat);
        let held = match hold_from_readers(&chat.join(HELD)) {
            Ok(Some(held)) => held,
            // Carried on only by the one process that holds it.
            held => {
                let why = match held {
                    Err(_) => format!("{name} goes on in another process already"),
                    Ok(_) => format!("{name} cannot be carried on: its lock cannot be taken"),
                };
                return Err(Failure::refused(409, why));
            }
        };
        let mut said = Map::new();
        said.insert("task".into(), json!(task));
        said.insert("pid".into(), json!(std::process::id()));
        let at = chat.join(CHATTED);
        let goes = appended(&at, &event("reopened", said), true, false);
        goes.map_err(|why| unmade(&why, &at))?;
        Ok(Arc::new(Writing {
            own: Arc::new(Written::new(chat.to_owned(), CHATTED, String::new())),
            held: Mutex::new((Some(held), false)),
            caller: None,
        }))
    }

    fn epic(&self, begins: EpicBegins) -> Result<Arc<dyn Record>, Failure> {
        let cap = begins.cap.clone();
        self.epic_where(begins, |from| {
            let left = cap.over(from.spent, from.certified, &from.source)?;
            let _ = cap.left.set(left);
            Ok(())
        })
    }
}

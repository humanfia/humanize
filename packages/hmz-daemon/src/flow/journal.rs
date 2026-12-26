//! What a resumable epic keeps of its flow calls, which one picking it up goes on from.

use std::collections::{BTreeMap, HashMap};
use std::fs::{File, OpenOptions};
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, Weak};
use std::time::Duration;

use hmz_wire::flow::ErrorKind;
use serde_json::{Map, Value, json};
use tokio::runtime::Handle;

use super::failing::failure;
use super::scan;
use crate::seam::Failure;
use crate::session::lock;

/// The journal, in the epic's directory.
pub const RESUME: &str = "resume.jsonl";
/// What one is put aside as that could not be written whole.
const LOST: &str = "resume.lost";
const HEADER: &str = r#"{"t":"journal","v":1}"#;
/// How long what is no state write may wait to be written.
const BATCH: Duration = Duration::from_millis(100);

/// One call as a journal left it.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Kept {
    pub id: u64,
    pub parent: u64,
    digest: String,
    seq: u64,
    canonical: String,
    /// The JSON text of each value, in the order the keys were first set.
    pub state: Vec<(String, String)>,
    ended: Option<bool>,
    /// The sessions and temporary directories written down of it, as they stand.
    notes: Vec<String>,
}

/// What an earlier epic left, as the calls of one picking it up are matched against it.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Past {
    pub root: Option<u64>,
    calls: BTreeMap<u64, Kept>,
    order: Vec<u64>,
    under: HashMap<(u64, String), Vec<u64>>,
}

impl Past {
    pub fn last(&self) -> u64 {
        self.calls.keys().next_back().copied().unwrap_or(0)
    }

    pub fn call(&self, id: u64) -> Option<&Kept> {
        self.calls.get(&id)
    }

    /// The call under a parent with a digest that so many of that digest came before.
    pub fn claim(&self, parent: u64, digest: &str, seq: u64) -> Option<&Kept> {
        let under = self.under.get(&(parent, digest.to_owned()))?;
        self.calls.get(under.get(usize::try_from(seq).ok()?)?)
    }

    fn replays(
        &mut self,
        line: &str,
        said: &Map<String, Value>,
        value: Option<&str>,
    ) -> Result<(), String> {
        let number = |name: &str, least: u64| {
            let one = said.get(name).ok_or(format!("it has no {name}"))?;
            let one = one.as_u64().ok_or(format!("{one} is no integer"))?;
            if one < least {
                return Err(format!("{one} is below {least}"));
            }
            Ok(one)
        };
        let text = |name: &str| match said.get(name) {
            Some(Value::String(text)) => Ok(text.clone()),
            Some(other) => Err(format!("{other} is no string")),
            None => Err(format!("it has no {name}")),
        };
        let kind = said.get("t").and_then(Value::as_str).unwrap_or("");
        if kind == "call" {
            let kept = Kept {
                id: number("id", 1)?,
                parent: number("parent", 0)?,
                digest: text("digest")?,
                seq: number("seq", 0)?,
                canonical: if said.contains_key("ref") {
                    text("ref")?
                } else {
                    String::new()
                },
                ..Kept::default()
            };
            let key = (kept.parent, kept.digest.clone());
            let before = self.under.get(&key).map_or(0, Vec::len);
            if self.calls.contains_key(&kept.id)
                || (kept.parent != 0 && !self.calls.contains_key(&kept.parent))
                || (kept.parent == 0 && self.root.is_some())
                || kept.seq != before as u64
            {
                return Err("a call no run makes".to_owned());
            }
            if kept.parent == 0 {
                self.root = Some(kept.id);
            }
            self.under.entry(key).or_default().push(kept.id);
            self.order.push(kept.id);
            self.calls.insert(kept.id, kept);
            return Ok(());
        }
        let noted: &[&str] = match kind {
            "session" => &["role", "harness", "model", "session"],
            "tmp" => &["env", "kind", "name", "chain", "workdir"],
            "set" | "del" | "end" => &[],
            _ => return Err("a record of no kind a run writes down".to_owned()),
        };
        let id = number("id", 1)?;
        let kept = self.calls.get_mut(&id);
        let kept = kept.ok_or("a record of a call never made")?;
        match kind {
            "set" => {
                let key = text("key")?;
                let value = value.ok_or("it has no value")?;
                kept.sets(&key, value.to_owned());
            }
            "del" => {
                let key = text("key")?;
                kept.state.retain(|one| one.0 != key);
            }
            "end" => match said.get("ok") {
                None => kept.ended = Some(true),
                Some(Value::Bool(ok)) => kept.ended = Some(*ok),
                Some(other) => return Err(format!("{other} is no truth value")),
            },
            _ => {
                for name in noted {
                    if said.get(*name).is_some_and(|one| !one.is_null()) {
                        text(name)?;
                    }
                }
                kept.notes.push(line.to_owned());
            }
        }
        Ok(())
    }

    /// Reads a journal: one of no line, or of no call, holds nothing to go on from.
    pub fn read(journal: &[u8]) -> Result<Self, String> {
        let complete = journal.iter().rposition(|one| *one == b'\n').unwrap_or(0);
        let mut past = Self::default();
        let mut at = 0;
        for line in journal[..complete].split(|one| *one == b'\n') {
            if line.is_empty() {
                continue;
            }
            let line = std::str::from_utf8(line).map_err(|_| "a line is not a record")?;
            let (said, value) = scan::record(line).ok_or("a line is not a record")?;
            if at == 0 {
                let is = |name: &str, value: Value| said.get(name) == Some(&value);
                if said.len() != 2 || !is("t", json!("journal")) || !is("v", json!(1)) {
                    return Err("it does not begin as a journal of version 1 does".to_owned());
                }
            } else {
                past.replays(line, &said, value).map_err(|why| {
                    let kind = match said.get("t") {
                        Some(Value::String(kind)) => hmz_wire::pyjson::quoted(kind),
                        Some(other) => other.to_string(),
                        None => "None".to_owned(),
                    };
                    format!("record {at} ({kind}) is no record replay takes ({why})")
                })?;
            }
            at += 1;
        }
        Ok(past)
    }

    /// Reads the journal of an epic to be picked up.
    pub fn of(epic: &Path) -> Result<Self, Failure> {
        let at = epic.join(RESUME);
        let shown = at.display();
        let refused = |why: String| Failure::refused(400, why);
        let held = std::fs::read(&at).map_err(|why| {
            refused(format!(
                "{shown} cannot be read ({why}), so nothing goes on from it"
            ))
        })?;
        let past = Self::read(&held)
            .map_err(|why| refused(format!("{shown} is no journal to go on from: {why}")))?;
        if past.root.is_none() {
            return Err(refused(format!("{shown} holds no call to go on from")));
        }
        Ok(past)
    }

    /// The fewest lines that say the same.
    fn compacted(&self) -> String {
        let mut out = String::new();
        for kept in self.order.iter().filter_map(|id| self.calls.get(id)) {
            let id = kept.id;
            out += &called(id, kept.parent, &kept.digest, kept.seq, &kept.canonical);
            for (key, value) in &kept.state {
                out += &set(id, key, value);
            }
            for note in &kept.notes {
                out += note;
                out.push('\n');
            }
            if let Some(ok) = kept.ended {
                out += &ended(id, ok);
            }
        }
        out
    }
}

impl Kept {
    fn sets(&mut self, key: &str, value: String) {
        match self.state.iter_mut().find(|one| one.0 == key) {
            Some(held) => held.1 = value,
            None => self.state.push((key.to_owned(), value)),
        }
    }
}

fn called(id: u64, parent: u64, digest: &str, seq: u64, canonical: &str) -> String {
    let (digest, canonical) = (json!(digest), json!(canonical));
    format!(
        r#"{{"t":"call","id":{id},"parent":{parent},"digest":{digest},"seq":{seq},"ref":{canonical}}}"#
    ) + "\n"
}

fn set(id: u64, key: &str, value: &str) -> String {
    let key = json!(key);
    format!(r#"{{"t":"set","id":{id},"key":{key},"value":{value}}}"#) + "\n"
}

fn ended(id: u64, ok: bool) -> String {
    format!(r#"{{"t":"end","id":{id},"ok":{ok}}}"#) + "\n"
}

/// One epic's journal, open for appending.
pub struct Journal {
    pub path: PathBuf,
    me: Weak<Self>,
    runtime: Handle,
    writing: Mutex<Writing>,
}

struct Writing {
    /// None once closed.
    file: Option<File>,
    waiting: Vec<u8>,
    /// Whether what waits is to be written soon already.
    due: bool,
    /// Why nothing is kept any more, or "".
    lost: String,
}

/// Writes a file whole, read by whom the umask lets, as every other of an epic is.
fn written(at: &Path, held: &[u8]) -> io::Result<()> {
    let beside = format!(".{RESUME}.{}.hmz-tmp", uuid::Uuid::new_v4().simple());
    let beside = at.with_file_name(beside);
    let made = File::create_new(&beside)
        .and_then(|mut to| {
            to.write_all(held)?;
            to.sync_all()
        })
        .and_then(|()| std::fs::rename(&beside, at));
    if made.is_err() {
        let _ = std::fs::remove_file(&beside);
    }
    made
}

fn synced(directory: &Path) -> io::Result<()> {
    File::open(directory)?.sync_all()
}

impl Journal {
    /// Begins the journal of an epic, with what one it picks up kept.
    pub fn open(epic: &Path, past: Option<&Past>) -> io::Result<Arc<Self>> {
        let path = epic.join(RESUME);
        let held = format!("{HEADER}\n{}", past.map_or(String::new(), Past::compacted));
        written(&path, held.as_bytes())?;
        synced(epic)?;
        let file = OpenOptions::new().append(true).open(&path)?;
        Ok(Arc::new_cyclic(|me| Self {
            path,
            me: me.clone(),
            runtime: Handle::current(),
            writing: Mutex::new(Writing {
                file: Some(file),
                waiting: Vec::new(),
                due: false,
                lost: String::new(),
            }),
        }))
    }

    pub fn call(&self, id: u64, parent: u64, digest: &str, seq: u64, canonical: &str) {
        self.batches(&called(id, parent, digest, seq, canonical));
    }

    pub fn end(&self, id: u64, ok: bool) {
        self.batches(&ended(id, ok));
    }

    /// Writes a session or a temporary directory down.
    pub fn notes(&self, said: &Value) {
        self.batches(&format!("{said}\n"));
    }

    /// Writes down a value set, on disk once this returns. `value` is JSON on one line.
    pub fn set(&self, id: u64, key: &str, value: &str) -> Result<(), Failure> {
        self.keeps(&set(id, key, value))
    }

    pub fn delete(&self, id: u64, key: &str) -> Result<(), Failure> {
        let key = json!(key);
        self.keeps(&(format!(r#"{{"t":"del","id":{id},"key":{key}}}"#) + "\n"))
    }

    /// Keeps nothing from now on, every state write being refused with why.
    pub fn stops(&self, why: &str) {
        let mut writing = lock(&self.writing);
        if writing.lost.is_empty() {
            why.clone_into(&mut writing.lost);
        }
    }

    fn batches(&self, line: &str) {
        let mut writing = lock(&self.writing);
        if writing.file.is_none() || !writing.lost.is_empty() {
            return;
        }
        writing.waiting.extend_from_slice(line.as_bytes());
        if !std::mem::replace(&mut writing.due, true) {
            let me = self.me.clone();
            self.runtime.spawn(async move {
                tokio::time::sleep(BATCH).await;
                if let Some(me) = me.upgrade() {
                    let _ = tokio::task::spawn_blocking(move || me.flushes()).await;
                }
            });
        }
    }

    fn flushes(&self) {
        let mut writing = lock(&self.writing);
        writing.due = false;
        self.writes(&mut writing);
    }

    fn keeps(&self, line: &str) -> Result<(), Failure> {
        let mut writing = lock(&self.writing);
        if writing.file.is_none() {
            let why = format!(
                "the run has ended, and its journal {} with it",
                self.path.display()
            );
            return Err(failure(ErrorKind::FlowCancelled, why));
        }
        if writing.lost.is_empty() {
            writing.waiting.extend_from_slice(line.as_bytes());
            self.writes(&mut writing);
            self.syncs(&mut writing);
        }
        if writing.lost.is_empty() {
            return Ok(());
        }
        Err(failure(ErrorKind::FlowRuntimeError, writing.lost.clone()))
    }

    fn writes(&self, writing: &mut Writing) {
        let waiting = std::mem::take(&mut writing.waiting);
        if waiting.is_empty() {
            return;
        }
        let Some(file) = &mut writing.file else {
            return;
        };
        if let Err(why) = file.write_all(&waiting) {
            self.loses(writing, "written", &why);
        }
    }

    fn syncs(&self, writing: &mut Writing) {
        if let Some(file) = &writing.file
            && writing.lost.is_empty()
            && let Err(why) = file.sync_all()
        {
            self.loses(writing, "synced", &why);
        }
    }

    /// Gives up keeping anything: what made it to the disk is not all the flow was told is kept,
    /// so it is put aside, or, where it cannot be, emptied.
    fn loses(&self, writing: &mut Writing, what: &str, why: &io::Error) {
        if writing.lost.is_empty() {
            let why = strerror(why);
            writing.lost = format!(
                "the run's progress is kept no more: its journal could not be {what} ({why})"
            );
        }
        let aside = std::fs::rename(&self.path, self.path.with_file_name(LOST));
        let under = self.path.parent().unwrap_or(Path::new("/"));
        if aside.and_then(|()| synced(under)).is_err()
            && let Some(file) = &writing.file
        {
            let _ = file.set_len(0).and_then(|()| file.sync_all());
        }
    }

    /// Writes what waits and closes it: whatever is kept after is refused.
    pub fn close(&self) {
        let mut writing = lock(&self.writing);
        self.writes(&mut writing);
        self.syncs(&mut writing);
        writing.file = None;
    }
}

/// What the machine calls an error, as Python's `strerror` does.
fn strerror(why: &io::Error) -> String {
    let said = why.to_string();
    match said.rsplit_once(" (os error ") {
        Some((said, _)) => said.to_owned(),
        None => said,
    }
}

#[cfg(test)]
mod tests {
    use std::os::unix::fs::PermissionsExt;

    use super::*;

    /// What is no state of a flow is on disk soon after, though the flow sets none: a process
    /// killed an hour into a turn leaves its calls and sessions to be picked up.
    #[tokio::test]
    async fn what_waits_is_written_when_its_time_comes() {
        let at = tempfile::tempdir().unwrap();
        let journal = Journal::open(at.path(), None).unwrap();
        journal.call(1, 0, "d", 0, "local/top:FLOW");
        journal.notes(&json!({
            "t": "session", "id": 1, "role": "r", "harness": "h", "model": "m", "session": "s",
        }));
        let read = || std::fs::read(&journal.path).unwrap();
        let written = async {
            while !read().windows(9).any(|one| one == b"\"session\"") {
                tokio::time::sleep(BATCH / 10).await;
            }
        };
        let written = tokio::time::timeout(Duration::from_secs(20), written).await;
        written.expect("it is written though nothing else is");
        let past = Past::read(&read()).unwrap();
        assert_eq!(past.call(1).unwrap().notes.len(), 1);
    }

    #[tokio::test]
    async fn a_journal_is_read_by_whom_the_umask_lets() {
        let at = tempfile::tempdir().unwrap();
        Journal::open(at.path(), None).unwrap().close();
        File::create(at.path().join("other")).unwrap();
        let mode = |name: &str| {
            let of = std::fs::metadata(at.path().join(name)).unwrap();
            of.permissions().mode() & 0o777
        };
        assert_eq!(mode(RESUME), mode("other"));
        let left = std::fs::read_dir(at.path()).unwrap();
        assert_eq!(left.count(), 2, "nothing is left beside it");
    }

    /// What takes nothing that is written to it, as a file of a full disk, and what it says.
    #[cfg(target_os = "linux")]
    fn full() -> (File, &'static str) {
        let full = OpenOptions::new().append(true).open("/dev/full").unwrap();
        (full, "No space left on device")
    }

    /// A Mac has no such file, and refuses what is written to a pipe nobody reads.
    #[cfg(target_os = "macos")]
    fn full() -> (File, &'static str) {
        (nix::unistd::pipe().unwrap().1.into(), "Broken pipe")
    }

    /// REQ-FLOW-023: a journal that cannot be written.
    #[tokio::test]
    async fn a_journal_that_cannot_be_written_is_put_aside_and_says_so() {
        let at = tempfile::tempdir().unwrap();
        let journal = Journal::open(at.path(), None).unwrap();
        journal.set(1, "n", "3").unwrap();
        let (full, how) = full();
        lock(&journal.writing).file = Some(full);
        for _ in 0..2 {
            let why = journal.set(1, "n", "4").unwrap_err();
            assert_eq!(why.kind, "FlowRuntimeError");
            assert_eq!(
                why.message,
                format!(
                    "the run's progress is kept no more: its journal could not be written ({how})"
                )
            );
        }
        assert!(!journal.path.exists());
        assert!(at.path().join(LOST).exists());
        journal.close();
        assert_eq!(journal.set(1, "n", "5").unwrap_err().kind, "FlowCancelled");
    }
}

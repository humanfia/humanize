//! What a run writes down as it happens: a directory for each epic or chat, and in it one record
//! of a line per thing that happened, which is only ever appended to.

mod reading;

use std::fs::{File, OpenOptions};
use std::io::{self, Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::{Duration, SystemTime};

use hmz_wire::pyjson::{self, Style};
use serde_json::{Map, Value, json};
use time::OffsetDateTime;
use time::macros::format_description;

use crate::places::{FileLock, Places};
use crate::seam::Failure;
use crate::seam::record::{ChatBegins, Ending, EpicBegins, Record, Records, SessionLine};
use crate::session::lock;

pub use reading::{Agent, Had, Kept, find_chat, read_chat, where_kept};

/// The record of a chat, in its directory.
pub const CHATTED: &str = "chat.jsonl";
/// The file whose lock says the run a record is of goes on.
pub const HELD: &str = ".held";
/// Where a run's agents keep the conversations they open, a directory per CLI inside.
pub const SESSIONS: &str = "sessions";
/// What a session of this machine's own account is written under.
pub const LOCAL: &str = "local";

/// This moment as every file here writes one.
pub fn now() -> String {
    let said =
        format_description!("[year]-[month]-[day]T[hour]:[minute]:[second].[subsecond digits:3]Z");
    OffsetDateTime::now_utc().format(said).unwrap_or_default()
}

/// This moment as a name that sorts as the moments do, never the same twice in one process nor
/// earlier than the last.
pub(crate) fn stamp() -> String {
    static LAST: Mutex<SystemTime> = Mutex::new(SystemTime::UNIX_EPOCH);
    let mut last = lock(&LAST);
    *last = SystemTime::now().max(*last + Duration::from_millis(1));
    let said =
        format_description!("[year][month][day]T[hour][minute][second].[subsecond digits:3]Z");
    OffsetDateTime::from(*last).format(said).unwrap_or_default()
}

/// The directory under `chats` or `epics` that keeps what ran in one workspace.
pub fn under(kept: &Path, workspace: &Path) -> PathBuf {
    let plain = |one: char| {
        if one.is_ascii_alphanumeric() {
            one
        } else {
            '-'
        }
    };
    kept.join(
        workspace
            .to_string_lossy()
            .chars()
            .map(plain)
            .collect::<String>(),
    )
}

/// What a run calls one session: whose it is, what takes its turns, as which account, and the
/// CLI's own id for it.
pub fn called(agent: &str, backend: &str, provider: &str, ident: &str) -> String {
    let made = hex::encode(rand::random::<[u8; 4]>());
    let or = |said: &str, other: &str| {
        let said = if said.is_empty() { other } else { said };
        let mut legible = String::new();
        for one in said.chars() {
            if one.is_ascii_alphanumeric() || "._@-".contains(one) {
                legible.push(one);
            } else if !legible.ends_with('\0') {
                legible.push('\0');
            }
        }
        legible.replace('\0', "-").trim_matches('-').to_owned()
    };
    let (agent, cli) = (or(agent, "agent"), or(backend, "cli"));
    format!("{agent}-{cli}@{}-{}", or(provider, LOCAL), or(ident, &made))
}

/// Appends one line to a record, whole, in one write, on a line of its own.
///
/// Where the record ends partway through a line, which a process that died writing it left,
/// that is cut off where `cut`: for one alone to do that holds the record.
pub fn appended(at: &Path, line: &Value, cut: bool, synced: bool) -> io::Result<()> {
    let mut said = pyjson::dumps(line, Style::DEFAULT).into_bytes();
    said.push(b'\n');
    let mut file = OpenOptions::new()
        .read(true)
        .append(true)
        .create(true)
        .open(at)?;
    let end = file.seek(SeekFrom::End(0))?;
    if end > 0 {
        let mut last = [0];
        file.seek(SeekFrom::Start(end - 1))?;
        file.read_exact(&mut last)?;
        if last != *b"\n" {
            if cut {
                let whole = std::fs::read(at)?;
                let kept = whole
                    .iter()
                    .rposition(|one| *one == b'\n')
                    .map_or(0, |at| at + 1);
                file.set_len(kept as u64)?;
            } else {
                said.insert(0, b'\n');
            }
        }
    }
    file.write_all(&said)?;
    if synced { file.sync_all() } else { Ok(()) }
}

/// Makes what a file holds, or which names a directory holds, last a crash of the machine. A
/// file system that syncs no directory is taken at its word.
fn synced(at: &Path) -> io::Result<()> {
    match File::open(at)?.sync_all() {
        Err(why) if at.is_dir() => match why.raw_os_error() {
            Some(libc::EINVAL | libc::ENOTSUP) => Ok(()),
            _ => Err(why),
        },
        done => done,
    }
}

/// One line: the event, when, and what is said of it.
fn line(event: &str, said: Map<String, Value>) -> Value {
    let mut line = Map::new();
    line.insert("event".into(), json!(event));
    line.insert("at".into(), json!(now()));
    line.extend(said);
    Value::Object(line)
}

/// Appends one line to a chat's record from outside whatever holds it.
pub fn note(chat: &Path, event: &str, said: Map<String, Value>) -> io::Result<()> {
    let only = FileLock::try_exclusive(&chat.join(HELD)).ok().flatten();
    appended(
        &chat.join(CHATTED),
        &line(event, said),
        only.is_some(),
        false,
    )
}

/// A record being written, and the lock that says so.
struct Writing {
    at: PathBuf,
    /// Its lock while it goes, or None once it has ended or where it cannot be held; and
    /// whether it has ended.
    held: Mutex<(Option<FileLock>, bool)>,
    writing: Mutex<()>,
}

impl Writing {
    fn writes(&self, event: &str, said: Map<String, Value>, synced: bool) -> io::Result<()> {
        let _alone = lock(&self.writing);
        appended(&self.at.join(CHATTED), &line(event, said), false, synced)
    }
}

impl Record for Writing {
    fn path(&self) -> &Path {
        &self.at
    }

    fn write(&self, event: &str, said: Map<String, Value>) -> io::Result<()> {
        self.writes(event, said, false)
    }

    fn keep(&self, event: &str, said: Map<String, Value>) -> io::Result<()> {
        self.writes(event, said, true)
    }

    fn session(&self, one: &SessionLine) -> io::Result<()> {
        let own = self.at.join(SESSIONS).join(&one.backend);
        let kept = one.kept.as_ref().unwrap_or(&own);
        // Said from the record's directory for one kept in it, which may be moved whole.
        let kept = kept.strip_prefix(&self.at).unwrap_or(kept);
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
        let name = called(&one.agent, &one.backend, &one.provider, &one.ident);
        let mut said = Map::new();
        said.insert("name".into(), json!(name));
        said.insert("holder".into(), json!(one.holder));
        self.write("held", said)
    }

    fn called(&self, _: &str, _: &str, _: bool) -> io::Result<Arc<dyn Record>> {
        Err(io::Error::other("a chat calls no flow"))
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
            Ending::Failed(error) => ("failed", error),
        };
        let mut said = Map::new();
        said.insert("how".into(), json!(how));
        if !error.is_empty() {
            said.insert("error".into(), json!(error));
        }
        let done = self.write("ended", said);
        // Let go of once it says how it ended, and however that went.
        held.0 = None;
        done
    }
}

/// Where the records of this machine are made.
pub struct Making(pub Places);

fn unmade(why: &io::Error) -> Failure {
    Failure::refused(400, format!("The record cannot be made: {why}"))
}

impl Making {
    /// Makes a record whole where nothing lists it, its lock held, and puts it in place.
    fn made(&self, kept: &Path, began: Map<String, Value>) -> io::Result<Writing> {
        let name = format!("{}-{}", stamp(), hex::encode(rand::random::<[u8; 3]>()));
        std::fs::create_dir_all(kept)?;
        let staging = kept.join(format!(".{name}"));
        let at = staging.join(&name);
        let put = || -> io::Result<_> {
            std::fs::create_dir_all(&at)?;
            // One whose lock cannot be held says no lock, rather than a free one.
            let held = match FileLock::try_exclusive(&at.join(HELD)) {
                Ok(held) => held,
                Err(_) => {
                    let _ = std::fs::remove_file(at.join(HELD));
                    None
                }
            };
            appended(&at.join(CHATTED), &line("began", began), false, true)?;
            synced(&at)?;
            std::fs::rename(&at, kept.join(&name))?;
            Ok(held)
        };
        let held = put();
        let _ = std::fs::remove_dir_all(&staging);
        let held = held?;
        // Whether or not its name lasts a crash, the chat is had.
        let _ = synced(kept);
        Ok(Writing {
            at: kept.join(name),
            held: Mutex::new((held, false)),
            writing: Mutex::default(),
        })
    }
}

impl Records for Making {
    fn chat(&self, begins: ChatBegins) -> Result<Arc<dyn Record>, Failure> {
        let mut began = Map::new();
        began.insert("task".into(), json!(begins.task));
        began.insert(
            "workspace".into(),
            json!(begins.workspace.to_string_lossy()),
        );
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
        let kept = under(&self.0.chats_dir(), &begins.workspace);
        let made = self.made(&kept, began).map_err(|why| unmade(&why))?;
        Ok(Arc::new(made))
    }

    fn reopen(&self, chat: &Path, task: &str) -> Result<Arc<dyn Record>, Failure> {
        let name = chat.file_name().unwrap_or_default().to_string_lossy();
        let held = match FileLock::try_exclusive(&chat.join(HELD)) {
            Ok(Some(held)) => held,
            // Carried on only by the one process that holds it.
            held => {
                let why = match held {
                    Ok(_) => format!("{name} goes on in another process already"),
                    Err(_) => format!("{name} cannot be carried on: its lock cannot be taken"),
                };
                return Err(Failure::refused(409, why));
            }
        };
        let mut said = Map::new();
        said.insert("task".into(), json!(task));
        said.insert("pid".into(), json!(std::process::id()));
        let goes = appended(&chat.join(CHATTED), &line("reopened", said), true, false);
        goes.map_err(|why| unmade(&why))?;
        Ok(Arc::new(Writing {
            at: chat.to_owned(),
            held: Mutex::new((Some(held), false)),
            writing: Mutex::default(),
        }))
    }

    fn epic(&self, _: EpicBegins) -> Result<Arc<dyn Record>, Failure> {
        Err(Failure::new(
            "InternalError",
            "Epics are not written down yet.",
        ))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn places(root: &Path) -> Places {
        let mut places = Places::resolve();
        places.data = root.to_owned();
        places
    }

    #[test]
    fn a_chat_is_written_and_read_back() {
        let root = tempfile::tempdir().unwrap();
        let making = Making(places(root.path()));
        let begins = ChatBegins {
            task: "hello é\nmore".into(),
            workspace: "/w/a.b".into(),
            agent: json!({
                "agent": "assistant", "backend": "fake", "model": "m", "effort": "auto",
                "provider": "", "name": "ada",
            }),
            permission: Some("read-only".into()),
            ..ChatBegins::default()
        };
        let record = making.chat(begins).unwrap();
        let at = record.path().to_owned();
        assert_eq!(at.parent().unwrap(), root.path().join("chats/-w-a-b"));
        // Held: nobody else carries it on meanwhile.
        let refused = making.reopen(&at, "").err().unwrap();
        assert_eq!(refused.code, Some(409));
        let session = SessionLine {
            agent: "ada".into(),
            backend: "fake".into(),
            ident: "s/1".into(),
            ..SessionLine::default()
        };
        record.session(&session).unwrap();
        record.end(Ending::Stopped).unwrap();
        record.end(Ending::Done).unwrap();
        let text = std::fs::read_to_string(at.join(CHATTED)).unwrap();
        let lines: Vec<&str> = text.lines().collect();
        assert_eq!(lines.len(), 3);
        assert!(lines[0].starts_with(r#"{"event": "began", "at": ""#));
        assert!(
            lines[0].contains(r#""task": "hello \u00e9\nmore", "workspace": "/w/a.b", "pid": "#)
        );
        assert!(lines[1].ends_with(
            r#""agent": "ada", "backend": "fake", "provider": "local", "session": "s/1", "name": "ada-fake@local-s-1", "where": "sessions/fake"}"#
        ));
        assert!(lines[2].ends_with(r#""how": "stopped"}"#));

        let had = read_chat(&at).unwrap().unwrap();
        assert_eq!(had.permission, "read-only");
        assert_eq!(had.agents[0].spec(), "fake/m:auto");
        assert_eq!(where_kept(&at, &had.sessions[0]), at.join("sessions/fake"));
        let name = at.file_name().unwrap().to_str().unwrap();
        let chats = root.path().join("chats");
        assert_eq!(
            find_chat(&chats, Path::new("/w/a.b"), name),
            Some(at.clone())
        );
        assert_eq!(find_chat(&chats, Path::new("/w/a.b"), "../-w-a-b"), None);

        // A line its process died writing is cut off as the chat is carried on.
        let mut torn = OpenOptions::new()
            .append(true)
            .open(at.join(CHATTED))
            .unwrap();
        torn.write_all(b"{\"event\": \"se").unwrap();
        let record = making.reopen(&at, "again").unwrap();
        let text = std::fs::read_to_string(at.join(CHATTED)).unwrap();
        assert!(
            text.lines()
                .last()
                .unwrap()
                .contains(r#""event": "reopened""#)
        );
        assert_eq!(text.lines().count(), 4);
        drop(record);
    }

    #[test]
    fn names_are_legible_and_stamps_go_up() {
        assert_eq!(called("", "", "", "a b//c"), "agent-cli@local-a-b-c");
        assert!(called("a", "b", "c", "").starts_with("a-b@c-"));
        let stamps: Vec<String> = (0..50).map(|_| stamp()).collect();
        assert!(stamps.is_sorted());
        assert!(stamps.windows(2).all(|two| two[0] != two[1]));
    }
}

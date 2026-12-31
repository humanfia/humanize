//! What a run writes down as it happens: a directory for each epic or chat, and in it one record
//! of a line per thing that happened, which is only ever appended to.
//!
//! ```text
//! epics/<workspace>/<when>-<which>/
//!     epic.jsonl                  what happened, a line at a time
//!     epic.<flow>_<which>.jsonl   the same, of one flow the run called
//!     resume.jsonl                what its flow kept, for one that can be picked up
//!     sessions/<cli>/             its sessions, laid out as that CLI lays out its home
//!     .held                       locked for as long as it goes
//!     .taken                      the name of the epic that goes on from it
//! chats/<workspace>/<when>-<which>/
//!     chat.jsonl                  the same of a chat, which is opened again as it is carried on
//! ```
//!
//! Records are written through [`Making`], and from outside whatever writes one through [`note`]
//! alone. They are read through:
//!
//! - [`read`], [`read_some`], [`read_chat`]: what one was ([`Had`]), whole or as far as it can
//!   be read; [`sessions`], [`tree`], [`where_kept`] and [`logs`]: what it opened and called.
//! - [`epics`], [`every`], [`chats`], [`looked_up`], [`find_chat`]: which there are; [`found`]
//!   and [`ending`]: which of them a search finds.
//! - [`liveness`], [`going`], and [`still_held`] of one whose end is written: whether one goes.
//! - [`line`](fn@line), [`outlay`], [`spending`]: how epics follow one another, and what a line of
//!   them, or any others, spent.
//! - [`checked`], [`picks_up`], [`foreign`], [`resumed`], [`attempted`]: what a run can pick up.
//! - [`state`], [`replayable`]: what a resumable flow kept.

mod capping;
pub(crate) mod copying;
mod files;
mod going;
pub(crate) mod json;
mod lineage;
mod listing;
mod making;
pub mod reading;
mod replay;
mod sessions;
mod spend;
mod taking;

use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::sync::atomic::{AtomicU32, Ordering};
use std::time::{Duration, SystemTime};

use serde_json::{Map, Value, json};
use time::OffsetDateTime;
use time::macros::format_description;

use crate::session::lock;

pub use copying::{adopted, forked, logs, opened, reached};
pub use files::{appended, creates, makes, numbered, strerror, synced, unwritten, whole};
pub use going::{
    Alone, Liveness, Unsettled, alone, going, liveness, note, settled, settles, still_held,
};
pub use json::{DEEPEST, loads, text, why_not};
pub use lineage::{ACCOUNTING, certified, first, line, origin, outlay, predecessor};
pub use listing::{
    ENDINGS, RUNNING, UNFINISHED, attempted, chats, chatted, ending, epics, every, find_chat,
    folded, found, looked_up, newest, resumed,
};
pub use making::Making;
pub use reading::{
    Agent, Called, Event, Had, Kept, events, first_line, historical, is_record, read, read_chat,
    read_chat_some, read_some, recorded, records, session, sessions, tree, where_kept,
};
pub use replay::{
    Call, HEADER, LOST, Past, State, framed, replayable, replayed, state, state_some,
};
pub use spend::{Spent, spending};
pub use taking::{
    Check, PICKING, Still, TAKEN, Taking, Uncarried, checked, claims, foreign, picking, picks_up,
    taking, unclaimed,
};

/// The record of an epic, in its directory.
pub const JOURNAL: &str = "epic.jsonl";
/// The record of a chat, in its directory.
pub const CHATTED: &str = "chat.jsonl";
/// The journal of a resumable epic: what its flow kept, which a run picking it up goes on from.
pub const RESUME: &str = "resume.jsonl";
/// The file whose lock says the run a record is of goes on.
pub const HELD: &str = ".held";
/// What an imported epic keeps of the bundle it came in.
pub const MANIFEST: &str = "manifest.json";
/// What the runner of a record had to say of it.
pub const HOST_LOG: &str = "host.log";
/// Where a run's agents keep the conversations they open, a directory per CLI inside.
pub const SESSIONS: &str = "sessions";
/// Where the traces gathered of a run are kept.
pub const TRACES: &str = "traces";
/// What a session of this machine's own account is written under.
pub const LOCAL: &str = "local";
/// The event that says a run was copied as history, which is never gone on from.
pub const MIGRATED: &str = "migrated";

/// This moment as every file here writes one.
pub fn now() -> String {
    let said =
        format_description!("[year]-[month]-[day]T[hour]:[minute]:[second].[subsecond digits:3]Z");
    OffsetDateTime::now_utc().format(said).unwrap_or_default()
}

/// This moment as a name that sorts as the moments do, never the same twice in one process nor
/// earlier than the last.
fn stamp() -> String {
    static LAST: Mutex<SystemTime> = Mutex::new(SystemTime::UNIX_EPOCH);
    let mut last = lock(&LAST);
    *last = SystemTime::now().max(*last + Duration::from_millis(1));
    let said =
        format_description!("[year][month][day]T[hour][minute][second].[subsecond digits:3]Z");
    OffsetDateTime::from(*last).format(said).unwrap_or_default()
}

/// A new epic's or chat's name: the moment, and which of those begun in it by other processes.
fn named_now() -> String {
    format!("{}-{}", stamp(), hex::encode(rand::random::<[u8; 3]>()))
}

/// What an epic or a chat is called, which is its directory's name.
pub(crate) fn name_of(at: &Path) -> String {
    at.file_name()
        .unwrap_or_default()
        .to_string_lossy()
        .into_owned()
}

/// The directory under `chats` or `epics` that keeps what ran in one workspace, given as the
/// path it leads to.
pub fn under(kept: &Path, workspace: &Path) -> PathBuf {
    let mut flat = String::new();
    for chunk in workspace.as_os_str().as_encoded_bytes().utf8_chunks() {
        let plain = |one: char| {
            if one.is_ascii_alphanumeric() {
                one
            } else {
                '-'
            }
        };
        flat.extend(chunk.valid().chars().map(plain));
        flat.extend(chunk.invalid().iter().map(|_| '-'));
    }
    kept.join(flat)
}

/// The file one directory's own record is: an epic's, or a chat's.
pub fn journal(at: &Path) -> PathBuf {
    let own = at.join(JOURNAL);
    if own.is_file() { own } else { at.join(CHATTED) }
}

/// Text as part of a file's name: each run of what is not plain in one made one dash.
fn legible(said: &str) -> String {
    let mut legible = String::new();
    let mut dashed = false;
    for one in said.chars() {
        let plain = one.is_ascii_alphanumeric() || "._@-".contains(one);
        if plain {
            legible.push(one);
        } else if !dashed {
            legible.push('-');
        }
        dashed = !plain;
    }
    legible.trim_matches('-').to_owned()
}

/// What a run calls one session: whose it is, what takes its turns, as which account, and the
/// CLI's own id for it.
pub fn called(agent: &str, backend: &str, provider: &str, ident: &str) -> String {
    let made = hex::encode(rand::random::<[u8; 4]>());
    let or = |said: &str, other: &str| legible(if said.is_empty() { other } else { said });
    let (agent, cli) = (or(agent, "agent"), or(backend, "cli"));
    format!("{agent}-{cli}@{}-{}", or(provider, LOCAL), or(ident, &made))
}

/// What tells the calls of one run apart: no two of them are ever the same.
struct Calls(AtomicU32);

impl Calls {
    fn new() -> Self {
        Self(AtomicU32::new(rand::random()))
    }

    /// What the record of one more call of a flow is called, beside that of the run.
    fn named(&self, flow: &str) -> String {
        let which = self.0.fetch_add(1, Ordering::Relaxed) & 0xff_ffff;
        let flow = legible(flow);
        let flow = if flow.is_empty() { "flow" } else { &flow };
        format!("epic.{flow}_{which:06x}.jsonl")
    }
}

/// One line: the event, when, and what is said of it.
fn event(event: &str, said: Map<String, Value>) -> Value {
    let mut line = Map::new();
    line.insert("event".into(), json!(event));
    line.insert("at".into(), json!(now()));
    line.extend(said);
    Value::Object(line)
}

#[cfg(test)]
mod tests {
    use std::fs::OpenOptions;
    use std::io::Write;

    use super::*;
    use crate::places::Places;
    use crate::seam::record::{ChatBegins, Ending, Records, SessionLine};

    fn places(root: &Path) -> Places {
        Places {
            data: root.to_owned(),
            ..Places::under(root)
        }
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
        assert_eq!(find_chat(&chats, Path::new("/w/other"), name), None);
        // One an earlier version kept as an epic is not carried on as a chat.
        let old = at.with_file_name("old");
        std::fs::create_dir(&old).unwrap();
        std::fs::copy(at.join(CHATTED), old.join(JOURNAL)).unwrap();
        assert_eq!(find_chat(&chats, Path::new("/w/a.b"), "old"), None);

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

        // The last to be set stands, but for a title made, which never undoes one set.
        let sets = |name: &str, said: &str| {
            let line = Map::from_iter([(name.to_owned(), json!(said))]);
            record.write("set", line).unwrap();
        };
        sets("prefer", "speed");
        sets("prefer", "quality");
        sets("title", "mine");
        sets("auto_title", "made");
        let had = read_chat(&at).unwrap().unwrap();
        assert_eq!((&*had.prefer, &*had.title), ("quality", "mine"));
        // What an earlier version wrote of a question asked aside says nothing more.
        let aside = Map::from_iter([("task".to_owned(), json!("aside"))]);
        record.write("btw", aside).unwrap();
        let last = |one: Had| Had {
            updated: String::new(),
            ..one
        };
        assert_eq!(last(read_chat(&at).unwrap().unwrap()), last(had));
    }

    #[test]
    fn names_are_legible_and_stamps_go_up() {
        assert_eq!(called("", "", "", "a b//c"), "agent-cli@local-a-b-c");
        let unnamed = || called("a", "b", "c", "");
        assert!(unnamed().starts_with("a-b@c-") && unnamed().len() > "a-b@c-".len());
        assert_ne!(unnamed(), unnamed());
        let stamps: Vec<String> = (0..50).map(|_| stamp()).collect();
        assert!(stamps.is_sorted());
        assert!(stamps.windows(2).all(|two| two[0] != two[1]));
    }
}

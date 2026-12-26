//! Every chat kept on this machine, as its record stands: read off the disk, and again only once
//! it has been written again.

use std::collections::{HashMap, HashSet};
use std::fs::OpenOptions;
use std::io::{self, BufRead, BufReader, ErrorKind};
use std::os::fd::AsRawFd;
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};

use serde_json::json;

use super::story::{Line, Story, recorded};
use crate::api::workspace::resolved;
use crate::api::{DaemonApp, Part};
use crate::epic::{CHATTED, HELD};
use crate::places::Places;
use crate::rpc::RpcError;
use crate::session::lock;

/// What says a record has changed: which file it is, and when and how large it was written.
type Stamp = (u64, i64, i64, i64, i64, u64);

/// The record of an epic, in its directory.
const JOURNAL: &str = "epic.jsonl";

/// A record as it was last read, and its file as it then was.
type Read = (Stamp, Option<Arc<Story>>);

pub struct Shelf {
    places: Places,
    read: Mutex<HashMap<PathBuf, Read>>,
}

impl Part for Shelf {
    fn new(app: &DaemonApp) -> Self {
        Self::of(app.places.clone())
    }
}

/// Whether a chat goes on in some process.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Liveness {
    Running,
    Stopped,
    /// Nothing can say that it does not.
    Unknown,
}

/// Why a record cannot be read, which is not that the chat is not there.
pub fn unreadable(name: &str, why: &io::Error) -> RpcError {
    let why = match why.kind() {
        ErrorKind::PermissionDenied => "Permission denied".to_owned(),
        _ => why.to_string(),
    };
    let why = format!("The record of chat {name} cannot be read: {why}.");
    RpcError::with_data(503, why, json!({"unreadable": true}))
}

fn stamp(chat: &Path) -> io::Result<Stamp> {
    let said = std::fs::symlink_metadata(chat.join(CHATTED))?;
    let written = (said.mtime(), said.mtime_nsec());
    let changed = (said.ctime(), said.ctime_nsec());
    let size = said.size();
    Ok((said.ino(), written.0, written.1, changed.0, changed.1, size))
}

impl Shelf {
    pub fn of(places: Places) -> Self {
        Self {
            places,
            read: Mutex::default(),
        }
    }

    /// The directory of every chat, in no order. What cannot be listed is passed over.
    fn kept(&self) -> Vec<PathBuf> {
        let within = |at: &Path| std::fs::read_dir(at).into_iter().flatten().flatten();
        let workspaces = within(&self.places.chats_dir()).map(|one| one.path());
        let chats = workspaces.flat_map(|at| within(&at).map(|one| one.path()));
        chats.filter(|at| at.join(CHATTED).is_file()).collect()
    }

    /// Every chat that can be read, newest first: of every workspace, or of one.
    pub fn all(&self, workspace: Option<&str>) -> Vec<Arc<Story>> {
        let mut kept = self.kept();
        lock(&self.read).retain(|at, _| kept.contains(at));
        kept.sort_by(|one, other| other.file_name().cmp(&one.file_name()));
        let chats = kept.iter().filter_map(|at| self.read(at).ok().flatten());
        let of = |one: &Arc<Story>| {
            workspace.is_none_or(|wanted| resolved(Path::new(&one.workspace)) == wanted)
        };
        chats.filter(of).collect()
    }

    /// One chat, read again only where its record has changed.
    fn read(&self, at: &Path) -> io::Result<Option<Arc<Story>>> {
        let stamp = stamp(at)?;
        let kept = lock(&self.read).get(at).cloned();
        if let Some((_, story)) = kept.filter(|one| one.0 == stamp) {
            return Ok(story);
        }
        let story = Story::read(at)?.map(Arc::new);
        lock(&self.read).insert(at.to_owned(), (stamp, story.clone()));
        Ok(story)
    }

    /// Every session a chat or an epic of this machine opened: its harness, and what it calls it.
    pub fn sessions(&self) -> HashSet<(String, String)> {
        let chats = self.all(None);
        let chats = chats.iter().flat_map(|one| &one.sessions);
        let mut opened: HashSet<_> = chats
            .map(|one| (one.backend.clone(), one.ident.clone()))
            .collect();
        let within = |at: &Path| std::fs::read_dir(at).into_iter().flatten().flatten();
        let epics = within(&self.places.epics_dir()).flat_map(|one| within(&one.path()));
        for epic in epics {
            let Ok(record) = std::fs::File::open(epic.path().join(JOURNAL)) else {
                continue;
            };
            for line in BufReader::new(record).split(b'\n').map_while(Result::ok) {
                let line = serde_json::from_slice::<Line>(&line).unwrap_or_default();
                if line.get("event") == Some(&json!("opened")) {
                    let text = |name: &str| line.get(name).and_then(|one| one.as_str());
                    let said = |name| text(name).unwrap_or("").to_owned();
                    opened.insert((said("backend"), said("session")));
                }
            }
        }
        opened
    }

    /// Whether there is a chat of a name.
    pub fn holds(&self, name: &str) -> bool {
        let mut kept = self.kept().into_iter();
        kept.any(|at| at.file_name().is_some_and(|one| one == name))
    }

    /// The chat of a name, of whichever workspace it is.
    pub fn named(&self, name: &str) -> Result<Arc<Story>, RpcError> {
        let named = |at: &PathBuf| at.file_name().is_some_and(|one| one == name);
        if let Some(at) = self.kept().into_iter().find(named) {
            let story = self.read(&at).map_err(|why| unreadable(name, &why))?;
            if let Some(story) = story {
                return Ok(story);
            }
        }
        Err(RpcError::not_found(format!("There is no chat {name}.")))
    }
}

/// How the epic of a name says it began, of whichever workspace it was run in.
fn epic(places: &Places, name: &str) -> Option<Line> {
    let kept = std::fs::read_dir(places.epics_dir()).ok()?.flatten();
    let mut kept = kept.map(|one| one.path().join(name).join(JOURNAL));
    let record = kept.find_map(|at| std::fs::File::open(at).ok())?;
    let lines = BufReader::new(record).split(b'\n').map_while(Result::ok);
    let mut lines = lines.filter_map(|one| serde_json::from_slice::<Line>(&one).ok());
    lines.find(|one| one.get("event") == Some(&json!("began")))
}

/// Whether an epic is a chat, which an earlier release kept as one.
fn was_chat(began: &Line) -> bool {
    let said = began.get("kind").filter(|one| !one.is_null());
    said.or_else(|| began.get("flow")) == Some(&json!("chat"))
}

/// Whether a name is that of a chat an earlier release kept as an epic, and which is not among
/// the chats yet.
pub fn left(places: &Places, name: &str) -> bool {
    epic(places, name).is_some_and(|one| was_chat(&one))
}

/// The workspace a chat was had in or an epic was run in, by its name, or "" for neither.
pub fn ran_in(shelf: &Shelf, name: &str) -> String {
    // One name, and never a path to a record elsewhere.
    if name.is_empty() || name.starts_with('.') || name.contains('/') {
        return String::new();
    }
    let ran = match shelf.named(name) {
        Ok(story) => story.workspace.clone(),
        Err(_) => {
            let began = epic(&shelf.places, name).filter(|one| !was_chat(one));
            let of = began.as_ref().and_then(|one| one.get("workspace"));
            of.and_then(|one| one.as_str()).unwrap_or("").to_owned()
        }
    };
    match ran.as_str() {
        "" => String::new(),
        ran => resolved(Path::new(ran)),
    }
}

/// Whether a chat goes on, here or in any other process: its lock first, and what its record says
/// last where no lock can.
pub fn liveness(chat: &Path) -> Liveness {
    let held = OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW)
        .open(chat.join(HELD));
    let imported = match held {
        Ok(held) => {
            // SAFETY: a plain system call on a descriptor open here, which closing lets go of.
            if unsafe { libc::flock(held.as_raw_fd(), libc::LOCK_SH | libc::LOCK_NB) } == 0 {
                return Liveness::Stopped;
            }
            if io::Error::last_os_error().raw_os_error() == Some(libc::EWOULDBLOCK) {
                return Liveness::Running;
            }
            false
        }
        Err(why) => why.kind() == ErrorKind::NotFound,
    };
    let lines = match std::fs::read(chat.join(CHATTED)) {
        Err(why) if why.kind() == ErrorKind::NotFound => return Liveness::Stopped,
        read => read.and_then(|data| recorded(&data)),
    };
    let Ok(lines) = lines else {
        return Liveness::Unknown;
    };
    let is = |one: &Line, event: &str| one.get("event") == Some(&json!(event));
    let opening = lines.iter().rposition(|one| is(one, "reopened"));
    let mut opening = lines[opening.unwrap_or(0)..].iter();
    if opening.any(|one| is(one, "ended") || imported && is(one, "imported")) {
        Liveness::Stopped
    } else {
        Liveness::Unknown
    }
}

/// Whether a workspace is a directory made for one epic or chat alone, by this release or an
/// earlier one.
pub fn folderless(places: &Places, workspace: &str) -> bool {
    let at = Path::new(workspace);
    let own = places.state.join("nofolder");
    if at.parent() == Some(own.canonicalize().unwrap_or(own).as_path()) {
        return true;
    }
    let tmp = std::env::temp_dir();
    let tmp = tmp.canonicalize().unwrap_or(tmp);
    let named = at.file_name().unwrap_or_default().to_string_lossy();
    // An earlier release's, but not a machine directory's own `hmz-<uid>`.
    let was = named.strip_prefix("hmz-").is_some_and(|one| {
        let plain = |one: u8| one.is_ascii_lowercase() || one.is_ascii_digit() || one == b'_';
        one.len() == 8 && one.bytes().all(plain) && !one.bytes().all(|one| one.is_ascii_digit())
    });
    let uid = nix::unistd::getuid();
    at.parent() == Some(tmp.join(format!("humanize-{uid}/nofolder")).as_path())
        || at.parent() == Some(tmp.as_path()) && was
}

/// Removes the directory made for a folderless chat, once no epic, chat or host is of it.
pub fn swept(places: &Places, workspace: &str, held: &[String]) {
    let own = places.state.join("nofolder");
    let at = Path::new(workspace);
    let mine = !own.is_symlink()
        && own
            .canonicalize()
            .is_ok_and(|own| at.parent() == Some(own.as_path()));
    let left = [(places.epics_dir(), JOURNAL), (places.chats_dir(), CHATTED)];
    let left = left.iter().any(|(kept, record)| {
        let kept = std::fs::read_dir(crate::epic::under(kept, at));
        let mut kept = kept.into_iter().flatten().flatten();
        kept.any(|one| one.path().join(record).is_file())
    });
    if mine && !left && !held.iter().any(|one| one == workspace) {
        let _ = std::fs::remove_dir_all(at);
    }
}

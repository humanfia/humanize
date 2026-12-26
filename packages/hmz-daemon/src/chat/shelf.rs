//! Every chat kept on this machine, as its record stands: read off the disk, and again only once
//! it has been written again.

use std::collections::{HashMap, HashSet};
use std::io::{self, ErrorKind};
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};

use serde_json::json;

use crate::api::workspace::resolved;
use crate::api::{DaemonApp, Part};
use crate::epic::{self, CHATTED, Had, chatted, looked_up, read_chat};
use crate::places::Places;
use crate::rpc::RpcError;
use crate::session::lock;

/// What says a record has changed: which file it is, and when and how large it was written.
type Stamp = (u64, i64, i64, i64, i64, u64);

/// A record as it was last read, and its file as it then was.
type Read = (Stamp, Option<Arc<Had>>);

pub struct Shelf {
    places: Places,
    read: Mutex<HashMap<PathBuf, Read>>,
}

impl Part for Shelf {
    fn new(app: &DaemonApp) -> Self {
        Self::of(app.places.clone())
    }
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

    /// Every chat that can be read, newest first: of every workspace, or of one.
    pub fn all(&self, workspace: Option<&str>) -> Vec<Arc<Had>> {
        let kept = epic::chats(&self.places, None);
        lock(&self.read).retain(|at, _| kept.contains(at));
        let chats = kept
            .iter()
            .rev()
            .filter_map(|at| self.read(at).ok().flatten());
        let of = |one: &Arc<Had>| {
            workspace.is_none_or(|wanted| resolved(Path::new(&one.workspace)) == wanted)
        };
        chats.filter(of).collect()
    }

    /// One chat, read again only where its record has changed.
    fn read(&self, at: &Path) -> io::Result<Option<Arc<Had>>> {
        let stamp = stamp(at)?;
        let kept = lock(&self.read).get(at).cloned();
        if let Some((_, story)) = kept.filter(|one| one.0 == stamp) {
            return Ok(story);
        }
        let story = read_chat(at)?.map(Arc::new);
        lock(&self.read).insert(at.to_owned(), (stamp, story.clone()));
        Ok(story)
    }

    /// Every session a chat or an epic of this machine opened: its harness, and what it calls it.
    pub fn sessions(&self) -> HashSet<(String, String)> {
        let chats = self.all(None).into_iter();
        let chats = chats.flat_map(|one| one.sessions.clone());
        let epics = epic::every(&self.places).into_iter();
        let epics = epics.flat_map(|at| epic::sessions(&at).0);
        chats
            .chain(epics)
            .map(|one| (one.backend, one.ident))
            .collect()
    }

    /// Whether there is a chat of a name.
    pub fn holds(&self, name: &str) -> bool {
        matches!(looked(&self.places, name, true), Ok(Some(_)))
    }

    /// The chat of a name, of whichever workspace it is.
    pub fn named(&self, name: &str) -> Result<Arc<Had>, RpcError> {
        let unread = |why: io::Error| unreadable(name, &why);
        let at = looked(&self.places, name, true).map_err(unread)?;
        let had = at.map(|at| self.read(&at)).transpose().map_err(unread)?;
        let none = || RpcError::not_found(format!("There is no chat {name}."));
        had.flatten().ok_or_else(none)
    }
}

/// The epic or the chat of a name, which is one name and never a path to a record elsewhere.
fn looked(places: &Places, name: &str, chat: bool) -> io::Result<Option<PathBuf>> {
    if name.is_empty() || name.starts_with('.') || name.contains(['/', '\0']) {
        return Ok(None);
    }
    looked_up(places, name, chat)
}

/// Whether a name is that of a chat an earlier release kept as an epic, and which is not among
/// the chats yet.
pub fn left(places: &Places, name: &str) -> bool {
    let at = looked(places, name, false).ok().flatten();
    at.is_some_and(|at| chatted(&at))
}

/// The workspace a chat was had in or an epic was run in, by its name, or "" for neither.
pub fn ran_in(shelf: &Shelf, name: &str) -> String {
    let ran = match shelf.named(name) {
        Ok(chat) => chat.workspace.clone(),
        Err(_) => {
            let at = looked(&shelf.places, name, false).ok().flatten();
            let at = at.filter(|at| !chatted(at));
            let began = at.and_then(|at| epic::first(&at).ok().flatten());
            let of = began.as_ref().and_then(|one| one.get("workspace"));
            of.and_then(|one| one.as_str()).unwrap_or("").to_owned()
        }
    };
    match ran.as_str() {
        "" => String::new(),
        ran => resolved(Path::new(ran)),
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
    let left = !epic::epics(places, at).is_empty() || !epic::chats(places, Some(at)).is_empty();
    if mine && !left && !held.iter().any(|one| one == workspace) {
        let _ = std::fs::remove_dir_all(at);
    }
}

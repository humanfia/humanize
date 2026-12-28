//! What a daemon does for the host of one of Ai-chan's conversations: listens on its scoped
//! link, has her chat started there, and writes down what is said in it.

use std::collections::HashMap;
use std::fs::Permissions;
use std::os::unix::fs::PermissionsExt;
use std::path::PathBuf;
use std::sync::{Arc, Mutex, Weak};
use std::time::Duration;

use async_trait::async_trait;
use serde_json::{Value, json};
use tokio::net::UnixListener;
use tokio_util::sync::CancellationToken;

use super::reach::Reach;
use super::store::{Conversations, Entry, ident, text};
use super::{heard, kept};
use crate::api::{DaemonApp, Part};
use crate::chat::shelf::{Shelf, left};
use crate::hosts::{Conversations as Keeps, Hosted};
use crate::lifecycle::{Log, logs};
use crate::places::{Places, reached};
use crate::rpc::RpcError;
use crate::server::{TICK, is_ours};
use crate::session::{Carried, Sessions, lock};
use crate::store::secrets::utc_stamp;

/// How often a host is asked whether it has named its chat yet, and, once it has, what was last
/// said in it.
const NAMING: Duration = Duration::from_millis(200);
const FOLLOWING: Duration = Duration::from_secs(1);

/// What her harness, and all it runs, finds her link by.
const LINK: &str = "HUMANIZE_AICHAN_LINK";

/// The first question a host asks in its life, which a chat carried on with nothing said waits
/// on as it comes up.
const FIRST: &str = "q1";

pub struct Links {
    places: Places,
    kept: Arc<Conversations>,
    app: Mutex<Weak<DaemonApp>>,
    /// The link listened on for each slot, and whose it is.
    open: Mutex<HashMap<String, CancellationToken>>,
    /// What each new conversation is made with, by slot, until its host takes it: it is not kept
    /// beside the conversation.
    pub tasks: Mutex<HashMap<String, String>>,
}

impl Part for Links {
    fn new(app: &DaemonApp) -> Self {
        Self {
            places: app.places.clone(),
            kept: kept(app),
            app: Mutex::default(),
            open: Mutex::default(),
            tasks: Mutex::default(),
        }
    }
}

/// The socket of the scoped link of a slot.
pub fn at(places: &Places, slot: &str) -> PathBuf {
    let name = slot.strip_prefix("ai:").unwrap_or(slot);
    places.machine.join(format!("ai-{name}.sock"))
}

fn missing(slot: &str) -> RpcError {
    RpcError::not_found(format!("There is no Ai-chan conversation {slot}."))
}

/// The name of the chat a host holds, as it says how it stands, once it has one.
fn recorded(status: &Value) -> Option<&str> {
    let named = ["chat", "epic"].into_iter();
    let mut named = named.filter_map(|one| status[one].as_str());
    named.find(|one| !one.is_empty())
}

impl Links {
    /// Has the sessions of every link be of a daemon.
    pub fn serves(&self, app: &Arc<DaemonApp>) {
        *lock(&self.app) = Arc::downgrade(app);
    }

    /// Lets go of every slot, as this daemon goes.
    pub fn closes(&self) {
        let slots: Vec<String> = lock(&self.open).keys().cloned().collect();
        for slot in slots {
            self.went(&slot);
        }
    }

    /// Listens on the scoped link of a conversation, where nothing does yet.
    fn listens(&self, one: &Entry) -> anyhow::Result<()> {
        let slot = text(one, "slot");
        let mut open = lock(&self.open);
        if open.contains_key(slot) {
            return Ok(());
        }
        let at = at(&self.places, slot);
        let _ = std::fs::remove_file(&at);
        let way = reached(&at)?;
        let listener = UnixListener::bind(&way.at)?;
        std::fs::set_permissions(&way.at, Permissions::from_mode(0o600))?;
        let reach = Reach::of(one);
        let ends = CancellationToken::new();
        open.insert(slot.to_owned(), ends.clone());
        let app = lock(&self.app).clone();
        tokio::spawn(async move {
            loop {
                let stream = tokio::select! {
                    taken = listener.accept() => taken,
                    () = ends.cancelled() => return,
                };
                let Ok((stream, _)) = stream else {
                    tokio::time::sleep(TICK).await;
                    continue;
                };
                let Some(app) = app.upgrade() else { return };
                if !is_ours(&stream, &app.part::<Log>()) {
                    continue;
                }
                let carried = Carried {
                    reach: Some(reach.clone()),
                    ..Carried::local()
                };
                // Its link may have been given up as it came in.
                let admitted = || !ends.is_cancelled();
                Sessions::admit(&app, stream.into_split(), carried, admitted);
            }
        });
        Ok(())
    }

    /// Where the chat of a conversation is carried on from, by its name, or None to begin one.
    fn picked(&self, one: &Entry) -> Result<Option<String>, RpcError> {
        let record = text(one, "record");
        if record.is_empty() {
            return Ok(None);
        }
        let shelf = lock(&self.app).upgrade().map(|app| app.part::<Shelf>());
        if shelf.is_some_and(|shelf| shelf.holds(record)) {
            return Ok(Some(record.to_owned()));
        }
        if left(&self.places, record) {
            // Not begun anew either, which would name another record and lose this one.
            return Err(RpcError::not_found(format!(
                "There is no chat {record}: an earlier hmz kept it as an epic, and it is moved \
                 among the chats the next time the daemon starts."
            )));
        }
        Ok(None)
    }

    /// Closes a host whose conversation was forgotten without it, which nobody else would, and
    /// keeps its chat off every list of chats, whose name may come only as it goes.
    pub async fn ends(&self, hosted: &Arc<Hosted>) {
        let mut status = hosted.status().await;
        hosted.stop();
        let (kept, hosted) = (self.kept.clone(), hosted.clone());
        tokio::spawn(async move {
            loop {
                if let Some(record) = recorded(&status) {
                    if let Err(why) = kept.hides(record) {
                        logs(format_args!(
                            "the chat of {} stays listed: {why:#}",
                            hosted.slot
                        ));
                    }
                    return;
                }
                if hosted.peer.is_closed() {
                    return;
                }
                let _ = tokio::time::timeout(NAMING, hosted.peer.closed()).await;
                status = hosted.status().await;
            }
        });
    }

    /// Writes down what a host says of a conversation, for as long as it is up: the name of its
    /// chat, and what she last answered with, each time she has.
    fn follows(&self, hosted: &Arc<Hosted>, of: u64, mut named: bool) {
        let (kept, hosted) = (self.kept.clone(), hosted.clone());
        tokio::spawn(async move {
            // The wait a host carried on comes up on is no answer of hers.
            let came_up = named.then_some(FIRST);
            let mut waited = String::new();
            while !hosted.peer.is_closed() {
                let status = hosted.status().await;
                let mut said = Entry::new();
                if let (false, Some(record)) = (named, recorded(&status)) {
                    said.insert("record".into(), json!(record));
                    named = true;
                }
                let (wait, answered) = heard(&status);
                if !answered.is_empty() && wait != waited && came_up != Some(&*wait) {
                    waited = wait;
                    said.insert("latest".into(), json!(answered));
                    said.insert("updated".into(), json!(utc_stamp()));
                }
                if !said.is_empty()
                    && let Err(why) = kept.changed(&hosted.slot, said)
                {
                    logs(format_args!(
                        "Ai-chan #{of} cannot be written down: {why:#}"
                    ));
                }
                let again = if named { FOLLOWING } else { NAMING };
                let _ = tokio::time::timeout(again, hosted.peer.closed()).await;
            }
        });
    }
}

#[async_trait]
impl Keeps for Links {
    async fn before(&self, workspace: &str, slot: &str) -> Result<Vec<(String, String)>, RpcError> {
        let one = self.kept.of(slot);
        let one = one.filter(|one| text(one, "workspace") == workspace);
        let one = one.ok_or_else(|| missing(slot))?;
        let deaf = |why| RpcError::conflict(format!("Ai-chan could not start: {why:#}"));
        self.listens(&one).map_err(deaf)?;
        let link = at(&self.places, slot).to_string_lossy().into_owned();
        Ok(vec![(LINK.to_owned(), link)])
    }

    async fn after(&self, hosted: &Arc<Hosted>) -> anyhow::Result<()> {
        // One left by a daemon before this one, which dialed as it was waited for, has its
        // conversation already.
        if hosted.status().await["state"] == "running" {
            return self.again(hosted).await;
        }
        let slot = &hosted.slot;
        let one = self.kept.of(slot).ok_or_else(|| missing(slot))?;
        let picked = self.picked(&one)?;
        let task = lock(&self.tasks).get(slot).cloned();
        let task = task.filter(|_| picked.is_none()).unwrap_or_default();
        let key = |name: &str| one.get(name).cloned().unwrap_or(Value::Null);
        let reach = json!({
            "id": key("id"), "scope": key("scope"), "workspace": key("workspace"),
            "epic": key("epic"), "preset": key("preset"),
        });
        let start = json!({
            "do": "start", "by": "hmz", "agent": key("nous"), "task": task, "resume": picked,
            "ai": reach, "scratch": self.kept.scratch(ident(&one)).to_string_lossy(),
        });
        let started = hosted.chat(start).await;
        lock(&self.tasks).remove(slot);
        started.map_err(|why| RpcError { code: 409, ..why })?;
        self.follows(hosted, ident(&one), picked.is_some());
        Ok(())
    }

    async fn again(&self, hosted: &Arc<Hosted>) -> anyhow::Result<()> {
        if self.kept.lacks(&hosted.slot)? {
            // Forgotten while its runner was between two daemons, or as the start of it was lost
            // with the last one. A conversation is kept before its host is started, so that this
            // is never one still to be written down.
            self.ends(hosted).await;
            return Err(anyhow::Error::from(missing(&hosted.slot)).context("its host is closed"));
        }
        let one = self.kept.of(&hosted.slot);
        let one = one.ok_or_else(|| missing(&hosted.slot))?;
        let listens = self.listens(&one);
        self.follows(hosted, ident(&one), !text(&one, "record").is_empty());
        listens
    }

    fn went(&self, slot: &str) {
        let Some(listening) = lock(&self.open).remove(slot) else {
            return;
        };
        listening.cancel();
        let _ = std::fs::remove_file(at(&self.places, slot));
        let Some(app) = lock(&self.app).upgrade() else {
            return;
        };
        for one in app.sessions.listed() {
            if one.reach.as_ref().is_some_and(|reach| reach.slot == slot) {
                one.close();
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use serde_json::json;

    use super::*;
    use crate::server::strangers::{Strangers, is_answered};

    /// A connection of another user to a scoped link is closed, and its greeting not answered,
    /// where one of this user's is.
    #[tokio::test]
    async fn another_user_is_not_answered_on_a_scoped_link() {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        places.ensure_dirs().unwrap();
        let app = DaemonApp::new(places.clone());
        let links = app.part::<Links>();
        links.serves(&app);
        let one = json!({"slot": "ai:one", "scope": "daemon", "preset": "read-only"});
        links.listens(one.as_object().unwrap()).unwrap();
        let at = at(&places, "ai:one");
        let others = Strangers::all();
        assert!(!is_answered(&at).await);
        drop(others);
        assert!(is_answered(&at).await);
    }

    /// REQ-DAEMON-001: her link is reached however long the path of the machine directory is,
    /// which no socket's own may be, and is nobody's but the user's.
    #[tokio::test]
    async fn a_scoped_link_is_reached_in_a_directory_too_deep_for_a_socket() {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(&root.path().join("deep/".repeat(30)));
        places.ensure_dirs().unwrap();
        let app = DaemonApp::new(places.clone());
        let links = app.part::<Links>();
        links.serves(&app);
        let one = json!({"slot": "ai:one", "scope": "daemon", "preset": "read-only"});
        links.listens(one.as_object().unwrap()).unwrap();
        let at = at(&places, "ai:one");
        assert!(at.as_os_str().len() > 108);
        let mode = std::fs::metadata(&at).unwrap().permissions().mode();
        assert_eq!(mode & 0o777, 0o600);
        let link = super::super::link::Link::new(at, String::new());
        let said = link.call("workspaces.list", Entry::new()).await.unwrap();
        assert!(said["workspaces"].is_array(), "{said}");
    }
}

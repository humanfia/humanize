//! `chat.*` of a chat by its name: what is written down of it.

use std::collections::HashMap;
use std::sync::Arc;

use serde_json::{Map, Value, json};
use tokio::sync::OwnedMutexGuard;

use super::super::files::aside;
use super::super::{Ask, DaemonApp, Part, backups, workspace};
use super::{Carrying, hosted};
use crate::accounts::Accounts;
use crate::aichan::reach::Held as Reaching;
use crate::chat::rows::{TITLE, cut, detail, row};
use crate::chat::shelf::Shelf;
use crate::chat::{carried_as, uncopied};
use crate::epic::{Had, folded, forked, going, note, strerror};
use crate::rpc::{RpcError, RpcResult};
use crate::trace::runs::Runs;

/// The most rows of a page.
const PAGE: u64 = 200;

/// An integer a call takes, its default where it says none, refused outside its range.
pub(super) fn within(ask: &Ask, name: &str, or: u64, least: u64) -> Result<usize, RpcError> {
    let most = (name == "limit").then_some(PAGE);
    let Some(said) = ask.params.get(name).filter(|one| !one.is_null()) else {
        return Ok(or as usize);
    };
    let read = said.as_u64().filter(|one| *one >= least);
    let read = read.filter(|one| most.is_none_or(|most| *one <= most));
    read.map(|one| one as usize).ok_or_else(|| {
        let upto = most.map_or(String::new(), |most| format!(" to {most}"));
        let method = &ask.method;
        let why = format!("{method} takes {name} as integer from {least}{upto}.");
        RpcError::new(-32602, why)
    })
}

/// A reason as a refusal says it: a sentence.
pub(super) fn reason(why: &str) -> String {
    let mut said = why.chars();
    let first = said.next().map(char::to_uppercase);
    let first: String = first.into_iter().flatten().collect();
    format!("{first}{}.", said.as_str())
}

/// How the host of each chat going stands, by the chat's name; and which are Ai-chan's.
struct Stands {
    held: HashMap<String, Value>,
    hers: Vec<String>,
}

impl Stands {
    async fn now(app: &DaemonApp) -> Self {
        let mut stands = Self {
            held: HashMap::new(),
            hers: crate::aichan::kept(app).hidden(),
        };
        for (host, status) in hosted(app).await {
            let name = status["chat"].as_str().unwrap_or("").to_owned();
            if host.slot.starts_with("ai:") {
                stands.hers.push(name.clone());
            }
            stands.held.insert(name, status);
        }
        stands
    }

    fn row(&self, app: &DaemonApp, story: &Had) -> Value {
        row(&app.places, story, self.of(story), going(&story.at))
    }

    fn of(&self, story: &Had) -> Option<&Value> {
        self.held.get(&story.name())
    }
}

/// The chat a call names, which one of Ai-chan's is not to be.
async fn named(ask: &Ask) -> Result<(Arc<Had>, Stands), RpcError> {
    let name = ask.text("chat");
    let stands = Stands::now(&ask.app).await;
    if stands.hers.iter().any(|one| one == name) {
        return Err(RpcError::not_found(format!("There is no chat {name}.")));
    }
    Ok((ask.app.part::<Shelf>().named(name)?, stands))
}

/// The chats being set to something or deleted, each by one caller at a time: each finds what the
/// one before it left, and none writes a record that is being removed. Apart from [`Carrying`],
/// which is held for as long as a chat takes to be carried on.
struct Setting(Carrying);

impl Part for Setting {
    fn new(app: &DaemonApp) -> Self {
        Self(Carrying::new(app))
    }
}

/// Waits for the calls of [`Setting`] ahead of this one, unless it is given up meanwhile.
async fn alone(ask: &Ask) -> Result<OwnedMutexGuard<()>, RpcError> {
    let setting = ask.app.part::<Setting>();
    tokio::select! {
        biased;
        alone = setting.0.alone(ask.text("chat")) => Ok(alone),
        () = ask.cancelled.cancelled() => Err(RpcError::cancelled()),
    }
}

/// Writes a line of what a chat is set to, and answers its row read afresh.
///
/// Whoever else writes the record is waited for, which may take long.
async fn sets(
    ask: Ask,
    story: Arc<Had>,
    stands: Stands,
    said: Option<(&'static str, Value)>,
) -> RpcResult {
    aside(move || {
        if let Some((key, value)) = said {
            let mut line = Map::new();
            line.insert(key.to_owned(), value);
            note(&story.at, "set", line).map_err(|why| {
                let why = format!(
                    "The record of chat {} cannot be written: {}.",
                    story.name(),
                    strerror(&why)
                );
                RpcError::new(503, why)
            })?;
        }
        let again = ask.app.part::<Shelf>().named(&story.name())?;
        Ok(stands.row(&ask.app, &again))
    })
    .await
}

pub async fn list(ask: Ask) -> RpcResult {
    let of = match ask.said("workspace") {
        Some(_) => Some(workspace::named(&ask, true)?),
        None => None,
    };
    let offset = within(&ask, "offset", 0, 0)?;
    let limit = within(&ask, "limit", 50, 1)?;
    let (archived, wanted) = (ask.flag("archived"), folded(ask.text("q")));
    let stands = Stands::now(&ask.app).await;
    let (app, session) = (ask.app.clone(), ask.session.clone());
    let reading = move || {
        let reach = Reaching::of(&app, &session);
        let mut found = app.part::<Shelf>().all(of.as_deref());
        found.retain(|one| {
            let name = one.name();
            let holds = |said: &str| folded(said).contains(&wanted);
            one.archived == archived
                && !stands.hers.contains(&name)
                && reach
                    .as_ref()
                    .is_none_or(|reach| reach.epic(&name, &one.workspace))
                && [&one.title, &one.task, &name]
                    .into_iter()
                    .any(|one| holds(one))
        });
        let page = found.iter().skip(offset).take(limit);
        let chats: Vec<Value> = page.map(|one| stands.row(&app, one)).collect();
        json!({"chats": chats, "total": found.len(), "offset": offset, "limit": limit})
    };
    let read = tokio::task::spawn_blocking(reading).await;
    read.map_err(|why| RpcError::internal(why.to_string()))
}

pub async fn get(ask: Ask) -> RpcResult {
    let story = ask.app.part::<Shelf>().named(ask.text("chat"))?;
    let stands = Stands::now(&ask.app).await;
    let status = stands.of(&story);
    let mut said = detail(&ask.app.places, &story, status, going(&story.at));
    if ask.flag("trace") {
        said["trace"] = (*ask.app.part::<Runs>().transcripts(&story).await?).clone();
    }
    Ok(said)
}

pub async fn rename(ask: Ask) -> RpcResult {
    let _alone = alone(&ask).await?;
    let (story, stands) = named(&ask).await?;
    let title = ask.text("title").split_whitespace().collect::<Vec<_>>();
    let title = cut(&title.join(" "), TITLE);
    if title.is_empty() {
        return Err(RpcError::bad_request("A chat's title says something."));
    }
    sets(ask, story, stands, Some(("title", json!(title)))).await
}

pub async fn archive(ask: Ask) -> RpcResult {
    archives(ask, true).await
}

pub async fn unarchive(ask: Ask) -> RpcResult {
    archives(ask, false).await
}

async fn archives(ask: Ask, archived: bool) -> RpcResult {
    let _alone = alone(&ask).await?;
    let (story, stands) = named(&ask).await?;
    let said = (story.archived != archived).then_some(("archived", json!(archived)));
    sets(ask, story, stands, said).await
}

/// Writes a chat no host holds as carried on by another agent; one a host holds was given it by
/// that host already.
pub async fn agent(ask: Ask) -> RpcResult {
    let (story, stands) = named(&ask).await?;
    let name = story.name();
    if stands.of(&story).is_some() {
        return sets(ask, story, stands, None).await;
    }
    // Not under a process that is no host, which reads its record as it opened it.
    if going(&story.at) {
        let why = format!("Chat {name} has a turn open; change its model once it is done.");
        return Err(RpcError::conflict(why));
    }
    let Some(now) = story.agents.last() else {
        let why = format!("Chat {name} says no agent of its own.");
        return Err(RpcError::conflict(why));
    };
    let wanted = carried_as(&ask.app.places, now, ask.text("agent"))?;
    if wanted.spec() == now.spec() {
        return sets(ask, story, stands, None).await;
    }
    let accounts = ask.app.part::<Accounts>();
    if let Some(harness) = accounts.known().named(&now.backend) {
        let info = accounts.drivers.tell(harness).await?.info;
        if info.is_some_and(|one| one.profile.forks != Some(true)) {
            return Err(uncopied(&now.backend).into());
        }
    }
    let said = json!([wanted.to_json()]);
    sets(ask, story, stands, Some(("agents", said))).await
}

pub async fn fork(ask: Ask) -> RpcResult {
    let (story, stands) = named(&ask).await?;
    // Not while its conversation may be written: under a turn open on a host, or any process but
    // a host, which says nothing of its turns.
    let open = match stands.of(&story) {
        Some(status) => status["turn"] != "done",
        None => going(&story.at),
    };
    if open {
        let name = story.name();
        let why = format!("Chat {name} has a turn open; fork it once it is done.");
        return Err(RpcError::conflict(why));
    }
    let at = story.at.clone();
    let forked = tokio::task::spawn_blocking(move || forked(&at)).await;
    let forked = forked.map_err(|why| RpcError::internal(why.to_string()))?;
    let forked = forked.map_err(|why| RpcError::conflict(reason(&why)))?;
    let name = forked.file_name().unwrap_or_default().to_string_lossy();
    Ok(json!({ "chat": name }))
}

pub async fn backup(ask: Ask) -> RpcResult {
    let (story, _) = named(&ask).await?;
    let to = backups::to(&ask)?;
    aside(move || backups::queued(&ask, &story.at, to.as_deref(), &story.backup)).await
}

pub async fn delete(ask: Ask) -> RpcResult {
    let _alone = alone(&ask).await?;
    let (story, stands) = named(&ask).await?;
    let name = story.name();
    if stands.of(&story).is_some() || going(&story.at) {
        let why = format!("Chat {name} has a turn open; delete it once it is done.");
        return Err(RpcError::conflict(why));
    }
    aside(move || {
        // A worktree it worked in is never removed.
        std::fs::remove_dir_all(&story.at).map_err(|why| {
            let why = strerror(&why);
            RpcError::new(503, format!("Chat {name} cannot be deleted: {why}."))
        })?;
        let of = workspace::resolved(story.workspace.as_ref());
        ask.app.hosts.sweeps(&of);
        Ok(json!({}))
    })
    .await
}

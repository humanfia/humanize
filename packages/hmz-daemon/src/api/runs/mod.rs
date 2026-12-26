//! `runs.*`: the epics recorded, each carried away whole and brought in.

mod attempt;
mod import;
mod one;
mod rows;

use std::sync::Arc;

use serde_json::{Value, json};
use time::OffsetDateTime;

use super::files::{aside, within};
use super::{Ask, DaemonApp, Part, workspace};
use crate::backup::{Kept, configured};
use crate::epic::strerror;
use crate::rpc::{RpcError, RpcResult};
use crate::store::artifacts::{catalog, media_type, verified};
use crate::store::bundle::{self, Laying};
use crate::store::epics::{Kind, Runs, spending, unreadable};

use rows::{Found, listed, running};

methods! {
    "runs.list" => list,
    "runs.get" => get,
    "runs.artifacts" => artifacts,
    "runs.artifact" => artifact,
    "runs.bundle" => bundled,
    "runs.backup" => backup,
    "runs.import" => import::import,
    "runs.usage" => usage,
    "runs.attempt" => attempt::attempt,
}

/// The most rows one page of the list holds.
const PAGE: u64 = 200;
/// The most days `runs.usage` sums.
const DAYS: u64 = 365;

/// Every epic and chat of this machine, as last read.
pub struct Recorded {
    pub epics: Arc<Runs>,
    pub chats: Arc<Runs>,
}

impl Part for Recorded {
    fn new(app: &DaemonApp) -> Self {
        let of = |kind| Arc::new(Runs::new(app.places.clone(), kind));
        Self {
            epics: of(Kind::Epic),
            chats: of(Kind::Chat),
        }
    }
}

/// The workspace a call asks after, there still or not, or None for every one.
fn asked_of(ask: &Ask) -> Result<Option<String>, RpcError> {
    let said = ask.params.get("workspace");
    said.map(|_| workspace::named(ask, true)).transpose()
}

/// A reason as a refusal says it: a sentence.
pub(super) fn sentence(why: &str) -> String {
    let mut rest = why.chars();
    let first = rest.next().into_iter().flat_map(char::to_uppercase);
    first.chain(rest).chain(['.']).collect()
}

async fn list(ask: Ask) -> RpcResult {
    let offset = within(&ask, "offset", 0, 0, None)?;
    let limit = within(&ask, "limit", 50, 1, Some(PAGE))?;
    let of = asked_of(&ask)?;
    let going = running(&ask.app).await;
    aside(move || {
        let wanted = Found {
            how: ask.text("status"),
            flow: ask.text("flow"),
            text: ask.text("q"),
        };
        let page = (offset as usize, limit as usize);
        listed(&ask, &going, of.as_deref(), &wanted, page).map_err(|why| {
            let (of, why) = (of.as_deref().unwrap_or(""), strerror(&why));
            unreadable(format!("The epics of {of} cannot be listed: {why}."))
        })
    })
    .await
}

async fn get(ask: Ask) -> RpcResult {
    let going = running(&ask.app).await;
    aside(move || one::one(&ask, &going)).await
}

async fn artifacts(ask: Ask) -> RpcResult {
    aside(move || {
        let ran = ask.app.part::<Recorded>().epics.named(ask.text("name"))?;
        Ok(json!({"artifacts": catalog(&ran.at)}))
    })
    .await
}

fn failed(why: &std::io::Error) -> RpcError {
    RpcError::internal(sentence(&strerror(why)))
}

async fn artifact(ask: Ask) -> RpcResult {
    aside(move || {
        let ran = ask.app.part::<Recorded>().epics.named(ask.text("name"))?;
        let digest = ask.text("digest");
        let (file, size, names) = verified(&ran.at, digest)?;
        let shown = names.first().map_or(digest, String::as_str);
        let handle = ask.app.files.reading(&ask.session, file, None);
        Ok(json!({
            "handle": handle.map_err(|why| failed(&why))?, "name": shown, "names": names,
            "size": size, "digest": digest, "type": media_type(shown),
        }))
    })
    .await
}

async fn bundled(ask: Ask) -> RpcResult {
    let backups = ask.app.part::<Kept>().0.clone();
    aside(move || {
        let ran = ask.app.part::<Recorded>().epics.named(ask.text("name"))?;
        let with = Laying {
            places: &ask.app.places,
            harnesses: backups.harnesses(),
        };
        let made = || {
            let scratch = ask.app.files.scratch()?;
            let into = scratch.path();
            let (at, manifest) = bundle::bundle(&with, &ran.at, into, ask.flag("artifacts"))?;
            let file = std::fs::File::open(at)?;
            let size = file.metadata()?.len();
            let handle = ask.app.files.reading(&ask.session, file, Some(scratch))?;
            Ok(json!({
                "handle": handle, "filename": format!("{}{}", ran.name(), bundle::EXTENSION),
                "size": size, "type": bundle::TYPE, "manifest": manifest,
            }))
        };
        made().map_err(|why| failed(&why))
    })
    .await
}

async fn backup(ask: Ask) -> RpcResult {
    let backups = ask.app.part::<Kept>().0.clone();
    aside(move || {
        let to = match ask.params.get("to").and_then(Value::as_array) {
            None => None,
            Some(to) => {
                let to: Option<Vec<String>> = to
                    .iter()
                    .map(|one| Some(one.as_str()?.to_owned()))
                    .collect();
                Some(to.ok_or_else(|| {
                    RpcError::invalid_params("runs.backup takes to as array of strings.")
                })?)
            }
        };
        let ran = ask.app.part::<Recorded>().epics.named(ask.text("name"))?;
        let none = || RpcError::conflict("There is no backup target: add one in Settings.");
        // Whatever is named, by the epic as it was started among them: none of it is there.
        if configured(&ask.app.places).0.is_empty() {
            return Err(none());
        }
        let own = Some(&ran.backup).filter(|own| !own.is_empty());
        let picked = backups.chosen(to.as_ref().or(own).map(Vec::as_slice));
        let picked = picked.map_err(|why| RpcError::bad_request(sentence(&why)))?;
        if picked.is_empty() {
            return Err(none());
        }
        // How it went is read off the epic, as it is asked for again.
        backups.push(&ran.at, &picked, "manual");
        Ok(json!({"queued": picked}))
    })
    .await
}

async fn usage(ask: Ask) -> RpcResult {
    let days = within(&ask, "days", 30, 1, Some(DAYS))?;
    let of = asked_of(&ask)?;
    aside(move || {
        let recorded = ask.app.part::<Recorded>();
        let mut runs = recorded.epics.all(of.as_deref());
        runs.extend(recorded.chats.all(of.as_deref()));
        Ok(spending(&runs, days as u32, OffsetDateTime::now_utc()))
    })
    .await
}

//! `backups.*`: the epics and chats a backup target holds, and one brought in here.

use std::collections::HashSet;
use std::path::Path;

use serde_json::{Value, json};

use super::Ask;
use super::files::aside;
use super::runs::{Recorded, sentence};
use super::workspace::resolved;
use crate::backup::{Failed, Kept, configured};
use crate::rpc::{RpcError, RpcResult};
use crate::store::bundle::plain;
use crate::store::epics::{RanIn, name_of};

methods! {
    "backups.epics" => epics,
    "backups.pull" => pull,
}

/// Why a target did not do what was asked of it, with no credential.
fn failed(target: &str, why: &Failed) -> RpcError {
    match why {
        Failed::Refused(why) => RpcError::bad_request(sentence(&plain(why))),
        Failed::Unreached(why) => {
            RpcError::new(502, sentence(&format!("{target}: {}", plain(why))))
        }
    }
}

/// The targets a call names, or None for those it leaves to be.
pub(super) fn to(ask: &Ask) -> Result<Option<Vec<String>>, RpcError> {
    let to = ask.params.get("to").and_then(Value::as_array);
    let to = to.map(|to| {
        let to = to.iter().map(|one| Some(one.as_str()?.to_owned()));
        let to: Option<Vec<String>> = to.collect();
        let why = || format!("{} takes to as array of strings.", ask.method);
        to.ok_or_else(|| RpcError::invalid_params(why()))
    });
    to.transpose()
}

/// Queues a backup of an epic or a chat, as `runs.backup` and `chat.backup` answer it: `to` the
/// targets the call names, else its `own`, else the defaults.
pub(super) fn queued(ask: &Ask, at: &Path, to: Option<&[String]>, own: &[String]) -> RpcResult {
    let none = || RpcError::conflict("There is no backup target: add one in Settings.");
    // Whatever is named, by what it was started with among them: none of it is there.
    if configured(&ask.app.places).0.is_empty() {
        return Err(none());
    }
    let own = Some(own).filter(|own| !own.is_empty());
    let backups = &ask.app.part::<Kept>().0;
    let picked = backups.chosen(to.or(own));
    let picked = picked.map_err(|why| RpcError::bad_request(sentence(&why)))?;
    if picked.is_empty() {
        return Err(none());
    }
    // How it went is read off the epic, as it is asked for again.
    backups.push(at, &picked, "manual");
    Ok(json!({"queued": picked}))
}

async fn epics(ask: Ask) -> RpcResult {
    let backups = ask.app.part::<Kept>().0.clone();
    aside(move || {
        let target = ask.text("target");
        let held = backups.stored(target).map_err(|why| failed(target, &why))?;
        let recorded = ask.app.part::<Recorded>();
        let mut ran_in = RanIn::default();
        let here: HashSet<(String, String)> = [&recorded.epics, &recorded.chats]
            .into_iter()
            .flat_map(|runs| runs.all(None))
            .map(|ran| (ran_in.of(&ran).to_owned(), ran.name()))
            .collect();
        let told = held.iter().rev().map(|one| {
            // Where one brought in would be put.
            let ran_in = match &*one.workspace {
                "" => String::new(),
                said => resolved(Path::new(said)),
            };
            one.told(here.contains(&(ran_in, one.epic.clone())))
        });
        Ok(json!({"epics": told.collect::<Vec<Value>>()}))
    })
    .await
}

async fn pull(ask: Ask) -> RpcResult {
    let backups = ask.app.part::<Kept>().0.clone();
    aside(move || {
        let target = ask.text("target");
        let at = backups.pulled(target, ask.text("key"));
        let at = at.map_err(|why| failed(target, &why))?;
        Ok(json!({"name": name_of(&at)}))
    })
    .await
}

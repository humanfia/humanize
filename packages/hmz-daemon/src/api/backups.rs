//! `backups.*`: the epics and chats a backup target holds, and one brought in here.

use std::collections::HashSet;
use std::path::Path;

use serde_json::{Value, json};

use super::Ask;
use super::files::aside;
use super::runs::{Recorded, sentence};
use super::workspace::resolved;
use crate::backup::{Failed, Kept};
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

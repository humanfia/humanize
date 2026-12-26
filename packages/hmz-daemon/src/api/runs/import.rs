//! An archive somebody sent, or that is on this machine, brought in.

use std::path::{Path, PathBuf};
use std::sync::LazyLock;
use std::time::Duration;

use regex::Regex;
use serde_json::json;

use super::{Recorded, sentence};
use crate::api::files::aside;
use crate::api::workspace::resolved;
use crate::api::{Ask, DaemonApp};
use crate::rpc::{RpcError, RpcResult};
use crate::store::bundle::{Refused, imported};
use crate::store::epics::{checked, foreign, liveness, name_of};
use crate::store::running::{Ended, Program};

/// The longest name, in bytes, an archive may be sent under.
const NAME: usize = 255;
/// How long a Windows path is given to be put as this machine has it.
const PATIENCE: Duration = Duration::from_secs(10);

pub async fn import(ask: Ask) -> RpcResult {
    aside(move || match (ask.said("handle"), ask.said("path")) {
        (Some(handle), None) => {
            let taken = ask.app.files.taken(&ask.session, handle)?;
            let named = plain(&taken.name).then(|| taken.path.with_file_name(&taken.name));
            let named = named.ok_or_else(|| RpcError::bad_request("That is not a file name."))?;
            std::fs::rename(&taken.path, &named)
                .map_err(|why| RpcError::internal(sentence(&why.to_string())))?;
            brings(&ask.app, &named)
        }
        (None, Some(path)) => {
            let at = local(path);
            if !at.is_absolute() {
                let why = "Say path as a whole path on this machine.";
                return Err(RpcError::bad_request(why));
            }
            brings(&ask.app, &at)
        }
        _ => {
            let why = "runs.import takes handle or path, one of them.";
            Err(RpcError::invalid_params(why))
        }
    })
    .await
}

fn plain(name: &str) -> bool {
    !matches!(name, "" | "." | "..") && !name.contains(['/', '\\', '\0']) && name.len() <= NAME
}

fn brings(app: &DaemonApp, archive: &Path) -> RpcResult {
    let at = imported(&app.places, archive).map_err(|why| {
        let said = format!("{why}.");
        match why {
            Refused::Here { name, .. } => RpcError::with_data(409, said, json!({"name": name})),
            Refused::Bad(_) => RpcError::bad_request(said),
        }
    })?;
    let recorded = app.part::<Recorded>();
    // A chat an earlier version kept as an epic is a chat here.
    let chat = at.starts_with(app.places.chats_dir());
    let runs = if chat {
        &recorded.chats
    } else {
        &recorded.epics
    };
    let ran = runs.read(&at).ok().flatten();
    let workspace = ran.map(|ran| ran.workspace.clone()).unwrap_or_default();
    Ok(json!({
        "name": name_of(&at),
        "workspace": if workspace.is_empty() { workspace } else { resolved(Path::new(&workspace)) },
        "resumable": checked(&at, true, liveness(&at)).is_ok(), "why": foreign(&at),
    }))
}

/// A path as it was said on this machine: under WSL, a Windows one as this side has it.
fn local(said: &str) -> PathBuf {
    static WINDOWS: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"^(?:[A-Za-z]:[\\/]|\\\\)").expect("a pattern"));
    let under = std::env::var_os("WSL_DISTRO_NAME").is_some_and(|one| !one.is_empty());
    if under && WINDOWS.is_match(said) {
        let asked = Program::new("wslpath").args(["-u", said]).runs(PATIENCE);
        if let Ok(Ended::Done(at, _)) = asked {
            return PathBuf::from(String::from_utf8_lossy(&at).trim_end_matches('\n'));
        }
    }
    PathBuf::from(said)
}

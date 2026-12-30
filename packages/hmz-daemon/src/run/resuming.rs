//! The epic a run picks up: which one it is, and what is left of the cost it may come to.

use std::path::{Component, Path, PathBuf};

use serde_json::Value;

use super::roles::refused;
use crate::api::workspace::resolved;
use crate::catalog::names::plain;
use crate::epic::{
    Check, Liveness, Uncarried, certified, checked, liveness, name_of, newest, outlay, picking,
    resumed, under,
};
use crate::places::Places;
use crate::seam::Failure;
use crate::seam::money::{Budget, Cap};

/// What picks an epic up: a run in a workspace, of a flow by its canonical reference and as it
/// was named.
#[derive(Clone, Copy)]
pub struct By<'a> {
    pub places: &'a Places,
    pub workspace: &'a Path,
    pub flows: &'a [String; 2],
}

/// The epic to pick up, where one is asked for: the newest there is for `true`, or the one named,
/// by its name in this workspace or by its path. It is checked, and checked again as it is picked
/// up: never another in its place.
pub fn picks(
    by: By<'_>,
    resumable: bool,
    asked: Option<&Value>,
) -> Result<Option<PathBuf>, Failure> {
    let said = match asked {
        None | Some(Value::Null | Value::Bool(false)) => return Ok(None),
        Some(Value::String(said)) if said.is_empty() => return Ok(None),
        Some(Value::String(said)) => Some(said.as_str()),
        Some(_) => None,
    };
    let [flow, named] = by.flows;
    let shown = plain(named);
    if !resumable {
        return Err(refused(format!(
            "{shown} does not support resuming, so there is no run to resume"
        )));
    }
    let here = resolved(by.workspace);
    let kept = under(&by.places.epics_dir(), Path::new(&here));
    let found = match said {
        Some(said) if said.contains('/') || said.starts_with('.') => {
            let parts = Path::new(said).components();
            let said: PathBuf = parts.filter(|one| *one != Component::CurDir).collect();
            // From the workspace, wherever this process is.
            by.workspace.join(said)
        }
        Some(said) => kept.join(said),
        None => resumed(by.places, flow, by.workspace).ok_or_else(|| {
            let mut all = newest(by.places, flow, by.workspace);
            let going = all.find(|one| liveness(one) == Liveness::Running);
            let why = going.map_or("none saved any progress".to_owned(), |one| {
                let going = name_of(&one);
                format!("{going}, the newest epic of its line, is still going")
            });
            refused(format!("{shown} has no run to resume here: {why}"))
        })?,
    };
    // An epic kept anywhere else is refused without a lock, which would be left behind there.
    let beside = found.parent().map(resolved);
    let still = if kept.is_dir() && beside == Some(resolved(&kept)) {
        let held = picking(&kept).map_err(|why| {
            Uncarried::Stands(format!("{} cannot be resumed: {why}", name_of(&found)))
        })?;
        Some(held)
    } else {
        None
    };
    let asks = Check {
        workspace: Some(by.workspace),
        flows: by.flows,
        ..Check::default()
    };
    checked(by.places, &found, &asks)?;
    drop(still);
    Ok(Some(found))
}

/// What a run picking up an epic may spend, as what its line spent stands.
pub fn left(cap: &Cap, found: &Path) -> Result<Budget, Failure> {
    cap.over(outlay(found), certified(found), found)
}

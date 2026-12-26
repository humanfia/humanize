//! The epic a run picks up: which one it is, and what is left of the cost it may come to.

use std::path::{Component, Path, PathBuf};

use hmz_wire::harness::Strictness;
use serde_json::Value;

use super::figures::general;
use super::lines::{newest, resumed};
use super::live::{Liveness, liveness};
use super::record::name;
use super::roles::refused;
use super::spent::{Spent, certified, outlay};
use super::taking::{Bars, By, Taking, checked, picking, taking};
use crate::api::workspace::resolved;
use crate::epic::under;
use crate::seam::Failure;
use crate::seam::flow::Launch;
use crate::seam::money::{Budget, Counting, spelled};

/// How the finite cost limit of a run is held over the line of the epic it picks up.
#[derive(Debug, Clone, Copy)]
pub struct Cap {
    pub budget: Budget,
    pub level: Strictness,
}

impl Cap {
    /// What a run going on from an epic may spend: its cost cap is its line's, so what the line
    /// spent before it counts against it, once. Its other limits are its own.
    pub fn left(
        &self,
        spent: Option<Spent>,
        certified: bool,
        found: &Path,
    ) -> Result<Budget, Failure> {
        let mut left = self.budget;
        let Some(cost) = left.cost.as_mut().filter(|one| one.most.is_finite()) else {
            return Ok(left);
        };
        let (own, most) = (name(found), general(cost.most));
        let because = |why: String| Err(refused(format!("{own} cannot be resumed: {why}")));
        let Some(spent) = spent else {
            return because(format!(
                "what its line spent cannot be counted, so cost={most} cannot hold what it goes \
                 on to spend; resume it with budget.cost=inf"
            ));
        };
        if self.level != Strictness::Off && !certified {
            return because(format!(
                "its line was counted under an older rule than Humanize counts spend by now, so \
                 cost={most} cannot hold it; resume it with budget.cost=inf"
            ));
        }
        if self.level == Strictness::Exact && spent.counting != Counting::Exact {
            return because(format!(
                "some of what its line spent is accounted rather than exact, which strict cost \
                 caps that take only what is exact cannot hold under cost={most}; resume it with \
                 budget.cost=inf, or with strict_cost_caps = \"accounted\""
            ));
        }
        if spent.cost >= cost.most {
            return because(format!(
                "its line has spent {} of cost={most} already; raise budget.cost to go on",
                spelled(spent.cost, true)
            ));
        }
        cost.most -= spent.cost;
        Ok(left)
    }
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
    if !resumable {
        return Err(refused(format!(
            "{named} does not support resuming, so there is no run to resume"
        )));
    }
    let here = resolved(by.workspace);
    let kept = under(by.epics, Path::new(&here));
    let found = match said {
        Some(said) if said.contains('/') || said.starts_with('.') => {
            let parts = Path::new(said).components();
            let said: PathBuf = parts.filter(|one| *one != Component::CurDir).collect();
            // From the workspace, wherever this process is.
            by.workspace.join(said)
        }
        Some(said) => kept.join(said),
        None => resumed(flow, &kept, &here).ok_or_else(|| {
            let mut all = newest(flow, &kept, &here).into_iter();
            let going = all.find(|one| liveness(one) == Liveness::Running);
            let why = going.map_or("none saved any progress".to_owned(), |one| {
                let going = name(&one);
                format!("{going}, the newest epic of its line, is still going")
            });
            refused(format!("{named} has no run to resume here: {why}"))
        })?,
    };
    // An epic kept anywhere else is refused without a lock, which would be left behind there.
    let beside = found.parent().map(resolved);
    let still = if kept.is_dir() && beside == Some(resolved(&kept)) {
        let held = picking(&kept);
        let held =
            held.map_err(|why| Bars::Other(format!("{} cannot be resumed: {why}", name(&found))))?;
        Some(held)
    } else {
        None
    };
    checked(&found, by)?;
    drop(still);
    Ok(Some(found))
}

/// What a run picking up an epic may spend, as what its line spent stands.
pub fn left(cap: &Cap, found: &Path) -> Result<Budget, Failure> {
    cap.left(outlay(found), certified(found), found)
}

/// Picks up the epic a launch names, the epics beside it held still for as long as what this
/// answers lasts, with what is left to spend: what the run's own epic is made and put in place
/// under. None for a launch that picks up none. It waits, off the loop.
pub fn takes(epics: &Path, launch: &Launch) -> Result<Option<(Taking, Budget)>, Failure> {
    let Some(source) = &launch.resume else {
        return Ok(None);
    };
    let by = By {
        epics,
        workspace: &launch.workspace,
        flows: [&launch.spec.r#ref, &launch.flow.named],
    };
    let took = taking(source, by)?;
    let level = match (launch.strictly_capped, launch.admitted.accounted) {
        (false, _) => Strictness::Off,
        (true, true) => Strictness::Accounted,
        (true, false) => Strictness::Exact,
    };
    let cap = Cap {
        budget: launch.admitted.asked,
        level,
    };
    let left = cap.left(took.spent, took.certified, source)?;
    Ok(Some((took, left)))
}

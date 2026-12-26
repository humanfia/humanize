//! One epic, whole.

use std::collections::HashMap;

use serde_json::{Map, Value, json};

use super::Recorded;
use super::rows::{Going, Told, held_by, row};
use crate::api::Ask;
use crate::rpc::RpcResult;
use crate::store::epics::{
    Barred, Called, Liveness, Ran, RanIn, checked, ending, foreign, line, liveness, name_of,
    picking, reason, state, tree, unreadable,
};

/// The epic a call names, as `runs.get` answers it.
pub fn one(ask: &Ask, going: &[Going]) -> RpcResult {
    let epics = ask.app.part::<Recorded>().epics.clone();
    let ran = epics.named(ask.text("name"))?;
    let mut ran_in = RanIn::default();
    let workspace = ran_in.of(&ran).to_owned();
    let beside = epics.all(Some(&workspace));
    let all = beside.iter().map(|one| (one.at.clone(), liveness(&one.at)));
    let held = held_by(&beside, going, &all.collect::<HashMap<_, _>>());
    let held = held.get(&ran.at).copied();
    let told = Told::of(ask);
    let may = |epic: &str| epic == ran.name || told.told(epic, &workspace);

    // Whether it goes, what stands in its way and the line it is of are of one moment: read
    // with every epic beside it held still, as where one is picked up.
    let kept = ran.at.parent().unwrap_or(&ran.at);
    let still = picking(kept);
    let live = liveness(&ran.at);
    let (picks_up, barred) = match &still {
        Err(why) => {
            let why = format!("{} cannot be resumed: {}", ran.name, reason(why));
            (false, why)
        }
        Ok(_) => match checked(&ran.at, told.all(), live) {
            Ok(()) => (true, String::new()),
            // No reason not to start afresh.
            Err(Barred::Unsaved(_)) => (false, String::new()),
            Err(Barred::Unreadable(why)) => return Err(unreadable(why)),
            Err(Barred::Other(why)) => (false, why),
        },
    };
    let lined: Vec<String> = line(&ran.at).iter().map(|one| name_of(one)).collect();
    drop(still);

    let how = ending(&ran, held.is_some() || live != Liveness::Stopped);
    let mut said = row(&ask.app.places, &ran, &workspace, how, held);
    said.extend(whole(&ran));
    if !may(&ran.picked_up) {
        said.insert("picked_up".into(), json!(""));
    }
    let lined: Vec<&String> = lined.iter().filter(|one| may(one)).collect();
    let rest = json!({
        "picks_up": picks_up, "foreign": foreign(&ran.at),
        // What cannot be told is said as such, never as nothing kept.
        "state": state(&ran.at).ok(), "unread": ran.unread, "calls": calls(&tree(&ran.at)),
        "liveness": live.word(), "line": lined, "barred": barred,
    });
    said.extend(rest.as_object().cloned().unwrap_or_default());
    Ok(Value::Object(said))
}

/// What is said of an epic asked for alone, beyond its row.
fn whole(ran: &Ran) -> Map<String, Value> {
    let agents = ran.agents.iter().map(|one| {
        let name = if one.name.is_empty() {
            &one.role
        } else {
            &one.name
        };
        json!({
            "name": name, "role": one.role, "runs": one.spec(), "backend": one.backend,
            "model": one.model, "effort": one.effort, "provider": one.provider,
        })
    });
    let sessions = ran.sessions.iter().map(|one| {
        json!({
            "agent": one.agent, "backend": one.backend, "provider": one.provider,
            "ident": one.ident, "name": one.name, "at": one.at, "flow": one.flow,
            "parent": one.parent, "record": one.record, "where": one.place,
            // An earlier version's word for it.
            "harness": if one.harness == "self" { "env" } else { &one.harness },
        })
    });
    let said = json!({
        "at": ran.at.to_string_lossy(), "task": ran.task, "ref": ran.reference,
        "agents": agents.collect::<Vec<_>>(), "sessions": sessions.collect::<Vec<_>>(),
        "envs": ran.envs, "used": ran.used, "params": ran.params, "budget": ran.budget,
        "picked_up": ran.picked_up, "spent_before": ran.spent_before,
        "profile_flow": ran.profile_flow, "profile_environment": ran.profile_environment,
    });
    said.as_object().cloned().unwrap_or_default()
}

fn calls(called: &[Called]) -> Vec<Value> {
    let said = called.iter().map(|one| {
        json!({
            "flow": one.flow, "task": one.task, "record": one.record, "began": one.began,
            "ended": one.ended, "how": one.how, "calls": calls(&one.calls),
        })
    });
    said.collect()
}

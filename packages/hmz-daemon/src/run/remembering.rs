//! What a workspace is set up to run a flow with: what its next epic opens on.

use crate::wire::flow::FlowSpec;
use crate::wire::pyjson::quoted;
use serde_json::{Map, Value, json};

use super::admission::Grounds;
use super::budget;
use super::drivers::Drivers;
use super::setting::missing;
use super::specs::is_virtual;
use crate::api::workspace::resolved;
use crate::catalog::names::plain;
use crate::harness::spec::{AUTO, parted};
use crate::places::Places;
use crate::rpc::RpcError;
use crate::seam::flow::NamedBy;
use crate::seam::money::lasting;
use crate::seam::reach::Nous;
use crate::store::settings::{read_settings_json, restored, update_settings};
use std::path::Path;

/// A set-up that was checked, to be written down.
#[derive(Debug, Clone, PartialEq)]
pub struct Setup {
    flow: String,
    agents: Map<String, Value>,
    /// What is not said here is left as it was kept.
    envs: Option<Map<String, Value>>,
    params: Option<Map<String, Value>>,
    /// Nothing at all erases the one kept.
    budget: Map<String, Value>,
    profiles: [bool; 2],
    backup: Option<Vec<String>>,
}

/// An agent as a settings file spells one, on one line, or None for a text that is none. A word
/// alone is a virtual nous, where the book has one of that name.
fn agent(said: &str, drivers: &dyn Drivers, book: &dyn Nous) -> Option<String> {
    let breaks = |one: char| {
        matches!(
            one,
            '\n' | '\r' | '\x0b' | '\x0c' | '\x1c'..='\x1e' | '\u{85}' | '\u{2028}' | '\u{2029}'
        )
    };
    if said.is_empty() || said.contains(breaks) {
        return None;
    }
    let Some((head, rest)) = said.split_once('/') else {
        let named = is_virtual(said, drivers) && book.entry(said).is_ok();
        return named.then(|| said.to_owned());
    };
    let (cli, account) = match head.split_once('@') {
        Some((_, "")) => return None,
        Some((cli, account)) => (cli, format!("@{account}")),
        None => (head, String::new()),
    };
    let (model, effort) = parted(rest);
    if cli.is_empty() || model.trim().is_empty() || head.contains(char::is_whitespace) {
        return None;
    }
    let effort = if effort.is_empty() { AUTO } else { effort };
    Some(format!("{cli}{account}/{model}:{effort}"))
}

/// A budget as settings write one: every limit, its duration in ISO 8601.
fn saved(said: &Map<String, Value>) -> Map<String, Value> {
    let duration = match said.get("duration") {
        None | Some(Value::Null) => Value::Null,
        Some(one) => match budget::duration(one) {
            Some(seconds) => {
                let sign = if seconds < 0.0 { "-" } else { "" };
                json!(format!("{sign}{}", lasting(seconds.abs())))
            }
            // Left as it was said, for a start with it to be refused by its host.
            None => return said.clone(),
        },
    };
    let mut whole = Map::new();
    whole.insert("cost".into(), Value::Null);
    whole.insert("output_tokens".into(), Value::Null);
    whole.insert("graceful".into(), json!(true));
    whole.extend(said.clone());
    whole.insert("duration".into(), duration);
    whole
}

/// Checks what a workspace is to be set up to run a flow with, writing nothing down yet: a start
/// that is refused leaves the set-up there was. The flow is asked what it declares where that is
/// not known from the check of its start.
pub async fn remembers(
    grounds: &Grounds,
    workspace: &Path,
    said: &Map<String, Value>,
    declared: Option<FlowSpec>,
) -> Result<Setup, RpcError> {
    let bad = |why: String| Err(RpcError::bad_request(why));
    let flow = said.get("flow").and_then(Value::as_str).unwrap_or("");
    let offered = grounds.flows.offered(workspace).await;
    if !offered.iter().any(|one| one.0 == flow) {
        let why = format!("{} is not a flow on offer here.", plain(flow));
        return Err(RpcError::not_found(why));
    }
    let none = Map::new();
    let given = match said.get("agents") {
        None | Some(Value::Null) => &none,
        Some(Value::Object(given)) => given,
        Some(_) => return bad("agents is an object of agents as -a spells them.".to_owned()),
    };
    let unset = |why: String| RpcError::not_found(format!("{flow} cannot be set up: {why}"));
    let spec = match declared {
        Some(spec) => Ok(spec),
        None => match grounds.flows.find(workspace, flow, NamedBy::User).await {
            Ok(found) => grounds.declares.describe(&found).await,
            Err(why) => Err(why),
        },
    };
    let roles = spec.map_err(|why| unset(why.message))?.agents;
    let book = grounds.books.read()?;
    let one = |role: &str, said: &Value| {
        let read = said
            .as_str()
            .and_then(|said| agent(said, &*grounds.drivers, &*book));
        read.map(Value::from).ok_or_else(|| {
            let said = said
                .as_str()
                .map_or_else(|| said.to_string(), str::to_owned);
            RpcError::bad_request(format!(
                "{role} is not given an agent as -a spells one: {said}."
            ))
        })
    };
    let mut agents = Map::new();
    for (role, said) in given {
        let declared = roles.iter().find(|one| one.name == *role);
        let read = match said {
            Value::Array(_) if declared.is_some_and(|one| !one.multiple) => {
                return bad(format!("{role} accepts a single agent, not a list."));
            }
            Value::Array(all) => {
                let all = all.iter().map(|said| one(role, said));
                Value::Array(all.collect::<Result<_, _>>()?)
            }
            said => one(role, said)?,
        };
        agents.insert(role.clone(), read);
    }
    let empty = |name: &str| match agents.get(name) {
        None => true,
        Some(Value::Array(all)) => all.is_empty(),
        Some(_) => false,
    };
    let lacking: Vec<&str> = roles
        .iter()
        .filter(|one| one.required && !one.outworlder && empty(&one.name))
        .map(|one| one.name.as_str())
        .collect();
    if !lacking.is_empty() {
        return bad(format!("{flow} needs an agent for {}.", lacking.join(", ")));
    }
    let Some(limits) = said
        .get("budget")
        .and_then(Value::as_object)
        .filter(|one| !one.is_empty())
    else {
        return bad(format!(
            "{flow} needs at least one limit on what it may spend."
        ));
    };
    let backup: Option<Vec<String>> = match said.get("backup") {
        None | Some(Value::Null) => None,
        Some(said) => match said.as_array().map(|all| {
            let all = all.iter().map(|one| one.as_str().map(str::to_owned));
            all.collect::<Option<Vec<_>>>()
        }) {
            Some(Some(all)) => Some(all),
            _ => return bad("backup is a list of backup target names.".to_owned()),
        },
    };
    let settings = read_settings_json(&grounds.places.settings_toml())?;
    let unknown = missing(&settings, backup.as_deref().unwrap_or_default());
    if !unknown.is_empty() {
        let unknown = unknown.join(", ");
        return bad(format!("There is no backup target named {unknown}."));
    }
    let object = |name: &str| said.get(name).and_then(Value::as_object).cloned();
    let flagged = |name: &str| said.get(name) == Some(&Value::Bool(true));
    Ok(Setup {
        flow: flow.to_owned(),
        agents,
        envs: object("envs"),
        params: object("params"),
        budget: saved(limits),
        profiles: [flagged("profile_flow"), flagged("profile_environment")],
        backup,
    })
}

/// What a table holds under a name, made where it holds no table there.
fn within<'a>(held: &'a mut Value, name: &str) -> &'a mut Value {
    if !held[name].is_object() {
        held[name] = json!({});
    }
    &mut held[name]
}

impl Setup {
    /// Writes it down as what the workspace is set up to run. What it does not say is read back
    /// out of the file as this writes it.
    pub async fn write(self, places: &Places, workspace: &Path) -> Result<(), RpcError> {
        let own = resolved(workspace);
        update_settings(&places.settings_toml(), move |held| {
            if !held.is_object() {
                let named = quoted("workspaces");
                return Err(RpcError::internal(format!("The settings hold no {named}.")));
            }
            let mine = within(within(held, "workspaces"), &own);
            mine["flow"] = json!(self.flow);
            let flows = within(mine, "flows");
            let was = flows.get(&self.flow).cloned().unwrap_or(Value::Null);
            let mut kept = Map::new();
            kept.insert("agents".into(), json!(self.agents));
            let budget = Some(&self.budget);
            for (name, given) in [
                ("envs", self.envs.as_ref()),
                ("params", self.params.as_ref()),
                ("budget", budget),
            ] {
                let one = given.or_else(|| was[name].as_object());
                if let Some(one) = one.filter(|one| !one.is_empty()) {
                    kept.insert(name.into(), restored(json!(one), &was[name]));
                }
            }
            for (name, on) in ["profile_flow", "profile_environment"]
                .iter()
                .zip(self.profiles)
            {
                if on {
                    kept.insert((*name).into(), json!(true));
                }
            }
            let was = was["backup"].as_array().map(|all| {
                let names = all.iter().filter_map(Value::as_str);
                names.map(str::to_owned).collect::<Vec<_>>()
            });
            if let Some(targets) = self.backup.clone().or(was) {
                let mut once: Vec<String> = Vec::new();
                for one in targets {
                    if !once.contains(&one) {
                        once.push(one);
                    }
                }
                kept.insert("backup".into(), json!(once));
            }
            flows[&self.flow] = Value::Object(kept);
            Ok(())
        })
        .await
    }
}

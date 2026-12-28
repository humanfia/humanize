//! What a workspace runs one flow with, as its settings keep it.

use std::sync::LazyLock;

use regex::Regex;
use serde_json::{Map, Value, json};

use super::budget;
use crate::harness::spec::{AUTO, parted};
use crate::store::backups;
use crate::store::machines::spelled;
use crate::store::settings::{restored, table};

/// Whether a word is a harness's name.
type Known<'a> = &'a dyn Fn(&str) -> bool;

/// One agent as the settings spell it, or None for what is not one: `<harness>[@<account>]/
/// <model>:<effort>`, or a nous's name, which no harness has.
pub fn agent(said: &str, known: Known) -> Option<String> {
    static WORD: LazyLock<Regex> =
        LazyLock::new(|| Regex::new("^[A-Za-z][A-Za-z0-9_.-]*$").expect("a pattern"));
    // Every character a line may end at.
    let ends = [
        '\n', '\r', '\x0b', '\x0c', '\x1c', '\x1d', '\x1e', '\u{85}', '\u{2028}', '\u{2029}',
    ];
    if said.is_empty() || said.contains(ends) {
        return None;
    }
    let Some((head, rest)) = said.split_once('/') else {
        return (WORD.is_match(said) && !known(said)).then(|| said.to_owned());
    };
    let (harness, provider) = head.split_once('@').unwrap_or((head, "-"));
    let (model, effort) = parted(rest);
    if harness.is_empty() || provider.is_empty() || model.trim().is_empty() {
        return None;
    }
    // What Unicode has as spaces, and the separators of ASCII.
    if head.contains(|one: char| one.is_whitespace() || ('\x1c'..='\x1f').contains(&one)) {
        return None;
    }
    let effort = if effort.is_empty() { AUTO } else { effort };
    Some(format!("{head}/{model}:{effort}"))
}

/// What is shown of the entry a workspace keeps for a flow, every field empty where it keeps none.
pub fn shown(entry: &Value, known: Known) -> Value {
    let kept = |name: &str| entry[name].as_object().cloned().unwrap_or_default();
    let read = |one: &Value| one.as_str().and_then(|one| agent(one, known));
    let mut agents = Map::new();
    for (role, given) in kept("agents") {
        let one = match &given {
            Value::Array(all) => all
                .iter()
                .map(read)
                .collect::<Option<Vec<_>>>()
                .map(|all| json!(all)),
            one => read(one).map(|one| json!(one)),
        };
        let Some(one) = one else {
            // Written by hand, and no setup to read half of.
            agents.clear();
            break;
        };
        agents.insert(role, one);
    }
    let mut envs = kept("envs");
    if !envs.values().all(Value::is_string) {
        envs.clear();
    }
    let on = |name: &str| entry[name] == Value::Bool(true);
    let text = |one: &Value| one.as_str().map_or_else(|| spelled(one), str::to_owned);
    let backup = entry["backup"].as_array();
    json!({
        "agents": agents,
        "envs": envs,
        "params": kept("params"),
        "budget": kept("budget"),
        "profile_flow": on("profile_flow"),
        "profile_environment": on("profile_environment"),
        "backup": backup.map(|all| all.iter().map(text).collect::<Vec<_>>()),
    })
}

/// What a client sets a flow up with. What it leaves out stays as it is kept.
#[derive(Debug, Clone, PartialEq)]
pub struct SetUp {
    agents: Map<String, Value>,
    /// Of `envs`, `params` and `budget`, those given.
    under: Map<String, Value>,
    profile_flow: Option<bool>,
    profile_environment: Option<bool>,
    backup: Option<Vec<String>>,
}

impl SetUp {
    /// Reads one, as far as it can be without the flow: not its roles, nor its params.
    pub fn read(given: &Map<String, Value>, known: Known) -> Result<Self, String> {
        const NAMES: [&str; 7] = [
            "agents",
            "envs",
            "params",
            "budget",
            "profile_flow",
            "profile_environment",
            "backup",
        ];
        let mut extra: Vec<&str> = given.keys().map(String::as_str).collect();
        extra.retain(|one| !NAMES.contains(one));
        extra.sort_unstable();
        if !extra.is_empty() {
            return Err(format!("remembered holds no {}.", extra.join(", ")));
        }
        let Some(Value::Object(all)) = given.get("agents") else {
            let why = "remembered needs agents, an agent as -a spells one by role.";
            return Err(why.to_owned());
        };
        let mut agents = Map::new();
        for (role, one) in all {
            // Any word no harness answers to: a nous since removed among them.
            let read = one.as_str().and_then(|one| agent(one, known));
            let read = read.ok_or_else(|| {
                let one = one.as_str().map_or_else(|| spelled(one), str::to_owned);
                format!("{role} is not given an agent as -a spells one: {one}.")
            })?;
            agents.insert(role.clone(), json!(read));
        }
        let mut under = Map::new();
        for name in ["envs", "params"] {
            let Some(one) = given.get(name) else {
                continue;
            };
            let texts = |held: &Map<String, Value>| held.values().all(Value::is_string);
            let held = one.as_object().filter(|held| name != "envs" || texts(held));
            let why = || format!("remembered's {name} is an object of {name} by name.");
            under.insert(name.to_owned(), json!(held.ok_or_else(why)?));
        }
        if let Some(one) = given.get("budget") {
            let limits = one.as_object().ok_or("remembered's budget is an object.")?;
            let lasting = limits.get("duration").filter(|one| !one.is_null());
            if lasting.is_some_and(|one| !one.as_str().is_some_and(|one| one.starts_with('P'))) {
                let why = "remembered's budget's duration is in ISO 8601, as PT1H is.";
                return Err(why.to_owned());
            }
            let kept = budget::kept(limits);
            let kept = kept.map_err(|why| format!("remembered's budget is not one: {why}."))?;
            under.insert("budget".to_owned(), Value::Object(kept));
        }
        let flag = |name: &str| match given.get(name) {
            None => Ok(None),
            Some(Value::Bool(on)) => Ok(Some(*on)),
            Some(_) => Err(format!("remembered's {name} is true or false.")),
        };
        let wrong = || "remembered's backup is a list of backup target names.".to_owned();
        let named = |one: &Value| {
            let one = one.as_str().filter(|one| backups::is_name(one));
            one.map(ToOwned::to_owned).ok_or_else(wrong)
        };
        let backup = given.get("backup").filter(|one| !one.is_null()).map(|one| {
            let all = one.as_array().ok_or_else(wrong)?;
            all.iter().map(named).collect::<Result<Vec<_>, _>>()
        });
        Ok(Self {
            agents,
            under,
            profile_flow: flag("profile_flow")?,
            profile_environment: flag("profile_environment")?,
            backup: backup.transpose()?,
        })
    }

    /// Writes it into a workspace's entry as what `flow` is set up with, and as the flow last set
    /// up there.
    pub fn remember(&self, mine: &mut Map<String, Value>, flow: &str) {
        mine.insert("flow".into(), json!(flow));
        let flows = table(mine, "flows");
        let was = flows.get(flow).cloned().unwrap_or_default();
        let mut kept = Map::new();
        kept.insert("agents".into(), Value::Object(self.agents.clone()));
        for name in ["envs", "params", "budget"] {
            let given = self.under.get(name);
            let one = given.map_or_else(
                || was[name].clone(),
                |one| restored(one.clone(), &was[name]),
            );
            if one.as_object().is_some_and(|one| !one.is_empty()) {
                kept.insert(name.into(), one);
            }
        }
        for (name, said) in [
            ("profile_flow", self.profile_flow),
            ("profile_environment", self.profile_environment),
        ] {
            // Off is what a flow nobody has said anything of is.
            if said.unwrap_or(was[name] == Value::Bool(true)) {
                kept.insert(name.into(), json!(true));
            }
        }
        let was = was["backup"].as_array().cloned();
        let targets = self
            .backup
            .as_ref()
            .map(|all| all.iter().map(|one| json!(one)).collect());
        if let Some(all) = targets.or(was) {
            let mut once: Vec<Value> = Vec::new();
            for one in all {
                if !once.contains(&one) {
                    once.push(one);
                }
            }
            kept.insert("backup".into(), json!(once));
        }
        flows.insert(flow.to_owned(), Value::Object(kept));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn what_is_no_agent_is_none() {
        let known = |name: &str| name == "claude";
        let agents =
            |given: Value| shown(&json!({"agents": {"a": given}}), &known)["agents"].clone();
        assert_eq!(agents(json!("claude/m")), json!({"a": "claude/m:auto"}));
        for given in [
            json!(null),
            json!(1),
            json!({"b": 1}),
            json!([1]),
            json!([null]),
            // No harness's name, nor what a nous may be called.
            json!("2fast"),
            json!("smart@work"),
            json!("smart:high"),
        ] {
            assert_eq!(agents(given.clone()), json!({}), "{given}");
        }
    }
}

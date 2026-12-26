//! What each role of a flow is given, held to what the flow declares of it.

use std::collections::{BTreeMap, BTreeSet};

use hmz_wire::flow::{AgentRole, EnvRole, FlowSpec, Mode};
use hmz_wire::pyjson::quoted;
use serde_json::{Map, Value};

use super::drivers::{Drivers, EnvKind, Harness, Machines, roles};
use super::specs::{AgentSpec, EnvSpec, parse_agents, parse_envs};
use crate::seam::Failure;
use crate::seam::reach::{Accounts, Nous};

/// Whether a run is held to what it is given: 409, as a start is refused.
pub fn refused(why: impl Into<String>) -> Failure {
    Failure::refused(409, why)
}

/// What a flow declares, and what reads what its roles are given.
#[derive(Clone, Copy)]
pub struct Binding<'a> {
    /// The flow, as it was named.
    pub named: &'a str,
    pub spec: &'a FlowSpec,
    pub drivers: &'a dyn Drivers,
    pub book: &'a dyn Nous,
    pub accounts: &'a dyn Accounts,
    pub machines: &'a Machines,
}

/// The agents of each role, in the order they were given.
pub type Agents = Vec<(String, Vec<AgentSpec>)>;

/// One agent of a role: what the role of one is called, or `role[i]` of several, then its role.
pub fn labelled<'a>(
    agents: &'a Agents,
    spec: &'a FlowSpec,
) -> impl Iterator<Item = (String, &'a AgentRole, &'a AgentSpec)> {
    agents.iter().flat_map(move |(name, all)| {
        let role = spec.agents.iter().find(|one| one.name == *name);
        let all = all.iter().enumerate();
        all.filter_map(move |(at, one)| {
            let role = role?;
            let label = if role.multiple {
                format!("{name}[{at}]")
            } else {
                name.clone()
            };
            Some((label, role, one))
        })
    })
}

/// What of a role's reflective tools a harness cannot take, said after the role's name.
fn unserved(role: &AgentRole, harness: &Harness) -> Option<String> {
    let takes = |mode: &str| harness.reflective.contains(mode);
    let has = |mode: Mode| role.tools.iter().any(|one| one.mode == mode);
    let id = &harness.id;
    if has(Mode::Mcp) && !takes("mcp") {
        let instead = if takes("cli") {
            "; declare them mode='cli'"
        } else {
            ""
        };
        return Some(format!(
            "declares mcp-mode tools, which {id} cannot be handed{instead}"
        ));
    }
    (has(Mode::Cli) && !takes("cli"))
        .then(|| format!("declares cli-mode tools, and {id} has no shell to run them"))
}

impl Binding<'_> {
    /// The environment the flow itself is to run in, where one is given.
    pub fn flow_env(&self, given: Option<&Value>) -> Result<Option<EnvSpec>, Failure> {
        let said = match given {
            None | Some(Value::Null) => return Ok(None),
            Some(Value::String(said)) if said.is_empty() => return Ok(None),
            Some(Value::String(said)) => said,
            Some(_) => return Err(refused("flow_env must be a string.")),
        };
        let spec = self.env("flow_env", said)?;
        let driver = self
            .spec
            .flow_env
            .as_ref()
            .and_then(|one| one.driver.as_ref());
        if let Some(driver) = driver.filter(|one| **one != spec.driver) {
            return Err(refused(format!(
                "{}: flow_env is typed as {driver}'s own, and cannot be given a {} environment",
                self.named, spec.driver
            )));
        }
        Ok(Some(spec))
    }

    fn env(&self, name: &str, said: &str) -> Result<EnvSpec, Failure> {
        let given = [format!("{name}={said}")];
        let read = parse_envs(&given, self.drivers, self.machines).map_err(refused)?;
        let first = read.into_iter().next();
        first.ok_or_else(|| refused(format!("-e {name}=: names no environment")))
    }

    pub fn agents(&self, given: &Map<String, Value>) -> Result<Agents, Failure> {
        let named = self.named;
        let mut held = Agents::new();
        for (name, said) in given {
            let quoted = quoted(name);
            let Some(role) = self.spec.agents.iter().find(|one| one.name == *name) else {
                let open = self.spec.agents.iter().filter(|one| !one.outworlder);
                let open = roles(open.map(|one| one.name.as_str()));
                return Err(refused(format!(
                    "{named} has no agent role {quoted}; available roles are {open}"
                )));
            };
            if role.outworlder {
                return Err(refused(format!(
                    "{named}: {quoted} is assigned automatically by the runtime and cannot be \
                     set with -a"
                )));
            }
            let said: Vec<&Value> = match said {
                Value::Array(all) if role.multiple => all.iter().collect(),
                Value::Array(all) if all.len() > 1 => {
                    return Err(refused(format!("{named}: duplicate agent role {quoted}")));
                }
                Value::Array(_) => {
                    return Err(refused(format!(
                        "{named}: {quoted} expects a single agent, not a list"
                    )));
                }
                one => vec![one],
            };
            if said.is_empty() && role.required {
                continue;
            }
            let read = said.into_iter().map(|one| self.agent(role, one));
            held.push((name.clone(), read.collect::<Result<_, _>>()?));
        }
        let missing: Vec<&str> = self
            .spec
            .agents
            .iter()
            .filter(|one| one.required && !one.outworlder)
            .filter(|one| !held.iter().any(|(name, _)| *name == one.name))
            .map(|one| one.name.as_str())
            .collect();
        if !missing.is_empty() {
            return Err(refused(format!(
                "{named} needs an agent for {}; specify each with -a ROLE=CLI/MODEL:EFFORT",
                roles(missing)
            )));
        }
        Ok(held)
    }

    fn agent(&self, role: &AgentRole, said: &Value) -> Result<AgentSpec, Failure> {
        let (named, own) = (self.named, quoted(&role.name));
        let Some(said) = said.as_str() else {
            return Err(refused("agents is each role's spec, as text."));
        };
        let given = [format!("{}={said}", role.name)];
        let read = parse_agents(&given, self.drivers, self.book).map_err(refused)?;
        let read = read.into_iter().next();
        let read = read.ok_or_else(|| refused(format!("-a {}=: names no agent", role.name)))?;
        let harness = &read.harness;
        if let Some(bound) = role.harness.as_ref().filter(|one| **one != harness.id) {
            return Err(refused(format!(
                "{named}: {own} requires {bound}, but got {}",
                harness.id
            )));
        }
        let asked: BTreeSet<&String> = role.capabilities.iter().collect();
        let serves = |one: &&&String| !harness.capabilities.contains(**one);
        let lacking: Vec<&str> = asked
            .iter()
            .filter(serves)
            .map(|one| one.as_str())
            .collect();
        if !lacking.is_empty() {
            return Err(refused(format!(
                "{named}: {own} needs {}, which {} does not support",
                lacking.join(", "),
                harness.id
            )));
        }
        if let Some(why) = unserved(role, harness) {
            return Err(refused(format!("{named}: {own} {why}")));
        }
        let account = &read.provider;
        if !account.is_empty() && self.accounts.find(&harness.id, account)?.is_none() {
            return Err(refused(format!(
                "{named}: {own} names no {} account called {}; make it on the accounts page of \
                 /settings",
                harness.id,
                quoted(account)
            )));
        }
        Ok(read)
    }

    /// The environment of each role and pool, in the order they were given.
    pub fn envs(&self, given: &Map<String, Value>) -> Result<Vec<EnvSpec>, Failure> {
        let (named, spec) = (self.named, self.spec);
        let mut held = Vec::new();
        for (name, said) in given {
            let quoted = quoted(name);
            let Some(role) = declared(spec, name) else {
                let open = spec
                    .envs
                    .iter()
                    .filter(|one| !one.local)
                    .map(|one| &one.name);
                let open = open.chain(spec.pools.iter().map(|one| &one.name));
                return Err(refused(format!(
                    "{named} has no environment role {quoted}; available roles are {}",
                    roles(open.map(String::as_str))
                )));
            };
            if role.local {
                return Err(refused(format!(
                    "{named}: {quoted} is the workspace the run started in and cannot be set \
                     with -e"
                )));
            }
            let Some(said) = said.as_str() else {
                return Err(refused("envs is each role's spec, as text."));
            };
            let read = self.env(name, said)?;
            if let Some(driver) = role.driver.as_ref().filter(|one| **one != read.driver) {
                return Err(refused(format!(
                    "{named}: {quoted} is typed as {driver}'s own, and cannot be given a {} \
                     environment",
                    read.driver
                )));
            }
            held.push(read);
        }
        let asked = spec.envs.iter().filter(|one| one.required && !one.local);
        let pools = spec.pools.iter().filter(|one| one.required);
        let asked = asked.map(|one| &one.name).chain(pools.map(|one| &one.name));
        let missing = asked.filter(|name| !held.iter().any(|one| one.role == **name));
        let missing: Vec<&str> = missing.map(String::as_str).collect();
        if !missing.is_empty() {
            return Err(refused(format!(
                "{named} needs an environment for {}; specify each with \
                 -e ROLE=DRIVER[@PROVIDER]/WORKDIR",
                roles(missing)
            )));
        }
        Ok(held)
    }
}

/// The environment role of a name, or that a pool of it opens environments of.
pub fn declared<'a>(spec: &'a FlowSpec, name: &str) -> Option<&'a EnvRole> {
    let env = spec.envs.iter().find(|one| one.name == name);
    env.or_else(|| {
        let pool = spec.pools.iter().find(|one| one.name == name);
        pool.map(|one| &one.env)
    })
}

/// Refuses what is known, before anything is opened, not to be opened: a directory of this machine
/// that is not there, and a machine whose settings cannot be read. One that falls back to another
/// is found out as it is opened.
pub fn openable(
    envs: &[EnvSpec],
    there: &BTreeMap<String, EnvKind>,
    machines: &Machines,
    settings: &str,
) -> Result<(), Failure> {
    for spec in envs {
        let falls = !machines.fallbacks(&spec.driver, &spec.provider).is_empty();
        let own = there.get(&spec.driver).is_some_and(|one| one.builtin);
        if own && spec.driver == "local" {
            let at = super::holding::expanded(&spec.workdir);
            if !at.is_dir() && !falls {
                let at = at.display();
                return Err(refused(format!(
                    "there is no directory {at} on this machine"
                )));
            }
            continue;
        }
        let (id, name) = (&spec.driver, &spec.provider);
        let saved = !name.is_empty() && !name.starts_with('[');
        if saved && !falls && machines.config(id, name).is_none() {
            return Err(refused(format!(
                "the {id} runtime {} cannot be read; fix or remove it: runtimes.{id}.{name} in \
                 {settings}",
                quoted(name)
            )));
        }
    }
    Ok(())
}

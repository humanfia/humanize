//! What each role of a flow is given, held to what the flow declares of it.

use std::collections::{BTreeMap, BTreeSet};
use std::path::Path;

use crate::wire::flow::{AgentRole, EnvRole, FlowSpec, Mode};
use crate::wire::pyjson::quoted;
use serde_json::{Map, Value};

use super::drivers::{Drivers, EnvKind, Harness, Machines, roles, shell_quoted};
use super::specs::{AgentSpec, EnvSpec, parse_agents, parse_env};
use crate::catalog::names::plain;
use crate::flow_names::known::HERE;
use crate::placement::place_env;
use crate::plugins::{is_of_a_machine, left_to_the_flow};
use crate::seam::Failure;
use crate::seam::reach::{Accounts, Nous};

/// Whether a run is held to what it is given: 409, as a start is refused.
pub fn refused(why: impl Into<String>) -> Failure {
    Failure::refused(409, why)
}

/// What a flow declares, and what reads what its roles are given.
#[derive(Clone, Copy)]
pub struct Binding<'a> {
    pub workspace: &'a Path,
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

/// The `-a` that takes the agent the author of a flow meant for a role, as a shell reads it: who
/// pays names it, and nothing fills it by itself. None where the author named none, or what would
/// not show as it is.
fn meant(role: &AgentRole) -> Option<String> {
    let agent = role.default_agent.as_deref()?.trim();
    let shows = !agent.is_empty() && !agent.chars().any(char::is_control);
    shows.then(|| format!("-a {}", shell_quoted(&format!("{}={agent}", role.name))))
}

impl Binding<'_> {
    /// Every machine opted in that a role may go to, the one the flow prefers first. What only
    /// reaching a machine tells of it, and so how much of anything it has, is held to as it is
    /// opened: nothing is reached here.
    fn falls_to(&self, name: &str, role: &EnvRole) -> Result<Vec<EnvSpec>, Failure> {
        let told = |one: &&String| is_of_a_machine(one);
        let asked = EnvRole {
            name: name.to_owned(),
            capabilities: role.capabilities.iter().filter(told).cloned().collect(),
            amounts: None,
            // One a flow runs in is wherever it runs, which this is to say.
            local: false,
            ..role.clone()
        };
        let mut left = self.machines.opted_in(&self.drivers.envs());
        let mut all = Vec::new();
        loop {
            let (at, spec) = match place_env(&asked, &left, None, None) {
                Ok(one) => (one.selected.clone(), one.spec),
                Err(_) if !all.is_empty() => return Ok(all),
                Err(why) => return Err(self.unplaced(&why.kind, &why.message)),
            };
            left.retain(|one| *one != at);
            all.push(self.env(name, &spec)?);
        }
    }

    /// The flow as a refusal names it: without what signs in to where it is.
    fn shown(&self) -> String {
        plain(self.named)
    }

    /// What nothing could be found for, as a start is refused.
    fn unplaced(&self, kind: &str, why: &str) -> Failure {
        Failure {
            code: Some(409),
            ..Failure::new(kind, format!("{}: {why}", self.shown()))
        }
    }

    /// The environment the flow itself is to run in, None for this machine, and any it may be in
    /// instead: one given, or where nobody gave one, one opted in that will do for a flow that
    /// says what it runs in. Every `LocalEnv` role that `envs` gives none is there too.
    pub fn flow_env(
        &self,
        given: Option<&Value>,
        envs: &Map<String, Value>,
    ) -> Result<(Option<EnvSpec>, Vec<EnvSpec>), Failure> {
        let said = match given {
            None | Some(Value::Null) => "",
            Some(Value::String(said)) => said,
            Some(_) => return Err(refused("flow_env must be a string.")),
        };
        if said.is_empty() {
            let all = self.spec.flow_env.as_ref().map(|role| {
                let mut role = role.clone();
                let left = left_to_the_flow(self.spec, |name| envs.contains_key(name));
                role.capabilities.extend(left);
                self.falls_to("flow_env", &role)
            });
            let mut all = all.and_then(Result::ok).unwrap_or_default().into_iter();
            let Some(first) = all.next() else {
                return Ok((None, Vec::new()));
            };
            // This machine may do where none opted in does.
            let here = EnvSpec {
                role: "flow_env".to_owned(),
                driver: HERE.to_owned(),
                provider: String::new(),
                workdir: self.workspace.to_string_lossy().into_owned(),
            };
            return Ok((Some(first), all.chain([here]).collect()));
        }
        let spec = self.env("flow_env", said)?;
        let driver = self
            .spec
            .flow_env
            .as_ref()
            .and_then(|one| one.driver.as_ref());
        if let Some(driver) = driver.filter(|one| **one != spec.driver) {
            return Err(refused(format!(
                "{}: flow_env is typed as {driver}'s own, and cannot be given a {} environment",
                self.shown(),
                spec.driver
            )));
        }
        if let Some(role) = &self.spec.flow_env {
            self.serves("flow_env", role, &spec)?;
        }
        for role in self.spec.envs.iter().filter(|one| one.local) {
            if !envs.contains_key(&role.name) {
                self.serves(&quoted(&role.name), role, &spec)?;
            }
        }
        Ok((Some(spec), Vec::new()))
    }

    /// Refuses an environment given for a role whose driver does not serve a machine mixin that
    /// the role declares: its package says so, and nothing has to be brought up to tell.
    fn serves(&self, who: &str, role: &EnvRole, given: &EnvSpec) -> Result<(), Failure> {
        if !role.capabilities.iter().any(|one| is_of_a_machine(one)) {
            return Ok(());
        }
        let there = self.drivers.envs();
        let lacking = there
            .get(&given.driver)
            .and_then(|one| one.serves.lacks(&role.capabilities));
        lacking.map_or(Ok(()), |names| {
            let driver = &given.driver;
            Err(refused(format!(
                "{}: {who} needs {names}, which a {driver} environment does not support",
                self.shown()
            )))
        })
    }

    fn env(&self, name: &str, said: &str) -> Result<EnvSpec, Failure> {
        parse_env(name, said, self.drivers, self.machines).map_err(refused)
    }

    pub async fn agents(&self, given: &Map<String, Value>) -> Result<Agents, Failure> {
        let named = self.shown();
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
            let mut read = Vec::new();
            for one in said {
                read.push(self.agent(role, one).await?);
            }
            held.push((name.clone(), read));
        }
        let missing: Vec<&AgentRole> = self
            .spec
            .agents
            .iter()
            .filter(|one| one.required && !one.outworlder)
            .filter(|one| !held.iter().any(|(name, _)| *name == one.name))
            .collect();
        if !missing.is_empty() {
            let names = roles(missing.iter().map(|one| one.name.as_str()));
            let meant: Vec<String> = missing.into_iter().filter_map(meant).collect();
            let meant = if meant.is_empty() {
                String::new()
            } else {
                format!("; its author suggests {}", meant.join(" "))
            };
            return Err(refused(format!(
                "{named} needs an agent for {names}; specify each with \
                 -a ROLE=CLI/MODEL:EFFORT{meant}"
            )));
        }
        Ok(held)
    }

    async fn agent(&self, role: &AgentRole, said: &Value) -> Result<AgentSpec, Failure> {
        let (named, own) = (self.shown(), quoted(&role.name));
        let Some(said) = said.as_str() else {
            return Err(refused("agents is each role's spec, as text."));
        };
        let given = [format!("{}={said}", role.name)];
        let read = parse_agents(&given, self.drivers, self.book).map_err(refused)?;
        let read = read.into_iter().next();
        let mut read = read.ok_or_else(|| refused(format!("-a {}=: names no agent", role.name)))?;
        read.harness = self.drivers.driven(read.harness).await;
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
        if !account.is_empty() && self.accounts.find(&harness.cli, account)?.is_none() {
            return Err(refused(format!(
                "{named}: {own} names no {} account called {}; make it on the accounts page of \
                 /settings",
                harness.cli,
                quoted(account)
            )));
        }
        Ok(read)
    }

    /// The environment of each role and pool, in the order they were given and then those nobody
    /// gave one, and any that one of these may have instead.
    pub fn envs(
        &self,
        given: &Map<String, Value>,
    ) -> Result<(Vec<EnvSpec>, Vec<EnvSpec>), Failure> {
        let (named, spec) = (self.shown(), self.spec);
        let mut held = Vec::new();
        for (name, said) in given {
            let quoted = quoted(name);
            let Some(role) = declared(spec, name) else {
                let open = spec.envs.iter().map(|one| &one.name);
                let open = open.chain(spec.pools.iter().map(|one| &one.name));
                return Err(refused(format!(
                    "{named} has no environment role {quoted}; available roles are {}",
                    roles(open.map(String::as_str))
                )));
            };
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
            self.serves(&quoted, role, &read)?;
            held.push(read);
        }
        // One of the flow's own environment is that where nobody gives it another.
        let asked = spec.envs.iter().filter(|one| one.required && !one.local);
        let pools = spec.pools.iter().filter(|one| one.required);
        let asked = asked.map(|one| (&one.name, one));
        let asked = asked.chain(pools.map(|one| (&one.name, &one.env)));
        let missing = asked.filter(|(name, _)| !held.iter().any(|one| one.role == **name));
        let missing: Vec<(&String, &EnvRole)> = missing.collect();
        if !missing.is_empty() && self.machines.opted_in(&self.drivers.envs()).is_empty() {
            let why = format!(
                "{named} needs an environment for {}; specify each with \
                 -e ROLE=DRIVER[@PROVIDER]/WORKDIR",
                roles(missing.iter().map(|one| one.0.as_str()))
            );
            return Err(Failure {
                kind: "ResourceUnmet".to_owned(),
                ..refused(why)
            });
        }
        let mut others = Vec::new();
        for (name, role) in missing {
            let mut all = self.falls_to(name, role)?.into_iter();
            held.extend(all.next());
            others.extend(all);
        }
        Ok((held, others))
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

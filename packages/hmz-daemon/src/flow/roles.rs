//! What a flow declares its roles to be, held against what is given for them.

use crate::wire::flow::{
    AgentRole, Amounts, EnvRole, ErrorKind, FlowSpec, Mode, Permission, PoolRole, Tool,
};
use crate::wire::pyjson::quoted;

use super::failing::failure;
use super::mixins::{self, Granted, lacking};
use super::permission;
use crate::plugins::Serves;
use crate::seam::Failure;
use crate::seam::agent::AgentDriver;
use crate::seam::env::EnvDriver;

/// What a flow may do with an agent.
#[derive(Debug, Clone, PartialEq)]
pub struct Grant {
    pub granted: Granted,
    pub permission: Permission,
    pub skills: Vec<String>,
    pub tools: Vec<Tool>,
}

impl Grant {
    pub fn of(role: &AgentRole) -> Self {
        Self {
            granted: mixins::declared(&role.capabilities),
            permission: permission::read(role.permission.clone())
                .unwrap_or_else(|_| role.permission.clone()),
            skills: role.skills.clone(),
            tools: role.tools.clone(),
        }
    }
}

/// An agent as a flow is told of one.
pub fn shown(role: &str, driver: &dyn AgentDriver) -> String {
    let effort = driver.effort();
    let effort = if effort.is_empty() {
        String::new()
    } else {
        format!(":{effort}")
    };
    format!(
        "<agent {role}: {}/{}{effort}>",
        driver.harness(),
        driver.model()
    )
}

/// Whether an agent held under one grant may fill a role: it is handed on narrowed to that.
pub fn agent_fills(
    canonical: &str,
    role: &AgentRole,
    (shown, driver, held): (&str, &dyn AgentDriver, &Grant),
) -> Result<Grant, Failure> {
    let name = quoted(&role.name);
    if role.outworlder {
        let why = format!("{canonical}: {name} is an Outworlder, and {shown} is an agent");
        return Err(failure(ErrorKind::CapabilityMissing, why));
    }
    if let Some(harness) = role.harness.as_deref()
        && driver.harness() != harness
    {
        let given = driver.harness();
        let why = format!("{canonical}: {name} is {harness}, and the agent given is {given}");
        return Err(failure(ErrorKind::HarnessMismatch, why));
    }
    let grant = Grant::of(role);
    if let Some(names) = lacking(&grant.granted, &held.granted) {
        let why =
            format!("{canonical}: {name} needs {names}, which the agent given was not granted");
        return Err(failure(ErrorKind::CapabilityMissing, why));
    }
    if !permission::covers(&held.permission, &grant.permission) {
        let why = format!(
            "{canonical}: {name} needs {}, and the agent given holds {}",
            permission::said(&grant.permission),
            permission::said(&held.permission)
        );
        return Err(failure(ErrorKind::PermissionTooNarrow, why));
    }
    Ok(grant)
}

/// Whether an outworlder may fill a role that is declared as an agent's.
pub fn outworlder_fills(canonical: &str, role: &AgentRole) -> Result<(), Failure> {
    if role.outworlder || (role.capabilities.is_empty() && role.harness.is_none()) {
        return Ok(());
    }
    let name = quoted(&role.name);
    let why = format!("{canonical}: {name} asks for what no outworlder can do");
    Err(failure(ErrorKind::CapabilityMissing, why))
}

/// Refuses an environment on another driver than its role is typed as.
fn on_driver(canonical: &str, role: &EnvRole, driver: &dyn EnvDriver) -> Result<(), Failure> {
    let typed = role.driver.as_deref();
    let Some(typed) = typed.filter(|one| driver.driver() != *one) else {
        return Ok(());
    };
    let (name, given) = (quoted(&role.name), driver.spelled());
    let why = format!(
        "{canonical}: {name} is typed as {typed}'s own, and the environment given is {given}"
    );
    Err(failure(ErrorKind::CapabilityMissing, why))
}

/// Refuses an environment whose driver cannot do what a role declares.
pub fn serves(canonical: &str, role: &EnvRole, driver: &dyn EnvDriver) -> Result<(), Failure> {
    on_driver(canonical, role, driver)?;
    let (asked, has) = (
        mixins::declared(&role.capabilities),
        mixins::declared(&driver.capabilities().into_iter().collect::<Vec<_>>()),
    );
    let Some(names) = lacking(&asked, &has) else {
        return Ok(());
    };
    // One served with a program of the machine's says which: installing it is the whole fix.
    let mut unserved: Vec<(&str, Vec<&str>)> = Vec::new();
    for one in asked.difference(&has) {
        let Some(tool) = mixins::tool(one) else {
            continue;
        };
        match unserved.iter_mut().find(|held| held.0 == tool) {
            Some(held) => held.1.push(one),
            None => unserved.push((tool, vec![one])),
        }
    }
    let why: Vec<String> = unserved
        .iter()
        .map(|(tool, names)| {
            let needs = if names.len() == 1 { "needs" } else { "need" };
            let names = names.join(" and ");
            format!("{names} {needs} {tool} on the machine's PATH, and it has none")
        })
        .collect();
    let why = if why.is_empty() {
        String::new()
    } else {
        format!(": {}", why.join("; "))
    };
    let (name, given) = (quoted(&role.name), driver.spelled());
    let why = format!("{canonical}: {name} needs {names}, which {given} does not support{why}");
    Err(failure(ErrorKind::CapabilityMissing, why))
}

/// Refuses a driver whose package says it does not serve a machine mixin a role declares.
pub fn serves_of_a_machine(
    canonical: &str,
    role: &EnvRole,
    driver: &dyn EnvDriver,
    package: &Serves,
) -> Result<(), Failure> {
    let Some(names) = package.lacks(&role.capabilities) else {
        return Ok(());
    };
    let (name, given) = (quoted(&role.name), driver.spelled());
    let why = format!("{canonical}: {name} needs {names}, which {given} does not support");
    Err(failure(ErrorKind::CapabilityMissing, why))
}

/// Refuses a machine smaller than a role asks for.
pub fn meets(canonical: &str, role: &EnvRole, driver: &dyn EnvDriver) -> Result<(), Failure> {
    let Some(asked) = role.amounts.as_ref().filter(|one| !is_nothing(one)) else {
        return Ok(());
    };
    let has = driver.hardware();
    for (asked, has, what) in [
        (asked.cpu_count, u64::from(has.cpus), "CPUs"),
        (asked.memory, has.memory, "bytes of memory"),
        (asked.gpu_count, u64::from(has.gpus), "GPUs"),
        (asked.gpu_memory, has.gpu_memory, "bytes of memory per GPU"),
    ] {
        let Some(asked) = asked.filter(|one| *one > has) else {
            continue;
        };
        let name = quoted(&role.name);
        let why = format!(
            "{canonical}: {name} needs {asked} {what}, and the environment given has {has}"
        );
        return Err(failure(ErrorKind::ResourceUnmet, why));
    }
    Ok(())
}

fn is_nothing(asked: &Amounts) -> bool {
    [
        asked.cpu_count,
        asked.memory,
        asked.gpu_count,
        asked.gpu_memory,
    ]
    .iter()
    .all(|one| one.unwrap_or(0) == 0)
}

/// Whether an environment held under one grant may fill a role.
pub fn env_fills(
    canonical: &str,
    role: &EnvRole,
    driver: &dyn EnvDriver,
    held: &Granted,
) -> Result<Granted, Failure> {
    on_driver(canonical, role, driver)?;
    let asked = mixins::declared(&role.capabilities);
    if let Some(names) = lacking(&asked, held) {
        let name = quoted(&role.name);
        let why = format!(
            "{canonical}: {name} needs {names}, which the environment given was not granted"
        );
        return Err(failure(ErrorKind::CapabilityMissing, why));
    }
    meets(canonical, role, driver)?;
    Ok(asked)
}

pub fn missing(canonical: &str, what: &str, role: &str) -> Failure {
    let why = format!("{canonical}: no {what} was given for {}", quoted(role));
    failure(ErrorKind::MissingRole, why)
}

/// A role as whoever starts a run fills it.
struct Asked<'a> {
    name: &'a str,
    required: bool,
    /// Whether the runtime fills it where nobody does.
    filled: bool,
}

fn given_for(
    canonical: &str,
    what: &str,
    roles: &[Asked<'_>],
    given: &[&str],
) -> Result<(), Failure> {
    let refused = |why| Err(failure(ErrorKind::RequirementError, why));
    for name in given {
        match roles.iter().find(|one| one.name == *name) {
            None => {
                let name = quoted(name);
                return refused(format!("{canonical} declares no {what} role {name}"));
            }
            Some(role) if role.filled && what == "agent" => {
                let name = quoted(name);
                return refused(format!(
                    "{canonical}: the {what} role {name} is filled by the runtime, and cannot \
                     be given"
                ));
            }
            Some(_) => {}
        }
    }
    let unfilled = roles
        .iter()
        .find(|one| one.required && !one.filled && !given.contains(&one.name));
    unfilled.map_or(Ok(()), |one| Err(missing(canonical, what, one.name)))
}

/// Refuses a run given something for a role its flow does not declare, or nothing for one it
/// requires.
pub fn are_given(
    spec: &FlowSpec,
    agents: &[&str],
    envs: &[&str],
    pools: &[&str],
) -> Result<(), Failure> {
    let canonical = &spec.r#ref;
    let roles: Vec<Asked<'_>> = spec
        .agents
        .iter()
        .map(|one| Asked {
            name: &one.name,
            required: one.required,
            filled: one.outworlder,
        })
        .collect();
    given_for(canonical, "agent", &roles, agents)?;
    let roles: Vec<Asked<'_>> = spec
        .envs
        .iter()
        .map(|one| Asked {
            name: &one.name,
            required: one.required,
            filled: one.local,
        })
        .collect();
    given_for(canonical, "environment", &roles, envs)?;
    let roles: Vec<Asked<'_>> = spec
        .pools
        .iter()
        .map(|one: &PoolRole| Asked {
            name: &one.name,
            required: one.required,
            filled: false,
        })
        .collect();
    given_for(canonical, "pool", &roles, pools)
}

/// Refuses drivers that cannot fill a role of the flow a run is started with.
pub fn agents_serve(
    canonical: &str,
    role: &AgentRole,
    drivers: &[std::sync::Arc<dyn AgentDriver>],
) -> Result<(), Failure> {
    let name = quoted(&role.name);
    if !role.multiple && drivers.len() != 1 {
        let why = format!("{canonical}: {name} expects a single agent, not a sequence");
        return Err(failure(ErrorKind::RequirementError, why));
    }
    if drivers.is_empty() && role.required {
        return Err(missing(canonical, "agent", &role.name));
    }
    for driver in drivers {
        let harness = driver.harness();
        if let Some(asked) = role.harness.as_deref().filter(|one| *one != harness) {
            let why = format!("{canonical}: {name} requires {asked}, but got {harness}");
            return Err(failure(ErrorKind::HarnessMismatch, why));
        }
        let asked = mixins::declared(&role.capabilities);
        if let Some(names) = lacking(&asked, &mixins::served(&driver.capabilities())) {
            let why =
                format!("{canonical}: {name} needs {names}, which {harness} does not support");
            return Err(failure(ErrorKind::CapabilityMissing, why));
        }
        if let Some(unserved) = unserved(role, &**driver) {
            let why = format!("{canonical}: {name} {unserved}");
            return Err(failure(ErrorKind::CapabilityMissing, why));
        }
    }
    Ok(())
}

/// Why a harness cannot be given the tools a role declares.
fn unserved(role: &AgentRole, driver: &dyn AgentDriver) -> Option<String> {
    let (takes, harness) = (driver.reflective(), driver.harness());
    let has = |mode| role.tools.iter().any(|one| one.mode == mode);
    if has(Mode::Mcp) && !takes.contains("mcp") {
        let instead = if takes.contains("cli") {
            "; declare them mode='cli'"
        } else {
            ""
        };
        return Some(format!(
            "declares mcp-mode tools, which {harness} cannot be handed{instead}"
        ));
    }
    (has(Mode::Cli) && !takes.contains("cli"))
        .then(|| format!("declares cli-mode tools, and {harness} has no shell to run them"))
}

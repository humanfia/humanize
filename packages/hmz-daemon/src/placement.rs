//! Where a flow and its roles go: what a role must have, what it falls to, and what it is given.
//!
//! What a role declares is held to whatever fills it. One given a machine or an agent takes that
//! or nothing; one given none falls to what was opted in alone, the flow's own default first.

use hmz_wire::flow::{AgentRole, Amounts, EnvRole, Mode};
use hmz_wire::pyjson::quoted;
use serde_json::Value;

use crate::flow_names::given::{EnvSpec, parse_envs, place};
use crate::flow_names::known::Known;
use crate::seam::Failure;

/// A machine a role may be placed on.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Machine {
    /// As `-e` spells it after the role.
    pub spec: String,
    pub driver: String,
    /// What it is saved as, or "" for none saved.
    pub name: String,
    /// Whether a role given none may fall to it.
    pub auto: bool,
    /// What it was found to have once reached. What was not measured is None, and no role that
    /// asks for it is placed there: its settings do not say, nor may it be taken for none.
    pub has: Amounts,
    /// The env mixins its driver grants, by their class names.
    pub capabilities: Vec<String>,
}

impl Machine {
    /// A machine as it is saved. Only an `auto` that is the boolean `true` opts it in.
    pub fn saved(driver: &str, name: &str, entry: &Value) -> Self {
        let said = |key: &str| entry.get(key).and_then(Value::as_str).unwrap_or("");
        let workdir = Some(said("workdir")).filter(|one| !one.is_empty());
        Self {
            spec: place(driver, name, workdir.unwrap_or("/")),
            driver: driver.to_owned(),
            name: name.to_owned(),
            auto: entry.get("auto") == Some(&Value::Bool(true)),
            ..Self::default()
        }
    }

    /// The spec a flow's own default comes to on it, or None where that names another: the
    /// default is a driver, a machine, or a machine on a driver with a directory of its own.
    fn named(&self, default: &str) -> Option<String> {
        let (driver, name) = (&self.driver, &self.name);
        let at = format!("{driver}@{name}");
        if !name.is_empty() && default.starts_with(&format!("{at}/")) {
            return Some(default.to_owned());
        }
        let is_machine = !name.is_empty()
            && [name, &at, &format!("{driver}:{name}")].contains(&&default.to_owned());
        (default == self.spec || default == driver || is_machine).then(|| self.spec.clone())
    }
}

/// An agent a role may be filled by.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Nous {
    /// As `-a` spells it after the role.
    pub spec: String,
    pub harness: String,
    pub auto: bool,
    pub is_default: bool,
    /// The agent mixins its harness serves, by their class names.
    pub capabilities: Vec<String>,
    /// The modes of a reflective tool its harness takes.
    pub reflective: Vec<Mode>,
}

/// What fills a role, and what it was chosen by.
#[derive(Debug, Clone, PartialEq)]
pub struct Decision<'a, T> {
    pub selected: &'a T,
    /// As it is spelled: a flow's default may name a directory of its own on a machine.
    pub spec: String,
    /// 2 for one fallen to, 3 for one given.
    pub layer: u8,
    pub reason: String,
}

/// Refuses a machine lacking anything a role declares, before anything runs on it.
pub fn holds_env(role: &EnvRole, machine: &Machine) -> Result<(), Failure> {
    let (who, spec) = (&role.name, quoted(&machine.spec));
    if let Some(driver) = role.driver.as_ref().filter(|one| **one != machine.driver) {
        let has = &machine.driver;
        let why = format!("{who}: requires driver {driver}, but {spec} uses {has}");
        return Err(Failure::new("CapabilityMissing", why));
    }
    if let Some(names) = lacking(&role.capabilities, &machine.capabilities) {
        let why = format!("{who}: requires {names}, which {spec} does not support");
        return Err(Failure::new("CapabilityMissing", why));
    }
    let asks = role.amounts.clone().unwrap_or_default();
    let has = &machine.has;
    for (asked, has, what) in [
        (asks.cpu_count, has.cpu_count, "CPUs"),
        (asks.memory, has.memory, "bytes of memory"),
        (asks.gpu_count, has.gpu_count, "GPUs"),
        (asks.gpu_memory, has.gpu_memory, "bytes of memory per GPU"),
    ] {
        let asked = asked.unwrap_or(0);
        let why = match has {
            _ if asked == 0 => continue,
            Some(has) if has >= asked => continue,
            Some(has) => format!("{who}: requires {asked} {what}, but {spec} has {has}"),
            None => format!("{who}: requires {asked} {what}, and {spec} was not measured for them"),
        };
        return Err(Failure::new("ResourceUnmet", why));
    }
    Ok(())
}

/// Refuses an agent whose harness lacks anything a role declares.
pub fn holds_agent(role: &AgentRole, nous: &Nous) -> Result<(), Failure> {
    let (who, spec, harness) = (&role.name, quoted(&nous.spec), &nous.harness);
    if let Some(bound) = role.harness.as_ref().filter(|one| *one != harness) {
        let why = format!("{who}: requires harness {bound}, but {spec} uses {harness}");
        return Err(Failure::new("CapabilityMissing", why));
    }
    if let Some(names) = lacking(&role.capabilities, &nous.capabilities) {
        let why = format!("{who}: requires {names}, which {harness} does not support");
        return Err(Failure::new("CapabilityMissing", why));
    }
    match unserved(role, harness, &nous.reflective) {
        Some(why) => Err(Failure::new("CapabilityMissing", format!("{who}: {why}"))),
        None => Ok(()),
    }
}

/// What of a role's reflective tools a harness cannot take, as what follows the role's name.
pub fn unserved(role: &AgentRole, harness: &str, takes: &[Mode]) -> Option<String> {
    let declares = |mode: Mode| role.tools.iter().any(|one| one.mode == mode);
    if declares(Mode::Mcp) && !takes.contains(&Mode::Mcp) {
        let instead = if takes.contains(&Mode::Cli) {
            "; declare them mode='cli'"
        } else {
            ""
        };
        return Some(format!(
            "declares mcp-mode tools, which {harness} cannot be handed{instead}"
        ));
    }
    (declares(Mode::Cli) && !takes.contains(&Mode::Cli))
        .then(|| format!("declares cli-mode tools, and {harness} has no shell to run them"))
}

fn lacking(declared: &[String], has: &[String]) -> Option<String> {
    let missing = declared.iter().filter(|one| !has.contains(one));
    let mut missing: Vec<&str> = missing.map(String::as_str).collect();
    missing.sort_unstable();
    missing.dedup();
    (!missing.is_empty()).then(|| missing.join(", "))
}

/// The machine of `flow_env`, an environment role or a pool.
///
/// `given` is held to what the role declares and never replaced by another. Without one, only
/// machines opted in are looked at, then `here`: where none will do, why one lacked resources is
/// said first.
///
/// `here` is this machine for a `flow_env`, which runs on it unless something else will do, and
/// None for a role somebody is to give a machine. For a `LocalEnv` role, which is where the flow
/// itself runs and nowhere else, it is what `flow_env` came to. No saved machine may be handed as
/// `here` but for that one.
pub fn place_env<'a>(
    role: &EnvRole,
    machines: &'a [Machine],
    given: Option<&'a Machine>,
    here: Option<&'a Machine>,
) -> Result<Decision<'a, Machine>, Failure> {
    if let Some(given) = given {
        return holds_env(role, given).map(|()| explicit(given, &given.spec));
    }
    if role.local
        && let Some(here) = here
    {
        return holds_env(role, here).map(|()| Decision {
            selected: here,
            spec: here.spec.clone(),
            layer: 2,
            reason: format!("where the flow runs {}", quoted(&here.spec)),
        });
    }
    let opted_in = machines.iter().filter(|one| one.auto && !role.local);
    // Only an opted in machine is ever fallen to out of those saved.
    let here = here.filter(|one| one.name.is_empty());
    falls_to(
        opted_in.chain(here),
        |one| holds_env(role, one),
        |one| one.named(role.default_env.as_deref()?),
        |one| {
            let what = if one.auto {
                "auto-selected opt-in machine"
            } else {
                "this machine"
            };
            (what, &one.spec)
        },
    )
    .unwrap_or_else(|| {
        let who = &role.name;
        let why = format!("{who}: no opt-in (auto=True) machine available for auto-selection");
        Err(Failure::new("ResourceUnmet", why))
    })
}

/// The agent of a role: `given` as [`place_env`] takes one, or the default nous or one opted in.
pub fn place_agent<'a>(
    role: &AgentRole,
    all: &'a [Nous],
    given: Option<&'a Nous>,
) -> Result<Decision<'a, Nous>, Failure> {
    if let Some(given) = given {
        return holds_agent(role, given).map(|()| explicit(given, &given.spec));
    }
    falls_to(
        all.iter().filter(|one| one.auto || one.is_default),
        |one| holds_agent(role, one),
        |one| role.default_agent.clone().filter(|said| *said == one.spec),
        |one| ("auto-selected opt-in nous", &one.spec),
    )
    .unwrap_or_else(|| {
        let who = &role.name;
        let why = format!("{who}: no default or opt-in nous available for auto-selection");
        Err(Failure::new("CapabilityMissing", why))
    })
}

fn explicit<'a, T>(selected: &'a T, spec: &str) -> Decision<'a, T> {
    Decision {
        selected,
        spec: spec.to_owned(),
        layer: 3,
        reason: format!("explicit override {}", quoted(spec)),
    }
}

/// The first that will do, one the flow's default names before any other; None out of none.
fn falls_to<'a, T>(
    all: impl Iterator<Item = &'a T>,
    holds: impl Fn(&T) -> Result<(), Failure>,
    by_default: impl Fn(&T) -> Option<String>,
    said: impl Fn(&'a T) -> (&'static str, &'a String),
) -> Option<Result<Decision<'a, T>, Failure>> {
    let mut will_do = None;
    let mut why: Option<Failure> = None;
    for one in all {
        match holds(one) {
            Ok(()) => {
                if let Some(spec) = by_default(one) {
                    return Some(Ok(Decision {
                        selected: one,
                        layer: 2,
                        reason: format!("flow default {}", quoted(&spec)),
                        spec,
                    }));
                }
                will_do = will_do.or(Some(one));
            }
            Err(error) => {
                let is_first_of_resources = error.kind == "ResourceUnmet"
                    && why.as_ref().is_some_and(|one| one.kind != "ResourceUnmet");
                if why.is_none() || is_first_of_resources {
                    why = Some(error);
                }
            }
        }
    }
    let Some(selected) = will_do else {
        return why.map(Err);
    };
    let (what, spec) = said(selected);
    Some(Ok(Decision {
        selected,
        spec: spec.clone(),
        layer: 2,
        reason: format!("{what} {}", quoted(spec)),
    }))
}

/// Reads a `flow_env`: what `-e` takes after its role. None for an empty one, which gives none.
pub fn read_flow_env(known: &dyn Known, given: &str) -> Result<Option<EnvSpec>, String> {
    if given.is_empty() {
        return Ok(None);
    }
    let mut read = parse_envs(known, &[format!("flow_env={given}")])?;
    if read.len() > 1 {
        let (given, n) = (quoted(given), read.len());
        return Err(format!("flow_env {given}: names {n} environments, not one"));
    }
    Ok(read.pop())
}

/// Refuses a `flow_env` on another driver than the one the flow is typed as.
pub fn holds_flow_env(named: &str, role: &EnvRole, given: &EnvSpec) -> Result<(), String> {
    match &role.driver {
        Some(driver) if *driver != given.driver => Err(format!(
            "{named}: flow_env is typed as {driver}'s own, and cannot be given a {} environment",
            given.driver
        )),
        _ => Ok(()),
    }
}

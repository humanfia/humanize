//! Agents and environments as `-a` and `-e` spell them.

use crate::wire::flow::EnvRole;
use std::collections::BTreeMap;
use std::fmt;
use std::sync::LazyLock;

use crate::wire::pyjson::quoted;
use regex::Regex;

use super::drivers::{Drivers, EnvKind, Harness, Machines};
use super::items::{is_identifier, role_items};
use crate::harness::spec::Spec;
use crate::nous::names::spec;
use crate::seam::reach::Nous;

/// One agent, as `-a` names it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct AgentSpec {
    pub role: String,
    pub harness: Harness,
    /// The account its turns run as, or "" for whoever the CLI is signed in as.
    pub provider: String,
    pub model: String,
    /// "" for the CLI's own default.
    pub effort: String,
    /// The virtual nous it was named by, or "". The rest is then where that one starts.
    pub nous: String,
}

impl AgentSpec {
    /// Where its turns start: `<cli>[@<account>]/<model>:<effort>`.
    pub fn concrete(&self) -> String {
        let read = Spec {
            harness: self.harness.cli.clone(),
            provider: self.provider.clone(),
            model: self.model.clone(),
            effort: self.effort.clone(),
        };
        read.recorded("", "").spec()
    }

    /// What its turns are walked from: the virtual nous, or its concrete one.
    pub fn root(&self) -> String {
        if self.nous.is_empty() {
            nous(&self.harness.cli, &self.provider, &self.model, &self.effort)
        } else {
            self.nous.clone()
        }
    }
}

/// One concrete nous as the nous book spells it: no effort is left off, but for a model whose own
/// name would be read as ending in one.
pub fn nous(harness: &str, provider: &str, model: &str, effort: &str) -> String {
    spec(harness, model, provider, effort)
}

/// Whether a text can name a virtual nous: a word that is no harness's name.
pub fn is_virtual(name: &str, drivers: &dyn Drivers) -> bool {
    static WORD: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"\A[A-Za-z][A-Za-z0-9_.-]*\z").expect("a pattern"));
    WORD.is_match(name) && matches!(drivers.harness(name), Ok(None))
}

/// Reads every `-a`, a role given more than once kept each time.
pub fn parse_agents(
    values: &[String],
    drivers: &dyn Drivers,
    book: &dyn Nous,
) -> Result<Vec<AgentSpec>, String> {
    let mut specs = Vec::new();
    for (role, item) in role_items(values, "-a", true)? {
        let said = item.trim();
        if role.is_empty() {
            return Err(format!(
                "-a {}: expected <role>=<harness>[@<provider>]/<model>[:<effort>] or <role>=<nous>",
                quoted(said)
            ));
        }
        let one = read_agent(&role, said, drivers, book);
        specs.push(one.map_err(|why| format!("-a {}: {why}", quoted(said)))?);
    }
    Ok(specs)
}

fn read_agent(
    role: &str,
    said: &str,
    drivers: &dyn Drivers,
    book: &dyn Nous,
) -> Result<AgentSpec, String> {
    let written = said.split_once('=').map_or("", |one| one.1);
    let named = written.trim();
    let virtually = !named.contains('/') && is_virtual(named, drivers);
    let starts = if virtually {
        let one = book.entry(named).map_err(|why| why.message)?;
        Some(nous(&one.harness, &one.provider, &one.model, &one.effort))
    } else {
        None
    };
    if !is_identifier(role) {
        return Err(format!(
            "{} is not a place a flow could declare: what is written before `=` is a field of the \
             tuple of agents the flow declares, so it is a Python identifier",
            quoted(role)
        ));
    }
    let known = |name: &str| Ok(drivers.harness(name)?.is_some());
    let read = Spec::read(starts.as_deref().unwrap_or(written), &known)?;
    let harness = drivers.harness(&read.harness)?;
    Ok(AgentSpec {
        role: role.to_owned(),
        harness: harness.unwrap_or_default(),
        provider: read.provider,
        model: read.model,
        effort: read.effort,
        nous: if virtually {
            named.to_owned()
        } else {
            String::new()
        },
    })
}

/// One environment, as `-e` names it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EnvSpec {
    pub role: String,
    pub driver: String,
    /// The machine saved under this name, an address in brackets, or "" for this machine.
    pub provider: String,
    /// The directory there: absolute, or `~/...`.
    pub workdir: String,
}

impl EnvSpec {
    /// What follows `<role>=`.
    pub fn place(&self) -> String {
        place(&self.driver, &self.provider, &self.workdir)
    }
}

impl fmt::Display for EnvSpec {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}={}", self.role, self.place())
    }
}

/// Where an environment is, as `-e` spells it after `<role>=`; its directory left off for "".
pub fn place(driver: &str, provider: &str, workdir: &str) -> String {
    let named = if provider.is_empty() {
        String::new()
    } else {
        format!("@{provider}")
    };
    if workdir.is_empty() {
        format!("{driver}{named}")
    } else {
        format!("{driver}{named}/{}", workdir.trim_start_matches('/'))
    }
}

const SPELLING: &str = "<role>=<driver>[@<provider>][/<workdir>]";

/// Reads every `-e`.
pub fn parse_envs(
    values: &[String],
    drivers: &dyn Drivers,
    machines: &Machines,
) -> Result<Vec<EnvSpec>, String> {
    static ENV: LazyLock<Regex> = LazyLock::new(|| {
        let provider = r"@(?P<provider>\[[^\]/]*\]|[^/]*)";
        Regex::new(&format!(
            r"\A(?P<role>[^=]*)=(?P<driver>[^@/\[\]]*)(?:{provider})?(?P<at>/.*)?\z"
        ))
        .expect("a pattern")
    });
    let mut specs = Vec::new();
    let there = drivers.envs();
    for (_, item) in role_items(values, "-e", false)? {
        let said = item.trim();
        let bad = |why: String| format!("-e {}: {why}", quoted(said));
        let read = ENV
            .captures(said)
            .ok_or_else(|| bad(format!("expected {SPELLING}")))?;
        let part = |name: &str| read.name(name).map(|one| one.as_str());
        let role = part("role").unwrap_or("").trim();
        if !is_identifier(role) {
            return Err(bad(format!(
                "the role {} is not an identifier",
                quoted(role)
            )));
        }
        let named = part("driver").unwrap_or("");
        let Some(kind) = there.get(named.trim()) else {
            return Err(bad(drivers.uninstalled(named.trim()).unwrap_or_else(
                || {
                    let all: Vec<&str> = there.keys().map(String::as_str).collect();
                    format!(
                        "{} is not a driver; one of {}",
                        quoted(named),
                        all.join(", ")
                    )
                },
            )));
        };
        let writing = Writing {
            role,
            kind,
            at: part("at"),
        };
        let provider = writing.provider(part("provider"), machines).map_err(bad)?;
        let kept = || {
            let kept = machines.workdir(&kind.id, &provider);
            let rooted = !kept.is_empty() && !kept.starts_with('/');
            (!kept.is_empty()).then(|| format!("{}{kept}", if rooted { "/" } else { "" }))
        };
        let Some(at) = part("at").map(str::to_owned).or_else(kept) else {
            return Err(bad(format!(
                "expected {SPELLING}; /<workdir> may be left off only for a runtime saved with one"
            )));
        };
        let at = if at[1..].starts_with('~') {
            &at[1..]
        } else {
            &at
        };
        specs.push(EnvSpec {
            role: role.to_owned(),
            driver: kind.id.clone(),
            provider,
            workdir: posix(at),
        });
    }
    Ok(specs)
}

/// Reads what one role is given, or `flow_env`, which is one environment.
pub fn parse_env(
    role: &str,
    said: &str,
    drivers: &dyn Drivers,
    machines: &Machines,
) -> Result<EnvSpec, String> {
    let item = format!("{role}={said}");
    let read = parse_envs(std::slice::from_ref(&item), drivers, machines)?;
    let [spec] = <[EnvSpec; 1]>::try_from(read).map_err(|read| {
        let what = if role == "flow_env" {
            format!("flow_env {}", quoted(said))
        } else {
            format!("-e {}", quoted(&item))
        };
        format!("{what}: names {} environments, not one", read.len())
    })?;
    Ok(spec)
}

/// A path without what says nothing: empty parts, `.`, and a slash after it.
pub fn posix(said: &str) -> String {
    let root = match said.bytes().take_while(|one| *one == b'/').count() {
        0 => "",
        // Two slashes alone are a root of their own.
        2 => "//",
        _ => "/",
    };
    let parts = said.split('/').filter(|one| !one.is_empty() && *one != ".");
    let parts: Vec<&str> = parts.collect();
    let said = format!("{root}{}", parts.join("/"));
    if said.is_empty() {
        ".".to_owned()
    } else {
        said
    }
}

/// One `-e` being read, once its driver is known.
struct Writing<'a> {
    role: &'a str,
    kind: &'a EnvKind,
    at: Option<&'a str>,
}

impl Writing<'_> {
    fn instead(&self, provider: &str) -> String {
        let rest = self.at.unwrap_or("/<workdir>");
        format!(
            "write {}={}{rest}",
            self.role,
            place(&self.kind.id, provider, "")
        )
    }

    /// The provider it names, held to what its driver takes, or "" for this machine; or why it
    /// cannot be, saying how it is written.
    fn provider(&self, written: Option<&str>, machines: &Machines) -> Result<String, String> {
        let (driver, here) = (self.kind.id.as_str(), self.kind.here_default);
        let provider = written.unwrap_or("").trim();
        let bracketed = provider
            .strip_prefix('[')
            .and_then(|one| one.strip_suffix(']'));
        if bracketed.is_none() && provider.contains(['[', ']']) {
            return Err(format!("expected {SPELLING}"));
        }
        if driver == "local" {
            return match written {
                Some(_) => Err(format!("local takes no provider; {}", self.instead(""))),
                None => Ok(String::new()),
            };
        }
        if let Some(address) = bracketed {
            let Some(takes) = &self.kind.address else {
                return Err(format!(
                    "{driver} takes no machine nobody saved; {driver}@<name> names a {driver} \
                     runtime saved on the runtimes page of /settings"
                ));
            };
            let address = address.trim();
            if !takes.is_match(address) {
                let address = quoted(address);
                return Err(format!(
                    "{address} is not an address {driver} takes in brackets"
                ));
            }
            return Ok(format!("[{address}]"));
        }
        let rest = self.at.unwrap_or("/<workdir>");
        let unsaved = match self.kind.address {
            Some(_) => format!(", or {driver}@[<address>]{rest} for one not saved"),
            None => String::new(),
        };
        if provider.is_empty() {
            if written.is_some() {
                let instead = self.instead("");
                return Err(format!("an @ is written only before a provider; {instead}"));
            }
            if !here {
                let instead = self.instead("<name>");
                return Err(format!(
                    "{driver} has nothing on this machine; name a runtime saved for it: \
                     {instead}{unsaved}"
                ));
            }
            return Ok(String::new());
        }
        if machines.saved(driver, provider) {
            return Ok(provider.to_owned());
        }
        let named = quoted(provider);
        if self
            .kind
            .address
            .as_ref()
            .is_some_and(|one| one.is_match(provider))
        {
            let instead = self.instead(&format!("[{provider}]"));
            return Err(format!(
                "no {driver} runtime is saved as {named}; {instead} for one not saved"
            ));
        }
        if provider == "local" && here {
            let instead = self.instead("");
            return Err(format!(
                "{driver} on this machine names no provider; {instead}"
            ));
        }
        let otherwise = if here {
            format!(", or {} for {driver} on this machine", self.instead(""))
        } else {
            String::new()
        };
        Err(format!(
            "no {driver} runtime is saved as {named}; save one on the runtimes page of \
             /settings{otherwise}{unsaved}"
        ))
    }
}

/// Every machine an environment may be brought up on, in the order tried: the one its `-e` names,
/// then each that one falls back to, but never onto another driver for a role typed as one's own,
/// nor onto one that does not serve what of a machine the role declares.
pub fn candidates(
    spec: &EnvSpec,
    role: Option<&EnvRole>,
    there: &BTreeMap<String, EnvKind>,
    machines: &Machines,
) -> Vec<EnvSpec> {
    let driver = role.and_then(|one| one.driver.as_ref());
    let mut all = vec![spec.clone()];
    for (kind, name) in machines.fallbacks(&spec.driver, &spec.provider) {
        let Some(found) = there.get(&kind) else {
            continue;
        };
        if driver.is_some_and(|one| *one != kind)
            || role.is_some_and(|one| found.serves.lacks(&one.capabilities).is_some())
        {
            continue;
        }
        let here = found.here_default && name == "local" && !machines.saved(&kind, &name);
        let kept = machines.workdir(&kind, &name);
        all.push(EnvSpec {
            role: spec.role.clone(),
            workdir: if kept.is_empty() {
                spec.workdir.clone()
            } else {
                posix(kept)
            },
            provider: if here { String::new() } else { name },
            driver: kind,
        });
    }
    all
}

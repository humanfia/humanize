//! What each role of a run is given, as `-a` and `-e` spell it.

use std::fmt;
use std::sync::LazyLock;

use crate::wire::pyjson::quoted;
use regex::Regex;

use super::known::{ACP, HERE, Known, is_driver, is_machine};
use super::naming::{is_identifier, is_space, stripped};
use crate::harness::spec::{AUTO, Spec, parted};
use crate::plugins::Kind;

/// Every item of every value of a flag, each value a list whose items a comma before `<key>=`
/// ends, outside brackets.
fn items(values: &[String]) -> Vec<(&str, &str)> {
    static KEYED: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"^(?:budget\.(?:graceful\.)?)?[A-Za-z_][\p{L}\p{N}_-]*=").expect("a pattern")
    });
    let mut found = Vec::new();
    for value in values {
        let mut rest = value.as_str();
        let mut from = 0;
        while let Some(at) = rest[from..].find(',').map(|at| from + at) {
            let after = &rest[at + 1..];
            let within = after
                .find(['[', ']'])
                .is_some_and(|one| after[one..].starts_with(']'));
            let next = after.trim_start_matches(is_space);
            if within || !KEYED.is_match(next) {
                from = at + 1;
                continue;
            }
            found.push((value.as_str(), &rest[..at]));
            (rest, from) = (next, 0);
        }
        found.push((value.as_str(), rest));
    }
    found
}

/// Every item of a flag that gives roles, each with its role, "" for one that names none. A role
/// given twice is refused but where `repeated`, and an empty item always.
pub fn role_items<'a>(
    values: &'a [String],
    flag: &str,
    repeated: bool,
) -> Result<Vec<(&'a str, &'a str)>, String> {
    let mut read: Vec<(&str, &str)> = Vec::new();
    for (value, item) in items(values) {
        if stripped(item).is_empty() {
            return Err(format!("{flag} {}: an item is empty", quoted(value)));
        }
        // A `=` after a `[` is a model's own.
        let role = match item.split_once('=') {
            Some((role, _)) if !role.contains('[') => stripped(role),
            _ => "",
        };
        if !repeated && !role.is_empty() && read.iter().any(|one| one.0 == role) {
            let role = quoted(role);
            return Err(format!("{flag}: the role {role} is given twice"));
        }
        read.push((role, item));
    }
    Ok(read)
}

/// Whether a word could name a virtual nous, were it no harness's.
fn is_word(said: &str) -> bool {
    static WORD: LazyLock<Regex> =
        LazyLock::new(|| Regex::new("^[A-Za-z][A-Za-z0-9_.-]*$").expect("a pattern"));
    WORD.is_match(said)
}

/// Whether a text names a virtual nous: a word that is no harness's name.
fn is_virtual(known: &dyn Known, said: &str) -> bool {
    is_word(said) && !matches!(known.cli(said), Ok(Some(_)))
}

/// One agent, as `-a` names it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct AgentSpec {
    pub role: String,
    /// The harness, `acp` for a CLI somebody added.
    pub harness: String,
    /// The account, or "" for this machine's own.
    pub provider: String,
    pub model: String,
    /// "" for the CLI's own default.
    pub effort: String,
    pub cli: String,
    /// The virtual nous it was named by, or "": the rest is then where that one starts.
    pub nous: String,
}

/// As `-a` takes it.
impl fmt::Display for AgentSpec {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        if !self.nous.is_empty() {
            return write!(f, "{}={}", self.role, self.nous);
        }
        write!(f, "{}={}", self.role, self.cli)?;
        if !self.provider.is_empty() {
            write!(f, "@{}", self.provider)?;
        }
        let effort = if self.effort.is_empty() {
            AUTO
        } else {
            &self.effort
        };
        write!(f, "/{}:{effort}", self.model)
    }
}

/// Reads every `-a`, a role as often as it is given.
pub fn parse_agents(known: &dyn Known, values: &[String]) -> Result<Vec<AgentSpec>, String> {
    let read = role_items(values, "-a", true)?.into_iter();
    read.map(|(role, item)| {
        let said = stripped(item);
        agent(known, role, said).map_err(|why| format!("-a {}: {why}", quoted(said)))
    })
    .collect()
}

fn agent(known: &dyn Known, role: &str, said: &str) -> Result<AgentSpec, String> {
    if role.is_empty() {
        return Err(
            "expected <role>=<harness>[@<provider>]/<model>[:<effort>] or <role>=<nous>".into(),
        );
    }
    let given = said.split_once('=').map_or("", |(_, given)| given);
    let named = stripped(given);
    let nous = if is_virtual(known, named) { named } else { "" };
    let start;
    let given = if nous.is_empty() {
        given
    } else {
        start = known.nous(nous)?;
        &start
    };
    if !is_identifier(role) {
        return Err(format!(
            "{} is not a place a flow could declare: what is written before `=` is a field of the \
             tuple of agents the flow declares, so it is a Python identifier",
            quoted(role)
        ));
    }
    let there = |name: &str| match known.cli(name) {
        Ok(None) => match known.uninstalled(Kind::Harness, name) {
            Some(why) => Err(why),
            None => Ok(false),
        },
        found => found.map(|one| one.is_some()),
    };
    let read = Spec::read(given, &there)?;
    let cli = known.cli(&read.harness)?;
    let (name, harness) = cli.map_or_else(
        || (read.harness.clone(), ACP.to_owned()),
        |one| (one.name, one.harness),
    );
    Ok(AgentSpec {
        role: role.to_owned(),
        harness,
        provider: read.provider,
        model: read.model,
        effort: read.effort,
        cli: name,
        nous: nous.to_owned(),
    })
}

/// An agent as settings keep one, spelled as they are to keep it, or None where it is none.
pub fn kept_agent(known: &dyn Known, said: &str) -> Option<String> {
    if said.is_empty() || lines(said) {
        return None;
    }
    let Some((head, rest)) = said.split_once('/') else {
        return is_virtual(known, said).then(|| said.to_owned());
    };
    let (cli, provider) = match head.split_once('@') {
        Some((_, "")) => return None,
        Some((cli, provider)) => (cli, provider),
        None => (head, ""),
    };
    let (model, effort) = parted(rest);
    if cli.is_empty() || stripped(model).is_empty() || head.contains(is_space) {
        return None;
    }
    let effort = Some(stripped(effort)).filter(|one| !one.is_empty());
    let account = if provider.is_empty() { "" } else { "@" };
    let effort = effort.unwrap_or(AUTO);
    Some(format!("{cli}{account}{provider}/{model}:{effort}"))
}

/// Whether a text ends a line anywhere, as Python has lines end.
fn lines(said: &str) -> bool {
    said.contains(
        |one| matches!(one, '\n'..='\r' | '\u{1c}'..='\u{1e}' | '\u{85}' | '\u{2028}' | '\u{2029}'),
    )
}

/// One environment, as `-e` names it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EnvSpec {
    pub role: String,
    pub driver: String,
    /// A saved machine, an address in brackets, or "" for this machine.
    pub provider: String,
    /// The directory there: absolute, or `~/...`.
    pub workdir: String,
}

/// As `-e` takes it.
impl fmt::Display for EnvSpec {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        let place = place(&self.driver, &self.provider, &self.workdir);
        write!(f, "{}={place}", self.role)
    }
}

/// `<driver>[@<provider>][/<workdir>]`.
pub fn place(driver: &str, provider: &str, workdir: &str) -> String {
    let at = if provider.is_empty() { "" } else { "@" };
    let slash = if workdir.is_empty() { "" } else { "/" };
    let workdir = workdir.trim_start_matches('/');
    format!("{driver}{at}{provider}{slash}{workdir}")
}

/// What an `-e` takes, as a refusal says it.
const SPELLING: &str = "<role>=<driver>[@<provider>][/<workdir>]";

/// Reads every `-e`.
pub fn parse_envs(known: &dyn Known, values: &[String]) -> Result<Vec<EnvSpec>, String> {
    let items = role_items(values, "-e", false)?.into_iter();
    items
        .map(|(_, item)| {
            let said = stripped(item);
            env(known, said).map_err(|why| format!("-e {}: {why}", quoted(said)))
        })
        .collect()
}

fn env(known: &dyn Known, said: &str) -> Result<EnvSpec, String> {
    static WHOLE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(
            r"^(?P<role>[^=]*)=(?P<driver>[^@/\[\]]*)(?:@(?P<provider>\[[^\]/]*\]|[^/]*))?(?P<at>/.*)?$",
        )
        .expect("a pattern")
    });
    let read = WHOLE.captures(said);
    let read = read.ok_or_else(|| format!("expected {SPELLING}"))?;
    let part = |name: &str| read.name(name).map(|one| one.as_str());
    let role = stripped(&read["role"]);
    if !is_identifier(role) {
        return Err(format!("the role {} is not an identifier", quoted(role)));
    }
    let drivers = known.drivers();
    let driver = stripped(&read["driver"]);
    let Some(takes) = drivers.get(driver) else {
        if let Some(why) = known.uninstalled(Kind::Env, driver) {
            return Err(why);
        }
        let there: Vec<&str> = drivers.keys().map(String::as_str).collect();
        let driver = quoted(&read["driver"]);
        let there = there.join(", ");
        return Err(format!("{driver} is not a driver; one of {there}"));
    };
    let provider = Provider {
        known,
        role,
        driver,
        here: takes.here,
        address: takes.address.as_ref(),
        rest: part("at").unwrap_or("/<workdir>"),
    }
    .read(part("provider"))?;
    let at = match part("at") {
        Some(at) => at.to_owned(),
        None => workdir_of(known, driver, &provider).ok_or_else(|| {
            format!(
                "expected {SPELLING}; /<workdir> may be left off only for a runtime saved with one"
            )
        })?,
    };
    let at = at
        .strip_prefix('/')
        .filter(|one| one.starts_with('~'))
        .unwrap_or(&at);
    Ok(EnvSpec {
        role: role.to_owned(),
        driver: driver.to_owned(),
        provider,
        workdir: pure(at),
    })
}

/// What reads the provider of one `-e`, held to what its driver takes.
struct Provider<'a> {
    known: &'a dyn Known,
    role: &'a str,
    driver: &'a str,
    here: bool,
    address: Option<&'a Regex>,
    /// The workdir as it was written, or a word standing for one.
    rest: &'a str,
}

impl Provider<'_> {
    /// A saved machine's name, an address in brackets, or "" for this machine.
    fn read(&self, written: Option<&str>) -> Result<String, String> {
        let driver = self.driver;
        let provider = stripped(written.unwrap_or(""));
        let inside = provider
            .strip_prefix('[')
            .and_then(|one| one.strip_suffix(']'));
        if inside.is_none() && provider.contains(['[', ']']) {
            return Err(format!("expected {SPELLING}"));
        }
        if driver == HERE {
            return match written {
                None => Ok(String::new()),
                Some(_) => Err(format!("local takes no provider; {}", self.instead(""))),
            };
        }
        if let Some(inside) = inside {
            return self.bracketed(stripped(inside));
        }
        let rest = self.rest;
        let unsaved = match self.address {
            Some(_) => format!(", or {driver}@[<address>]{rest} for one not saved"),
            None => String::new(),
        };
        if provider.is_empty() {
            if written.is_some() {
                let instead = self.instead("");
                return Err(format!("an @ is written only before a provider; {instead}"));
            }
            if !self.here {
                return Err(format!(
                    "{driver} has nothing on this machine; name a runtime saved for it: {}{unsaved}",
                    self.instead("<name>")
                ));
            }
            return Ok(String::new());
        }
        if is_machine(provider) && self.known.saved(driver, provider).is_some() {
            return Ok(provider.to_owned());
        }
        let shown = quoted(provider);
        if self.address.is_some_and(|one| one.is_match(provider)) {
            let instead = self.instead(&format!("[{provider}]"));
            return Err(format!(
                "no {driver} runtime is saved as {shown}; {instead} for one not saved"
            ));
        }
        if provider == HERE && self.here {
            let instead = self.instead("");
            return Err(format!(
                "{driver} on this machine names no provider; {instead}"
            ));
        }
        let otherwise = if self.here {
            format!(", or {} for {driver} on this machine", self.instead(""))
        } else {
            String::new()
        };
        Err(format!(
            "no {driver} runtime is saved as {shown}; save one on the runtimes page of \
             /settings{otherwise}{unsaved}"
        ))
    }

    fn bracketed(&self, address: &str) -> Result<String, String> {
        let driver = self.driver;
        let Some(takes) = self.address else {
            return Err(format!(
                "{driver} takes no machine nobody saved; {driver}@<name> names a {driver} runtime \
                 saved on the runtimes page of /settings"
            ));
        };
        if !takes.is_match(address) {
            return Err(format!(
                "{} is not an address {driver} takes in brackets",
                quoted(address)
            ));
        }
        Ok(format!("[{address}]"))
    }

    fn instead(&self, provider: &str) -> String {
        let place = place(self.driver, provider, "");
        format!("write {}={place}{}", self.role, self.rest)
    }
}

/// A saved machine as far as an environment on it goes, or None for one that cannot be read.
struct Saved {
    workdir: String,
    fallback: Vec<(String, String)>,
}

impl Saved {
    fn read(known: &dyn Known, driver: &str, name: &str) -> Option<Self> {
        if !is_driver(driver) || driver == HERE || !is_machine(name) {
            return None;
        }
        let entry = known.saved(driver, name)?;
        let workdir = match entry.get("workdir") {
            None => "",
            Some(said) => said.as_str()?,
        };
        let is_place = workdir.is_empty() || workdir == "~" || workdir.starts_with(['/', '~']);
        let is_place = is_place
            && (!workdir.starts_with('~') || workdir[1..].is_empty() || workdir.starts_with("~/"));
        if !is_place || workdir.contains(['\n', '\r', '\0', '"']) {
            return None;
        }
        let mut fallback: Vec<(String, String)> = Vec::new();
        let listed = match entry.get("fallback") {
            None => &[],
            Some(said) => said.as_array()?.as_slice(),
        };
        for one in listed {
            let (onto, called) = one.as_str()?.split_once(':')?;
            let to = (onto.to_owned(), called.to_owned());
            let refused = onto == HERE || (onto, called) == (driver, name);
            if refused || !is_driver(onto) || !is_machine(called) || fallback.contains(&to) {
                return None;
            }
            fallback.push(to);
        }
        Some(Self {
            workdir: workdir.to_owned(),
            fallback,
        })
    }
}

/// Whether what is saved of a machine can be read. One that cannot be is not worked on, nor what it
/// falls back to.
pub fn is_readable(known: &dyn Known, driver: &str, name: &str) -> bool {
    Saved::read(known, driver, name).is_some()
}

/// The workdir a machine was saved with, as it follows a machine's name.
fn workdir_of(known: &dyn Known, driver: &str, provider: &str) -> Option<String> {
    let saved = Saved::read(known, driver, provider)?.workdir;
    if saved.is_empty() {
        return None;
    }
    let slash = if saved.starts_with('/') { "" } else { "/" };
    Some(format!("{slash}{saved}"))
}

/// What an environment moves to, in order, where the machine it names cannot hold it.
pub fn fallbacks(known: &dyn Known, spec: &EnvSpec) -> Vec<EnvSpec> {
    let Some(saved) = Saved::read(known, &spec.driver, &spec.provider) else {
        return Vec::new();
    };
    let drivers = known.drivers();
    let onward = saved.fallback.into_iter().filter_map(|(driver, name)| {
        let takes = drivers.get(&driver)?;
        let workdir = Saved::read(known, &driver, &name).map_or(String::new(), |one| one.workdir);
        // The one name a list has for what a driver has here, where nothing is saved under it.
        let is_here = takes.here && name == HERE && known.saved(&driver, &name).is_none();
        Some(EnvSpec {
            role: spec.role.clone(),
            driver,
            provider: if is_here { String::new() } else { name },
            workdir: if workdir.is_empty() {
                spec.workdir.clone()
            } else {
                pure(&workdir)
            },
        })
    });
    onward.collect()
}

/// An `-e` kept from before an `@` was a saved machine's alone, as one is spelled now.
pub fn respelled(spec: &str, saved: &dyn Fn(&str, &str) -> bool) -> String {
    const EARLIER: [&str; 5] = ["ssh", "docker", "swarm", "apple-container", "slurm"];
    let said = stripped(spec);
    let Some(cut) = said
        .find(['@', '/'])
        .filter(|at| said[*at..].starts_with('@'))
    else {
        return spec.to_owned();
    };
    let driver = stripped(&said[..cut]);
    let rest = &said[cut + 1..];
    let (provider, at) = rest.split_at(rest.find('/').unwrap_or(rest.len()));
    let provider = stripped(provider);
    if driver == HERE && provider.is_empty() && !at.is_empty() {
        return format!("{driver}{at}");
    }
    let is_kept = !EARLIER.contains(&driver)
        || provider.is_empty()
        || provider.starts_with('[')
        || is_machine(provider) && saved(driver, provider);
    match (driver, provider) {
        _ if is_kept => spec.to_owned(),
        ("ssh", _) => format!("{driver}@[{provider}]{at}"),
        (_, HERE) => format!("{driver}{at}"),
        _ => spec.to_owned(),
    }
}

/// A path without its empty parts and its `.`s, as Python's `PurePosixPath` has one.
fn pure(path: &str) -> String {
    let root = match path.len() - path.trim_start_matches('/').len() {
        0 => "",
        2 => "//",
        _ => "/",
    };
    let parts = path.split('/').filter(|one| !one.is_empty() && *one != ".");
    let parts: Vec<&str> = parts.collect();
    match format!("{root}{}", parts.join("/")) {
        one if one.is_empty() => ".".to_owned(),
        one => one,
    }
}

//! The git repositories epics are backed up to, as the settings keep them under `backup`.

use crate::wire::pyjson::quoted;
use serde_json::{Map, Value, json};

use super::document::is_past;
use super::machines::spelled;

/// When an epic is backed up without anybody asking: as each of its sessions closes, every so many
/// minutes while it runs, and once it has ended.
pub const POLICIES: [&str; 3] = ["session", "interval", "end"];

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Target {
    pub name: String,
    /// Where it is, as git reaches it.
    pub url: String,
    pub branch: String,
    /// Of [`POLICIES`]; none for by hand only.
    pub policies: Vec<String>,
    /// How many minutes apart `interval` backs a running epic up.
    pub every: u64,
}

/// Whether a target may be called that: one short word.
pub fn is_name(name: &str) -> bool {
    let rest = |one: u8| one.is_ascii_alphanumeric() || b"_-".contains(&one);
    (1..=32).contains(&name.len())
        && name.as_bytes()[0].is_ascii_alphanumeric()
        && name.bytes().all(rest)
}

/// A URL with whatever was signed into it struck, an `@` in a password included.
pub fn plain(url: &str) -> String {
    let mut from = 0;
    while let Some(found) = url[from..].find("//") {
        let at = from + found + 2;
        let whole = url[at..].find('/').map_or(url.len(), |end| at + end);
        let end = url[at..whole].rfind('@').map(|end| at + end);
        if let Some(end) = end.filter(|end| *end > at) {
            return format!("{}***@{}", &url[..at], &url[end + 1..]);
        }
        from = at - 1;
    }
    url.to_owned()
}

/// A value as text: what is nothing is `otherwise`.
fn text(value: Option<&Value>, otherwise: &str) -> String {
    match value {
        None | Some(Value::Null | Value::Bool(false)) => otherwise.to_owned(),
        Some(Value::String(said)) if said.is_empty() => otherwise.to_owned(),
        Some(Value::String(said)) => said.clone(),
        Some(other) => spelled(other),
    }
}

impl Target {
    /// Reads one, as the settings or a caller says it, or says why it is not one.
    pub fn read(said: &Value) -> Result<Self, String> {
        let name = text(said.get("name"), "");
        if !is_name(&name) {
            let name = quoted(&name);
            return Err(format!(
                "a backup target is named by one short word, not {name}"
            ));
        }
        let url = text(said.get("url"), "").trim().to_owned();
        if url.is_empty() {
            return Err(format!("backup target {name} has no URL"));
        }
        let mut policies: Vec<String> = Vec::new();
        for one in said["policies"].as_array().into_iter().flatten() {
            let one = one.as_str().map_or_else(|| spelled(one), str::to_owned);
            if !policies.contains(&one) {
                policies.push(one);
            }
        }
        let wrong = |one: &&String| !POLICIES.contains(&one.as_str());
        let wrong: Vec<&str> = policies.iter().filter(wrong).map(String::as_str).collect();
        if !wrong.is_empty() {
            return Err(format!(
                "backup target {name} has no policy {}: there are {}",
                wrong.join(", "),
                POLICIES.join(", ")
            ));
        }
        let every = said.get("every").map_or(Some(30), Value::as_u64);
        let every = every
            .filter(|one| *one > 0)
            .ok_or_else(|| format!("backup target {name}: every is a whole number of minutes"))?;
        let branch = text(said.get("branch"), "main").trim().to_owned();
        Ok(Self {
            name,
            url,
            branch: if branch.is_empty() {
                "main".to_owned()
            } else {
                branch
            },
            policies,
            every,
        })
    }

    fn held(&self) -> Value {
        json!({
            "name": self.name, "url": self.url, "branch": self.branch,
            "policies": self.policies, "every": self.every,
        })
    }

    /// It as a client is shown it, its URL struck of what was signed into it.
    pub fn shown(&self) -> Value {
        let mut said = self.held();
        said["url"] = json!(plain(&self.url));
        said
    }
}

/// Has each target of what the settings hold back a running epic up at the longest interval there is
/// a number for, where one longer is written.
pub fn fits(held: &mut Value) {
    let targets = held.pointer_mut("/backup/targets");
    for one in targets.and_then(Value::as_array_mut).into_iter().flatten() {
        if let Some(every) = one.get_mut("every").filter(|one| is_past(one)) {
            *every = json!(u64::MAX);
        }
    }
}

/// Every target a reading of the settings keeps, in the order written, and the names of those a
/// new epic goes to. What reads as none is left out, and so is a default that names none.
pub fn of(held: &Value) -> (Vec<Target>, Vec<String>) {
    let kept = &held["backup"];
    let list = |name: &str| kept[name].as_array().into_iter().flatten();
    let mut targets: Vec<Target> = Vec::new();
    for one in list("targets").filter_map(|one| Target::read(one).ok()) {
        if !targets.iter().any(|each| each.name == one.name) {
            targets.push(one);
        }
    }
    let mut defaults: Vec<String> = Vec::new();
    for one in list("defaults").filter_map(Value::as_str) {
        if targets.iter().any(|each| each.name == one) && !defaults.iter().any(|each| each == one) {
            defaults.push(one.to_owned());
        }
    }
    (targets, defaults)
}

/// What the settings are to keep of these targets and defaults, or why that cannot be.
pub fn kept(targets: &[Value], defaults: &[String]) -> Result<Value, String> {
    let mut kept: Map<String, Value> = Map::new();
    for one in targets {
        let one = Target::read(one)?;
        let held = one.held();
        if kept.insert(one.name.clone(), held).is_some() {
            return Err(format!("two backup targets are named {}", one.name));
        }
    }
    let mut named: Vec<&String> = Vec::new();
    for one in defaults {
        if !named.contains(&one) {
            named.push(one);
        }
    }
    let missing = named.iter().filter(|one| !kept.contains_key(**one));
    let missing: Vec<&str> = missing.map(|one| one.as_str()).collect();
    if !missing.is_empty() {
        return Err(format!("no backup target is named {}", missing.join(", ")));
    }
    let targets: Vec<Value> = kept.values().cloned().collect();
    Ok(json!({ "targets": targets, "defaults": named }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_url_is_struck_of_who_signs_in() {
        for (url, said) in [
            ("https://me:secret@host/x", "https://***@host/x"),
            ("https://host/x@y", "https://host/x@y"),
            ("https://host//u@y", "https://host//***@y"),
            ("git@host:x.git", "git@host:x.git"),
            ("https://@host", "https://@host"),
            ("///a@b", "///***@b"),
            ("ssh://a:b@c@d/x", "ssh://***@d/x"),
        ] {
            assert_eq!(plain(url), said, "{url}");
        }
    }
}

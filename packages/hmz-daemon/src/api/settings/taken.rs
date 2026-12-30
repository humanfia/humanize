//! What a client sends of the settings, read into what is written of it, or refused.

use std::sync::LazyLock;

use regex::Regex;
use serde_json::{Map, Value, json};

use super::remembered::{SetUp, agent};
use super::{APPEARANCES, LANGUAGES, LOOK, key, refs, refused};
use crate::accounts::known::Known;
use crate::chat::assistant;
use crate::nous::names::lacks;
use crate::places::Places;
use crate::rpc::RpcError;
use crate::store::backups::{self, Target};
use crate::store::machines::spelled;
use crate::store::settings::as_read;
use crate::watch::notices::{KINDS, preferences};

/// A value as a sentence names it: text as it is.
fn said(value: &Value) -> String {
    value.as_str().map_or_else(|| spelled(value), str::to_owned)
}

/// The flow a write sets up and what with, where it does. Only a flow given by where it is, which
/// is neither looked for nor loaded: what is offered by its name is set up by who knows what it
/// declares.
pub fn keyed(places: &Places, params: &Value) -> Result<Option<(String, SetUp)>, RpcError> {
    let (flow, sent) = match (params["flow"].as_str(), params.get("remembered")) {
        (None, None) => return Ok(None),
        (Some(flow), Some(sent)) => (key(flow)?, sent),
        _ => return Err(refused("flow and remembered are sent together.")),
    };
    refs::check(&flow).map_err(|why| refused(format!("{why}.")))?;
    if !refs::placed(&flow) {
        let why = format!("{flow} is set up with flows.setup, which knows what it declares.");
        return Err(refused(why));
    }
    let given = sent
        .as_object()
        .ok_or_else(|| refused("remembered is an object."))?;
    let known = |word: &str| crate::harness::known(places, word).unwrap_or(true);
    Ok(Some((flow, SetUp::read(given, &known).map_err(refused)?)))
}

/// A chat's agent, as it is kept.
pub fn chat(places: &Places, sent: &str) -> Result<String, RpcError> {
    let wrong = |why: String| refused(format!("chat is an agent as -a spells one: {why}"));
    assistant(places, sent).map_err(wrong)?;
    let known = |word: &str| crate::harness::known(places, word).unwrap_or(true);
    agent(sent, &known).ok_or_else(|| wrong(format!("{sent} is not an agent as -a spells one.")))
}

/// Refuses for Ai-chan what is neither a nous nor an agent, but for none at all.
pub fn nous(places: &Places, sent: &str) -> Result<(), RpcError> {
    if sent.is_empty() || assistant(places, sent).is_ok() {
        return Ok(());
    }
    let why = lacks(&Known::read(places), sent);
    let why = why.unwrap_or_else(|| format!("{sent} is not a nous or an agent spec."));
    Err(refused(why))
}

/// Which notifications are wanted once what was sent is taken, the rest as they were.
pub fn notifications(sent: &Value, held: &Value) -> Result<Value, RpcError> {
    let wrong = || refused("notifications is {kinds: {<kind>: boolean}, system: boolean}.");
    let mut now = preferences(held);
    for (name, one) in sent.as_object().ok_or_else(wrong)? {
        match (name.as_str(), one) {
            ("system", Value::Bool(_)) => now["system"] = one.clone(),
            ("kinds", Value::Object(kinds)) => {
                for (kind, on) in kinds {
                    if !KINDS.contains(&kind.as_str()) || !on.is_boolean() {
                        return Err(wrong());
                    }
                    now["kinds"][kind] = on.clone();
                }
            }
            _ => return Err(wrong()),
        }
    }
    let was = &held["notifications"];
    beside(&mut now["kinds"], &was["kinds"]);
    beside(&mut now, was);
    Ok(now)
}

/// Keeps in a table what it had and is not given again: the keys nobody here knows.
fn beside(now: &mut Value, was: &Value) {
    let Some(now) = now.as_object_mut() else {
        return;
    };
    for (name, one) in was.as_object().into_iter().flatten() {
        if !now.contains_key(name) {
            now.insert(name.clone(), one.clone());
        }
    }
}

/// How the terminal interface looks once what was sent is taken, beside whatever else is kept
/// there.
pub fn look(sent: &Value, held: &Value) -> Result<Value, RpcError> {
    let wrong = || refused("look is {theme, appearance, language}, each text.");
    let sent = sent.as_object().ok_or_else(wrong)?;
    let names = ["theme", "appearance", "language"];
    if !sent
        .iter()
        .all(|(name, one)| names.contains(&name.as_str()) && one.is_string())
    {
        return Err(wrong());
    }
    let is_of = |name: &str, all: &[&str]| {
        sent.get(name)
            .and_then(Value::as_str)
            .is_none_or(|one| all.contains(&one))
    };
    if !is_of("appearance", &APPEARANCES) {
        let all = APPEARANCES.join(", ");
        return Err(refused(format!("appearance is one of {all}.")));
    }
    if sent.get("language").is_some_and(|one| one != "") && !is_of("language", &LANGUAGES) {
        let all = LANGUAGES.join(", ");
        return Err(refused(format!(
            "language is one of {all}, or `` for the system's."
        )));
    }
    let mut now = held[LOOK].as_object().cloned().unwrap_or_default();
    now.extend(sent.clone());
    Ok(Value::Object(now))
}

/// Whether text names a listener: `tcp://<address>:<port>` or `p2p`.
pub fn is_listener(one: &str) -> bool {
    static LISTENER: LazyLock<Regex> = LazyLock::new(|| {
        let of = r"^tcp://(?:\[[0-9A-Fa-f:.]+\]|[^\[\]/:?#@\s]+):([0-9]{1,5})$";
        Regex::new(of).expect("a pattern")
    });
    let port = || LISTENER.captures(one)?[1].parse::<u16>().ok();
    one == "p2p" || port().is_some()
}

/// The listeners sent.
pub fn listen(sent: &Value) -> Result<Value, RpcError> {
    for one in sent.as_array().into_iter().flatten() {
        if !one.as_str().is_some_and(is_listener) {
            return Err(refused(format!("{} is not a listener.", said(one))));
        }
    }
    Ok(sent.clone())
}

/// The STUN and TURN servers sent, each credential sent back as `true` the one written.
pub fn ice(sent: &Value, written: &[Map<String, Value>]) -> Result<Value, RpcError> {
    let wrong = || refused("ice_servers is a list of {urls, username, credential}.");
    let is_url = |one: &Value| {
        let one = one.as_str().unwrap_or("");
        ["stun:", "turn:", "turns:"]
            .iter()
            .any(|scheme| one.starts_with(scheme))
    };
    let mut servers = Vec::new();
    for one in sent.as_array().into_iter().flatten() {
        let mut one = one.as_object().ok_or_else(wrong)?.clone();
        let whole = one.iter().all(|(name, value)| match name.as_str() {
            "urls" => match value {
                Value::Array(all) => !all.is_empty() && all.iter().all(is_url),
                one => is_url(one),
            },
            "username" => value.is_string(),
            "credential" => value.is_string() || *value == Value::Bool(true),
            _ => false,
        });
        let urls = one.get("urls").filter(|_| whole).ok_or_else(wrong)?;
        if one.get("credential") == Some(&Value::Bool(true)) {
            let same = |each: &&Map<String, Value>| {
                each.get("urls") == Some(urls) && each.get("username") == one.get("username")
            };
            let mut kept = written
                .iter()
                .filter(same)
                .filter_map(|each| each.get("credential"));
            let why = || refused(format!("Type the credential of {} whole.", said(urls)));
            let kept = kept.find(|one| one.is_string()).ok_or_else(why)?.clone();
            one.insert("credential".into(), kept);
        }
        servers.push(one);
    }
    Ok(json!(servers))
}

/// Every backup target sent, and the defaults, as the settings keep them. A URL sent back as it
/// was shown, struck of what was signed into it, is the one written.
pub fn backup(sent: &Value, held: &Value) -> Result<Value, RpcError> {
    let none = Vec::new();
    let list = |name: &str, why: &str| match sent.get(name) {
        None => Ok(&none),
        Some(Value::Array(all)) => Ok(all),
        Some(_) => Err(refused(why)),
    };
    let targets = list("targets", "backup's targets are a list of objects.")?;
    if !targets.iter().all(Value::is_object) {
        return Err(refused("backup's targets are a list of objects."));
    }
    let defaults = list("defaults", "backup's defaults are a list of target names.")?;
    // As they are shown, whatever `held` says a number by.
    let read = as_read(held.clone());
    let written = backups::of(&read).0;
    let mut kept = targets.clone();
    for one in &mut kept {
        let named = said(&one["name"]);
        let url = said(&one["url"]);
        match written.iter().find(|each| each.name == named) {
            Some(each) if backups::plain(&each.url) == url => one["url"] = json!(each.url),
            _ if url.contains("***@") => {
                let why = format!("Type {named}'s URL whole, signed in again.");
                return Err(refused(why));
            }
            _ => {}
        }
    }
    let defaults: Vec<String> = defaults.iter().map(said).collect();
    let mut now = backups::kept(&kept, &defaults).map_err(|why| {
        let first = why.get(..1).unwrap_or_default().to_uppercase();
        refused(format!("{first}{}.", why.get(1..).unwrap_or_default()))
    })?;
    let was = &held["backup"];
    for one in now["targets"].as_array_mut().into_iter().flatten() {
        // The one that is read, where a name is there twice.
        let all = read["backup"]["targets"].as_array().into_iter().flatten();
        let mut all = all.map(Target::read).enumerate();
        let same = all
            .find_map(|(at, was)| Some((was.ok()?, at)).filter(|(was, _)| one["name"] == was.name));
        if let Some((read, at)) = same {
            let same: &Value = &was["targets"][at];
            // The interval that was shown is the one written, which it may stand for.
            if let Some(every) = same.get("every").filter(|_| one["every"] == read.every) {
                one["every"] = every.clone();
            }
            beside(one, same);
        }
    }
    beside(&mut now, was);
    Ok(now)
}

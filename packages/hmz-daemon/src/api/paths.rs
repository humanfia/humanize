//! `paths.*`: the directories of a machine, as a client browses and completes them. No file is
//! read.

use std::collections::BTreeSet;
use std::path::{Path, PathBuf};

use hmz_wire::pyjson::quoted;
use serde_json::{Value, json};

use super::Ask;
use super::workspace::{self, aside};
use crate::envs::LocalEnvs;
use crate::placement::parse_env_spec;
use crate::plugins::{Kind, discover_plugins};
use crate::rpc::{RpcError, RpcResult};
use crate::seam::Failure;
use crate::seam::env::EntryKind;
use crate::seam::reach::Envs;
use crate::store::machines::DRIVERS;

methods! {
    "paths.list" => list,
    "paths.complete" => complete,
}

/// The most a client is offered at once: past it, typing more says which.
const MOST: usize = 50;
/// The most entries of one directory a client is handed.
const LISTED: usize = 500;

async fn complete(ask: Ask) -> RpcResult {
    let found = aside(move || completed(ask.text("typed"))).await?;
    Ok(json!({ "paths": found }))
}

/// Every directory a path typed could become, spelled as it was typed.
fn completed(typed: &str) -> Vec<String> {
    let said = if typed.is_empty() { "~/" } else { typed };
    let (lead, name) = said.split_at(said.rfind('/').map_or(0, |at| at + 1));
    // As it goes on being typed: with one `/` at its end, unless it is made of them.
    let spelled = lead.trim_end_matches('/');
    let lead = if spelled.is_empty() {
        lead.to_owned()
    } else {
        format!("{spelled}/")
    };
    let within = if lead.is_empty() { "." } else { &lead };
    let found = workspace::expanded(within).and_then(|at| std::fs::read_dir(at).ok());
    let mut found: Vec<String> = found
        .into_iter()
        .flatten()
        .flatten()
        .filter(|one| one.path().is_dir())
        .map(|one| one.file_name().to_string_lossy().into_owned())
        .filter(|one| one.starts_with(name) && (name.starts_with('.') || !one.starts_with('.')))
        .collect();
    found.sort_unstable();
    found.truncate(MOST);
    found.iter().map(|one| format!("{lead}{one}/")).collect()
}

async fn list(ask: Ask) -> RpcResult {
    let (env, at) = (ask.text("env"), ask.text("at"));
    if !env.is_empty()
        && let Some(said) = listed_there(&ask, env, at).await?
    {
        return Ok(said);
    }
    aside(move || listed(&ask)).await?
}

/// What is in one directory of this machine.
fn listed(ask: &Ask) -> RpcResult {
    let at = ask.text("at");
    let home = std::env::home_dir().unwrap_or_default();
    let said = if at.is_empty() { "~" } else { at };
    let cannot = |why: &str| RpcError::not_found(format!("{said} cannot be read: {why}"));
    let whole =
        workspace::expanded(said).ok_or_else(|| cannot("Could not determine home directory."))?;
    let whole = PathBuf::from(workspace::resolved(&home.join(whole)));
    let found = std::fs::read_dir(&whole).map_err(|why| match why.raw_os_error() {
        Some(of) => cannot(nix::errno::Errno::from_raw(of).desc()),
        None => cannot(&why.to_string()),
    })?;
    let found = found.flatten().map(|one| {
        let name = one.file_name().to_string_lossy().into_owned();
        (name, one.path().is_dir())
    });
    let up = whole.parent().map(|up| spelled(up, &home));
    let shown = spelled(&whole, &home);
    Ok(shows(
        ask,
        &shown,
        &whole,
        &up.unwrap_or_default(),
        found.collect(),
    ))
}

/// What is in one directory of the machine an `-e` names; None where it is this one's. Whatever
/// keeps it from being listed is a 404, the one refusal the contract states.
async fn listed_there(ask: &Ask, env: &str, at: &str) -> Result<Option<Value>, RpcError> {
    let said = if at.is_empty() { "~" } else { at };
    let spec = format!("{env}/{}", said.trim_start_matches('/'));
    let there = parse_env_spec(&spec).map_err(|why| RpcError::not_found(why.message))?;
    let drivers = drivers(ask);
    if !drivers.contains(&there.driver) {
        let (said, drivers) = (
            quoted(&format!("workspace={spec}")),
            Vec::from_iter(drivers).join(", "),
        );
        let why = format!(
            "-e {said}: {} is not a driver; one of {drivers}",
            quoted(&there.driver)
        );
        return Err(RpcError::not_found(why));
    }
    if there.driver != "ssh" {
        if there.machine.is_none() && there.address.is_none() {
            // Itself, or a container here, which is handed a directory of this machine.
            return Ok(None);
        }
        let why = format!("The directories of {env} cannot be listed from here; write the path.");
        return Err(RpcError::not_found(why));
    }
    let failed = |why: Failure| match (why.code, why.kind.as_str()) {
        (Some(code), _) if code < 0 => RpcError::new(code, why.message),
        (_, "EnvFileNotFound") => {
            RpcError::not_found(format!("{said} cannot be read: {}", why.message))
        }
        _ => RpcError::not_found(why.message),
    };
    let there = LocalEnvs.open(&spec).await.map_err(failed)?;
    let found = there.list(".").await;
    let whole = PathBuf::from(there.workdir());
    there.close().await;
    let found = found.map_err(failed)?.into_iter().map(|one| {
        let directory = matches!(one.kind, EntryKind::Dir | EntryKind::Link);
        (one.name, directory)
    });
    let up = whole.parent().map(|up| up.to_string_lossy());
    let shown = whole.to_string_lossy();
    Ok(Some(shows(
        ask,
        &shown,
        &whole,
        &up.unwrap_or_default(),
        found.collect(),
    )))
}

/// Every driver of environments there is.
fn drivers(ask: &Ask) -> BTreeSet<String> {
    let found = discover_plugins(&ask.app.places, Kind::Env).into_keys();
    let named = DRIVERS.iter().map(|one| (*one).to_owned());
    found.chain(named).chain(["local".to_owned()]).collect()
}

/// One directory as it is answered: its directories first, each by name.
fn shows(ask: &Ask, at: &str, whole: &Path, up: &str, mut found: Vec<(String, bool)>) -> Value {
    let (files, hidden) = (ask.flag("files"), ask.flag("hidden"));
    found.retain(|(name, dir)| (files || *dir) && (hidden || !name.starts_with('.')));
    found.sort_by_cached_key(|(name, dir)| (!dir, folded(name), name.clone()));
    let more = found.len().saturating_sub(LISTED);
    found.truncate(LISTED);
    let entry = |(name, dir): (String, bool)| json!({ "name": name, "dir": dir });
    json!({
        "at": at,
        "whole": whole.to_string_lossy(),
        "up": up,
        "entries": found.into_iter().map(entry).collect::<Vec<_>>(),
        "more": more,
    })
}

/// A directory as a person writes it: under the home directory, from `~`.
fn spelled(at: &Path, home: &Path) -> String {
    match at.strip_prefix(home) {
        Ok(rest) if rest.as_os_str().is_empty() => "~".to_owned(),
        Ok(rest) => format!("~/{}", rest.to_string_lossy()),
        Err(_) => at.to_string_lossy().into_owned(),
    }
}

/// A name as Unicode folds its case, which two that differ in it alone share.
fn folded(name: &str) -> String {
    let mut out = String::new();
    for one in name.chars() {
        match one {
            'ı' => out.push(one),
            // Cherokee folds to its capitals.
            '\u{13a0}'..='\u{13fd}' | '\u{ab70}'..='\u{abbf}' => out.extend(one.to_uppercase()),
            _ => out.extend(one.to_uppercase().flat_map(char::to_lowercase)),
        }
    }
    out
}

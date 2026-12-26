//! `harnesses.*`: where each harness of this machine finds its user's skills.

use std::collections::HashSet;
use std::env;
use std::path::{Path, PathBuf};

use futures_util::future::join_all;
use hmz_wire::harness::Profile;
use nix::unistd::{AccessFlags, access};
use serde_json::{Value, json};
use tokio_util::sync::CancellationToken;

use super::{Ask, DaemonApp};
use crate::catalog::offloaded;
use crate::lifecycle::logs;
use crate::plugins::drivers::Drivers;
use crate::plugins::finding::{Driver, drivers};
use crate::plugins::{Kind, python};
use crate::rpc::{RpcError, RpcResult};
use crate::store::settings::read_settings_json;

methods! {
    "harnesses.skills" => skills,
}

/// What a glob of a profile ends with where it is of a folder of skills, one folder to a skill.
const CARDS: &str = "/*/SKILL.md";
/// Where installers leave a CLI that `PATH` does not name.
const INSTALLED_AT: [&str; 5] = [
    "~/.local/bin",
    "/usr/local/bin",
    "/opt/homebrew/bin",
    "/usr/bin",
    "/bin",
];

async fn skills(ask: Ask) -> RpcResult {
    let app = &ask.app;
    let (profiles, claimed) = profiled(app, &ask.cancelled).await?;
    let settings = app.places.settings_toml();
    let more = offloaded(&ask.cancelled, move || {
        let settled = read_settings_json(&settings).unwrap_or_default();
        Ok(added(&settled))
    });
    let more = more.await.map_err(RpcError::internal)?;
    let said = |name: &str, aliases: &[String], folders: Vec<String>| {
        json!({
            "harness": name,
            "aliases": aliases,
            "installed": is_installed(name),
            "folders": folders,
        })
    };
    let mut all: Vec<Value> = Vec::new();
    for one in &profiles {
        all.push(said(&one.name, &one.aliases, folders(one)));
    }
    // One added under a name a driver answers to, though it will not load, is that driver's.
    for name in more.iter().filter(|name| !claimed.contains(*name)) {
        all.push(said(name, std::slice::from_ref(name), Vec::new()));
    }
    Ok(json!({ "harnesses": all }))
}

/// What each harness that can be used is, as the package it is driven by says, in the order they
/// are offered; and every name one of those packages answers to.
pub async fn profiled(
    app: &DaemonApp,
    cancelled: &CancellationToken,
) -> Result<(Vec<Profile>, HashSet<String>), RpcError> {
    let places = app.places.clone();
    let looks = offloaded(cancelled, move || {
        Ok((drivers(&places, Kind::Harness), python()))
    });
    let (found, python) = looks.await.map_err(RpcError::internal)?;
    let pool = app.part::<Drivers>();
    let ids = found.drivers.iter().map(Driver::id);
    let driven = join_all(ids.map(|id| pool.driven(&app.places, &found, id, &python))).await;
    let mut driven: Vec<_> = driven.into_iter().flatten().collect();
    driven.sort_by_key(|(one, _)| (one.plugin.manifest.order(), one.id()));
    let mut claimed: HashSet<String> = HashSet::new();
    let mut profiles = Vec::new();
    for (one, said) in driven {
        let names = one.plugin.manifest.names().into_iter();
        claimed.extend(names.map(str::to_owned));
        if let Ok(info) = said {
            claimed.extend(info.profile.aliases.iter().cloned());
            profiles.push(info.profile);
        }
    }
    Ok((profiles, claimed))
}

/// Every CLI somebody added to the settings, by name. An entry that is not one is passed over, and
/// said in the log.
pub fn added(settled: &Value) -> Vec<String> {
    let all = settled["clis"].as_object().into_iter().flatten();
    let good = all.filter(|(name, entry)| match fault(entry) {
        None => true,
        Some(why) => {
            logs(format_args!("clis.{name} in settings.toml: {why}; ignored"));
            false
        }
    });
    good.map(|(name, _)| name.clone()).collect()
}

/// What is wrong with an added CLI: a command as a list, or a table with one.
fn fault(entry: &Value) -> Option<String> {
    let command = match entry {
        Value::Array(_) => entry,
        Value::Object(said) => {
            let known = ["command", "hosts", "state"];
            if let Some(name) = said.keys().find(|name| !known.contains(&name.as_str())) {
                return Some(format!(
                    "unknown key '{name}'; expected command, hosts and state"
                ));
            }
            let lists = ["hosts", "state"].into_iter();
            let mut wrong = lists.filter(|name| said.get(*name).is_some_and(|one| !one.is_array()));
            if let Some(name) = wrong.next() {
                return Some(format!("{name} must be a list"));
            }
            &entry["command"]
        }
        _ => {
            let why = "expected a command as a list, such as [my-agent, --acp], or a mapping";
            return Some(why.to_owned());
        }
    };
    match command {
        Value::String(_) => Some("command must be a list".to_owned()),
        Value::Array(argv) if !argv.is_empty() => None,
        _ => Some("command must be a non-empty list".to_owned()),
    }
}

fn home() -> PathBuf {
    env::home_dir().unwrap_or_default()
}

/// The user-level folders a harness finds skills in: those of its home, then those of the
/// configuration directory, then those harnesses share.
fn folders(one: &Profile) -> Vec<String> {
    let moved = env::var_os("XDG_CONFIG_HOME").filter(|one| !one.is_empty());
    let configured = moved.map_or_else(|| home().join(".config"), PathBuf::from);
    let theirs = [
        (directory(one), &one.skills),
        (configured, &one.config),
        (home(), &one.shared),
    ];
    let mut all = Vec::new();
    for (root, globs) in theirs {
        let globs = globs.iter().flatten();
        let within = globs.filter_map(|glob| glob.strip_suffix(CARDS));
        all.extend(within.map(|glob| root.join(glob).to_string_lossy().into_owned()));
    }
    all
}

/// Where a harness keeps its state, wherever its own variable moved that.
fn directory(one: &Profile) -> PathBuf {
    let moved = Some(&one.home_var).filter(|name| !name.is_empty());
    let moved = moved.and_then(env::var_os).filter(|at| !at.is_empty());
    let within = one.home_in.as_deref().unwrap_or("");
    match moved.map(PathBuf::from) {
        // One of Humanize's own follows the XDG specification: a relative one is ignored.
        Some(at) if at.is_absolute() || !within.starts_with("hmz/") => at.join(within),
        _ => home().join(&one.home_dir),
    }
}

/// Whether the program of a harness is on this machine: on `PATH`, or where an installer puts it.
pub fn is_installed(name: &str) -> bool {
    let runs = |at: &Path| at.is_file() && access(at, AccessFlags::X_OK).is_ok();
    if name.contains('/') {
        return runs(Path::new(name));
    }
    let path = env::var_os("PATH").unwrap_or_default();
    let known = INSTALLED_AT.iter().map(|at| match at.strip_prefix("~/") {
        Some(rest) => home().join(rest),
        None => PathBuf::from(at),
    });
    env::split_paths(&path)
        .chain(known)
        .any(|at| runs(&at.join(name)))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn what_is_no_added_cli_is_passed_over() {
        let settled = json!({ "clis": {
            "listed": ["x", "--acp"],
            "table": { "command": ["x"], "hosts": ["h.test"], "state": [] },
            "word": "x --acp",
            "empty": [],
            "none": {},
            "said": { "command": "x" },
            "odd": { "command": ["x"], "host": [] },
            "hosts": { "command": ["x"], "hosts": "h.test" },
        }});
        assert_eq!(added(&settled), ["listed", "table"]);
        assert!(added(&json!({ "clis": [] })).is_empty());
        assert!(added(&json!({})).is_empty());
    }
}

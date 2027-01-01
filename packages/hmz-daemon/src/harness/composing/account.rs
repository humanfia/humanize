//! Whom a CLI is signed in as: the variables it is told that by, and the files that answer its own.

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

use super::Environment;
use super::paths::{real, text};
use crate::accounts::profile::{credentials, hushes};
use crate::wire::Fault;
use crate::wire::harness::{Account, ErrorKind, Profile};

/// The environment a program begins with: this process's own, as an account has it, and then as
/// its placement does. None of what else this harness is signed in by is left of the first.
pub fn environment(
    own: Environment,
    profile: &Profile,
    account: Option<&Account>,
    placed: &BTreeMap<String, Option<String>>,
) -> Environment {
    let mut env = own;
    if let Some(account) = account {
        let given = account.env.clone().unwrap_or_default();
        let hushed = hushes(profile, &given);
        env.retain(|name, _| !hushed.contains(name));
        env.extend(given);
    }
    for (name, value) in placed {
        match value {
            Some(value) => drop(env.insert(name.clone(), value.clone())),
            None => drop(env.remove(name)),
        }
    }
    env
}

/// The paths of the user's credentials, each with the account's own that answers it: by the name
/// it has, and by where that leads, which is what a program that settles a path first opens.
pub fn swaps(profile: &Profile, account: &Account) -> Result<Vec<(String, String)>, Fault> {
    let Some(directory) = account.directory.as_ref().map(Path::new) else {
        return Ok(Vec::new());
    };
    let mut held = Vec::new();
    for (from, kept) in credentials(profile) {
        let instead = text(&directory.join(kept))?;
        let settled = Some(real(&from)).filter(|one| *one != from);
        for from in [Some(from), settled].into_iter().flatten() {
            held.push((text(&from)?, instead.clone()));
        }
    }
    Ok(held)
}

/// Whether there is a file at a path or anywhere beneath it, no link followed.
fn holds_files(at: &Path) -> bool {
    let Ok(seen) = at.symlink_metadata() else {
        return false;
    };
    if seen.is_dir() {
        let within = at.read_dir().into_iter().flatten().flatten();
        return within.map(|one| one.path()).any(|one| holds_files(&one));
    }
    at.is_file()
}

/// The directories of an account that a CLI on another machine is given, each by the variable that
/// moves the CLI's own to it: nothing answers a path there. Refused where the account is in a file
/// that no variable moves.
pub fn projects(profile: &Profile, account: &Account) -> Result<Vec<(String, String)>, Fault> {
    let Some(root) = account.directory.as_ref().map(PathBuf::from) else {
        return Ok(Vec::new());
    };
    let is_within = profile.home_in.as_ref().is_some_and(|one| !one.is_empty());
    let moves = |under: &str| match under {
        // One that names a directory the CLI's is in would have it all a level out of place.
        "home" if !is_within => profile.home_var.as_str(),
        "config" => "XDG_CONFIG_HOME",
        // What moves the user's home moves all of a machine with it.
        _ => "",
    };
    let filled = ["home", "config", "user"].map(|one| (one, root.join(one)));
    let filled = filled.into_iter().filter(|(_, at)| holds_files(at));
    let (held, left): (Vec<_>, Vec<_>) = filled.partition(|(one, _)| !moves(one).is_empty());
    let is_moved = held.iter().any(|(one, _)| *one == "home");
    let outside = profile.outside.iter().flatten();
    // In a home that is moved, these are in that home.
    let inside: Vec<_> = outside
        .filter(|_| is_moved)
        .map(|(_, at)| format!("user/{at}"))
        .collect();
    let mut lost: Vec<PathBuf> = Vec::new();
    for (_, name) in credentials(profile) {
        let under = name.split('/').next().unwrap_or_default();
        let at = root.join(&name);
        if moves(under).is_empty() && !inside.contains(&name) && holds_files(&at) {
            lost.push(at);
        }
    }
    if lost.is_empty() && held.is_empty() {
        lost.extend(left.into_iter().map(|(_, at)| at));
    }
    let is_told = account.env.as_ref().is_some_and(|one| !one.is_empty());
    if !is_told && !lost.is_empty() {
        let lost: Vec<_> = lost.iter().map(|one| one.to_string_lossy()).collect();
        let why = format!(
            "{}: not started on another machine under the {} account: Humanize does not carry {} \
             to that machine; the runtimes guide says when an account made with the `key` sign-in \
             method can be used instead",
            profile.name,
            account.name,
            lost.join(", ")
        );
        return Err(ErrorKind::UnsupportedOperation.fault(why));
    }
    let held = held.into_iter();
    held.map(|(one, at)| Ok((moves(one).to_owned(), text(&at)?)))
        .collect()
}

#[cfg(test)]
mod tests {
    use serde_json::json;

    use super::*;

    /// REQ-DAEMON-102: out of this process's own environment an account leaves none of the other
    /// variables its harness is signed in by; no account leaves all of them.
    #[test]
    fn req_daemon_102_an_account_has_its_own_variables_alone() {
        let profile = json!({
            "name": "x", "aliases": ["x"], "home_var": "X_HOME", "home_dir": ".x", "logs": [],
            "efforts": [], "ambient": ["X_AMBIENT"],
            "ways": [
                {"name": "key", "about": "", "asks": [{"env": "X_KEY", "about": ""}]},
                {"name": "token", "about": "", "asks": [{"env": "X_TOKEN", "about": ""}]},
            ],
        });
        let profile: Profile = serde_json::from_value(profile).unwrap();
        let own = [
            ("X_KEY", "a"),
            ("X_TOKEN", "b"),
            ("X_AMBIENT", "c"),
            ("PATH", "d"),
        ];
        let own = own.map(|(name, value)| (name.to_owned(), value.to_owned()));
        let own: Environment = own.into_iter().collect();
        let account = json!({"name": "a", "cli": "x", "env": {"X_TOKEN": "t"}});
        let account: Account = serde_json::from_value(account).unwrap();
        let env = environment(own.clone(), &profile, Some(&account), &BTreeMap::new());
        let env: Vec<_> = env.iter().map(|(one, value)| (&**one, &**value)).collect();
        assert_eq!(env, [("PATH", "d"), ("X_TOKEN", "t")]);
        assert_eq!(
            environment(own.clone(), &profile, None, &BTreeMap::new()),
            own
        );
    }

    /// The file that a CLI keeps of its sign-in beside its home, as Claude Code its
    /// `~/.claude.json`, goes to another machine inside a home of the account, or not at all: with
    /// no home of it to be in, nothing is started there. A lock left beside it is no sign-in.
    #[test]
    fn what_of_an_account_is_beside_a_home_goes_elsewhere_only_in_one() {
        let profile = json!({
            "name": "claude", "aliases": ["claude"], "logs": [], "efforts": [],
            "home_var": "CLAUDE_CONFIG_DIR", "home_dir": ".claude",
            "creds": [".credentials.json", ".claude.json", "~/.claude.json", "config/anthropic"],
            "outside": [[".claude.json", ".claude.json"]],
        });
        let profile: Profile = serde_json::from_value(profile).unwrap();
        let outside = ["user/.claude.json", "user/.claude.json.lock"];
        for (beside, is_carried) in [
            ("home/.credentials.json", true),
            ("config/anthropic/token.json", false),
        ] {
            let root = tempfile::tempdir().unwrap();
            for name in outside.iter().chain([&beside]) {
                let at = root.path().join(name);
                std::fs::create_dir_all(at.parent().unwrap()).unwrap();
                std::fs::write(at, "{}").unwrap();
            }
            let account = json!({"name": "a", "cli": "claude", "directory": root.path()});
            let account: Account = serde_json::from_value(account).unwrap();
            let carried = projects(&profile, &account);
            let at = |name: &str| root.path().join(name).to_str().unwrap().to_owned();
            if is_carried {
                let home = ("CLAUDE_CONFIG_DIR".to_owned(), at("home"));
                assert_eq!(carried.unwrap(), [home]);
            } else {
                let why = carried.unwrap_err();
                assert_eq!(why.kind(), ErrorKind::UnsupportedOperation.as_str());
                let why = why.message;
                assert!(
                    why.contains(&format!("{} to that", at(outside[0]))),
                    "{why}"
                );
            }
        }
    }

    /// One whose sign-in is in two directories that a variable moves each goes there by both.
    #[test]
    fn an_account_goes_elsewhere_by_every_variable_that_moves_what_it_holds() {
        let profile = json!({
            "name": "cursor-agent", "aliases": ["cursor-agent"], "logs": [], "efforts": [],
            "home_var": "CURSOR_CONFIG_DIR", "home_dir": ".cursor",
            "creds": ["cli-config.json", "config/cursor/auth.json", "~/.cursor/auth.json"],
        });
        let profile: Profile = serde_json::from_value(profile).unwrap();
        let root = tempfile::tempdir().unwrap();
        for name in ["home/cli-config.json", "config/cursor/auth.json"] {
            let at = root.path().join(name);
            std::fs::create_dir_all(at.parent().unwrap()).unwrap();
            std::fs::write(at, "{}").unwrap();
        }
        let account = json!({"name": "a", "cli": "cursor-agent", "directory": root.path()});
        let account: Account = serde_json::from_value(account).unwrap();
        let at = |name: &str| root.path().join(name).to_str().unwrap().to_owned();
        let mut carried = projects(&profile, &account).unwrap();
        carried.sort();
        let moved = [
            ("CURSOR_CONFIG_DIR".to_owned(), at("home")),
            ("XDG_CONFIG_HOME".to_owned(), at("config")),
        ];
        assert_eq!(carried, moved);
    }

    /// Nor is it started where no file of the account that is there is known to sign it in and none
    /// can be carried: it would be as whoever that machine is signed in as.
    #[test]
    fn an_account_nothing_of_which_can_be_carried_is_refused() {
        let profile = json!({
            "name": "opencode", "aliases": ["opencode"], "logs": [], "efforts": [],
            "home_var": "XDG_DATA_HOME", "home_in": "opencode",
            "home_dir": ".local/share/opencode", "creds": ["auth.json"],
        });
        let profile: Profile = serde_json::from_value(profile).unwrap();
        let root = tempfile::tempdir().unwrap();
        let home = root.path().join("home");
        std::fs::create_dir(&home).unwrap();
        let account = json!({"name": "a", "cli": "opencode", "directory": root.path()});
        let account: Account = serde_json::from_value(account).unwrap();
        // Of one that holds nothing there is nothing to carry.
        assert_eq!(projects(&profile, &account).unwrap(), []);
        std::fs::write(home.join("auth.json.lock"), "").unwrap();
        let why = projects(&profile, &account).unwrap_err();
        assert_eq!(why.kind(), ErrorKind::UnsupportedOperation.as_str());
        let named = format!("{} to that", home.to_str().unwrap());
        assert!(why.message.contains(&named), "{}", why.message);
    }
}

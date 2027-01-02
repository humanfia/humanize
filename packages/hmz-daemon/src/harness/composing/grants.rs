//! What of an account's own files a fenced program may read and write.

use std::collections::BTreeSet;
use std::io::Read;
use std::os::unix::fs::OpenOptionsExt;
use std::path::{Path, PathBuf};
use std::sync::LazyLock;

use regex::bytes::Regex;
use serde_json::Value;

use super::paths::text;
use crate::accounts::profile::{credentials, linked};
use crate::wire::Fault;
use crate::wire::harness::{Account, ErrorKind, Profile};

/// What a sign-in that renews itself holds, in each spelling these CLIs write one in, and what a
/// key, an address or the settings of a CLI never do.
static RENEWS: LazyLock<Option<Regex>> =
    LazyLock::new(|| Regex::new(r#"(?i)refresh[_-]?token|["']refresh["']\s*:"#).ok());
/// How much of a file is read to tell. A longer one is no sign-in.
const MOST: u64 = 1 << 20;

fn held(at: &Path) -> Vec<u8> {
    let mut opening = std::fs::OpenOptions::new();
    let opened = opening.read(true).custom_flags(libc::O_NONBLOCK).open(at);
    let mut held = Vec::new();
    // One that cannot be read holds nothing that is known, and is only to be read.
    let read = opened.and_then(|file| file.take(MOST).read_to_end(&mut held));
    read.map(|_| held).unwrap_or_default()
}

fn renews(at: &Path) -> bool {
    // Were there nothing to tell by, it would only be read.
    RENEWS.as_ref().is_some_and(|one| one.is_match(&held(at)))
}

fn document(at: &Path) -> Value {
    serde_json::from_slice(&held(at)).unwrap_or_default()
}

/// Refuses an account whose sign-in is, or is in, a link, which an earlier turn may have left:
/// whoever is started with it would be signed in as another.
pub fn straight(
    account: &Account,
    profile: &Profile,
    accounts: Option<&Path>,
) -> Result<(), Fault> {
    let root = account.directory.as_ref().map(Path::new);
    match root.and_then(|root| linked(profile, root, accounts)) {
        None => Ok(()),
        Some(at) => {
            let why = format!(
                "the {} account of {} cannot be used: {} is or is in a link",
                account.name,
                profile.name,
                at.display()
            );
            Err(ErrorKind::HarnessSandboxed.fault(why))
        }
    }
}

/// The files an account answers its CLI's credentials with, and what is beside one that a CLI
/// replaces: those that may be read, and those that may be written.
///
/// A sign-in is renewed by a file put in its place, which takes writing the directory it is in;
/// and a lock is a directory made beside what it locks. All else is only read. `accounts` is where
/// Humanize keeps those saved.
pub fn of(
    account: &Account,
    profile: &Profile,
    accounts: &Path,
) -> Result<(Vec<String>, Vec<String>), Fault> {
    let Some(root) = account.directory.as_ref().map(PathBuf::from) else {
        return Ok(Default::default());
    };
    straight(account, profile, Some(accounts))?;
    let rewrites = profile.rewrites.iter().flatten();
    let rewrites = rewrites.map(|one| root.join("home").join(one));
    let outside = profile.outside.iter().flatten();
    let outside = outside.map(|(_, at)| root.join("user").join(at));
    let copied: BTreeSet<_> = rewrites.chain(outside).collect();

    let mut all: Vec<PathBuf> = Vec::new();
    for (_, one) in credentials(profile) {
        let at = root.join(one);
        if !all.contains(&at) {
            all.push(at);
        }
    }
    let grok = root.join("home/auth.json");
    // A command of the user's renews this one, with no token of its own to tell it by, and what is
    // beside it is that command: which is never to be written.
    let is_external =
        profile.name == "grok" && all.contains(&grok) && document(&grok)["auth_mode"] == "external";
    let (mut reads, mut writes) = (Vec::new(), Vec::new());
    for one in all {
        let beside = one.parent().unwrap_or(&root).to_owned();
        if one.extension().is_some_and(|end| end == "lock") {
            writes.push(beside);
        } else if one.is_dir() {
            writes.push(one);
        } else if !one.is_file() {
            // Nothing to read, nor to renew.
        } else if copied.contains(&one)
            || (profile.name == "cursor-agent" && beside == root.join("home"))
        {
            // Settings, and whose account it is: what signs in is elsewhere.
            reads.push(one);
        } else if matches!(profile.name.as_str(), "opencode" | "mimo") {
            // Written in place, whichever of its providers renews.
            let renews = |said: &Value| said["type"] == "oauth";
            let all = document(&one);
            let is_fixed = one.ends_with("auth.json")
                && !all.as_object().is_some_and(|all| all.values().any(renews));
            if is_fixed { &mut reads } else { &mut writes }.push(one);
        } else if is_external && one == grok {
            writes.push(one);
        } else if renews(&one) {
            writes.push(if is_external { one } else { beside });
        } else {
            reads.push(one);
        }
    }
    // A file named beside the directory it is in would be held in its place, and not replaced.
    let apart = |all: &[PathBuf]| {
        let apart = all.iter().filter(|one| {
            !one.parent()
                .is_some_and(|beside| writes.iter().any(|dir| dir == beside))
        });
        apart.map(|one| text(one)).collect::<Result<Vec<_>, _>>()
    };
    Ok((apart(&reads)?, apart(&writes)?))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn granted(name: &str, held: &str) -> (Vec<String>, Vec<String>) {
        granted_of(name, &[("auth.json", held)])
    }

    /// The same of an account that signs in by more than one file.
    fn granted_of(name: &str, all: &[(&str, &str)]) -> (Vec<String>, Vec<String>) {
        let at = tempfile::tempdir().unwrap();
        let root = at.path().canonicalize().unwrap().join("one");
        std::fs::create_dir_all(root.join("home")).unwrap();
        for (file, held) in all {
            std::fs::write(root.join("home").join(file), held).unwrap();
        }
        let account = Account {
            directory: root.to_str().map(str::to_owned),
            ..Account::default()
        };
        let profile = Profile {
            name: name.to_owned(),
            creds: Some(all.iter().map(|one| one.0.to_owned()).collect()),
            ..Profile::default()
        };
        let (reads, writes) = of(&account, &profile, at.path()).unwrap();
        let root = format!("{}/", root.display());
        let less = |all: Vec<String>| all.iter().map(|one| one.replace(&root, "")).collect();
        (less(reads), less(writes))
    }

    #[test]
    fn what_renews_itself_is_written_and_a_key_is_read() {
        let file = || vec!["home/auth.json".to_owned()];
        let beside = || vec!["home".to_owned()];
        let none = Vec::new;
        for (name, held, expected) in [
            ("codex", r#"{"key": "one"}"#, (file(), none())),
            ("codex", r#"{"refresh_token": "one"}"#, (none(), beside())),
            ("pi", r#"{"a": {"Refresh" : "one"}}"#, (none(), beside())),
            (
                "opencode",
                r#"{"a": {"type": "api", "key": "refresh_token"}}"#,
                (file(), none()),
            ),
            ("opencode", r#"{"a": {"type": "oauth"}}"#, (none(), file())),
            ("grok", r#"{"auth_mode": "external"}"#, (none(), file())),
            (
                "cursor-agent",
                r#"{"refreshToken": "one"}"#,
                (file(), none()),
            ),
        ] {
            assert_eq!(granted(name, held), expected, "{name} {held}");
        }
        // Whatever the file is written in.
        let file = "credentials.toml";
        for (held, expected) in [
            (
                "api_key = \"one\"\n",
                (vec![format!("home/{file}")], none()),
            ),
            ("refresh_token = \"one\"\n", (none(), beside())),
        ] {
            assert_eq!(granted_of("devin", &[(file, held)]), expected, "{held}");
        }
    }

    /// Where a CLI writes its sign-ins in place, or has a command of the user's beside them, the
    /// files that renew are let be written, and never the directory they are in.
    #[test]
    fn a_directory_is_not_written_for_a_file_that_is_written_in_place() {
        let (auth, mcp) = ("home/auth.json", "home/mcp-auth.json");
        let key = r#"{"a": {"type": "api", "key": "one"}}"#;
        let renews = r#"{"a": {"type": "oauth", "refresh": "one"}}"#;
        for name in ["opencode", "mimo"] {
            for (held, reads, writes) in [
                (key, vec![auth], vec![mcp]),
                (renews, vec![], vec![auth, mcp]),
            ] {
                let all = [("auth.json", held), ("mcp-auth.json", "{}")];
                let granted = granted_of(name, &all);
                let want = [reads, writes].map(|all| all.iter().map(|one| (*one).into()).collect());
                let want: [Vec<String>; 2] = want;
                assert_eq!([granted.0, granted.1], want, "{name} {held}");
            }
        }
        let all = [
            ("auth.json", r#"{"auth_mode": "external"}"#),
            ("mcp_credentials.json", r#"{"refresh_token": "one"}"#),
        ];
        let (reads, writes) = granted_of("grok", &all);
        assert!(reads.is_empty(), "{reads:?}");
        assert_eq!(writes, [auth, "home/mcp_credentials.json"]);
    }

    #[test]
    fn a_link_in_place_of_a_sign_in_is_refused() {
        let at = tempfile::tempdir().unwrap();
        let root = at.path().join("one");
        std::fs::create_dir_all(root.join("home")).unwrap();
        std::fs::write(at.path().join("other"), "{}").unwrap();
        std::os::unix::fs::symlink(at.path().join("other"), root.join("home/auth.json")).unwrap();
        let account = Account {
            directory: root.to_str().map(str::to_owned),
            ..Account::default()
        };
        let profile = Profile {
            creds: Some(vec!["auth.json".to_owned()]),
            ..Profile::default()
        };
        assert!(of(&account, &profile, at.path()).is_err());
    }
}

//! MiniMax Code's mergers: its runtime state made the virtual home's own, and the flow's
//! callbacks in the home's copy of `mcp.json`. Ports of
//! `hmz.harnessdrivers.builtin.mcode.mcode_driver.mcode_agent._unlinked` and `_plugged`.

use std::fs;
use std::io;
use std::os::unix::fs::symlink;
use std::path::{Path, PathBuf};

use base64::Engine as _;
use base64::engine::general_purpose::URL_SAFE_NO_PAD;
use serde_json::{Map, Value};

use super::pyjson::{self, Layout};
use super::{May, refused, said_field};
use crate::cog::homes::paths::copied;
use crate::cog::homes::realpath;

/// `mcode._COMMAND`, which its refusals start with.
const COMMAND: &str = "mcode";

/// `mcode._SERVERS`: the file in its data directory the MCP servers a person adds are read out
/// of.
const SERVERS: &str = "mcp.json";

/// `mcode._STATE`: where under its data directory its runtime keeps what it writes as it runs.
const STATE: &str = "v2";

/// `mcode._MIGRATED` and `mcode._SESSIONS`: what it writes along a path no link may be on.
const MIGRATED: &str = "migration";
const SESSIONS: &str = "sessions";

/// `mcode._DATABASES`: what it reaches only through its database, made where the link leads.
const DATABASES: &str = "sqlite";

/// `mcode._LOCKS`: its migration lock and the one taken to reclaim it, never copied in.
const LOCKS: [&str; 2] = ["migration.lock", "migration.lock.reclaim"];

/// `mcode._folder(ident)`: what the directory of a session is named after.
fn folder(ident: &str) -> String {
    format!("session_{}", URL_SAFE_NO_PAD.encode(ident.as_bytes()))
}

/// `mcode._subdirectories(at)`: the directories directly in `at`, by name: each a directory
/// there, never a link to one.
fn subdirectories(at: &Path) -> io::Result<Vec<PathBuf>> {
    let mut found = Vec::new();
    for entry in fs::read_dir(at)? {
        let path = entry?.path();
        if is_directory(&path) {
            found.push(path);
        }
    }
    found.sort();
    Ok(found)
}

/// `at.is_dir(follow_symlinks=False)`: a directory, not a link to one.
fn is_directory(at: &Path) -> bool {
    fs::symlink_metadata(at).is_ok_and(|one| one.is_dir())
}

/// Every entry directly in `at`, by name.
fn entries(at: &Path) -> io::Result<Vec<PathBuf>> {
    let mut found = fs::read_dir(at)?
        .map(|entry| entry.map(|one| one.path()))
        .collect::<io::Result<Vec<_>>>()?;
    found.sort();
    Ok(found)
}

fn name(at: &Path) -> &std::ffi::OsStr {
    at.file_name().unwrap_or_default()
}

/// `_unlinked(home, given, readable, writable)`: `v2` made a directory of the home's own where
/// it is a link -- its database linked, its migrations copied in without their locks, its
/// sessions a directory a day with every session linked but `given["session"]`'s, which is
/// copied in. As the agent may read and write, outside its fence: only where it may read where
/// the link leads; what is copied in, through no link and only what it may read ([`copied`]);
/// the directories a day only where each is one, not a link; and the directory of databases,
/// where nothing is there yet, made where the link leads only where it may write, through no
/// link.
///
/// Returns `v2`, whose files are still the user's, where it was a link; nothing otherwise.
///
/// # Errors
///
/// [`refused`] -- Python's `Unrecoverable` -- where the agent may not read where the link leads
/// or a directory to be copied in, the directory of databases is not there and may not be made,
/// or anything else stopped it.
pub fn unlinked(home: &Path, given: &Value, may: &May<'_>) -> io::Result<Vec<String>> {
    let state = home.join(STATE);
    if !fs::symlink_metadata(&state).is_ok_and(|one| one.file_type().is_symlink()) {
        return Ok(Vec::new());
    }
    let theirs = realpath(&state);
    taken_in(&state, &theirs, given, may).map_err(|error| {
        refused(format!(
            "{COMMAND}: the state its home links to cannot be taken in as the agent may read \
             and write it ({error})"
        ))
    })?;
    Ok(vec![STATE.to_owned()])
}

/// What [`unlinked`] does once `state`, the home's `v2`, is a link to `theirs`.
fn taken_in(state: &Path, theirs: &Path, given: &Value, may: &May<'_>) -> io::Result<()> {
    if !may.reads(theirs) {
        return Err(io::Error::new(
            io::ErrorKind::PermissionDenied,
            format!("the agent may not read {}", theirs.display()),
        ));
    }
    let databases = theirs.join(DATABASES);
    if fs::symlink_metadata(&databases).is_err_and(|error| error.kind() == io::ErrorKind::NotFound)
    {
        let made = databases.to_string_lossy().into_owned();
        if !(may.writable)(&made) {
            return Err(io::Error::new(
                io::ErrorKind::PermissionDenied,
                format!("the agent may not make {made}"),
            ));
        }
        crate::beneath::unlinked(&databases, &|at, _| at == made && (may.writable)(at))?;
    }
    fs::remove_file(state)?;
    fs::create_dir(state)?;
    for entry in entries(theirs)? {
        let named = name(&entry);
        if named != MIGRATED && named != SESSIONS {
            symlink(&entry, state.join(named))?;
        }
    }
    if theirs.join(MIGRATED).is_dir() {
        copied(
            &realpath(&theirs.join(MIGRATED)),
            &state.join(MIGRATED),
            may.readable,
        )?;
        for lock in LOCKS {
            match fs::remove_file(state.join(MIGRATED).join(lock)) {
                Err(error) if error.kind() != io::ErrorKind::NotFound => return Err(error),
                _ => {}
            }
        }
    }
    let kept = theirs.join(SESSIONS);
    // `given.get("session")`, truthy: a session carried on.
    let carried = match given.get("session") {
        Some(Value::String(one)) if !one.is_empty() => Some(format!("-{}", folder(one))),
        _ => None,
    };
    if !is_directory(&kept) {
        return Ok(());
    }
    // Only those the agent may read are gone through, each a directory and no link.
    let within = |at: &Path| -> io::Result<Vec<PathBuf>> {
        let mut found = subdirectories(at)?;
        found.retain(|one| may.reads(one));
        Ok(found)
    };
    for year in within(&kept)? {
        for month in within(&year)? {
            for day in within(&month)? {
                let into = state
                    .join(SESSIONS)
                    .join(name(&year))
                    .join(name(&month))
                    .join(name(&day));
                fs::create_dir_all(&into)?;
                for one in entries(&day)? {
                    let named = name(&one);
                    let theirs_carried = carried
                        .as_deref()
                        .is_some_and(|suffix| named.to_string_lossy().ends_with(suffix));
                    if theirs_carried {
                        copied(&realpath(&one), &into.join(named), may.readable)?;
                    } else {
                        symlink(&one, into.join(named))?;
                    }
                }
            }
        }
    }
    Ok(())
}

/// `_plugged(home, given)`: `given["servers"]` merged over the `mcpServers` of the home's copy
/// of the user's `mcp.json`, refusing a file that is not a JSON object with an object of them.
pub fn plugged(home: &Path, given: &Value, may: &May<'_>) -> io::Result<()> {
    let at = home.join(SERVERS);
    let raw: Value = match may.read(&at) {
        Ok(bytes) => {
            let text = String::from_utf8(bytes).map_err(|error| unread(&error))?;
            serde_json::from_str(&text).map_err(|error| unread(&error))?
        }
        Err(error) if error.kind() == io::ErrorKind::NotFound => Value::Object(Map::new()),
        Err(error) => return Err(unread(&error)),
    };
    let shapeless = || {
        refused(format!(
            "{COMMAND}: the user's {SERVERS} is not a JSON object with an object of \
             mcpServers, so the flow's own tools cannot be added to a copy of it"
        ))
    };
    let Value::Object(mut held) = raw else {
        return Err(shapeless());
    };
    // `held.get("mcpServers") or {}`: anything falsy is none at all.
    let theirs = match held.get("mcpServers") {
        None => Map::new(),
        Some(one) if !pyjson::truthy(one) => Map::new(),
        Some(Value::Object(one)) => one.clone(),
        Some(_) => return Err(shapeless()),
    };
    let servers = said_field(given, "servers")?
        .as_object()
        .ok_or_else(|| refused(format!("{COMMAND}: the servers to add are not an object")))?;
    let mut merged = theirs;
    for (key, value) in servers {
        merged.insert(key.clone(), value.clone());
    }
    held.insert("mcpServers".into(), Value::Object(merged));
    may.write(&at, pyjson::dumps(&Value::Object(held), Layout::Indent(2)))
}

/// The refusal for a user's file that cannot be read as JSON.
fn unread(error: &dyn std::fmt::Display) -> io::Error {
    refused(format!(
        "{COMMAND}: the user's {SERVERS} cannot be read as JSON ({error}), so the flow's own \
         tools cannot be added to a copy of it"
    ))
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    /// An agent nothing holds.
    const ANY: May<'static> = May {
        readable: &|_| true,
        writable: &|_| true,
    };

    #[test]
    fn a_session_folder_is_named_for_its_id_in_url_safe_base64() {
        assert_eq!(
            folder("mvs_6bc693246484442285199600a57d940c"),
            "session_bXZzXzZiYzY5MzI0NjQ4NDQ0MjI4NTE5OTYwMGE1N2Q5NDBj"
        );
    }

    #[test]
    fn a_home_whose_state_is_its_own_already_is_left_alone() {
        let home = tempfile::tempdir().expect("a directory");
        fs::create_dir(home.path().join(STATE)).expect("v2");
        let kept = unlinked(home.path(), &json!({"session": null}), &ANY).expect("merged");
        assert!(kept.is_empty());
    }

    #[test]
    fn the_state_is_made_a_directory_with_the_carried_session_copied_in() {
        let root = tempfile::tempdir().expect("a directory");
        let theirs = root.path().join("user/v2");
        let carried = format!("00-00-00-000-{}", folder("s1"));
        let day = theirs.join("sessions/2026/12/10");
        fs::create_dir_all(day.join(&carried)).expect("carried");
        fs::write(day.join(&carried).join("messages.jsonl"), "{}\n").expect("written");
        fs::create_dir_all(day.join("00-00-01-000-session_other")).expect("other");
        fs::create_dir_all(theirs.join("migration/manifests")).expect("migration");
        fs::write(theirs.join("migration/migration.lock"), "held").expect("lock");
        fs::create_dir_all(theirs.join("observability")).expect("observability");
        let home = root.path().join("home");
        fs::create_dir(&home).expect("home");
        symlink(&theirs, home.join(STATE)).expect("linked");
        let kept = unlinked(&home, &json!({"session": "s1"}), &ANY).expect("merged");
        assert_eq!(kept, vec![STATE.to_owned()]);
        let state = home.join(STATE);
        let is_link = |at: &Path| {
            fs::symlink_metadata(at)
                .expect("there")
                .file_type()
                .is_symlink()
        };
        assert!(!is_link(&state));
        assert!(theirs.join(DATABASES).is_dir());
        assert!(is_link(&state.join(DATABASES)));
        assert!(is_link(&state.join("observability")));
        assert!(!is_link(&state.join("migration")));
        assert!(state.join("migration/manifests").is_dir());
        assert!(!state.join("migration/migration.lock").exists());
        let mirrored = state.join("sessions/2026/12/10");
        assert!(!is_link(&mirrored.join(&carried)));
        assert_eq!(
            fs::read_to_string(mirrored.join(&carried).join("messages.jsonl")).expect("copied"),
            "{}\n"
        );
        assert!(is_link(&mirrored.join("00-00-01-000-session_other")));
    }

    /// A migration record and the session a turn carries on, each a link an agent made where
    /// its CLI writes its state, to a directory its fence keeps it from: refused, and nothing of
    /// that directory is copied into the home; nor is a day's directory listed through a link.
    #[test]
    fn nothing_is_copied_in_through_a_link_to_what_the_agent_may_not_read() {
        let made = tempfile::tempdir().expect("a directory");
        let root = realpath(made.path());
        let denied = root.join("denied");
        fs::create_dir_all(denied.join("12/10")).expect("denied");
        fs::write(denied.join("key"), "not the agent's").expect("key");
        let off_limits = denied.to_string_lossy().into_owned();
        let readable =
            move |at: &str| at != off_limits && !at.starts_with(&format!("{off_limits}/"));
        let may = May {
            readable: &readable,
            writable: &|_| true,
        };
        let carried = format!("sessions/2026/12/10/00-00-00-000-{}", folder("s1"));
        for (case, linked) in [("migration", "migration"), ("carried", carried.as_str())] {
            let theirs = root.join(case).join("v2");
            fs::create_dir_all(theirs.join("sessions/2026/12/10")).expect("state");
            symlink(&denied, theirs.join(linked)).expect("linked");
            let home = root.join(case).join("home");
            fs::create_dir(&home).expect("home");
            symlink(&theirs, home.join(STATE)).expect("linked");
            let refused = unlinked(&home, &json!({"session": "s1"}), &may).expect_err("refused");
            assert_eq!(refused.kind(), io::ErrorKind::InvalidData, "{case}");
            assert!(
                !home.join(STATE).join(linked).join("key").exists(),
                "{case}"
            );
        }
        // A year that is a link to that directory: never listed, so nothing of it is linked in.
        let theirs = root.join("year/v2");
        fs::create_dir_all(theirs.join("sessions")).expect("state");
        symlink(&denied, theirs.join("sessions/2026")).expect("linked");
        let home = root.join("year/home");
        fs::create_dir(&home).expect("home");
        symlink(&theirs, home.join(STATE)).expect("linked");
        unlinked(&home, &json!({"session": "s1"}), &may).expect("merged");
        assert!(!home.join(STATE).join("sessions/2026").exists());
    }

    #[test]
    fn the_flow_servers_are_merged_over_the_users() {
        let home = tempfile::tempdir().expect("a directory");
        fs::write(
            home.path().join(SERVERS),
            r#"{"mcpServers": {"theirs": {"command": "a"}, "hmz": {"command": "old"}}, "x": 1}"#,
        )
        .expect("written");
        plugged(
            home.path(),
            &json!({"servers": {"hmz": {"command": "new"}}}),
            &ANY,
        )
        .expect("merged");
        let said: Value =
            serde_json::from_str(&fs::read_to_string(home.path().join(SERVERS)).expect("read"))
                .expect("json");
        assert_eq!(
            said,
            json!({"mcpServers": {"theirs": {"command": "a"}, "hmz": {"command": "new"}}, "x": 1})
        );
    }

    #[test]
    fn a_file_that_is_not_an_object_of_servers_is_refused() {
        let home = tempfile::tempdir().expect("a directory");
        fs::write(home.path().join(SERVERS), r#"{"mcpServers": [1]}"#).expect("written");
        let error = plugged(home.path(), &json!({"servers": {}}), &ANY).expect_err("refused");
        assert_eq!(error.kind(), io::ErrorKind::InvalidData);
    }
}

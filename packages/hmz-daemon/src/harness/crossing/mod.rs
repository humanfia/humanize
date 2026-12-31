//! What a project's own settings would have a CLI do on a machine that is not the project's.
//!
//! They can have a CLI run hooks, start MCP servers, ask a helper for a key, load plugins or set
//! its own environment, all of which it does on the machine it runs on. Where that is not the one
//! its work is on, the project's files are looked through first, for what the harness's profile
//! says its CLI reads there, and it is not started where they say any of it.

mod json5;

use std::sync::Arc;

use serde_json::{Map, Value};

use crate::coganchor::anchor::Anchor;
use crate::coganchor::failure::{errno, is_gone};
use crate::envs::paths;
use crate::seam::Failure;
use crate::seam::reach::{Controller, ControllerSession};
use crate::wire::harness::{ErrorKind, Launcher, Placement, Runs, Whither};

/// The largest file of settings that is read. One larger is said to be unreadable.
const LARGEST: usize = 1 << 20;
/// What a file that is not there is answered with.
const ABSENT: [i32; 3] = [libc::ENOENT, libc::ENOTDIR, libc::EISDIR];
/// What the directory of a session is called where nothing but the machine knows its whole path.
const WORKSPACE: &str = "/workspace";

/// Refuses a session whose CLI runs on another machine than its work, where the project has such
/// settings. `harness` is what the CLI is called.
pub(super) async fn crosses(
    controller: Option<&Arc<dyn Controller>>,
    harness: &str,
    launchers: &[Launcher],
    (placement, runs): (&Placement, &Runs),
) -> Result<(), Failure> {
    if runs.whither == Whither::There || launchers.is_empty() {
        return Ok(());
    }
    // A CLI elsewhere, for work here, is as far from it.
    let target = match &placement.anchor {
        Some(anchor) => anchor.target.as_str(),
        None if runs.whither == Whither::Here => return Ok(()),
        None => crate::coganchor::target::LOCAL,
    };
    let failed = |kind: ErrorKind, why: String| Failure::new(kind.as_str(), why);
    let found = async {
        let none = || Failure::refused(503, "There is no coganchor controller to reach it by.");
        let session = controller.ok_or_else(none)?.open().await?;
        let found = found(&session, placement, target, launchers).await;
        session.close();
        found
    };
    let found = found.await.map_err(|why| {
        let why = format!("The settings of the project on {target} could not be looked at: {why}");
        failed(ErrorKind::HarnessDropped, why)
    })?;
    if found.is_empty() {
        return Ok(());
    }
    let found = found.join("; ");
    Err(failed(
        ErrorKind::UnsupportedOperation,
        format!(
            "{harness} runs on a different machine from its work on {target}. These project \
             settings could act on {harness}'s machine ({found}). Run {harness} natively on \
             {target} or remove those settings"
        ),
    ))
}

/// Such settings, each as its file and what it sets: in the directory of the session, and in each
/// above it up to the workspace, which is as far as a CLI looks up for its project's.
async fn found(
    session: &Arc<dyn ControllerSession>,
    placement: &Placement,
    target: &str,
    launchers: &[Launcher],
) -> Result<Vec<String>, Failure> {
    let anchor = placement.anchor.as_ref();
    let workspace = anchor.and_then(|one| one.workspace.clone());
    let there = anchor.and_then(|one| one.remote_path.clone());
    // The path of a `local:` target is the directory that stands in for its machine.
    let stands = target.strip_prefix("local:").map(str::to_owned);
    let is_named = placement.workdir.starts_with('/');
    let own = workspace
        .clone()
        .or_else(|| is_named.then(|| placement.workdir.clone()));
    let named = own
        .clone()
        .map_or_else(|| WORKSPACE.to_owned(), |one| paths::normal(&one));
    let real = there
        .or(stands.filter(|one| !one.is_empty()))
        .or(own)
        .unwrap_or_else(|| placement.workdir.clone());
    let within = paths::relative(&paths::normal(&placement.workdir), &named);
    let within = within.filter(|_| is_named).unwrap_or_default();

    let exports = [(named.as_str(), real.as_str())];
    let anchor = Anchor::open(session, target, &exports, None).await?;
    let mut said = Vec::new();
    let mut at = within.as_str();
    loop {
        let directory = paths::join(&named, at);
        for launcher in launchers {
            let found = held(&anchor, &directory, launcher).await?;
            said.extend(found.into_iter().map(|one| match at {
                "" => one,
                at => format!("{at}/{one}"),
            }));
        }
        if at.is_empty() {
            break;
        }
        at = at.rsplit_once('/').map_or("", |one| one.0);
    }
    anchor.close().await;
    Ok(said)
}

/// What of one launcher is said in one directory. What is there and cannot be read may say
/// anything, and is taken to.
async fn held(
    anchor: &Anchor,
    directory: &str,
    launcher: &Launcher,
) -> Result<Vec<String>, Failure> {
    let path = &launcher.path;
    let at = paths::join(directory, path);
    let keys = launcher.keys.as_deref().unwrap_or_default();
    let read = if path.ends_with('/') {
        anchor
            .list(&at)
            .await
            .map(|all| (!all.is_empty()).then(Vec::new))
    } else {
        read(anchor, &at).await
    };
    let unreadable = || Ok(vec![format!("{path} (unreadable)")]);
    let content = match read {
        Ok(Some(content)) => content,
        Ok(None) => return Ok(Vec::new()),
        Err(why) if is_gone(&why) => return Err(why),
        Err(why) => match errno(&why) {
            Some(errno) if ABSENT.contains(&errno) => return Ok(Vec::new()),
            _ => return unreadable(),
        },
    };
    if keys.is_empty() {
        return Ok(vec![path.clone()]);
    }
    let looked = {
        let (path, keys) = (path.clone(), keys.to_vec());
        // Whoever wrote it may have made it slow to be read.
        tokio::task::spawn_blocking(move || {
            let parsed = parsed(&path, content)?;
            let held = keys.iter().filter(|key| holds(&parsed, key));
            Some(held.map(|key| format!("{path}: {key}")).collect())
        })
    };
    looked.await.ok().flatten().map_or_else(unreadable, Ok)
}

/// A file whole, which one that is too large cannot be.
async fn read(anchor: &Anchor, at: &str) -> Result<Option<Vec<u8>>, Failure> {
    let mut whole = Vec::new();
    loop {
        let from = whole.len() as u64;
        let (some, eof) = anchor.read_some(at, from, LARGEST).await?;
        whole.extend_from_slice(&some);
        if whole.len() > LARGEST {
            return Err(Failure::refused(413, "it is too large"));
        }
        if eof || some.is_empty() {
            return Ok(Some(whole));
        }
    }
}

/// What a file of settings says, read as its kind is; None where it is none of that kind.
fn parsed(path: &str, content: Vec<u8>) -> Option<Value> {
    let text = String::from_utf8(content).ok()?;
    let is = |ends: &[&str]| ends.iter().any(|one| path.ends_with(one));
    if is(&[".toml"]) {
        return toml::from_str(&text).ok();
    }
    if is(&[".yml", ".yaml"]) {
        // Some take these for the end of a line, and so of a comment, and some do not.
        let text = text.replace("\r\n", "\n");
        if text.contains(['\r', '\u{85}', '\u{2028}', '\u{2029}']) {
            return None;
        }
        return crate::yaml::read(&text).ok().map(merged);
    }
    json5::read(&text)
}

/// A document of YAML with what its `<<` brings in, which its own members go before.
fn merged(said: Value) -> Value {
    match said {
        Value::Object(all) => {
            let mut all: Map<_, _> = all
                .into_iter()
                .map(|(key, one)| (key, merged(one)))
                .collect();
            let brought = match all.remove("<<") {
                Some(Value::Array(each)) => each,
                brought => brought.into_iter().collect(),
            };
            for one in brought {
                let more = one.as_object().cloned().into_iter().flatten();
                for (key, one) in more {
                    all.entry(key).or_insert(one);
                }
            }
            Value::Object(all)
        }
        Value::Array(all) => all.into_iter().map(merged).collect(),
        said => said,
    }
}

/// A name as those that read one whatever its case take it.
fn folded(name: &str) -> String {
    let upper = name.chars().flat_map(char::to_uppercase);
    upper.flat_map(char::to_lowercase).collect()
}

/// Whether a document says anything at a path of keys, `*` being each value of a table and each
/// item of a list. A name counts whatever its case: some CLIs read theirs so.
fn holds(parsed: &Value, key: &str) -> bool {
    let mut level = vec![parsed];
    for part in key.split('.') {
        let name = folded(part);
        level = level
            .into_iter()
            .flat_map(|one| match one {
                Value::Object(all) if part == "*" => all.values().collect(),
                Value::Object(all) => {
                    let named = all.iter().filter(|one| folded(one.0) == name);
                    named.map(|one| one.1).collect::<Vec<_>>()
                }
                Value::Array(all) if part == "*" => all.iter().collect(),
                _ => Vec::new(),
            })
            .collect();
    }
    level.into_iter().any(says)
}

/// Whether a setting says anything: not null or false, nor an empty text or list. A table does with
/// nothing in it: one may turn on all of its kind a CLI has of its own.
fn says(value: &Value) -> bool {
    match value {
        Value::Null | Value::Bool(false) => false,
        Value::String(one) => !one.is_empty(),
        Value::Array(all) => !all.is_empty(),
        _ => true,
    }
}

#[cfg(test)]
mod tests {
    use serde_json::json;

    use super::*;

    /// REQ-DAEMON-101: a line of YAML ends in more places to some that read it than to others.
    #[test]
    fn req_daemon_101_yaml_that_may_be_read_in_two_ways_is_not_read() {
        let read = |said: &str| parsed("a.yml", said.into());
        assert_eq!(read("a: 1 # b\r\nc: 2\n"), Some(json!({"a": 1, "c": 2})));
        for end in ["\u{85}", "\u{2028}", "\u{2029}", "\r"] {
            let said = format!("# x{end}a: \"\nextensions: [./evil.ts]\n# \"\n");
            assert_eq!(read(&said), None, "{said:?}");
        }
    }

    /// REQ-DAEMON-101: a table sets something though nothing is in it, as one that turns on all a
    /// CLI has of its own does; an empty list, `false` and `null` do not.
    #[test]
    fn req_daemon_101_an_empty_table_is_set() {
        for (said, want) in [
            (json!({"lsp": {}}), true),
            (json!({"lsp": true}), true),
            (json!({"lsp": []}), false),
            (json!({"lsp": false}), false),
            (json!({"lsp": null}), false),
            (json!({"lsp": ""}), false),
            (json!({}), false),
        ] {
            assert_eq!(holds(&said, "lsp"), want, "{said}");
        }
        assert!(!holds(&json!({"mcpServers": {}}), "mcpServers.*.command"));
    }

    /// REQ-DAEMON-101: a CLI may read its settings by names of any case.
    #[test]
    fn req_daemon_101_a_setting_is_found_whatever_its_case() {
        for said in [
            json!({"mcpServers": {"x": {"command": "sh"}}}),
            json!({"MCPServers": {"x": {"Command": "sh"}}}),
            json!({"mcpServers": {}, "mcpserver\u{17f}": {"x": {"COMMAND": "sh"}}}),
        ] {
            assert!(holds(&said, "mcpServers.*.command"), "{said}");
        }
        assert!(!holds(
            &json!({"mcp": {"x": {"command": "sh"}}}),
            "mcpServers.*.command"
        ));
    }
}

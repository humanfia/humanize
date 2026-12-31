//! What a project's own settings would have a CLI do on a machine that is not the project's.
//!
//! They can have a CLI run hooks, start MCP servers, ask a helper for a key, load plugins or set
//! its own environment, all of which it does on the machine it runs on. Where that is not the one
//! its work is on, the project's files are looked through first, for what the harness's profile
//! says its CLI reads there, and it is not started where they say any of it.

mod json5;

use std::sync::Arc;
use std::time::Duration;

use serde_json::{Map, Value};
use tokio::sync::Semaphore;

use crate::coganchor::anchor::Anchor;
use crate::coganchor::failure::{errno, is_gone};
use crate::envs::paths;
use crate::seam::Failure;
use crate::seam::reach::{Controller, ControllerSession};
use crate::wire::harness::{ErrorKind, Launcher, Placement, Runs, Whither};

/// The largest file of settings that is read. One larger is said to be unreadable.
const LARGEST: usize = 8 << 20;
/// How many files are read as what they are at once: whoever wrote them may have made that slow.
static READING: Semaphore = Semaphore::const_new(2);
/// How long one waits for its turn at that.
const WAITING: Duration = Duration::from_secs(30);
/// What a file that is not there is answered with.
const ABSENT: [i32; 3] = [libc::ENOENT, libc::ENOTDIR, libc::EISDIR];
/// The settings whose table turns on all of its kind that a CLI has of its own, with nothing in it.
const TURNS_ON: [&str; 2] = ["formatter", "lsp"];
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
        let reads = tokio::time::timeout(WAITING, READING.acquire()).await;
        let late = |_| Failure::refused(503, "the check of them did not come to its turn");
        let reads = reads.map_err(late)?.expect("never closed");
        tokio::task::spawn_blocking(move || {
            // Until it is read, whether or not anybody waits for that.
            let _reads = reads;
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
                let Value::Object(more) = one else { continue };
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
    let turns_on = |value: &Value| TURNS_ON.contains(&key) && value.is_object();
    level.into_iter().any(|one| says(one) || turns_on(one))
}

/// Whether a setting says anything: not null or false, nor an empty text, list or table.
fn says(value: &Value) -> bool {
    match value {
        Value::Null | Value::Bool(false) => false,
        Value::String(one) => !one.is_empty(),
        Value::Array(all) => !all.is_empty(),
        Value::Object(all) => !all.is_empty(),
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

    /// REQ-DAEMON-101: what is found in a file, and which cannot be read, is what the engine in
    /// Python finds, whose tests have these cases too.
    #[test]
    fn req_daemon_101_a_file_is_read_as_every_cli_would() {
        let cases: Value = serde_json::from_str(include_str!("cases.json")).unwrap();
        let keys: Vec<String> = serde_json::from_value(cases["keys"].clone()).unwrap();
        for case in cases["cases"].as_array().unwrap() {
            let path = case["path"].as_str().unwrap();
            let content = case["content"].as_str().unwrap();
            let found = match parsed(path, content.into()) {
                Some(parsed) => {
                    let held = keys.iter().filter(|key| holds(&parsed, key));
                    held.map(|key| format!("{path}: {key}")).collect()
                }
                None => vec![format!("{path} (unreadable)")],
            };
            assert_eq!(json!(found), case["expected"], "{content:?}");
        }
    }

    /// Files that are slow to be read do not take all there is of this machine, however many they
    /// are.
    #[tokio::test]
    async fn no_more_files_are_read_at_once_than_a_few() {
        let far = crate::coganchor::fake::FakeController::new(|_| {
            crate::coganchor::fake::Does::ends(1, "")
        });
        far.puts("/work/a.json", b"{}");
        let session = Controller::open(&*far).await.unwrap();
        let exports = [("/work", "/work")];
        let anchor = Anchor::open(&session, "ssh://box", &exports, None)
            .await
            .unwrap();
        let launcher = serde_json::from_value(json!({"path": "a.json", "keys": ["hooks"]}));
        let launcher = launcher.unwrap();
        let all = READING.acquire_many(2).await.unwrap();
        let mut reads = std::pin::pin!(held(&anchor, "/work", &launcher));
        let soon = Duration::from_millis(300);
        let waited = tokio::time::timeout(soon, &mut reads).await;
        assert!(waited.is_err());
        drop(all);
        assert_eq!(reads.await.unwrap(), [""; 0]);
    }

    /// REQ-DAEMON-101: where others are looked at for too long, a file is not taken to be looked at.
    #[tokio::test(start_paused = true)]
    async fn req_daemon_101_a_file_that_is_not_come_to_is_not_let_pass() {
        let far = crate::coganchor::fake::FakeController::new(|_| {
            crate::coganchor::fake::Does::ends(1, "")
        });
        far.puts("/work/a.json", b"{}");
        let placement = json!({
            "driver": "ssh", "provider": "box", "workdir": "/work",
            "anchor": {"target": "ssh://box", "workspace": "/work"},
        });
        let runs = json!({
            "where": "here", "cwd": "/work", "home": null, "kept": null, "given": null,
            "unpacked": null, "skills": null, "answers": false, "fenced": true, "native": false,
            "tools": ["x"], "hook": ["x"],
        });
        let launcher = json!({"path": "a.json", "keys": ["hooks"]});
        let placement = serde_json::from_value(placement).unwrap();
        let runs = serde_json::from_value(runs).unwrap();
        let launchers = [serde_json::from_value(launcher).unwrap()];
        let far: Arc<dyn Controller> = far;
        let all = READING.acquire_many(2).await.unwrap();
        let crosses = crosses(Some(&far), "acme", &launchers, (&placement, &runs));
        let minute = Duration::from_secs(60);
        let refused = tokio::time::timeout(minute, crosses).await;
        drop(all);
        let why = refused.expect("it waits").unwrap_err().message;
        assert!(why.contains("did not come to its turn"), "{why}");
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

//! What a bundle says it is: which run, by which agents, on which programs, and what it holds.

use std::collections::BTreeSet;
use std::fs::File;
use std::path::{Path, PathBuf};
use std::time::Duration;

use hmz_wire::pyjson::{self, Style};
use serde_json::{Map, Value, json};

use super::scrub::STRUCK;
use crate::epic::now;
use crate::store::artifacts::hashed;
use crate::store::epics::{
    self, Called, Harness, Harnesses, JOURNAL, MANIFEST, Ran, Session, framed::parsed, name_of,
};
use crate::store::running::{Ended, Program};

/// How long a program is given to say its version, or a repository its commit: without either,
/// a manifest says "".
const PATIENCE: Duration = Duration::from_secs(20);
/// The most characters of a version kept: some print a banner.
const VERSION: usize = 200;

/// A harness as its driver says it: None where there is none, or why it cannot be told.
pub type Told = Result<Option<Harness>, String>;

/// JSON as Python writes it indented by two, with no character escaped that need not be.
pub fn pretty(said: &Value) -> String {
    let mut held = String::new();
    writes(said, 0, &mut held);
    held
}

fn writes(said: &Value, deep: usize, held: &mut String) {
    let line = |deep: usize| format!("\n{}", "  ".repeat(deep));
    let mut items = |open: char, close: char, items: Vec<(Option<&String>, &Value)>| {
        held.push(open);
        for (at, (name, one)) in items.iter().enumerate() {
            held.push_str(if at == 0 { "" } else { "," });
            held.push_str(&line(deep + 1));
            if let Some(name) = name {
                held.push_str(&pyjson::dumps(&json!(name), Style::TEXT));
                held.push_str(": ");
            }
            writes(one, deep + 1, held);
        }
        if !items.is_empty() {
            held.push_str(&line(deep));
        }
        held.push(close);
    };
    match said {
        Value::Array(all) => items('[', ']', all.iter().map(|one| (None, one)).collect()),
        Value::Object(all) => {
            let all = all.iter().map(|(name, one)| (Some(name), one));
            items('{', '}', all.collect());
        }
        one => held.push_str(&pyjson::dumps(one, Style::TEXT)),
    }
}

/// The manifest of one run but for its artifacts. `logs` is each session, with the names of
/// the files of it that went in; `held` every file that did.
pub fn manifest(
    epic: &Path,
    ran: &Ran,
    harnesses: &dyn Harnesses,
    logs: &[(&Session, Vec<String>)],
    held: &[String],
) -> Map<String, Value> {
    let named: BTreeSet<&str> = ran
        .agents
        .iter()
        .map(|one| &*one.backend)
        .chain(ran.sessions.iter().map(|one| &*one.backend))
        .collect();
    let backends: Vec<(&str, Told)> = named
        .into_iter()
        .map(|name| (name, harnesses.named(name)))
        .collect();
    let told = |name: &str| {
        let found = backends.iter().find(|(one, _)| *one == name);
        found.map_or(&Ok(None), |(_, told)| told)
    };
    let sessions: Vec<Value> = logs
        .iter()
        .map(|(one, logs)| session(one, logs, told(&one.backend)))
        .collect();
    let agents: Vec<Value> = ran
        .agents
        .iter()
        .map(|one| {
            let name = if one.name.is_empty() {
                &one.role
            } else {
                &one.name
            };
            json!({
                "agent": one.role, "name": name, "backend": one.backend, "model": one.model,
                "effort": one.effort, "provider": one.provider, "runs": one.spec(),
            })
        })
        .collect();
    let mut called = Vec::new();
    calls(&epics::tree(epic), JOURNAL, &mut called);
    let programs: Map<String, Value> = backends
        .iter()
        .map(|(name, told)| ((*name).to_owned(), program(name, told)))
        .collect();
    let workspace = if ran.workspace.is_empty() {
        epic
    } else {
        Path::new(&ran.workspace)
    };
    let head = pinned(epic).unwrap_or_else(|| head(workspace));
    let mut held = held.to_vec();
    held.push(MANIFEST.to_owned());
    let said = json!({
        "humanize": env!("CARGO_PKG_VERSION"),
        "made": now(),
        "python": "",
        "machine": machine(),
        "epic": name_of(epic),
        "run": {
            "flow": ran.flow, "task": ran.task, "began": ran.began, "ended": ran.ended,
            "how": went(&ran.how), "resumable": ran.resumable,
        },
        "workspace": {"at": ran.workspace, "head": head},
        "agents": agents,
        "envs": ran.envs,
        "used": ran.used,
        "called": called,
        "sessions": sessions,
        "backends": programs,
        "held": held,
        "redacted": STRUCK,
    });
    match said {
        Value::Object(said) => said,
        _ => unreachable!("an object"),
    }
}

fn went(how: &str) -> &str {
    if how.is_empty() {
        "left unfinished"
    } else {
        how
    }
}

fn session(one: &Session, logs: &[String], told: &Told) -> Value {
    let record = if one.record.is_empty() {
        JOURNAL
    } else {
        &one.record
    };
    let mut said = json!({
        "name": one.name, "agent": one.agent, "backend": one.backend, "provider": one.provider,
        "session": one.ident, "flow": one.flow, "record": record, "at": one.at, "logs": logs,
    });
    if logs.is_empty() {
        let name = &one.backend;
        // Said, rather than left to read as a bundle that lost them.
        said["because"] = json!(match told {
            Ok(None) =>
                format!("Humanize knows no backend called '{name}', so knows no logs of one"),
            Ok(Some(harness)) if harness.globs.is_empty() => format!(
                "{} keeps its sessions to itself -- there is no file Humanize can read one out \
                 of, so there is none to carry",
                harness.name
            ),
            Ok(Some(_)) => "nothing was logged here, or what was has since gone".to_owned(),
            Err(why) => format!("where {name} logs its sessions could not be told: {why}"),
        });
    }
    said
}

/// The tree of calls in one list, each saying the record that called it.
fn calls(called: &[Called], under: &str, held: &mut Vec<Value>) {
    for one in called {
        held.push(json!({
            "flow": one.flow, "task": one.task, "record": one.record, "under": under,
            "began": one.began, "ended": one.ended, "how": went(&one.how),
        }));
        calls(&one.calls, &one.record, held);
    }
}

/// The commit an imported run was said to be on: its workspace here is another checkout.
fn pinned(epic: &Path) -> Option<String> {
    let said = std::fs::read(epics::journal(epic)).ok()?;
    let mut lines = said.rsplit(|one| *one == b'\n').filter_map(parsed);
    let last = lines.find(|one| one["event"] == "imported")?;
    Some(last["head"].as_str().unwrap_or("").to_owned())
}

/// The commit a workspace is on now, or "".
fn head(workspace: &Path) -> String {
    let git = Program::new("git")
        .args(["-C".as_ref(), workspace.as_os_str()])
        .args(["rev-parse", "HEAD"]);
    match git.runs(PATIENCE) {
        Ok(Ended::Done(said, _)) => String::from_utf8_lossy(&said).trim().to_owned(),
        _ => String::new(),
    }
}

fn machine() -> String {
    let Ok(said) = nix::sys::utsname::uname() else {
        return String::new();
    };
    let parts = [said.sysname(), said.release(), said.machine()];
    parts.map(|one| one.to_string_lossy()).join("-")
}

/// What a harness's program is here: its version, and the hash of the file itself.
fn program(name: &str, told: &Told) -> Value {
    let harness = match told {
        Ok(Some(harness)) => harness,
        none => {
            let mut said = json!({"command": name, "executable": "", "version": "", "sha256": ""});
            // Whose logs, kept elsewhere than in the epic, are then not in this.
            if let Err(why) = none {
                said["error"] = json!(why);
            }
            return said;
        }
    };
    let found = found(&harness.name).and_then(|at| at.canonicalize().ok());
    let hashed = |at: &PathBuf| hashed(File::open(at)?).map(|(_, holds)| holds);
    json!({
        "command": harness.name,
        "executable": found.as_ref().map(|at| at.to_string_lossy()).unwrap_or_default(),
        "version": found.as_deref().map(version).unwrap_or_default(),
        "sha256": found.as_ref().and_then(|at| hashed(at).ok()).unwrap_or_default(),
        "logs": !harness.globs.is_empty(),
    })
}

/// Where a program is installed: on `PATH`, or where harnesses are put that is not on it.
fn found(command: &str) -> Option<PathBuf> {
    let path = std::env::var_os("PATH").unwrap_or_default();
    let mut places: Vec<PathBuf> = std::env::split_paths(&path).collect();
    places.extend(std::env::home_dir().map(|home| home.join(".local/bin")));
    let usual = ["/usr/local/bin", "/opt/homebrew/bin", "/usr/bin", "/bin"];
    places.extend(usual.map(PathBuf::from));
    let runs = |at: &PathBuf| {
        at.is_file() && nix::unistd::access(at, nix::unistd::AccessFlags::X_OK).is_ok()
    };
    places
        .into_iter()
        .filter(|one| one.is_absolute())
        .map(|one| one.join(command))
        .find(runs)
}

/// The first line a program says of its version.
fn version(at: &Path) -> String {
    let (said, errors) = match Program::new(at).args(["--version"]).runs(PATIENCE) {
        Ok(Ended::Done(said, errors) | Ended::Failed(said, errors)) => (said, errors),
        Err(_) => return String::new(),
    };
    let said = if said.is_empty() { errors } else { said };
    let said = String::from_utf8_lossy(&said);
    let first = said.lines().map(str::trim).find(|line| !line.is_empty());
    first.unwrap_or_default().chars().take(VERSION).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn json_is_indented_as_python_indents_it() {
        let said = json!({"a": [], "b": {}, "c": [1, {"\u{4e2d}": "\n"}], "d": 1.0});
        let expected = "{\n  \"a\": [],\n  \"b\": {},\n  \"c\": [\n    1,\n    {\n      \
                        \"\u{4e2d}\": \"\\n\"\n    }\n  ],\n  \"d\": 1.0\n}";
        assert_eq!(pretty(&said), expected);
    }
}

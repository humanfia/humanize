//! The skills a flow's roles name: its own, and those of the repositories it names by a URL.

use std::collections::{BTreeMap, HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::time::Duration;

use hmz_wire::flow::{AgentRole, ErrorKind};
use hmz_wire::pyjson::quoted;
use serde_json::Value;
use sha2::{Digest, Sha256};
use tokio::process::Command;

use super::failing::failure;
use crate::seam::Failure;
use crate::seam::agent::Skill;

/// Where a flow or a repository keeps them.
const SKILLS: &str = "skills";
/// What makes a directory one.
const CARD: &str = "SKILL.md";
/// What an installed flow's record is called.
const INSTALLED: &str = ".installed.json";
/// How long one step of a fetch may take.
const PATIENCE: Duration = Duration::from_secs(60);

/// What each name a role gives came to: one skill for a name, and all it brought for a URL.
pub type Brought = HashMap<String, Vec<Skill>>;

/// Whether a name is that of another's repository.
fn is_remote(said: &str) -> bool {
    said.contains('#') || said.contains("://")
}

/// Every skill in a `skills/`, by name; one that links out of what holds that is none.
fn inside(at: &Path) -> Vec<Skill> {
    let Some(root) = at.parent().and_then(|one| one.canonicalize().ok()) else {
        return Vec::new();
    };
    let Ok(held) = std::fs::read_dir(at) else {
        return Vec::new();
    };
    let held = held.filter_map(Result::ok).map(|one| one.path());
    let held = held.filter(|one| one.join(CARD).is_file());
    let held = held.filter(|one| {
        one.canonicalize()
            .is_ok_and(|resolved| resolved.starts_with(&root))
    });
    let mut found: Vec<Skill> = held
        .filter_map(|at| {
            let name = at.file_name()?.to_str()?.to_owned();
            Some(Skill { name, at })
        })
        .collect();
    found.sort_by(|one, other| one.name.cmp(&other.name));
    found
}

/// The skills installing a flow fetched into its `skills/`, by the URL each came of.
fn installed(flow: &Path) -> BTreeMap<String, Vec<String>> {
    let read = std::fs::read(flow.join(INSTALLED)).ok();
    let said = read.and_then(|one| serde_json::from_slice::<Value>(&one).ok());
    said.and_then(|one| serde_json::from_value(one["skills"].clone()).ok())
        .unwrap_or_default()
}

/// Finds or fetches the skills one role names. `flow` is its directory on this machine, and
/// `cache` where repositories are kept there.
pub async fn brought(
    canonical: &str,
    flow: &Path,
    role: &AgentRole,
    cache: &Path,
) -> Result<Brought, Failure> {
    let bad = |why: String| {
        let role = quoted(&role.name);
        failure(
            ErrorKind::FlowDefinitionError,
            format!("{canonical}: {role} names {why}"),
        )
    };
    let installed = installed(flow);
    let theirs: HashSet<&String> = installed.values().flatten().collect();
    let under = flow.join(SKILLS);
    let own: Vec<Skill> = inside(&under)
        .into_iter()
        .filter(|one| !theirs.contains(&one.name))
        .collect();
    let mut seen: HashSet<String> = own.iter().map(|one| one.name.clone()).collect();
    let own_of = |name: &str| own.iter().find(|one| one.name == name).cloned();
    let mut found = Brought::new();
    for said in &role.skills {
        if found.contains_key(said) {
            continue;
        }
        if !is_remote(said) {
            let one = own_of(said).ok_or_else(|| {
                bad(format!(
                    "the skill {}, and {} has none of it",
                    quoted(said),
                    under.display()
                ))
            })?;
            found.insert(said.clone(), vec![one]);
            continue;
        }
        let (url, wanted) = said.split_once('#').unwrap_or((said, ""));
        let (url, wanted) = (url.trim(), wanted.trim());
        let mut brings = Vec::new();
        if let Some(names) = installed.get(said) {
            for name in names.iter().filter(|one| !seen.contains(*one)) {
                brings.push(Skill {
                    name: name.clone(),
                    at: under.join(name),
                });
            }
        } else if !url.is_empty() && !seen.contains(wanted) {
            let unfetched = |why: String| bad(format!("a skill that cannot be fetched: {why}"));
            let at = fetched(url, cache).await.map_err(unfetched)?;
            let held = inside(&at.join(SKILLS));
            if !wanted.is_empty() && !held.iter().any(|one| one.name == wanted) {
                let names: Vec<&str> = held.iter().map(|one| one.name.as_str()).collect();
                let holds = if names.is_empty() {
                    String::new()
                } else {
                    format!("; it holds {}", names.join(", "))
                };
                let wanted = quoted(wanted);
                return Err(unfetched(format!(
                    "{url} holds no skill called {wanted}{holds}"
                )));
            }
            brings = held;
            brings.retain(|one| {
                (wanted.is_empty() || one.name == wanted) && !seen.contains(&one.name)
            });
        }
        seen.extend(brings.iter().map(|one| one.name.clone()));
        // The one it wanted, where the flow has one of the name of its own: the flow's wins.
        if brings.is_empty() {
            brings.extend(own_of(wanted));
        }
        found.insert(said.clone(), brings);
    }
    Ok(found)
}

/// What a repository's directory is called here: its owner and name, which are not its alone,
/// and a digest of its whole URL, which is.
fn cached(url: &str) -> String {
    let mut parts = url.trim_end_matches('/').rsplit('/');
    let name = parts.next().unwrap_or("");
    let name = name.strip_suffix(".git").unwrap_or(name);
    let safe = |said: &str| {
        let kept = said
            .chars()
            .filter(|one| one.is_alphanumeric() || "._-".contains(*one));
        let kept: String = kept.collect();
        kept.trim_matches(['.', '-']).to_owned()
    };
    let digest = hex::encode(Sha256::digest(url.as_bytes()));
    let name = if name.is_empty() { SKILLS } else { name };
    let parts = [
        safe(parts.next().unwrap_or("")),
        safe(name),
        digest[..12].to_owned(),
    ];
    let parts: Vec<String> = parts.into_iter().filter(|one| !one.is_empty()).collect();
    parts.join("-")
}

/// Clones a repository, or brings its clone up to date: one that cannot be reached is worked by
/// as it is here.
async fn fetched(url: &str, cache: &Path) -> Result<PathBuf, String> {
    let at = cache.join(cached(url));
    let shown = at.to_string_lossy().into_owned();
    if at.join(".git").exists() {
        let fetched = git(&["-C", &shown, "fetch", "--depth", "1", "origin", "HEAD"]).await;
        if fetched.is_ok() {
            let _ = git(&["-C", &shown, "reset", "--hard", "FETCH_HEAD"]).await;
        }
        return Ok(at);
    }
    std::fs::create_dir_all(cache).map_err(|why| why.to_string())?;
    // Beside it and then moved into place: what is there is nothing, or a whole repository.
    let beside = cache.join(format!(
        ".{}.{}",
        cached(url),
        uuid::Uuid::new_v4().simple()
    ));
    let into = beside.to_string_lossy().into_owned();
    let cloned = git(&["clone", "--depth", "1", "--", url, &into]).await;
    let moved = cloned.and_then(|()| match std::fs::rename(&beside, &at) {
        // Cloned by another meanwhile.
        Err(_) if at.join(".git").exists() => Ok(()),
        moved => moved.map_err(|why| {
            format!("{shown} is in the way of a clone of {url}, and will not go ({why})")
        }),
    });
    if beside.exists() {
        let _ = std::fs::remove_dir_all(&beside);
    }
    moved.map(|()| at)
}

async fn git(said: &[&str]) -> Result<(), String> {
    let done = Command::new("git")
        .args(said)
        .env("GIT_TERMINAL_PROMPT", "0")
        .stdin(Stdio::null())
        .kill_on_drop(true)
        .output();
    let done = tokio::time::timeout(PATIENCE, done)
        .await
        .map_err(|_| format!("git {} took longer than {}s", said[0], PATIENCE.as_secs()))?;
    let done = done.map_err(|why| match why.kind() {
        std::io::ErrorKind::NotFound => {
            "git is not installed here, and this is a git repository".to_owned()
        }
        _ => why.to_string(),
    })?;
    if done.status.success() {
        return Ok(());
    }
    let said_so = String::from_utf8_lossy(&done.stderr).trim().to_owned();
    Err(if said_so.is_empty() {
        format!("git {} failed", said[0])
    } else {
        said_so
    })
}

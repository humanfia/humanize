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
use crate::catalog::git as repositories;
use crate::catalog::source::protects_skills;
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
    protects_skills(url)?;
    let at = cache.join(cached(url));
    let shown = at.to_string_lossy().into_owned();
    if at.join(".git").exists() {
        let fetches = ["-C", &shown, "fetch", "--depth", "1", "origin", "HEAD"];
        if git(url, &fetches).await.is_ok() {
            let _ = git(url, &["-C", &shown, "reset", "--hard", "FETCH_HEAD"]).await;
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
    let cloned = git(url, &["clone", "--depth", "1", "--", url, &into]).await;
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

/// Runs git for the repository at a URL.
async fn git(url: &str, said: &[&str]) -> Result<(), String> {
    let done = Command::from(repositories::git_told_of_skills(url))
        .args(said)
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

#[cfg(test)]
mod tests {
    use serde_json::json;

    use super::*;

    /// A git here that reads nothing of whoever runs the test.
    fn does(at: &Path, said: &[&str]) {
        let done = std::process::Command::new("git")
            .args(["-c", "user.name=t", "-c", "user.email=t@example.invalid"])
            .args(["-c", "commit.gpgsign=false"])
            .args(said)
            .current_dir(at)
            .output()
            .unwrap();
        assert!(done.status.success(), "{done:?}");
    }

    /// `effects.yaml`, `env.read`: git is told what it reaches a repository by, and nothing else of
    /// what this process was told.
    #[tokio::test]
    async fn a_repository_is_fetched_with_nothing_told_but_what_reaches_it() {
        // Run again by itself, as what this process is told is what is asked about.
        const NAME: &str = "a_repository_is_fetched_with_nothing_told_but_what_reaches_it";
        const TOLD: [&str; 7] = [
            "SSH_AUTH_SOCK",
            "HTTP_PROXY",
            "HTTPS_PROXY",
            "ALL_PROXY",
            "NO_PROXY",
            "SSL_CERT_FILE",
            "SSL_CERT_DIR",
        ];
        let home = tempfile::tempdir().unwrap();
        let Some(told) = std::env::var_os("SSH_TOLD") else {
            use std::os::unix::fs::PermissionsExt;
            let (ssh, told) = (home.path().join("ssh"), home.path().join("told"));
            // The host is this one: what git would have run there is run here.
            let said = format!(
                "#!/bin/sh\nenv >> '{}'\nfor asked; do :; done\nexec sh -c \"$asked\"\n",
                told.display()
            );
            std::fs::write(&ssh, said).unwrap();
            std::fs::set_permissions(&ssh, std::fs::Permissions::from_mode(0o755)).unwrap();
            let mut again = std::process::Command::new(std::env::current_exe().unwrap());
            again.args(["--exact", &format!("flow::skills::tests::{NAME}")]);
            again.env("SSH_TOLD", &told).env("GIT_SSH_COMMAND", &ssh);
            again.env("OF_THE_USERS_OWN", "x");
            for name in TOLD {
                again.env(name, format!("/of/{name}"));
            }
            let done = again.output().unwrap();
            let said = String::from_utf8_lossy(&done.stdout);
            assert!(done.status.success() && said.contains("1 passed"), "{said}");
            return;
        };
        let [flow, theirs, cache] = ["flow", "theirs", "cache"].map(|name| home.path().join(name));
        holds(&flow, &[]);
        holds(&theirs, &["one"]);
        does(&theirs, &["init", "-q"]);
        does(&theirs, &["add", "."]);
        does(&theirs, &["commit", "-qm", "skills"]);
        let url = format!("ssh://git@host.example{}", theirs.display());
        // Cloned, and then brought up to date.
        for fetches in 1..=2 {
            let found = brought("local/top:FLOW", &flow, &role(&[&url]), &cache).await;
            assert_eq!(names(&found.unwrap(), &url), ["one"]);
            let told = std::fs::read_to_string(&told).unwrap();
            let count = |said: &str| told.lines().filter(|one| one.starts_with(said)).count();
            assert_eq!(
                TOLD.map(|name| count(&format!("{name}=/of/{name}"))),
                [fetches; 7]
            );
            assert_eq!(count("OF_THE_USERS_OWN"), 0);
        }
    }

    fn holds(at: &Path, skills: &[&str]) {
        for one in skills {
            let at = at.join(SKILLS).join(one);
            std::fs::create_dir_all(&at).unwrap();
            std::fs::write(at.join(CARD), *one).unwrap();
        }
    }

    fn role(skills: &[&str]) -> AgentRole {
        serde_json::from_value(json!({
            "name": "worker", "required": true, "multiple": false, "outworlder": false,
            "capabilities": [], "skills": skills, "tools": [],
            "permission": {"preset": "read-only", "network": false, "granular": []},
        }))
        .unwrap()
    }

    fn names(found: &Brought, said: &str) -> Vec<String> {
        found[said].iter().map(|one| one.name.clone()).collect()
    }

    #[tokio::test]
    async fn a_repository_brings_what_is_asked_of_it_and_is_kept() {
        let home = tempfile::tempdir().unwrap();
        let [flow, theirs, cache] = ["flow", "theirs", "cache"].map(|name| home.path().join(name));
        holds(&flow, &["own", "both"]);
        holds(&theirs, &["both", "one", "two"]);
        does(&theirs, &["init", "-q"]);
        does(&theirs, &["add", "."]);
        does(&theirs, &["commit", "-qm", "skills"]);
        let url = format!("file://{}", theirs.display());
        let brings = |skills: Vec<String>| {
            let (flow, cache) = (flow.clone(), cache.clone());
            async move {
                let skills: Vec<&str> = skills.iter().map(String::as_str).collect();
                brought("local/top:FLOW", &flow, &role(&skills), &cache).await
            }
        };
        // All of them, but for one whose name the flow has a skill of: its own wins.
        let found = brings(vec!["own".into(), url.clone(), url.clone()])
            .await
            .unwrap();
        assert_eq!(names(&found, "own"), ["own"]);
        assert_eq!(names(&found, &url), ["one", "two"]);
        assert!(found[&url][0].at.starts_with(&cache));

        let one = format!("{url}#two");
        assert_eq!(
            names(&brings(vec![one.clone()]).await.unwrap(), &one),
            ["two"]
        );
        let both = format!("{url}#both");
        let found = brings(vec![both.clone()]).await.unwrap();
        assert!(found[&both][0].at.starts_with(&flow));

        let why = brings(vec![format!("{url}#none")]).await.unwrap_err();
        assert_eq!(why.kind, "FlowDefinitionError");
        assert!(
            why.message
                .ends_with("holds no skill called 'none'; it holds both, one, two"),
            "{why}"
        );

        // Brought up to date, and worked by as it is once it cannot be reached.
        holds(&theirs, &["three"]);
        does(&theirs, &["add", "."]);
        does(&theirs, &["commit", "-qm", "another"]);
        let after = ["one", "three", "two"];
        assert_eq!(
            names(&brings(vec![url.clone()]).await.unwrap(), &url),
            after
        );
        std::fs::remove_dir_all(&theirs).unwrap();
        assert_eq!(
            names(&brings(vec![url.clone()]).await.unwrap(), &url),
            after
        );
        assert_eq!(std::fs::read_dir(&cache).unwrap().count(), 1);

        let lost = brings(vec![format!("{url}-that-is-not")])
            .await
            .unwrap_err();
        assert!(
            lost.message.contains("a skill that cannot be fetched"),
            "{lost}"
        );
        assert!(brings(vec!["none".into()]).await.is_err());
    }

    /// REQ-DAEMON-047 (A flow installed before with such a skill, A skill of a repository on this
    /// machine): what installing brought is there whatever its scheme, and a path is a repository.
    #[tokio::test]
    async fn req_daemon_047_what_is_held_is_not_fetched_and_a_path_is() {
        let home = tempfile::tempdir().unwrap();
        let [flow, theirs, cache] = ["flow", "theirs", "cache"].map(|name| home.path().join(name));
        holds(&flow, &["one"]);
        let url = "http://example.com/skills#one";
        let packed = json!({"skills": {url: ["one"]}});
        std::fs::write(flow.join(INSTALLED), packed.to_string()).unwrap();
        let of = async |said: &str| brought("@theirs/top", &flow, &role(&[said]), &cache).await;
        let found = of(url).await.unwrap();
        assert_eq!(names(&found, url), ["one"]);
        assert!(found[url][0].at.starts_with(&flow) && !cache.exists());
        let why = of("http://example.com/skills#two").await.unwrap_err();
        assert!(why.message.contains(": http is refused"), "{why}");
        assert!(!cache.exists());

        holds(&theirs, &["two"]);
        does(&theirs, &["init", "-q"]);
        does(&theirs, &["add", "."]);
        does(&theirs, &["commit", "-qm", "skills"]);
        let path = format!("{}#two", theirs.display());
        assert_eq!(names(&of(&path).await.unwrap(), &path), ["two"]);
    }

    #[test]
    fn a_skill_linked_from_out_of_the_flow_is_none_of_its() {
        let home = tempfile::tempdir().unwrap();
        let [flow, other] = ["flow", "other"].map(|name| home.path().join(name));
        holds(&flow, &["own"]);
        holds(&other, &["theirs"]);
        std::os::unix::fs::symlink(other.join("skills/theirs"), flow.join("skills/theirs"))
            .unwrap();
        let found = inside(&flow.join(SKILLS));
        assert_eq!(found.len(), 1);
        assert_eq!(found[0].name, "own");
    }
}

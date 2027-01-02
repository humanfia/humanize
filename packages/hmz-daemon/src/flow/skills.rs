//! The skills a flow's roles name: its own, and those of the repositories it names by a URL.

use std::collections::{HashMap, HashSet};
use std::path::{Path, PathBuf};

use crate::wire::flow::{AgentRole, ErrorKind};
use crate::wire::pyjson::quoted;
use tokio_util::sync::CancellationToken;

use super::failing::failure;
use crate::catalog::names::{parted, plain};
use crate::catalog::offloaded;
use crate::catalog::skills::repository;
use crate::seam::Failure;
use crate::seam::agent::Skill;

/// Where a flow or a repository keeps them.
const SKILLS: &str = "skills";
/// What makes a directory one.
const CARD: &str = "SKILL.md";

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
            let root = root.clone();
            Some(Skill { name, at, root })
        })
        .collect();
    found.sort_by(|one, other| one.name.cmp(&other.name));
    found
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
    let under = flow.join(SKILLS);
    let own: Vec<Skill> = inside(&under);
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
        let (url, wanted) = parted(said);
        let (url, wanted) = (url.trim(), wanted.unwrap_or("").trim());
        let mut brings = Vec::new();
        if !url.is_empty() && !seen.contains(wanted) {
            let unfetched = |why: String| bad(format!("a skill that cannot be fetched: {why}"));
            let shown = plain(url);
            let at = fetched(url, cache)
                .await
                .map_err(|why| unfetched(format!("{shown}: {why}")))?;
            let held = inside(&at.join(SKILLS));
            if !wanted.is_empty() && !held.iter().any(|one| one.name == wanted) {
                let names: Vec<&str> = held.iter().map(|one| one.name.as_str()).collect();
                let holds = if names.is_empty() {
                    String::new()
                } else {
                    format!("; it holds {}", names.join(", "))
                };
                let (url, wanted) = (plain(url), quoted(wanted));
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

/// How long another machine is given to hand over a flow's own skills.
const CARRYING: std::time::Duration = std::time::Duration::from_secs(120);

/// The `skills/` of a flow whose files are on another machine, read there and kept here, under
/// `kept`, by what it holds: the directory answered stands for the flow's own as [`brought`] reads
/// it. A flow with none there has none here. What is no directory or plain file is refused, as no
/// link there is followed.
pub async fn carried(
    canonical: &str,
    env: &std::sync::Arc<dyn crate::seam::env::EnvDriver>,
    at: &str,
    kept: &Path,
) -> Result<PathBuf, Failure> {
    use crate::seam::env::Command as Run;
    // Bytes as `base64` writes them: whatever a shell there answers in, nothing is lost.
    const SCRIPT: &str = "cd -- \"$1\" || exit 3\n\
                          [ -d skills ] || exit 0\n\
                          tar -cf - ./skills | base64";
    let bad = |why: String| {
        failure(
            ErrorKind::FlowDefinitionError,
            format!("{canonical}: {why}"),
        )
    };
    let argv = ["/bin/sh", "-c", SCRIPT, "sh", at]
        .map(str::to_owned)
        .to_vec();
    let ran = env.exec(Run::Argv(argv), Some(CARRYING), &[]).await?;
    if ran.status != 0 {
        let told = ran.stderr.trim();
        return Err(bad(format!(
            "its skills could not be read where it is: {told}"
        )));
    }
    let written: String = ran.stdout.split_ascii_whitespace().collect();
    let bytes = {
        use base64::Engine as _;
        base64::engine::general_purpose::STANDARD.decode(written)
    };
    let bytes = bytes.map_err(|why| bad(format!("its skills came unreadable: {why}")))?;
    let digest = crate::catalog::digest::blake2b(&bytes, 16);
    let flow = kept.join(digest);
    let (flow_at, kept) = (flow.clone(), kept.to_owned());
    let unpacks = tokio::task::spawn_blocking(move || -> Result<(), String> {
        if bytes.is_empty() || flow_at.join(SKILLS).is_dir() {
            return Ok(());
        }
        std::fs::create_dir_all(&kept).map_err(|why| why.to_string())?;
        // Made beside, and put in place whole.
        let made = kept.join(format!(".{}", hex::encode(rand::random::<[u8; 8]>())));
        std::fs::create_dir(&made).map_err(|why| why.to_string())?;
        let archive = made.join("skills.tar");
        let whole = made.join("flow");
        let put = std::fs::write(&archive, &bytes)
            .and_then(|()| std::fs::create_dir(&whole))
            .map_err(|why| why.to_string())
            .and_then(|()| {
                crate::catalog::archive::directory(&archive, SKILLS, &[], &whole.join(SKILLS))
            })
            .and_then(|()| match std::fs::rename(&whole, &flow_at) {
                Ok(()) => Ok(()),
                Err(_) if flow_at.join(SKILLS).is_dir() => Ok(()),
                Err(why) => Err(why.to_string()),
            });
        let _ = std::fs::remove_dir_all(&made);
        put
    });
    let unpacked = unpacks.await.map_err(|why| Failure::unanswered(&why))?;
    unpacked.map_err(|why| bad(format!("its skills: {why}")))?;
    Ok(flow)
}

/// The clone of a repository, brought up to date: one that cannot be reached is worked by as it is
/// here.
async fn fetched(url: &str, cache: &Path) -> Result<PathBuf, String> {
    // Its git ends with whoever waits for it.
    let given_up = CancellationToken::new();
    let _gives_up = given_up.clone().drop_guard();
    let (url, cache) = (url.to_owned(), cache.to_owned());
    offloaded(&given_up, move || repository(&cache, &url)).await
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
        // Each is said with what it was found in, which it is to stay in: that one alone.
        let theirs_at = std::fs::read_dir(&cache).unwrap().next().unwrap().unwrap();
        assert_eq!(
            found[&url][0].root,
            theirs_at.path().canonicalize().unwrap()
        );
        assert_eq!(found["own"][0].root, flow.canonicalize().unwrap());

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
        let signed = url.replace("file://", "file://me:TOKEN@");
        for one in [&signed, &signed.replace("TOKEN", "TOKEN#x")] {
            let (none, apart) = (format!("{one}#none"), home.path().join("signed"));
            let found = brought("local/top:FLOW", &flow, &role(&[&none]), &apart).await;
            let why = found.unwrap_err();
            assert!(!why.message.contains("TOKEN"), "{why}");
        }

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

    /// `effects.yaml`, `subprocess`: a git given up is ended with what it started, which waits for
    /// a host for as long as that says nothing.
    #[tokio::test]
    async fn what_fetches_goes_with_whoever_waits_for_it() {
        use tokio::io::AsyncReadExt;
        let home = tempfile::tempdir().unwrap();
        let host = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let url = format!("https://{}/skills#one", host.local_addr().unwrap());
        let (flow, cache) = (home.path().join("flow"), home.path().join("cache"));
        let kept = cache.clone();
        let fetches = tokio::spawn(async move {
            brought("local/top:FLOW", &flow, &role(&[&url]), &cache)
                .await
                .is_ok()
        });
        let (mut asks, _) = host.accept().await.unwrap();
        fetches.abort();
        let ends = async {
            let mut some = [0; 4096];
            while asks.read(&mut some).await.is_ok_and(|many| many > 0) {}
        };
        let ends = tokio::time::timeout(std::time::Duration::from_secs(20), ends);
        assert!(ends.await.is_ok(), "what asks the host is left running");
        let until = std::time::Instant::now() + std::time::Duration::from_secs(20);
        while std::fs::read_dir(&kept).unwrap().count() > 0 {
            assert!(std::time::Instant::now() < until, "a clone is left");
            tokio::time::sleep(std::time::Duration::from_millis(20)).await;
        }
    }

    /// REQ-DAEMON-047: a skill over a connection nothing protects is refused, and a path is a
    /// repository.
    #[tokio::test]
    async fn req_daemon_047_what_nothing_protects_is_not_fetched_and_a_path_is() {
        let home = tempfile::tempdir().unwrap();
        let [flow, theirs, cache] = ["flow", "theirs", "cache"].map(|name| home.path().join(name));
        holds(&flow, &["one"]);
        let of = async |said: &str| brought("./top", &flow, &role(&[said]), &cache).await;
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
        holds(&flow.join("more"), &["shared"]);
        std::os::unix::fs::symlink("../more/skills/shared", flow.join("skills/shared")).unwrap();
        // By whatever name the flow has.
        let named = home.path().join("named");
        std::os::unix::fs::symlink(&flow, &named).unwrap();
        for flow_at in [&flow, &named] {
            let found = inside(&flow_at.join(SKILLS));
            let names: Vec<_> = found.iter().map(|one| one.name.as_str()).collect();
            assert_eq!(names, ["own", "shared"]);
            let root = flow.canonicalize().unwrap();
            assert!(found.iter().all(|one| one.root == root));
        }
    }
}

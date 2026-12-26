//! Where the sessions of a run may work, as far as that is known before anything is opened.

use std::collections::BTreeMap;
use std::path::{Component, Path, PathBuf};

use hmz_wire::flow::FlowSpec;

use super::admission::Checks;
use super::drivers::{EnvKind, Harness, Machines};
use super::roles::declared;
use super::specs::{EnvSpec, candidates};

/// Where they may.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Reach {
    /// The directories of this machine that are known, and `/` where one may be anywhere.
    pub dirs: Vec<String>,
    /// Whether one may work on another machine.
    pub elsewhere: bool,
    /// Whether every place there says it cannot fence what runs in it.
    pub fenceless: bool,
}

impl Reach {
    /// Where the turns of an agent may work, whichever harness takes them: where its own does.
    pub fn of(&self, own: &Harness) -> Self {
        let elsewhere = self.elsewhere && !own.nowhere;
        Self {
            dirs: self.dirs.clone(),
            elsewhere,
            fenceless: self.fenceless && elsewhere,
        }
    }
}

/// A path without its `.` and `..`, whatever is a link.
fn lexical(at: &Path) -> PathBuf {
    let mut said = PathBuf::new();
    for part in at.components() {
        match part {
            Component::CurDir => {}
            Component::ParentDir => {
                said.pop();
            }
            part => said.push(part),
        }
    }
    said
}

/// A directory of this machine, absolute, `~` and `..` taken out by name alone.
pub fn expanded(said: &str) -> PathBuf {
    let home = crate::places::home().unwrap_or_default();
    let at = match said.strip_prefix('~') {
        Some("") => home,
        Some(rest) if rest.starts_with('/') => home.join(rest.trim_start_matches('/')),
        _ => PathBuf::from(said),
    };
    lexical(&std::path::absolute(&at).unwrap_or(at))
}

/// Whether a directory of another machine is its `/`, or may be: its home, which nobody knows yet.
fn rooted(workdir: &str) -> bool {
    let at = lexical(Path::new(workdir));
    at == Path::new("~") || at.to_string_lossy().trim_matches('/').is_empty()
}

fn builtin(there: &BTreeMap<String, EnvKind>, driver: &str) -> bool {
    there.get(driver).is_some_and(|one| one.builtin)
}

/// Whether an `-e` names a directory of this machine, and nothing else whatever it meets.
fn here(spec: &EnvSpec, there: &BTreeMap<String, EnvKind>, machines: &Machines) -> bool {
    spec.driver == "local"
        && builtin(there, "local")
        && machines.fallbacks(&spec.driver, &spec.provider).is_empty()
}

/// What the driver of a machine says of what its machines can fence: true for none.
async fn unfenced(
    spec: &EnvSpec,
    there: &BTreeMap<String, EnvKind>,
    machines: &Machines,
    checks: &dyn Checks,
) -> Option<bool> {
    if builtin(there, &spec.driver) || spec.provider.starts_with('[') {
        return None;
    }
    let config = if spec.provider.is_empty() {
        serde_json::json!({})
    } else {
        machines.config(&spec.driver, &spec.provider)?.clone()
    };
    checks.unfenced(&spec.driver, &spec.provider, &config).await
}

/// Where the sessions of a run given these environments may work.
pub async fn reach(
    workspace: &Path,
    spec: &FlowSpec,
    envs: &[EnvSpec],
    there: &BTreeMap<String, EnvKind>,
    machines: &Machines,
    checks: &dyn Checks,
) -> Reach {
    let pooled = |one: &EnvSpec| spec.pools.iter().any(|pool| pool.name == one.role);
    let said = |at: PathBuf| at.to_string_lossy().into_owned();
    let mut dirs = vec![said(
        std::path::absolute(workspace).unwrap_or(workspace.into()),
    )];
    let (own, away): (Vec<_>, Vec<_>) = envs.iter().partition(|one| here(one, there, machines));
    let known = own.iter().filter(|one| !pooled(one));
    dirs.extend(known.map(|one| said(expanded(&one.workdir))));

    let (mut fenceless, mut anywhere) = (!away.is_empty(), false);
    for one in &away {
        let driver = declared(spec, &one.role).and_then(|role| role.driver.as_deref());
        for at in candidates(one, driver, there, machines) {
            let says = unfenced(&at, there, machines, checks).await;
            // Only a machine of a driver that says what it can fence is known not to be this one.
            let elsewhere = if builtin(there, &at.driver) {
                at.driver != "local"
            } else {
                says.is_some()
            };
            fenceless &= says == Some(true);
            anywhere |= !elsewhere || rooted(&at.workdir);
        }
    }
    if anywhere {
        dirs.push("/".to_owned());
    }
    Reach {
        dirs,
        elsewhere: !away.is_empty(),
        fenceless,
    }
}

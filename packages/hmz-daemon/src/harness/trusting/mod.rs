//! Whether the user trusts the project settings that a session's CLI would read: the files that
//! its harness's launchers name, from the session's directory up to its repository's root.
//!
//! Each such file, or each setting of one that is named, is trusted on its own, by the digest of
//! its path within the root and of what it holds or says: one that changes, or that comes after,
//! is not trusted until the user says so again.

mod looks;
#[cfg(test)]
mod tests;

use std::collections::BTreeMap;

use serde_json::{Value, json};
use sha2::{Digest, Sha256};

pub(crate) use looks::{Far, Here, Is, Looks, OnMachine};

use super::crossing;
use crate::envs::paths;
use crate::seam::Failure;
use crate::wire::harness::Launcher;

/// The largest file that is read. One larger is said to be unreadable.
const LARGEST: usize = 8 << 20;
/// How many links are followed on the way to one file.
const HOPS: usize = 16;
/// How deep, and how much, a directory that a launcher names is read.
const DEEPEST: usize = 8;
const MOST: usize = 4096;
/// The settings key they are kept under.
pub(crate) const KEY: &str = "trusted_folders";
/// The kind of error a session is refused with.
pub(crate) const UNTRUSTED: &str = "FolderUntrusted";

/// What was found of a project.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub(crate) struct Looked {
    /// The directory looked from, as its machine names it.
    pub start: String,
    /// The root of its repository, or the directory looked in where it is in none.
    pub root: String,
    /// Each file or directory that its launchers count, or setting of one, as it is told (its path
    /// within the root, and `: key` for a setting), with the SHA-256, in lowercase hex, of its
    /// path and what it holds or says; an empty digest where that could not be had whole, which
    /// nothing trusts.
    pub found: BTreeMap<String, String>,
}

impl Looked {
    /// Each file and setting, in order.
    pub fn said(&self) -> Vec<String> {
        self.found.keys().cloned().collect()
    }

    /// One digest of them all.
    pub fn digest(&self) -> String {
        let mut all = Sha256::new();
        for (said, digest) in &self.found {
            all.update(said.as_bytes());
            all.update([0]);
            all.update(digest.as_bytes());
            all.update([0]);
        }
        hex::encode(all.finalize())
    }

    /// Those that `settings` holds no digest of, for the machine `env` ("" this one).
    pub fn untrusted(&self, settings: &Value, env: &str) -> Vec<String> {
        let trusted = trusted(settings, env, &self.root);
        let not = self
            .found
            .iter()
            .filter(|(_, digest)| digest.is_empty() || !trusted.contains(&digest.as_str()));
        not.map(|(said, _)| said.clone()).collect()
    }

    /// Those that cannot be trusted as they are.
    pub fn untrustable(&self) -> Vec<String> {
        let not = self.found.iter().filter(|(_, digest)| digest.is_empty());
        not.map(|(said, _)| said.clone()).collect()
    }
}

/// Every digest the settings trust of one root.
fn trusted<'a>(settings: &'a Value, env: &str, root: &str) -> Vec<&'a str> {
    let all = settings[KEY].as_array().into_iter().flatten();
    let of = all.filter(|one| {
        let own = one["env"].as_str().unwrap_or("");
        own == env && one["root"].as_str() == Some(root)
    });
    of.filter_map(|one| one["digest"].as_str()).collect()
}

/// The settings with what was found trusted besides what was already, of that root and others.
pub(crate) fn trusts(settings: &mut Value, env: &str, looked: &Looked) {
    let already: Vec<String> = trusted(settings, env, &looked.root)
        .into_iter()
        .map(str::to_owned)
        .collect();
    let new = looked.found.values();
    let new = new.filter(|digest| !digest.is_empty() && !already.contains(digest));
    let items: Vec<Value> = new
        .map(|digest| {
            let mut item = json!({"root": looked.root, "digest": digest});
            if !env.is_empty() {
                item["env"] = json!(env);
            }
            item
        })
        .collect();
    if items.is_empty() {
        return;
    }
    let mut kept: Vec<Value> = settings[KEY].as_array().cloned().unwrap_or_default();
    kept.extend(items);
    settings[KEY] = Value::Array(kept);
}

/// The settings with nothing trusted of one root.
pub(crate) fn forgets(settings: &mut Value, env: &str, root: &str) {
    let Some(all) = settings[KEY].as_array() else {
        return;
    };
    let kept: Vec<Value> = all
        .iter()
        .filter(|one| !(one["env"].as_str().unwrap_or("") == env && one["root"] == root))
        .cloned()
        .collect();
    settings[KEY] = if kept.is_empty() {
        Value::Null
    } else {
        Value::Array(kept)
    };
}

/// How far up a look goes where no repository is found on the way.
#[derive(Debug, Clone, Default)]
pub(crate) struct Bounds {
    /// The home of the user there: a directory in no repository is looked in alone, and never
    /// the home itself.
    pub home: Option<String>,
    /// As far up as may be looked, where less than the whole machine may.
    pub top: Option<String>,
}

/// What the launchers count of a project, from `start` (absolute, normal) up to its
/// repository's root. A machine that cannot be asked fails it.
pub(crate) async fn looked(
    looks: &dyn Looks,
    start: &str,
    bounds: &Bounds,
    launchers: &[Launcher],
) -> Result<Looked, Failure> {
    let start = paths::normal(start);
    let (dirs, top) = directories(looks, &start, bounds).await?;
    let mut looked = Looked {
        start: start.clone(),
        root: root(looks, &top).await?,
        found: BTreeMap::new(),
    };
    for dir in &dirs {
        for launcher in launchers {
            looked.found.extend(one(looks, &top, dir, launcher).await?);
        }
    }
    Ok(looked)
}

/// The directories looked in, nearest first, and the top of the repository they are in: `start`
/// alone where it is in none.
async fn directories(
    looks: &dyn Looks,
    start: &str,
    bounds: &Bounds,
) -> Result<(Vec<String>, String), Failure> {
    let device = looks.device(start).await;
    let mut ups = Vec::new();
    let mut at = start.to_owned();
    loop {
        ups.push(at.clone());
        if looks.is(&paths::join(&at, ".git")).await? != Is::Nothing {
            return Ok((ups, at));
        }
        let up = paths::parent(&at);
        let ends = bounds.top.as_deref() == Some(at.as_str())
            || bounds.home.as_deref() == Some(at.as_str())
            || bounds.home.as_deref() == Some(up.as_str())
            || up == at;
        // Nor across file systems, as git does not look for a repository there.
        if ends || device.is_some() && looks.device(&up).await != device {
            break;
        }
        at = up;
    }
    let alone = bounds.home.as_deref() != Some(start);
    Ok((
        alone.then(|| start.to_owned()).into_iter().collect(),
        start.to_owned(),
    ))
}

/// The root of the repository whose top is `top`: that of the checkout a worktree is of, where
/// its `.git` says so.
async fn root(looks: &dyn Looks, top: &str) -> Result<String, Failure> {
    let dot = paths::join(top, ".git");
    if looks.is(&dot).await? != Is::File {
        return Ok(top.to_owned());
    }
    let Ok(said) = looks.read(&dot, 4096).await else {
        return Ok(top.to_owned());
    };
    let said = String::from_utf8_lossy(&said);
    let Some(gitdir) = said.lines().find_map(|one| one.strip_prefix("gitdir:")) else {
        return Ok(top.to_owned());
    };
    let gitdir = paths::normal(&paths::join(top, gitdir.trim()));
    let Ok(common) = looks.read(&paths::join(&gitdir, "commondir"), 4096).await else {
        return Ok(top.to_owned());
    };
    let common = String::from_utf8_lossy(&common);
    let common = paths::normal(&paths::join(&gitdir, common.trim()));
    if paths::name(&common) != ".git" || looks.is(&common).await? != Is::Dir {
        return Ok(top.to_owned());
    }
    Ok(paths::parent(&common))
}

/// Where a path under `top` leads, its links followed while they stay under it.
enum Led {
    Nothing,
    To(String, Is),
    /// A link on the way leads out of `top`.
    Out,
}

async fn leads(looks: &dyn Looks, top: &str, path: &str) -> Result<Led, Failure> {
    let Some(within) = paths::relative(path, top) else {
        return Ok(Led::Out);
    };
    let mut at = top.to_owned();
    let mut hops = 0;
    let mut left: Vec<String> = within
        .split('/')
        .filter(|one| !one.is_empty())
        .rev()
        .map(str::to_owned)
        .collect();
    let mut is = Is::Dir;
    while let Some(part) = left.pop() {
        let next = paths::normal(&paths::join(&at, &part));
        if !paths::is_under(&next, top) {
            return Ok(Led::Out);
        }
        match looks.is(&next).await? {
            Is::Nothing => return Ok(Led::Nothing),
            Is::Link(target) => {
                hops += 1;
                let led = paths::normal(&paths::join(&at, &target));
                if hops > HOPS || !paths::is_under(&led, top) {
                    return Ok(Led::Out);
                }
                // What is left goes on from where the link leads.
                let rest = paths::relative(&led, top).unwrap_or_default();
                left.extend(
                    rest.split('/')
                        .filter(|one| !one.is_empty())
                        .rev()
                        .map(str::to_owned),
                );
                at = top.to_owned();
                is = Is::Dir;
            }
            other => {
                at = next;
                is = other;
            }
        }
    }
    Ok(Led::To(at, is))
}

/// What one launcher counts in one directory: each file or setting, as it is told, and its
/// digest, empty where it cannot be trusted. Nothing where it counts nothing.
async fn one(
    looks: &dyn Looks,
    top: &str,
    dir: &str,
    launcher: &Launcher,
) -> Result<Vec<(String, String)>, Failure> {
    let wants_dir = launcher.path.ends_with('/');
    let path = paths::normal(&paths::join(dir, launcher.path.trim_end_matches('/')));
    let Some(within) = paths::relative(&path, top) else {
        return Ok(Vec::new());
    };
    let shown = if wants_dir {
        format!("{within}/")
    } else {
        within.clone()
    };
    let digest = |what: &[&[u8]]| {
        let mut all = Sha256::new();
        all.update(within.as_bytes());
        for one in what {
            all.update([0]);
            all.update(one);
        }
        hex::encode(all.finalize())
    };
    let untrustable = |why: &str| Ok(vec![(format!("{shown} ({why})"), String::new())]);
    let (at, is) = match leads(looks, top, &path).await? {
        Led::Nothing => return Ok(Vec::new()),
        Led::Out => return untrustable(OUT),
        Led::To(at, is) => (at, is),
    };
    if wants_dir {
        if is != Is::Dir {
            return Ok(Vec::new());
        }
        return match tree(looks, top, &at).await {
            Err(_) => untrustable(UNREAD),
            Ok(Tree::Out) => untrustable(OUT),
            Ok(Tree::Over) => untrustable(OVER),
            Ok(Tree::Whole(tree)) if tree.is_empty() => Ok(Vec::new()),
            Ok(Tree::Whole(tree)) => Ok(vec![(shown.clone(), digest(&[b"d", &tree]))]),
        };
    }
    if is != Is::File {
        return Ok(Vec::new());
    }
    let Ok(content) = looks.read(&at, LARGEST).await else {
        return untrustable(UNREAD);
    };
    let keys = launcher.keys.as_deref().unwrap_or_default();
    if keys.is_empty() {
        return Ok(vec![(shown.clone(), digest(&[b"f", &content]))]);
    }
    let whole = digest(&[b"f", &content]);
    let Some(parsed) = crossing::parsed(&within, content) else {
        // What the CLI makes of it cannot be told: trusted as it is, whole.
        return Ok(vec![(format!("{shown} (not read as settings)"), whole)]);
    };
    // What each setting says, and nothing else of the file: a CLI that writes another setting
    // there is not asked about again, whichever harness's launchers name it.
    let held = keys.iter().filter(|key| crossing::holds(&parsed, key));
    let told = held.map(|key| {
        let picked = serde_json::to_string(&crossing::picked(&parsed, key)).unwrap_or_default();
        let said = format!("{shown}: {key}");
        (said, digest(&[b"k", key.as_bytes(), picked.as_bytes()]))
    });
    Ok(told.collect())
}

/// Why a file or directory cannot be trusted as it is.
const OUT: &str = "a link out of the repository";
const UNREAD: &str = "could not be read";
const OVER: &str = "too large to be trusted";

/// What a directory holds, as far as it may be trusted.
enum Tree {
    /// Each path within it in order, with what a file holds and where a link points; empty for
    /// an empty one.
    Whole(Vec<u8>),
    /// A link in it leads out of the repository.
    Out,
    /// It holds more, or deeper, than is read.
    Over,
}

/// What a directory under `top` holds, whole, the links in it followed while they stay under
/// `top`.
async fn tree(looks: &dyn Looks, top: &str, dir: &str) -> Result<Tree, Failure> {
    let mut said = Vec::new();
    // Each directory left: its path within `dir`, where it is, and how deep.
    let mut left = vec![(String::new(), dir.to_owned(), 0)];
    let mut many = 0;
    while let Some((within, real, deep)) = left.pop() {
        let mut entries = looks.list(&real).await?;
        entries.sort_by(|one, other| one.0.cmp(&other.0));
        // Depth first, in order.
        let mut deeper = Vec::new();
        for (name, is) in entries {
            many += 1;
            if many > MOST {
                return Ok(Tree::Over);
            }
            let path = paths::join(&within, &name);
            let mut at = paths::join(&real, &name);
            said.extend_from_slice(path.as_bytes());
            let mut is = is;
            if let Is::Link(target) = &is {
                said.extend_from_slice(b"\0l\0");
                said.extend_from_slice(target.as_bytes());
                (at, is) = match leads(looks, top, &at).await? {
                    Led::Out => return Ok(Tree::Out),
                    Led::Nothing => (at, Is::Nothing),
                    Led::To(at, is) => (at, is),
                };
            }
            match is {
                Is::File => {
                    let content = looks.read(&at, LARGEST).await?;
                    said.extend_from_slice(b"\0f\0");
                    said.extend_from_slice(Sha256::digest(&content).as_slice());
                }
                Is::Dir if deep < DEEPEST => {
                    said.extend_from_slice(b"\0d");
                    deeper.push((path, at, deep + 1));
                }
                Is::Dir => return Ok(Tree::Over),
                Is::Link(_) | Is::Other | Is::Nothing => said.extend_from_slice(b"\0o"),
            }
            said.push(b'\n');
        }
        left.extend(deeper.into_iter().rev());
    }
    Ok(Tree::Whole(said))
}

/// How a machine is named in the settings, as `-e` of `hmz run` writes it: "" for this one.
pub(crate) fn machine(driver: &str, provider: &str) -> String {
    match provider {
        "" => driver.to_owned(),
        provider => format!("{driver}@{provider}"),
    }
}

/// Refuses a session whose project holds what its harness's launchers count, where the user has
/// not trusted each of those as it is now. Work on another machine whose CLI runs here or on a
/// third is left to [`crossing`], which refuses such settings whatever is trusted.
pub(crate) async fn refuses(
    controller: Option<&std::sync::Arc<dyn crate::seam::reach::Controller>>,
    harness: &str,
    launchers: &[Launcher],
    at: (&crate::seam::spot::Spot, &crate::wire::harness::Runs),
    settings: &std::path::Path,
) -> Result<(), Failure> {
    let placement = at.0;
    let Some((env, looked)) = of(controller, launchers, at).await else {
        return Ok(());
    };
    let on = match env.as_str() {
        "" => String::new(),
        env => format!(" on {env}"),
    };
    let looked = looked.map_err(|why| {
        let why = format!(
            "{harness} is not started{on}: the project settings of {} could not be read ({})",
            placement.workdir, why.message
        );
        Failure::new(UNTRUSTED, why)
    })?;
    if looked.found.is_empty() {
        return Ok(());
    }
    let path = settings.to_owned();
    let held = tokio::task::spawn_blocking(move || crate::store::settings::read(&path));
    let held = held.await.unwrap_or_default();
    let untrusted = looked.untrusted(&held, &env);
    if untrusted.is_empty() {
        return Ok(());
    }
    let (start, root) = (&looked.start, &looked.root);
    let untrustable = looked.untrustable();
    if !untrustable.is_empty() {
        return Err(Failure::new(
            UNTRUSTED,
            format!(
                "{harness} is not started in {start}{on}: these project settings of {root} cannot \
                 be trusted as they are ({}).",
                untrustable.join("; ")
            ),
        ));
    }
    let trust = match env.as_str() {
        "" => format!("hmz env trust {start}"),
        env => format!("hmz env trust --env {env} {start}"),
    };
    Err(Failure::new(
        UNTRUSTED,
        format!(
            "{harness} is not started in {start}{on}: these project settings of {root} are not \
             trusted as they are now ({}). Trust them with `{trust}`.",
            untrusted.join("; ")
        ),
    ))
}

/// The machine a session's project is looked at on ("" this one), and what is found there; None
/// where it is not looked at.
async fn of(
    controller: Option<&std::sync::Arc<dyn crate::seam::reach::Controller>>,
    launchers: &[Launcher],
    (placement, runs): (&crate::seam::spot::Spot, &crate::wire::harness::Runs),
) -> Option<(String, Result<Looked, Failure>)> {
    use crate::wire::harness::Whither;
    if launchers.is_empty() {
        return None;
    }
    match &placement.anchor {
        None => Some((String::new(), here(&placement.workdir, launchers).await)),
        Some(anchor) if runs.whither == Whither::There => {
            let env = machine(&placement.driver, &placement.provider);
            let looked = far(controller, placement, &anchor.target, &runs.cwd, launchers).await;
            Some((env, looked))
        }
        Some(_) => None,
    }
}

/// Trusts, as `folders.trust` does, the project settings a session would be refused for: for the
/// tests of what comes after the check.
#[cfg(test)]
pub(crate) async fn trusts_as_they_are(
    controller: Option<&std::sync::Arc<dyn crate::seam::reach::Controller>>,
    launchers: &[Launcher],
    at: (&crate::seam::spot::Spot, &crate::wire::harness::Runs),
    settings: &std::path::Path,
) {
    let (env, looked) = of(controller, launchers, at).await.unwrap();
    let looked = looked.unwrap();
    let change = move |held: &mut Value| {
        trusts(held, &env, &looked);
        Ok(())
    };
    crate::store::settings::update_settings(settings, change)
        .await
        .unwrap();
}

/// What is counted of a directory of this machine.
async fn here(workdir: &str, launchers: &[Launcher]) -> Result<Looked, Failure> {
    let at = workdir.to_owned();
    let whole = tokio::task::spawn_blocking(move || std::fs::canonicalize(at));
    let whole = whole.await.map_err(|why| Failure::unanswered(&why))?;
    let whole = whole.map_err(|why| Failure::new("EnvError", why.to_string()))?;
    let bounds = Bounds {
        home: crate::places::home().map(|one| one.to_string_lossy().into_owned()),
        top: None,
    };
    looked(&Here, &whole.to_string_lossy(), &bounds, launchers).await
}

/// What is counted of the work of a session on another machine, through an anchor opened on it:
/// from `cwd`, where the CLI works as that machine names it.
async fn far(
    controller: Option<&std::sync::Arc<dyn crate::seam::reach::Controller>>,
    placement: &crate::seam::spot::Spot,
    target: &str,
    cwd: &str,
    launchers: &[Launcher],
) -> Result<Looked, Failure> {
    use super::site::Site;
    let none = || Failure::refused(503, "There is no coganchor controller to reach it by.");
    let session = controller.ok_or_else(none)?.open().await?;
    let site = Site::of(placement, target);
    // Where the machine's own path of the work is known, the whole machine is looked at by it,
    // up to the root of its repository, as `folders.trust` looks there; else the workspace
    // alone, by its name here.
    let whole = cwd.starts_with('/');
    let (everything, own) = ([("/", "/")], site.exports());
    let exports: &[(&str, &str)] = if whole { &everything } else { &own };
    let opened = crate::coganchor::anchor::Anchor::open(&session, target, exports, None).await;
    let anchor = match opened {
        Ok(anchor) => anchor,
        Err(why) => {
            session.close();
            return Err(why);
        }
    };
    let (start, bounds) = if whole {
        (cwd.to_owned(), Bounds::default())
    } else {
        let top = Some(site.named.clone());
        (site.at(), Bounds { home: None, top })
    };
    let mut looked = looked(&Far(&anchor), &start, &bounds, launchers).await;
    anchor.close().await;
    session.close();
    if !whole && let Ok(looked) = &mut looked {
        let there = |at: &str| {
            let within = paths::relative(at, &site.named).unwrap_or_default();
            paths::join(&site.real, &within)
        };
        looked.root = there(&looked.root);
        looked.start = there(&looked.start);
    }
    looked
}

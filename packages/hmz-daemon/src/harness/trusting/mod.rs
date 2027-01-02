//! Whether the user trusts the project settings that a session's CLI would read: the files that
//! its harness's launchers name, from the session's directory up to its repository's root, or up
//! to the machine's root where it is in none, the home's own files excepted.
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
/// How many names are listed of such a directory at most, those left out with them.
const LISTED: usize = 16 * MOST;
/// The directories a tool keeps among the code of a directory, and changes as it is used: its
/// version control and bytecode. None of it is counted, nor read; nor bytecode's files.
const KEPT: [&str; 4] = [".git", ".hg", ".svn", "__pycache__"];
/// And its dependencies and environments, but in a directory a CLI reads prompts from however
/// deep: of commands, or of subagents.
const INSTALLED: [&str; 3] = ["node_modules", ".venv", "venv"];
const READ_DEEP: [&str; 3] = ["command", "commands", "agents"];

/// Whether an entry below a directory is left out of it: `installed` where what is installed
/// is too.
fn kept((name, is): &(String, Is), installed: bool) -> bool {
    let name = name.as_str();
    match is {
        Is::Dir => KEPT.contains(&name) || (installed && INSTALLED.contains(&name)),
        Is::File => name.ends_with(".pyc"),
        _ => false,
    }
}
/// How much is read at most in one look.
const MOST_READ: usize = 64 << 20;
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

/// How far up a look goes.
#[derive(Debug, Clone, Default)]
pub(crate) struct Bounds {
    /// The home of the user there, whose own files are never counted: the CLI reads them as the
    /// user's whatever the project.
    pub home: Option<String>,
    /// As far up as may be looked, where less than the whole machine may.
    pub top: Option<String>,
    /// Where what is looked at is not where its machine has it: the directory as it is looked
    /// at, and as that machine names it, which a whole path is told by.
    pub named: Option<(String, String)>,
}

impl Bounds {
    /// Those of this machine, its home as it is, links resolved.
    pub(crate) fn here() -> Self {
        let home = crate::places::home().map(|one| {
            let whole = std::fs::canonicalize(&one).unwrap_or(one);
            paths::normal(&whole.to_string_lossy())
        });
        Self {
            home,
            ..Self::default()
        }
    }
}

/// What the launchers count of a project, from `start` (absolute, normal) up to its
/// repository's root, or up to the machine's root where it is in none. A machine that cannot be
/// asked fails it.
pub(crate) async fn looked(
    looks: &dyn Looks,
    start: &str,
    bounds: &Bounds,
    launchers: &[Launcher],
) -> Result<Looked, Failure> {
    let start = paths::normal(start);
    let walk = directories(looks, &start, bounds).await?;
    let mut looked = Looked {
        start: start.clone(),
        root: walk.root.clone(),
        found: BTreeMap::new(),
    };
    let mut left = MOST_READ;
    for place in &walk.places {
        for launcher in launchers {
            let found = one(looks, place, &walk, launcher, &mut left).await?;
            looked.found.extend(found);
        }
    }
    Ok(looked)
}

/// One directory looked in, and the one no link from it may lead out of.
struct Place {
    dir: String,
    bound: String,
}

/// The directories looked in, nearest first, the top of the repository `start` is in, or
/// `start` where it is in none, and the root it is trusted by.
struct Walk {
    places: Vec<Place>,
    top: String,
    root: String,
    named: Option<(String, String)>,
}

impl Walk {
    /// How a path is told: within the top, or whole, as its machine names it.
    fn told(&self, path: &str) -> String {
        if let Some(within) = paths::relative(path, &self.top) {
            return within;
        }
        let Some((looked_at, real)) = &self.named else {
            return path.to_owned();
        };
        match paths::relative(path, looked_at) {
            Some(within) => paths::join(real, &within),
            None => path.to_owned(),
        }
    }
}

/// Each directory from `start` up to the top of the repository it is in, and none above it:
/// every one up to the machine's root where it is in none, a `.git` that git would not take
/// being passed over. Each as far as it may be looked, and never the home.
async fn directories(looks: &dyn Looks, start: &str, bounds: &Bounds) -> Result<Walk, Failure> {
    let mut ups = Vec::new();
    let mut at = start.to_owned();
    let found = loop {
        ups.push(at.clone());
        // One that git would not take is passed over, for one above that it does.
        if looks.is(&paths::join(&at, ".git")).await? != Is::Nothing
            && let (root, true) = root(looks, &at).await?
        {
            break Some((at, root));
        }
        let up = paths::parent(&at);
        if up == at || bounds.top.as_deref() == Some(at.as_str()) {
            break None;
        }
        at = up;
    };
    let alone = |dir: String| Place {
        bound: dir.clone(),
        dir,
    };
    let (top, root, mut places) = match found {
        None => (
            start.to_owned(),
            start.to_owned(),
            ups.into_iter().map(alone).collect(),
        ),
        Some((top, root)) => {
            let under = |dir: String| Place {
                dir,
                bound: top.clone(),
            };
            let places: Vec<Place> = ups.into_iter().map(under).collect();
            (top, root, places)
        }
    };
    places.retain(|one| bounds.home.as_deref() != Some(one.dir.as_str()));
    let named = bounds.named.clone();
    Ok(Walk {
        places,
        top,
        root,
        named,
    })
}

/// The root of the repository whose top is `top`, and whether git takes it for one: that of the
/// checkout a worktree is of, where its `.git` names a directory among that checkout's
/// worktrees, which names it back, as git makes them. A `.git` that names any other place than
/// one of those, or than a submodule's in the checkout of a directory above, is taken for none,
/// and that place is never looked at.
async fn root(looks: &dyn Looks, top: &str) -> Result<(String, bool), Failure> {
    let own = |plain: bool| Ok((top.to_owned(), plain));
    let dot = paths::join(top, ".git");
    match looks.is(&dot).await? {
        Is::Dir => return own(true),
        Is::File => {}
        _ => return own(false),
    }
    let Some(gitdir) = named(looks, &dot, top).await else {
        return own(false);
    };
    let up = paths::parent(&gitdir);
    let common = paths::parent(&up);
    if paths::name(&common) == ".git" && paths::name(&up) == "worktrees" {
        let is_dir = |at: String| async move { looks.is(&at).await.map(|is| is == Is::Dir) };
        if !is_dir(common.clone()).await? || !is_dir(gitdir.clone()).await? {
            return own(false);
        }
        let back = named(looks, &paths::join(&gitdir, "gitdir"), &gitdir).await;
        if back.as_deref() != Some(dot.as_str()) {
            return own(true);
        }
        return Ok((paths::parent(&common), true));
    }
    let Some((checkout, _)) = gitdir.split_once("/.git/modules/") else {
        return own(false);
    };
    let checkout = if checkout.is_empty() { "/" } else { checkout };
    if !paths::is_under(top, checkout) || top == checkout {
        return own(false);
    }
    own(looks.is(&gitdir).await? == Is::Dir)
}

/// The path a file of git's names on its first line, after `gitdir:` where it says that, from
/// `from` where it is relative.
async fn named(looks: &dyn Looks, file: &str, from: &str) -> Option<String> {
    let said = looks.read(file, 4096).await.ok()?;
    let said = String::from_utf8(said).ok()?;
    let line = said.lines().next()?;
    let path = if file.ends_with("/.git") {
        line.strip_prefix("gitdir:")?
    } else {
        line
    };
    let path = path.trim();
    (!path.is_empty()).then(|| paths::normal(&paths::join(from, path)))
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

/// What one launcher counts in one directory: each file or setting, as it is told from `top` or
/// by its whole path where it is not under it, and its digest, empty where it cannot be trusted.
/// Nothing where it counts nothing. What is read is taken from what is `left` to read.
async fn one(
    looks: &dyn Looks,
    place: &Place,
    walk: &Walk,
    launcher: &Launcher,
    left: &mut usize,
) -> Result<Vec<(String, String)>, Failure> {
    let wants_dir = launcher.path.ends_with('/');
    let path = paths::normal(&paths::join(
        &place.dir,
        launcher.path.trim_end_matches('/'),
    ));
    if !paths::is_under(&path, &place.bound) {
        return Ok(Vec::new());
    }
    let told = walk.told(&path);
    let shown = if wants_dir { format!("{told}/") } else { told };
    let digest = |what: &[&[u8]]| {
        let mut all = Sha256::new();
        all.update(shown.as_bytes());
        for one in what {
            all.update([0]);
            all.update(one);
        }
        hex::encode(all.finalize())
    };
    let untrustable = |why: &str| Ok(vec![(format!("{shown} ({why})"), String::new())]);
    let (at, is) = match leads(looks, &place.bound, &path).await? {
        Led::Nothing => return Ok(Vec::new()),
        Led::Out => return untrustable(OUT),
        Led::To(at, is) => (at, is),
    };
    if wants_dir {
        if is != Is::Dir {
            return Ok(Vec::new());
        }
        let installed = !READ_DEEP.contains(&paths::name(&path));
        return match tree(looks, &place.bound, &at, installed, left).await {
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
    let content = match read(looks, &at, left).await {
        Ok(Some(content)) => content,
        Ok(None) => return untrustable(OVER),
        Err(_) => return untrustable(UNREAD),
    };
    let keys = launcher.keys.as_deref().unwrap_or_default();
    let whole = digest(&[b"f", &content]);
    if keys.is_empty() {
        return Ok(vec![(shown.clone(), whole)]);
    }
    let Some(parsed) = crossing::parsed(&path, content) else {
        // What the CLI makes of it cannot be told: trusted as it is, whole.
        return Ok(vec![(format!("{shown} (not read as settings)"), whole)]);
    };
    // What each setting says, all of what holds it where it is named by a `*`, and nothing else
    // of the file: a CLI that writes another setting there is not asked about again, whichever
    // harness's launchers name it.
    let held = keys.iter().filter(|key| crossing::holds(&parsed, key));
    let told = held.map(|key| {
        let counted = match key.find('*') {
            Some(at) => key[..at].trim_end_matches('.'),
            None => key,
        };
        let picked = match counted {
            "" => vec![&parsed],
            counted => crossing::picked(&parsed, counted),
        };
        let picked = serde_json::to_string(&picked).unwrap_or_default();
        let said = format!("{shown}: {key}");
        (said, digest(&[b"k", key.as_bytes(), picked.as_bytes()]))
    });
    Ok(told.collect())
}

/// A file, whole, of no more than is left to read and than [`LARGEST`]; None where it is more.
async fn read(looks: &dyn Looks, path: &str, left: &mut usize) -> Result<Option<Vec<u8>>, Failure> {
    match looks.read(path, LARGEST.min(*left)).await {
        Ok(content) => {
            *left -= content.len();
            Ok(Some(content))
        }
        Err(why) if why.kind == looks::TOO_LARGE => Ok(None),
        Err(why) => Err(why),
    }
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
/// `top`, and what a tool keeps in it left out.
async fn tree(
    looks: &dyn Looks,
    top: &str,
    dir: &str,
    installed: bool,
    left: &mut usize,
) -> Result<Tree, Failure> {
    let mut said = Vec::new();
    // Each directory left: its path within `dir`, where it is, and how deep.
    let mut pending = vec![(String::new(), dir.to_owned(), 0)];
    let (mut many, mut listed) = (0, 0);
    while let Some((within, real, deep)) = pending.pop() {
        let all = looks.list(&real, MOST.min(LISTED - listed)).await?;
        listed += all.len();
        if all.len() > MOST || listed > LISTED {
            return Ok(Tree::Over);
        }
        // What is directly in `dir` is the launcher's own, whatever it is called.
        let mut entries: Vec<_> = all
            .into_iter()
            .filter(|one| deep == 0 || !kept(one, installed))
            .collect();
        many += entries.len();
        if many > MOST {
            return Ok(Tree::Over);
        }
        entries.sort_by(|one, other| one.0.cmp(&other.0));
        // Depth first, in order.
        let mut deeper = Vec::new();
        for (name, is) in entries {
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
                    let Some(content) = read(looks, &at, left).await? else {
                        return Ok(Tree::Over);
                    };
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
        pending.extend(deeper.into_iter().rev());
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

/// Refuses a session whose CLI runs on the machine of its work, where its project holds what its
/// harness's launchers count and the user has not trusted each of those as it is now. A CLI
/// apart from its work, whichever machine either is on, is left to [`crossing`], which refuses
/// what launchers not named for trust alone count there, whatever is trusted. `there` is the home
/// of the user of the machine of the work, where it runs there and is known.
pub(crate) async fn refuses(
    controller: Option<&std::sync::Arc<dyn crate::seam::reach::Controller>>,
    harness: &str,
    launchers: &[Launcher],
    at: (
        &crate::seam::spot::Spot,
        &crate::wire::harness::Runs,
        Option<&str>,
    ),
    settings: &std::path::Path,
) -> Result<(), Failure> {
    let placement = at.0;
    let Some((env, looked)) = of(controller, launchers, at).await else {
        return Ok(());
    };
    let on = match env.as_str() {
        "" => String::new(),
        env => format!(" on {}", shown(env)),
    };
    let looked = looked.map_err(|why| {
        let why = format!(
            "{harness} is not started{on}: the project settings of {} could not be read ({})",
            shown(&placement.workdir),
            shown(&why.message)
        );
        Failure::new(
            crate::wire::harness::ErrorKind::HarnessDropped.as_str(),
            why,
        )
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
    let (start, root) = (shown(&looked.start), shown(&looked.root));
    let listed = |all: &[String]| {
        let all: Vec<String> = all.iter().map(|one| shown(one)).collect();
        all.join("; ")
    };
    let untrustable = looked.untrustable();
    let rest: Vec<String> = untrusted
        .into_iter()
        .filter(|one| !untrustable.contains(one))
        .collect();
    if !untrustable.is_empty() {
        let mut why = format!(
            "{harness} is not started in {start}{on}: these project settings of {root} cannot be \
             trusted as they are ({})",
            listed(&untrustable)
        );
        if !rest.is_empty() {
            let more = format!(
                ", and these are not trusted as they are now ({})",
                listed(&rest)
            );
            why.push_str(&more);
        }
        why.push('.');
        return Err(Failure::new(UNTRUSTED, why));
    }
    let trust = match env.as_str() {
        "" => format!("hmz env trust {}", quoted(&looked.start)),
        env => format!(
            "hmz env trust --env {} {}",
            quoted(env),
            quoted(&looked.start)
        ),
    };
    Err(Failure::new(
        UNTRUSTED,
        format!(
            "{harness} is not started in {start}{on}: these project settings of {root} are not \
             trusted as they are now ({}). Trust them with `{trust}`.",
            listed(&rest)
        ),
    ))
}

/// Whether a character is one that a terminal or a page takes for an order rather than shows: of
/// control (C0, DEL, C1), or one that turns the direction of text or shows as nothing.
fn is_control(one: char) -> bool {
    matches!(
        u32::from(one),
        0..=0x1f | 0x7f..=0x9f | 0x61c | 0x200b..=0x200f | 0x2028..=0x202e | 0x2060..=0x2069 | 0xfeff
    )
}

/// A text as a message shows it: each such character by its code, as `\x1b` or `\u202e`.
pub(crate) fn shown(text: &str) -> String {
    let mut said = String::with_capacity(text.len());
    for one in text.chars() {
        match u32::from(one) {
            code @ ..=0xff if is_control(one) => said.push_str(&format!("\\x{code:02x}")),
            code if is_control(one) => said.push_str(&format!("\\u{code:04x}")),
            _ => said.push(one),
        }
    }
    said
}

/// A word as a POSIX shell takes it back: as it is, between single quotes, or, where it holds a
/// character that is not shown, as `$'...'` with each such by its code.
pub(crate) fn quoted(word: &str) -> String {
    let plain = |one: char| one.is_ascii_alphanumeric() || "/._-+,:@%=".contains(one);
    if !word.is_empty() && word.chars().all(plain) {
        return word.to_owned();
    }
    if !word.chars().any(is_control) {
        return format!("'{}'", word.replace('\'', r"'\''"));
    }
    let mut said = String::from("$'");
    for one in word.chars() {
        match one {
            '\\' => said.push_str(r"\\"),
            '\'' => said.push_str(r"\'"),
            one if u32::from(one) < 0x80 && is_control(one) => {
                said.push_str(&format!("\\x{:02x}", u32::from(one)));
            }
            one if is_control(one) => said.push_str(&format!("\\u{:04x}", u32::from(one))),
            one => said.push(one),
        }
    }
    said.push('\'');
    said
}

/// The machine a session's project is looked at on ("" this one), and what is found there; None
/// where it is not looked at.
async fn of(
    controller: Option<&std::sync::Arc<dyn crate::seam::reach::Controller>>,
    launchers: &[Launcher],
    (placement, runs, there): (
        &crate::seam::spot::Spot,
        &crate::wire::harness::Runs,
        Option<&str>,
    ),
) -> Option<(String, Result<Looked, Failure>)> {
    // A CLI apart from its work is refused as its crossing is, and no more.
    if launchers.is_empty() || crossing::apart(placement, runs) {
        return None;
    }
    match &placement.anchor {
        None => Some((String::new(), here(&placement.workdir, launchers).await)),
        Some(anchor) => {
            let env = machine(&placement.driver, &placement.provider);
            let at = (anchor.target.as_str(), runs.cwd.as_str(), there);
            let looked = far(controller, placement, at, launchers).await;
            Some((env, looked))
        }
    }
}

/// Trusts, as `folders.trust` does, the project settings a session would be refused for: for the
/// tests of what comes after the check.
#[cfg(test)]
pub(crate) async fn trusts_as_they_are(
    controller: Option<&std::sync::Arc<dyn crate::seam::reach::Controller>>,
    launchers: &[Launcher],
    at: (
        &crate::seam::spot::Spot,
        &crate::wire::harness::Runs,
        Option<&str>,
    ),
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
    looked(&Here, &whole.to_string_lossy(), &Bounds::here(), launchers).await
}

/// What is counted of the work of a session on another machine, through an anchor opened on it:
/// from `cwd`, where the CLI works as that machine names it, whose user's home is `home` where
/// that is known.
async fn far(
    controller: Option<&std::sync::Arc<dyn crate::seam::reach::Controller>>,
    placement: &crate::seam::spot::Spot,
    (target, cwd, home): (&str, &str, Option<&str>),
    launchers: &[Launcher],
) -> Result<Looked, Failure> {
    use super::site::Site;
    let none = || Failure::refused(503, "There is no coganchor controller to reach it by.");
    let home = home.filter(|one| one.starts_with('/'));
    let cwd = match (paths::under_home(cwd), home) {
        (Some(within), Some(home)) => paths::join(home, &within),
        _ => cwd.to_owned(),
    };
    let session = controller.ok_or_else(none)?.open().await?;
    let site = Site::of(placement, target);
    // Where the machine's own path of the work is known, the whole machine is looked at by it,
    // as `folders.trust` looks there; else the workspace alone, by its name here.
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
    let home = home.map(paths::normal);
    let (start, bounds) = if whole {
        let bounds = Bounds {
            home,
            ..Bounds::default()
        };
        (cwd.clone(), bounds)
    } else {
        let bounds = Bounds {
            top: Some(site.named.clone()),
            named: Some((site.named.clone(), site.real.clone())),
            ..Bounds::default()
        };
        (site.at(), bounds)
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

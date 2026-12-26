//! The places flows are kept in.

use std::collections::{BTreeMap, HashSet};
use std::fs;
use std::io::ErrorKind;
use std::path::{Path, PathBuf};

use super::manifests::{MANIFEST, read};
pub use super::manifests::{Manifest, Package};
use super::naming::{LOCAL, OFFICIAL, USER, is_mine, is_verse};
use crate::places::Places;

pub const ARCHIVES: [&str; 5] = [".zip", ".tar", ".tar.gz", ".tgz", ".tar.xz"];

/// One place flows come from: a flowverse, or the flows of somebody's own.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Verse {
    pub name: String,
    /// Where it is fetched from, or "" for one that is fetched from nowhere.
    pub url: String,
    /// The directory its flows are run from.
    pub holds: PathBuf,
    /// Whether what it lists is on this machine.
    pub is_fetched: bool,
}

/// A directory or an archive passed over, and why.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Skipped {
    pub at: PathBuf,
    pub why: String,
}

/// What a directory of flows holds, in the order it was searched.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Held {
    /// Each where it is, the first of an id where two share one.
    pub flows: Vec<(PathBuf, Package)>,
    /// The refs to a flowverse, each with its URL.
    pub refs: Vec<(PathBuf, String)>,
    pub skipped: Vec<Skipped>,
}

/// What is known of the places flows are kept in. Nothing of it runs or fetches anything.
pub trait Shelves: Send + Sync {
    /// Every place, in the order its flows are offered.
    fn verses(&self, workspace: &Path) -> Vec<Verse>;
    /// What a directory holds, searched all the way down. One of somebody's own may hold refs.
    fn held(&self, under: &Path, mine: bool) -> Held;
    /// The directory of a flow: itself, or where an archive of one is unpacked.
    fn opened(&self, at: &Path) -> Result<PathBuf, String>;
    /// What the `hmz.toml` of a directory says.
    fn read(&self, at: &Path) -> Result<Manifest, String>;
    /// Whether a flowverse lists a flow, installed or not.
    fn lists(&self, verse: &Verse, flow: &str) -> bool;
}

/// The places on this machine's disk, read as they stand. An archive is told of and not opened,
/// and what a flowverse lists beside what is installed out of it is not known. Any clone of a
/// flowverse is taken for one of the URL it has now.
pub struct OnDisk {
    places: Places,
}

impl OnDisk {
    pub fn new(places: &Places) -> Self {
        let places = places.clone();
        Self { places }
    }

    /// The flowverses named by a ref among somebody's own flows, the user's before a workspace's.
    fn pointed(&self, workspace: &Path) -> BTreeMap<String, Verse> {
        let mut found = BTreeMap::new();
        for mine in [self.mine(USER, workspace), self.mine(LOCAL, workspace)] {
            let mut refs = self.held(&mine, true).refs;
            refs.sort_by_key(|(at, _)| (at.components().count(), at.clone()));
            for (at, url) in refs {
                let name = at
                    .file_name()
                    .unwrap_or_default()
                    .to_string_lossy()
                    .into_owned();
                if is_verse(&name) && ![OFFICIAL, LOCAL, USER].contains(&name.as_str()) {
                    found.entry(name.clone()).or_insert_with(|| {
                        let is_fetched = self.is_fetched(&name, &url, &at);
                        self.verse(name, url, is_fetched)
                    });
                }
            }
        }
        found
    }

    fn mine(&self, verse: &str, workspace: &Path) -> PathBuf {
        if verse == LOCAL {
            workspace.join(".hmz").join("flows")
        } else {
            self.places.flows_dir()
        }
    }

    fn verse(&self, name: String, url: String, is_fetched: bool) -> Verse {
        Verse {
            holds: self.places.flowverses_dir().join(&name).join("installed"),
            name,
            url,
            is_fetched,
        }
    }

    fn is_fetched(&self, name: &str, url: &str, base: &Path) -> bool {
        let kept = self.places.flowverses_dir().join(name);
        let any = |under: &str, has: &dyn Fn(&Path) -> bool| {
            children(&kept.join(under)).iter().any(|at| has(at))
        };
        if url.starts_with("git+") {
            any("clones", &|at| at.join(".git").exists())
        } else if url.contains("://") {
            any("downloads", &|at| !children(at).is_empty())
        } else {
            base.join(expanded(url)).exists()
        }
    }
}

impl Shelves for OnDisk {
    fn verses(&self, workspace: &Path) -> Vec<Verse> {
        let official = "git+https://github.com/humanfia/flowverse";
        let is_fetched = self.is_fetched(OFFICIAL, official, Path::new(""));
        let mut all = vec![self.verse(OFFICIAL.into(), official.into(), is_fetched)];
        all.extend(self.pointed(workspace).into_values());
        // One nothing names any more still has its installed flows on offer.
        for at in children(&self.places.flowverses_dir()) {
            let name = at
                .file_name()
                .unwrap_or_default()
                .to_string_lossy()
                .into_owned();
            let is_taken = all.iter().any(|one| one.name == name) || is_mine(&name);
            if at.is_dir() && !is_taken && is_verse(&name) {
                all.push(self.verse(name, String::new(), false));
            }
        }
        all.extend([LOCAL, USER].map(|name| Verse {
            name: name.to_owned(),
            url: String::new(),
            holds: self.mine(name, workspace),
            is_fetched: true,
        }));
        all
    }

    fn held(&self, under: &Path, mine: bool) -> Held {
        let mut held = Held::default();
        let root = fs::canonicalize(under).unwrap_or_else(|_| under.to_owned());
        let mut found = Vec::new();
        walk(under, &root, &mut HashSet::new(), &mut found);
        for at in found {
            let said = if at.is_dir() {
                self.read(&at)
            } else {
                Err("an archive is not read here yet".to_owned())
            };
            let why = match said {
                Err(why) => why,
                Ok(Manifest::Flow(flow)) => {
                    let first = held.flows.iter().find(|one| one.1.id == flow.id);
                    match first {
                        Some((first, _)) => {
                            format!("{} is a flow called {} already", first.display(), flow.id)
                        }
                        None => {
                            held.flows.push((at, flow));
                            continue;
                        }
                    }
                }
                Ok(Manifest::Ref { of, url }) if mine && of == "flowverse" => {
                    held.refs.push((at, url));
                    continue;
                }
                Ok(Manifest::Ref { of, .. }) if mine && of == "flow" => {
                    "a ref to a flow is followed only inside a flowverse".to_owned()
                }
                Ok(Manifest::Ref { of, .. }) => not_taken(&format!("ref to {}", a(&of)), mine),
                Ok(Manifest::Other(kind)) => not_taken(&kind, mine),
            };
            held.skipped.push(Skipped { at, why });
        }
        held
    }

    fn opened(&self, at: &Path) -> Result<PathBuf, String> {
        if at.is_dir() {
            return Ok(at.to_owned());
        }
        Err(if is_archive(at) {
            format!(
                "{} is an archive, which is not opened here yet",
                at.display()
            )
        } else {
            let kinds = ARCHIVES.join(", ");
            format!(
                "{} is neither a directory nor an archive: {kinds}",
                at.display()
            )
        })
    }

    fn read(&self, at: &Path) -> Result<Manifest, String> {
        let held = at.join(MANIFEST);
        let text = fs::read_to_string(&held).map_err(|why| match why.kind() {
            ErrorKind::NotFound => format!("{} has no {MANIFEST}", at.display()),
            ErrorKind::InvalidData => format!("{} is not UTF-8", held.display()),
            _ => format!("{} could not be read: {why}", held.display()),
        })?;
        read(&text)
    }

    fn lists(&self, _verse: &Verse, _flow: &str) -> bool {
        false
    }
}

fn not_taken(what: &str, mine: bool) -> String {
    let refs = ", a ref to a flow, a ref to a flowverse";
    let refs = if mine { refs } else { "" };
    format!("{} is not taken here, only flow{refs}", a(what))
}

fn a(said: &str) -> String {
    let article = if said.starts_with(['a', 'e', 'i', 'o', 'u']) {
        "an"
    } else {
        "a"
    };
    format!("{article} {said}")
}

/// A path as it was written, `~` expanded to the home directory.
pub fn expanded(said: &str) -> PathBuf {
    match (said.strip_prefix('~'), std::env::home_dir()) {
        (Some(rest), Some(home)) if rest.is_empty() || rest.starts_with('/') => {
            home.join(rest.trim_start_matches('/'))
        }
        _ => PathBuf::from(said),
    }
}

pub fn is_archive(at: &Path) -> bool {
    let name = at
        .file_name()
        .unwrap_or_default()
        .to_string_lossy()
        .to_lowercase();
    ARCHIVES.iter().any(|one| name.ends_with(one))
}

fn children(at: &Path) -> Vec<PathBuf> {
    let within = fs::read_dir(at).into_iter().flatten().flatten();
    let mut within: Vec<PathBuf> = within.map(|one| one.path()).collect();
    within.sort();
    within
}

/// Every directory with an `hmz.toml` and every archive, by name and depth first. What is under
/// one is not searched, and a link is followed out of the root only to one.
fn walk(at: &Path, root: &Path, seen: &mut HashSet<PathBuf>, found: &mut Vec<PathBuf>) {
    for child in children(at) {
        let name = child.file_name().unwrap_or_default().to_string_lossy();
        let Ok(real) = fs::canonicalize(&child) else {
            continue;
        };
        if name.starts_with(['.', '_']) || seen.contains(&real) {
            continue;
        }
        let is_entry = if real.is_dir() {
            real.join(MANIFEST).is_file()
        } else {
            real.is_file() && is_archive(&child)
        };
        if is_entry {
            seen.insert(real);
            found.push(child);
        } else if real.is_dir() && real.starts_with(root) {
            seen.insert(real);
            walk(&child, root, seen, found);
        }
    }
}

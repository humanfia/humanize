//! What a flowverse lists: the flows and env drivers it holds and those its refs name, each with
//! every version there is.

pub mod tags;
pub mod versions;

use std::collections::HashMap;
use std::path::{Path, PathBuf};

use self::tags::Tags;
use self::versions::Version;
use super::Catalog;
use super::archive::opened;
use super::download::download;
use super::git;
use super::manifest::{FILE, Manifest, Ref, read};
use super::names::{plain, quoted};
use super::scan::{Skipped, scan};
use super::source::{Source, is_within, kept_at, located, relative};
use super::verses::{Flowverse, TAGS};
use crate::api::workspace::resolved;
use crate::plugins::{EntryPoint, Kind, PluginManifest};

/// One flow or env driver, as a flowverse lists it.
#[derive(Debug, Clone)]
pub struct Listed {
    pub id: String,
    /// `flow` or `env-driver` for one the flowverse holds, `ref` for one it points at.
    pub kind: String,
    pub name: String,
    pub description: String,
    /// Where it is: the ref's URL, or the flowverse's own.
    pub url: String,
    /// The directory of the flowverse it is in, or "" for a ref.
    pub path: String,
    /// The directory or the archive of its `hmz.toml` in the flowverse.
    pub at: PathBuf,
    pub versions: Vec<Version>,
    /// Its entry points, which are not known of a ref whose default version is not here yet.
    pub entries: Vec<EntryPoint>,
}

/// Everything one flowverse lists, and what it could not.
#[derive(Debug, Clone, Default)]
pub struct Index {
    pub flows: Vec<Listed>,
    /// A flow and an env driver may share an id.
    pub drivers: Vec<Listed>,
    pub skipped: Vec<Skipped>,
    /// Why a ref is not listed, by whether it is to an env driver and the id it would have.
    unlisted: HashMap<(bool, String), String>,
    /// Why it lists nothing at all, or "".
    pub error: String,
}

/// One version of something a flowverse lists, on this machine.
pub struct Fetched {
    /// Its directory, which nobody writes into.
    pub at: PathBuf,
    pub commit: String,
    /// The directory it is in, of its repository or of the flowverse.
    pub path: String,
}

const DRIVER: &str = "env-driver";

impl Catalog {
    fn tags(&self, verse: &Flowverse) -> Tags {
        Tags::new(self.kept(&verse.name).join(TAGS), verse.refers())
    }

    /// Reads what a flowverse lists, as it was last fetched. The repositories its refs name are
    /// asked for their tags, once to a fetch of it, and nothing else is reached for.
    pub fn index(&self, verse: &Flowverse) -> Index {
        self.indexed(verse, true)
    }

    /// Whether a flowverse lists a flow, as far as that is known without asking any repository.
    pub fn lists(&self, verse: &Flowverse, id: &str) -> bool {
        let index = self.indexed(verse, false);
        index.flows.iter().any(|one| one.id == id)
    }

    /// `ask` where repositories may be asked for the tags that are not known yet.
    fn indexed(&self, verse: &Flowverse, ask: bool) -> Index {
        if verse.is_mine() {
            let mut skipped = self.held(&verse.at, true).skipped;
            let passed = self.passed_over().into_iter();
            skipped.extend(passed.filter(|one| one.at.starts_with(&verse.at)));
            return Index {
                skipped,
                ..Index::default()
            };
        }
        let broken = |error| Index {
            error,
            ..Index::default()
        };
        if !verse.fetched || verse.url.is_empty() {
            return broken(self.problem(verse));
        }
        let (root, said) = match self.described(verse) {
            Ok(said) => said,
            Err(why) => return broken(why),
        };
        let taken = ["flow", DRIVER];
        let (found, skipped) = scan(&root.join(&said.flows), &taken, &taken);
        let mut index = Index {
            skipped,
            ..Index::default()
        };
        let mut tags = self.tags(verse);
        let mut seen = HashMap::<(bool, String), PathBuf>::new();
        // Of a directory of somebody's own, what is written there is not only what is committed.
        let commit = match verse.kind() {
            "git" if ask => git::standing(&verse.at),
            _ => String::new(),
        };
        for one in found {
            let (driver, listed) = match one.manifest {
                Manifest::Package(held) => {
                    let mut listed = holds(*held, verse, &commit);
                    listed.path = relative(&one.at, &root);
                    listed.at = one.at;
                    (listed.kind == DRIVER, listed)
                }
                Manifest::Ref(to) => {
                    let listed = self.referred(&one.at, &to, &mut tags, &mut index, ask);
                    let Some(listed) = listed else { continue };
                    (to.of == DRIVER, listed)
                }
                Manifest::Flowverse(_) => continue,
            };
            let what = (driver, listed.id.clone());
            if let Some(first) = seen.get(&what) {
                let (first, id) = (first.display(), &listed.id);
                let kind = if driver { "an env driver" } else { "a flow" };
                let why = format!("{first} is {kind} called {id} already");
                index.skipped.push(Skipped { at: listed.at, why });
                continue;
            }
            seen.insert(what, listed.at.clone());
            if driver {
                index.drivers.push(listed);
            } else {
                index.flows.push(listed);
            }
        }
        tags.save();
        for all in [&mut index.flows, &mut index.drivers] {
            all.sort_by(|one, other| one.id.cmp(&other.id));
        }
        index
    }

    /// A ref as it is listed, or None where it cannot be, with why among what `index` passed over.
    fn referred(
        &self,
        at: &Path,
        to: &Ref,
        tags: &mut Tags,
        index: &mut Index,
        ask: bool,
    ) -> Option<Listed> {
        let Index {
            skipped, unlisted, ..
        } = index;
        let id = to.source.tail();
        let driver = to.of == DRIVER;
        let taken = |one: char| {
            one.is_ascii_lowercase() || one.is_ascii_digit() || one == '-' || one == '_' && !driver
        };
        if !id.starts_with(|one: char| one.is_ascii_lowercase()) || !id.chars().all(taken) {
            let shape = if driver {
                "env driver id, [a-z][a-z0-9-]*"
            } else {
                "flow id, [a-z][a-z0-9_-]*"
            };
            let url = plain(&to.url);
            skipped.push(Skipped::new(at, format!("{url} names no {shape}")));
            return None;
        }
        let versions = match &to.source {
            Source::Git(of) => match &of.at {
                Some(ref_) => {
                    let commit = tags.resolved(&of.url, ref_);
                    match tags.bad(&of.url, &commit, &of.within) {
                        Some(bad) => {
                            // Listed still, with no version: the one there is holds nothing of it.
                            skipped.push(Skipped::new(at, format!("{ref_}: {bad}")));
                            Vec::new()
                        }
                        None => vec![Version::of(ref_, prefix(&to.source), "")],
                    }
                }
                None => {
                    let url = plain(&of.url);
                    let all = match tags.of(&of.url, ask) {
                        Ok(all) => all,
                        Err(why) => {
                            let why = format!("the tags of {url}: {why}");
                            unlisted.insert((driver, id), why.clone());
                            skipped.push(Skipped::new(at, why));
                            return None;
                        }
                    };
                    let mut good = Vec::new();
                    for (tag, commit) in all {
                        match tags.bad(&of.url, &commit, &of.within) {
                            Some(bad) if !versions::is_foreign(&tag, prefix(&to.source)) => {
                                skipped.push(Skipped::new(at, format!("{tag}: {bad}")));
                            }
                            Some(_) => {}
                            None => good.push((tag, commit)),
                        }
                    }
                    let listed = versions::listed(&good, prefix(&to.source));
                    if listed.is_empty() && ask {
                        let why = format!("{url} has no tags to install");
                        unlisted.insert((driver, id), why.clone());
                        skipped.push(Skipped::new(at, why));
                        return None;
                    }
                    listed
                }
            },
            _ => vec![Version::current(String::new())],
        };
        let mut listed = Listed {
            name: id.clone(),
            id,
            kind: "ref".to_owned(),
            description: String::new(),
            url: to.url.clone(),
            path: String::new(),
            at: at.to_owned(),
            versions,
            entries: Vec::new(),
        };
        if let Source::Path(written) = &to.source
            && !driver
        {
            // Two workspaces may write one path for two flows: an install goes by where it leads.
            listed.url = resolved(&located(written, base_of(at)));
        }
        listed.entries = self.ahead(&listed, &to.source, tags);
        Some(listed)
    }

    /// The entry points of a ref's default version where that is on this machine already.
    fn ahead(&self, listed: &Listed, source: &Source, tags: &Tags) -> Vec<EntryPoint> {
        let at = match source {
            Source::Git(of) => {
                let Some(chosen) = versions::default(&listed.versions) else {
                    return Vec::new();
                };
                let resolved = tags.resolved(&of.url, &chosen.ref_);
                let known = [&chosen.commit, &resolved, &chosen.ref_];
                let commit = known.into_iter().find(|one| !one.is_empty());
                let kept = commit.and_then(|commit| git::kept(&self.pins(), &of.url, commit));
                kept.map(|kept| (kept.join(&of.within), kept))
                    .filter(|(at, kept)| is_within(at, kept))
                    .map(|(at, _)| at)
            }
            // A directory alone: an archive is unpacked to be read, which is an install's to do.
            Source::Path(written) => {
                Some(located(written, base_of(&listed.at))).filter(|at| at.is_dir())
            }
            Source::Archive(_) => None,
        };
        match at.map(|at| read(&at)) {
            Some(Ok(Manifest::Package(one))) if one.kind == "flow" && one.id == listed.id => {
                one.entry_points()
            }
            _ => Vec::new(),
        }
    }

    /// Where the checkouts of the repositories flows are installed from are kept.
    pub fn pins(&self) -> PathBuf {
        self.places.machine.join("pinned")
    }

    /// The flowverse, what it lists by an id, and the version of it asked for, "" for the default.
    pub fn chosen(
        &self,
        verse: &str,
        id: &str,
        version: &str,
        kind: Kind,
    ) -> Result<(Flowverse, Listed, Version), String> {
        let Some(one) = self.flowverse(verse) else {
            return Err(format!("no flowverse called {}", quoted(verse)));
        };
        if one.is_mine() {
            return Err(format!(
                "{verse} is a directory of your own flows, not a flowverse"
            ));
        }
        if !one.fetched {
            return Err(format!("{verse} has not been fetched yet; fetch it first"));
        }
        let index = self.index(&one);
        if !index.error.is_empty() {
            return Err(format!("{verse}: {}", index.error));
        }
        let (all, what) = match kind {
            Kind::Flow => (index.flows, "flow"),
            _ => (index.drivers, "env driver"),
        };
        let Some(listed) = all.into_iter().find(|one| one.id == id) else {
            let why = index.unlisted.get(&(kind != Kind::Flow, id.to_owned()));
            // One whose `hmz.toml` cannot be read is known by the directory it is in alone.
            let is_it = |one: &&Skipped| one.at.file_name().is_some_and(|name| name == id);
            let skipped = || index.skipped.iter().find(is_it).map(|one| &one.why);
            let why = why.or_else(skipped);
            let why = why.map(|why| format!(": {why}")).unwrap_or_default();
            return Err(format!("{verse} lists no {what} called {id}{why}"));
        };
        let all = &listed.versions;
        let chosen = match version {
            "" => versions::default(all),
            named => all.iter().find(|one| one.version == named),
        };
        let Some(chosen) = chosen.cloned() else {
            let names: Vec<&str> = all.iter().map(|one| one.version.as_str()).collect();
            let names = if names.is_empty() {
                "none".to_owned()
            } else {
                names.join(", ")
            };
            return Err(if version.is_empty() {
                format!("{id} has no version in order to install by default; name one: {names}")
            } else {
                format!("{verse} lists no version {version} of {id}; there are: {names}")
            });
        };
        Ok((one, listed, chosen))
    }

    /// Brings one version of what a flowverse lists to this machine, known to hold what it is
    /// listed as.
    pub fn brought(
        &self,
        verse: &Flowverse,
        listed: &Listed,
        chosen: &Version,
        kind: Kind,
    ) -> Result<Fetched, String> {
        if listed.kind != "ref" {
            let at = opened(&self.places, &listed.at)?;
            let whence = format!("{} of {}", listed.path, verse.name);
            check(&at, &listed.id, &whence, kind)?;
            return Ok(Fetched {
                at,
                commit: chosen.commit.clone(),
                path: listed.path.clone(),
            });
        }
        let shown = plain(&listed.url);
        match Source::reached(&listed.url)? {
            Source::Git(of) => {
                let known = [&chosen.commit, &chosen.ref_];
                let known = known.into_iter().find(|one| !one.is_empty());
                let known = known.map(String::as_str);
                let checkout = git::pinned(verse.refers(), &self.pins(), &of.url, known)?;
                let commit = super::source::name_of(&checkout);
                let at = git::inside(&checkout, &of.within);
                if at.exists() && !is_within(&at, &checkout) {
                    return Err(format!("{} climbs out of {shown}", of.within));
                }
                let mut tags = self.tags(verse);
                if let (Some(ref_), "") = (&of.at, chosen.commit.as_str()) {
                    // So that the next listing knows what the ref was at.
                    tags.resolve(&of.url, ref_, &commit);
                }
                let whence = format!("{shown} at {}", chosen.version);
                let good = check(&at, &listed.id, &whence, kind);
                if let Err(why) = &good {
                    let short = why
                        .split_once(": ")
                        .map_or(why.as_str(), |(_, short)| short);
                    tags.mark(&of.url, &commit, &of.within, short);
                }
                tags.save();
                good.map(|()| Fetched {
                    at,
                    commit,
                    path: of.within,
                })
            }
            source => {
                let archive = match &source {
                    Source::Archive(url) => {
                        let to = kept_at(&verse.name, url)?;
                        let to = self.places.flowverses_dir().join(to);
                        download(url, &to)?;
                        to
                    }
                    Source::Path(written) => located(written, base_of(&listed.at)),
                    Source::Git(_) => unreachable!("read above"),
                };
                let at = opened(&self.places, &archive).map_err(|why| format!("{shown}: {why}"))?;
                check(&at, &listed.id, &shown, kind)?;
                Ok(Fetched {
                    at,
                    commit: String::new(),
                    path: String::new(),
                })
            }
        }
    }
}

fn holds(held: PluginManifest, verse: &Flowverse, commit: &str) -> Listed {
    // A flow installed out of a directory is told apart by where that is.
    let there = held.kind == "flow" && verse.kind() == "path";
    Listed {
        entries: held.entry_points(),
        id: held.id,
        kind: held.kind,
        name: held.name,
        description: held.description,
        url: if there {
            resolved(&verse.at)
        } else {
            verse.url.clone()
        },
        path: String::new(),
        at: PathBuf::new(),
        versions: vec![Version::current(commit.to_owned())],
    }
}

/// What a repository of several flows starts the tags of one with: its directory's name.
pub(super) fn prefix(source: &Source) -> &str {
    match source {
        Source::Git(of) => of.within.rsplit('/').next().unwrap_or(""),
        _ => "",
    }
}

/// What a relative path of a ref is taken from: its directory, or that of the archive it is in.
fn base_of(at: &Path) -> &Path {
    if super::verses::is_archive(at) {
        at.parent().unwrap_or(at)
    } else {
        at
    }
}

/// Refuses a directory that does not hold the flow or the driver of an id, saying what it holds.
fn check(at: &Path, id: &str, whence: &str, kind: Kind) -> Result<(), String> {
    let what = match kind {
        Kind::Flow => "flow",
        _ => "env driver",
    };
    let of = kind.as_str();
    let said = read(at).and_then(|said| said.followed(of, &format!("its {FILE}")));
    match said {
        Err(why) => Err(format!("{whence} holds no {what}: {why}")),
        // Found by its id, so that one kept under another would never be found.
        Ok(Manifest::Package(one)) if one.id != id => Err(format!(
            "{whence} holds no {what} {id}: its {FILE} calls it {}",
            one.id
        )),
        Ok(_) => Ok(()),
    }
}

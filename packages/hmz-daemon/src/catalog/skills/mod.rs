//! The skills a flow brings: its own, and those of the repositories its roles name.

mod declared;

use std::collections::{BTreeMap, HashMap, HashSet};
use std::path::{Path, PathBuf};

use sha2::{Digest, Sha256};

use super::Catalog;
use super::git;
use super::installing::recorded;
use super::placing::{Links, copied};
use super::source::{is_within, name_of, protects_skills};
use super::verses::directories;

use crate::lifecycle::logs;
use crate::walking::walk;

/// The directory of a flow, or of a repository, that holds its skills.
const SKILLS: &str = "skills";
/// The file that makes a directory a skill.
const CARD: &str = "SKILL.md";

/// One skill a flow brings.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Skill {
    /// The name of its directory.
    pub name: String,
    pub at: PathBuf,
    /// What brought it: `this flow`, or the URL a role names it by.
    pub whose: String,
}

/// Whether a skill a role names is of another repository rather than of the flow.
pub fn is_remote(said: &str) -> bool {
    said.contains('#') || said.contains("://")
}

/// Every skill the roles of a flow name by a URL, in the order they are written, and what is wrong
/// with the names they set their fields by, a line for each. Read off its source, none of which is
/// run.
pub fn named(at: &Path) -> (Vec<String>, Vec<String>) {
    let files = walk(at).sort_by_file_name().into_iter().flatten();
    let files = files.filter(|one| one.path().extension().is_some_and(|end| end == "py"));
    let files = files.filter(|one| one.path().is_file());
    let read = files.filter_map(|one| {
        let text = std::fs::read_to_string(one.path()).ok()?;
        let module = one.path().strip_prefix(at).ok()?.with_extension("");
        let module = module.iter().map(|one| one.to_string_lossy().into_owned());
        let module = module.collect();
        Some(declared::Source { module, text })
    });
    let sources: Vec<_> = read.collect();
    let said = declared::said(&sources);
    let mut all = Vec::new();
    for one in said.skills {
        if is_remote(&one) && !all.contains(&one) {
            all.push(one);
        }
    }
    let gone = said.gone.into_iter().map(|(file, old, new)| {
        let file = super::names::quoted(&format!("{}.py", sources[file].module.join("/")));
        format!("{file} sets {old}, which is no longer read: name it {new}")
    });
    (all, gone.collect())
}

impl Catalog {
    /// Every skill a flow brings: its own first, then those of the repositories it names, fetched
    /// where they are not here. Of two of one name the first is the one.
    ///
    /// What installing it fetched is read from the flow, and nothing is reached for.
    pub fn skills(&self, at: &Path, declared: &[String]) -> Result<Vec<Skill>, String> {
        let mut found: Vec<Skill> = Vec::new();
        let mut seen = HashSet::<String>::new();
        let mut take = |seen: &mut HashSet<String>, at: PathBuf, whose: &str| {
            let name = name_of(&at);
            if seen.insert(name.clone()) {
                let whose = whose.to_owned();
                found.push(Skill { name, at, whose });
            }
        };
        let packed = recorded(at).map(|one| one.skills).unwrap_or_default();
        let theirs: HashSet<&String> = packed.values().flatten().collect();
        for one in inside(at) {
            if !theirs.contains(&name_of(&one)) {
                take(&mut seen, one, "this flow");
            }
        }
        for said in declared {
            if let Some(names) = packed.get(said) {
                for name in names {
                    take(&mut seen, at.join(SKILLS).join(name), said);
                }
                continue;
            }
            let (url, wanted) = super::names::parted(said);
            let (url, wanted) = (url.trim(), wanted.unwrap_or("").trim());
            // One the flow has of its own is the flow's, and there is nothing to fetch.
            if url.is_empty() || seen.contains(wanted) {
                continue;
            }
            let kept = self.places.machine.join(SKILLS);
            let all = inside(&repository(&kept, url)?);
            if !wanted.is_empty() && !all.iter().any(|one| name_of(one) == wanted) {
                let names: Vec<String> = all.iter().map(|one| name_of(one)).collect();
                let holds = match names.as_slice() {
                    [] => String::new(),
                    names => format!("; it holds {}", names.join(", ")),
                };
                let (url, wanted) = (super::names::plain(url), super::names::quoted(wanted));
                return Err(format!("{url} holds no skill called {wanted}{holds}"));
            }
            for one in all {
                if wanted.is_empty() || name_of(&one) == wanted {
                    take(&mut seen, one, said);
                }
            }
        }
        Ok(found)
    }

    /// Fetches every skill a flow's roles name by a URL into the flow, which is a copy about to be
    /// installed. What it answers is what its record keeps: the names each URL brought.
    ///
    /// Two repositories may hold a skill of one name, and two roles name one each, while the flow
    /// has room for one. The second is then left out of the record, and fetched as the flow runs.
    ///
    /// A flow whose roles set a field by a name no longer read is refused as it is loaded, which
    /// the log says beforehand, of the flow by this name.
    pub(super) fn packed(
        &self,
        at: &Path,
        called: &str,
    ) -> Result<BTreeMap<String, Vec<String>>, String> {
        // Each by itself, before any is put into the flow: what two bring is of both.
        let mut brought = Vec::new();
        let (declared, gone) = named(at);
        for why in gone {
            logs(format_args!("{called}: {why}"));
        }
        for said in declared {
            let mut all = self.skills(at, std::slice::from_ref(&said))?;
            all.retain(|one| one.whose == said);
            brought.push((said, all));
        }
        let mut taken = BTreeMap::new();
        let mut placed = HashMap::<String, PathBuf>::new();
        for (said, mut all) in brought {
            let is_another = |one: &Skill| placed.get(&one.name).is_some_and(|at| *at != one.at);
            if all.iter().any(is_another) {
                continue;
            }
            let names = all.iter().map(|one| one.name.clone()).collect();
            taken.insert(said, names);
            all.retain(|one| placed.insert(one.name.clone(), one.at.clone()).is_none());
            put(at, &all)?;
        }
        Ok(taken)
    }
}

/// Copies skills into those of a flow.
fn put(at: &Path, all: &[Skill]) -> Result<(), String> {
    let into = at.join(SKILLS);
    for one in all {
        // The flow may have written one that leads anywhere on this machine.
        if into.is_symlink() && !is_within(&into, at) {
            return Err(format!("its {SKILLS} is a link out of it"));
        }
        std::fs::create_dir_all(&into).map_err(|why| why.to_string())?;
        // Its repository is not there to be linked into: what a link leads to is brought.
        let whole = one.at.parent().and_then(Path::parent).unwrap_or(&one.at);
        copied(&one.at, &into.join(&one.name), &[], Links::Followed(whole))?;
    }
    Ok(())
}

/// The clone of a repository of skills that a flow names, of those kept in a directory, taken on to
/// what it says now where it can be reached.
pub fn repository(kept: &Path, url: &str) -> Result<PathBuf, String> {
    protects_skills(url)?;
    let at = kept.join(kept_as(url));
    let _turn = super::placing::Turn::at(&at)?;
    git::skills(url, &at)?;
    Ok(at)
}

/// What the clone of a repository of skills is kept as: its owner and its name to be told by, and
/// a digest of its URL, as two of one owner and name may be on two hosts.
fn kept_as(url: &str) -> String {
    let plain = |said: &str| {
        let kept = said
            .chars()
            .filter(|one| one.is_alphanumeric() || "._-".contains(*one));
        let kept: String = kept.collect();
        kept.trim_matches(['.', '-']).to_owned()
    };
    let shown = super::names::plain(url);
    let mut parts = shown
        .trim_end_matches('/')
        .rsplit('/')
        .filter(|one| !one.is_empty());
    let name = parts.next().unwrap_or("");
    let name = name.strip_suffix(".git").unwrap_or(name);
    let name = plain(if name.is_empty() { "skills" } else { name });
    let digest = hex::encode(Sha256::digest(url.trim().as_bytes()));
    let mut said = vec![plain(parts.next().unwrap_or("")), name];
    said.retain(|one| !one.is_empty());
    said.push(digest[..12].to_owned());
    said.join("-")
}

/// Every skill in the `skills/` of a flow or a repository, but one a link leads out of it to: a
/// session is let read what it is given.
fn inside(whole: &Path) -> Vec<PathBuf> {
    let mut all = directories(&whole.join(SKILLS));
    all.retain(|one| one.join(CARD).is_file());
    all.retain(|one| {
        let inside = is_within(one, whole);
        if !inside {
            let (one, whole) = (one.display(), whole.display());
            logs(format_args!("skipped skill {one}: it links out of {whole}"));
        }
        inside
    });
    all
}

#[cfg(test)]
mod tests;

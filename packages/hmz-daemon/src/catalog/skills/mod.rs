//! The skills a flow brings: its own, and those of the repositories its roles name.

mod declared;

use std::collections::{BTreeMap, HashSet};
use std::path::{Path, PathBuf};

use sha2::{Digest, Sha256};
use walkdir::WalkDir;

use super::Catalog;
use super::git;
use super::installing::recorded;
use super::placing::{Links, copied};
use super::source::{is_within, name_of, protects_skills};
use super::verses::directories;

use crate::lifecycle::logs;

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

/// Every skill the roles of a flow name by a URL, in the order they are written. Read off its
/// source, none of which is run.
pub fn named(at: &Path) -> Vec<String> {
    let files = WalkDir::new(at).sort_by_file_name().into_iter().flatten();
    let files = files.filter(|one| one.path().extension().is_some_and(|end| end == "py"));
    let mut all = Vec::new();
    for file in files.filter(|one| one.path().is_file()) {
        let Ok(text) = std::fs::read_to_string(file.path()) else {
            continue;
        };
        for one in declared::skills(&text) {
            if is_remote(&one) && !all.contains(&one) {
                all.push(one);
            }
        }
    }
    all
}

impl Catalog {
    /// Every skill a flow brings: its own first, then those of the repositories it names, fetched
    /// where they are not here. Of two of one name the first is the one.
    ///
    /// What installing it fetched is read from the flow, and nothing is reached for.
    #[cfg(test)]
    pub fn skills(&self, at: &Path, declared: &[String]) -> Result<Vec<Skill>, String> {
        self.finds(at, declared, &mut Vec::new())
    }

    /// The same, and among `stale` what there is to say of each repository that was not fetched
    /// again.
    fn finds(
        &self,
        at: &Path,
        declared: &[String],
        stale: &mut Vec<String>,
    ) -> Result<Vec<Skill>, String> {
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
            let (url, wanted) = said.split_once('#').unwrap_or((said, ""));
            let (url, wanted) = (url.trim(), wanted.trim());
            // One the flow has of its own is the flow's, and there is nothing to fetch.
            if url.is_empty() || seen.contains(wanted) {
                continue;
            }
            let kept = self.places.machine.join(SKILLS);
            let (all, why) = repository(&kept, url)?;
            stale.extend(why.filter(|why| !stale.contains(why)));
            let all = inside(&all);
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
    /// installed. What it answers is what its record keeps: the names each URL brought. Among
    /// `stale` is what there is to say of each repository that was not fetched again.
    pub(super) fn packed(
        &self,
        at: &Path,
        stale: &mut Vec<String>,
    ) -> Result<BTreeMap<String, Vec<String>>, String> {
        let declared = named(at);
        let one = |said: &String| (said.clone(), Vec::new());
        let mut taken: BTreeMap<String, Vec<String>> = declared.iter().map(one).collect();
        for one in self.finds(at, &declared, stale)? {
            let Some(names) = taken.get_mut(&one.whose) else {
                continue;
            };
            let into = at.join(SKILLS);
            // The flow may have written one that leads anywhere on this machine.
            if into.is_symlink() && !is_within(&into, at) {
                return Err(format!("its {SKILLS} is a link out of it"));
            }
            std::fs::create_dir_all(&into).map_err(|why| why.to_string())?;
            // Its repository is not there to be linked into: what a link leads to is brought.
            let whole = one.at.parent().and_then(Path::parent).unwrap_or(&one.at);
            copied(&one.at, &into.join(&one.name), &[], Links::Followed(whole))?;
            names.push(one.name);
        }
        Ok(taken)
    }
}

/// The clone of a repository of skills that a flow names, of those kept in a directory, taken on to
/// what it says now where it can be reached; and what there is to say of one that cannot be until
/// its user sees to it.
pub fn repository(kept: &Path, url: &str) -> Result<(PathBuf, Option<String>), String> {
    protects_skills(url)?;
    let at = kept.join(kept_as(url));
    let _turn = super::placing::Turn::at(&at)?;
    let why = git::skills(url, &at)?;
    let url = super::names::plain(url);
    Ok((
        at,
        why.map(|why| format!("the skills of {url} are as they were last fetched: {why}")),
    ))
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
    let mut parts = url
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

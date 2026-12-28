//! What the repositories a flowverse's refs name tag, kept until the flowverse is fetched again.

use std::collections::{BTreeMap, HashSet};
use std::fs;
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

use crate::catalog::git::{self, Named};
use crate::catalog::placing::Turn;
use crate::places::atomic_write;

/// What one repository was found to be.
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
#[serde(default)]
struct Asked {
    /// Each tag and its commit, or None where the repository was not asked.
    tags: Option<Vec<(String, String)>>,
    /// Why it could not be asked, or "".
    error: String,
    /// Every commit found to hold nothing of what a ref says at a directory of it, as
    /// `<commit>#<directory>`, and why.
    bad: BTreeMap<String, String>,
    /// The commit a ref was at when it was installed.
    refs: BTreeMap<String, String>,
}

type Kept = BTreeMap<String, Asked>;

/// What is kept for one flowverse. What is found is merged into the file as it is saved, so that
/// a listing which waited on a repository undoes nothing an install found meanwhile.
pub struct Tags {
    at: PathBuf,
    /// Who named the repositories.
    named: Named,
    kept: Kept,
    asked: HashSet<String>,
    found: Kept,
}

impl Tags {
    pub fn new(at: PathBuf, named: Named) -> Self {
        let kept = read(&at);
        Self {
            at,
            named,
            kept,
            asked: HashSet::new(),
            found: Kept::new(),
        }
    }

    /// The tags of a repository, which is asked at most once between two fetches of the flowverse,
    /// whether or not it answered. Where it is not to be asked, those already known.
    pub fn of(&mut self, url: &str, ask: bool) -> Result<Vec<(String, String)>, String> {
        let held = self.kept.entry(url.to_owned()).or_default();
        if !held.error.is_empty() {
            return Err(held.error.clone());
        }
        if let Some(tags) = &held.tags {
            return Ok(tags.clone());
        }
        if !ask {
            return Ok(Vec::new());
        }
        self.asked.insert(url.to_owned());
        let said = git::tags(self.named, url);
        match &said {
            Ok(tags) => held.tags = Some(tags.clone()),
            Err(why) => held.error.clone_from(why),
        }
        said
    }

    /// Why a commit holds nothing of what a ref says at a directory of it, where that was found.
    pub fn bad(&self, url: &str, commit: &str, within: &str) -> Option<&str> {
        let bad = &self.kept.get(url)?.bad;
        bad.get(&format!("{commit}#{within}")).map(String::as_str)
    }

    pub fn mark(&mut self, url: &str, commit: &str, within: &str, why: &str) {
        let key = format!("{commit}#{within}");
        let found = self.found.entry(url.to_owned()).or_default();
        found.bad.insert(key, why.to_owned());
    }

    /// The commit a ref was at when it was installed, or "".
    pub fn resolved(&self, url: &str, ref_: &str) -> String {
        let held = self.kept.get(url).and_then(|one| one.refs.get(ref_));
        held.cloned().unwrap_or_default()
    }

    pub fn resolve(&mut self, url: &str, ref_: &str, commit: &str) {
        let found = self.found.entry(url.to_owned()).or_default();
        found.refs.insert(ref_.to_owned(), commit.to_owned());
    }

    /// Writes down what was found. What cannot be is found again.
    pub fn save(self) {
        if self.asked.is_empty() && self.found.is_empty() {
            return;
        }
        // What was found for a call given up says nothing.
        let Ok(_turn) = Turn::at(&self.at) else {
            return;
        };
        let mut kept = read(&self.at);
        for url in self.asked {
            let mine = &self.kept[&url];
            let one = kept.entry(url).or_default();
            one.tags.clone_from(&mine.tags);
            one.error.clone_from(&mine.error);
        }
        for (url, found) in self.found {
            let one = kept.entry(url).or_default();
            one.bad.extend(found.bad);
            one.refs.extend(found.refs);
        }
        writes(&self.at, &kept);
    }
}

/// Asks every repository there is something kept of for its tags again. What is kept of one that
/// does not answer stays.
pub fn renews(at: &Path, named: Named) {
    let asked = read(at).into_keys();
    let said = asked.filter_map(|url| Some((git::tags(named, &url).ok()?, url)));
    let said: Vec<_> = said.collect();
    if said.is_empty() {
        return;
    }
    let Ok(_turn) = Turn::at(at) else {
        return;
    };
    let mut kept = read(at);
    for (tags, url) in said {
        let one = kept.entry(url).or_default();
        let bad = std::mem::take(&mut one.bad);
        // A ref may be at another commit by now than at the one that held nothing.
        let holds = |commit: &str| !bad.keys().any(|key| key.starts_with(commit));
        one.refs.retain(|_, commit| holds(commit));
        one.tags = Some(tags);
        one.error.clear();
    }
    writes(at, &kept);
}

fn writes(at: &Path, kept: &Kept) {
    let text = serde_json::to_vec_pretty(kept).expect("text and lists of it");
    // Its user's alone: the URL of a repository may say how to sign in.
    let _ = atomic_write(at, &text, 0o600);
}

fn read(at: &Path) -> Kept {
    let held = fs::read(at).ok();
    held.and_then(|held| serde_json::from_slice(&held).ok())
        .unwrap_or_default()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::catalog::git::tests::Repository;

    #[test]
    fn what_is_found_while_a_listing_asks_is_kept_beside_what_that_learned() {
        let root = tempfile::tempdir().unwrap();
        let theirs = Repository::new(&root.path().join("theirs"));
        let commit = theirs.commit();
        theirs.git(&["tag", "v1"]);
        let (url, at) = (theirs.url(), root.path().join("kept/tags.json"));
        let mut lists = Tags::new(at.clone(), Named::ByUser);
        let mut installs = Tags::new(at.clone(), Named::ByUser);
        let all = lists.of(&url, true).unwrap();
        installs.mark(&url, &commit, "x", "it holds none");
        installs.resolve(&url, "main", &commit);
        installs.save();
        lists.save();
        // It is not asked again.
        fs::remove_dir_all(&theirs.0).unwrap();
        let mut kept = Tags::new(at, Named::ByUser);
        assert_eq!(kept.of(&url, true).unwrap(), all);
        assert_eq!(all, [("v1".to_owned(), commit.clone())]);
        assert_eq!(kept.bad(&url, &commit, "x"), Some("it holds none"));
        assert_eq!(kept.bad(&url, &commit, "y"), None);
        assert_eq!(kept.resolved(&url, "main"), commit);
    }
}

//! The skills a flow brings: its own, and those of the repositories its roles name.

mod declared;

use std::path::{Path, PathBuf};

use sha2::{Digest, Sha256};

use super::git;
use super::source::protects_skills;

use crate::walking::walk;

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

#[cfg(test)]
mod tests;

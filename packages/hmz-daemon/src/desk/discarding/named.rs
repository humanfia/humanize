//! The paths somebody named to discard, each as git reads it.

use std::collections::BTreeSet;

use super::Env;
use crate::desk::git::failed;
use crate::seam::Failure;

/// Of these directories, the ones that are the repository's root, whatever links lead there.
const ROOTS: &str = "for one do
  [ \"$(cd -P \"$one\" 2>/dev/null && pwd -P && echo .)\" != \"$root
.\" ] || printf '%s\\0' \"$one\"
done";

/// Each from the root of the repository, which is itself `""`.
pub(super) struct Named(BTreeSet<String>);

impl Named {
    pub(super) async fn new(env: &Env, top: &str, paths: &[&str]) -> Result<Self, Failure> {
        let mut named = BTreeSet::new();
        for path in paths {
            named.insert(from_top(env, top, path).await?);
        }
        Ok(Self(named))
    }

    /// As git takes them, but for those in a directory that is named: told of a repository and of a
    /// file in it, git says nothing of the repository.
    pub(super) fn args(&self) -> Vec<&str> {
        let is_whole = |one: &&String| !ways(one).skip(1).any(|above| self.0.contains(above));
        let whole = self.0.iter().filter(is_whole);
        whole.map(|one| as_said(one)).collect()
    }

    /// The names a path has that are among these: its own, and those of the directories it is in.
    pub(super) fn of<'a>(&'a self, path: &'a str) -> impl Iterator<Item = &'a str> {
        ways(path).filter(|one| self.0.contains(*one))
    }

    pub(super) fn all(&self) -> impl Iterator<Item = &str> {
        self.0.iter().map(String::as_str)
    }

    /// Whether this is named itself, and not just a directory it is in.
    pub(super) fn has(&self, path: &str) -> bool {
        self.0.contains(path)
    }

    /// The directories above these that nobody named.
    pub(super) fn above(&self) -> BTreeSet<&str> {
        let above = self.0.iter().flat_map(|one| ways(one).skip(1));
        above
            .filter(|one| !one.is_empty() && self.of(one).next().is_none())
            .collect()
    }

    /// One of these that is in this directory.
    pub(super) fn beneath(&self, way: &str) -> Option<&str> {
        let one = self.0.iter().find(|one| ways(one).any(|one| one == way));
        one.map(String::as_str)
    }
}

/// A path and each directory it is in, up to the root, which is `""`.
pub(super) fn ways(path: &str) -> impl Iterator<Item = &str> {
    std::iter::successors(Some(path), |one| {
        (!one.is_empty()).then(|| one.rfind('/').map_or("", |at| &one[..at]))
    })
}

pub(super) fn as_said(path: &str) -> &str {
    if path.is_empty() { "." } else { path }
}

/// A path as git reads it: from the root, or whole, with no `.`, `..` or doubled slash.
async fn from_top(env: &Env, top: &str, path: &str) -> Result<String, Failure> {
    let outside = || {
        failed(format!(
            "fatal: {path}: '{path}' is outside repository at '{top}'"
        ))
    };
    let mut names: Vec<&str> = Vec::new();
    for name in path.split('/') {
        match name {
            "" | "." => {}
            ".." if names.pop().is_none() && !path.starts_with('/') => return Err(outside()),
            ".." => {}
            name => names.push(name),
        }
    }
    if !path.starts_with('/') {
        return Ok(names.join("/"));
    }
    let above: Vec<&str> = top.split('/').filter(|one| !one.is_empty()).collect();
    if names.starts_with(&above) {
        return Ok(names[above.len()..].join("/"));
    }
    // It may lead there through a link; but the last name is what is meant, be it a link or not.
    let whole = format!("/{}", names.join("/"));
    let mut above: Vec<&str> = ways(&whole).skip(1).filter(|one| !one.is_empty()).collect();
    above.reverse();
    let roots = env.gits(top, ROOTS, &above).await?;
    let root = roots.split_terminator('\0').next().ok_or_else(outside)?;
    Ok(whole[root.len() + 1..].to_owned())
}

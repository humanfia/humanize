//! The repositories within the one something is discarded in, which are left to themselves.

use std::collections::BTreeSet;

use super::named::{Named, ways};
use super::{Env, in_the_worktree, lists, of_kind, path_of};
use crate::seam::Failure;

/// What is changed as the panel shows it, with what is only within a submodule, where git is not
/// told to say nothing of that: it says so of what is new in one just where it is asked for what is
/// new here too.
const SHOWN: &str = "g status --porcelain -z --no-renames --untracked-files=normal -- \"$@\" && \
                     printf '//\\0'";
/// The same, whatever git is told of a submodule.
const CHANGED: &str = "g status --porcelain -z --no-renames --untracked-files=normal \
                       --ignore-submodules=none -- \"$@\" && printf '//\\0'";
const WHOSE: &str = include_str!("whose.sh");

/// The submodules in what is named, of which git puts back just the directory of one that is gone.
pub(super) struct Submodules<'a> {
    all: BTreeSet<&'a str>,
    /// Those that are there and that git is told to take for unchanged, or to leave out: it says
    /// nothing of them.
    assumed: Vec<&'a str>,
    are_changed: bool,
}

impl<'a> Submodules<'a> {
    /// Looks into each, so that nothing is done yet where git cannot.
    pub(super) async fn new(
        env: &Env,
        top: &str,
        paths: &[&str],
        entries: &[&'a str],
    ) -> Result<Self, Failure> {
        let mut found = Self {
            all: of_kind(entries, "s").collect(),
            assumed: of_kind(entries, "a").collect(),
            are_changed: false,
        };
        if !found.all.is_empty() {
            found.are_changed = !found.which(env, top, CHANGED, paths).await?.is_empty();
        }
        Ok(found)
    }

    /// Those of them that are still changed.
    pub(super) async fn changed(
        &self,
        env: &Env,
        top: &str,
        paths: &[&str],
    ) -> Result<BTreeSet<String>, Failure> {
        if !self.are_changed {
            return Ok(BTreeSet::new());
        }
        self.which(env, top, CHANGED, paths).await
    }

    /// Of those that are still changed, which the panel shows or somebody named; and which nobody can
    /// tell of.
    pub(super) async fn left(
        &self,
        env: &Env,
        top: &str,
        (named, paths): (&Named, &[&str]),
        changed: &BTreeSet<String>,
    ) -> Result<BTreeSet<String>, Failure> {
        let mut left = BTreeSet::new();
        if changed.iter().any(|one| !named.has(one)) {
            left = self.which(env, top, SHOWN, paths).await?;
        }
        let assumed = self.assumed.iter().map(|one| (*one).to_owned());
        let itself = changed.iter().cloned().chain(assumed);
        left.extend(itself.filter(|one| named.has(one)));
        Ok(left)
    }

    async fn which(
        &self,
        env: &Env,
        top: &str,
        asks: &str,
        paths: &[&str],
    ) -> Result<BTreeSet<String>, Failure> {
        let said = env.gits(top, asks, paths).await?;
        let [now] = lists(&said)?;
        let some = in_the_worktree(&now).map(path_of);
        let some = some.filter(|one| self.all.contains(one));
        Ok(some.map(str::to_owned).collect())
    }

    pub(super) fn has(&self, path: &str) -> bool {
        self.all.contains(path)
    }
}

/// The repositories that these are in, of which git says nothing: nor does it of what is in one.
pub(super) async fn around(
    env: &Env,
    top: &str,
    named: &Named,
    unknown: &[&str],
) -> Result<BTreeSet<String>, Failure> {
    let above = named.above();
    let of = |one| ways(one).skip(1).filter(|way| above.contains(way));
    let asked: BTreeSet<&str> = unknown.iter().flat_map(|one| of(one)).collect();
    if asked.is_empty() {
        return Ok(BTreeSet::new());
    }
    let asked: Vec<&str> = asked.into_iter().collect();
    let said = env.gits(top, WHOSE, &asked).await?;
    let [tracked, others] = lists(&said)?;
    let whose: BTreeSet<&str> = tracked.into_iter().chain(others).collect();
    // Where one is in another, git knows of the outer one alone.
    let outer = |one| of(one).filter(|way| whose.contains(way)).last();
    let around = unknown.iter().filter_map(|one| outer(one));
    Ok(around.map(str::to_owned).collect())
}

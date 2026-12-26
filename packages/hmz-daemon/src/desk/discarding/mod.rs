//! What a frontend discards: what is changed is put back as the index has it, and what is new goes.
//!
//! Git clears its way to a file it puts back of whatever stands there: a file where a directory of
//! it was, or a directory where it was itself, with what is ignored in that and whole repositories.
//! So what it would take is looked at first, and nothing is done where nobody named that.

use std::collections::BTreeSet;

use serde_json::{Map, Value};

use super::git::{failed, paths, printed};
use super::{Answered, Desk, Env};
use crate::seam::Failure;

const LOOKS: &str = include_str!("looks.sh");
const WITHIN: &str = include_str!("within.sh");
/// Says what it removes, by which it is known whether it did anything.
const CLEANS: &str = "g clean -f -d -- \"$@\"";
const RESTORES: &str = "g restore --worktree -- \"$@\"";
/// Of what is new, git lists as a directory only a repository, which it does not clean away.
const LEFT: &str = "g ls-files -o --exclude-standard -z -- \"$@\"";

/// How a script here says that git gave the whole of a list.
const END: &str = "//";

/// The paths somebody named, each from the root of the repository, which is itself `""`.
struct Named(BTreeSet<String>);

impl Named {
    fn new(paths: &[&str], top: &str) -> Result<Self, Failure> {
        paths
            .iter()
            .map(|path| from_top(path, top))
            .collect::<Result<_, _>>()
            .map(Self)
    }

    /// As git takes them, but for those in a directory that is named: told of a repository and of a
    /// file in it, git says nothing of the repository.
    fn args(&self) -> Vec<&str> {
        let is_whole = |one: &&String| !ways(one).skip(1).any(|above| self.0.contains(above));
        let whole = self.0.iter().filter(is_whole);
        whole.map(|one| as_said(one)).collect()
    }

    /// The names a path has that are among these: its own, and those of the directories it is in.
    fn of<'a>(&'a self, path: &'a str) -> impl Iterator<Item = &'a str> {
        ways(path).filter(|one| self.0.contains(*one))
    }

    fn holds(&self, path: &str) -> bool {
        self.of(path).next().is_some()
    }
}

/// A path and each directory it is in, up to the root, which is `""`.
fn ways(path: &str) -> impl Iterator<Item = &str> {
    std::iter::successors(Some(path), |one| {
        (!one.is_empty()).then(|| one.rfind('/').map_or("", |at| &one[..at]))
    })
}

fn as_said(path: &str) -> &str {
    if path.is_empty() { "." } else { path }
}

/// A path as git reads it: from the root, or whole, with no `.`, `..` or doubled slash.
fn from_top(path: &str, top: &str) -> Result<String, Failure> {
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
    if path.starts_with('/') {
        let above: Vec<&str> = top.split('/').filter(|one| !one.is_empty()).collect();
        if !names.starts_with(&above) {
            return Err(outside());
        }
        names.drain(..above.len());
    }
    Ok(names.join("/"))
}

/// The lists a script printed, or a refusal where any is not whole.
fn lists<const N: usize>(said: &str) -> Result<[Vec<&str>; N], Failure> {
    let mut lists = Vec::new();
    let mut list = Vec::new();
    for one in said.split_terminator('\0') {
        if one == END {
            lists.push(std::mem::take(&mut list));
        } else {
            list.push(one);
        }
    }
    lists.try_into().map_err(|_| {
        failed("git did not say all that is there, so nothing is discarded".to_owned())
    })
}

fn in_the_way(way: &str, of: &str) -> Failure {
    failed(format!(
        "{way} is in the way of {of}, and would be lost: move it away, or discard it too"
    ))
}

/// Refuses what would lose something in the directories that stand where files were.
async fn looks_within(
    env: &Env,
    top: &str,
    named: &Named,
    stand: &BTreeSet<&str>,
) -> Result<(), Failure> {
    let args: Vec<String> = stand.iter().map(|one| format!("./{one}")).collect();
    let args: Vec<&str> = args.iter().map(String::as_str).collect();
    let said = env.gits(top, WITHIN, &args).await?;
    let [repositories, new, ignored] = lists(&said)?;
    let lost = |of: &str, what: &str, how: &str| {
        let of = ways(of).find(|one| stand.contains(one)).unwrap_or(of);
        failed(format!(
            "{of} is a directory now, and {what} would be lost: move it away{how}"
        ))
    };
    if let Some(one) = repositories.first() {
        let one = one.trim_start_matches("./").trim_end_matches(".git");
        let one = one.trim_end_matches('/');
        return Err(lost(one, &format!("the repository {one}"), ""));
    }
    // What git would list as new is named with a directory it is in, but not as the file that was
    // there; what it ignores by a name in there alone.
    let is_named = |path: &str, ignored: bool| {
        let file = ways(path).find(|one| stand.contains(one));
        named
            .of(path)
            .any(|one| file.is_none_or(|file| one != file && (!ignored || one.len() > file.len())))
    };
    let unnamed = new.iter().find(|one| !is_named(one, false));
    let unnamed = unnamed.or_else(|| ignored.iter().find(|one| !is_named(one, true)));
    match unnamed {
        Some(one) => Err(lost(one, one, ", or discard it too")),
        None => Ok(()),
    }
}

impl Desk {
    pub(super) async fn git_discard(&self, by: &str, said: &Map<String, Value>) -> Answered {
        let env = self.env(said)?;
        let top = env.top().await?;
        let paths = paths(said)?;
        let named = Named::new(&paths, &top)?;
        let mut did = false;
        let done = {
            let _turn = env.changing.lock().await;
            discards(&env, &top, &named, &mut did).await
        };
        // What was done is told, also where git would not do the rest.
        if did || done.is_ok() {
            let one = (paths.len() == 1).then(|| paths[0]);
            self.used(&env, by, "discarded", one);
        }
        done.map(|()| Map::new())
    }
}

async fn discards(env: &Env, top: &str, named: &Named, did: &mut bool) -> Result<(), Failure> {
    let paths = named.args();
    // What nobody named, and is to be a directory.
    let above: BTreeSet<&str> = named.0.iter().flat_map(|one| ways(one).skip(1)).collect();
    let above = above
        .into_iter()
        .filter(|one| !one.is_empty() && !named.holds(one));
    let args: Vec<&str> = above.chain([END]).chain(paths.iter().copied()).collect();
    let said = env.gits(top, LOOKS, &args).await?;
    let [ways_barred, stand, changed] = lists(&said)?;
    if let Some(way) = ways_barred.first() {
        let of = named.0.iter().find(|one| ways(one).any(|one| one == *way));
        return Err(in_the_way(way, of.map_or("", String::as_str)));
    }
    if !stand.is_empty() {
        looks_within(env, top, named, &stand.into_iter().collect()).await?;
    }
    let of = |is_unmerged: bool| {
        let (changed, _) = changed.as_chunks::<2>();
        let some = changed
            .iter()
            .filter(move |one| (one[0] == "U") == is_unmerged);
        some.map(|one| one[1])
    };
    // Git puts nothing back of a directory in which a file is in conflict.
    let held: BTreeSet<&str> = of(true).flat_map(|one| named.of(one)).collect();
    let back: BTreeSet<&str> = of(false).flat_map(|one| named.of(one)).collect();
    let back: Vec<&str> = back.difference(&held).map(|one| as_said(one)).collect();
    // First what is new, while git ignores what it did as this was asked: what it is to ignore may
    // be put back as well.
    let cleaned = env.git(top, CLEANS, &paths).await?;
    *did = !cleaned.stdout.is_empty();
    printed(cleaned)?;
    if !back.is_empty() {
        env.gits(top, RESTORES, &back).await?;
        *did = true;
    }
    if let Some(one) = of(true).next() {
        return Err(failed(format!("error: path '{one}' is unmerged")));
    }
    let left = env.gits(top, LEFT, &paths).await?;
    let left: Vec<&str> = left
        .split_terminator('\0')
        .filter(|one| one.ends_with('/'))
        .collect();
    if left.is_empty() {
        return Ok(());
    }
    *did = true;
    Err(failed(format!(
        "left as it is, being a repository of its own: {}",
        left.join(", ")
    )))
}

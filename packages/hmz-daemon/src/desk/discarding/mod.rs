//! What a frontend discards: what is changed is put back as the index has it, and what is new goes.
//!
//! Git clears its way to a file it puts back of whatever stands there: a file where a directory of
//! it was, or a directory where it was itself, with what is ignored in that and whole repositories.
//! So what it would take is looked at first, and nothing is done where nobody named that. And as
//! what is put back may be the rules of what git ignores, only that is new here, and goes, which
//! git lists as new both before that and after.

use std::collections::BTreeSet;

use serde_json::{Map, Value};

use super::git::{failed, paths, printed};
use super::{Answered, Desk, Env};
use crate::seam::Failure;
use named::{Named, as_said, ways};
use others::{Submodules, around};

mod named;
mod others;

const LOOKS: &str = concat!(
    include_str!("changes.sh"),
    include_str!("needs.sh"),
    include_str!("looks.sh")
);
/// Whether what git is told to leave out of the worktree can be put back.
const SKIPPED: &str = concat!(include_str!("needs.sh"), include_str!("skipped.sh"));
const CHANGES: &str = concat!(
    include_str!("changes.sh"),
    "changes \"$@\" && printf '//\\0'"
);
const WITHIN: &str = include_str!("within.sh");
/// Says what it removes, by which it is known whether it did anything.
const CLEANS: &str = "g clean -f -d -- \"$@\"";
/// What is not committed within a repository tracked as one stays, whatever the settings say.
const RESTORES: &str = "g -c submodule.recurse=false restore --worktree -- \"$@\"";
/// The same of files git is told to leave out of the worktree, which it goes on being told. Of a
/// directory it would put back those too that are not there.
const RESTORES_SKIPPED: &str = "g -c submodule.recurse=false restore \
                                --ignore-skip-worktree-bits --worktree -- \"$@\"";
/// What is new, in which git lists as a directory only a repository: that it does not clean away.
const NEW: &str = "g ls-files -o --exclude-standard -z -- \"$@\" && printf '//\\0'";

/// How many bytes of names git is given at once, where each file is named.
const LOAD: usize = 60_000;

/// How a script here says that git gave the whole of a list.
const END: &str = "//";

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

/// Refuses what would lose something in the directories that stand where files were. Where the
/// rules of what is ignored change, what is new may be ignored by those put back.
async fn looks_within(
    env: &Env,
    top: &str,
    named: &Named,
    stand: &BTreeSet<&str>,
    rules_change: bool,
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
    let unnamed = new.iter().find(|one| !is_named(one, rules_change));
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
        let named = Named::new(&env, &top, &paths).await?;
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
    let above = named.above().into_iter();
    let args: Vec<&str> = above.chain([END]).chain(paths.iter().copied()).collect();
    let said = env.gits(top, LOOKS, &args).await?;
    let [barred, entries, changed, ignored, new] = lists(&said)?;
    // Git puts nothing back of a directory in which a file is in conflict.
    if let Some(one) = changed.iter().find(|one| is_unmerged(one)) {
        return Err(failed(format!(
            "error: path '{}' is unmerged",
            path_of(one)
        )));
    }
    if let Some(way) = barred.first() {
        return Err(in_the_way(way, named.beneath(way).unwrap_or_default()));
    }
    let assumed = of_kind(&entries, "h");
    let shown: Vec<&str> = in_the_worktree(&changed)
        .map(path_of)
        .chain(assumed)
        .collect();
    // One that a link in place of its directory leads to is not there itself.
    let links: BTreeSet<&str> = new.iter().chain(&ignored).copied().collect();
    let is_there = |one: &&str| !ways(one).skip(1).any(|way| links.contains(way));
    let skipped: Vec<&str> = of_kind(&entries, "k").filter(is_there).collect();
    let back: Vec<&str> = shown.iter().chain(&skipped).copied().collect();
    // What was named by a name that is not its own is not found by it.
    let found: BTreeSet<&str> = back.iter().chain(&new).flat_map(|one| ways(one)).collect();
    let unknown = named.all().filter(|one| !found.contains(one));
    let unknown: Vec<&str> = unknown.collect();
    sayable(unknown.iter().copied())?;
    let rules_change = back
        .iter()
        .any(|one| one.rsplit('/').next() == Some(".gitignore"));
    // These go where they are named themselves; what is new does so with a directory it is in.
    let kept = new.iter().filter(|_| rules_change).chain(&ignored);
    let kept: BTreeSet<&str> = kept.copied().filter(|one| !named.has(one)).collect();
    for one in &back {
        if let Some(way) = ways(one).skip(1).find(|way| kept.contains(way)) {
            return Err(in_the_way(way, one));
        }
    }
    let stand: BTreeSet<&str> = of_kind(&entries, "d").collect();
    // These are named to git one by one; what is new is, where other rules may have some of it stay.
    sayable(stand.iter().chain(&skipped).copied())?;
    sayable(new.iter().copied().filter(|_| rules_change))?;
    if !stand.is_empty() {
        looks_within(env, top, named, &stand, rules_change).await?;
    }
    let skipped = loads(skipped);
    for load in &skipped {
        env.gits(top, SKIPPED, load).await?;
    }
    let submodules = Submodules::new(env, top, &paths, &entries).await?;
    let mut left = around(env, top, named, &unknown).await?;
    let covers: BTreeSet<&str> = shown.iter().flat_map(|one| named.of(one)).collect();
    let covers: Vec<&str> = covers.into_iter().map(as_said).collect();
    if !covers.is_empty()
        && let Err(why) = env.gits(top, RESTORES, &covers).await
    {
        *did = stands_otherwise(env, top, &paths, &changed).await;
        return Err(why);
    }
    *did = shown.iter().any(|one| !submodules.has(one));
    for load in &skipped {
        let done = env.gits(top, RESTORES_SKIPPED, load).await;
        // Git shows nothing of these, so whether some were put back is not known where it began.
        *did |= !matches!(&done, Err(why) if why.message.contains("index.lock"));
        done?;
    }
    let changed = submodules.changed(env, top, &paths).await?;
    *did |= back.iter().any(|one| !changed.contains(*one));
    left.extend(submodules.left(env, top, (named, &paths), &changed).await?);
    left.extend(cleans(env, top, &paths, &new.into_iter().collect(), did).await?);
    if left.is_empty() {
        return Ok(());
    }
    Err(failed(format!(
        "left as it is, being a repository of its own: {}",
        left.into_iter().collect::<Vec<_>>().join(", ")
    )))
}

/// Removes what is new now and was before, and says which of it are repositories, which stay.
async fn cleans(
    env: &Env,
    top: &str,
    paths: &[&str],
    before: &BTreeSet<&str>,
    did: &mut bool,
) -> Result<Vec<String>, Failure> {
    let said = env.gits(top, NEW, paths).await?;
    let [now] = lists(&said)?;
    let (new, others): (Vec<&str>, Vec<&str>) =
        now.into_iter().partition(|one| before.contains(one));
    let (left, new): (Vec<&str>, Vec<&str>) = new.into_iter().partition(|one| one.ends_with('/'));
    // Told of a directory, git removes all that is new in it, so where some of that is to stay it
    // is told of each file. Told of nothing it would remove everything.
    let loads = if others.is_empty() {
        vec![paths.to_vec()]
    } else {
        sayable(new.iter().copied())?;
        loads(new)
    };
    for load in loads {
        let cleaned = env.git(top, CLEANS, &load).await?;
        *did |= !cleaned.stdout.is_empty();
        printed(cleaned)?;
    }
    Ok(left.into_iter().map(str::to_owned).collect())
}

/// These in as many lists as it takes, of which none is empty.
fn loads(names: Vec<&str>) -> Vec<Vec<&str>> {
    let mut loads: Vec<Vec<&str>> = Vec::new();
    let mut size = 0;
    for name in names {
        size += name.len() + 1;
        match loads.last_mut().filter(|_| size <= LOAD) {
            Some(load) => load.push(name),
            None => {
                size = name.len() + 1;
                loads.push(vec![name]);
            }
        }
    }
    loads
}

/// The paths of this kind in a list of pairs, each of a kind and a path.
fn of_kind<'a>(list: &[&'a str], kind: &str) -> impl Iterator<Item = &'a str> {
    let (pairs, _) = list.as_chunks::<2>();
    let some = pairs.iter().filter(move |[one, _]| *one == kind);
    some.map(|[_, path]| *path)
}

/// Whether a line of git's status, two letters and a path, is of a file in conflict.
fn is_unmerged(line: &str) -> bool {
    matches!(
        line.as_bytes(),
        [b'U', _, ..] | [_, b'U', ..] | [b'A', b'A', ..] | [b'D', b'D', ..]
    )
}

/// The lines of git's status of what is not as the index has it.
fn in_the_worktree<'a>(lines: &[&'a str]) -> impl Iterator<Item = &'a str> {
    let lines = lines.iter().copied();
    lines.filter(|one| one.as_bytes().get(1) != Some(&b' '))
}

fn path_of(line: &str) -> &str {
    line.get(3..).unwrap_or_default()
}

/// Whether something of what was changed is so no more, or in another way, as far as it can be known:
/// git removes a file before it writes it anew, which may fail.
async fn stands_otherwise(env: &Env, top: &str, paths: &[&str], before: &[&str]) -> bool {
    let Ok(said) = env.gits(top, CHANGES, paths).await else {
        return false;
    };
    let Ok([now]) = lists(&said) else {
        return false;
    };
    let now: BTreeSet<&str> = now.into_iter().collect();
    in_the_worktree(before).any(|one| !now.contains(one))
}

/// Refuses a name that is not UTF-8 and so cannot be said to its machine, where git would find
/// nothing by what it is said as and answer for it all the same.
fn sayable<'a>(mut names: impl Iterator<Item = &'a str>) -> Result<(), Failure> {
    match names.find(|one| one.contains(char::REPLACEMENT_CHARACTER)) {
        Some(one) => Err(failed(format!(
            "{one} is a name that is not UTF-8, which cannot be said to git from here: move it \
             away, or discard it there"
        ))),
        None => Ok(()),
    }
}

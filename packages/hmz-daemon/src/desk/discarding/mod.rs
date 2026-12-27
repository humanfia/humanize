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

mod named;

const LOOKS: &str = include_str!("looks.sh");
const WITHIN: &str = include_str!("within.sh");
/// Says what it removes, by which it is known whether it did anything.
const CLEANS: &str = "g clean -f -d -- \"$@\"";
const RESTORES: &str = "g restore --worktree -- \"$@\"";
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
    if let Some(one) = of_kind(&changed, |kind| kind == "U").next() {
        return Err(failed(format!("error: path '{one}' is unmerged")));
    }
    if let Some(way) = barred.first() {
        return Err(in_the_way(way, named.beneath(way).unwrap_or_default()));
    }
    let assumed = of_kind(&entries, |kind| kind == "h");
    let back: Vec<&str> = of_kind(&changed, |_| true).chain(assumed).collect();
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
    let stand: BTreeSet<&str> = of_kind(&entries, |kind| kind == "d").collect();
    if !stand.is_empty() {
        looks_within(env, top, named, &stand, rules_change).await?;
    }
    let back: BTreeSet<&str> = back.iter().flat_map(|one| named.of(one)).collect();
    let back: Vec<&str> = back.into_iter().map(as_said).collect();
    if !back.is_empty() {
        *did = true;
        env.gits(top, RESTORES, &back).await?;
    }
    let left = cleans(env, top, &paths, &new.into_iter().collect(), did).await?;
    if left.is_empty() {
        return Ok(());
    }
    *did = true;
    Err(failed(format!(
        "left as it is, being a repository of its own: {}",
        left.join(", ")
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

/// The paths of a list of pairs, each of a kind and a path.
fn of_kind<'a>(list: &[&'a str], is_it: fn(&str) -> bool) -> impl Iterator<Item = &'a str> {
    let (pairs, _) = list.as_chunks::<2>();
    pairs
        .iter()
        .filter(move |[kind, _]| is_it(kind))
        .map(|[_, path]| *path)
}

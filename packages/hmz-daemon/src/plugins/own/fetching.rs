//! The drivers of a release, fetched from its tag and put in place whole or not at all.

use std::fs;
use std::io;
use std::path::Path;
use std::time::{Duration, Instant, SystemTime};

use super::tree::{self, WITHOUT};
use super::{Release, WITHIN};
use crate::catalog::placing::{Holding, keeps_private, unmoved};
use crate::catalog::{archive, download, git};
use crate::epic::synced;
use crate::places::Places;

/// How long a fetch is given, by whatever ways it takes.
pub const PATIENCE: Duration = Duration::from_secs(900);
/// How long of it `git` may take, which leaves the archive some.
const GIT: Duration = Duration::from_secs(600);

/// Brings the drivers of a release to where they are kept.
pub fn fetched(release: &Release, places: &Places) -> Result<(), String> {
    let (at, since) = (release.at(places), Instant::now());
    let holding = Holding::beside(&at, PATIENCE)?;
    let (cloned, archived) = (holding.0.join("git"), holding.0.join("archive"));
    let tag = format!("v{}", release.version);
    let what = (WITHIN, &WITHOUT[..]);
    let by_git = git::directory(&release.repository, &tag, what, &cloned, since + GIT);
    let tree = match by_git {
        Ok(tree) => tree,
        Err(git) => {
            let url = format!("{}{tag}", release.archive);
            let unpacked = holding.0.join("drivers");
            download(&url, &archived, since + PATIENCE)
                .and_then(|()| archive::directory(&archived, WITHIN, &WITHOUT, &unpacked))
                .map_err(|why| {
                    format!("they could not be fetched: {git}; nor as an archive: {why}")
                })?;
            unpacked
        }
    };
    checked(release, &tree)?;
    placed(&tree, &at)
}

/// Runs what downloads by a runtime of its own: nothing here is a thread of one. It has a worker,
/// as what waits by its handle alone moves nothing of a runtime that has none.
fn download(url: &str, to: &Path, until: Instant) -> Result<(), String> {
    let runtime = tokio::runtime::Builder::new_multi_thread()
        .worker_threads(1)
        .enable_all()
        .build();
    let runtime = runtime.map_err(|why| why.to_string())?;
    let _within = runtime.enter();
    #[cfg(test)]
    if url.starts_with("http://127.0.0.1:") {
        return download::from_humanize(url, to, "http", until);
    }
    download::humanizes(url, to, until)
}

/// Refuses a tree that is not the one this release was built with (REQ-DAEMON-086).
fn checked(release: &Release, tree: &Path) -> Result<(), String> {
    let digest = tree::files(tree, &|_| false).and_then(|all| tree::digest(tree, all));
    let is = match digest {
        Ok(digest) if digest == release.digest => return Ok(()),
        Ok(digest) => format!("their SHA-256 is {digest}"),
        Err(why) => why.to_string(),
    };
    Err(format!(
        "the drivers fetched are not those of the release: {is}, and that of the release {}",
        release.digest
    ))
}

/// Moves a tree to its place by one rename, once all of it is on the disk: what is there is taken
/// for whole from then on. Where another process was first, its tree is as good.
fn placed(tree: &Path, at: &Path) -> Result<(), String> {
    keeps_private(tree)?;
    lasts(tree).map_err(|why| unmoved(&why, tree, at))?;
    // When it was fetched: which release's was the last before this one is told by it.
    let now = fs::File::open(tree).and_then(|one| one.set_modified(SystemTime::now()));
    now.map_err(|why: io::Error| unmoved(&why, tree, at))?;
    match fs::rename(tree, at) {
        Err(why) if !at.is_dir() => Err(unmoved(&why, tree, at)),
        _ => {
            let _ = at.parent().map(synced);
            Ok(())
        }
    }
}

/// Has the disk keep a tree: each file of it, and the directories that name them.
fn lasts(tree: &Path) -> io::Result<()> {
    for one in fs::read_dir(tree)? {
        let one = one?;
        match one.file_type()?.is_dir() {
            true => lasts(&one.path())?,
            false => fs::File::open(one.path())?.sync_all()?,
        }
    }
    synced(tree)
}

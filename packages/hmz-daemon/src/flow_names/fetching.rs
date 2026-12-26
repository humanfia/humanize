//! The repositories flows are named in, each fetched once at each commit.

use std::collections::HashMap;
use std::io;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use sha2::{Digest, Sha256};
use tokio::process::Command;
use tokio::sync;

use super::naming::plain;
use crate::places::{Places, ensure_private_dir};
use crate::seam::Failure;
use crate::session::lock;

/// How long one git command is given.
const PATIENCE: Duration = Duration::from_secs(120);

/// The checkouts of this machine, by repository and commit.
pub struct Pins {
    machine: PathBuf,
    busy: Mutex<HashMap<PathBuf, Arc<sync::Mutex<()>>>>,
}

impl Pins {
    pub fn new(places: &Places) -> Self {
        Self {
            machine: places.machine.clone(),
            busy: Mutex::default(),
        }
    }

    /// A checkout of a repository at the commit a rev stands at now, cloned if it is not here.
    pub async fn pinned(&self, url: &str, rev: Option<&str>) -> Result<PathBuf, Failure> {
        let not_fetched = |why: io::Error| {
            let at = rev.map_or_else(String::new, |rev| format!("@{rev}"));
            Failure::new(
                "FlowNotFound",
                format!("{}{at} could not be fetched: {why}", plain(url)),
            )
        };
        // Given to git beside its options, and no branch or tag starts so.
        if rev.is_some_and(|rev| rev.starts_with('-')) {
            return Err(not_fetched(io::Error::other("there is no such ref")));
        }
        owned(&self.machine).map_err(not_fetched)?;
        let repository = &hex::encode(Sha256::digest(url))[..16];
        let kept = self.machine.join("pinned").join(repository);
        let busy = lock(&self.busy).entry(kept.clone()).or_default().clone();
        let _held = busy.lock().await;
        let sha = match rev {
            Some(rev) if is_commit(rev) => Some(rev.to_owned()),
            _ => stands_at(url, rev).await.map_err(|why| {
                let why = format!("{} could not be reached: {why}", plain(url));
                Failure::new("FlowNotFound", why)
            })?,
        };
        let there = sha.as_ref().map(|sha| kept.join(sha));
        if let Some(at) = there.filter(|at| at.join(".git").exists()) {
            return Ok(at);
        }
        ensure_private_dir(&kept).map_err(|why| not_fetched(io::Error::other(why)))?;
        let beside = Beside(kept.join(format!(".{}", uuid::Uuid::new_v4().simple())));
        let wanted = sha.as_deref().or(rev).unwrap_or("HEAD");
        cloned(url, wanted, &beside.0, &kept)
            .await
            .map_err(not_fetched)
    }
}

/// A checkout being made, gone again unless it was moved into its place.
struct Beside(PathBuf);

impl Drop for Beside {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

async fn cloned(url: &str, wanted: &str, beside: &Path, kept: &Path) -> io::Result<PathBuf> {
    let to = beside.to_string_lossy();
    git(&["clone", "--quiet", "--no-checkout", url, &to]).await?;
    git(&["-C", &to, "checkout", "--quiet", "--detach", wanted]).await?;
    let at = kept.join(git(&["-C", &to, "rev-parse", "HEAD"]).await?);
    if !at.join(".git").exists()
        && let Err(why) = std::fs::rename(beside, &at)
        // Another daemon's clone of the commit may have been put there meanwhile.
        && !at.join(".git").exists()
    {
        return Err(why);
    }
    Ok(at)
}

fn is_commit(rev: &str) -> bool {
    rev.len() == 40
        && rev
            .bytes()
            .all(|one| matches!(one, b'0'..=b'9' | b'a'..=b'f'))
}

/// Refuses a directory for this machine that is not a directory only this user can write, making
/// it where there is none: in a temporary directory everybody shares, one is somebody else's way
/// of handing this user a checkout to trust.
fn owned(machine: &Path) -> io::Result<()> {
    if !machine.exists() {
        ensure_private_dir(machine).map_err(io::Error::other)?;
    }
    let found = std::fs::symlink_metadata(machine)?;
    let is_mine = found.is_dir() && found.uid() == nix::unistd::geteuid().as_raw();
    if is_mine && found.mode() & 0o022 == 0 {
        return Ok(());
    }
    let at = machine.display();
    Err(io::Error::other(format!(
        "{at} is not a directory only this user can write; remove it"
    )))
}

/// The commit a rev stands at there, that of an annotated tag its own; None where there is none.
async fn stands_at(url: &str, rev: Option<&str>) -> io::Result<Option<String>> {
    // Asked for by whole names, since git takes a name for the end of any.
    let names = match rev {
        None => vec!["HEAD".to_owned()],
        Some(rev) => vec![
            format!("refs/tags/{rev}^{{}}"),
            format!("refs/heads/{rev}"),
            format!("refs/tags/{rev}"),
            format!("refs/{rev}"),
            rev.to_owned(),
        ],
    };
    let mut asked = vec!["ls-remote", url];
    asked.extend(names.iter().map(String::as_str));
    let said = git(&asked).await?;
    let there: HashMap<&str, &str> = said
        .lines()
        .filter_map(|line| line.split_once('\t'))
        .map(|(sha, name)| (name.trim(), sha))
        .collect();
    let first = names.iter().find_map(|name| there.get(name.as_str()));
    Ok(first.map(|sha| (*sha).to_owned()))
}

/// Runs git, which is asked no question: what it printed, or why it failed.
async fn git(said: &[&str]) -> io::Result<String> {
    let mut command = Command::new("git");
    command.args(said).env("GIT_TERMINAL_PROMPT", "0");
    command.stdin(Stdio::null()).kill_on_drop(true);
    let done = match tokio::time::timeout(PATIENCE, command.output()).await {
        Ok(Ok(done)) => done,
        Ok(Err(why)) if why.kind() == io::ErrorKind::NotFound => {
            return Err(io::Error::other("git is not installed here"));
        }
        Ok(Err(why)) => return Err(why),
        Err(_) => {
            let (what, waited) = (said[0], PATIENCE.as_secs());
            return Err(io::Error::other(format!(
                "git {what} took longer than {waited}s"
            )));
        }
    };
    let text = |bytes: &[u8]| String::from_utf8_lossy(bytes).trim().to_owned();
    if done.status.success() {
        return Ok(text(&done.stdout));
    }
    let why = said
        .iter()
        .fold(text(&done.stderr), |why, one| why.replace(one, &plain(one)));
    let why = Some(why).filter(|why| !why.is_empty());
    Err(io::Error::other(
        why.unwrap_or_else(|| format!("git {} failed", said[0])),
    ))
}

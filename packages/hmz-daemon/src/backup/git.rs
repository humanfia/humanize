//! The clone a target is committed in: this machine's alone, and fetched again where it is lost.

use std::fs::{File, OpenOptions};
use std::io::{self, ErrorKind};
use std::path::{Path, PathBuf};
use std::time::Duration;

use walkdir::WalkDir;

use super::targets::{Target, plain};
use crate::places::Places;
use crate::store::epics::locks;
use crate::store::running::{Ended, Program};

/// How long one git command is given: a remote that does not answer is a backup that failed.
const PATIENCE: Duration = Duration::from_secs(120);

/// What a user's own configuration may say that a backup does not go by: hooks and signing,
/// which may ask somebody something, and line endings, which would change what is kept.
const OWN: [&str; 8] = [
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "commit.gpgSign=false",
    "-c",
    "push.gpgSign=false",
    "-c",
    "core.autocrlf=false",
];

/// One target's clone, held against every other process and thread that uses it.
pub struct Clone {
    pub at: PathBuf,
    branch: String,
    _held: File,
}

impl Clone {
    pub fn of(places: &Places, target: &Target) -> io::Result<Self> {
        let kept = places.machine.join("backup");
        let at = kept.join(&target.name);
        std::fs::create_dir_all(&at)?;
        let held = OpenOptions::new()
            .create(true)
            .append(true)
            .open(kept.join(format!("{}.lock", target.name)))?;
        locks(&held, libc::LOCK_EX)?;
        unlocks(&at.join(".git"));
        let clone = Self {
            at: at.canonicalize()?,
            branch: target.branch.clone(),
            _held: held,
        };
        clone.git(&["init", "-q"])?;
        clone.git(&["config", "remote.origin.url", &target.url])?;
        let all = "+refs/heads/*:refs/remotes/origin/*";
        clone.git(&["config", "remote.origin.fetch", all])?;
        Ok(clone)
    }

    /// Takes the clone to what the remote's branch holds, or to nothing where it has none.
    pub fn fetches(&self) -> io::Result<()> {
        self.git(&["fetch", "-q", "--prune", "origin"])?;
        let (there, here) = (
            format!("refs/remotes/origin/{}", self.branch),
            format!("refs/heads/{}", self.branch),
        );
        if self.goes(&["rev-parse", "-q", "--verify", &there])? {
            self.git(&["checkout", "-q", "-f", "-B", &self.branch, &there])?;
        } else {
            // An empty repository, or one without the branch: it begins with what is next.
            self.git(&["symbolic-ref", "HEAD", &here])?;
            self.git(&["update-ref", "-d", &here])?;
            self.git(&["read-tree", "--empty"])?;
        }
        self.git(&["clean", "-q", "-f", "-d", "-x"])
    }

    /// Commits what a directory of the clone holds and pushes it, unless nothing of it but
    /// `aside` has changed.
    pub fn sends(&self, under: &str, aside: &str, message: &str) -> io::Result<()> {
        let within = format!(":(literal){under}");
        let but = format!(":(exclude,literal){under}/{aside}");
        // Forced: what a user's git ignores is backed up all the same.
        self.git(&["add", "-A", "-f", "--", &within])?;
        if self.goes(&["diff", "--cached", "--quiet", "--", &within, &but])? {
            return Ok(());
        }
        if !self.goes(&["config", "user.email"])? {
            self.git(&["config", "user.name", "hmz"])?;
            self.git(&["config", "user.email", "hmz@localhost"])?;
        }
        self.git(&["commit", "-q", "-m", message])?;
        let onto = format!("HEAD:refs/heads/{}", self.branch);
        self.git(&["push", "-q", "origin", &onto])
    }

    /// Whether a directory of the clone is there, or would be, rather than where a link goes.
    pub fn holds(&self, under: &str) -> bool {
        let mut at = self.at.clone();
        under.split('/').all(|one| {
            at.push(one);
            at.symlink_metadata()
                .map_or_else(|why| why.kind() == ErrorKind::NotFound, |one| one.is_dir())
        })
    }

    fn git(&self, said: &[&str]) -> io::Result<()> {
        match gits(&self.at, said)? {
            Ended::Done(..) => Ok(()),
            Ended::Failed(_, errors) => {
                let why = plain(String::from_utf8_lossy(&errors).trim());
                let failed = || format!("git {} failed", said[0]);
                Err(io::Error::other(if why.is_empty() {
                    failed()
                } else {
                    why
                }))
            }
        }
    }

    /// Whether git says yes to what is asked of it.
    fn goes(&self, said: &[&str]) -> io::Result<bool> {
        Ok(matches!(gits(&self.at, said)?, Ended::Done(..)))
    }
}

/// Takes away the locks a process that died amid a command left in a repository: nothing else
/// holds the clone now.
fn unlocks(git: &Path) {
    let within = WalkDir::new(git).into_iter();
    let within = within.filter_entry(|one| one.file_name() != "objects");
    for one in within.flatten() {
        if one.file_type().is_file() && one.path().extension().is_some_and(|one| one == "lock") {
            let _ = std::fs::remove_file(one.path());
        }
    }
}

/// Runs git in a clone, which never asks anybody anything.
fn gits(at: &Path, said: &[&str]) -> io::Result<Ended> {
    let mut git = Program::git(at)
        .args(OWN)
        .args(said)
        .env("GIT_TERMINAL_PROMPT", "0");
    if std::env::var_os("GIT_SSH_COMMAND").is_none() && std::env::var_os("GIT_SSH").is_none() {
        let asks = "ssh -o BatchMode=yes -o ConnectTimeout=20";
        git = git.env("GIT_SSH_COMMAND", asks);
    }
    git.runs(PATIENCE).map_err(|why| match why.kind() {
        ErrorKind::NotFound => io::Error::other("git is not installed here"),
        ErrorKind::TimedOut => io::Error::other(format!(
            "git {} took longer than {}s",
            said[0],
            PATIENCE.as_secs()
        )),
        _ => why,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn target(url: &str) -> Target {
        Target {
            name: "own".into(),
            url: url.into(),
            branch: "kept".into(),
            policies: Vec::new(),
            every: 30,
        }
    }

    fn says(at: &Path, said: &[&str]) -> String {
        match gits(at, said).unwrap() {
            Ended::Done(said, _) => String::from_utf8(said).unwrap(),
            Ended::Failed(_, why) => panic!("{}", String::from_utf8_lossy(&why)),
        }
    }

    /// REQ-DAEMON-037: what another machine pushed meanwhile is kept, and what a link stands
    /// for is not written over.
    #[test]
    fn two_clones_of_one_repository_keep_what_each_sent() {
        let root = tempfile::tempdir().unwrap();
        let kept = root.path().join("kept.git");
        std::fs::create_dir(&kept).unwrap();
        says(&kept, &["init", "-q", "--bare"]);
        let target = target(kept.to_str().unwrap());
        let machine = |name: &str| Places::under(&root.path().join(name));
        let (one, other) = (machine("one"), machine("other"));
        let one = Clone::of(&one, &target).unwrap();
        let other = Clone::of(&other, &target).unwrap();
        one.fetches().unwrap();
        other.fetches().unwrap();
        let writes = |clone: &Clone, under: &str| {
            std::fs::create_dir_all(clone.at.join(under)).unwrap();
            for file in ["epic.jsonl", "manifest.json"] {
                std::fs::write(clone.at.join(under).join(file), under).unwrap();
            }
        };
        writes(&one, "a/w/e*");
        one.sends("a/w/e*", "manifest.json", "one").unwrap();
        writes(&other, "b/w/e");
        let raced = other.sends("b/w/e", "manifest.json", "two");
        assert!(raced.is_err(), "pushed over what it had not fetched");
        other.fetches().unwrap();
        writes(&other, "b/w/e");
        other.sends("b/w/e", "manifest.json", "two").unwrap();
        let listed = says(&kept, &["ls-tree", "-r", "--name-only", "kept"]);
        assert_eq!(listed.lines().count(), 4, "{listed}");
        // Nothing but its manifest changed: nothing to send.
        std::fs::write(other.at.join("b/w/e/manifest.json"), "later").unwrap();
        other.sends("b/w/e", "manifest.json", "three").unwrap();
        assert_eq!(says(&kept, &["rev-list", "--count", "kept"]).trim(), "2");

        assert!(other.holds("b/w/e") && other.holds("b/w/new"));
        std::os::unix::fs::symlink(root.path(), other.at.join("b/x")).unwrap();
        assert!(!other.holds("b/x/e") && !other.holds("b/x"));
    }

    /// REQ-DAEMON-037: neither what a repository ignores, nor what a process that died left
    /// locked, keeps an epic from being backed up whole.
    #[test]
    fn a_backup_is_whole_whatever_the_repository_says() {
        let root = tempfile::tempdir().unwrap();
        let kept = root.path().join("kept.git");
        std::fs::create_dir(&kept).unwrap();
        says(&kept, &["init", "-q", "--bare"]);
        let target = target(kept.to_str().unwrap());
        let places = Places::under(root.path());
        let clone = Clone::of(&places, &target).unwrap();
        clone.fetches().unwrap();
        let git = clone.at.join(".git");
        let hook = git.join("hooks/pre-commit");
        std::fs::create_dir_all(git.join("hooks")).unwrap();
        std::fs::write(&hook, "#!/bin/sh\nexit 1\n").unwrap();
        let runs = std::os::unix::fs::PermissionsExt::from_mode(0o755);
        std::fs::set_permissions(&hook, runs).unwrap();
        for (name, value) in [
            ("commit.gpgSign", "true"),
            ("gpg.program", "/bin/false"),
            ("core.autocrlf", "input"),
        ] {
            clone.git(&["config", name, value]).unwrap();
        }
        std::fs::write(git.join("info/exclude"), "*.log\n").unwrap();
        let under = clone.at.join("m/w/e");
        std::fs::create_dir_all(&under).unwrap();
        std::fs::write(under.join("1.log"), "a\r\n").unwrap();
        drop(clone);
        for left in [
            "config.lock",
            "HEAD.lock",
            "index.lock",
            "refs/heads/kept.lock",
        ] {
            std::fs::write(git.join(left), "").unwrap();
        }
        let clone = Clone::of(&places, &target).unwrap();
        clone.sends("m/w/e", "manifest.json", "one").unwrap();
        assert_eq!(says(&kept, &["show", "kept:m/w/e/1.log"]), "a\r\n");
    }

    #[test]
    fn a_remote_that_is_not_there_is_said() {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        let gone = root.path().join("gone.git");
        let clone = Clone::of(&places, &target(gone.to_str().unwrap())).unwrap();
        let why = clone.fetches().unwrap_err().to_string();
        assert!(why.contains("gone.git"), "{why}");
    }
}

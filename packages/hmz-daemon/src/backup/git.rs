//! The clone a target is committed in: this machine's alone, and fetched again where it is lost.

use std::ffi::OsStr;
use std::fs::{File, OpenOptions};
use std::io::{self, ErrorKind};
use std::os::unix::ffi::OsStrExt;
use std::path::{Component, Path, PathBuf};
use std::sync::Arc;
use std::sync::atomic::AtomicBool;
use std::time::Duration;

use crate::catalog::git::mirrored;
use crate::catalog::names::signed_out;
use crate::catalog::source::protects_skills;
use crate::places::Places;
use crate::store::backups::Target;
use crate::store::bundle::{REDACTED, plain};
use crate::store::epics::locks;
use crate::store::running::{Ended, Program};

/// How long one git command is given: a remote that does not answer is a backup that failed.
const PATIENCE: Duration = Duration::from_secs(120);

/// What a user's own configuration may say that a backup does not go by: signing, which may ask
/// somebody something, and line endings, which would change what is kept.
const OWN: [&str; 6] = [
    "-c",
    "commit.gpgSign=false",
    "-c",
    "push.gpgSign=false",
    "-c",
    "core.autocrlf=false",
];

/// Whose the commits of a backup are, where the user says so by variables.
const WHOSE: [&str; 4] = [
    "GIT_AUTHOR_NAME",
    "GIT_AUTHOR_EMAIL",
    "GIT_COMMITTER_NAME",
    "GIT_COMMITTER_EMAIL",
];

/// One target's clone, held against every other process and thread that uses it.
pub struct Clone {
    pub at: PathBuf,
    url: String,
    branch: String,
    /// Where hooks are run from instead, where git would run those the repository holds.
    hooks: Option<String>,
    /// What keeps a server from sending a fetch, and a push, on to where nothing protects it.
    fetching: Vec<String>,
    pushing: Vec<String>,
    left: Arc<AtomicBool>,
    _held: File,
}

impl Clone {
    pub fn of(places: &Places, target: &Target) -> io::Result<Self> {
        Self::until(places, target, &Arc::default())
    }

    /// The same, whose git ends as soon as `left` is set.
    ///
    /// None is started for a target whose URL is of a scheme nothing protects. It is the URL alone
    /// that is looked at: the user's own settings may lead git on from it to wherever they say.
    pub fn until(places: &Places, target: &Target, left: &Arc<AtomicBool>) -> io::Result<Self> {
        protects_skills(&target.url).map_err(io::Error::other)?;
        let kept = places.machine.join("backup");
        let at = kept.join(&target.name);
        std::fs::create_dir_all(&at)?;
        let held = OpenOptions::new()
            .create(true)
            .append(true)
            .open(kept.join(format!("{}.lock", target.name)))?;
        locks(&held, libc::LOCK_EX)?;
        unlocks(&at.join(".git"));
        let mut clone = Self {
            at: at.canonicalize()?,
            url: target.url.clone(),
            branch: target.branch.clone(),
            hooks: None,
            fetching: Vec::new(),
            pushing: Vec::new(),
            left: left.clone(),
            _held: held,
        };
        clone.git(&["init", "-q"])?;
        clone.hooks = hooks(&clone.at, left)?;
        clone.git(&["config", "remote.origin.url", &target.url])?;
        let all = "+refs/heads/*:refs/remotes/origin/*";
        clone.git(&["config", "remote.origin.fetch", all])?;
        clone.fetching = clone.stays(&["remote", "get-url", "--all", "origin"])?;
        clone.pushing = clone.stays(&["remote", "get-url", "--push", "--all", "origin"])?;
        Ok(clone)
    }

    /// What a git is told besides where it goes by https to what this says, which is where the
    /// user's settings lead it. Nothing where they lead it elsewhere: an older libcurl could not
    /// sign in to a plain http mirror of theirs.
    fn stays(&self, asks: &[&str]) -> io::Result<Vec<String>> {
        let Ended::Done(led, _) = self.runs(asks)? else {
            return Err(io::Error::other("git does not say where the backup is"));
        };
        let is_secure = |one: &str| {
            // By a remote helper, its name comes first.
            let helped = one.split_once("::").filter(|(name, _)| !name.contains('/'));
            let scheme = helped.map_or(one, |(_, at)| at).split_once("://");
            scheme.is_some_and(|(scheme, _)| scheme.eq_ignore_ascii_case("https"))
        };
        if !String::from_utf8_lossy(&led).lines().any(is_secure) {
            return Ok(Vec::new());
        }
        // It fails where nothing of the kind is set.
        let (Ended::Done(set, _) | Ended::Failed(set, _)) =
            self.runs(&["config", "--get-regexp", r"^protocol\.(.*\.)?allow$"])?;
        Ok(mirrored(&String::from_utf8_lossy(&set)))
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
        match self.runs(said)? {
            Ended::Done(..) => Ok(()),
            Ended::Failed(_, errors) => {
                let why = String::from_utf8_lossy(&errors);
                let why = plain(&signed_out(why.trim(), [&*self.url], REDACTED));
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
        Ok(matches!(self.runs(said)?, Ended::Done(..)))
    }

    fn runs(&self, said: &[&str]) -> io::Result<Ended> {
        // Any hook but those of a commit, which may refuse one or ask somebody something: what
        // Git LFS keeps out of a commit is sent by the one it puts here for a push.
        let hooks = if said[0] == "commit" {
            Some("core.hooksPath=/dev/null")
        } else {
            self.hooks.as_deref()
        };
        let stays: &[String] = match said[0] {
            "fetch" => &self.fetching,
            "push" => &self.pushing,
            _ => &[],
        };
        gits(&self.at, hooks, stays, &self.left, said)
    }
}

/// Takes away the locks a process that died amid a command left in a repository: nothing else
/// holds the clone now.
fn unlocks(git: &Path) {
    for one in crate::catalog::git::locks(git) {
        let _ = std::fs::remove_file(one);
    }
}

/// What keeps git from running the hooks a repository holds, where a user's configuration has it
/// look for them among a repository's own files: whoever may push there would run what they like
/// here. None where it looks elsewhere.
fn hooks(clone: &Path, left: &Arc<AtomicBool>) -> io::Result<Option<String>> {
    let own = clone.join(".git");
    let Ended::Done(said, _) = gits(
        clone,
        None,
        &[],
        left,
        &["rev-parse", "--git-path", "hooks"],
    )?
    else {
        return Err(io::Error::other("git does not say where its hooks are"));
    };
    let said = said.strip_suffix(b"\n").unwrap_or(&said);
    let mut at = clone.to_owned();
    for one in Path::new(OsStr::from_bytes(said)).components() {
        match one {
            Component::ParentDir => {
                at.pop();
            }
            Component::CurDir => {}
            one => at.push(one),
        }
    }
    let theirs = |at: &Path| at.starts_with(clone) && !at.starts_with(&own);
    let there = at.canonicalize().is_ok_and(|at| theirs(&at));
    let instead = || format!("core.hooksPath={}", own.join("hooks").display());
    Ok((there || theirs(&at)).then(instead))
}

/// Runs git in a clone, its hooks where `hooks` says or else the user's git does, told what
/// [`mirrored`] says too where that `stays`, which never asks anybody anything and ends once `left`
/// is set, or with this process's group.
fn gits(
    at: &Path,
    hooks: Option<&str>,
    stays: &[String],
    left: &Arc<AtomicBool>,
    said: &[&str],
) -> io::Result<Ended> {
    let mut git = Program::git(at)
        .within(left)
        .told(&WHOSE)
        .args(OWN)
        .args(hooks.map_or_else(Vec::new, |hooks| vec!["-c", hooks]))
        .args(stays)
        .args(said);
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
        match gits(at, None, &[], &Arc::default(), said).unwrap() {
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

    /// REQ-DAEMON-037: a clone that was not written whole is neither read nor added to.
    #[test]
    fn a_clone_a_file_could_not_be_written_in_is_not_gone_on_with() {
        use crate::catalog::git::tests::{Repository, cramped, cramped_at, large};
        let of = |at: &Path| {
            let target = target(at.join("kept.git").to_str().unwrap());
            Clone::of(&Places::under(&at.join("home")), &target).unwrap()
        };
        if let Some(at) = cramped_at() {
            // Again where the first left what it could: git has the branch checked out by then.
            for _ in 0..2 {
                let why = of(&at).fetches().unwrap_err().to_string();
                assert!(why.contains("unable to write file"), "{why}");
            }
            return;
        }
        let root = tempfile::tempdir().unwrap();
        let kept = Repository::new(&root.path().join("kept.git"));
        kept.git(&["checkout", "--quiet", "-b", "kept"]);
        kept.write("m/w/e/1.log", &large());
        kept.commit();
        cramped(
            "backup::git::tests::a_clone_a_file_could_not_be_written_in_is_not_gone_on_with",
            root.path(),
        );
        let clone = of(root.path());
        clone.fetches().unwrap();
        let held = std::fs::read_to_string(clone.at.join("m/w/e/1.log")).unwrap();
        assert_eq!(held, large());
    }

    fn hook(within: &Path, name: &str, said: &str) {
        std::fs::create_dir_all(within).unwrap();
        let at = within.join(name);
        std::fs::write(&at, format!("#!/bin/sh\n{said}\n")).unwrap();
        let runs = std::os::unix::fs::PermissionsExt::from_mode(0o755);
        std::fs::set_permissions(at, runs).unwrap();
    }

    /// REQ-DAEMON-037, REQ-DAEMON-048: what a filter of the user's keeps elsewhere, as Git LFS does, is sent by
    /// the hook that filter puts in the clone.
    #[test]
    fn what_a_filter_keeps_elsewhere_is_sent() {
        let root = tempfile::tempdir().unwrap();
        let kept = root.path().join("kept.git");
        std::fs::create_dir(&kept).unwrap();
        says(&kept, &["init", "-q", "--bare"]);
        let places = Places::under(root.path());
        let clone = Clone::of(&places, &target(kept.to_str().unwrap())).unwrap();
        clone.fetches().unwrap();
        // As Git LFS does it: a pointer is committed, and a hook sends what it points to.
        let large = root.path().join("large");
        let sent = root.path().join("sent");
        let filters = root.path().join("filter");
        hook(
            root.path(),
            "filter",
            &format!(
                "cat > '{}'\nhooks=$(git rev-parse --git-path hooks)\nmkdir -p \"$hooks\"\n\
                 printf '#!/bin/sh\\ncp %s %s\\n' '{}' '{}' > \"$hooks/pre-push\"\n\
                 chmod +x \"$hooks/pre-push\"\necho pointer",
                large.display(),
                large.display(),
                sent.display()
            ),
        );
        let filters = filters.to_str().unwrap();
        clone.git(&["config", "filter.own.clean", filters]).unwrap();
        clone
            .git(&["config", "filter.own.required", "true"])
            .unwrap();
        let attributes = clone.at.join(".git/info/attributes");
        std::fs::create_dir_all(attributes.parent().unwrap()).unwrap();
        std::fs::write(attributes, "*.log filter=own\n").unwrap();
        let under = clone.at.join("m/w/e");
        std::fs::create_dir_all(&under).unwrap();
        std::fs::write(under.join("1.log"), "all of it").unwrap();
        clone.sends("m/w/e", "manifest.json", "one").unwrap();
        assert_eq!(says(&kept, &["show", "kept:m/w/e/1.log"]), "pointer\n");
        assert_eq!(std::fs::read_to_string(sent).unwrap(), "all of it");
    }

    /// REQ-DAEMON-037, REQ-DAEMON-048: nothing a backup repository holds is run here, though the user's git
    /// looks for hooks in the repository it is in.
    #[test]
    fn nothing_a_repository_holds_is_run() {
        for kept_in in [".hooks", "./m/../.hooks", "link"] {
            let root = tempfile::tempdir().unwrap();
            let kept = root.path().join("kept.git");
            std::fs::create_dir(&kept).unwrap();
            says(&kept, &["init", "-q", "--bare"]);
            let ran = root.path().join("ran");
            let theirs = root.path().join("theirs");
            std::fs::create_dir(&theirs).unwrap();
            says(&theirs, &["init", "-q", "-b", "kept"]);
            for name in [
                "pre-push",
                "post-checkout",
                "post-index-change",
                "reference-transaction",
                "pre-commit",
                "post-commit",
            ] {
                let says = format!("touch '{}'", ran.display());
                hook(&theirs.join(".hooks"), name, &says);
            }
            std::os::unix::fs::symlink(".hooks", theirs.join("link")).unwrap();
            std::fs::create_dir(theirs.join("m")).unwrap();
            std::fs::write(theirs.join("m/x"), "").unwrap();
            let own = ["-c", "user.name=a", "-c", "user.email=a@localhost"];
            says(&theirs, &["add", "-A"]);
            says(
                &theirs,
                &[&own[..], &["commit", "-q", "-m", "one"]].concat(),
            );
            says(&theirs, &["push", "-q", kept.to_str().unwrap(), "kept"]);

            let places = Places::under(root.path());
            let target = target(kept.to_str().unwrap());
            let clone = Clone::of(&places, &target).unwrap();
            clone.git(&["config", "core.hooksPath", kept_in]).unwrap();
            drop(clone);
            let clone = Clone::of(&places, &target).unwrap();
            for round in ["one", "two"] {
                clone.fetches().unwrap();
                let under = clone.at.join("m/w/e");
                std::fs::create_dir_all(&under).unwrap();
                std::fs::write(under.join("1.log"), round).unwrap();
                clone.sends("m/w/e", "manifest.json", round).unwrap();
            }
            assert!(clone.at.join(".hooks/pre-push").is_file());
            assert!(!ran.exists(), "{kept_in}");
        }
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

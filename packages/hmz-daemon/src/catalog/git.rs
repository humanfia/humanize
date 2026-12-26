//! The repositories flows, drivers and skills are fetched from, by the `git` on `PATH`.

use std::collections::BTreeMap;
use std::ffi::OsStr;
use std::fs;
use std::io::ErrorKind;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::Duration;

use super::digest::blake2b;
use super::names::plain;
use super::placing::{Holding, Turn, put, unmoved};
use super::program::{run, told};
use crate::epic::whole;

/// How long one command is given. A repository of text files takes seconds.
const PATIENCE: Duration = Duration::from_secs(60);
/// How long one is given that has a checkout made, for which a repository is cloned with all it was.
const CHECKING_OUT: Duration = Duration::from_secs(120);

/// All that git is told of this process's environment: where it and what it runs are, where its
/// settings are, and how it reaches a host: by which ssh, with the keys of which agent, through
/// which proxy, and trusting whom.
const TOLD: [&str; 15] = [
    "PATH",
    "HOME",
    "XDG_CONFIG_HOME",
    "TMPDIR",
    "USER",
    "LOGNAME",
    "GIT_SSH_COMMAND",
    "GIT_SSH",
    "SSH_AUTH_SOCK",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "NO_PROXY",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
];

/// A `git`, told no more of this process's environment than it may be.
pub fn git_told() -> Command {
    let mut command = Command::new("git");
    // Never a prompt for a password nobody is there to type.
    told(&mut command, &TOLD).env("GIT_TERMINAL_PROMPT", "0");
    command
}

fn git(words: &[&OsStr]) -> Result<String, String> {
    within(PATIENCE, words)
}

fn within(patience: Duration, words: &[&OsStr]) -> Result<String, String> {
    let named = words.get(if words[0] == "-C" { 2 } else { 0 });
    let named = named.and_then(|one| one.to_str()).unwrap_or("");
    let ran = run(git_told().args(words), patience).map_err(|why| match why.kind() {
        ErrorKind::NotFound => "git is not installed here, and this is a git repository".to_owned(),
        _ => whole(&why, Path::new("git")),
    })?;
    match ran.well {
        None => Err(format!(
            "git {named} took longer than {}s",
            patience.as_secs()
        )),
        Some(true) => Ok(ran.out),
        Some(false) if ran.err.trim().is_empty() => Err(format!("git {named} failed")),
        Some(false) => Err(signed_out(ran.err.trim())),
    }
}

/// What git said, without what signs the URLs in it.
fn signed_out(said: &str) -> String {
    said.lines().map(plain).collect::<Vec<_>>().join("\n")
}

fn words<'a>(all: &'a [&'a str]) -> Vec<&'a OsStr> {
    all.iter().map(OsStr::new).collect()
}

fn at<'a>(repository: &'a Path, all: &'a [&'a str]) -> Vec<&'a OsStr> {
    let mut said = vec![OsStr::new("-C"), repository.as_os_str()];
    said.extend(words(all));
    said
}

/// Whether a commit is written out whole.
pub fn is_commit(said: &str) -> bool {
    said.len() == 40
        && said
            .bytes()
            .all(|one| matches!(one, b'0'..=b'9' | b'a'..=b'f'))
}

/// Whether there is a repository's working copy at a path.
pub fn is_clone(at: &Path) -> bool {
    at.join(".git").exists()
}

/// The commit a clone stands at, or "" for what is none.
pub fn standing(clone: &Path) -> String {
    if !is_clone(clone) {
        return String::new();
    }
    let said = git(&at(clone, &["rev-parse", "HEAD"]));
    said.map(|said| said.trim().to_owned()).unwrap_or_default()
}

/// Whether anything a clone tracks was written into, which fetching it again takes back.
pub fn is_edited(clone: &Path) -> bool {
    let said = ["status", "--porcelain", "--untracked-files=no"];
    is_clone(clone) && git(&at(clone, &said)).is_ok_and(|said| !said.trim().is_empty())
}

/// Whether a clone is known to be as it was fetched: with nothing written into it, and nothing
/// committed or checked out there since.
pub fn is_untouched(clone: &Path) -> bool {
    let said = ["status", "--porcelain", "--untracked-files=no"];
    let last = ["log", "--walk-reflogs", "--max-count=1", "--format=%gs"];
    is_clone(clone)
        && git(&at(clone, &said)).is_ok_and(|said| said.trim().is_empty())
        && git(&at(clone, &last)).is_ok_and(|said| {
            let said = said.trim();
            said.is_empty() || said.starts_with("clone:") || said == "reset: moving to FETCH_HEAD"
        })
}

/// Takes what a repository says now into a clone of it, whatever is in that.
pub fn refresh(clone: &Path, url: &str, to: Option<&str>) -> Result<(), String> {
    let to = to.unwrap_or("HEAD");
    git(&at(clone, &["fetch", "--depth", "1", "--", url, to]))?;
    git(&at(clone, &["reset", "--hard", "FETCH_HEAD"])).map(|_| ())
}

/// Clones a repository to a path, whole or not at all.
pub fn clone(url: &str, to: &Path, of: Option<&str>) -> Result<(), String> {
    let holding = Holding::beside(to, PATIENCE * 2)?;
    let made = holding.0.join("clone");
    // A branch or a tag is said by its short name alone: another is fetched once cloned.
    let direct = of.filter(|of| of.starts_with("refs/") || is_commit(of));
    let mut said = vec!["clone", "--depth", "1"];
    if let Some(of) = of.filter(|_| direct.is_none()) {
        said.extend(["--branch", of]);
    }
    said.extend(["--", url]);
    let mut said = words(&said);
    said.push(made.as_os_str());
    git(&said)?;
    if direct.is_some() {
        refresh(&made, url, direct)?;
    }
    if !standing(to).is_empty() {
        return Ok(());
    }
    put(&made, to)
}

/// Every tag of a repository, by name, and the commit each is at.
pub fn tags(url: &str) -> Result<Vec<(String, String)>, String> {
    let said = git(&words(&["ls-remote", "--tags", "--", url]))?;
    let mut found = BTreeMap::new();
    for line in said.lines() {
        let Some((commit, name)) = line.split_once("\trefs/tags/") else {
            continue;
        };
        // An annotated tag is said twice, the second time with the commit it is of.
        match name.strip_suffix("^{}") {
            Some(name) => found.insert(name.to_owned(), commit.to_owned()),
            None => {
                let _ = found.entry(name.to_owned()).or_insert(commit.to_owned());
                None
            }
        };
    }
    Ok(found.into_iter().collect())
}

/// A directory of a checkout, "" for all of it.
pub fn inside(checkout: &Path, within: &str) -> PathBuf {
    match within {
        "" => checkout.to_owned(),
        within => checkout.join(within),
    }
}

/// Where the checkouts of a repository are kept, one to a commit.
fn pins(pinned: &Path, url: &str) -> PathBuf {
    pinned.join(blake2b(url.as_bytes(), 8))
}

/// The checkout [`pinned`] made of a commit already, or None. Nothing is fetched.
pub fn kept(under: &Path, url: &str, commit: &str) -> Option<PathBuf> {
    let at = pins(under, url).join(commit);
    (is_commit(commit) && is_clone(&at)).then_some(at)
}

/// A checkout of a repository at the commit `of` is at now, kept under `under` and made once.
pub fn pinned(under: &Path, url: &str, of: Option<&str>) -> Result<PathBuf, String> {
    pins_within(CHECKING_OUT, (under, url, of))
}

fn pins_within(
    patience: Duration,
    (under, url, of): (&Path, &str, Option<&str>),
) -> Result<PathBuf, String> {
    let shown = plain(url);
    let kept = pins(under, url);
    let _turn = Turn::at(&kept)?;
    let commit = match of {
        Some(of) if is_commit(of) => Some(of.to_owned()),
        _ => stands_at(patience, url, of)
            .map_err(|why| format!("{shown} could not be reached: {why}"))?,
    };
    let there = commit.as_ref().map(|commit| kept.join(commit));
    if let Some(there) = there.filter(|there| is_clone(there)) {
        return Ok(there);
    }
    let named = of.map(|of| format!("@{of}")).unwrap_or_default();
    let of = commit.as_deref().or(of).unwrap_or("HEAD");
    checkout(patience, &kept, url, of)
        .map_err(|why| format!("{shown}{named} could not be fetched: {why}"))
}

fn checkout(patience: Duration, kept: &Path, url: &str, of: &str) -> Result<PathBuf, String> {
    let holding = Holding::beside(&kept.join("clone"), patience * 5)?;
    let made = holding.0.join("clone");
    let said = ["clone", "--quiet", "--no-checkout", "--", url];
    let mut said = words(&said);
    said.push(made.as_os_str());
    within(patience, &said)?;
    let said = ["checkout", "--quiet", "--detach", of, "--"];
    within(patience, &at(&made, &said))?;
    let commit = within(patience, &at(&made, &["rev-parse", "HEAD"]))?;
    let at = kept.join(commit.trim());
    match fs::rename(&made, &at) {
        // Another process made the same meanwhile.
        Err(why) if !is_clone(&at) => Err(unmoved(&why, &made, &at)),
        _ => Ok(at),
    }
}

/// The commit a ref of a repository is at, or None where it has none of that name.
fn stands_at(patience: Duration, url: &str, of: Option<&str>) -> Result<Option<String>, String> {
    let of = of.unwrap_or("HEAD");
    // Every ref whose last parts are these is answered with, so that the one meant is looked for,
    // a branch before a tag, as a clone of it takes a name.
    // The commit of an annotated tag has a name of its own, which its tag's does not match.
    let peeled = format!("{of}^{{}}");
    let said = within(patience, &words(&["ls-remote", "--", url, of, &peeled]))?;
    let lines = said.lines().filter_map(|line| line.split_once('\t'));
    let lines: BTreeMap<&str, &str> = lines.map(|(commit, name)| (name, commit)).collect();
    let mut named = ["", "refs/", "refs/heads/", "refs/tags/"]
        .into_iter()
        .map(|under| format!("{under}{of}"));
    let commit = named.find_map(|name| {
        // The commit an annotated tag is of, rather than the tag.
        let peeled = lines.get(format!("{name}^{{}}").as_str());
        peeled.or_else(|| lines.get(name.as_str())).copied()
    });
    Ok(commit.map(str::to_owned))
}

#[cfg(test)]
pub mod tests {
    use super::*;

    /// A repository of a test's own, which nothing outside this machine is asked for.
    pub struct Repository(pub PathBuf);

    impl Repository {
        pub fn new(at: &Path) -> Self {
            fs::create_dir_all(at).unwrap();
            let one = Self(at.to_owned());
            one.git(&["init", "--quiet", "--initial-branch=main"]);
            one
        }

        pub fn git(&self, all: &[&str]) -> String {
            let ran = Command::new("git")
                .args(["-c", "user.name=t", "-c", "user.email=t@t.test"])
                .args(["-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false"])
                .args(all)
                .current_dir(&self.0)
                .env("GIT_CONFIG_GLOBAL", "/dev/null")
                .env("GIT_CONFIG_SYSTEM", "/dev/null")
                .output()
                .unwrap();
            let err = String::from_utf8_lossy(&ran.stderr);
            assert!(ran.status.success(), "{all:?}: {err}");
            String::from_utf8(ran.stdout).unwrap().trim().to_owned()
        }

        pub fn write(&self, name: &str, text: &str) {
            let at = self.0.join(name);
            fs::create_dir_all(at.parent().unwrap()).unwrap();
            fs::write(at, text).unwrap();
        }

        /// Commits all there is, and says the commit.
        pub fn commit(&self) -> String {
            self.git(&["add", "--all"]);
            self.git(&["commit", "--quiet", "--allow-empty", "-m", "x"]);
            self.git(&["rev-parse", "HEAD"])
        }

        pub fn url(&self) -> String {
            format!("file://{}", self.0.display())
        }
    }

    #[test]
    fn a_clone_is_of_a_branch_a_tag_a_full_ref_or_a_commit_and_taken_on() {
        let root = tempfile::tempdir().unwrap();
        let theirs = Repository::new(&root.path().join("theirs"));
        theirs.write("a", "1");
        let first = theirs.commit();
        theirs.git(&["tag", "-a", "v1", "-m", "x"]);
        theirs.write("a", "2");
        let second = theirs.commit();
        theirs.git(&["config", "uploadpack.allowAnySHA1InWant", "true"]);
        for (at, of, commit) in [
            ("tag", Some("v1"), &first),
            ("ref", Some("refs/tags/v1"), &first),
            ("commit", Some(first.as_str()), &first),
            ("branch", Some("main"), &second),
            ("default", None, &second),
        ] {
            let to = root.path().join("clones").join(at);
            clone(&theirs.url(), &to, of).unwrap();
            assert_eq!(standing(&to), *commit, "{at}");
        }
        let to = root.path().join("clones/default");
        assert!(!is_edited(&to));
        fs::write(to.join("a"), "mine").unwrap();
        assert!(is_edited(&to));
        theirs.write("a", "3");
        let third = theirs.commit();
        refresh(&to, &theirs.url(), None).unwrap();
        assert_eq!(
            (standing(&to), fs::read_to_string(to.join("a")).unwrap()),
            (third, "3".to_owned())
        );
        assert_eq!(
            tags(&theirs.url()).unwrap(),
            [("v1".to_owned(), first.clone())]
        );
        assert_eq!(standing(root.path()), "");
    }

    #[test]
    fn what_cannot_be_cloned_leaves_nothing() {
        let root = tempfile::tempdir().unwrap();
        let to = root.path().join("clones/x");
        let url = format!("file://{}/none", root.path().display());
        clone(&url, &to, None).unwrap_err();
        assert_eq!(to.parent().unwrap().read_dir().unwrap().count(), 0);
        let why = pinned(root.path(), &url, None).unwrap_err();
        assert!(
            why.starts_with(&format!("{url} could not be reached: ")),
            "{why}"
        );
    }

    #[test]
    fn a_clone_keeps_one_made_meanwhile_and_takes_the_place_of_what_is_none() {
        let root = tempfile::tempdir().unwrap();
        let theirs = Repository::new(&root.path().join("theirs"));
        let commit = theirs.commit();
        let to = root.path().join("clone");
        fs::create_dir(&to).unwrap();
        fs::write(to.join("none"), "").unwrap();
        clone(&theirs.url(), &to, None).unwrap();
        assert_eq!(standing(&to), commit);
        assert!(!to.join("none").exists());
        // As another process has made one by the time this one is done.
        fs::write(to.join("theirs"), "").unwrap();
        theirs.commit();
        clone(&theirs.url(), &to, None).unwrap();
        assert_eq!(standing(&to), commit);
        assert!(to.join("theirs").exists());
        assert_eq!(root.path().read_dir().unwrap().count(), 2);
    }

    /// A clone, by its name in the temporary directory of a process that finds no git.
    const LEFT: &str = "clone-without-git";

    /// No test of its own: what the next one runs where there is no git.
    #[test]
    fn a_machine_without_git() {
        let at = std::env::temp_dir().join(LEFT);
        if !at.exists() {
            return;
        }
        let none = "git is not installed here, and this is a git repository";
        assert_eq!(refresh(&at, "file:///x", None).unwrap_err(), none);
        assert_eq!(clone("file:///x", &at.join("in"), None).unwrap_err(), none);
        assert_eq!((standing(&at), is_edited(&at)), (String::new(), false));
        fs::write(at.join("done"), "").unwrap();
    }

    #[test]
    fn without_git_a_fetch_says_so_and_a_clone_is_told_nothing_of() {
        let root = tempfile::tempdir().unwrap();
        let left = Repository::new(&root.path().join(LEFT));
        left.write("a", "1");
        left.commit();
        left.write("a", "2");
        assert!(!standing(&left.0).is_empty() && is_edited(&left.0));
        let ran = Command::new(std::env::current_exe().unwrap())
            .args(["--exact", "catalog::git::tests::a_machine_without_git"])
            .env("TMPDIR", root.path())
            .env("PATH", root.path())
            .output()
            .unwrap();
        let said = String::from_utf8_lossy(&ran.stdout);
        assert!(
            ran.status.success() && left.0.join("done").exists(),
            "{said}"
        );
    }

    #[test]
    fn a_checkout_is_kept_by_its_commit() {
        let root = tempfile::tempdir().unwrap();
        let under = root.path().join("pinned");
        let theirs = Repository::new(&root.path().join("theirs"));
        theirs.write("a", "1");
        let first = theirs.commit();
        let at = pinned(&under, &theirs.url(), None).unwrap();
        assert!(at.ends_with(&first));
        assert_eq!(kept(&under, &theirs.url(), &first), Some(at.clone()));
        fs::write(at.join("mark"), "").unwrap();
        theirs.write("a", "2");
        let second = theirs.commit();
        assert_eq!(kept(&under, &theirs.url(), &second), None);
        assert!(
            pinned(&under, &theirs.url(), Some("main"))
                .unwrap()
                .ends_with(&second)
        );
        // Listed before it, and another branch all the same.
        theirs.git(&["checkout", "--quiet", "-b", "feat/main"]);
        theirs.write("a", "3");
        let third = theirs.commit();
        theirs.git(&["tag", "-a", "-m", "x", "v1"]);
        for (of, commit) in [
            ("main", &second),
            ("heads/main", &second),
            ("refs/heads/main", &second),
            ("feat/main", &third),
            ("v1", &third),
        ] {
            let at = pinned(&under, &theirs.url(), Some(of)).unwrap();
            assert!(at.ends_with(commit), "{of}");
        }
        // A branch before a tag of its name, as git's own clone takes it.
        theirs.git(&["branch", "both", &first]);
        theirs.git(&["branch", "again", &first]);
        theirs.git(&["tag", "both", &third]);
        theirs.git(&["tag", "-a", "-m", "x", "again", &third]);
        for of in ["both", "again"] {
            let at = pinned(&under, &theirs.url(), Some(of)).unwrap();
            assert!(at.ends_with(&first), "{of}");
        }
        pinned(&under, &theirs.url(), Some("none")).unwrap_err();
        // Kept already, so that nothing is asked of a repository that is gone.
        fs::remove_dir_all(&theirs.0).unwrap();
        let again = pinned(&under, &theirs.url(), Some(&first)).unwrap();
        assert!(again.join("mark").is_file());
        assert_eq!(kept(&under, &theirs.url(), "../x"), None);
    }

    /// A checkout is given the 120 s Python gives each of its commands.
    #[test]
    fn each_command_of_a_checkout_has_as_long_as_that_is_given() {
        assert_eq!(CHECKING_OUT.as_secs(), 120);
        let root = tempfile::tempdir().unwrap();
        // It takes connections, and never says a word.
        let silent = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let url = format!("git://{}/x", silent.local_addr().unwrap());
        let commit = "a".repeat(40);
        for (of, slow) in [(None, "ls-remote"), (Some(commit.as_str()), "clone")] {
            let given = (root.path(), url.as_str(), of);
            let why = pins_within(Duration::from_secs(1), given).unwrap_err();
            let end = format!(": git {slow} took longer than 1s");
            assert!(why.ends_with(&end), "{why}");
        }
    }

    #[test]
    fn what_git_says_is_shown_without_what_signs_a_url() {
        assert_eq!(
            signed_out("fatal: 'https://u:tok@h/r'\nno"),
            "fatal: 'https://***@h/r'\nno"
        );
    }
}

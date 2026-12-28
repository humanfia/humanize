//! REQ-DAEMON-034, REQ-DAEMON-065: what git ignores as a rewind is asked for, and every `.hmz/`, are
//! there after it as they were, whatever the rules, the files and the names of the commit rewound to.

use std::collections::BTreeMap;
use std::fs;
use std::os::unix::ffi::OsStringExt;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::Arc;
use std::sync::atomic::{AtomicI32, Ordering};

use hmz_daemon::seam::env::EnvDriver;
use hmz_daemon::seam::reach::{Controller, Envs};
use nix::sys::signal::{Signal, killpg};
use nix::unistd::Pid;
use proptest::prelude::*;

use crate::common::partial::Partial;
use crate::common::pythons::script;
use crate::controller::{Double, Over};
use crate::home::{Home, rewound};

mod spared;
mod told;
mod workspaces;

/// A repository, and the home of the environments opened in it.
struct Tree {
    home: Home,
    at: PathBuf,
}

fn asks(at: &Path, args: &[&str]) -> Vec<u8> {
    let said = Command::new("git")
        .args(["-c", "user.name=a", "-c", "user.email=a@b"])
        .args(args)
        .current_dir(at)
        .env("GIT_CONFIG_GLOBAL", "/dev/null")
        .env("GIT_CONFIG_NOSYSTEM", "1")
        .output()
        .unwrap();
    assert!(said.status.success(), "{args:?}: {said:?}");
    said.stdout
}

impl Tree {
    fn new() -> Self {
        let home = Home::new("");
        let at = home.work();
        asks(&at, &["init", "-q", "-b", "main"]);
        Self { home, at }
    }

    fn git(&self, args: &[&str]) -> String {
        String::from_utf8(asks(&self.at, args)).unwrap()
    }

    /// Writes a file, whatever was in its way.
    fn puts(&self, name: &str, said: &str) {
        puts(&self.at, name, said);
    }

    fn commits(&self) {
        self.git(&["add", "-A"]);
        self.git(&["commit", "-qm", "one", "--allow-empty"]);
    }

    fn reads(&self, name: &str) -> Option<String> {
        fs::read_to_string(self.at.join(name)).ok()
    }

    async fn rewinds(&self, from: &str, to: &str, fetches: bool) -> Result<(), String> {
        let env = self.home.envs.local(&self.at.join(from)).await.unwrap();
        let said = env.rewind(to, fetches).await;
        env.close().await;
        said.map_err(|why| why.to_string())
    }

    /// What there is beside the index: a lock, and the files of a rewind.
    fn beside(&self) -> Vec<PathBuf> {
        let left = fs::read_dir(self.at.join(".git")).unwrap();
        left.map(|one| one.unwrap())
            .filter(|one| one.file_name().to_str().unwrap().starts_with("index."))
            .map(|one| one.path())
            .collect()
    }

    /// Names no `index` of ours is left under, nor a lock.
    fn is_tidy(&self) -> bool {
        self.beside().is_empty()
    }

    /// Has what is beside the index be hours old.
    fn ages(&self) {
        let then = std::time::SystemTime::now() - std::time::Duration::from_hours(2);
        for one in self.beside() {
            let file = fs::File::options().write(true).open(one).unwrap();
            file.set_modified(then).unwrap();
        }
    }
}

fn puts(root: &Path, name: &str, said: &str) {
    let at = root.join(name);
    let mut above = root.to_owned();
    for part in Path::new(name).parent().unwrap() {
        above.push(part);
        if fs::symlink_metadata(&above).is_ok_and(|one| !one.is_dir()) {
            fs::remove_file(&above).unwrap();
        }
    }
    fs::create_dir_all(above).unwrap();
    if at.is_dir() {
        fs::remove_dir_all(&at).unwrap();
    }
    fs::write(at, said).unwrap();
}

/// Ignored as this is called, by rules the commit has not, has others for, or has none of.
#[tokio::test]
async fn req_daemon_034_what_is_ignored_now_is_left_whatever_was_then() {
    let rules = "*.env\nwt/\nkept/\ntarget/\n";
    for (then, nested, now, fetches) in [
        // Older: it ignores less.
        (Some("*.log\n"), None, Some(rules), false),
        (Some("*.log\n"), None, Some(rules), true),
        // None at all then.
        (None, None, Some(rules), false),
        // The same ones in a directory's own, then others.
        (
            Some("*.log\n"),
            Some("!*.env\n!target/\n"),
            Some(rules),
            false,
        ),
        // Neither now nor then in a file of the tree: see below.
        (None, None, None, false),
        (None, None, None, true),
    ] {
        let tree = Tree::new();
        tree.puts("a", "a\n");
        tree.puts("sub/a", "a\n");
        if let Some(then) = then {
            tree.puts(".gitignore", then);
        }
        if let Some(nested) = nested {
            tree.puts("sub/.gitignore", nested);
        }
        tree.commits();
        let _ = fs::remove_file(tree.at.join("sub/.gitignore"));
        if let Some(now) = now {
            tree.puts(".gitignore", now);
        } else if fetches {
            tree.puts(".git/info/exclude", rules);
        } else {
            let own = tree.at.with_file_name("ignores");
            fs::write(&own, rules).unwrap();
            tree.git(&["config", "core.excludesFile", own.to_str().unwrap()]);
        }
        tree.git(&["worktree", "add", "-q", "wt"]);
        let ignored = [
            ".env",
            "sub/my.env",
            "new/deep/my.env",
            "kept/deep/x",
            "sub/target/x",
            "wt/new",
        ];
        for name in ignored {
            tree.puts(name, name);
        }
        fs::create_dir_all(tree.at.join("kept/empty/deep")).unwrap();
        for name in ["new/deep/x", "loose", "other/deep/x", "a", "sub/a"] {
            tree.puts(name, "mine\n");
        }
        asks(&tree.at.join("other"), &["init", "-q"]);
        fs::create_dir_all(tree.at.join("empty/deep")).unwrap();

        tree.rewinds("", "HEAD", fetches).await.unwrap();

        for name in ignored {
            assert_eq!(tree.reads(name).as_deref(), Some(name), "{name}, {then:?}");
        }
        assert!(tree.at.join("wt/.git").exists() && tree.at.join("kept/empty/deep").exists());
        assert_eq!(tree.reads("a").as_deref(), Some("a\n"));
        assert_eq!(tree.reads("sub/a").as_deref(), Some("a\n"));
        assert_eq!(tree.reads(".gitignore").as_deref(), then);
        assert_eq!(tree.reads("sub/.gitignore").as_deref(), nested);
        for name in ["new/deep/x", "loose", "other", "empty"] {
            assert!(!tree.at.join(name).exists(), "{name} is there");
        }
        assert!(tree.is_tidy());
    }
}

/// What is ignored now is where the commit has files of its own: those alone are not put back.
#[tokio::test]
async fn req_daemon_034_an_ignored_file_is_not_written_over() {
    let tree = Tree::new();
    for name in [
        "a", "settings", "dist/one", "dist/two", "dir", "file/x", "Data",
    ] {
        tree.puts(name, "then\n");
    }
    tree.commits();
    tree.git(&["rm", "-qr", "."]);
    let rules = "settings\ndist/\ndir/*.env\nfile\ndata\n";
    tree.puts(".gitignore", rules);
    tree.commits();
    let later = tree.git(&["rev-parse", "HEAD"]).trim().to_owned();
    let held = ["settings", "dist/one", "dist/mine", "dir/my.env", "file"];
    for name in held {
        tree.puts(name, "mine\n");
    }

    tree.rewinds("", "HEAD~1", false).await.unwrap();

    for name in held {
        assert_eq!(tree.reads(name).as_deref(), Some("mine\n"), "{name}");
    }
    assert_eq!(tree.reads("a").as_deref(), Some("then\n"));
    assert_eq!(tree.reads("dist/two").as_deref(), Some("then\n"));
    // What was not put back is said by git to differ, and nothing else is.
    let said = tree.git(&["diff", "--name-only"]);
    assert_eq!(said, "dir\ndist/one\nfile/x\nsettings\n");
    assert_eq!(tree.git(&["diff", "--cached", "--name-only"]), "");

    // Two names a file system takes for one are one.
    tree.git(&["reset", "-q", "--hard", &later]);
    tree.git(&["clean", "-ffdqx"]);
    tree.git(&["config", "core.ignorecase", "true"]);
    tree.puts("data", "mine\n");
    tree.rewinds("", "HEAD~1", false).await.unwrap();
    assert_eq!(tree.reads("data").as_deref(), Some("mine\n"));
    let named = fs::read_dir(&tree.at).unwrap();
    let named: Vec<_> = named.map(|one| one.unwrap().file_name()).collect();
    assert!(!named.contains(&"Data".into()) && named.contains(&"settings".into()));
}

/// The `.hmz` of the workspace is its own however git spells the way to it, where a file system
/// takes two names for one: as of a directory that was renamed to another case since.
#[tokio::test]
async fn req_daemon_034_the_hmz_of_a_workspace_is_spared_however_git_spells_it() {
    let tree = Tree::new();
    tree.git(&["config", "core.ignorecase", "true"]);
    for name in ["a", "sub/a"] {
        tree.puts(name, "one\n");
    }
    tree.commits();
    tree.puts("Sub/.hmz/f", "one\n");
    tree.git(&["update-index", "--add", "--cacheinfo", &{
        let blob = tree.git(&["hash-object", "-w", "Sub/.hmz/f"]);
        format!("100644,{},Sub/.hmz/f", blob.trim())
    }]);
    tree.git(&["commit", "-qm", "two"]);
    tree.puts("Sub/.hmz/f", "mine\n");
    // Such a file system finds it by the other name too.
    tree.puts("sub/.hmz/g", "mine\n");
    tree.puts("a", "two\n");
    tree.rewinds("sub", "HEAD~1", false).await.unwrap();
    assert_eq!(tree.reads("a").as_deref(), Some("one\n"));
    for name in ["Sub/.hmz/f", "sub/.hmz/g"] {
        assert_eq!(tree.reads(name).as_deref(), Some("mine\n"), "{name}");
    }
}

/// A directory where git has a file is ignored as any other is, a repository of its own too.
#[tokio::test]
async fn req_daemon_034_what_is_ignored_where_a_file_was_is_left() {
    for is_repository in [false, true] {
        let tree = Tree::new();
        for name in [".gitignore", "a", "b", "c"] {
            tree.puts(name, "a/\nb/x\n");
        }
        tree.commits();
        let mine = ["a/x", "b/x", "b/.hmz/x", "c/.hmz/x"];
        for name in mine {
            tree.puts(name, "mine\n");
        }
        for name in ["b/y", "c/y"] {
            tree.puts(name, "mine\n");
        }
        if is_repository {
            asks(&tree.at.join("a"), &["init", "-q"]);
            asks(&tree.at.join("a"), &["add", "x"]);
            asks(&tree.at.join("a"), &["commit", "-qm", "one"]);
        }
        tree.rewinds("c", "HEAD", false).await.unwrap();
        for name in mine {
            assert_eq!(tree.reads(name).as_deref(), Some("mine\n"), "{name}");
        }
        for name in ["b/y", "c/y"] {
            assert!(!tree.at.join(name).exists(), "{name} is there");
        }
        assert_eq!(tree.at.join("a/.git").exists(), is_repository);
    }
}

/// An ignored directory with nothing in it has nothing to lose to a file of the commit.
#[tokio::test]
async fn an_empty_ignored_directory_gives_way_to_a_file() {
    let tree = Tree::new();
    for name in ["a", "b", "c/x"] {
        tree.puts(name, "then\n");
    }
    tree.commits();
    tree.puts(".gitignore", "void/\nb/\n");
    for name in ["a", "b", "c/x"] {
        fs::remove_file(tree.at.join(name)).unwrap();
        fs::create_dir_all(tree.at.join(name).join("deep/void")).unwrap();
    }
    tree.puts("a/x", "now\n");
    tree.rewinds("", "HEAD", false).await.unwrap();
    for name in ["a", "b", "c/x"] {
        assert_eq!(tree.reads(name).as_deref(), Some("then\n"), "{name}");
    }
    assert_eq!(tree.git(&["status", "--porcelain"]), "");
}

/// A workspace may be any directory of its repository, and has its `.hmz/` in it. That one, the one at
/// the top and any other are left alone, and what is named like it is files as others are.
///
/// REQ-DAEMON-065, REQ-DAEMON-066.
#[tokio::test]
async fn req_daemon_034_the_hmz_of_a_workspace_is_left() {
    for sub in ["sub", "a [1]*?", "-dash", "a\nb", "\u{e9} \"q\"\\", " "] {
        for fetches in [false, true] {
            let tree = Tree::new();
            let within = |name: &str| format!("{sub}/{name}");
            tree.puts(&within("a"), "a\n");
            tree.puts(&within(".hmz/flows/told/f"), "one\n");
            tree.puts(".hmz/told", "one\n");
            tree.puts("other/.hmz/told", "one\n");
            tree.commits();
            for name in [&within(".hmz/flows/told/f"), &within(".hmz/flows/new/f")] {
                tree.puts(name, "two\n");
            }
            for name in [".hmz/new", "other/.hmz/told", "other/.hmz/new"] {
                tree.puts(name, "two\n");
            }
            let env = tree.home.envs.local(&tree.at.join(sub)).await.unwrap();
            let kept = env.snapshot(Some("kept")).await.unwrap();
            let named = tree.names(&["ls-tree", "-rz", "--name-only", &kept]);
            let is_named = |name: &str| named.contains(&PathBuf::from(name));
            assert!(!is_named("other/.hmz/new"), "{named:?}");
            assert_eq!(
                tree.has(&kept, Path::new("other/.hmz/told")),
                Some("one\n".into())
            );
            assert!(!is_named(".hmz/new"), "{named:?}");
            assert!(!is_named(&within(".hmz/flows/new/f")), "{named:?}");

            let left = [
                ".hmz/told",
                ".hmz/new",
                &within(".hmz/flows/told/f"),
                &within(".hmz/flows/new/f"),
                "other/.hmz/told",
                "other/.hmz/new",
                "other/.hmz/later",
                &within("deeper/.hmz/f"),
            ];
            let others = ["other/.hmzs/f", "other/a.hmz", &within("hmz")];
            tree.git(&["add", &format!("./{}", within(".hmz"))]);
            for to in [&*kept, "HEAD"] {
                for name in left.iter().chain(&others) {
                    tree.puts(name, "mine\n");
                }
                env.rewind(to, fetches).await.unwrap();
                for name in left {
                    assert_eq!(tree.reads(name).as_deref(), Some("mine\n"), "{name:?}");
                }
                for name in others {
                    assert!(!tree.at.join(name).exists(), "{name:?} is there");
                }
                assert_eq!(tree.reads(&within("a")).as_deref(), Some("a\n"));
                assert_eq!(tree.git(&["diff", "--cached", "--name-only"]), "");
            }
            env.close().await;
        }
    }
}

/// Where a file system takes every spelling of a name for one, any spelling of `.hmz` is that one,
/// though git has it by another; elsewhere it is files as others are.
#[tokio::test]
async fn req_daemon_034_a_hmz_spelled_otherwise_is_left_where_that_is_the_same() {
    for folds in [true, false] {
        let tree = Tree::new();
        tree.puts("a", "one\n");
        tree.puts("Sub/a", "one\n");
        if !folds && tree.at.join("A").exists() {
            return;
        }
        tree.git(&["config", "core.ignorecase", &folds.to_string()]);
        tree.git(&["add", "a", "Sub/a"]);
        tree.git(&["commit", "-qm", "one"]);
        let told = [".HMZ/told", "Sub/.Hmz/told"];
        for name in told {
            tree.puts(name, "one\n");
        }
        tree.git(&["add", "-f", told[0], told[1]]);
        tree.git(&["commit", "-qm", "two"]);
        let new = [".hmz/new", "Sub/.hmz/new"];
        for name in told.iter().chain(&new) {
            tree.puts(name, "mine\n");
        }

        let env = tree.home.envs.local(&tree.at.join("Sub")).await.unwrap();
        let kept = env.snapshot(Some("kept")).await.unwrap();
        for name in told {
            let held = if folds { "one\n" } else { "mine\n" };
            assert_eq!(
                tree.has(&kept, Path::new(name)),
                Some(held.into()),
                "{name}"
            );
        }
        for (to, is_there) in [("HEAD~1", folds), (&*kept, true)] {
            env.rewind(to, false).await.unwrap();
            for name in told {
                assert_eq!(
                    tree.at.join(name).exists(),
                    is_there,
                    "{name}, {to}, {folds}"
                );
                assert!(
                    !is_there || tree.reads(name).unwrap() == "mine\n",
                    "{name}, {to}"
                );
            }
            for name in new {
                assert_eq!(tree.reads(name).as_deref(), Some("mine\n"), "{name}, {to}");
            }
        }
        env.close().await;
    }
}

/// On a disk that takes every spelling of a name for one: a directory renamed to another case since
/// git took it, and opened by either, has its `.hmz` and that at the top left by a snapshot and by a
/// rewind, to a commit that has them and to one that has not.
#[tokio::test]
async fn req_daemon_034_the_hmz_of_a_renamed_workspace_is_left_on_a_disk_that_folds_case() {
    for from in ["sub", "SUB"] {
        let tree = Tree::new();
        tree.puts("a", "one\n");
        tree.puts("sub/a", "one\n");
        tree.commits();
        if !tree.at.join("SUB").exists() {
            eprintln!("skipped: the names of this disk differ by case");
            return;
        }
        // As git itself finds a disk to be as it makes a repository there.
        assert_eq!(tree.git(&["config", "core.ignorecase"]), "true\n");
        let told = [".HMZ/told", "sub/.HMZ/told"];
        for name in told {
            tree.puts(name, "one\n");
        }
        tree.commits();
        fs::rename(tree.at.join("sub"), tree.at.join("SUB")).unwrap();
        for name in ["a", "sub/a"] {
            tree.puts(name, "two\n");
        }
        let held = [".hmz/told", ".hmz/new", "sub/.hmz/told", "sub/.hmz/new"];
        for name in held {
            tree.puts(name, "mine\n");
        }

        let env = tree.home.envs.local(&tree.at.join(from)).await.unwrap();
        let kept = env.snapshot(Some("kept")).await.unwrap();
        let has = |name: &str| {
            let said = tree.git(&["ls-tree", "-r", "--name-only", &kept]);
            let mut said = said.lines().filter(|one| one.to_lowercase() == name);
            let one = said.next().map(ToOwned::to_owned);
            assert_eq!(said.next(), None, "{name} is there twice");
            tree.has(&kept, Path::new(&one?))
        };
        for name in ["a", "sub/a"] {
            assert_eq!(has(name), Some("two\n".into()), "{name}, {from}");
        }
        for name in held {
            let was = name.ends_with("told").then(|| "one\n".into());
            assert_eq!(has(name), was, "{name}, {from}");
        }
        for (to, a) in [("HEAD~1", "one\n"), (&*kept, "two\n"), ("HEAD", "one\n")] {
            let to = tree.git(&["rev-parse", to]);
            env.rewind(to.trim(), false).await.unwrap();
            for name in ["a", "sub/a"] {
                assert_eq!(tree.reads(name).as_deref(), Some(a), "{name}, {to}, {from}");
            }
            for name in held {
                let said = tree.reads(name);
                assert_eq!(said.as_deref(), Some("mine\n"), "{name}, {to}, {from}");
            }
        }
        assert!(tree.is_tidy());
        env.close().await;
    }
}

/// A workspace that is ignored, or whose `.hmz/` is, is snapshotted and rewound as any is.
#[tokio::test]
async fn an_ignored_hmz_is_no_hindrance() {
    for rules in [".hmz/\n", "sub/\n", ".hmz\nsub\n"] {
        for from in ["", "sub"] {
            let tree = Tree::new();
            tree.puts("a", "one\n");
            tree.puts(".gitignore", rules);
            tree.commits();
            for name in ["a", ".hmz/f", "sub/.hmz/f", "sub/x"] {
                tree.puts(name, "two\n");
            }
            let env = tree.home.envs.local(&tree.at.join(from)).await.unwrap();
            let kept = env.snapshot(Some("kept")).await.unwrap();
            tree.puts("a", "three\n");
            tree.puts("new", "three\n");
            env.rewind(&kept, false).await.unwrap();
            env.close().await;
            for name in ["a", ".hmz/f", "sub/.hmz/f", "sub/x"] {
                assert_eq!(
                    tree.reads(name).as_deref(),
                    Some("two\n"),
                    "{name}, {rules:?}"
                );
            }
            assert_eq!(tree.reads("new"), None);
        }
    }
}

/// A submodule is left to itself, and an untracked repository goes unless it is ignored.
#[tokio::test]
async fn req_daemon_034_a_submodule_keeps_what_it_has() {
    let tree = Tree::new();
    let from = tree.at.with_file_name("from");
    fs::create_dir(&from).unwrap();
    asks(&from, &["init", "-q", "-b", "main"]);
    puts(&from, "in", "in\n");
    puts(&from, ".gitignore", "*.env\n");
    asks(&from, &["add", "-A"]);
    asks(&from, &["commit", "-qm", "one"]);
    let from = from.to_str().unwrap();
    let adds = ["-c", "protocol.file.allow=always", "submodule", "--quiet"];
    tree.git(&[&adds[..], &["add", from, "lib"]].concat());
    tree.puts(".gitignore", "none\n");
    tree.commits();
    tree.puts(".gitignore", "vendor/\n");
    let mine = ["lib/my.env", "lib/in", "lib/new", "lib/.hmz/f", "vendor/in"];
    asks(&tree.at, &["clone", "-q", from, "vendor"]);
    asks(&tree.at, &["clone", "-q", from, "loose"]);
    for name in mine {
        tree.puts(name, "mine\n");
    }
    tree.rewinds("", "HEAD", false).await.unwrap();
    for name in mine {
        assert_eq!(tree.reads(name).as_deref(), Some("mine\n"), "{name}");
    }
    assert!(tree.at.join("vendor/.git").exists());
    assert!(!tree.at.join("loose").exists());
}

/// A rewind that cannot be done leaves what no commit has.
#[tokio::test]
async fn req_daemon_034_a_rewind_that_fails_half_way_loses_nothing_untracked() {
    let tree = Tree::new();
    tree.puts("a", "one\n");
    tree.puts("b", "one\n");
    tree.commits();
    tree.puts("a", "two\n");
    tree.puts("b", "two\n");
    tree.commits();
    let head = tree.git(&["rev-parse", "HEAD"]);
    let staged = tree.git(&["ls-files", "-s"]);
    for name in ["loose", "dir/x", ".hmz/f"] {
        tree.puts(name, "mine\n");
    }
    let stands = || {
        for name in ["loose", "dir/x", ".hmz/f"] {
            assert_eq!(tree.reads(name).as_deref(), Some("mine\n"), "{name}");
        }
        assert_eq!(tree.git(&["rev-parse", "HEAD"]), head);
        assert_eq!(tree.git(&["ls-files", "-s"]), staged);
    };

    // The contents of a file are gone.
    let gone = tree.git(&["rev-parse", "HEAD~1:b"]);
    let gone = tree
        .at
        .join(".git/objects")
        .join(&gone[..2])
        .join(gone[2..].trim());
    let held = fs::read(&gone).unwrap();
    fs::remove_file(&gone).unwrap();
    let why = tree.rewinds("", "HEAD~1", false).await.unwrap_err();
    assert!(why.starts_with("could not rewind"), "{why}");
    stands();
    assert!(tree.is_tidy());
    fs::write(&gone, held).unwrap();

    // Another git is at work: nothing at all is done.
    tree.puts("a", "mine\n");
    tree.puts(".git/index.lock", "");
    let why = tree.rewinds("", "HEAD~1", false).await.unwrap_err();
    assert!(why.contains("index.lock"), "{why}");
    stands();
    assert_eq!(tree.reads("a").as_deref(), Some("mine\n"));
    assert!(tree.at.join(".git/index.lock").exists(), "it is not ours");
    fs::remove_file(tree.at.join(".git/index.lock")).unwrap();

    tree.rewinds("", "HEAD~1", false).await.unwrap();
    assert_eq!(tree.reads("a").as_deref(), Some("one\n"));
    assert_eq!(tree.reads("loose"), None);
}

/// Where a program is on the PATH.
fn found(program: &str) -> Option<PathBuf> {
    std::env::split_paths(&std::env::var_os("PATH")?)
        .map(|one| one.join(program))
        .find(|one| one.is_file())
}

/// What a script says to have all of a rewind be killed.
const KILLS: &str = "kill -KILL 0";

/// A repository on a machine whose programs may be others than they are here.
struct Afar {
    tree: Tree,
    double: Arc<Double>,
    env: Arc<dyn EnvDriver>,
}

impl Afar {
    async fn new() -> Self {
        let machine = "[runtimes.double.b.sandbox]\ntarget = \"ssh://box\"\nmanaged = false\n";
        let double = Arc::<Double>::default();
        let over: Arc<dyn Controller> = Arc::new(Over(double.clone()));
        let home = Home::with(machine, Some(over));
        let at = home.work();
        *double.state.lock().unwrap() = Some(at.with_file_name("theirs"));
        asks(&at, &["init", "-q", "-b", "main"]);
        // For long, as the machine may be busy with everything that is tested beside this.
        let within = std::time::Duration::from_secs(60);
        let spec = home.spec("b");
        let opened = tokio::time::timeout(within, home.envs.open(&spec)).await;
        let env = opened.expect("it is reached").unwrap();
        let tree = Tree { home, at };
        Self { tree, double, env }
    }

    /// Has a program there be this script, in which `$0` is a name for what it is instead of.
    fn has(&self, program: &str, text: &str) {
        let bin = self.tree.at.with_file_name("bin");
        fs::create_dir_all(&bin).unwrap();
        let real = found(program).unwrap();
        // Who is to be killed is written down first, for `mends`.
        let group = self.killed();
        let kills = format!("{{ ps -o pgid= -p $$ >'{}'; {KILLS}; }}", group.display());
        let said = text.replace("$0", real.to_str().unwrap());
        script(&bin.join(program), &said.replace(KILLS, &kills));
        let path = std::env::var("PATH").unwrap();
        *self.double.path.lock().unwrap() = Some(format!("{}:{path}", bin.display()));
    }

    /// Has the machine be one whose tools are BusyBox's, where there is one here.
    fn has_busybox(&self) -> bool {
        let Some(busybox) = found("busybox") else {
            return false;
        };
        let bin = self.tree.at.with_file_name("busy");
        fs::create_dir_all(&bin).unwrap();
        for one in PROGRAMS.iter().filter(|one| **one != "git") {
            std::os::unix::fs::symlink(&busybox, bin.join(one)).unwrap();
        }
        let path = std::env::var("PATH").unwrap();
        *self.double.path.lock().unwrap() = Some(format!("{}:{path}", bin.display()));
        true
    }

    fn killed(&self) -> PathBuf {
        self.tree.at.with_file_name("killed")
    }

    /// Has every program there be what it is here, once nobody is left whom one there killed. A Mac
    /// says nothing to one that another of its group is just starting, which goes on and does what
    /// is told to the next.
    fn mends(&self) {
        if let Ok(group) = fs::read_to_string(self.killed()) {
            fs::remove_file(self.killed()).unwrap();
            let group = Pid::from_raw(group.trim().parse().unwrap());
            let until = std::time::Instant::now() + std::time::Duration::from_secs(20);
            // One that ended and that nobody has reaped yet is still told on Linux, which told all.
            while cfg!(not(target_os = "linux")) && killpg(group, Signal::SIGKILL).is_ok() {
                assert!(std::time::Instant::now() < until, "{group} goes on");
                std::thread::sleep(std::time::Duration::from_millis(5));
            }
        }
        *self.double.path.lock().unwrap() = None;
    }
}

/// The programs a rewind runs, each taking a number as it begins, and the one whose number is in
/// `at` going no further. None outlives the directory they are counted in.
const COUNTS: &str = r#"
n=0; cd {count} || exit 1; for one in *; do n=$((n + 1)); done
while ! (set -C; : >"$n") 2>/dev/null; do [ -e "$n" ] || exit 1; n=$((n + 1)); done
cd "$OLDPWD"
read -r at <{at}
if [ "$n" = "$at" ]; then
  ps -o pgid= -p $$ >{at}.pid
  PATH={paths} exec sleep 60
fi
PATH={paths} exec '$0' "$@""#;
const PROGRAMS: &[&str] = &[
    "git", "awk", "sed", "cat", "rm", "mv", "cp", "ln", "sort", "mktemp", "grep", "uname",
    "readlink", "find", "xargs", "head", "wc", "cmp", "ls", "id", "chmod", "touch", "stat",
];

/// A process group a test had begin, which goes as the test does.
struct Group(AtomicI32);

impl Group {
    fn ends(&self) {
        let pid = self.0.swap(0, Ordering::Relaxed);
        if pid > 1 {
            let _ = killpg(Pid::from_raw(pid), Signal::SIGKILL);
        }
    }
}

impl Drop for Group {
    fn drop(&mut self) {
        self.ends();
    }
}

/// A find that says nothing of a directory it cannot read, where told to begin there, but that it
/// failed, as a Mac's does.
const SILENT: &str = r#"
many=0 at= failed=0
for one do
  shift
  case $at$one in
    -* | "(") at=x ;;
    x*) ;;
    *) if [ -d "$one" ] && [ ! -r "$one" ]; then failed=1; continue; fi; many=1 ;;
  esac
  set -- "$@" "$one"
done
[ "$many" = 1 ] || exit 1
'$0' "$@" && exit "$failed""#;

/// An awk that takes no comparison printed as it stands, as a Mac's does not: only in parentheses.
const OF_A_MAC: &str = "\
for one do
  case $one in -*) continue ;; esac
  if printf '%s\n' \"$one\" | grep -Eq 'print [^(\";}]*(==|!=|<=|>=|~)'; then
    echo 'awk: syntax error' >&2; exit 2
  fi
done
exec '$0' \"$@\"";

/// A snapshot is taken and gone back to on a machine whose awk is a Mac's.
#[tokio::test]
async fn an_awk_of_a_mac_reads_every_program() {
    let afar = Afar::new().await;
    let tree = &afar.tree;
    tree.puts("a", "one\n");
    tree.puts(".hmz/told", "one\n");
    tree.git(&["add", "-f", "."]);
    tree.commits();
    afar.has("awk", OF_A_MAC);
    tree.puts("a", "two\n");
    tree.puts("b", "two\n");
    let kept = afar.env.snapshot(Some("kept")).await.unwrap();
    tree.puts("a", "three\n");
    tree.puts("c", "three\n");
    afar.env.rewind(&kept, false).await.unwrap();
    assert_eq!(tree.reads("a").as_deref(), Some("two\n"));
    assert_eq!(tree.reads("b").as_deref(), Some("two\n"));
    assert_eq!(tree.reads("c"), None);
    afar.env.close().await;
}

/// Ended by a signal at the start of any program it runs, one it hears of or one it does not, a
/// rewind asked for again does it all, and spares what the first was to: the rules put back by then
/// may not.
async fn is_whole_the_second_time(by: Signal, (lane, lanes): (usize, usize)) {
    let afar = Afar::new().await;
    let tree = &afar.tree;
    for name in [
        "a",
        "settings",
        "dist/one",
        "dist/two",
        "d\u{e9}/one",
        "c/.hmz/told",
    ] {
        tree.puts(name, "one\n");
    }
    tree.commits();
    tree.git(&["rm", "-qr", "settings", "dist", "d\u{e9}"]);
    tree.puts("a", "two\n");
    tree.puts(".gitignore", "*.env\nsettings\ndist/\nd\u{e9}/\n");
    tree.commits();
    let ignored = [
        "my.env",
        "sub/my.env",
        "dist/mine",
        "dist/one",
        "settings",
        "d\u{e9}/one",
        ".hmz/f",
        "b/.hmz/flows/f",
        "c/.hmz/told",
        "c/.hmz/new",
    ];
    for name in ignored.iter().chain(&["loose"]) {
        tree.puts(name, "mine\n");
    }
    let to = tree.git(&["rev-parse", "HEAD~1"]).trim().to_owned();
    let beside = |name: &str| tree.at.with_file_name(name);
    let (count, at) = (beside("count"), beside("at"));
    let base = beside("base");
    fs::rename(&tree.at, &base).unwrap();
    let paths = std::env::var("PATH").unwrap();
    for one in PROGRAMS {
        let said = COUNTS.replace("{count}", count.to_str().unwrap());
        let said = said.replace("{at}", at.to_str().unwrap());
        afar.has(one, &said.replace("{paths}", &paths));
    }
    let ours = afar.double.path.lock().unwrap().clone();
    let group = Group(AtomicI32::new(0));
    for step in (lane..).step_by(lanes) {
        for one in [&tree.at, &count] {
            let _ = fs::remove_dir_all(one);
        }
        fs::create_dir(&count).unwrap();
        fs::write(&at, step.to_string()).unwrap();
        let mut copies = Command::new("cp");
        let copied = copies.arg("-a").args([&base, &tree.at]).status().unwrap();
        assert!(copied.success());
        afar.double.path.lock().unwrap().clone_from(&ours);
        let kills = async {
            let pid = tree.home.pid("../at.pid").await;
            group.0.store(pid, Ordering::Relaxed);
            fs::remove_file(beside("at.pid")).unwrap();
            killpg(Pid::from_raw(pid), by).unwrap();
            // As the daemon does with one that heeds nothing.
            tokio::time::sleep(std::time::Duration::from_secs(2)).await;
            let _ = killpg(Pid::from_raw(pid), Signal::SIGKILL);
            std::future::pending::<()>().await;
        };
        let said = tokio::select! {
            said = afar.env.rewind(&to, false) => said,
            () = kills => unreachable!(),
        };
        group.ends();
        afar.mends();
        let lasts = !count.join(step.to_string()).exists();
        assert_eq!(said.is_ok(), lasts, "{step}: {said:?}");
        if by == Signal::SIGTERM {
            assert!(!tree.at.join(".git/index.lock").exists(), "{step}");
        }
        if !lasts {
            afar.env.rewind(&to, false).await.unwrap();
        }
        for name in ignored {
            assert_eq!(
                tree.reads(name).as_deref(),
                Some("mine\n"),
                "{name}, {step}"
            );
        }
        for name in ["a", "dist/two"] {
            assert_eq!(tree.reads(name).as_deref(), Some("one\n"), "{name}, {step}");
        }
        assert!(!tree.at.join("loose").exists() && !tree.at.join(".gitignore").exists());
        let said = tree.git(&["-c", "core.quotePath=false", "diff", "HEAD", "--name-only"]);
        let differ = "c/.hmz/told\ndist/one\nd\u{e9}/one\nsettings\n";
        assert_eq!(said, differ, "{step}");
        assert_eq!(tree.git(&["diff", "--cached", "--name-only"]), "", "{step}");
        assert!(tree.is_tidy(), "{step}");
        if lasts {
            break;
        }
    }
    afar.env.close().await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 4)]
async fn req_daemon_034_a_rewind_killed_anywhere_is_whole_the_second_time() {
    let lanes = 3;
    let mut all = tokio::task::JoinSet::new();
    for by in [Signal::SIGKILL, Signal::SIGTERM] {
        for lane in 0..lanes {
            all.spawn(is_whole_the_second_time(by, (lane, lanes)));
        }
    }
    while let Some(done) = all.join_next().await {
        if let Err(why) = done {
            std::panic::resume_unwind(why.into_panic());
        }
    }
}

/// An index in two parts, of which git forgets the shared one in time, is still whole after both.
#[tokio::test]
async fn a_split_index_is_whole_after_a_snapshot_and_a_rewind() {
    for expires in ["2.weeks.ago", "now"] {
        let tree = Tree::new();
        for n in 0..50 {
            tree.puts(&format!("f{n}"), "one\n");
        }
        tree.commits();
        tree.git(&["update-index", "--split-index"]);
        tree.git(&["config", "core.splitIndex", "true"]);
        tree.git(&["config", "splitIndex.sharedIndexExpire", expires]);
        let ages = || {
            let then = std::time::SystemTime::now() - std::time::Duration::from_hours(3 * 7 * 24);
            let mut shared = 0;
            for one in fs::read_dir(tree.at.join(".git")).unwrap() {
                let one = one.unwrap();
                if one
                    .file_name()
                    .to_str()
                    .unwrap()
                    .starts_with("sharedindex.")
                {
                    let file = fs::File::options().write(true).open(one.path());
                    file.unwrap().set_modified(then).unwrap();
                    shared += 1;
                }
            }
            shared
        };
        tree.puts("f1", "two\n");
        assert_eq!(ages(), 1);
        let env = tree.home.envs.local(&tree.at).await.unwrap();
        let kept = env.snapshot(Some("kept")).await.unwrap();
        assert_eq!(tree.git(&["show", &format!("{kept}:f1")]), "two\n");
        for to in [&*kept, &kept, "HEAD", &kept] {
            ages();
            env.rewind(to, false).await.unwrap();
            ages();
            let staged = tree.git(&["ls-files"]);
            assert_eq!(staged.lines().count(), 50, "{expires}");
            let f1 = if to == "HEAD" { "one\n" } else { "two\n" };
            assert_eq!(tree.reads("f1").as_deref(), Some(f1));
        }
        tree.git(&["add", "f1"]);
        assert_eq!(tree.git(&["diff", "--cached", "--name-only"]), "f1\n");
        env.close().await;
    }
}

/// Has a machine's rewind be killed, all of it, as it begins the git that has `word` among its words;
/// or once that is done, and `after`, a script, too.
fn is_killed_at(afar: &Afar, word: &str, after: Option<&str>) {
    let does = after.map_or(String::new(), |after| format!("'$0' \"$@\"; {after}"));
    let script =
        format!("case \" $* \" in *\" {word} \"*) {does}\nkill -KILL 0 ;; esac\nexec '$0' \"$@\"");
    afar.has("git", &script);
}

/// What a killed rewind was to spare is told by its name in either case, on a disk where that is one:
/// the index that rewind put in place may have it as the commit spells it.
#[tokio::test]
async fn req_daemon_034_what_a_killed_rewind_spared_is_so_by_any_spelling_on_a_disk_that_folds_case()
 {
    let afar = Afar::new().await;
    let tree = &afar.tree;
    tree.puts("a", "one\n");
    if !tree.at.join("A").exists() {
        eprintln!("skipped: the names of this disk differ by case");
        return;
    }
    tree.commits();
    for name in ["Data", "Dir/X"] {
        tree.puts(name, "one\n");
    }
    tree.commits();
    tree.git(&["rm", "-qr", "Data", "Dir"]);
    tree.puts(".gitignore", "data\ndir/\n");
    tree.commits();
    let held = ["data", "dir/x"];
    for name in held {
        tree.puts(name, "mine\n");
    }
    // Once its index is in place.
    afar.has(
        "rm",
        "case \"$*\" in *index.lock*) [ -e .git/cut ] || { : >.git/cut; kill -KILL 0; } ;; esac
        exec '$0' \"$@\"",
    );
    let bare = tree.git(&["rev-parse", "HEAD~2"]);
    afar.env.rewind("HEAD~1", false).await.unwrap_err();
    afar.mends();
    assert_eq!(tree.git(&["ls-files"]), "Data\nDir/X\na\n");
    afar.env.rewind(bare.trim(), false).await.unwrap();
    for name in held {
        assert_eq!(tree.reads(name).as_deref(), Some("mine\n"), "{name}");
    }
    assert!(tree.is_tidy());
    afar.env.close().await;
}

/// What a rewind that was killed wrote is nobody's, though the rules have git ignore it: the next
/// has it be as its own commit has it, or as none has. What somebody has put there since is theirs.
#[tokio::test]
async fn req_daemon_034_what_a_killed_rewind_wrote_is_not_taken_for_ignored() {
    let long = |from: u32| {
        (from..from + 9000)
            .map(|n| format!("{n}\n"))
            .collect::<String>()
    };
    for is_half in [false, true] {
        for since in [None, Some("mine\n")] {
            let afar = Afar::new().await;
            let tree = &afar.tree;
            tree.puts(".gitignore", "*.log\n");
            tree.puts("made/.gitignore", "*\n");
            for name in ["a", "z.log", "only.log", "made/x"] {
                tree.puts(name, &long(1));
            }
            tree.git(&["add", "-f", "."]);
            tree.git(&["commit", "-qm", "one"]);
            tree.puts("z.log", &long(2));
            tree.git(&["rm", "-qr", "only.log", "made"]);
            tree.git(&["commit", "-qam", "two"]);
            tree.git(&["rm", "-q", "z.log"]);
            tree.puts("a", "now\n");
            tree.git(&["commit", "-qam", "now"]);
            tree.puts("my.log", "mine\n");
            let cut = if is_half {
                "for one in z.log only.log made/x; do head -c 5000 <$one >.git/cut; cat .git/cut >$one; done"
            } else {
                ""
            };
            is_killed_at(&afar, "-u", Some(cut));
            afar.env.rewind("HEAD~2", false).await.unwrap_err();
            afar.mends();
            assert!(tree.at.join("made/x").exists());
            if let Some(since) = since {
                tree.puts("z.log", since);
            }

            afar.env.rewind("HEAD~1", false).await.unwrap();
            let z = since.map_or_else(|| long(2), str::to_owned);
            assert!(tree.reads("z.log") == Some(z), "{is_half}, {since:?}");
            assert_eq!(tree.reads("a"), Some(long(1)));
            assert_eq!(tree.reads("my.log").as_deref(), Some("mine\n"));
            for name in ["only.log", "made"] {
                assert!(!tree.at.join(name).exists(), "{name}, {is_half}, {since:?}");
            }

            // To the same one again.
            is_killed_at(&afar, "-u", Some(cut));
            let one = "HEAD~1";
            afar.env.rewind(one, false).await.unwrap_err();
            afar.mends();
            afar.env.rewind(one, false).await.unwrap();
            for name in ["a", "z.log", "only.log", "made/x"] {
                assert!(
                    tree.reads(name) == Some(long(1)),
                    "{name}, {is_half}, {since:?}"
                );
            }
            assert!(tree.is_tidy());
            afar.env.close().await;
        }
    }
}

/// What somebody made since is theirs too where it holds what the tree has there, or the beginning
/// of it; and what the tree had is not asked after once git has thrown it away.
#[tokio::test]
async fn req_daemon_034_what_was_made_after_a_killed_rewind_is_spared() {
    for since in ["", "KEY=1\n", "KEY=1\nMORE=2\n"] {
        let afar = Afar::new().await;
        let tree = &afar.tree;
        tree.puts("a", "one\n");
        tree.puts(".env", "KEY=1\nMORE=2\n");
        tree.commits();
        tree.git(&["rm", "-q", "--cached", ".env"]);
        tree.puts(".gitignore", ".env\nb\n");
        tree.commits();
        fs::remove_file(tree.at.join(".env")).unwrap();
        tree.puts("b", "mine\n");
        is_killed_at(&afar, "-u", None);
        afar.env.rewind("HEAD~1", false).await.unwrap_err();
        afar.mends();
        tokio::time::sleep(std::time::Duration::from_millis(1100)).await;
        tree.puts(".env", since);
        afar.env.rewind("HEAD", false).await.unwrap();
        assert_eq!(tree.reads(".env").as_deref(), Some(since));
        assert_eq!(tree.reads("b").as_deref(), Some("mine\n"));
        afar.env.close().await;
    }
    let afar = Afar::new().await;
    let tree = &afar.tree;
    tree.puts("a", "one\n");
    tree.puts("b", "one\n");
    tree.commits();
    tree.git(&["rm", "-q", "--cached", "b"]);
    tree.puts(".gitignore", "b\n");
    tree.commits();
    tree.puts("b", "mine\n");
    is_killed_at(&afar, "clean", None);
    afar.env.rewind("HEAD~1", false).await.unwrap_err();
    afar.mends();
    tree.git(&["gc", "-q", "--prune=now"]);
    afar.env.rewind("HEAD~1", false).await.unwrap();
    assert_eq!(tree.reads("b").as_deref(), Some("mine\n"));
    assert!(tree.is_tidy());
    afar.env.close().await;
}

/// What a killed rewind was to spare is the files there were, and none made since beside them.
#[tokio::test]
async fn req_daemon_034_a_killed_rewind_has_no_other_file_spared() {
    let afar = Afar::new().await;
    let tree = &afar.tree;
    tree.puts("a", "one\n");
    tree.puts(".gitignore", "work/\n");
    tree.commits();
    tree.puts("work/x", "mine\n");
    tree.puts("a", "two\n");
    is_killed_at(&afar, "clean", None);
    afar.env.rewind("HEAD", false).await.unwrap_err();
    afar.mends();
    tree.puts(".gitignore", "");
    tree.puts("work/new", "good\n");
    let kept = afar.env.snapshot(Some("later")).await.unwrap();
    tree.puts("work/new", "broken\n");
    tree.puts("work/junk", "junk\n");
    afar.env.rewind(&kept, false).await.unwrap();
    assert_eq!(tree.reads("work/new").as_deref(), Some("good\n"));
    assert_eq!(tree.reads("work/x").as_deref(), Some("mine\n"));
    assert_eq!(tree.reads("work/junk"), None);
    assert!(tree.is_tidy());
    afar.env.close().await;
}

/// No git, nor another rewind, comes in between, however long one takes; and one whose files are
/// taken from it all the same removes nothing any more.
#[tokio::test]
async fn req_daemon_034_a_rewind_under_way_has_the_repository_to_itself() {
    for is_robbed in [false, true] {
        let afar = Afar::new().await;
        let tree = &afar.tree;
        tree.puts("a", "one\n");
        tree.commits();
        for name in ["a", "loose", ".hmz/f"] {
            tree.puts(name, "two\n");
        }
        let waits = "case \" $* \" in *\" -u \"*) ps -o pgid= -p $$ >.git/pid
            while [ -e .git/pid ]; do sleep 0.1; done ;; esac\nexec '$0' \"$@\"";
        afar.has("git", waits);
        let other = async {
            tree.home.pid(".git/pid").await;
            tree.ages();
            let said = tree.rewinds("", "HEAD", false).await.unwrap_err();
            assert!(said.contains("another rewind is at work"), "{said}");
            let said = Command::new("git")
                .args(["-c", "user.name=a", "-c", "user.email=a@b"])
                .args(["commit", "-qam", "mine"])
                .current_dir(&tree.at)
                .output()
                .unwrap();
            assert!(!said.status.success());
            if is_robbed {
                for one in tree.beside() {
                    fs::remove_file(one).unwrap();
                }
            }
            fs::remove_file(tree.at.join(".git/pid")).unwrap();
        };
        let (said, ()) =
            rewound(async { tokio::join!(afar.env.rewind("HEAD", false), other) }).await;
        assert_eq!(said.is_err(), is_robbed, "{said:?}");
        let loose = if is_robbed { Some("two\n") } else { None };
        assert_eq!(tree.reads("loose").as_deref(), loose);
        assert_eq!(tree.reads("a").as_deref(), Some("one\n"));
        assert_eq!(tree.reads(".hmz/f").as_deref(), Some("two\n"));
        assert!(tree.is_tidy());
        afar.env.close().await;
    }
}

/// Which pids those of this process are among, where the system has more than one kind.
fn pids() -> String {
    let said = fs::read_link("/proc/self/ns/pid").unwrap_or_default();
    assert!(!said.as_os_str().is_empty() || cfg!(target_os = "macos"));
    said.display().to_string()
}

/// A lock is one a rewind that is gone left where it says so: not where it is of another git, nor
/// where nobody here can tell, but for its age.
#[tokio::test]
async fn a_lock_is_taken_away_where_a_rewind_that_is_gone_left_it() {
    let node = nix::unistd::gethostname().unwrap().into_string().unwrap();
    let here = format!("aBcDeF {node} {}", pids());
    let mine = std::process::id();
    for (said, is_old, is_gone) in [
        // Of a pid no process has, and of one that is no rewind.
        (format!("hmz-rewind 4194999 {here}\n"), false, true),
        (format!("hmz-rewind {mine} {here}\n"), false, true),
        (
            "hmz-rewind 1 aBcDeF elsewhere pid:[1]\n".into(),
            false,
            false,
        ),
        ("hmz-rewind 1 aBcDeF elsewhere pid:[1]\n".into(), true, true),
        (String::new(), true, false),
        ("DIRC\0\0\0\u{2}".to_owned(), true, false),
    ] {
        let tree = Tree::new();
        tree.puts("a", "one\n");
        tree.commits();
        tree.puts("a", "two\n");
        tree.puts(".git/index.lock", &said);
        for name in ["aBcDeF", "aBcDeF.raw"] {
            tree.puts(&format!(".git/index.hmz-rewind.{name}"), "");
        }
        if is_old {
            tree.ages();
        }
        let done = tree.rewinds("", "HEAD", false).await;
        assert_eq!(done.is_ok(), is_gone, "{said:?}: {done:?}");
        let a = if is_gone { "one\n" } else { "two\n" };
        assert_eq!(tree.reads("a").as_deref(), Some(a));
        assert_eq!(tree.is_tidy(), is_gone);
        if !is_gone {
            assert_eq!(tree.reads(".git/index.lock"), Some(said));
        }
    }
}

/// Where a file system has no hard links, the lock still says whose it is.
#[tokio::test]
async fn a_lock_says_whose_it_is_without_hard_links() {
    let soft = "case \" $* \" in *\" -s \"*) exec '$0' \"$@\" ;; esac\nexit 1";
    for links in [soft, "exit 1"] {
        let afar = Afar::new().await;
        let tree = &afar.tree;
        tree.puts("a", "one\n");
        tree.commits();
        tree.puts("a", "two\n");
        afar.has("ln", links);
        afar.has(
            "git",
            "case \" $* \" in *\" -u \"*) ps -o pgid= -p $$ >.git/pid
            exec sleep 60 ;; esac\nexec '$0' \"$@\"",
        );
        let kills = async {
            let pid = tree.home.pid(".git/pid").await;
            let lock = tree.at.join(".git/index.lock");
            let said = fs::read_link(&lock);
            // From the first, being made with it.
            assert_eq!(said.is_ok(), links == soft);
            let said = said.map(|one| one.to_str().unwrap().to_owned());
            let said = said.unwrap_or_else(|_| fs::read_to_string(&lock).unwrap());
            assert!(said.starts_with(&format!("hmz-rewind {pid} ")), "{said}");
            let mut adds = Command::new("git");
            let adds = adds.args(["add", "a"]).current_dir(&tree.at);
            assert!(!adds.output().unwrap().status.success());
            killpg(Pid::from_raw(pid), Signal::SIGKILL).unwrap();
        };
        let (said, ()) =
            rewound(async { tokio::join!(afar.env.rewind("HEAD", false), kills) }).await;
        said.unwrap_err();
        afar.has("git", "exec '$0' \"$@\"");
        fs::remove_file(tree.at.join(".git/pid")).unwrap();
        afar.env.rewind("HEAD", false).await.unwrap();
        assert_eq!(tree.reads("a").as_deref(), Some("one\n"));
        assert!(tree.is_tidy());
        afar.env.close().await;
    }
}

/// An index that is a link is locked and replaced where it leads, as git does, whose words name the
/// link all the same.
#[tokio::test]
async fn an_index_that_is_a_link_stays_one() {
    let afar = Afar::new().await;
    let tree = &afar.tree;
    tree.puts("a", "one\n");
    tree.commits();
    let (index, real) = (tree.at.join(".git/index"), tree.at.join(".git/real"));
    fs::rename(&index, &real).unwrap();
    std::os::unix::fs::symlink("real", &index).unwrap();
    tree.puts("a", "two\n");
    tree.puts("p", "two\n");
    let adds = "case \" $* \" in *\" -u \"*) env -u GIT_INDEX_FILE '$0' add p 2>.git/said \\
        && : >.git/added ;; esac; exec '$0' \"$@\"";
    afar.has("git", adds);
    for _ in 0..2 {
        afar.env.rewind("HEAD", false).await.unwrap();
        let said = tree.reads(".git/said").unwrap();
        assert!(!tree.at.join(".git/added").exists());
        assert!(said.contains("index.lock"), "{said}");
        assert!(fs::symlink_metadata(&index).unwrap().is_symlink());
        assert_eq!(tree.git(&["status", "--porcelain"]), "");
    }
    let mut left = fs::read_dir(tree.at.join(".git")).unwrap();
    assert!(!left.any(|one| {
        one.unwrap()
            .file_name()
            .to_str()
            .unwrap()
            .starts_with("real.")
    }));
    afar.env.close().await;
}

/// The repository of a workspace may be anywhere, whatever the bytes of its path.
#[tokio::test]
#[cfg_attr(
    target_os = "macos",
    ignore = "a disk of a Mac takes no name that is not UTF-8"
)]
async fn a_repository_at_a_path_of_any_bytes_is_rewound() {
    let home = Home::new("");
    let at = home.work();
    let main = at.with_file_name(std::ffi::OsString::from_vec(b"x\xff".to_vec()));
    fs::create_dir(&main).unwrap();
    asks(&main, &["init", "-q"]);
    puts(&main, "a", "one\n");
    asks(&main, &["add", "a"]);
    asks(&main, &["commit", "-qm", "one"]);
    asks(&main, &["worktree", "add", "-q", at.to_str().unwrap()]);
    let tree = Tree { home, at };
    tree.puts("a", "two\n");
    tree.rewinds("", "HEAD", false).await.unwrap();
    assert_eq!(tree.reads("a").as_deref(), Some("one\n"));
}

/// Of two that find the lock of one that is gone, one takes it away, and the other never takes
/// what a git has put there since.
#[tokio::test]
async fn a_lock_taken_since_is_left_to_whom_it_is() {
    let node = nix::unistd::gethostname().unwrap().into_string().unwrap();
    let stale = format!("hmz-rewind 4194999 aBcDeF {node} {}\n", pids());
    for links in ["exec '$0' \"$@\"", "exit 1"] {
        let afar = Afar::new().await;
        let tree = &afar.tree;
        tree.puts("a", "one\n");
        tree.commits();
        tree.puts("a", "two\n");
        tree.puts(".git/index.lock", &stale);
        tree.puts(".git/index.hmz-rewind.aBcDeF", &stale);
        afar.has("ln", links);
        let waits = "[ -e .git/was ] || { ps -o pgid= -p $$ >.git/pid; : >.git/was; }
            while [ -e .git/pid ]; do sleep 0.1; done\nexec '$0' \"$@\"";
        afar.has("mv", waits);
        let other = async {
            tree.home.pid(".git/pid").await;
            tree.rewinds("", "HEAD", false).await.unwrap();
            tree.puts("a", "mine\n");
            // Git's own is empty as it begins.
            tree.puts(".git/index.lock", "");
            fs::remove_file(tree.at.join(".git/pid")).unwrap();
        };
        let (said, ()) =
            rewound(async { tokio::join!(afar.env.rewind("HEAD", false), other) }).await;
        let why = said.unwrap_err().to_string();
        assert!(why.contains("another git is at work"), "{why}");
        assert_eq!(tree.reads(".git/index.lock").as_deref(), Some(""));
        assert_eq!(tree.reads("a").as_deref(), Some("mine\n"));
        fs::remove_file(tree.at.join(".git/index.lock")).unwrap();
        assert!(tree.is_tidy());
        afar.env.close().await;
    }
}

/// A git that is killed as it moves the branch leaves its locks on it. Those are taken away, by the
/// rewind it was of or by whoever finds that one gone, and none that was there before.
#[tokio::test]
async fn a_rewind_killed_as_it_moves_the_branch_leaves_no_lock_on_it() {
    let locks = [".git/HEAD.lock", ".git/refs/heads/main.lock"];
    for (is_all, others) in [
        (true, None),
        (false, None),
        (true, Some(0)),
        (false, Some(1)),
    ] {
        let afar = Afar::new().await;
        let tree = &afar.tree;
        for said in ["one\n", "two\n"] {
            tree.puts("a", said);
            tree.commits();
        }
        let to = tree.git(&["rev-parse", "HEAD~1"]);
        let whom = if is_all { "0" } else { "$$" };
        let dies = format!(
            "case \" $* \" in *\" update-ref \"*)
            for one in {}; do [ -e $one ] || : >$one; done; kill -KILL {whom} ;; esac
            exec '$0' \"$@\"",
            locks.join(" ")
        );
        afar.has("git", &dies);
        if let Some(one) = others {
            tree.puts(locks[one], "");
        }
        afar.env.rewind(to.trim(), false).await.unwrap_err();
        afar.mends();
        if !is_all {
            assert_eq!(tree.at.join(locks[0]).exists(), others == Some(0));
        }
        if let Some(one) = others {
            afar.env.rewind(to.trim(), false).await.unwrap_err();
            assert!(tree.at.join(locks[one]).exists(), "it is not ours");
            assert!(!tree.at.join(locks[1 - one]).exists());
            fs::remove_file(tree.at.join(locks[one])).unwrap();
        }
        afar.env.rewind(to.trim(), false).await.unwrap();
        assert_eq!(tree.git(&["rev-parse", "HEAD"]), to);
        assert_eq!(tree.git(&["status", "--porcelain"]), "");
        assert!(tree.is_tidy());
        afar.env.close().await;
    }
}

/// A git that is killed as it writes the packed refs anew leaves what it wrote beside its lock on
/// them, and no git writes them again while that is there.
#[tokio::test]
async fn a_rewind_killed_as_it_writes_the_packed_refs_leaves_nothing_of_it() {
    for whom in ["0", "$$"] {
        let afar = Afar::new().await;
        let tree = &afar.tree;
        tree.puts("a", "one\n");
        let unborn = afar.env.snapshot(Some("unborn")).await.unwrap();
        tree.commits();
        tree.git(&["pack-refs", "--all"]);
        let dies = format!(
            "case \" $* \" in *\" update-ref \"*)
            for one in lock new; do : >.git/packed-refs.$one; done; kill -KILL {whom} ;; esac
            exec '$0' \"$@\""
        );
        afar.has("git", &dies);
        afar.env.rewind(&unborn, false).await.unwrap_err();
        afar.mends();
        afar.env.rewind(&unborn, false).await.unwrap();
        for one in ["lock", "new"] {
            assert!(
                !tree
                    .at
                    .join(".git/packed-refs")
                    .with_extension(one)
                    .exists()
            );
        }
        assert_eq!(tree.git(&["for-each-ref", "refs/heads"]), "");
        assert!(tree.is_tidy());
        afar.env.close().await;
    }
}

/// A lock on the branch that was made long after a rewind was killed is of another git, however
/// long that has it.
#[tokio::test]
async fn a_lock_on_the_branch_made_since_a_rewind_was_killed_is_left() {
    let afar = Afar::new().await;
    let tree = &afar.tree;
    for said in ["one\n", "two\n"] {
        tree.puts("a", said);
        tree.commits();
    }
    let to = tree.git(&["rev-parse", "HEAD~1"]);
    // Nor is what it leaves cleared then, as where the machine is gone with it.
    afar.has(
        "git",
        "[ ! -e .git/cut ] || exit 1
        case \" $* \" in *\" update-ref \"*) : >.git/cut; kill -KILL 0 ;; esac\nexec '$0' \"$@\"",
    );
    afar.env.rewind(to.trim(), false).await.unwrap_err();
    afar.mends();
    tree.ages();
    let locks = [".git/HEAD.lock", ".git/refs/heads/main.lock"];
    for one in locks {
        tree.puts(one, "");
    }
    let was = tree.git(&["rev-parse", "HEAD"]);
    afar.env.rewind(to.trim(), false).await.unwrap_err();
    for one in locks {
        assert!(tree.at.join(one).exists(), "{one} is not ours");
    }
    assert_eq!(tree.git(&["rev-parse", "HEAD"]), was);
    for one in locks {
        fs::remove_file(tree.at.join(one)).unwrap();
    }
    afar.env.rewind(to.trim(), false).await.unwrap();
    assert_eq!(tree.git(&["rev-parse", "HEAD"]), to);
    assert!(tree.is_tidy());
    afar.env.close().await;
}

/// While a git it started goes on, a rewind whose shell alone was killed is not gone.
#[tokio::test]
async fn a_rewind_is_there_while_its_git_is() {
    let afar = Afar::new().await;
    let tree = &afar.tree;
    tree.puts("a", "one\n");
    tree.commits();
    tree.puts("a", "two\n");
    let orphan = "case \" $* \" in *\" -u \"*) echo $$ >.git/pid; kill -KILL $PPID
        while [ -e .git/pid ]; do sleep 0.1; done ;; esac\nexec '$0' \"$@\"";
    afar.has("git", orphan);
    let other = async {
        let pid = tree.home.pid(".git/pid").await;
        let is_there = || nix::sys::signal::kill(Pid::from_raw(pid), None).is_ok();
        let why = tree.rewinds("", "HEAD", false).await.unwrap_err();
        assert!(why.contains("another rewind is at work"), "{why}");
        assert_eq!(tree.reads("a").as_deref(), Some("two\n"));
        fs::remove_file(tree.at.join(".git/pid")).unwrap();
        while is_there() {
            tokio::time::sleep(std::time::Duration::from_millis(20)).await;
        }
    };
    let (said, ()) = rewound(async { tokio::join!(afar.env.rewind("HEAD", false), other) }).await;
    said.unwrap_err();
    afar.mends();
    afar.env.rewind("HEAD", false).await.unwrap();
    assert_eq!(tree.reads("a").as_deref(), Some("one\n"));
    assert!(tree.is_tidy());
    afar.env.close().await;
}

/// Where the file system has no links and is full, no lock is left that says nothing: neither where
/// the shell can write no more itself, nor where a copy is begun and not ended.
#[tokio::test]
async fn a_lock_that_could_not_be_written_is_not_left() {
    let writes_no_more = [("ln", "prlimit --pid $PPID --fsize=0\nexit 1")];
    let copies_nothing = [
        ("ln", "exit 1"),
        ("cp", "for to do :; done; : >\"$to\"; exit 1"),
    ];
    for full in [&writes_no_more[..], &copies_nothing] {
        if full == writes_no_more && found("prlimit").is_none() {
            eprintln!("only Linux has a program that sets the limits of another process");
            continue;
        }
        let afar = Afar::new().await;
        let tree = &afar.tree;
        tree.puts("a", "one\n");
        tree.commits();
        tree.puts("a", "two\n");
        for (program, does) in full {
            afar.has(program, does);
        }
        afar.env.rewind("HEAD", false).await.unwrap_err();
        assert!(!tree.at.join(".git/index.lock").exists(), "{full:?}");
        assert_eq!(tree.reads("a").as_deref(), Some("two\n"), "{full:?}");
        afar.mends();
        afar.env.rewind("HEAD", false).await.unwrap();
        assert_eq!(tree.reads("a").as_deref(), Some("one\n"));
        assert!(tree.is_tidy());
        afar.env.close().await;
    }
}

/// What is ignored is told by its name on a machine with BusyBox too, whatever is in the name.
#[tokio::test]
async fn req_daemon_034_names_are_the_same_to_busybox() {
    let afar = Afar::new().await;
    let tree = &afar.tree;
    if !afar.has_busybox() {
        eprintln!("there is no BusyBox here");
        return;
    }
    for name in ["d\u{e9}/one", "b", "q\"\t/x/y"] {
        tree.puts(name, "one\n");
    }
    tree.commits();
    tree.git(&["rm", "-qr", "d\u{e9}", "b", "q\"\t"]);
    tree.puts(".gitignore", "d\u{e9}/\n*.env\nq*\n");
    tree.commits();
    let ignored = ["d\u{e9}/one", "b/\u{e9}.env", "q\"\t/x"];
    for name in ignored {
        tree.puts(name, "mine\n");
    }
    afar.env.rewind("HEAD~1", false).await.unwrap();
    for name in ignored {
        assert_eq!(tree.reads(name).as_deref(), Some("mine\n"), "{name}");
    }
    assert!(tree.is_tidy());
    afar.env.close().await;
}

/// On a full disk some awks and seds write nothing and say that all is well.
#[tokio::test]
async fn req_daemon_034_nothing_is_lost_to_a_list_that_could_not_be_written() {
    // Not every system has a file that is always full: to one open for reading alone nothing can be
    // written either. One that is shut would do less, as some programs open another in its place.
    let quiet = "[ ! -f /dev/fd/1 ] || exec 1</dev/null 2>/dev/null\n'$0' \"$@\"\nexit 0";
    let loud = "[ ! -f /dev/fd/1 ] || exec 1</dev/null\nexec '$0' \"$@\"";
    for is_full in [false, true] {
        let afar = Afar::new().await;
        let tree = &afar.tree;
        for name in ["a", "kept/x"] {
            tree.puts(name, "one\n");
        }
        tree.commits();
        tree.git(&["rm", "-q", "--cached", "kept/x"]);
        tree.puts(".gitignore", "*.env\nkept/\n");
        let mine = [".env", "kept/x", "sub/my.env", ".hmz/f", "a"];
        for name in mine {
            tree.puts(name, "mine\n");
        }
        afar.has("awk", quiet);
        afar.has("sed", quiet);
        if is_full {
            afar.has("cat", loud);
        }
        let said = afar.env.rewind("HEAD", false).await;
        assert_eq!(said.is_err(), is_full, "{said:?}");
        for name in &mine[..4] {
            assert_eq!(tree.reads(name).as_deref(), Some("mine\n"), "{name}");
        }
        let a = if is_full { "mine\n" } else { "one\n" };
        assert_eq!(tree.reads("a").as_deref(), Some(a));
        assert!(tree.is_tidy());
        afar.env.close().await;
    }
}

/// A copy made of a linked worktree lacks what its repository does, and gets it where that would.
#[tokio::test]
async fn a_copy_of_a_worktree_of_a_partial_clone_is_one_too() {
    let home = Home::new("");
    let work = home.work();
    fs::remove_dir(&work).unwrap();
    let clone = Partial::new(&work, &work.with_file_name("beside"));
    let linked = work.with_file_name("linked");
    clone.git(&["worktree", "add", "-q", linked.to_str().unwrap()]);
    let env = home.envs.local(&linked).await.unwrap();
    let copy = env.temp_clone("copy", "me").await.unwrap();
    let at = PathBuf::from(copy.placement().wire.workdir);
    fs::write(at.join("a"), "mine\n").unwrap();
    fs::write(at.join("new"), "mine\n").unwrap();

    let why = copy.rewind(&clone.first, false).await.unwrap_err();
    assert!(
        why.to_string().contains("is without what a, b were"),
        "{why}"
    );
    assert_eq!(fs::read_to_string(at.join("a")).unwrap(), "mine\n");
    assert_eq!(fs::read_to_string(at.join("new")).unwrap(), "mine\n");
    assert!(at.join("c").exists() && !clone.is_asked());

    copy.rewind(&clone.first, true).await.unwrap();
    let held = fs::read_to_string(at.join("a")).unwrap();
    assert_eq!(held.lines().count(), 100);
    assert!(clone.is_asked() && at.join("b").exists() && !at.join("new").exists());
    env.close().await;
}

/// A file changed as the index was written, to one as long, is seen to be.
#[tokio::test]
async fn a_file_changed_as_the_index_was_written_is_kept_and_put_back() {
    let tree = Tree::new();
    tree.git(&["config", "core.trustctime", "false"]);
    let then = std::time::UNIX_EPOCH + std::time::Duration::from_secs(1_700_000_000);
    let writes = |said: Option<&str>, name: &str| {
        if let Some(said) = said {
            fs::write(tree.at.join(name), said).unwrap();
        }
        let file = fs::File::options().write(true).open(tree.at.join(name));
        file.unwrap().set_modified(then).unwrap();
    };
    writes(Some("one\n"), "a");
    tree.commits();
    writes(None, ".git/index");
    writes(Some("two\n"), "a");
    let env = tree.home.envs.local(&tree.at).await.unwrap();
    let kept = env.snapshot(Some("kept")).await.unwrap();
    assert_eq!(tree.git(&["show", &format!("{kept}:a")]), "two\n");

    writes(Some("one\n"), "a");
    tree.git(&["add", "a"]);
    writes(None, ".git/index");
    writes(Some("two\n"), "a");
    env.rewind("HEAD", false).await.unwrap();
    assert_eq!(tree.reads("a").as_deref(), Some("one\n"));
    env.close().await;
}

/// What is done to a tree before or after the commit it is rewound to.
#[derive(Debug, Clone)]
enum Does {
    Puts(String),
    Ignores(String, Vec<&'static str>),
    Excludes(Vec<&'static str>),
    Removes(String),
    Stages(String),
    StagesAll,
    /// Moves a directory aside and puts a link to it in its place.
    Moves(prop::sample::Index),
    Links(String, String),
    /// Puts a file in a directory, and a link named `.hmz` to that one in another.
    Leads(String, String),
}

const NAMES: &[&str] = &[
    "a", "b", "A", "x.log", "[b]", "-d e", "n\nl", "\u{e9}", "q\"\\t", ".hmz", ".HMZ", ".env",
];

/// Where the workspace may be.
const FROM: &[&str] = &["", "a", "b/[b]", "\u{e9}/n\nl", "-d e", ".hmz/a", "q\"\\t"];

fn path() -> impl Strategy<Value = String> {
    let one = prop::sample::select(NAMES);
    prop::collection::vec(one, 1..4).prop_map(|parts| parts.join("/"))
}

fn rules() -> impl Strategy<Value = Vec<&'static str>> {
    let one = prop::sample::select(
        &[
            "a", "b/", "/a", "*.log", "!x.log", ".env", "\\[b\\]", "-d e/", "n*", "b/a", "**/b/a",
            "A/*", "!A/b", "*", "!a", "\u{e9}", "q*", "a/", ".hmz",
        ][..],
    );
    prop::collection::vec(one, 0..5)
}

fn does() -> impl Strategy<Value = Does> {
    let place = prop::sample::select(FROM).prop_map(str::to_owned);
    let place = prop_oneof![path(), place];
    let dir = prop::collection::vec(prop::sample::select(NAMES), 0..2);
    prop_oneof![
        8 => path().prop_map(Does::Puts),
        2 => (dir, rules()).prop_map(|(dir, said)| Does::Ignores(dir.join("/"), said)),
        1 => rules().prop_map(Does::Excludes),
        2 => path().prop_map(Does::Removes),
        2 => path().prop_map(Does::Stages),
        1 => Just(Does::StagesAll),
        2 => any::<prop::sample::Index>().prop_map(Does::Moves),
        1 => (path(), path()).prop_map(|(name, to)| Does::Links(name, to)),
        2 => (place, path()).prop_map(|(name, to)| Does::Leads(name, to)),
    ]
}

impl Tree {
    fn does(&self, what: &[Does], said: &str) {
        for (n, one) in what.iter().enumerate() {
            match one {
                Does::Puts(name) => {
                    if self.leads(name).is_some() {
                        fs::remove_file(self.at.join(name)).unwrap();
                    }
                    self.puts(name, &format!("{said} {n}\n"));
                }
                Does::Ignores(dir, rules) => {
                    let file = Path::new(dir).join(".gitignore");
                    self.puts(file.to_str().unwrap(), &rules.join("\n"));
                }
                Does::Excludes(rules) => self.puts(".git/info/exclude", &rules.join("\n")),
                Does::Removes(name) => {
                    let at = self.at.join(name);
                    let _ = fs::remove_file(&at).or_else(|_| fs::remove_dir_all(&at));
                }
                Does::Stages(name) => {
                    let mut above = Path::new(name).ancestors().skip(1);
                    let is_behind = above.any(|one| self.leads(one).is_some());
                    if self.at.join(name).exists() && !is_behind {
                        let name = format!("./{name}");
                        self.git(&["--literal-pathspecs", "add", "-f", "--", &name]);
                    }
                }
                Does::StagesAll => {
                    self.git(&["add", "-A"]);
                }
                Does::Moves(which) => {
                    let all = self.all().filter(|one| one.file_type().is_dir());
                    let all: Vec<_> = all.map(walkdir::DirEntry::into_path).collect();
                    if all.is_empty() {
                        continue;
                    }
                    let from = which.get(&all);
                    let mut to = from.file_name().unwrap().to_owned();
                    to.push(" moved");
                    if fs::symlink_metadata(from.with_file_name(&to)).is_err() {
                        fs::rename(from, from.with_file_name(&to)).unwrap();
                        std::os::unix::fs::symlink(to, from).unwrap();
                    }
                }
                Does::Links(name, to) => self.points(name, to),
                Does::Leads(name, to) => {
                    self.puts(&format!("{to}/f"), &format!("{said} {n}\n"));
                    self.points(Path::new(name).join(".hmz").to_str().unwrap(), to);
                }
            }
        }
    }

    /// Puts a link there, whole, so that it leads nowhere else from behind another.
    fn points(&self, name: &str, to: &str) {
        if self.leads(name).is_none() {
            self.puts(name, "");
        }
        // Where it is itself, for it may be behind the very link that it takes the place of.
        let at = self.at.join(name);
        let above = fs::canonicalize(at.parent().unwrap()).unwrap();
        let at = above.join(at.file_name().unwrap());
        fs::remove_file(&at).unwrap();
        std::os::unix::fs::symlink(self.at.join(to), at).unwrap();
    }

    /// Where a link leads, and nothing for what is none.
    fn leads(&self, name: impl AsRef<Path>) -> Option<PathBuf> {
        fs::read_link(self.at.join(name)).ok()
    }

    /// All there is but what is git's.
    fn all(&self) -> impl Iterator<Item = walkdir::DirEntry> {
        let git = self.at.join(".git");
        let all = walkdir::WalkDir::new(&self.at)
            .min_depth(1)
            .sort_by_file_name();
        let all = all.into_iter().filter_entry(move |one| one.path() != git);
        all.map(Result::unwrap)
    }

    /// Of a listing of git's, each name there.
    fn names(&self, args: &[&str]) -> Vec<PathBuf> {
        let said = asks(&self.at, args);
        let said = said.split(|one| *one == 0).filter(|one| !one.is_empty());
        said.map(|one| std::ffi::OsString::from_vec(one.to_vec()).into())
            .collect()
    }

    /// What a commit has in a file.
    fn has(&self, commit: &str, name: &Path) -> Option<Vec<u8>> {
        let blob = format!("{commit}:./{}", name.to_str().unwrap());
        let mut git = Command::new("git");
        let said = git.args(["cat-file", "blob", &blob]).current_dir(&self.at);
        let said = said.output().unwrap();
        said.status.success().then_some(said.stdout)
    }

    /// Every file and link there is, by its name, with what it holds, or whither it leads, and who
    /// may do what with it.
    fn holds(&self) -> BTreeMap<PathBuf, (Vec<u8>, u32)> {
        // A pipe holds nothing, and to read it is to wait.
        let files = self
            .all()
            .filter(|one| one.file_type().is_file() || one.path_is_symlink());
        files
            .map(|one| {
                let mode = one.path().symlink_metadata().unwrap().permissions().mode();
                let name = one.path().strip_prefix(&self.at).unwrap().to_owned();
                let led = self.leads(&name).map(|to| to.into_os_string().into_vec());
                let held = led.unwrap_or_else(|| fs::read(one.path()).unwrap());
                (name, (held, mode))
            })
            .collect()
    }

    /// Every directory named `.hmz`, though it be empty, and every link of that name to one.
    fn homes(&self) -> Vec<PathBuf> {
        let all = self.all().filter(|one| one.path().is_dir());
        let all = all.map(|one| one.path().strip_prefix(&self.at).unwrap().to_owned());
        all.collect()
    }
}

/// A link put where one is, behind another that leads to where it is itself, takes its place.
#[test]
fn a_link_is_put_in_place_of_the_one_it_is_behind() {
    let tree = Tree::new();
    let leads = |name: &str| Does::Leads(name.to_owned(), "a".to_owned());
    tree.does(&[leads("a"), leads("a/.hmz")], "now");
    assert_eq!(tree.leads("a/.hmz"), Some(tree.at.join("a")));
    assert_eq!(tree.reads("a/f").as_deref(), Some("now 1\n"));
}

/// Whether a file is in a `.hmz/`, whosever it is.
fn is_within(name: &Path) -> bool {
    name.parent().unwrap().iter().any(|one| one == ".hmz")
}

/// The two places where whatever has that name is left alone, but for a link that leads nowhere.
fn two(from: &str) -> [PathBuf; 2] {
    [".hmz".into(), Path::new(from).join(".hmz")]
}

/// Whether a file is in a `.hmz/`, whosever it is, or is at the top or in the workspace by that name.
fn is_hmz(from: &str, name: &Path) -> bool {
    is_within(name) || two(from).iter().any(|one| one == name)
}

/// Whether one of the two is the other, or is in it.
fn cross(one: &Path, other: &Path) -> bool {
    one.starts_with(other) || other.starts_with(one)
}

/// Over trees of any names, rules, links and files, worked in from any directory: a snapshot records
/// every file that is not ignored nor in a `.hmz/`, and of one that is what the index has. After a
/// rewind, and one away and back too, what was either is there byte for byte, every file of the commit
/// that is in the way of none of it is as the commit has it, and what neither has is gone, unless the
/// commit's own rules ignore it.
#[test]
fn req_daemon_034_nothing_ignored_is_lost_in_any_tree() {
    let runtime = tokio::runtime::Runtime::new().unwrap();
    let many = || prop::collection::vec(does(), 0..12);
    let trees = (
        many(),
        many(),
        prop::sample::select(FROM),
        any::<[bool; 4]>(),
    );
    let config = ProptestConfig {
        max_shrink_time: 60_000,
        ..ProptestConfig::with_cases(80)
    };
    proptest!(config, |((then, now, from, [snaps, fetches, is_busy, is_back]) in trees)| {
        let afar = runtime.block_on(Afar::new());
        let tree = &afar.tree;
        if is_busy {
            afar.has_busybox();
        }
        tree.puts("a file", "one\n");
        tree.commits();
        // A name is spelled in one way here, where the file system takes several for one.
        let folds = tree.at.join("A FILE").exists();
        let one_way = |one: &Path| {
            let one = one.to_str().unwrap();
            PathBuf::from(if folds { one.to_lowercase() } else { one.to_owned() })
        };
        let spelled = |all: Vec<PathBuf>| all.iter().map(|one| one_way(one)).collect::<Vec<_>>();
        let holds = || {
            let all = tree.holds().into_iter();
            all.map(|(name, held)| (one_way(&name), held)).collect::<BTreeMap<_, _>>()
        };
        // What a commit has, each by its name so spelled.
        let of_commit = |to: &str| {
            let all = tree.names(&["ls-tree", "-rz", "--name-only", to]).into_iter();
            all.map(|one| (one_way(&one), one)).collect::<BTreeMap<_, _>>()
        };
        tree.does(&then, "then");
        // As far as nothing is in its way, it is there; and where a link leads on the way is where
        // it is.
        let stands = || {
            let _ = fs::create_dir_all(tree.at.join(from));
            let top = fs::canonicalize(&tree.at).unwrap();
            let at = fs::canonicalize(tree.at.join(from)).ok().filter(|one| one.is_dir());
            let at = at.map(|one| one.strip_prefix(&top).unwrap().to_owned());
            let at = at.unwrap_or_default().to_str().unwrap().to_owned();
            let mine = one_way(Path::new(&at)).to_str().unwrap().to_owned();
            (at, mine)
        };
        let homes = || {
            let all = spelled(tree.homes()).into_iter();
            all.filter(|one| one.ends_with(".hmz")).collect::<Vec<_>>()
        };
        let to = if snaps {
            let (from, mine) = stands();
            let homes = homes();
            let to = runtime.block_on(async {
                let env = afar.env.subdir(&from).await.unwrap();
                env.snapshot(Some("kept")).await.unwrap()
            });
            let ignored = spelled(tree.names(&["ls-files", "-zio", "--exclude-standard"]));
            let kept = of_commit(&to);
            let staged = of_commit(&format!("{to}^2"));
            // A link is as others are, but in one.
            let is_own = |name: &PathBuf| {
                let is_link = !is_within(name) && tree.leads(name).is_some();
                !is_link && (is_hmz(&mine, name) || homes.contains(name))
            };
            for (name, theirs) in kept.iter().filter(|one| is_own(one.0)) {
                let was = staged.get(name).and_then(|name| tree.has(&format!("{to}^2"), name));
                prop_assert_eq!(tree.has(&to, theirs), was, "{:?}", name);
            }
            for (name, held) in holds() {
                if !ignored.contains(&name) && !is_own(&name) {
                    let has = kept.get(&name).and_then(|name| tree.has(&to, name));
                    prop_assert_eq!(has, Some(held.0), "{:?}", name);
                }
            }
            to
        } else {
            tree.commits();
            tree.git(&["rev-parse", "HEAD"]).trim().to_owned()
        };
        tree.does(&now, "now");
        let away = if snaps { "HEAD" } else { "HEAD~1" };
        let away = tree.git(&["rev-parse", away]).trim().to_owned();
        let kept = to;
        let ways = if is_back { vec![kept.clone(), away, kept.clone()] } else { vec![kept.clone()] };
        for to in ways {
            let (from, mine) = stands();
            let ignored = spelled(tree.names(&["ls-files", "-zio", "--exclude-standard"]));
            let before = holds();
            let homes = homes();
            // A link of the commit's is put where nothing is, or a link that leads to no directory.
            let links = tree.names(&["ls-tree", "-rz", &to]);
            let links = links.iter().filter_map(|one| one.to_str().unwrap().split_once('\t'));
            let links = links.filter(|one| one.0.starts_with("120000 ")).map(|one| one.1);
            let mut links = links.map(|one| one_way(Path::new(one))).collect::<Vec<_>>();
            links.retain(|one| {
                let is_there = fs::symlink_metadata(tree.at.join(one)).is_ok();
                !is_within(one) && !homes.contains(one) && (!is_there || tree.leads(one).is_some())
            });
            let is_left = |one: &PathBuf| is_hmz(&mine, one) && !links.contains(one);
            let spared: Vec<&PathBuf> = before
                .keys()
                .filter(|one| is_left(one) || homes.contains(one) || ignored.contains(one))
                .collect();

            let rewinds = async {
                let within = std::time::Duration::from_mins(1);
                let env = afar.env.subdir(&from).await.unwrap();
                tokio::time::timeout(within, env.rewind(&to, fetches)).await
            };
            runtime.block_on(rewinds).expect("it is over within a minute").unwrap();

            let after = holds();
            for name in &spared {
                prop_assert_eq!(after.get(*name), before.get(*name), "{:?}", name);
            }
            let named = of_commit(&to);
            for (name, theirs) in &named {
                if is_left(name) || homes.iter().any(|one| cross(one, name)) || spared.iter().any(|one| cross(one, name)) {
                    continue;
                }
                let held = after.get(name).map(|one| one.0.clone());
                prop_assert_eq!(held, tree.has(&to, theirs), "{:?}", name);
            }
            let ignored = spelled(tree.names(&["ls-files", "-zio", "--exclude-standard"]));
            for name in after.keys() {
                let is_told = spared.contains(&name) || named.contains_key(name) || ignored.contains(name);
                prop_assert!(is_told, "{:?} is left", name);
            }
            let staged = if snaps && to == kept { format!("{to}^2") } else { to };
            let tree_of = |one: &str| tree.git(&["rev-parse", &format!("{one}^{{tree}}")]);
            prop_assert_eq!(tree.git(&["write-tree"]), tree_of(&staged));
            prop_assert!(tree.is_tidy());
        }
        runtime.block_on(afar.env.close());
    });
}

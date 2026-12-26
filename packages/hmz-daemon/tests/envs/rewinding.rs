//! REQ-DAEMON-034: what git ignores as a rewind is asked for, the `.hmz/` at the top and that of the
//! workspace are there after it as they were, whatever the rules, the files and the names of the
//! commit rewound to.

use std::collections::BTreeMap;
use std::fs;
use std::os::unix::ffi::OsStringExt;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::Arc;

use hmz_daemon::seam::env::EnvDriver;
use hmz_daemon::seam::reach::{Controller, Envs};
use nix::sys::signal::{Signal, killpg};
use nix::unistd::Pid;
use proptest::prelude::*;

use crate::common::partial::Partial;
use crate::controller::{Double, Over};
use crate::home::{Home, soon};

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

    /// Names no `index` of ours is left under, nor a lock.
    fn is_tidy(&self) -> bool {
        let mut left = fs::read_dir(self.at.join(".git")).unwrap();
        !left.any(|one| {
            let name = one.unwrap().file_name().into_string().unwrap();
            name.starts_with("index.")
        })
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
    assert!(!tree.at.join("Data").exists() && tree.at.join("settings").exists());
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
        let mine = ["a/x", "b/x", "c/.hmz/x"];
        for name in mine {
            tree.puts(name, "mine\n");
        }
        for name in ["b/y", "c/y", "b/.hmz/x"] {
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
        for name in ["b/y", "c/y", "b/.hmz"] {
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

/// A workspace may be any directory of its repository, and has its `.hmz/` in it. That one and the
/// one at the top are left alone, and any other is files as others are.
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
            assert!(is_named("other/.hmz/new"), "{named:?}");
            assert!(!is_named(".hmz/new"), "{named:?}");
            assert!(!is_named(&within(".hmz/flows/new/f")), "{named:?}");

            let left = [
                ".hmz/told",
                ".hmz/new",
                &within(".hmz/flows/told/f"),
                &within(".hmz/flows/new/f"),
            ];
            let others = ["other/.hmz/later", &within("deeper/.hmz/f"), &within("hmz")];
            tree.git(&["add", &format!("./{}", within(".hmz"))]);
            for (to, told, new) in [(&*kept, "two\n", Some("two\n")), ("HEAD", "one\n", None)] {
                for name in left.iter().chain(&others) {
                    tree.puts(name, "mine\n");
                }
                tree.puts("other/.hmz/told", "mine\n");
                env.rewind(to, fetches).await.unwrap();
                for name in left {
                    assert_eq!(tree.reads(name).as_deref(), Some("mine\n"), "{name:?}");
                }
                for name in others {
                    assert!(!tree.at.join(name).exists(), "{name:?} is there");
                }
                assert_eq!(tree.reads("other/.hmz/told").as_deref(), Some(told));
                assert_eq!(tree.reads("other/.hmz/new").as_deref(), new);
                assert_eq!(tree.reads(&within("a")).as_deref(), Some("a\n"));
                assert_eq!(tree.git(&["diff", "--cached", "--name-only"]), "");
            }
            env.close().await;
        }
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
        let env = soon(home.envs.open(&home.spec("b"))).await.unwrap();
        let tree = Tree { home, at };
        Self { tree, double, env }
    }

    /// Has a program there be this script, in which `$0` is a name for what it is instead of.
    fn has(&self, program: &str, script: &str) {
        let bin = self.tree.at.with_file_name("bin");
        fs::create_dir_all(&bin).unwrap();
        let real = std::env::split_paths(&std::env::var_os("PATH").unwrap())
            .map(|one| one.join(program))
            .find(|one| one.is_file())
            .unwrap();
        let said = script.replace("$0", real.to_str().unwrap());
        fs::write(bin.join(program), format!("#!/bin/sh\n{said}\n")).unwrap();
        fs::set_permissions(bin.join(program), fs::Permissions::from_mode(0o755)).unwrap();
        let path = std::env::var("PATH").unwrap();
        *self.double.path.lock().unwrap() = Some(format!("{}:{path}", bin.display()));
    }

    /// Has every program there be what it is here.
    fn mends(&self) {
        *self.double.path.lock().unwrap() = None;
    }
}

/// Ended at any step, by a signal it hears of or one it does not, a rewind leaves a repository
/// every git works in, and so does the next one, which spares what the first was to: the rules put
/// back by then may not.
#[tokio::test]
async fn req_daemon_034_a_rewind_killed_half_way_is_in_the_way_of_nothing() {
    let steps = [
        ("git", " ls-tree "),
        ("git", " status "),
        ("git", " -u "),
        ("git", " clean "),
        ("mv", "/.git/index "),
        ("git", " update-ref "),
    ];
    let signals = [Signal::SIGKILL, Signal::SIGTERM];
    let ways = steps.iter().flat_map(|one| signals.map(|by| (*one, by)));
    for ((program, at), by) in ways {
        let afar = Afar::new().await;
        let tree = &afar.tree;
        for name in ["a", "b", "settings", "dist/one", "dist/two"] {
            tree.puts(name, "one\n");
        }
        tree.commits();
        tree.git(&["rm", "-qr", "settings", "dist"]);
        tree.puts("a", "two\n");
        tree.puts(".gitignore", "*.env\nsettings\ndist/\n");
        tree.commits();
        let ignored = ["my.env", "sub/my.env", "dist/mine", "dist/one", "settings"];
        for name in ignored {
            tree.puts(name, "mine\n");
        }
        tree.puts("loose", "mine\n");
        let pid = tree.at.join(".git/pid");
        let stalls = format!(
            "case \" $* \" in *\"{at}\"*) cut -d' ' -f5 /proc/$$/stat >'{}'; exec sleep 60 ;; esac\n\
             exec '$0' \"$@\"",
            pid.display()
        );
        afar.has(program, &stalls);
        let kills = async {
            let pid = tree.home.pid(".git/pid").await;
            killpg(Pid::from_raw(pid), by).unwrap();
        };
        let (said, ()) =
            soon(async { tokio::join!(afar.env.rewind("HEAD~1", false), kills) }).await;
        assert!(said.is_err(), "{at}");
        fs::remove_file(pid).unwrap();
        afar.mends();

        // The index is locked for no longer than it takes to put another in its place.
        if program == "git" {
            assert!(!tree.at.join(".git/index.lock").exists(), "{at}");
            tree.puts("new", "new\n");
            tree.git(&["add", "new"]);
            tree.git(&["commit", "-qm", "three"]);
            tree.git(&["reset", "-q", "--soft", "HEAD~1"]);
        }
        let to = tree.git(&["rev-list", "--max-parents=0", "HEAD"]);
        afar.env.rewind(to.trim(), false).await.unwrap();
        for name in ["a", "b"] {
            assert_eq!(tree.reads(name).as_deref(), Some("one\n"), "{at}");
        }
        // With the index put back, those the commit has are files of git's as others are.
        let is_back = at == " update-ref ";
        for name in &ignored[..if is_back { 3 } else { 5 }] {
            assert_eq!(tree.reads(name).as_deref(), Some("mine\n"), "{name}, {at}");
        }
        assert_eq!(tree.reads("dist/two").as_deref(), Some("one\n"), "{at}");
        assert_eq!(tree.reads("loose"), None);
        let differs = if is_back { "" } else { "dist/one\nsettings\n" };
        let said = tree.git(&["diff", "HEAD", "--name-only"]);
        assert_eq!(said, differs, "{at}, {by}");
        assert!(!tree.at.join(".git/index.lock").exists(), "{at}");

        // What the one killed left beside the index goes with the first to come an hour later.
        let left: Vec<PathBuf> = fs::read_dir(tree.at.join(".git"))
            .unwrap()
            .map(|one| one.unwrap().path())
            .filter(|one| one.to_str().unwrap().contains("index."))
            .collect();
        let then = std::time::SystemTime::now() - std::time::Duration::from_hours(2);
        for one in left {
            let file = fs::File::options().write(true).open(one).unwrap();
            file.set_modified(then).unwrap();
        }
        afar.env.rewind("HEAD", false).await.unwrap();
        assert!(tree.is_tidy(), "{at}");
        afar.env.close().await;
    }
}

/// Two at once are not each in the other's files.
#[tokio::test]
async fn a_rewind_under_way_is_left_to_be_done() {
    let afar = Afar::new().await;
    let tree = &afar.tree;
    tree.puts("a", "one\n");
    tree.commits();
    tree.puts("a", "two\n");
    let waits = "case \" $* \" in *\" clean \"*) cut -d' ' -f5 /proc/$$/stat >.git/pid
        while [ -e .git/pid ]; do sleep 0.1; done ;; esac\nexec '$0' \"$@\"";
    afar.has("git", waits);
    let other = async {
        tree.home.pid(".git/pid").await;
        let said = tree.rewinds("", "HEAD", false).await;
        fs::remove_file(tree.at.join(".git/pid")).unwrap();
        said.unwrap_err()
    };
    let (said, why) = soon(async { tokio::join!(afar.env.rewind("HEAD", false), other) }).await;
    said.unwrap();
    assert!(why.contains("another rewind"), "{why}");
    assert_eq!(tree.reads("a").as_deref(), Some("one\n"));
    assert!(tree.is_tidy());
    afar.env.close().await;
}

/// On a full disk some awks and seds write nothing and say that all is well.
#[tokio::test]
async fn req_daemon_034_nothing_is_lost_to_a_list_that_could_not_be_written() {
    let quiet = "[ ! -f /proc/self/fd/1 ] || exec >/dev/full 2>/dev/null\n'$0' \"$@\"\nexit 0";
    let loud = "[ ! -f /proc/self/fd/1 ] || exec >/dev/full\nexec '$0' \"$@\"";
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
}

const NAMES: &[&str] = &[
    "a", "b", "A", "x.log", "[b]", "-d e", "n\nl", "\u{e9}", "q\"\\t", ".hmz", ".env",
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
    let dir = prop::collection::vec(prop::sample::select(NAMES), 0..2);
    prop_oneof![
        8 => path().prop_map(Does::Puts),
        2 => (dir, rules()).prop_map(|(dir, said)| Does::Ignores(dir.join("/"), said)),
        1 => rules().prop_map(Does::Excludes),
        2 => path().prop_map(Does::Removes),
        2 => path().prop_map(Does::Stages),
    ]
}

impl Tree {
    fn does(&self, what: &[Does], said: &str) {
        for (n, one) in what.iter().enumerate() {
            match one {
                Does::Puts(name) => self.puts(name, &format!("{said} {n}\n")),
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
                    if self.at.join(name).exists() {
                        let name = format!("./{name}");
                        self.git(&["--literal-pathspecs", "add", "-f", "--", &name]);
                    }
                }
            }
        }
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

    /// Every file there is, by its name, with what it holds and who may do what with it.
    fn holds(&self) -> BTreeMap<PathBuf, (Vec<u8>, u32)> {
        let all = walkdir::WalkDir::new(&self.at).into_iter();
        let all = all.filter_entry(|one| one.path() != self.at.join(".git"));
        let files = all
            .map(Result::unwrap)
            .filter(|one| one.file_type().is_file());
        files
            .map(|one| {
                let mode = one.metadata().unwrap().permissions().mode();
                let name = one.path().strip_prefix(&self.at).unwrap().to_owned();
                (name, (fs::read(one.path()).unwrap(), mode))
            })
            .collect()
    }
}

/// Whether a file is in the `.hmz/` at the top, or in that of the workspace.
fn is_hmz(from: &str, name: &Path) -> bool {
    name.starts_with(".hmz") || name.starts_with(Path::new(from).join(".hmz"))
}

/// Whether one of the two is the other, or is in it.
fn cross(one: &Path, other: &Path) -> bool {
    one.starts_with(other) || other.starts_with(one)
}

/// Over trees of any names, rules and files, worked in from any directory: a snapshot records every
/// file that is not ignored nor in such a `.hmz/`; and after a rewind what was either is there byte
/// for byte, every file of the commit that is in the way of none of it is as the commit has it, and what
/// neither has is gone, unless the commit's own rules ignore it.
#[test]
fn req_daemon_034_nothing_ignored_is_lost_in_any_tree() {
    let runtime = tokio::runtime::Runtime::new().unwrap();
    let many = || prop::collection::vec(does(), 0..12);
    let trees = (
        many(),
        many(),
        prop::sample::select(FROM),
        any::<[bool; 2]>(),
    );
    let config = ProptestConfig {
        max_shrink_time: 60_000,
        ..ProptestConfig::with_cases(80)
    };
    proptest!(config, |((then, now, from, [snaps, fetches]) in trees)| {
        let tree = Tree::new();
        tree.puts("a file", "one\n");
        tree.commits();
        tree.does(&then, "then");
        // As far as nothing is in its way, it is there.
        let stands = || {
            let _ = fs::create_dir_all(tree.at.join(from));
            if tree.at.join(from).is_dir() { from } else { "" }
        };
        let to = if snaps {
            let from = stands();
            let to = runtime.block_on(async {
                let env = tree.home.envs.local(&tree.at.join(from)).await.unwrap();
                env.snapshot(Some("kept")).await.unwrap()
            });
            let ignored = tree.names(&["ls-files", "-zio", "--exclude-standard"]);
            for (name, held) in tree.holds() {
                if !ignored.contains(&name) && !is_hmz(from, &name) {
                    prop_assert_eq!(tree.has(&to, &name), Some(held.0), "{:?}", name);
                }
            }
            to
        } else {
            tree.commits();
            tree.git(&["rev-parse", "HEAD"]).trim().to_owned()
        };
        tree.does(&now, "now");
        let from = stands();
        let ignored = tree.names(&["ls-files", "-zio", "--exclude-standard"]);
        let before = tree.holds();
        let spared: Vec<&PathBuf> = before
            .keys()
            .filter(|one| is_hmz(from, one) || ignored.contains(one))
            .collect();

        let rewinds = async {
            let within = std::time::Duration::from_mins(1);
            tokio::time::timeout(within, tree.rewinds(from, &to, fetches)).await
        };
        runtime.block_on(rewinds).expect("it is over within a minute").unwrap();

        let after = tree.holds();
        for name in &spared {
            prop_assert_eq!(after.get(*name), before.get(*name), "{:?}", name);
        }
        let named = tree.names(&["ls-tree", "-rz", "--name-only", &to]);
        for name in &named {
            if is_hmz(from, name) || spared.iter().any(|one| cross(one, name)) {
                continue;
            }
            let held = after.get(name).map(|one| one.0.clone());
            prop_assert_eq!(held, tree.has(&to, name), "{:?}", name);
        }
        let ignored = tree.names(&["ls-files", "-zio", "--exclude-standard"]);
        for name in after.keys() {
            let is_told = spared.contains(&name) || named.contains(name) || ignored.contains(name);
            prop_assert!(is_told, "{:?} is left", name);
        }
        let staged = if snaps { format!("{to}^2") } else { to };
        let tree_of = |one: &str| tree.git(&["rev-parse", &format!("{one}^{{tree}}")]);
        prop_assert_eq!(tree.git(&["write-tree"]), tree_of(&staged));
        prop_assert!(tree.is_tidy());
    });
}

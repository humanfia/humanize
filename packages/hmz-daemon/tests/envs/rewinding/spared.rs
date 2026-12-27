//! What git tells nothing of, or was told to tell nothing of, is recorded, spared or refused as all
//! else is, and never lost without a word.

use std::os::unix::net::{UnixListener, UnixStream};

use super::*;

impl Tree {
    async fn snapshots(&self) -> Result<String, String> {
        let env = self.home.envs.local(&self.at).await.unwrap();
        let said = env.snapshot(Some("kept")).await;
        env.close().await;
        said.map_err(|why| why.to_string())
    }

    pub(super) fn status(&self) -> String {
        self.git(&["status", "--porcelain"])
    }

    /// The one list there is of what a rewind that was cut off was to leave alone.
    fn told(&self) -> PathBuf {
        let mut lists = self.beside();
        lists.retain(|one| one.extension().is_some_and(|kind| kind == "kept"));
        assert_eq!(lists.len(), 1, "{lists:?}");
        lists.remove(0)
    }

    fn is_there(&self, name: &str) -> bool {
        fs::symlink_metadata(self.at.join(name)).is_ok()
    }

    /// Commits a submodule that is never made, with its directory there and nothing in it.
    pub(super) fn links(&self, name: &str) {
        let head = self.git(&["rev-parse", "HEAD"]);
        let link = format!("160000,{},{name}", head.trim());
        self.git(&["update-index", "--add", "--cacheinfo", &link]);
        self.git(&["commit", "-qm", "with a submodule"]);
        fs::create_dir_all(self.at.join(name)).unwrap();
    }

    /// Whether git says that nothing is under way.
    fn is_idle(&self) -> bool {
        let said = self.git(&["-c", "advice.statusHints=false", "status"]);
        !["in progress", "currently", "merging", "unmerged"]
            .iter()
            .any(|one| said.contains(one))
    }
}

/// Has a machine's rewind be killed, all of it, once the git that has `-u` among its words and
/// `after`, a script, are done; and nothing run there from then on, as where the machine is down.
pub(super) fn is_down(afar: &Afar, after: &str) {
    let down = afar.tree.at.with_file_name("down");
    let down = down.display();
    let script = format!(
        "[ ! -e {down} ] || exit 1\ncase \" $* \" in *\" -u \"*) '$0' \"$@\"; {after}\n: >{down}; \
         kill -KILL 0 ;; esac\nexec '$0' \"$@\""
    );
    afar.has("git", &script);
}

/// Has a machine's rewind be killed, all of it, as it lets go of the index, in place by then.
fn is_killed_as_it_ends(afar: &Afar) {
    let script = "case \" $* \" in *index.lock*) kill -KILL 0 ;; esac\nexec '$0' \"$@\"";
    afar.has("rm", script);
}

/// Whichever way the repository has git treat its submodules.
#[tokio::test]
async fn req_daemon_034_a_submodule_is_left_where_git_goes_into_them() {
    let tree = Tree::new();
    let from = tree.at.with_file_name("from");
    fs::create_dir(&from).unwrap();
    asks(&from, &["init", "-q", "-b", "main"]);
    puts(&from, "in", "one\n");
    asks(&from, &["add", "-A"]);
    asks(&from, &["commit", "-qm", "one"]);
    let adds = ["-c", "protocol.file.allow=always", "submodule", "--quiet"];
    tree.git(&[&adds[..], &["add", from.to_str().unwrap(), "lib"]].concat());
    tree.puts("a", "one\n");
    tree.commits();
    tree.git(&["config", "submodule.recurse", "true"]);
    let lib = tree.at.join("lib");
    asks(&lib, &["commit", "-qm", "two", "--allow-empty"]);
    let head = asks(&lib, &["rev-parse", "HEAD"]);
    tree.puts("lib/in", "mine\n");
    tree.puts("a", "two\n");

    tree.rewinds("", "HEAD", false).await.unwrap();

    assert_eq!(tree.reads("a").as_deref(), Some("one\n"));
    assert_eq!(tree.reads("lib/in").as_deref(), Some("mine\n"));
    assert_eq!(asks(&lib, &["rev-parse", "HEAD"]), head);
}

/// Git says nothing of what is where a submodule was never made, so none of it goes: not with the
/// submodule, nor where the rewind was killed and is asked for again.
#[tokio::test]
async fn req_daemon_034_what_is_where_a_submodule_was_never_made_is_left() {
    for (has_it, is_killed) in [(false, false), (true, false), (false, true), (true, true)] {
        let afar = Afar::new().await;
        let tree = &afar.tree;
        tree.puts("a", "one\n");
        tree.commits();
        tree.links("sub");
        tree.puts(".gitignore", "*.env\n");
        tree.git(&["add", ".gitignore"]);
        tree.git(&["commit", "-qm", "rules"]);
        tree.puts("a", "two\n");
        for name in ["sub/my.env", "sub/d/\u{e9} notes"] {
            tree.puts(name, "mine\n");
        }
        let to = if has_it { "HEAD~1" } else { "HEAD~2" };
        let to = tree.git(&["rev-parse", to]);
        if is_killed {
            is_killed_as_it_ends(&afar);
            afar.env.rewind(to.trim(), false).await.unwrap_err();
            afar.mends();
        }
        afar.env.rewind(to.trim(), false).await.unwrap();
        for name in ["sub/my.env", "sub/d/\u{e9} notes"] {
            assert_eq!(tree.reads(name).as_deref(), Some("mine\n"), "{name}");
        }
        assert_eq!(tree.reads("a").as_deref(), Some("one\n"));
        assert!(!tree.is_there(".gitignore") && tree.is_tidy());
        let staged = tree.git(&["ls-files", "sub"]);
        assert_eq!(staged, if has_it { "sub\n" } else { "" });
        afar.env.close().await;
    }
}

/// Nor where git ignores that directory, or the one it is in.
#[tokio::test]
async fn req_daemon_034_what_is_where_a_submodule_was_never_made_is_left_where_that_is_ignored() {
    for rule in ["vendor/", "vendor", "/vendor/*", "lib/", "*.env"] {
        for to in ["HEAD", "HEAD~1", "HEAD~2"] {
            let tree = Tree::new();
            tree.puts("a", "one\n");
            tree.commits();
            tree.links("vendor/lib");
            tree.puts(".gitignore", &format!("{rule}\n"));
            tree.git(&["add", ".gitignore"]);
            tree.git(&["commit", "-qm", "rules"]);
            tree.puts("a", "two\n");
            let held = ["vendor/lib/my.env", "vendor/lib/d/notes"];
            for name in held {
                tree.puts(name, "mine\n");
            }
            tree.rewinds("", to, false).await.unwrap();
            for name in held {
                let said = tree.reads(name);
                assert_eq!(said.as_deref(), Some("mine\n"), "{name}, {rule}, {to}");
            }
            assert_eq!(tree.reads("a").as_deref(), Some("one\n"));
            assert!(tree.is_tidy());
        }
    }
}

/// Whatever that is: what git has no name for, what this user cannot look into, and what is empty.
#[tokio::test]
async fn req_daemon_034_all_that_is_where_a_submodule_was_never_made_is_left() {
    for to in ["HEAD", "HEAD~1"] {
        for has_file in [true, false] {
            let tree = Tree::new();
            tree.puts("a", "one\n");
            tree.commits();
            tree.links("sub");
            tree.puts("a", "two\n");
            if has_file {
                tree.puts("sub/x", "mine\n");
            }
            for name in ["sub/run", "sub/closed", "sub/logs/today"] {
                fs::create_dir_all(tree.at.join(name)).unwrap();
            }
            let _listens = UnixListener::bind(tree.at.join("sub/run/s")).unwrap();
            let closed = tree.at.join("sub/closed");
            fs::set_permissions(&closed, fs::Permissions::from_mode(0o000)).unwrap();
            let said = tree.rewinds("", to, false).await;
            let mode = fs::metadata(&closed).map(|one| one.permissions().mode() & 0o777);
            let _ = fs::set_permissions(&closed, fs::Permissions::from_mode(0o755));
            said.unwrap();
            assert_eq!(mode.unwrap(), 0);
            for name in ["sub/run/s", "sub/logs/today"] {
                assert!(tree.is_there(name), "{name}, {to}, {has_file}");
            }
            assert_eq!(tree.is_there("sub/x"), has_file);
            assert_eq!(tree.reads("a").as_deref(), Some("one\n"));
            assert!(tree.is_tidy());
        }
    }
}

/// Nor is any of it lost where the commit has a file by its name, or in its way or below it; nor is
/// anything else then done by half.
#[tokio::test]
async fn req_daemon_034_all_that_is_where_a_submodule_was_never_made_is_in_the_way() {
    for there in [
        "lib",
        "lib/s",
        "lib/s/x",
        "lib/closed",
        "lib/closed/x",
        "lib/today",
        "lib/today/x",
    ] {
        let tree = Tree::new();
        tree.puts("a", "one\n");
        tree.puts("lib/free", "one\n");
        if there == "lib" {
            fs::remove_dir_all(tree.at.join("lib")).unwrap();
        }
        tree.puts(there, "one\n");
        tree.commits();
        let to = tree.git(&["rev-parse", "HEAD"]);
        tree.git(&["rm", "-qr", "lib"]);
        tree.links("lib");
        tree.puts("a", "two\n");
        let _listens = UnixListener::bind(tree.at.join("lib/s")).unwrap();
        fs::create_dir(tree.at.join("lib/today")).unwrap();
        let closed = tree.at.join("lib/closed");
        fs::create_dir(&closed).unwrap();
        fs::set_permissions(&closed, fs::Permissions::from_mode(0o000)).unwrap();
        let said = tree.rewinds("", to.trim(), false).await;
        let mode = fs::metadata(&closed).map(|one| one.permissions().mode() & 0o777);
        let _ = fs::set_permissions(&closed, fs::Permissions::from_mode(0o755));
        assert!(said.is_ok(), "{there}: {said:?}");
        assert_eq!(mode.unwrap(), 0, "{there}");
        assert!(
            UnixStream::connect(tree.at.join("lib/s")).is_ok(),
            "{there}"
        );
        assert!(tree.at.join("lib/today").is_dir(), "{there}");
        let free = (there != "lib").then_some("one\n");
        assert_eq!(tree.reads("lib/free").as_deref(), free, "{there}");
        assert_eq!(tree.reads("a").as_deref(), Some("one\n"));
        assert_eq!(tree.git(&["rev-parse", "HEAD"]), to);
        assert!(tree.is_tidy());
    }
}

/// Nor is a directory that is closed and ignored what a rewind ends half way at.
#[tokio::test]
async fn req_daemon_034_an_ignored_directory_that_is_closed_is_in_the_way() {
    for there in ["data", "data/x", "data/closed", "data/closed/x"] {
        for closed in ["data", "data/closed"] {
            let tree = Tree::new();
            tree.puts("a", "one\n");
            tree.puts(there, "one\n");
            tree.commits();
            tree.git(&["rm", "-qr", "data"]);
            tree.puts("a", "two\n");
            tree.puts(".gitignore", "data\n");
            tree.commits();
            fs::create_dir_all(tree.at.join(closed)).unwrap();
            tree.puts(&format!("{closed}/mine"), "mine\n");
            let at = tree.at.join(closed);
            fs::set_permissions(&at, fs::Permissions::from_mode(0o000)).unwrap();
            let said = tree.rewinds("", "HEAD~1", false).await;
            let _ = fs::set_permissions(&at, fs::Permissions::from_mode(0o755));
            assert!(said.is_ok(), "{there}, {closed}: {said:?}");
            let mine = tree.reads(&format!("{closed}/mine"));
            assert_eq!(mine.as_deref(), Some("mine\n"), "{there}, {closed}");
            assert_eq!(tree.reads("a").as_deref(), Some("one\n"));
            assert!(tree.is_tidy());
        }
    }
}

/// Nor where the machine's find has no word of it.
#[tokio::test]
async fn req_daemon_034_a_closed_directory_is_in_the_way_whatever_find_says() {
    for there in ["data", "data/x", "data/in/closed", "data/in/closed/x"] {
        for closed in ["data", "data/in/closed", "data/in/.closed"] {
            let afar = Afar::new().await;
            let tree = &afar.tree;
            tree.puts("a", "one\n");
            tree.puts(there, "one\n");
            tree.commits();
            tree.git(&["rm", "-qr", "data"]);
            tree.puts("a", "two\n");
            tree.puts(".gitignore", "data\n");
            tree.commits();
            tree.puts(&format!("{closed}/mine"), "mine\n");
            let at = tree.at.join(closed);
            fs::set_permissions(&at, fs::Permissions::from_mode(0o000)).unwrap();
            // A Mac's own is one.
            if !cfg!(target_os = "macos") {
                afar.has("find", SILENT);
            }
            let said = afar.env.rewind("HEAD~1", false).await;
            let _ = fs::set_permissions(&at, fs::Permissions::from_mode(0o755));
            assert!(said.is_ok(), "{there}, {closed}: {said:?}");
            let mine = tree.reads(&format!("{closed}/mine"));
            assert_eq!(mine.as_deref(), Some("mine\n"), "{there}, {closed}");
            assert_eq!(tree.reads("a").as_deref(), Some("one\n"));
            assert!(tree.is_tidy());
            afar.env.close().await;
        }
    }
}

/// A `.hmz` that is closed is known for one, and left.
#[tokio::test]
async fn a_closed_hmz_is_left_whatever_find_says() {
    for is_silent in [false, true] {
        let afar = Afar::new().await;
        let tree = &afar.tree;
        tree.puts("a", "one\n");
        tree.puts("other/a", "one\n");
        tree.commits();
        tree.puts("a", "two\n");
        tree.puts("other/f", "mine\n");
        tree.puts("other/.hmz/mine", "mine\n");
        let at = tree.at.join("other/.hmz");
        fs::set_permissions(&at, fs::Permissions::from_mode(0o000)).unwrap();
        if is_silent && !cfg!(target_os = "macos") {
            afar.has("find", SILENT);
        }
        let said = afar.env.rewind("HEAD", false).await;
        let _ = fs::set_permissions(&at, fs::Permissions::from_mode(0o755));
        assert!(said.is_ok(), "{is_silent}: {said:?}");
        let mine = tree.reads("other/.hmz/mine");
        assert_eq!(mine.as_deref(), Some("mine\n"), "{is_silent}");
        assert!(!tree.is_there("other/f") && tree.is_tidy(), "{is_silent}");
        assert_eq!(tree.reads("a").as_deref(), Some("one\n"));
        afar.env.close().await;
    }
}

/// What a killed rewind wrote where such a submodule was is no more anybody's than elsewhere.
#[tokio::test]
async fn req_daemon_034_what_a_killed_rewind_wrote_where_a_submodule_was_is_nobodys() {
    let long = "long\n".repeat(9000);
    let cut = "head -c 5000 <lib/a >.git/cut; cat .git/cut >lib/a";
    for (mine, many) in [(None, 1), (Some("mine\n"), 1), (None, 2)] {
        for (to, files) in [("HEAD~1", true), ("HEAD~2", false), ("HEAD", false)] {
            let afar = Afar::new().await;
            let tree = &afar.tree;
            tree.puts("a", "one\n");
            tree.commits();
            for name in ["lib/a", "lib/deep/b"] {
                tree.puts(name, &long);
            }
            tree.commits();
            tree.git(&["rm", "-qr", "lib"]);
            tree.links("lib");
            if let Some(mine) = mine {
                tree.puts("lib/my.env", mine);
            }
            let to = tree.git(&["rev-parse", to]);
            is_killed_at(&afar, "-u", Some(cut));
            for _ in 0..many {
                afar.env.rewind("HEAD~1", false).await.unwrap_err();
            }
            afar.mends();
            assert_eq!(tree.reads("lib/a").map(|one| one.len()), Some(5000));
            afar.env.rewind(to.trim(), false).await.unwrap();
            for name in ["lib/a", "lib/deep/b"] {
                let held = files.then_some(&long);
                assert!(
                    tree.reads(name).as_ref() == held,
                    "{name}, {to}, {mine:?}, {many}"
                );
            }
            assert_eq!(tree.reads("lib/my.env").as_deref(), mine, "{to}");
            assert_eq!(tree.git(&["rev-parse", "HEAD"]), to);
            assert!(tree.is_tidy());
            afar.env.close().await;
        }
    }
}

/// Nor is it where the next one puts back rules by which git ignores it.
#[tokio::test]
async fn req_daemon_034_what_a_killed_rewind_wrote_goes_though_ignored_again() {
    for after in [":", "printf o >build/out"] {
        let afar = Afar::new().await;
        let tree = &afar.tree;
        tree.puts("a", "one\n");
        tree.puts("build/out", "out\n");
        tree.commits();
        tree.git(&["rm", "-qr", "build"]);
        tree.puts(".gitignore", "build/\n");
        tree.commits();
        is_killed_at(&afar, "-u", Some(after));
        afar.env.rewind("HEAD~1", false).await.unwrap_err();
        afar.mends();
        assert!(tree.is_there("build/out") && !tree.is_there(".gitignore"));
        afar.env.rewind("HEAD", false).await.unwrap();
        assert_eq!(tree.reads(".gitignore").as_deref(), Some("build/\n"));
        assert!(!tree.is_there("build"), "{after}");
        assert!(tree.is_tidy());
        afar.env.close().await;
    }
}

/// An edit git was told not to look at is not lost where the commit has a directory by its name, or a
/// file by that of its directory; nor where the rewind that spared it was killed and is asked for
/// again.
#[tokio::test]
async fn req_daemon_034_an_edit_git_does_not_look_at_is_in_the_way() {
    for mark in ["--assume-unchanged", "--skip-worktree"] {
        for (here, there) in [("conf/x", "conf"), ("conf", "conf/x"), ("conf", "other")] {
            let afar = Afar::new().await;
            let tree = &afar.tree;
            tree.puts(there, "one\n");
            tree.puts("a", "one\n");
            tree.commits();
            tree.git(&["rm", "-qr", there]);
            tree.puts(here, "two\n");
            tree.puts("a", "two\n");
            tree.commits();
            tree.git(&["update-index", mark, here]);
            tree.puts(here, "mine\n");
            let to = tree.git(&["rev-parse", "HEAD~1"]);
            is_killed_as_it_ends(&afar);
            afar.env.rewind(to.trim(), false).await.unwrap_err();
            afar.mends();
            assert_eq!(
                tree.reads(here).as_deref(),
                Some("mine\n"),
                "{here}, {mark}"
            );
            afar.env.rewind(to.trim(), false).await.unwrap();
            assert_eq!(
                tree.reads(here).as_deref(),
                Some("mine\n"),
                "{here}, {mark}"
            );
            assert_eq!(tree.reads("a").as_deref(), Some("one\n"));
            assert_eq!(tree.git(&["rev-parse", "HEAD"]), to);
            assert!(tree.is_tidy());
            afar.env.close().await;
        }
    }
}

/// What a killed rewind wrote to such a file, half of it or all, is no edit.
#[tokio::test]
async fn req_daemon_034_what_a_killed_rewind_wrote_is_no_edit() {
    let long = |from: u32| {
        (from..from + 9000)
            .map(|n| format!("{n}\n"))
            .collect::<String>()
    };
    let cut = "head -c 5000 <f >.git/cut; cat .git/cut >f";
    for mark in ["--assume-unchanged", "--skip-worktree"] {
        for (is_known, after, goes_on) in [
            (true, ":", false),
            (true, cut, true),
            (false, cut, false),
            (false, ":", true),
        ] {
            let afar = Afar::new().await;
            let tree = &afar.tree;
            for n in [1, 2] {
                tree.puts("f", &long(n));
                tree.puts("mine", &format!("{n}\n"));
                tree.commits();
            }
            tree.git(&["update-index", mark, "f", "mine"]);
            tree.puts("mine", "mine\n");
            let [last, first] = ["HEAD", "HEAD~1"].map(|one| tree.git(&["rev-parse", one]));
            if is_known {
                is_killed_at(&afar, "-u", Some(after));
            } else {
                is_down(&afar, after);
            }
            afar.env.rewind(first.trim(), false).await.unwrap_err();
            afar.mends();
            let to = if goes_on { &first } else { &last };
            if !is_known && !goes_on {
                // Nobody knows whether it wrote that, or somebody has cut the file off since.
                let why = afar.env.rewind(to.trim(), false).await.unwrap_err();
                assert!(why.to_string().contains("f may be yours"), "{why}");
                assert_eq!(tree.reads("f").map(|one| one.len()), Some(5000));
                assert_eq!(tree.git(&["rev-parse", "HEAD"]), last);
                assert_eq!(tree.reads("mine").as_deref(), Some("mine\n"));
                afar.env.close().await;
                continue;
            }
            afar.env.rewind(to.trim(), false).await.unwrap();
            let held = long(if goes_on { 1 } else { 2 });
            assert!(
                tree.reads("f") == Some(held),
                "{mark}, {is_known}, {goes_on}"
            );
            assert_eq!(tree.reads("mine").as_deref(), Some("mine\n"));
            assert!(tree.is_tidy());
            afar.env.close().await;
        }
    }
}

/// A file ignored now that somebody put there after the rewind was killed is theirs, though it holds
/// what the commit had, and has the time it had elsewhere. Where nobody saw that rewind end nothing
/// is done, as it may have written that, until the file is touched.
#[tokio::test]
async fn req_daemon_034_what_was_put_there_after_a_rewind_ended_is_spared() {
    for is_known in [false, true] {
        let afar = Afar::new().await;
        let tree = &afar.tree;
        tree.puts("a", "one\n");
        tree.puts(".env", "KEY=1\nOLD=2\n");
        tree.commits();
        tree.git(&["rm", "-q", ".env"]);
        tree.puts(".gitignore", ".env\n");
        tree.commits();
        if is_known {
            is_killed_at(&afar, "-u", None);
        } else {
            is_down(&afar, ":");
        }
        afar.env.rewind("HEAD~1", false).await.unwrap_err();
        afar.mends();
        tokio::time::sleep(std::time::Duration::from_millis(1100)).await;
        // Their rules are back, too.
        tree.puts(".gitignore", ".env\n");
        tree.puts(".env", "KEY=1\n");
        let then = std::time::SystemTime::now() - std::time::Duration::from_hours(2);
        let env = fs::File::options().write(true).open(tree.at.join(".env"));
        env.unwrap().set_modified(then).unwrap();
        if !is_known {
            let why = afar.env.rewind("HEAD", false).await.unwrap_err();
            assert!(why.to_string().contains(".env may be yours"), "{why}");
            assert_eq!(tree.reads(".env").as_deref(), Some("KEY=1\n"));
            tokio::time::sleep(std::time::Duration::from_millis(1100)).await;
            tree.puts(".env", "KEY=1\n");
        }
        afar.env.rewind("HEAD", false).await.unwrap();
        assert_eq!(tree.reads(".env").as_deref(), Some("KEY=1\n"), "{is_known}");
        assert!(tree.is_tidy());
        afar.env.close().await;
    }
}

/// A list of which the disk has only the beginning, or nothing, as where the power went, does not
/// tell all there is to spare: nothing is done until somebody has taken it away.
#[tokio::test]
async fn req_daemon_034_nothing_is_done_by_a_list_that_was_cut_off() {
    let afar = Afar::new().await;
    let tree = &afar.tree;
    tree.puts("a", "one\n");
    tree.commits();
    tree.puts("a", "two\n");
    tree.puts("f", "two\n");
    tree.puts(".gitignore", "*.env\n");
    tree.commits();
    tree.git(&["update-index", "--assume-unchanged", "f"]);
    let mine = ["f", "my.env", "sub/my.env"];
    for name in mine {
        tree.puts(name, "mine\n");
    }
    is_killed_at(&afar, "-u", Some(":"));
    afar.env.rewind("HEAD~1", false).await.unwrap_err();
    afar.mends();
    // The rules that ignored them are gone by now.
    assert!(!tree.is_there(".gitignore"));
    let list = tree.told();
    let whole = fs::read(&list).unwrap();
    let before = list.to_str().unwrap().strip_suffix(".ended.kept").unwrap();
    let zeros = [&whole[..whole.len() - 4], &[0; 4]].concat();
    let mut cuts: Vec<_> = (0..whole.len() - 1)
        .map(|at| whole[..at].to_vec())
        .collect();
    cuts.push(zeros);
    let names = [".kept", ".ended.kept", ".seen.kept"];
    for (nth, said) in cuts.iter().enumerate() {
        fs::remove_file(tree.told()).unwrap();
        fs::write(format!("{before}{}", names[nth % 3]), said).unwrap();
        if !nth.is_multiple_of(5) && nth + 2 < cuts.len() {
            continue;
        }
        let why = afar
            .env
            .rewind("HEAD", false)
            .await
            .unwrap_err()
            .to_string();
        let left = tree.told();
        assert!(why.contains(left.to_str().unwrap()), "{why}");
        assert!(why.contains("remove"), "{why}");
        assert!(why.contains("nothing was rewound"), "{why}");
        assert_eq!(&fs::read(&left).unwrap(), said);
        for name in mine {
            assert_eq!(tree.reads(name).as_deref(), Some("mine\n"), "{name}, {nth}");
        }
        assert!(!tree.is_there(".gitignore"));
    }
    // By all of it they are spared, and without it as the rules there are have it.
    fs::remove_file(tree.told()).unwrap();
    fs::write(format!("{before}.ended.kept"), &whole).unwrap();
    afar.env.rewind("HEAD~1", false).await.unwrap();
    for name in mine {
        assert_eq!(tree.reads(name).as_deref(), Some("mine\n"), "{name}");
    }
    assert!(tree.is_tidy());
    fs::write(format!("{before}.kept"), "").unwrap();
    afar.env.rewind("HEAD", false).await.unwrap_err();
    fs::remove_file(tree.told()).unwrap();
    tree.puts(".gitignore", "*.env\n");
    afar.env.rewind("HEAD", false).await.unwrap();
    assert_eq!(tree.reads("a").as_deref(), Some("one\n"));
    assert_eq!(tree.reads("my.env").as_deref(), Some("mine\n"));
    assert!(tree.is_tidy());
    afar.env.close().await;
}

/// One whose directory is ignored now, and is there with other files.
#[tokio::test]
async fn req_daemon_034_a_file_of_a_snapshot_is_put_back_in_an_ignored_directory_of_a_sparse_checkout()
 {
    for sparse in [
        &["--cone", "in", "out"][..],
        &["--cone", "in"],
        &["--no-cone", "/in/", "/out/"],
    ] {
        let tree = Tree::new();
        tree.puts("in/a", "one\n");
        tree.commits();
        tree.git(&[&["sparse-checkout", "set"], sparse].concat());
        tree.puts("out/x", "mine\n");
        let kept = tree.snapshots().await.unwrap();
        let head = tree.git(&["rev-parse", "HEAD"]);
        fs::remove_file(tree.at.join("out/x")).unwrap();
        tree.puts("out/y", "later\n");
        tree.puts(".gitignore", "out/\n");
        tree.git(&["add", "--sparse", ".gitignore"]);
        tree.git(&["commit", "-qm", "two"]);

        tree.rewinds("", &kept, false).await.unwrap();
        assert_eq!(tree.reads("out/x").as_deref(), Some("mine\n"), "{sparse:?}");
        assert_eq!(tree.reads("out/y").as_deref(), Some("later\n"));
        assert!(!tree.is_there(".gitignore") && tree.is_tidy());
        assert_eq!(tree.git(&["rev-parse", "HEAD"]), head);
    }
}

/// What is there outside of a sparse checkout is in its snapshot, and there again after a rewind.
#[tokio::test]
async fn req_daemon_034_what_is_outside_a_sparse_checkout_is_kept_and_put_back() {
    for way in [
        &["--cone", "in"][..],
        &["--cone", "--sparse-index", "in"],
        &["--no-cone", "/in/", "/top"],
    ] {
        let tree = Tree::new();
        for name in ["in/a", "out/a", "out/b", "out/deep/c", "top"] {
            tree.puts(name, "one\n");
        }
        tree.commits();
        tree.git(&[&["sparse-checkout", "set"], way].concat());
        assert!(!tree.is_there("out"));
        for name in ["in/a", "out/a", "out/new"] {
            tree.puts(name, "two\n");
        }
        let before = tree.status();
        let kept = tree.snapshots().await.unwrap();
        assert_eq!(tree.status(), before);
        for (name, said) in [
            ("in/a", "two\n"),
            ("out/a", "two\n"),
            ("out/new", "two\n"),
            ("out/b", "one\n"),
            ("out/deep/c", "one\n"),
        ] {
            let held = tree.has(&kept, Path::new(name));
            assert_eq!(held.as_deref(), Some(said.as_bytes()), "{name}, {way:?}");
        }

        tree.puts("out/a", "three\n");
        fs::remove_file(tree.at.join("out/new")).unwrap();
        tree.puts("out/later", "three\n");
        tree.rewinds("", &kept, false).await.unwrap();
        for name in ["in/a", "out/a", "out/new"] {
            assert_eq!(
                tree.reads(name).as_deref(),
                Some("two\n"),
                "{name}, {way:?}"
            );
        }
        for name in ["out/b", "out/deep", "out/later"] {
            assert!(!tree.is_there(name), "{name}, {way:?}");
        }
        assert_eq!(tree.status(), before, "{way:?}");

        tree.rewinds("", "HEAD", false).await.unwrap();
        assert_eq!(tree.reads("in/a").as_deref(), Some("one\n"));
        assert_ne!(tree.reads("out/a").as_deref(), Some("two\n"));
        assert!(!tree.is_there("out/new") && !tree.is_there("out/deep"));
        assert_eq!(tree.status(), "", "{way:?}");
    }
}

/// An edit to a file git was told not to look at is in a snapshot, and put back from it. Where the
/// commit is none, that edit is nowhere else, and is left alone.
#[tokio::test]
async fn req_daemon_034_an_edit_git_does_not_look_at_is_not_lost() {
    for mark in ["--assume-unchanged", "--skip-worktree"] {
        let tree = Tree::new();
        for said in ["one\n", "two\n"] {
            for name in ["a", "b", "same", "gone"] {
                tree.puts(name, said);
            }
            tree.commits();
        }
        tree.puts("new", "two\n");
        tree.commits();
        tree.git(&["update-index", mark, "a", "same", "gone", "new"]);
        fs::remove_file(tree.at.join("gone")).unwrap();
        for name in ["a", "b", "new"] {
            tree.puts(name, "mine\n");
        }
        let marks = tree.git(&["ls-files", "-v"]);
        let kept = tree.snapshots().await.unwrap();
        for name in ["a", "b", "new"] {
            let held = tree.has(&kept, Path::new(name));
            assert_eq!(held.as_deref(), Some(&b"mine\n"[..]), "{name}, {mark}");
        }
        assert_eq!(tree.git(&["ls-files", "-v"]), marks);

        for name in ["a", "b", "new"] {
            tree.puts(name, "later\n");
        }
        tree.rewinds("", &kept, false).await.unwrap();
        for name in ["a", "b", "new"] {
            assert_eq!(
                tree.reads(name).as_deref(),
                Some("mine\n"),
                "{name}, {mark}"
            );
        }
        assert_eq!(tree.git(&["ls-files", "-v"]), marks);

        let to = tree.git(&["rev-parse", "HEAD~2"]);
        for _ in 0..2 {
            tree.rewinds("", to.trim(), false).await.unwrap();
            for (name, said) in [("a", "mine\n"), ("b", "one\n"), ("same", "one\n")] {
                assert_eq!(tree.reads(name).as_deref(), Some(said), "{name}, {mark}");
            }
            assert_eq!(tree.git(&["rev-parse", "HEAD"]), to);
        }
    }
    // The only file there is.
    let tree = Tree::new();
    tree.puts("a", "one\n");
    tree.commits();
    tree.git(&["update-index", "--skip-worktree", "a"]);
    tree.puts("a", "mine\n");
    let kept = tree.snapshots().await.unwrap();
    assert_eq!(tree.git(&["show", &format!("{kept}:a")]), "mine\n");
}

/// A merge, and a cherry-pick or a revert of one commit or more, is over after a rewind, wherever the
/// repository keeps its refs; and what git took aside for it is in the stash.
#[tokio::test]
async fn req_daemon_034_nothing_is_under_way_after_a_rewind() {
    for refs in ["files", "reftable"] {
        for does in [
            &["merge", "--autostash", "other"][..],
            &["cherry-pick", "other~2", "other~1", "other"],
            &["cherry-pick", "other"],
            &["revert", "--no-edit", "HEAD~2", "HEAD~1"],
            &["revert", "--no-edit", "HEAD~1"],
        ] {
            let home = Home::new("");
            let at = home.work();
            let mut inits = Command::new("git");
            inits
                .args(["init", "-q", "-b", "main"])
                .env("GIT_DEFAULT_REF_FORMAT", refs);
            assert!(inits.arg(&at).status().unwrap().success());
            let tree = Tree { home, at };
            if refs == "reftable" && !tree.is_there(".git/reftable") {
                eprintln!("this git keeps refs in files alone");
                return;
            }
            tree.puts("a", "one\n");
            tree.puts("b", "one\n");
            tree.commits();
            tree.git(&["branch", "other"]);
            for name in ["main", "other"] {
                tree.git(&["switch", "-q", name]);
                for n in 0..3 {
                    tree.puts("a", &format!("{name} {n}\n"));
                    tree.commits();
                }
            }
            tree.git(&["switch", "-q", "main"]);
            if does[0] == "merge" {
                tree.puts("b", "mine\n");
            }
            let mut git = Command::new("git");
            git.args(["-c", "user.name=a", "-c", "user.email=a@b"]);
            assert!(
                !git.args(does)
                    .current_dir(&tree.at)
                    .output()
                    .unwrap()
                    .status
                    .success()
            );
            assert!(!tree.is_idle());

            tree.rewinds("", "HEAD", false).await.unwrap();
            assert!(tree.is_idle(), "{does:?}, {refs}");
            assert_eq!(tree.status(), "");
            let stashed = tree.git(&["stash", "list"]).lines().count();
            assert_eq!(stashed, usize::from(does[0] == "merge"), "{does:?}, {refs}");
            if stashed == 1 {
                assert_eq!(tree.git(&["show", "stash@{0}:b"]), "mine\n");
            }
            // Nothing of it comes back with what is done next.
            tree.puts("a", "next\n");
            tree.commits();
            assert_eq!(tree.reads("b").as_deref(), Some("one\n"));
            let mut git = Command::new("git");
            git.args(["-c", "user.name=a", "-c", "user.email=a@b"]);
            let said = git.args(["cherry-pick", "other~1", "other"]);
            let said = said.current_dir(&tree.at).output().unwrap().stderr;
            let said = String::from_utf8(said).unwrap();
            assert!(!said.contains("already in progress"), "{said}");
        }
    }
}

/// An ignored file is spared where the directory it is in had files of git's and is a repository of
/// its own now. Such a one that is untracked goes with all it has.
#[tokio::test]
async fn req_daemon_034_what_is_ignored_in_a_directory_made_a_repository_is_left() {
    for to in ["HEAD", "HEAD~1"] {
        let tree = Tree::new();
        tree.puts("a", "one\n");
        tree.puts(".gitignore", "*.log\n");
        tree.commits();
        tree.puts("lib/old", "one\n");
        tree.puts("lib/my.log", "one\n");
        tree.git(&["add", "-f", "lib/my.log"]);
        tree.git(&["rm", "-q", "--cached", "lib/my.log"]);
        tree.commits();
        fs::remove_file(tree.at.join("lib/old")).unwrap();
        for name in ["lib/my.log", "lib/new", "loose/my.log", "far/loose/my.log"] {
            tree.puts(name, "mine\n");
        }
        for name in ["lib", "loose", "far/loose"] {
            asks(&tree.at.join(name), &["init", "-q"]);
        }
        tree.rewinds("", to, false).await.unwrap();
        assert_eq!(tree.reads("lib/my.log").as_deref(), Some("mine\n"));
        let old = if to == "HEAD" { Some("one\n") } else { None };
        assert_eq!(tree.reads("lib/old").as_deref(), old);
        for name in ["lib/new", "loose", "far"] {
            assert!(!tree.is_there(name), "{name}, {to}");
        }
    }
}

/// So it is where the rewind was killed and is asked for again, whether or not the rules went with
/// the first, and whether or not its index is in place by then; and what the first wrote there goes.
#[tokio::test]
async fn req_daemon_034_a_directory_made_a_repository_is_told_apart_after_a_killed_rewind() {
    for (has_rules, is_last) in [(false, false), (false, true), (true, false), (true, true)] {
        let afar = Afar::new().await;
        let tree = &afar.tree;
        tree.puts("a", "one\n");
        if has_rules {
            tree.puts(".gitignore", "*.log\n");
            tree.puts("lib/z.log", "one\n");
            tree.git(&["add", "-f", "lib/z.log"]);
        }
        tree.commits();
        if has_rules {
            tree.git(&["rm", "-q", "lib/z.log"]);
        }
        tree.puts(".gitignore", "*.log\n");
        tree.puts("a", "two\n");
        tree.puts("lib/old", "one\n");
        tree.commits();
        fs::remove_file(tree.at.join("lib/old")).unwrap();
        for name in ["lib/my.log", "lib/s p/\u{e9}.log"] {
            tree.puts(name, "mine\n");
        }
        asks(&tree.at.join("lib"), &["init", "-q"]);
        let [last, to] = ["HEAD", "HEAD~1"].map(|one| tree.git(&["rev-parse", one]));

        if is_last {
            is_killed_as_it_ends(&afar);
        } else {
            is_killed_at(&afar, "clean", None);
        }
        afar.env.rewind(to.trim(), false).await.unwrap_err();
        afar.mends();
        assert_eq!(tree.is_there("lib/z.log"), has_rules);
        assert_eq!(tree.is_there(".gitignore"), has_rules);
        tree.puts("lib/new", "mine\n");
        let to = if has_rules { last } else { to };
        afar.env.rewind(to.trim(), false).await.unwrap();
        for name in ["lib/my.log", "lib/s p/\u{e9}.log"] {
            assert_eq!(tree.reads(name).as_deref(), Some("mine\n"), "{name}");
        }
        assert!(!tree.is_there("lib/z.log") && !tree.is_there("lib/new"));
        assert_eq!(tree.is_there("lib/old"), has_rules);
        assert!(tree.is_tidy());
        afar.env.close().await;
    }
}

/// Git tells of no socket and no pipe, and is asked after each in a directory that goes.
#[tokio::test]
async fn req_daemon_034_an_ignored_socket_or_pipe_is_left() {
    let afar = Afar::new().await;
    let tree = &afar.tree;
    tree.puts("a", "one\n");
    tree.commits();
    tree.puts(".gitignore", "*.sock\npipes/*\n");
    tree.puts("told/f", "two\n");
    tree.commits();
    let ignored = [
        "run/a.sock",
        "run/deep/b.sock",
        "told/c.sock",
        "s p\n\"\u{e9}\"/[d]*.sock",
        "-dash/e.sock",
        "pipes/f",
    ];
    let makes = |name: &str| {
        let at = tree.at.join(name);
        fs::create_dir_all(at.parent().unwrap()).unwrap();
        if name.contains("sock") {
            // Beside it first: the name of a socket is short.
            let near = tree.at.with_file_name("s");
            UnixListener::bind(&near).unwrap();
            fs::rename(near, at).unwrap();
        } else {
            nix::unistd::mkfifo(&at, nix::sys::stat::Mode::S_IRWXU).unwrap();
        }
    };
    for name in ignored.iter().chain(&["other/sock", "loose/my.sock"]) {
        makes(name);
    }
    tree.puts("run/notes", "mine\n");
    asks(&tree.at.join("loose"), &["init", "-q"]);
    let to = tree.git(&["rev-parse", "HEAD~1"]);

    // Cut short once the rules are gone too.
    is_killed_at(&afar, "clean", None);
    afar.env.rewind(to.trim(), false).await.unwrap_err();
    afar.mends();
    assert!(!tree.is_there(".gitignore") && tree.is_there("run/notes"));
    afar.env.rewind(to.trim(), false).await.unwrap();

    for name in ignored {
        assert!(tree.is_there(name), "{name}");
    }
    for name in ["run/notes", "told/f", "other", "loose"] {
        assert!(!tree.is_there(name), "{name}");
    }
    afar.env.close().await;
}

/// An index takes no file by some names. An ignored one is spared by them all the same, or nothing
/// is done at all.
#[tokio::test]
async fn req_daemon_034_an_ignored_file_git_has_no_name_for_is_not_lost() {
    for name in [
        "git~1", ".git ", ".git.", ".git\\x", ".git::x", ".GIT", ".Git",
    ] {
        let tree = Tree::new();
        tree.puts("a", "one\n");
        tree.commits();
        tree.puts(".gitignore", "/n/*\n");
        for one in [&format!("n/{name}"), "n/plain", "a"] {
            tree.puts(one, "mine\n");
        }
        let said = tree.rewinds("", "HEAD", false).await;
        let is_gits = name.eq_ignore_ascii_case(".git");
        // On a disk that folds case it is `.git` itself, which git leaves alone wherever it is.
        let is_same = is_gits && tree.is_there("n/.git");
        let is_refused = is_gits && !is_same;
        assert_eq!(said.is_err(), is_refused, "{name}: {said:?}");
        if let Err(why) = said {
            assert!(why.contains(&format!("n/{name}")), "{why}");
        }
        for one in [&format!("n/{name}"), "n/plain"] {
            assert_eq!(tree.reads(one).as_deref(), Some("mine\n"), "{one}");
        }
        let a = if is_refused { "mine\n" } else { "one\n" };
        assert_eq!(tree.reads("a").as_deref(), Some(a), "{name}");
        assert!(tree.is_tidy());
        if is_same {
            continue;
        }

        // One that is not ignored is in a snapshot, or there is none.
        if is_refused {
            fs::remove_file(tree.at.join(".gitignore")).unwrap();
        }
        let one = format!("n/{name}");
        tree.puts(&one, "mine\n");
        match tree.snapshots().await {
            Ok(kept) => assert_eq!(tree.git(&["show", &format!("{kept}:{one}")]), "mine\n"),
            Err(why) => assert!(why.contains(name), "{why}"),
        }
    }
}

/// A directory that may not be written, as of a module cache, goes as any other does, and one that
/// stays is as it was.
#[tokio::test]
async fn a_directory_that_is_read_only_goes() {
    let tree = Tree::new();
    tree.puts("a", "one\n");
    tree.commits();
    tree.puts("a", "two\n");
    tree.puts(".gitignore", "*.env\n");
    tree.commits();
    for name in ["mod/m/f", "mod/m/deep/f", "ro/f", "ro/my.env"] {
        tree.puts(name, "mine\n");
    }
    let modes = |mode| {
        for name in ["mod/m/deep", "mod/m", "ro"] {
            let _ = fs::set_permissions(tree.at.join(name), fs::Permissions::from_mode(mode));
        }
    };
    modes(0o555);
    let to = tree.git(&["rev-parse", "HEAD~1"]);
    let said = tree.rewinds("", to.trim(), false).await;
    let mode = fs::metadata(tree.at.join("ro"))
        .unwrap()
        .permissions()
        .mode();
    modes(0o755);
    said.unwrap();
    assert_eq!(mode & 0o777, 0o555);
    assert!(!tree.is_there("mod") && !tree.is_there("ro/f"));
    assert_eq!(tree.reads("ro/my.env").as_deref(), Some("mine\n"));
    assert_eq!(tree.reads("a").as_deref(), Some("one\n"));
    assert_eq!(tree.git(&["rev-parse", "HEAD"]), to);
}

/// And so it is where the rewind that was to give it back its mode was killed. One that cannot have
/// it back holds up no rewind.
#[tokio::test]
async fn a_directory_that_stays_is_read_only_again_after_a_killed_rewind() {
    if nix::unistd::geteuid().is_root() {
        eprintln!("root may write where nobody may");
        return;
    }
    for fails in [false, true] {
        let afar = Afar::new().await;
        let tree = &afar.tree;
        tree.puts("a", "one\n");
        tree.puts(".gitignore", "*.env\n");
        tree.commits();
        for name in ["ro/f", "ro/my.env"] {
            tree.puts(name, "mine\n");
        }
        let ro = tree.at.join("ro");
        let modes = |mode| fs::set_permissions(&ro, fs::Permissions::from_mode(mode)).unwrap();
        modes(0o555);
        afar.has("chmod", "'$0' \"$@\"; case $1 in u+w) kill -KILL 0 ;; esac");
        let said = afar.env.rewind("HEAD", false).await;
        afar.mends();
        if fails {
            afar.has("chmod", "case $1 in u-w) exit 1 ;; esac; exec '$0' \"$@\"");
        }
        let again = afar.env.rewind("HEAD", false).await;
        let mode = fs::metadata(&ro).unwrap().permissions().mode();
        modes(0o755);
        said.unwrap_err();
        again.unwrap();
        assert_eq!(mode & 0o777, if fails { 0o755 } else { 0o555 });
        assert!(!tree.is_there("ro/f") && tree.is_tidy());
        assert!(!tree.is_there(".git/index.lock"));
        assert_eq!(tree.reads("ro/my.env").as_deref(), Some("mine\n"));
        afar.env.close().await;
    }
}

/// One this user cannot empty, or cannot look into, has nothing be done at all.
#[tokio::test]
async fn req_daemon_034_a_directory_that_cannot_go_is_refused_before_anything_is_done() {
    if nix::unistd::geteuid().is_root() {
        eprintln!("root may do anything");
        return;
    }
    let of_another = Some(("id", "echo 4242"));
    let silent = (!cfg!(target_os = "macos")).then_some(("find", SILENT));
    for (mode, has) in [(0o000, None), (0o000, silent), (0o555, of_another)] {
        let afar = Afar::new().await;
        let tree = &afar.tree;
        tree.puts("a", "one\n");
        tree.commits();
        tree.puts("a", "mine\n");
        tree.puts("other/deep/f", "mine\n");
        let deep = tree.at.join("other/deep");
        fs::set_permissions(&deep, fs::Permissions::from_mode(mode)).unwrap();
        if let Some((program, script)) = has {
            afar.has(program, script);
        }
        let said = afar.env.rewind("HEAD", false).await;
        fs::set_permissions(&deep, fs::Permissions::from_mode(0o755)).unwrap();
        let why = said.unwrap_err().to_string();
        assert!(why.contains("other/deep"), "{why}");
        for name in ["a", "other/deep/f"] {
            assert_eq!(tree.reads(name).as_deref(), Some("mine\n"), "{name}");
        }
        assert!(tree.is_tidy());
        afar.env.close().await;
    }
}

/// Beside one whose name is the same but for the newline that ends it.
#[tokio::test]
async fn a_worktree_whose_name_ends_in_a_newline_is_the_one_meant() {
    let tree = Tree::new();
    tree.puts("a", "one\n");
    tree.commits();
    let mut name = tree.at.clone().into_os_string();
    name.push("\n");
    let at = PathBuf::from(name);
    asks(&tree.at, &["clone", "-q", ".", at.to_str().unwrap()]);
    tree.puts("a", "mine\n");
    puts(&at, "a", "two\n");

    let env = tree.home.envs.local(&at).await.unwrap();
    let kept = env.snapshot(Some("kept")).await.unwrap();
    assert_eq!(asks(&at, &["show", &format!("{kept}:a")]), b"two\n");
    puts(&at, "a", "three\n");
    env.rewind(&kept, false).await.unwrap();
    env.close().await;
    assert_eq!(fs::read_to_string(at.join("a")).unwrap(), "two\n");
    assert_eq!(tree.reads("a").as_deref(), Some("mine\n"));
}

/// REQ-DAEMON-034: a file whose directory was moved, with a link left there, is as it was to who looks
/// through the link, and is put back all the same once that goes.
#[tokio::test]
async fn req_daemon_034_a_directory_moved_and_linked_to_is_put_back() {
    let tree = Tree::new();
    for name in ["a/x", "a/in/x", "b"] {
        tree.puts(name, "one\n");
    }
    tree.commits();
    fs::rename(tree.at.join("a"), tree.at.join("moved")).unwrap();
    std::os::unix::fs::symlink("moved", tree.at.join("a")).unwrap();
    let env = tree.home.envs.local(&tree.at).await.unwrap();
    let kept = env.snapshot(Some("kept")).await.unwrap();
    for to in ["HEAD", &kept, "HEAD"] {
        env.rewind(to, false).await.unwrap();
        let led = (to == kept).then(|| PathBuf::from("moved"));
        assert_eq!(fs::read_link(tree.at.join("a")).ok(), led, "{to}");
        for name in ["a/x", "a/in/x"] {
            assert_eq!(tree.reads(name).as_deref(), Some("one\n"), "{name}, {to}");
        }
        assert_eq!(tree.at.join("moved").exists(), to == kept, "{to}");
    }
    env.close().await;
}

//! REQ-DAEMON-065, REQ-DAEMON-066: a repository of several workspaces, each with project flows of its
//! own, snapshotted and rewound in one of them.

use super::*;

/// A repository of the workspaces `a` and `b`, with `b/.hmz/told` in both of its commits.
fn shared(tree: &Tree) {
    for name in ["a/x", "b/x", "b/.hmz/told"] {
        tree.puts(name, "one\n");
    }
    tree.commits();
    for name in ["a/x", "b/x", "b/.hmz/told"] {
        tree.puts(name, "two\n");
    }
    tree.commits();
}

/// REQ-DAEMON-065, REQ-DAEMON-066: flows somebody wrote in one workspace since a snapshot of another
/// are in no snapshot, and there after a rewind to it.
#[tokio::test]
async fn req_daemon_065_flows_written_beside_since_a_snapshot_are_there() {
    let tree = Tree::new();
    shared(&tree);
    let env = tree.home.envs.local(&tree.at.join("a")).await.unwrap();
    let kept = env.snapshot(Some("kept")).await.unwrap();
    tree.puts("b/.hmz/flows/mine/flow.py", "mine\n");
    tree.puts("b/loose", "mine\n");
    let later = env.snapshot(Some("later")).await.unwrap();
    let named = tree.names(&["ls-tree", "-rz", "--name-only", &later]);
    assert!(named.contains(&"b/loose".into()), "{named:?}");
    assert!(!named.contains(&"b/.hmz/flows/mine/flow.py".into()));
    let before = tree.holds();
    for to in [&*kept, "HEAD", "HEAD~1", &later] {
        env.rewind(to, false).await.unwrap();
        let name = Path::new("b/.hmz/flows/mine/flow.py");
        assert_eq!(tree.holds().get(name), before.get(name), "{to}");
        assert_eq!(tree.at.join("b/loose").exists(), to == later, "{to}");
    }
    assert!(tree.is_tidy());
    env.close().await;
}

/// REQ-DAEMON-065: one that git tracks is as it was, and the index has that of the commit: changed,
/// staged, removed, and of a commit that has it not.
#[tokio::test]
async fn req_daemon_065_a_tracked_flow_of_another_workspace_is_as_it_was() {
    for splits in [false, true] {
        for (now, stages) in [
            (Some("two\n"), false),
            (Some("mine\n"), false),
            (Some("mine\n"), true),
            (None, false),
            (None, true),
        ] {
            let tree = Tree::new();
            tree.puts("a/x", "none\n");
            tree.commits();
            shared(&tree);
            if splits {
                tree.git(&["config", "core.splitIndex", "true"]);
                tree.git(&["update-index", "--split-index"]);
            }
            match now {
                Some(now) => tree.puts("b/.hmz/told", now),
                None => fs::remove_file(tree.at.join("b/.hmz/told")).unwrap(),
            }
            if stages {
                tree.git(&["add", "-A", "b/.hmz"]);
            }
            let env = tree.home.envs.local(&tree.at.join("a")).await.unwrap();
            for to in ["HEAD~1", "HEAD~1"] {
                let to = tree.git(&["rev-parse", to]);
                env.rewind(to.trim(), false).await.unwrap();
                let what = format!("{now:?}, {stages}, {splits}, {to}");
                assert_eq!(tree.reads("b/.hmz/told").as_deref(), now, "{what}");
                let of_commit = tree.git(&["rev-parse", "HEAD^{tree}"]);
                assert_eq!(tree.git(&["write-tree"]), of_commit, "{what}");
            }
            assert_eq!(tree.reads("a/x").as_deref(), Some("none\n"));
            assert!(!tree.at.join("b/x").exists() && tree.is_tidy());
            env.close().await;
        }
    }
}

/// REQ-DAEMON-066: of a `.hmz/` a snapshot has what the index has, and neither what was made nor what
/// was changed or removed since.
#[tokio::test]
async fn req_daemon_066_a_snapshot_has_of_a_hmz_what_the_index_has() {
    for from in ["", "a", "b", "b/.hmz"] {
        let tree = Tree::new();
        for name in ["a/x", "b/.hmz/changed", "b/.hmz/gone", "b/.hmz/staged"] {
            tree.puts(name, "one\n");
        }
        tree.commits();
        tree.puts("b/.hmz/staged", "two\n");
        tree.puts("deep/er/.hmz/added", "two\n");
        tree.git(&["add", "b/.hmz/staged", "deep/er/.hmz/added"]);
        for name in ["b/.hmz/staged", "b/.hmz/changed", "b/.hmz/new", "a/x"] {
            tree.puts(name, "three\n");
        }
        for name in ["new/.hmz/flows/f", "deep/er/.hmz/new"] {
            tree.puts(name, "three\n");
        }
        fs::remove_file(tree.at.join("b/.hmz/gone")).unwrap();
        fs::create_dir(tree.at.join("d")).unwrap();
        std::os::unix::fs::symlink("../b/.hmz", tree.at.join("d/.hmz")).unwrap();
        let env = tree.home.envs.local(&tree.at.join(from)).await.unwrap();
        let kept = env.snapshot(Some("kept")).await.unwrap();
        env.close().await;
        let named = tree.names(&["ls-tree", "-rz", "--name-only", &kept]);
        let has = named.iter().map(|name| {
            let held = String::from_utf8(tree.has(&kept, name).unwrap()).unwrap();
            (name.to_str().unwrap().to_owned(), held)
        });
        let expected = [
            ("a/x", "three\n"),
            ("b/.hmz/changed", "one\n"),
            ("b/.hmz/gone", "one\n"),
            ("b/.hmz/staged", "two\n"),
            ("d/.hmz", "../b/.hmz"),
            ("deep/er/.hmz/added", "two\n"),
        ]
        .map(|(name, held)| (name.to_owned(), held.to_owned()));
        assert_eq!(has.collect::<Vec<_>>(), expected, "{from:?}");
    }
}

/// REQ-DAEMON-065: wherever one is and whatever is in it; and what is beside it goes, or is put back,
/// but where it is in the way of a file of the commit.
#[tokio::test]
async fn req_daemon_065_a_hmz_is_left_wherever_and_whatever_it_is() {
    for is_busy in [false, true] {
        let afar = Afar::new().await;
        let tree = &afar.tree;
        for name in ["file", "way/x", "was", "a/x"] {
            tree.puts(name, "then\n");
        }
        for name in ["one/.hmz", "two/.hmz/f", "two/.hmz/deep/f", "gone/.hmz/f"] {
            tree.puts(name, "then\n");
        }
        tree.commits();
        tree.git(&["rm", "-qr", "."]);
        tree.puts("a/x", "now\n");
        tree.puts(".gitignore", "*.env\nout/\n");
        tree.commits();
        let names = [
            ".hmz/f",
            "new/.hmz/flows/f",
            "new/er/[1]*?/.hmz/f",
            "-d/ e/.hmz/\u{e9}\"\\",
            "n\nl/.hmz/n\nl",
            "out/.hmz/f",
            "out/x",
            "new/.hmz/my.env",
            "new/.hmz/.hmz/f",
            // Where the commit has a file of that name, or above it, or one within it.
            "one/.hmz/f",
            "file/.hmz/f",
            "was/deep/.hmz/f",
            "two/.hmz/f",
            "way/x/.hmz/f",
        ];
        for name in names {
            tree.puts(name, "mine\n");
        }
        for name in [
            "new/x",
            "new/er/x",
            "-d/x",
            "file/x",
            "was/deep/x",
            "n\nl/x",
        ] {
            tree.puts(name, "mine\n");
        }
        // One with a repository in it, and one that is a link to a directory.
        fs::create_dir_all(tree.at.join("new/.hmz/clone")).unwrap();
        asks(&tree.at.join("new/.hmz/clone"), &["init", "-q"]);
        tree.puts("new/.hmz/clone/x", "mine\n");
        fs::create_dir(tree.at.join("led")).unwrap();
        std::os::unix::fs::symlink("../new", tree.at.join("led/.hmz")).unwrap();
        // One with no file in it, one with a pipe alone, and one nobody may write in.
        fs::create_dir_all(tree.at.join("empty/.hmz/flows")).unwrap();
        fs::create_dir_all(tree.at.join("odd/.hmz")).unwrap();
        let mode = nix::sys::stat::Mode::S_IRWXU;
        nix::unistd::mkfifo(&tree.at.join("odd/.hmz/pipe"), mode).unwrap();
        tree.puts("shut/.hmz/f", "mine\n");
        let shut = tree.at.join("shut/.hmz");
        fs::set_permissions(&shut, fs::Permissions::from_mode(0o500)).unwrap();
        // A repository of its own that is no submodule goes with all it has.
        tree.puts("loose/deep/.hmz/f", "mine\n");
        for args in [
            &["init", "-q"][..],
            &["add", "."],
            &["commit", "-qm", "one"],
        ] {
            asks(&tree.at.join("loose/deep"), args);
        }
        if is_busy && !afar.has_busybox() {
            return;
        }

        let env = afar.env.subdir("a").await.unwrap();
        let kept = env.snapshot(Some("kept")).await.unwrap();
        let before = tree.holds();
        for to in ["HEAD~1", &*kept] {
            env.rewind(to, false).await.unwrap();
            let after = tree.holds();
            for name in names {
                let name = Path::new(name);
                assert_eq!(
                    after.get(name),
                    before.get(name),
                    "{name:?}, {to}, {is_busy}"
                );
                assert!(after.contains_key(name), "{name:?}");
            }
            for name in ["new/.hmz/clone/x", "shut/.hmz/f"] {
                assert_eq!(tree.reads(name).as_deref(), Some("mine\n"), "{name}, {to}");
            }
            assert!(tree.at.join("new/.hmz/clone/.git").exists());
            assert!(tree.at.join("led/.hmz").is_symlink(), "{to}");
            assert!(tree.at.join("empty/.hmz/flows").is_dir(), "{to}");
            assert!(tree.at.join("odd/.hmz/pipe").exists(), "{to}");
            let mode = fs::metadata(&shut).unwrap().permissions().mode();
            assert_eq!(mode & 0o777, 0o500, "{to}");
            assert!(!tree.at.join("loose/deep/.hmz").exists(), "{to}");
            let is_then = to == "HEAD~1";
            for name in [
                "new/x",
                "new/er/x",
                "-d/x",
                "file/x",
                "was/deep/x",
                "n\nl/x",
            ] {
                assert_eq!(tree.at.join(name).exists(), !is_then, "{name:?}, {to}");
            }
            let a = if is_then { "then\n" } else { "now\n" };
            assert_eq!(tree.reads("a/x").as_deref(), Some(a));
            // Of a `.hmz/` that is not there nothing is written.
            for name in ["gone", "two/.hmz/deep"] {
                assert!(!tree.at.join(name).exists(), "{name}, {to}");
            }
        }
        assert!(tree.is_tidy());
        fs::set_permissions(&shut, fs::Permissions::from_mode(0o700)).unwrap();
        env.close().await;
        afar.env.close().await;
    }
}

/// REQ-DAEMON-065, REQ-DAEMON-066: any spelling of the name is that name where a disk takes them for
/// one, wherever it is, and files as others are elsewhere.
#[tokio::test]
async fn req_daemon_065_a_hmz_of_another_workspace_is_left_by_any_spelling_that_is_the_same() {
    for folds in [true, false] {
        let tree = Tree::new();
        tree.puts("a/x", "one\n");
        if !folds && tree.at.join("A").exists() {
            return;
        }
        tree.git(&["config", "core.ignorecase", &folds.to_string()]);
        tree.commits();
        tree.puts("b/.HMZ/told", "one\n");
        tree.commits();
        for name in ["b/.HMZ/told", "b/.HMZ/new", "c/d/.Hmz/new", "e/.hmz/new"] {
            tree.puts(name, "mine\n");
        }
        let env = tree.home.envs.local(&tree.at.join("a")).await.unwrap();
        let kept = env.snapshot(Some("kept")).await.unwrap();
        let named = tree.names(&["ls-tree", "-rz", "--name-only", &kept]);
        for name in ["b/.HMZ/new", "c/d/.Hmz/new"] {
            assert_eq!(named.contains(&name.into()), !folds, "{name}");
        }
        let told = tree.has(&kept, Path::new("b/.HMZ/told"));
        let held = if folds { "one\n" } else { "mine\n" };
        assert_eq!(told, Some(held.into()));
        env.rewind("HEAD~1", false).await.unwrap();
        for name in ["b/.HMZ/told", "b/.HMZ/new", "c/d/.Hmz/new"] {
            assert_eq!(tree.at.join(name).exists(), folds, "{name}");
        }
        assert_eq!(tree.reads("e/.hmz/new").as_deref(), Some("mine\n"));
        assert!(tree.is_tidy());
        env.close().await;
    }
}

/// REQ-DAEMON-065: of one that a sparse checkout leaves out git says no more after a rewind than it
/// did, and of one it has that is gone it says so still.
#[tokio::test]
async fn req_daemon_065_a_hmz_a_sparse_checkout_leaves_out_is_left_out_after_a_rewind() {
    for way in [
        &["--cone", "a"][..],
        &["--cone", "--sparse-index", "a"],
        &["--no-cone", "/a/"],
    ] {
        let tree = Tree::new();
        let names = ["a/.hmz/told", "b/.hmz/told", "b/.hmz/\u{e9} \"q\"", "b/x"];
        for name in names.iter().chain(&["a/x", "b/.hmz/older", "c/.hmz/older"]) {
            tree.puts(name, "one\n");
        }
        tree.commits();
        tree.git(&["rm", "-q", "b/.hmz/older", "c/.hmz/older"]);
        for name in names.iter().chain(&["a/x"]) {
            tree.puts(name, "two\n");
        }
        tree.commits();
        tree.git(&[&["sparse-checkout", "set"], way].concat());
        assert!(!tree.at.join("b").exists());
        fs::remove_file(tree.at.join("a/.hmz/told")).unwrap();
        let said = tree.git(&["status", "--porcelain"]);
        assert_eq!(said, " D a/.hmz/told\n");
        let env = tree.home.envs.local(&tree.at.join("a")).await.unwrap();
        for to in ["HEAD", "HEAD~1", "HEAD"] {
            let of_commit = tree.git(&["rev-parse", &format!("{to}^{{tree}}")]);
            env.rewind(to, false).await.unwrap();
            assert_eq!(tree.git(&["status", "--porcelain"]), said, "{way:?}, {to}");
            assert_eq!(tree.git(&["write-tree"]), of_commit, "{way:?}, {to}");
            assert!(!tree.at.join("b").exists(), "{way:?}, {to}");
        }
        // One that is there all the same is as it was.
        tree.puts("b/.hmz/told", "mine\n");
        env.rewind("HEAD", false).await.unwrap();
        assert_eq!(tree.reads("b/.hmz/told").as_deref(), Some("mine\n"));
        assert!(!tree.at.join("b/x").exists() && tree.is_tidy());
        env.close().await;
    }
}

/// REQ-DAEMON-034, REQ-DAEMON-065: a file of the name is no directory, nor is a link that leads to
/// none: it is recorded, put back and removed as any other, but at the top and in the workspace.
#[tokio::test]
async fn req_daemon_065_a_file_named_hmz_is_a_file_as_others_are_below_the_top() {
    let links = |tree: &Tree, name: &str, to: &str| {
        let _ = fs::remove_file(tree.at.join(name));
        std::os::unix::fs::symlink(to, tree.at.join(name)).unwrap();
    };
    let leads = |tree: &Tree, name: &str| fs::read_link(tree.at.join(name)).ok();
    for from in ["", "a"] {
        let tree = Tree::new();
        let own = Path::new(from).join(".hmz");
        let own = own.to_str().unwrap();
        for name in ["a/x", "b/.hmz", "gone/.hmz", ".hmz", own, "c/x"] {
            tree.puts(name, "one\n");
        }
        links(&tree, "c/.hmz", "x");
        tree.commits();
        for name in ["b/.hmz", ".hmz", own, "new/.hmz"] {
            tree.puts(name, "two\n");
        }
        fs::remove_file(tree.at.join("gone/.hmz")).unwrap();
        links(&tree, "c/.hmz", "nowhere");
        fs::create_dir(tree.at.join("d")).unwrap();
        links(&tree, "d/.hmz", "nowhere");

        let env = tree.home.envs.local(&tree.at.join(from)).await.unwrap();
        let kept = env.snapshot(Some("kept")).await.unwrap();
        let has = |name: &str| {
            let said = tree.has(&kept, Path::new(name))?;
            Some(String::from_utf8(said).unwrap())
        };
        for (name, held) in [
            ("b/.hmz", Some("two\n")),
            ("new/.hmz", Some("two\n")),
            ("gone/.hmz", None),
            ("c/.hmz", Some("nowhere")),
            ("d/.hmz", Some("nowhere")),
            (".hmz", Some("one\n")),
            (own, Some("one\n")),
        ] {
            assert_eq!(has(name).as_deref(), held, "{name}, {from:?}");
        }
        for name in [".hmz", own] {
            tree.puts(name, "mine\n");
        }
        for (to, is_kept) in [("HEAD", false), (&*kept, true), ("HEAD", false)] {
            env.rewind(to, false).await.unwrap();
            let b = if is_kept { "two\n" } else { "one\n" };
            assert_eq!(tree.reads("b/.hmz").as_deref(), Some(b), "{from:?}");
            let new = is_kept.then_some("two\n");
            assert_eq!(tree.reads("new/.hmz").as_deref(), new, "{from:?}");
            let gone = (!is_kept).then_some("one\n");
            assert_eq!(tree.reads("gone/.hmz").as_deref(), gone, "{from:?}");
            let c = if is_kept { "nowhere" } else { "x" };
            assert_eq!(leads(&tree, "c/.hmz"), Some(c.into()), "{from:?}");
            let d = is_kept.then(|| "nowhere".into());
            assert_eq!(leads(&tree, "d/.hmz"), d, "{from:?}");
            for name in [".hmz", own] {
                assert_eq!(
                    tree.reads(name).as_deref(),
                    Some("mine\n"),
                    "{name}, {from:?}"
                );
            }
            let of_commit = tree.git(&["rev-parse", "HEAD^{tree}"]);
            assert_eq!(tree.git(&["write-tree"]), of_commit);
        }
        assert!(tree.is_tidy());
        env.close().await;
    }
}

/// REQ-DAEMON-034, REQ-DAEMON-065: a rewind leaves a link of the name that leads to a directory as it
/// leads, one that git tracks too; a snapshot has it as any other link.
#[tokio::test]
async fn req_daemon_065_a_link_to_a_directory_named_hmz_is_left() {
    let tree = Tree::new();
    let links = |name: &str, to: &str| {
        let _ = fs::remove_file(tree.at.join(name));
        fs::create_dir_all(tree.at.join(name).parent().unwrap()).unwrap();
        std::os::unix::fs::symlink(to, tree.at.join(name)).unwrap();
    };
    let leads = |name: &str| fs::read_link(tree.at.join(name)).ok();
    for name in ["a/x", "flows/one/f", "flows/two/f"] {
        tree.puts(name, "one\n");
    }
    tree.commits();
    links("b/.hmz", "../flows/one");
    links("c/.hmz", "../flows/one");
    tree.commits();
    links("b/.hmz", "../flows/two");
    links("new/.hmz", "../flows/two");
    let env = tree.home.envs.local(&tree.at.join("a")).await.unwrap();
    let kept = env.snapshot(Some("kept")).await.unwrap();
    let has = |name: &str| tree.has(&kept, Path::new(name));
    assert_eq!(has("b/.hmz"), Some("../flows/two".into()));
    assert_eq!(has("new/.hmz"), Some("../flows/two".into()));
    for to in ["HEAD", "HEAD~1", &kept] {
        env.rewind(to, false).await.unwrap();
        for (name, to) in [("b", "two"), ("c", "one"), ("new", "two")] {
            let led = Some(format!("../flows/{to}").into());
            assert_eq!(leads(&format!("{name}/.hmz")), led, "{name}");
        }
        for name in ["flows/one/f", "flows/two/f"] {
            assert_eq!(tree.reads(name).as_deref(), Some("one\n"), "{name}");
        }
    }
    assert!(tree.is_tidy());
    env.close().await;
}

/// REQ-DAEMON-065, REQ-DAEMON-066: where the commit has a file of the name and there is a directory
/// now, that is left, and the file is not put there; and where it is the other way round, the file goes
/// as any other, and nothing of the directory is written.
#[tokio::test]
async fn req_daemon_065_a_directory_named_hmz_is_not_written_over_by_a_file() {
    for stages in [false, true] {
        let tree = Tree::new();
        for name in ["a/x", "file/.hmz", "void/.hmz", "dir/.hmz/f"] {
            tree.puts(name, "one\n");
        }
        tree.commits();
        for name in ["file/.hmz/f", "file/x"] {
            tree.puts(name, "mine\n");
        }
        fs::remove_file(tree.at.join("void/.hmz")).unwrap();
        fs::create_dir(tree.at.join("void/.hmz")).unwrap();
        fs::remove_dir_all(tree.at.join("dir/.hmz")).unwrap();
        tree.puts("dir/.hmz", "mine\n");
        let names = ["file/.hmz", "file/.hmz/f", "dir/.hmz", "dir/.hmz/f"];
        if stages {
            tree.git(&["add", "-A"]);
        }
        let env = tree.home.envs.local(&tree.at.join("a")).await.unwrap();
        let kept = env.snapshot(Some("kept")).await.unwrap();
        let has = names.map(|name| {
            let said = tree.has(&kept, Path::new(name));
            said.map(|said| String::from_utf8(said).unwrap())
        });
        let expected = if stages {
            [None, Some("mine\n"), Some("mine\n"), None]
        } else {
            // Of a directory nothing is recorded that the index has not, and a file is.
            [Some("one\n"), None, Some("mine\n"), None]
        };
        assert_eq!(has.each_ref().map(Option::as_deref), expected, "{stages}");
        for (to, dir) in [
            (&*kept, Some("mine\n")),
            ("HEAD", None),
            (&kept, Some("mine\n")),
        ] {
            env.rewind(to, false).await.unwrap();
            assert_eq!(tree.reads("file/.hmz/f").as_deref(), Some("mine\n"), "{to}");
            assert!(tree.at.join("void/.hmz").is_dir(), "{to}");
            assert_eq!(tree.reads("dir/.hmz").as_deref(), dir, "{to}, {stages}");
            assert!(!tree.at.join("dir/.hmz/f").exists(), "{to}");
            assert_eq!(tree.at.join("file/x").exists(), to != "HEAD", "{to}");
            let staged = if to == "HEAD" {
                "HEAD"
            } else {
                &*format!("{to}^2")
            };
            let of_commit = tree.git(&["rev-parse", &format!("{staged}^{{tree}}")]);
            assert_eq!(tree.git(&["write-tree"]), of_commit, "{to}, {stages}");
        }
        assert!(tree.is_tidy());
        env.close().await;
    }
}

/// REQ-DAEMON-065: one in a directory that git does not track, of one that it does, goes with that.
#[tokio::test]
async fn req_daemon_065_a_hmz_in_another_is_left_with_it() {
    let tree = Tree::new();
    let tracked = ["a/x", ".hmz/f", "b/.hmz/f"];
    let new = [".hmz/sub/.hmz/f", "b/.hmz/sub/.hmz/f", "b/.hmz/sub/x"];
    for name in tracked {
        tree.puts(name, "one\n");
    }
    tree.commits();
    for name in tracked.iter().chain(&new) {
        tree.puts(name, "mine\n");
    }
    let env = tree.home.envs.local(&tree.at.join("a")).await.unwrap();
    env.rewind("HEAD", false).await.unwrap();
    assert_eq!(tree.reads("a/x").as_deref(), Some("one\n"));
    for name in tracked[1..].iter().chain(&new) {
        assert_eq!(tree.reads(name).as_deref(), Some("mine\n"), "{name}");
    }
    env.close().await;
}

/// REQ-DAEMON-066: of one that git tracks, a snapshot has what the index has where a file is now that
/// is left alone, and a link where that is.
#[tokio::test]
async fn req_daemon_066_a_snapshot_has_what_was_tracked_where_a_file_is_now() {
    let tree = Tree::new();
    let tracked = [".hmz/f", "a/.hmz/f", "b/.hmz/f", "b/.hmz/in/.hmz/f"];
    for name in tracked.iter().chain(&["a/x", "led/x"]) {
        tree.puts(name, "one\n");
    }
    tree.commits();
    for (name, to) in [(".hmz", "led"), ("b/.hmz", "../led")] {
        fs::remove_dir_all(tree.at.join(name)).unwrap();
        std::os::unix::fs::symlink(to, tree.at.join(name)).unwrap();
    }
    tree.puts("a/.hmz", "mine\n");
    let env = tree.home.envs.local(&tree.at.join("a")).await.unwrap();
    let kept = env.snapshot(Some("kept")).await.unwrap();
    let names = tree.names(&["ls-tree", "-rz", "--name-only", &kept]);
    let names: Vec<_> = names.iter().map(|one| one.to_str().unwrap()).collect();
    assert_eq!(names, [".hmz", "a/.hmz/f", "a/x", "b/.hmz", "led/x"]);
    env.close().await;
}

/// REQ-DAEMON-034, REQ-DAEMON-066: a link where a directory was that had one is a file as others
/// are, whatever is in the directory it leads to: a snapshot has it, and a rewind to that leaves it.
#[tokio::test]
async fn req_daemon_066_a_link_above_a_hmz_is_recorded_and_left() {
    for is_link in [false, true] {
        let tree = Tree::new();
        for name in ["a/x", "b/x", "shared/x"] {
            tree.puts(name, "one\n");
        }
        if is_link {
            std::os::unix::fs::symlink("../shared", tree.at.join("b/.hmz")).unwrap();
        } else {
            tree.puts("b/.hmz/f", "one\n");
        }
        tree.commits();
        tree.puts("shared/.hmz/f", "mine\n");
        fs::remove_dir_all(tree.at.join("b")).unwrap();
        std::os::unix::fs::symlink("shared", tree.at.join("b")).unwrap();

        let env = tree.home.envs.local(&tree.at.join("a")).await.unwrap();
        let kept = env.snapshot(Some("kept")).await.unwrap();
        let has = tree.names(&["ls-tree", "-rz", "--name-only", &kept]);
        assert_eq!(has, ["a/x", "b", "shared/x"].map(PathBuf::from));
        assert_eq!(tree.has(&kept, Path::new("b")), Some("shared".into()));
        // The commit's own link leads to a directory, and holds the one it is in from then on.
        let ways = [&*kept, "HEAD", &kept];
        for to in &ways[..if is_link { 2 } else { 3 }] {
            let to = *to;
            env.rewind(to, false).await.unwrap();
            let led = (to == kept).then(|| PathBuf::from("shared"));
            assert_eq!(
                fs::read_link(tree.at.join("b")).ok(),
                led,
                "{to}, {is_link}"
            );
            assert_eq!(tree.reads("shared/.hmz/f").as_deref(), Some("mine\n"));
        }
        assert!(tree.is_tidy());
        env.close().await;
    }
}

/// REQ-DAEMON-066: a file that git was only told is to come is not in its index yet.
#[tokio::test]
async fn req_daemon_066_a_snapshot_has_nothing_of_a_file_only_marked_to_come() {
    let tree = Tree::new();
    tree.puts("a/x", "one\n");
    tree.puts("b/.hmz/f", "one\n");
    tree.commits();
    for name in ["b/.hmz/new", "c/.hmz/new", ".hmz"] {
        tree.puts(name, "mine\n");
        tree.git(&["add", "-N", name]);
    }
    let env = tree.home.envs.local(&tree.at.join("a")).await.unwrap();
    let kept = env.snapshot(Some("kept")).await.unwrap();
    let has = tree.names(&["ls-tree", "-rz", "--name-only", &kept]);
    assert_eq!(has, ["a/x", "b/.hmz/f"].map(PathBuf::from));
    env.close().await;
}

/// REQ-DAEMON-034: a rewind away takes the directory a link of the name leads to, and the one back to
/// the snapshot brings both, as they were.
#[tokio::test]
async fn req_daemon_034_a_link_named_hmz_is_there_after_a_rewind_away_and_back() {
    let tree = Tree::new();
    let links = |name: &str, to: &str| {
        let _ = fs::remove_file(tree.at.join(name));
        std::os::unix::fs::symlink(to, tree.at.join(name)).unwrap();
    };
    for name in ["a/x", "b/x", "c/x", "one/f"] {
        tree.puts(name, "one\n");
    }
    links("c/.hmz", "../one");
    tree.commits();
    tree.puts("flows/f", "mine\n");
    tree.puts("two/f", "mine\n");
    links("b/.hmz", "../flows");
    links("c/.hmz", "../two");

    let env = tree.home.envs.local(&tree.at.join("a")).await.unwrap();
    let kept = env.snapshot(Some("kept")).await.unwrap();
    for to in ["HEAD", &kept, "HEAD", &kept] {
        env.rewind(to, false).await.unwrap();
        for (name, led) in [("b/.hmz", "../flows"), ("c/.hmz", "../two")] {
            let leads = fs::read_link(tree.at.join(name)).ok();
            assert_eq!(leads, Some(led.into()), "{name}, {to}");
        }
        let mine = (to == kept).then_some("mine\n");
        for name in ["flows/f", "two/f", "b/.hmz/f", "c/.hmz/f"] {
            assert_eq!(tree.reads(name).as_deref(), mine, "{name}, {to}");
        }
    }
    assert!(tree.is_tidy());
    env.close().await;
}

/// REQ-DAEMON-034: a link of the name that a snapshot has is brought back at the top and in the
/// workspace too, where nothing is there now or a link that leads to no directory. One that leads to
/// a directory is left, and so is one the commit has nothing for.
#[tokio::test]
async fn req_daemon_034_a_link_named_hmz_is_brought_back_at_the_top_and_in_the_workspace() {
    for (from, name) in [
        ("", ".hmz"),
        ("a", ".hmz"),
        ("a", "a/.hmz"),
        ("a/in", "a/in/.hmz"),
    ] {
        for is_tracked in [false, true] {
            for now in [None, Some("gone"), Some("a/x"), Some("two")] {
                let tree = Tree::new();
                for name in ["a/x", "a/in/x", "one/f", "two/f"] {
                    tree.puts(name, "one\n");
                }
                tree.commits();
                let at = tree.at.join(name);
                std::os::unix::fs::symlink(tree.at.join("one"), &at).unwrap();
                if is_tracked {
                    tree.commits();
                }
                let env = tree.home.envs.local(&tree.at.join(from)).await.unwrap();
                let kept = env.snapshot(Some("kept")).await.unwrap();
                fs::remove_file(&at).unwrap();
                if let Some(to) = now {
                    std::os::unix::fs::symlink(tree.at.join(to), &at).unwrap();
                }
                env.rewind(&kept, false).await.unwrap();
                let led = if now == Some("two") { "two" } else { "one" };
                let leads = fs::read_link(&at).ok();
                let said = format!("{name}, {is_tracked}, {now:?}");
                assert_eq!(leads, Some(tree.at.join(led)), "{said}");
                let status = tree.git(&["status", "--porcelain"]);
                let expected = match (is_tracked, led) {
                    (false, _) => format!("?? {name}"),
                    (true, "one") => String::new(),
                    (true, _) => format!("M {name}"),
                };
                assert_eq!(status.trim(), expected, "{said}");

                // What the commit has no link for is left, wherever it leads.
                fs::remove_file(&at).unwrap();
                std::os::unix::fs::symlink("gone", &at).unwrap();
                let before = if is_tracked { "HEAD~1" } else { "HEAD" };
                env.rewind(before, false).await.unwrap();
                assert_eq!(fs::read_link(&at).ok(), Some("gone".into()), "{said}");
                // Nor is one put where a file is, or a directory.
                fs::remove_file(&at).unwrap();
                tree.puts(name, "mine\n");
                env.rewind(&kept, false).await.unwrap();
                assert_eq!(tree.reads(name).as_deref(), Some("mine\n"), "{said}");
                fs::remove_file(&at).unwrap();
                fs::create_dir(&at).unwrap();
                env.rewind(&kept, false).await.unwrap();
                assert!(at.is_dir() && !at.is_symlink(), "{said}");
                assert!(tree.is_tidy());
                env.close().await;
            }
        }
    }
}

/// REQ-DAEMON-034, REQ-DAEMON-065: a link of the name that led to a directory as a rewind began is
/// left by the next one too, where that one was killed once the directory was gone.
#[tokio::test]
async fn req_daemon_034_a_link_named_hmz_is_left_after_a_rewind_was_cut_off() {
    for name in [".hmz", "a/.hmz", "c/.hmz"] {
        for is_ignored in [false, true] {
            let tree = Tree::new();
            for name in ["a/x", "c/x", "one/f"] {
                tree.puts(name, "one\n");
            }
            if is_ignored {
                tree.puts(".gitignore", "*.log\n");
                tree.puts("x.log", "mine\n");
            }
            let at = tree.at.join(name);
            std::os::unix::fs::symlink(tree.at.join("one"), &at).unwrap();
            tree.commits();
            fs::remove_file(&at).unwrap();
            std::os::unix::fs::symlink(tree.at.join("two"), &at).unwrap();
            // Git removes this one, and then writes that one.
            tree.puts("two/f", "mine\n");
            tree.git(&["add", "two/f"]);
            tree.puts("a/x", "two\n");
            let cuts = tree.at.join(".git/cuts");
            fs::write(&cuts, "").unwrap();
            let smudge = format!("if rm '{}' 2>&-; then kill -9 0; fi; cat", cuts.display());
            tree.git(&["config", "filter.cuts.smudge", &smudge]);
            fs::create_dir_all(tree.at.join(".git/info")).unwrap();
            fs::write(tree.at.join(".git/info/attributes"), "a/x filter=cuts\n").unwrap();

            let env = tree.home.envs.local(&tree.at.join("a")).await.unwrap();
            env.rewind("HEAD", false).await.unwrap_err();
            assert!(!cuts.exists() && !tree.at.join("two").exists());
            env.rewind("HEAD", false).await.unwrap();
            assert_eq!(fs::read_link(&at).ok(), Some(tree.at.join("two")), "{name}");
            assert_eq!(tree.reads("a/x").as_deref(), Some("one\n"), "{name}");
            assert!(tree.is_tidy());
            env.close().await;
        }
    }
}

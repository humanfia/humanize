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
        for name in ["new/.hmz/flows/f", "deep/er/.hmz/new", "c/.hmz"] {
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
        // One with a repository in it, one that is a file, and one that is a link.
        fs::create_dir_all(tree.at.join("new/.hmz/clone")).unwrap();
        asks(&tree.at.join("new/.hmz/clone"), &["init", "-q"]);
        tree.puts("new/.hmz/clone/x", "mine\n");
        tree.puts("plain/.hmz", "mine\n");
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
            for name in ["new/.hmz/clone/x", "plain/.hmz", "shut/.hmz/f"] {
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

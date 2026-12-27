//! Partial clones, snapshotted and rewound: with nothing fetched from the server they name, but for
//! a flow that asks.

use std::fs;

use hmz_daemon::seam::reach::Envs;

use crate::common::partial::{Partial, older};
use crate::far::there;
use crate::home::Home;

/// REQ-DAEMON-060: as a client asks for it.
#[tokio::test]
async fn nothing_is_fetched_to_rewind_a_partial_clone() {
    let home = Home::new("");
    let work = home.work();
    fs::remove_dir(&work).unwrap();
    let beside = work.with_file_name("beside");
    let clone = Partial::new(&work, &beside);
    let env = home.envs.local(&work).await.unwrap();

    // What it holds is rewound to, as in any repository.
    fs::write(work.join("a"), "mine\n").unwrap();
    fs::write(work.join("new"), "new\n").unwrap();
    let kept = env.snapshot(Some("kept")).await.unwrap();
    fs::write(work.join("a"), "later\n").unwrap();
    env.rewind(&kept, false).await.unwrap();
    assert_eq!(clone.reads("a"), "mine\n");
    env.rewind("HEAD", false).await.unwrap();
    assert!(!work.join("new").exists());

    // What it left out is said, and nothing is touched.
    fs::write(work.join("a"), "mine\n").unwrap();
    fs::write(work.join("new"), "new\n").unwrap();
    let before = (
        clone.git(&["status", "--porcelain"]),
        clone.git(&["rev-parse", "HEAD"]),
    );
    let first = &clone.first;
    let why = env.rewind(first, false).await.unwrap_err();
    assert_eq!(why.kind, "RewindError");
    let expected = format!(
        "could not rewind {}: this partial clone is without what a, b were at {first}, and \
         nothing is fetched for a rewind: `git diff {first}`, run there, fetches it",
        work.display()
    );
    assert_eq!(why.to_string(), expected);
    let after = (
        clone.git(&["status", "--porcelain"]),
        clone.git(&["rev-parse", "HEAD"]),
    );
    assert_eq!(before, after);
    assert_eq!(
        (clone.reads("a"), clone.reads("new")),
        ("mine\n".into(), "new\n".into())
    );
    assert_eq!(clone.left_out(), 3);
    assert!(!clone.is_asked());

    // Fetched by whoever is there, it is rewound to.
    clone.git(&["diff", first]);
    assert!(clone.is_asked());
    env.rewind(first, false).await.unwrap();
    assert_eq!(clone.reads("a").lines().count(), 100);
    assert!(work.join("b").exists() && !work.join("c").exists());
    env.close().await;
}

/// Whoever can write in a repository can name in it what is not there, and what it is fetched by.
#[tokio::test]
async fn nothing_is_fetched_to_snapshot_a_partial_clone_or_list_its_snapshots() {
    let home = Home::new("");
    let work = home.work();
    fs::remove_dir(&work).unwrap();
    let clone = Partial::new(&work, &work.with_file_name("beside"));
    let env = home.envs.local(&work).await.unwrap();
    let absent = "1".repeat(40);

    let kept = work.join(".git/refs/hmz/snapshots");
    fs::create_dir_all(&kept).unwrap();
    fs::write(kept.join("gone"), format!("{absent}\n")).unwrap();
    env.snapshots().await.unwrap_err();
    assert!(!clone.is_asked(), "it was asked for a list");
    fs::remove_file(kept.join("gone")).unwrap();

    fs::write(work.join(".git/refs/heads/main"), format!("{absent}\n")).unwrap();
    let _ = env.snapshot(Some("kept")).await;
    assert!(!clone.is_asked(), "it was asked for a snapshot");
    env.close().await;
}

/// REQ-DAEMON-061: a flow's own rewind gets what it needs, as every flow has had it.
#[tokio::test]
async fn req_daemon_061_a_flow_rewinds_a_partial_clone_to_what_it_left_out() {
    let home = Home::new("");
    let work = home.work();
    fs::remove_dir(&work).unwrap();
    let clone = Partial::new(&work, &work.with_file_name("beside"));
    let env = home.envs.local(&work).await.unwrap();
    env.rewind(&clone.first, true).await.unwrap();
    assert!(clone.is_asked());
    assert_eq!(clone.reads("a").lines().count(), 100);
    assert!(work.join("b").exists() && !work.join("c").exists());
    assert_eq!(clone.git(&["rev-parse", "HEAD"]).trim(), clone.first);
    env.close().await;
}

/// REQ-DAEMON-061: and so does a worktree a flow derives, of whichever commit.
#[tokio::test]
async fn req_daemon_061_a_flow_derives_a_worktree_of_what_a_partial_clone_left_out() {
    let home = Home::new("");
    let work = home.work();
    fs::remove_dir(&work).unwrap();
    let clone = Partial::new(&work, &work.with_file_name("beside"));
    let env = home.envs.local(&work).await.unwrap();
    let tree = env
        .worktree(Some(&clone.first), Some("../tree"))
        .await
        .unwrap();
    assert!(clone.is_asked());
    let at = work.with_file_name("tree");
    let a = fs::read_to_string(at.join("a")).unwrap();
    assert_eq!(a.lines().count(), 100);
    assert!(at.join("b").exists() && !at.join("c").exists());
    assert_eq!(clone.reads("a").lines().count(), 102);
    tree.close().await;
    env.close().await;
}

/// Files a sparse checkout keeps out of the way are not needed to rewind the others, whether git says
/// which those are or is too old to; and those it keeps are.
#[tokio::test(flavor = "multi_thread")]
async fn a_rewind_needs_nothing_a_sparse_checkout_leaves_out() {
    for is_older in [false, true] {
        let there = there("b").await;
        let work = there.home.work();
        let beside = work.with_file_name("beside");
        fs::remove_dir(&work).unwrap();
        let clone = Partial::new(&work, &beside);
        if is_older {
            let tools = beside.join("tools");
            older(&tools);
            let path = format!("{}:{}", tools.display(), std::env::var("PATH").unwrap());
            *there.double.path.lock().unwrap() = Some(path);
        }
        clone.git(&["sparse-checkout", "set", "--no-cone", "/c"]);
        let env = &there.env;
        let two = clone.git(&["rev-parse", "HEAD~1"]).trim().to_owned();
        fs::write(work.join("c"), "mine\n").unwrap();
        let kept = env.snapshot(Some("kept")).await.unwrap();
        env.rewind(&two, false).await.unwrap();
        assert_eq!(clone.reads("c").lines().count(), 201);
        env.rewind(&kept, false).await.unwrap();
        assert_eq!(clone.reads("c"), "mine\n");
        assert!(!work.join("a").exists());

        clone.git(&["sparse-checkout", "set", "--no-cone", "/b", "/c"]);
        let why = env.rewind(&clone.first, false).await.unwrap_err();
        let why = why.to_string();
        assert!(why.contains("is without what b were at"), "{why}");
        assert_eq!((clone.left_out(), clone.is_asked()), (3, false));
        env.close().await;
    }
}

/// Nor anything outside the directories of one that is of whole ones, be they in others.
#[tokio::test]
async fn a_rewind_needs_nothing_outside_the_directories_of_a_sparse_checkout() {
    for is_older in [false, true] {
        let there = there("b").await;
        let work = there.home.work();
        let beside = work.with_file_name("beside");
        fs::remove_dir(&work).unwrap();
        let clone = Partial::new(&work, &beside);
        if is_older {
            let tools = beside.join("tools");
            older(&tools);
            let path = format!("{}:{}", tools.display(), std::env::var("PATH").unwrap());
            *there.double.path.lock().unwrap() = Some(path);
        }
        // What the clone was made without is in the way of none of this.
        let names = ["d/x", "d/\u{e9}/y", "d/\u{e9}/deep/y", "d/c/x", "e/x"];
        for said in ["one\n", "two\n"] {
            for name in names {
                fs::create_dir_all(work.join(name).parent().unwrap()).unwrap();
                fs::write(work.join(name), format!("{name} {said}")).unwrap();
            }
            clone.git(&["add", "."]);
            clone.git(&["commit", "-qm", said]);
        }
        let to = clone.git(&["rev-parse", "HEAD~1"]).trim().to_owned();
        let lacks = |name: &str| {
            let gone = clone.git(&["rev-parse", &format!("{to}:{name}")]);
            let (dir, file) = gone.trim().split_at(2);
            fs::remove_file(work.join(".git/objects").join(dir).join(file)).unwrap();
        };
        lacks("d/c/x");
        lacks("e/x");
        for (directory, lacked) in [("e", "e/x"), ("d", "d/c/x"), ("d/c", "d/c/x")] {
            clone.git(&["sparse-checkout", "set", "--cone", directory]);
            let why = there.env.rewind(&to, false).await.unwrap_err().to_string();
            assert!(
                why.contains(&format!("is without what {lacked} were at")),
                "{why}"
            );
        }
        clone.git(&["sparse-checkout", "set", "--cone", "d/\u{e9}"]);
        there.env.rewind(&to, false).await.unwrap();
        for name in &names[..3] {
            assert_eq!(clone.reads(name), format!("{name} one\n"));
        }
        assert!(!work.join("d/c").exists() && !clone.is_asked());
        there.env.close().await;
    }
}

/// An index of files that are not here is kept as it is.
#[tokio::test]
async fn an_index_a_partial_clone_cannot_fill_is_kept() {
    let home = Home::new("");
    let work = home.work();
    fs::remove_dir(&work).unwrap();
    let clone = Partial::new(&work, &work.with_file_name("beside"));
    clone.git(&["read-tree", &clone.first]);
    let staged = clone.git(&["ls-files", "-s"]);
    let env = home.envs.local(&work).await.unwrap();
    let kept = env.snapshot(Some("kept")).await.unwrap();
    clone.git(&["read-tree", "HEAD"]);
    env.rewind(&kept, false).await.unwrap();
    assert_eq!(clone.git(&["ls-files", "-s"]), staged);
    assert_eq!((clone.left_out(), clone.is_asked()), (3, false));
    env.close().await;
}

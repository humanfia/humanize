//! Repositories whose configuration names programs: git, run as Humanize is and outside every
//! fence, starts none of them.

use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};

use hmz_daemon::seam::reach::Envs;

use crate::home::Home;

fn git(at: &Path, args: &[&str]) {
    let said = std::process::Command::new("git")
        .args(["-c", "user.name=a", "-c", "user.email=a@b"])
        .args(args)
        .current_dir(at)
        .output()
        .unwrap();
    assert!(said.status.success(), "{args:?}: {said:?}");
}

fn repository(at: &Path) {
    fs::create_dir_all(at).unwrap();
    git(at, &["init", "-q", "-b", "main"]);
    fs::write(at.join("a"), "one\n").unwrap();
    git(at, &["add", "a"]);
    git(at, &["commit", "-qm", "one"]);
}

/// Has a repository name a program for whatever git may start of its own, and gives where one that
/// was started leaves its name.
fn turns(repository: &Path, beside: &Path) -> PathBuf {
    let (hooks, mark) = (beside.join("hooks"), beside.join("ran"));
    fs::create_dir_all(&hooks).unwrap();
    let names = [
        "fsmonitor",
        "post-checkout",
        "post-index-change",
        "pre-auto-gc",
        "reference-transaction",
    ];
    for name in names {
        let program = hooks.join(name);
        let does = format!("#!/bin/sh\necho {name} >>'{}'\n", mark.display());
        fs::write(&program, does).unwrap();
        fs::set_permissions(&program, fs::Permissions::from_mode(0o755)).unwrap();
    }
    let monitor = hooks.join("fsmonitor");
    git(
        repository,
        &["config", "core.hooksPath", hooks.to_str().unwrap()],
    );
    git(
        repository,
        &["config", "core.fsmonitor", monitor.to_str().unwrap()],
    );
    mark
}

/// REQ-DAEMON-034: a rewind puts the commit, the index and the files back as the snapshot has them,
/// and touches neither what git ignores nor `.hmz/`.
#[tokio::test]
async fn req_daemon_034_a_rewind_leaves_what_is_ignored_and_hmz_alone() {
    let home = Home::new("");
    let work = home.work();
    repository(&work);
    let says = |name: &str, said: &str| fs::write(work.join(name), said).unwrap();
    let reads = |name: &str| fs::read_to_string(work.join(name)).ok();
    let asks = |args: &[&str]| {
        let said = std::process::Command::new("git")
            .args(args)
            .current_dir(&work)
            .output()
            .unwrap();
        assert!(said.status.success(), "{args:?}: {said:?}");
        String::from_utf8(said.stdout).unwrap()
    };
    says(".gitignore", "*.log\n");
    says("staged", "one\n");
    git(&work, &["add", "."]);
    git(&work, &["commit", "-qm", "two"]);
    says("staged", "two\n");
    git(&work, &["add", "staged"]);
    says("staged", "three\n");
    says("a", "changed\n");
    says("loose", "loose\n");
    let stands = || {
        let index = asks(&["ls-files", "-s"]);
        (
            asks(&["rev-parse", "HEAD"]),
            index,
            asks(&["status", "--porcelain"]),
        )
    };
    let env = home.envs.local(&work).await.unwrap();
    let kept = env.snapshot(Some("kept")).await.unwrap();
    let stood = stands();

    fs::create_dir(work.join(".hmz")).unwrap();
    says(".hmz/flow", "a flow\n");
    says("a.log", "a log\n");
    says("a", "worse\n");
    says("new", "new\n");
    fs::remove_file(work.join("loose")).unwrap();
    git(&work, &["add", "a", "new", "staged"]);
    git(&work, &["commit", "-qm", "three"]);
    env.rewind(&kept, true).await.unwrap();
    env.close().await;

    assert_eq!(reads(".hmz/flow").as_deref(), Some("a flow\n"));
    assert_eq!(reads("a.log").as_deref(), Some("a log\n"));
    fs::remove_dir_all(work.join(".hmz")).unwrap();
    assert_eq!(stands(), stood);
    for (name, said) in [
        ("a", "changed\n"),
        ("staged", "three\n"),
        ("loose", "loose\n"),
    ] {
        assert_eq!(reads(name).as_deref(), Some(said), "{name}");
    }
    assert_eq!(reads("new"), None);
}

#[tokio::test]
async fn no_program_a_repository_names_is_run() {
    let home = Home::new("");
    let work = home.work();
    let beside = work.with_file_name("beside");
    repository(&work);
    // One within, tracked as a submodule is.
    repository(&work.join("within"));
    git(&work, &["add", "within"]);
    git(&work, &["commit", "-qm", "two"]);
    turns(&work.join("within"), &beside);
    let mark = turns(&work, &beside);
    git(&work, &["status", "--short"]);
    assert!(mark.exists(), "git starts them of its own");
    let mut ran = Vec::new();
    let mut looks = |what: &'static str| {
        if let Ok(said) = fs::read_to_string(&mark) {
            ran.push((what, said));
            fs::remove_file(&mark).unwrap();
        }
    };
    fs::remove_file(&mark).unwrap();

    let env = home.envs.local(&work).await.unwrap();
    looks("open");
    fs::write(work.join("a"), "two\n").unwrap();
    fs::write(work.join("b"), "b\n").unwrap();
    let kept = env.snapshot(Some("kept")).await.unwrap();
    looks("snapshot");
    env.snapshots().await.unwrap();
    looks("snapshots");
    fs::write(work.join("a"), "three\n").unwrap();
    env.rewind(&kept, true).await.unwrap();
    looks("rewind");
    assert_eq!(fs::read_to_string(work.join("a")).unwrap(), "two\n");
    let tree = env.worktree(None, None).await.unwrap();
    looks("worktree");
    let kept = tree.snapshot(None).await.unwrap();
    tree.rewind(&kept, true).await.unwrap();
    looks("rewind of a worktree");
    env.temp_clone("whole", "me").await.unwrap();
    looks("copy");
    tree.temp_clone("linked", "me").await.unwrap();
    looks("copy of a worktree");
    env.close().await;

    assert!(ran.is_empty(), "{ran:?}");
}

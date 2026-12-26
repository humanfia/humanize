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

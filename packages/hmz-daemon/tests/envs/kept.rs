//! Copies, worktrees and scratch directories: whose each is, and what it says where it cannot be.

use std::fs::{self, Permissions};
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};

use hmz_daemon::seam::reach::Envs;

use crate::local::{here, runs};

/// A copy that was not made is held by nobody, and no more is one that was destroyed.
#[tokio::test(flavor = "multi_thread")]
async fn an_id_is_anybodys_once_its_copy_is_not_there() {
    if nix::unistd::geteuid().is_root() {
        return; // It can read every file.
    }
    let here = here().await;
    here.env.write("secret", b"x").await.unwrap();
    let mode = |mode| fs::set_permissions(here.at("secret"), Permissions::from_mode(mode));
    mode(0).unwrap();
    let why = here.env.temp_clone("id", "one").await.err().unwrap();
    assert_eq!(why.kind, "EnvError", "{why}");
    mode(0o600).unwrap();

    let copy = here.env.temp_clone("id", "two").await.unwrap();
    let why = here.env.temp_clone("id", "three").await.err().unwrap();
    assert_eq!(why.kind, "TempCloneBusy");
    copy.write("mine", b"two's").await.unwrap();
    here.env.destroy_temp_clone("id").await.unwrap();
    let copy = here.env.temp_clone("id", "three").await.unwrap();

    assert_eq!(copy.read("secret").await.unwrap(), b"x");
    assert_eq!(copy.read("mine").await.unwrap_err().kind, "EnvFileNotFound");
}

#[tokio::test(flavor = "multi_thread")]
async fn each_worktree_is_a_place_of_its_own() {
    let here = here().await;
    let made = "git init -q -b main; echo one >file; git add .; \
                git -c user.name=x -c user.email=x commit -qm one";
    assert_eq!(runs(&here.env, made).await.unwrap().status, 0);

    let one = here.env.worktree(Some("HEAD"), None).await.unwrap();
    let other = here.env.worktree(Some("HEAD"), None).await.unwrap();

    assert_ne!(one.workdir(), other.workdir());
    one.write("file", b"two").await.unwrap();
    assert_eq!(other.read("file").await.unwrap(), b"one\n");
}

/// Where the directory all of them are in cannot be made, or one cannot be removed.
#[tokio::test(flavor = "multi_thread")]
async fn what_becomes_of_a_scratch_directory_is_a_scratch_error() {
    if nix::unistd::geteuid().is_root() {
        return; // It may write everywhere.
    }
    let here = here().await;
    let scratch = here.env.scratch("id").await.unwrap();
    scratch.write("file", b"x").await.unwrap();
    let all = Path::new(scratch.workdir()).parent().unwrap();
    let mode = |mode| fs::set_permissions(all, Permissions::from_mode(mode));

    mode(0o500).unwrap();
    let why = here.env.destroy_scratch("id").await.unwrap_err();
    mode(0o700).unwrap();
    assert_eq!(why.kind, "ScratchError", "{why}");
    let doing = format!("could not remove {}", scratch.workdir());
    assert!(why.message.starts_with(&doing), "{why}");

    here.env.destroy_scratch("id").await.unwrap();
    let all = here.home.places.state.join("envs");
    fs::remove_dir_all(&all).unwrap();
    fs::write(&all, "").unwrap();
    let why = here.env.scratch("id").await.err().unwrap();
    assert_eq!(why.kind, "ScratchError", "{why}");
    let doing = format!("could not make {}", scratch.workdir());
    assert!(why.message.starts_with(&doing), "{why}");
}

/// A copy whose lock cannot be held is nobody's, and that is said to be why.
#[tokio::test(flavor = "multi_thread")]
async fn a_copy_that_cannot_be_locked_is_not_made() {
    let here = here().await;
    let copy = here.env.temp_clone("id", "me").await.unwrap();
    let copy = PathBuf::from(copy.workdir());
    here.env.destroy_temp_clone("id").await.unwrap();
    fs::create_dir_all(copy.with_added_extension("lock")).unwrap();

    let why = here.env.temp_clone("id", "me").await.err().unwrap();

    assert_eq!(why.kind, "EnvError", "{why}");
    let doing = format!("could not hold {}", copy.display());
    assert!(why.message.starts_with(&doing), "{why}");
    assert!(!copy.exists());
    // Another of its directory is as good as ever.
    let again = here.home.envs.local(&here.home.work()).await.unwrap();
    again.temp_clone("another", "me").await.unwrap();
}

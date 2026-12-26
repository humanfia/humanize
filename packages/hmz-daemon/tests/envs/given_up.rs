//! What nobody waits for any more: it is dead before anything that is to come after it is done.
//! Looked at at once, on a runtime of one thread, where nothing else gets on in between.

use std::fs;
use std::future::poll_fn;
use std::os::unix::fs::PermissionsExt;
use std::path::Path;
use std::process::Command as Program;
use std::sync::Arc;
use std::task::Poll;
use std::time::Duration;

use hmz_daemon::seam::env::{Command, EnvDriver};
use hmz_daemon::seam::reach::{Controller, Envs};

use crate::controller::{Double, Over};
use crate::home::{Home, ends, gives_up, is_gone, soon};

const MACHINES: &str = "
[runtimes.double.b.sandbox]
target = \"ssh://box\"
managed = false
";
const LATE: Duration = Duration::from_millis(300);
/// The first process of a command, which it is over with.
const LEADS: &str = "cut -d' ' -f5 /proc/$$/stat";

async fn here() -> (Home, Arc<dyn EnvDriver>) {
    let home = Home::new("");
    let env = home.envs.local(&home.work()).await.unwrap();
    (home, env)
}

/// A machine a signal is late to get to.
async fn there() -> (Home, Arc<dyn EnvDriver>, Arc<Double>) {
    let double = Arc::<Double>::default();
    let over: Arc<dyn Controller> = Arc::new(Over(double.clone()));
    let home = Home::with(MACHINES, Some(over));
    *double.state.lock().unwrap() = Some(home.work().with_file_name("theirs"));
    let env = soon(home.envs.open(&home.spec("b"))).await.unwrap();
    *double.signals_late.lock().unwrap() = LATE;
    (home, env, double)
}

/// Has a program of the machine say the pid of the command it is run for, and go on for ever.
fn stalls(home: &Home, double: &Double, program: &str) {
    let bin = home.work().with_file_name("bin");
    fs::create_dir_all(&bin).unwrap();
    let pid = home.work().join("pid");
    let said = format!("#!/bin/sh\n{LEADS} >'{}'\nexec sleep 60\n", pid.display());
    fs::write(bin.join(program), said).unwrap();
    fs::set_permissions(bin.join(program), fs::Permissions::from_mode(0o755)).unwrap();
    let path = format!("{}:/usr/bin:/bin", bin.display());
    *double.path.lock().unwrap() = Some(path);
}

fn lasting() -> Command {
    Command::Script("echo $$ >pid; sleep 60".to_owned())
}

fn git(at: &Path, said: &[&str]) {
    let who = ["-c", "user.name=a", "-c", "user.email=a@b"];
    let mut ran = Program::new("git");
    let ran = ran.args(who).args(said).current_dir(at);
    let ran = ran.env("GIT_CONFIG_GLOBAL", "/dev/null").output().unwrap();
    assert!(ran.status.success(), "{ran:?}");
}

/// The pid of what makes a copy in a home, which is made as `<place>.part.<pid>`.
async fn copying(home: &Home) -> i32 {
    for _ in 0..1000 {
        for one in walkdir::WalkDir::new(&home.places.state) {
            let Ok(one) = one else { continue };
            let name = one.file_name().to_string_lossy().into_owned();
            if let Some((_, pid)) = name.split_once(".part.") {
                return pid.parse().unwrap();
            }
        }
        tokio::time::sleep(Duration::from_millis(10)).await;
    }
    panic!("no copy is being made");
}

#[tokio::test]
async fn a_command_here_is_dead_as_closing_is_over() {
    let (home, env) = here().await;
    let pid = gives_up(env.exec(lasting(), None, &[]), home.pid("pid")).await;

    soon(env.close()).await;

    assert!(is_gone(pid));
}

/// Closing the environment it was run in is enough.
#[tokio::test]
async fn a_command_of_a_derived_one_is_dead_as_closing_that_is_over() {
    let (home, env) = here().await;
    let sub = env.subdir(".").await.unwrap();
    let pid = gives_up(sub.exec(lasting(), None, &[]), home.pid("pid")).await;

    soon(sub.close()).await;

    assert!(is_gone(pid));
}

#[tokio::test]
async fn a_worktree_here_is_dead_as_closing_is_over() {
    let (home, env) = here().await;
    let work = home.work();
    git(&work, &["init", "-q"]);
    fs::write(work.join(".gitattributes"), "file filter=slow\n").unwrap();
    fs::write(work.join("file"), "held").unwrap();
    git(&work, &["add", "."]);
    git(&work, &["commit", "-qm", "one"]);
    let pid = work.join("pid");
    let slow = format!("{LEADS} >'{}'; exec sleep 60", pid.display());
    git(&work, &["config", "filter.slow.smudge", &slow]);

    let pid = gives_up(env.worktree(None, None), home.pid("pid")).await;
    soon(env.close()).await;

    assert!(is_gone(pid));
}

/// One is made of a linked worktree, whose repository has git wait on a pipe nobody writes to.
#[tokio::test]
async fn a_copy_here_is_dead_as_removing_it_is_over() {
    let (home, env) = here().await;
    let main = home.work().with_file_name("main");
    fs::create_dir(&main).unwrap();
    git(&main, &["init", "-q"]);
    git(&main, &["commit", "-qm", "one", "--allow-empty"]);
    let work = home.work();
    git(&main, &["worktree", "add", "-q", work.to_str().unwrap()]);
    let pipe = work.with_file_name("pipe");
    nix::unistd::mkfifo(&pipe, nix::sys::stat::Mode::S_IRWXU).unwrap();
    git(&main, &["config", "include.path", pipe.to_str().unwrap()]);

    let pid = gives_up(env.temp_clone("id", "me"), copying(&home)).await;
    soon(env.destroy_temp_clone("id")).await.unwrap();

    assert!(is_gone(pid));
}

#[tokio::test]
async fn a_command_there_is_dead_as_closing_is_over() {
    let (home, env, _double) = there().await;
    let pid = gives_up(env.exec(lasting(), None, &[]), home.pid("pid")).await;

    soon(env.close()).await;

    assert!(is_gone(pid));
}

/// One nobody was told of yet, since it was given up as it was being started.
#[tokio::test]
async fn a_command_there_that_was_being_started_is_dead_as_closing_is_over() {
    let (home, env, double) = there().await;
    *double.starts_late.lock().unwrap() = LATE;
    let pid = gives_up(env.exec(lasting(), None, &[]), home.pid("pid")).await;

    soon(env.close()).await;

    assert!(is_gone(pid));
}

#[tokio::test]
async fn a_worktree_there_is_dead_as_closing_is_over() {
    let (home, env, double) = there().await;
    stalls(&home, &double, "git");
    let pid = gives_up(env.worktree(None, None), home.pid("pid")).await;

    soon(env.close()).await;

    assert!(is_gone(pid));
}

#[tokio::test]
async fn a_copy_there_is_dead_as_removing_it_is_over() {
    let (home, env, double) = there().await;
    stalls(&home, &double, "cp");
    let pid = gives_up(env.temp_clone("id", "me"), home.pid("pid")).await;
    soon(env.destroy_temp_clone("id")).await.unwrap();

    assert!(is_gone(pid));
}

#[tokio::test]
async fn a_removal_there_is_dead_before_what_it_removed_is_made_again() {
    let (home, env, double) = there().await;
    let made = soon(env.scratch("id")).await.unwrap();
    made.write("file", b"held").await.unwrap();
    stalls(&home, &double, "rm");
    let pid = gives_up(env.destroy_scratch("id"), home.pid("pid")).await;

    let again = soon(env.scratch("id")).await.unwrap();

    assert!(is_gone(pid));
    assert!(again.list(".").await.unwrap().is_empty());
}

/// Its opener is gone after it was started and before it heard so.
#[tokio::test]
async fn a_terminal_whose_opener_is_gone_as_it_is_ready_is_ended() {
    let (home, env) = here().await;
    let (far, there, _double) = self::there().await;
    for (home, env) in [(&home, &env), (&far, &there)] {
        let said = "echo $$ >pid; sleep 60";
        let argv = ["sh", "-c", said].map(str::to_owned).to_vec();
        let mut opening = env.pty(Some(argv), 80, 24);
        soon(async {
            while !home.work().join("pid").exists() {
                let polled = poll_fn(|cx| Poll::Ready(opening.as_mut().poll(cx).is_pending()));
                assert!(polled.await);
                tokio::time::sleep(Duration::from_millis(50)).await;
            }
        })
        .await;
        let pid = home.pid("pid").await;

        drop(opening);

        ends(pid).await;
    }
}

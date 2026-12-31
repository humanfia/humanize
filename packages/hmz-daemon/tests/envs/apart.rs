//! What is each machine's own, and each workspace's on one: its copies, its anchors, its mirrors,
//! and where it is found to be.

use std::fs::Permissions;
use std::os::unix::fs::{PermissionsExt, symlink};
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::{Duration, Instant};

use hmz_daemon::seam::env::{Command, EnvDriver};
use hmz_daemon::seam::reach::{Controller, Envs};

use crate::controller::{Double, Over};
use crate::far::{There, machines, there};
use crate::home::{Home, need, soon};
use crate::local::here;

/// Waits until a method was asked for so often.
async fn asks(double: &Double, method: &str, times: usize) {
    let until = Instant::now() + Duration::from_secs(10);
    while double.asked(method).len() < times {
        assert!(
            Instant::now() < until,
            "{method} was not asked for {times} times"
        );
        tokio::time::sleep(Duration::from_millis(10)).await;
    }
}

fn shadow(env: &Arc<dyn EnvDriver>) -> PathBuf {
    let anchor = env.placement().wire.anchor.unwrap();
    PathBuf::from(anchor.shadow.expect("it is mirrored apart"))
}

/// A machine whose directories are this one's, which no driver brought up: an agent's mirror at the
/// same path would be the very files the user has there.
#[tokio::test(flavor = "multi_thread")]
async fn a_machine_of_this_ones_directories_is_mirrored_apart_from_them() {
    let there = there("s").await;
    there.env.write("sub/file", b"the user's").await.unwrap();
    let sub = there.env.subdir("sub").await.unwrap();

    let (whole, part) = (shadow(&there.env), shadow(&sub));

    assert_ne!(whole, part);
    let mirrors = there.home.places.state.join("envs/mirrors");
    for one in [&whole, &part] {
        assert!(one.starts_with(&mirrors), "{}", one.display());
        std::fs::create_dir_all(one).unwrap();
        std::fs::write(one.join("file"), "a mirror's").unwrap();
    }
    there.env.close().await;
    assert!(!whole.exists() && !part.exists());
    let kept = std::fs::read(there.at("sub/file")).unwrap();
    assert_eq!(kept, b"the user's");
    // It goes on: nobody here brought it up.
    assert_eq!(there.home.heard("env.close").len(), 0);
}

/// A machine whose driver does not say so is looked at: a shared home, or this very machine.
#[tokio::test(flavor = "multi_thread")]
async fn a_directory_that_is_this_machines_too_is_mirrored_apart_unasked() {
    let there = there("b").await;
    let sub = there.env.subdir("sub").await.unwrap();
    let scratch = there.env.scratch("id").await.unwrap();

    let mirrors = there.home.places.state.join("envs/mirrors");
    for env in [&there.env, &sub, &scratch] {
        let one = shadow(env);
        assert!(one.starts_with(&mirrors), "{}", one.display());
    }
}

/// A mirror within what it is a copy of would hold itself: it is at the path of the workdir, where
/// the anchor refuses one that holds files.
#[tokio::test(flavor = "multi_thread")]
async fn a_directory_holding_what_humanize_keeps_is_not_mirrored_within_itself() {
    let (home, _double) = machines();
    let whole = home.work().parent().unwrap().to_path_buf();
    let spec = format!("double@b{}", whole.display());

    let env = home.envs.open(&spec).await.unwrap();

    let anchor = env.placement().wire.anchor.unwrap();
    assert_eq!(anchor.workspace.as_deref(), whole.to_str());
    assert_eq!(anchor.shadow, None);
}

/// Nor where it could not be looked at.
#[tokio::test(flavor = "multi_thread")]
async fn a_directory_holding_what_humanize_keeps_is_not_mirrored_within_itself_unseen() {
    let (home, double) = machines();
    let whole = home.work().parent().unwrap().to_path_buf();
    let above = whole.parent().unwrap().display();
    let env = home.envs.open(&format!("double@b{above}")).await.unwrap();
    *double.sh.lock().unwrap() = Some("/no/such/shell".into());

    let name = whole.file_name().unwrap().to_str().unwrap();
    let sub = env.subdir(name).await.unwrap();

    assert_eq!(sub.placement().wire.anchor.unwrap().shadow, None);
}

/// A machine that could not be asked said nothing: it is asked again.
#[tokio::test(flavor = "multi_thread")]
async fn a_directory_that_could_not_be_looked_at_is_looked_at_again() {
    let there = there("b").await;
    says(&there, "echo 7 /there", "echo ef53");
    *there.double.sh.lock().unwrap() = Some("/no/such/shell".into());
    let sub = there.env.subdir("sub").await.unwrap();
    assert!(sub.placement().wire.anchor.unwrap().shadow.is_some());

    *there.double.sh.lock().unwrap() = None;
    let sub = there.env.subdir("sub").await.unwrap();

    assert_eq!(sub.placement().wire.anchor.unwrap().shadow, None);
}

/// Has the machine say another number, and another file system, of every directory.
fn says(there: &There, ls: &str, stat: &str) {
    let bin = there.home.work().with_file_name("bin");
    std::fs::create_dir_all(&bin).unwrap();
    for (name, does) in [("ls", ls), ("stat", stat)] {
        let at = bin.join(name);
        std::fs::write(&at, format!("#!/bin/sh\n{does}\n")).unwrap();
        std::fs::set_permissions(&at, Permissions::from_mode(0o755)).unwrap();
    }
    let path = std::env::var("PATH").unwrap();
    *there.double.path.lock().unwrap() = Some(format!("{}:{path}", bin.display()));
}

/// Another directory at the same path is mirrored at that path, where a CLI finds the
/// conversations it had there again; one that cannot be told from this machine's is not.
#[cfg(target_os = "linux")]
#[tokio::test(flavor = "multi_thread")]
async fn a_directory_that_is_another_ones_is_mirrored_at_its_own_path() {
    let there = there("b").await;
    let cases = [
        ("ext4", "echo 7 /there", "echo ef53", false),
        ("nfs", "echo 7 /there", "echo 6969", false),
        ("fuse", "echo 7 /there", "echo 65735546", true),
        ("unsaid", "exit 1", "exit 1", true),
        ("odd", "echo what", "echo ef53", true),
    ];
    for (name, ls, stat, is_apart) in cases {
        says(&there, ls, stat);

        let sub = there.env.subdir(name).await.unwrap();

        let anchor = sub.placement().wire.anchor.unwrap();
        assert_eq!(anchor.shadow.is_some(), is_apart, "{name}");
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn an_id_names_a_copy_on_each_machine() {
    let (home, _double) = machines();
    let open = async |machine: &str| home.envs.open(&home.spec(machine)).await.unwrap();
    let (one, other, same) = (open("b").await, open("c").await, open("b").await);

    let _copy = one.temp_clone("id", "me").await.unwrap();

    other.temp_clone("id", "other").await.unwrap();
    let why = same.temp_clone("id", "other").await.err().unwrap();
    assert_eq!(why.kind, "TempCloneBusy");
}

/// A link an agent left leads nothing that is derived out of the workspace, whatever its path
/// holds that a list of paths is taken apart at.
#[tokio::test(flavor = "multi_thread")]
async fn no_subdirectory_is_made_out_of_the_workspace_of_another_machine() {
    let (home, _double) = machines();
    let work = home.work().join("a:b");
    let out = home.work().join("out");
    for one in [&work, &out] {
        std::fs::create_dir(one).unwrap();
    }
    symlink(&out, work.join("reports")).unwrap();
    let env = home.envs.open(&format!("{}/a:b", home.spec("b"))).await;
    let env = env.unwrap();

    let why = env.subdir("reports/made").await.err().unwrap();

    assert_eq!(why.kind, "EnvPermissionDenied");
    assert_eq!(std::fs::read_dir(&out).unwrap().count(), 0);
    let made = env.subdir("made").await.unwrap();
    made.write("file", b"held").await.unwrap();
    assert_eq!(std::fs::read(work.join("made/file")).unwrap(), b"held");
}

/// Letting go of what was derived closes the anchor of that directory alone, once nothing goes
/// through it any more; it is opened again where it is used again.
#[tokio::test(flavor = "multi_thread")]
async fn what_is_derived_there_is_let_go_of_by_itself() {
    let there = there("b").await;
    there.env.write("file", b"kept").await.unwrap();
    let scratch = there.env.scratch("id").await.unwrap();
    scratch.write("file", b"held").await.unwrap();
    let asked = |method: &str| there.double.asked(method).len();
    let (opened, closed, read) = (
        asked("anchors.open"),
        asked("anchors.close"),
        asked("fs.read"),
    );
    there.double.is_late("fs.read", Duration::from_millis(300));
    let within = scratch.clone();
    let reading = tokio::spawn(async move { within.read("file").await });
    asks(&there.double, "fs.read", read + 1).await;

    scratch.released().await;

    assert_eq!(reading.await.unwrap().unwrap(), b"held");
    asks(&there.double, "anchors.close", closed + 1).await;
    assert_eq!(there.env.read("file").await.unwrap(), b"kept");
    assert_eq!(asked("anchors.open"), opened);
    assert_eq!(scratch.read("file").await.unwrap(), b"held");
    assert_eq!(asked("anchors.open"), opened + 1);
    assert_eq!(asked("anchors.close"), closed + 1);

    // A subdirectory is in the workspace of what it is of, though it be that very directory.
    let within = there.env.subdir(".").await.unwrap();
    assert_eq!(within.read("file").await.unwrap(), b"kept");
    within.released().await;
    tokio::time::sleep(Duration::from_millis(300)).await;
    assert_eq!(there.env.read("file").await.unwrap(), b"kept");
    assert_eq!(asked("anchors.open"), opened + 1);
    assert_eq!(asked("anchors.close"), closed + 1);
}

/// Closing a machine ends what is asked through the anchor of a workspace, one still being opened
/// among them, and leaves none open.
#[tokio::test(flavor = "multi_thread")]
async fn closing_a_machine_ends_what_is_asked_of_a_workspace() {
    for method in ["fs.read", "anchors.open"] {
        let there = there("b").await;
        let scratch = there.env.scratch("id").await.unwrap();
        if method == "fs.read" {
            scratch.write("file", b"held").await.unwrap();
        }
        let was = there.double.asked(method).len();
        let late = match method {
            "fs.read" => Duration::from_secs(60),
            _ => Duration::from_millis(300),
        };
        there.double.is_late(method, late);
        let reading = tokio::spawn(async move { scratch.read("file").await });
        asks(&there.double, method, was + 1).await;

        soon(there.env.close()).await;

        let why = soon(reading).await.unwrap().unwrap_err();
        assert!(why.kind.starts_with("Env"), "{why}");
        // An anchor still being opened has no name to be closed by, but goes with its session.
        let given_up = usize::from(method == "anchors.open");
        let opened = there.double.asked("anchors.open").len() - given_up;
        asks(&there.double, "anchors.close", opened).await;
        assert_eq!(there.double.asked("anchors.close").len(), opened);
        soon(there.double.is_let_go_of()).await;
    }
}

/// A command whose workdir went is told of that, and not of a program that is not there, however
/// it is started.
#[tokio::test(flavor = "multi_thread")]
async fn a_command_in_a_workdir_that_went_says_so() {
    let (here, there) = (here().await, there("b").await);

    for (home, env) in [(&here.home, &here.env), (&there.home, &there.env)] {
        assert!(env.available());
        std::fs::remove_dir(home.work()).unwrap();
        for unset in [&[][..], &[("NO_SUCH".to_owned(), None)]] {
            let run = Command::Argv(vec!["true".to_owned()]);
            let why = env.exec(run, None, unset).await.unwrap_err();
            assert_eq!(why.kind, "EnvUnavailable", "{why}");
            let gone = format!("the workdir {} is not there", home.work().display());
            assert!(why.message.contains(&gone), "{why}");
            assert!(!env.available());
        }
    }
}

/// What unsets a variable answers so too where it finds no program.
#[tokio::test(flavor = "multi_thread")]
async fn a_program_that_ends_with_127_there_ran() {
    let there = there("b").await;
    let unset = [("NO_SUCH".to_owned(), None)];

    for status in [126, 127] {
        let ends = Command::Script(format!("echo ran; exit {status}"));
        let ran = there.env.exec(ends, None, &unset).await.unwrap();
        assert_eq!((ran.status, ran.stdout.as_str()), (status, "ran\n"));
    }
}

/// An agent is told the whole of a workdir, which its own home may not be the home of.
#[tokio::test(flavor = "multi_thread")]
async fn a_workdir_under_a_home_there_is_anchored_whole() {
    let double = Arc::<Double>::default();
    let over: Arc<dyn Controller> = Arc::new(Over(double.clone()));
    let machine = "[machines.double.h.sandbox]\ntarget = \"ssh://box\"\nmanaged = false\n\
                   workdir = \"~/repo\"\n";
    let home = Home::with(machine, Some(over));
    let theirs = home.work().with_file_name("their home");
    std::fs::create_dir_all(theirs.join("repo/sub")).unwrap();
    let said = theirs.to_str().unwrap().to_owned();
    double.says.lock().unwrap().insert("HOME", said);

    let env = home.envs.open("double@h/~/repo").await.unwrap();
    let sub = env.subdir("sub").await.unwrap();

    for (env, at) in [(&env, "repo"), (&sub, "repo/sub")] {
        let anchor = env.placement().wire.anchor.unwrap();
        assert_eq!(anchor.workspace.as_deref(), theirs.join(at).to_str());
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn a_machine_many_ask_at_once_is_connected_to_once() {
    let there = there("b").await;
    there.double.breaks();
    there.env.stat(".").await.unwrap_err();
    let opened = there.double.asked("anchors.open").len();
    there
        .double
        .is_late("anchors.open", Duration::from_millis(100));

    let asked = (0..8).map(|_| there.env.stat("."));
    let said = futures_util::future::join_all(asked).await;

    assert!(said.iter().all(Result::is_ok), "{said:?}");
    assert_eq!(there.double.asked("anchors.open").len(), opened + 1);
}

/// One that does not say where its home is cannot be worked on, and is not left connected.
#[tokio::test(flavor = "multi_thread")]
async fn a_machine_that_is_not_understood_is_let_go_of() {
    let (home, double) = machines();
    double.says.lock().unwrap().insert("HOME", String::new());

    let why = home.refuses(&home.spec("b")).await;

    assert_eq!(why.kind, "EnvConnectionError");
    let nowhere = "the host did not say where its home is";
    assert!(why.message.contains(nowhere), "{why}");
    let opened = double.asked("anchors.open").len();
    asks(&double, "anchors.close", opened).await;
}

/// REQ-ENVDRV-011: an environment its own machine holds stays there, and nothing is said of any
/// other.
#[tokio::test(flavor = "multi_thread")]
async fn an_environment_its_machine_holds_falls_back_nowhere() {
    let two = "[machines.double.a]\nfallback = [\"double:b\"]\n[machines.double.b]\n";
    let home = Home::new(two);
    let (tells, told) = std::sync::mpsc::channel();

    let moved = move |line: String, _: String| tells.send(line).unwrap();
    let (spec, need) = (home.spec("a"), need("worker"));
    let env = home.envs.open_for(&spec, &need, &moved).await.unwrap();

    assert_eq!(env.provider(), "a");
    assert_eq!(told.try_recv().ok(), None);
    let heard = home.heard("env.open");
    let machines: Vec<_> = heard.iter().map(|one| &one["request"]["machine"]).collect();
    assert_eq!(machines, ["a"]);
}

/// What is written in brackets is an address, though a machine was saved under the same words.
#[tokio::test(flavor = "multi_thread")]
async fn an_address_in_brackets_is_not_the_machine_saved_under_its_name() {
    let home = Home::new("[machines.double.north]\nzone = \"the saved one's\"\n");

    let env = home.envs.open(&home.spec("[north]")).await.unwrap();
    home.envs.open(&home.spec("north")).await.unwrap();

    assert_eq!(env.provider(), "[north]");
    let heard = home.heard("env.open");
    let zones: Vec<_> = heard.iter().map(|one| &one["config"]["zone"]).collect();
    assert_eq!(zones, ["north", "the saved one's"]);
}

/// In seconds, with the part of one.
#[tokio::test(flavor = "multi_thread")]
async fn when_a_file_was_last_changed_is_answered() {
    let (here, there) = (here().await, there("b").await);

    for (home, env) in [(&here.home, &here.env), (&there.home, &there.env)] {
        let file = std::fs::File::create(home.work().join("file")).unwrap();
        let at = Duration::from_millis(1_234_567_890_250);
        file.set_modified(std::time::UNIX_EPOCH + at).unwrap();

        let looked = env.stat("file").await.unwrap().mtime;
        let listed = env.list(".").await.unwrap()[0].mtime;

        for said in [looked, listed] {
            // No nearer than a double says it.
            assert!((said - 1_234_567_890.25).abs() < 1e-5, "{said}");
        }
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn a_workdir_is_a_directory_wherever_it_is_written_from() {
    let home = Home::new("");
    std::fs::write(home.work().join("file"), "").unwrap();

    let why = home.envs.local(&home.work().join("file")).await.err();
    assert_eq!(why.unwrap().kind, "EnvUnavailable");
    for spec in [
        format!("{}/file", home.spec("")),
        "double/~/../x".to_owned(),
    ] {
        let why = home.refuses(&spec).await;
        assert_eq!(why.kind, "EnvUnavailable", "{spec}: {why}");
    }
    // As the process that asks would take it.
    let env = home.envs.local(Path::new("tests")).await.unwrap();
    let tests = std::env::current_dir().unwrap().join("tests");
    assert_eq!(env.workdir(), tests.to_str().unwrap());
}

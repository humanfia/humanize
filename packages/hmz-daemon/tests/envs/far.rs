//! Environments of other machines, through a controller whose every target is this machine.

use std::path::PathBuf;
use std::process::Stdio;
use std::sync::Arc;
use std::sync::atomic::Ordering;
use std::time::{Duration, Instant};

use hmz_daemon::seam::Failure;
use hmz_daemon::seam::env::{Command, EntryKind, EnvDriver};
use hmz_daemon::seam::reach::{Controller, Envs};
use nix::errno::Errno;
use nix::sys::signal::Signal;
use percent_encoding::percent_decode_str;
use serde_json::{Value, json};
use tokio::io::AsyncWriteExt;

use crate::common::pythons::script;
use crate::controller::{Double, Over, gone, refused};
use crate::home::{Home, ends, reads, says, soon};
use crate::local::here;

/// The machine `b` is there whoever opens it, and so are `c`, which is another, and `s`, whose
/// directories are this machine's. `m` is brought up by its driver.
const MACHINES: &str = r#"
[machines.double.b.sandbox]
target = "ssh://box"
managed = false
[machines.double.c.sandbox]
target = "ssh://crate"
managed = false
[machines.double.s.sandbox]
target = "ssh://box"
managed = false
mirrored = true
[machines.double.m.sandbox]
target = "ssh://box"
path = ["/opt/bin"]
[machines.double.e.sandbox]
target = "exec"
"#;

pub struct There {
    pub home: Home,
    pub double: Arc<Double>,
    pub env: Arc<dyn EnvDriver>,
}

/// A home, and the machines of it, whose users keep their state in a directory of their own.
pub fn machines() -> (Home, Arc<Double>) {
    let double = Arc::<Double>::default();
    let over: Arc<dyn Controller> = Arc::new(Over(double.clone()));
    let home = Home::with(MACHINES, Some(over));
    *double.state.lock().unwrap() = Some(home.work().with_file_name("theirs"));
    (home, double)
}

pub async fn there(machine: &str) -> There {
    let (home, double) = machines();
    let env = home.envs.open(&home.spec(machine)).await.unwrap();
    There { home, double, env }
}

impl There {
    pub fn at(&self, name: &str) -> PathBuf {
        self.home.work().join(name)
    }

    async fn runs(&self, script: &str) -> Result<(i32, String, String), Failure> {
        let ran = self.env.exec(Command::Script(script.into()), None, &[]);
        ran.await.map(|ran| (ran.status, ran.stdout, ran.stderr))
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn a_machine_reached_says_what_it_has_and_where_an_agent_is_anchored() {
    let there = there("b").await;
    let asked = "nproc 2>/dev/null || getconf _NPROCESSORS_ONLN";
    let cpus = there.runs(asked).await.unwrap().1;

    let open = &there.double.asked("anchors.open")[0];
    let whole = json!({"target": "ssh://box", "exports": [{"virtual": "/", "real": "/"}]});
    assert_eq!(*open, whole);
    let has = there.env.hardware();
    assert_eq!(has.cpus.to_string(), cpus.trim());
    assert!(has.memory > 0);
    let placement = there.env.placement();
    assert_eq!(placement.env, there.home.spec("b"));
    let anchor = placement.spot.anchor.unwrap();
    assert_eq!(anchor.target, "ssh://box");
    assert_eq!(anchor.workspace.as_deref(), there.home.work().to_str());
    assert_eq!(anchor.target_paths, None);
    assert!(there.env.capabilities().contains("BashEnvMixin"));
}

/// The mirror of a machine its driver brought up is kept with the machine, and goes with it.
#[tokio::test(flavor = "multi_thread")]
async fn a_machine_brought_up_is_mirrored_apart() {
    let there = there("m").await;
    let anchor = there.env.placement().spot.anchor.unwrap();

    let shadow = PathBuf::from(anchor.shadow.unwrap());
    let mirrors = there.home.places.state.join("envs/mirrors");
    assert!(shadow.starts_with(&mirrors), "{}", shadow.display());
    assert_eq!(anchor.target_paths, Some(vec!["/opt/bin".to_owned()]));
    std::fs::create_dir_all(&shadow).unwrap();
    there.env.close().await;

    assert!(!shadow.exists());
    assert_eq!(there.home.heard("env.close").len(), 1);
}

#[tokio::test(flavor = "multi_thread")]
async fn files_are_written_read_listed_moved_and_removed_there() {
    let there = there("b").await;
    let env = &there.env;
    let big = vec![b'x'; (2 << 20) + 5];

    env.write("a/big", &big).await.unwrap();
    env.write("a/empty", b"").await.unwrap();
    std::os::unix::fs::symlink("a", there.at("link")).unwrap();

    assert_eq!(std::fs::read(there.at("a/big")).unwrap(), big);
    assert_eq!(env.read("link/big").await.unwrap(), big);
    assert_eq!(env.read("a/empty").await.unwrap(), b"");
    let listed = env.list(".").await.unwrap();
    let listed: Vec<_> = listed
        .iter()
        .map(|one| (one.name.as_str(), one.kind))
        .collect();
    assert_eq!(listed, [("a", EntryKind::Dir), ("link", EntryKind::Link)]);
    let link = env.stat("link").await.unwrap();
    assert_eq!(
        (link.name.as_str(), link.target.as_deref()),
        ("link", Some("a"))
    );
    env.mkdir("b/c").await.unwrap();
    assert_eq!(env.stat("b/c").await.unwrap().kind, EntryKind::Dir);
    env.rename("a/big", "a/small").await.unwrap();
    let why = env.rename("a/empty", "a/small").await.unwrap_err();
    assert!(why.message.ends_with("a/small is already there"), "{why}");
    env.remove("link").await.unwrap();
    env.remove("a").await.unwrap();
    assert!(!there.at("a").exists());
}

/// A relative path goes through an anchor of the workspace alone, which refuses one that leads
/// out of it, and an absolute one through that of the whole machine.
#[tokio::test(flavor = "multi_thread")]
async fn a_relative_path_never_leads_out_of_the_workspace() {
    let there = there("b").await;
    let work = there.home.work();
    std::fs::write(work.with_file_name("secret"), "secret").unwrap();
    std::os::unix::fs::symlink(work.with_file_name("secret"), there.at("out")).unwrap();

    let why = there.env.read("out").await.unwrap_err();
    assert_eq!(why.kind, "EnvPermissionDenied");
    let left = format!("it leads out of {}", work.display());
    assert!(why.message.ends_with(&left), "{why}");
    let why = there.env.write("out", b"x").await.unwrap_err();
    assert_eq!(why.kind, "EnvPermissionDenied");
    let whole = there.at("out");
    let read = there.env.read(whole.to_str().unwrap()).await.unwrap();

    assert_eq!(read, b"secret");
    let aside = work.with_file_name("aside");
    let written = there.env.write(aside.to_str().unwrap(), b"x").await;
    written.unwrap();
    assert_eq!(std::fs::read(aside).unwrap(), b"x");
    let exports = there.double.asked("anchors.open");
    let exports: Vec<_> = exports
        .iter()
        .map(|one| &one["exports"][0]["real"])
        .collect();
    assert_eq!(exports, ["/", work.to_str().unwrap()]);
}

#[tokio::test(flavor = "multi_thread")]
async fn a_command_runs_there_with_its_variables_and_its_streams_apart() {
    let there = there("b").await;
    there.double.asked.lock().unwrap().clear();
    let (status, out, err) = there.runs("pwd; echo no >&2; cat; exit 3").await.unwrap();
    // It is given none of the daemon's own.
    assert_eq!(there.double.asked("exec.start")[0]["env"], json!({}));
    assert_eq!((status, err.as_str()), (3, "no\n"));
    assert_eq!(out.trim_end(), there.home.work().to_str().unwrap());

    let env = [
        ("SET".to_owned(), Some("a b".to_owned())),
        ("HOME".to_owned(), None),
    ];
    let argv = Command::Script("printf '%s|%s' \"$SET\" \"${HOME-none}\"".into());
    let ran = there.env.exec(argv, None, &env).await.unwrap();
    assert_eq!(ran.stdout, "a b|none");
    let killed = there.runs("kill -9 $$").await.unwrap();
    assert_eq!(killed.0, 137);

    let missing = Command::Argv(vec!["no-such-program".into()]);
    for env in [&env[..], &env[..1]] {
        let why = there
            .env
            .exec(missing.clone(), None, env)
            .await
            .unwrap_err();
        assert!(
            why.message.starts_with("could not run 'no-such-program'"),
            "{why}"
        );
    }
}

/// A command that is over by the time its input is ended is not failed for that, and one nobody
/// says the end of is not taken to have succeeded.
#[tokio::test(flavor = "multi_thread")]
async fn a_command_there_ends_as_it_says_it_did() {
    let there = there("b").await;
    let over = refused(Errno::ESRCH, "exec-1");
    *there.double.denies.lock().unwrap() = Some(("exec.stdin", over));
    there.double.asked.lock().unwrap().clear();
    let (status, out, err) = there.runs("echo out; echo err >&2; exit 3").await.unwrap();
    there.double.hears("exec.stdin").await;
    assert_eq!((status, &*out, &*err), (3, "out\n", "err\n"));

    *there.double.denies.lock().unwrap() = None;
    there.double.ends_unsaid.store(true, Ordering::SeqCst);
    let (status, out, _) = there.runs("echo out").await.unwrap();
    assert_eq!((status, &*out), (1, "out\n"));
}

/// What a command writes that is no text is replaced, here and there, and the rest of it is read.
#[tokio::test(flavor = "multi_thread")]
async fn what_a_command_writes_need_not_be_text() {
    let there = there("b").await;
    let here = here().await;
    for env in [&there.env, &here.env] {
        let writes = Command::Script(r"printf '\377\376 ok'; printf '\377 no' >&2".into());
        let ran = env.exec(writes, None, &[]).await.unwrap();
        assert_eq!(ran.status, 0);
        assert_eq!(ran.stdout, "\u{fffd}\u{fffd} ok");
        assert_eq!(ran.stderr, "\u{fffd} no");
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn a_command_past_its_limit_is_killed_there_with_what_it_started() {
    let there = there("b").await;
    let script = Command::Script("sleep 60 & echo $! >pid; echo said; wait".into());

    let limit = Some(Duration::from_millis(700));
    let why = there.env.exec(script, limit, &[]).await.unwrap_err();

    assert_eq!(why.kind, "EnvCommandTimeout");
    assert_eq!(why.fields["stdout"], "said\n");
    ends(there.home.pid("pid").await).await;
}

#[tokio::test(flavor = "multi_thread")]
async fn a_lost_connection_is_said_and_made_again() {
    let there = there("b").await;
    there.env.write("file", b"held").await.unwrap();
    let opened = there.double.asked("anchors.open").len();
    there.double.breaks();

    let why = there.env.stat("file").await.unwrap_err();
    assert_eq!(why.kind, "EnvConnectionError");
    assert!(!there.env.available());
    let there_is = there.env.stat("file").await.unwrap();

    assert_eq!(there_is.size, 4);
    assert_eq!(there.double.asked("anchors.open").len(), opened + 1);
    assert_eq!(there.env.read("file").await.unwrap(), b"held");

    // Nor is it lost for good where making it again failed once.
    there.double.breaks();
    *there.double.refuses.lock().unwrap() = Some(gone("no route to host"));
    for _ in 0..2 {
        let why = there.env.stat("file").await.unwrap_err();
        assert_eq!(why.kind, "EnvConnectionError");
    }
    *there.double.refuses.lock().unwrap() = None;
    assert_eq!(there.env.stat("file").await.unwrap().size, 4);
}

/// What was running over a connection that went is heard to have ended with it after another was
/// made, which goes on.
#[tokio::test(flavor = "multi_thread")]
async fn a_connection_that_went_does_not_take_the_next_with_it() {
    let there = there("b").await;
    let env = there.env.clone();
    let before = tokio::spawn(async move {
        let waits = Command::Script("echo $$ >pid; sleep 60".into());
        env.exec(waits, None, &[]).await.map(|_| ())
    });
    let pid = there.home.pid("pid").await;
    let cut = there.double.cuts();
    there.env.stat("pid").await.unwrap_err();
    there.env.stat("pid").await.unwrap();
    let opened = there.double.asked("anchors.open").len();

    drop(cut);
    let why = before.await.unwrap().unwrap_err();
    assert_eq!(why.kind, "EnvConnectionError");
    assert!(there.env.available());
    there.env.stat("pid").await.unwrap();

    assert_eq!(there.double.asked("anchors.open").len(), opened);
    let _ = nix::sys::signal::killpg(nix::unistd::Pid::from_raw(pid), Signal::SIGKILL);
}

#[tokio::test(flavor = "multi_thread")]
async fn a_machine_that_cannot_be_reached_says_why() {
    let double = Arc::<Double>::default();
    let over: Arc<dyn Controller> = Arc::new(Over(double.clone()));
    let home = Home::with(MACHINES, Some(over));

    *double.refuses.lock().unwrap() = Some(gone("no route to host"));
    let why = home.refuses(&home.spec("b")).await;
    assert_eq!(why.kind, "EnvConnectionError");
    let said = "could not reach b over the double driver: no route to host";
    assert_eq!(why.message, said);

    let nowhere = "ssh: Could not resolve hostname box: Name or service not known";
    *double.refuses.lock().unwrap() = Some(gone(nowhere));
    let why = home.refuses(&home.spec("b")).await;
    assert_eq!(why.kind, "EnvUnavailable");
    assert_eq!(why.message, format!("there is no ssh host b: {nowhere}"));
}

#[tokio::test(flavor = "multi_thread")]
async fn a_workdir_that_is_not_there_is_unavailable() {
    let double = Arc::<Double>::default();
    let home = Home::with(MACHINES, Some(Arc::new(Over(double))));

    let why = home.refuses(&format!("{}/gone", home.spec("b"))).await;

    assert_eq!(why.kind, "EnvUnavailable");
    let at = home.work().join("gone");
    assert!(why.message.contains(at.to_str().unwrap()), "{why}");
}

/// A link is followed to the directory it leads to, one that leads to itself to none.
#[tokio::test(flavor = "multi_thread")]
async fn a_workdir_is_a_link_to_a_directory_and_to_nothing_else() {
    let there = there("b").await;
    std::os::unix::fs::symlink(".", there.at("here")).unwrap();
    std::os::unix::fs::symlink("loop", there.at("loop")).unwrap();
    let spec = |name: &str| format!("{}/{name}", there.home.spec("b"));

    let env = there.home.envs.open(&spec("here")).await.unwrap();
    let why = there.home.refuses(&spec("loop")).await;

    assert!(env.available());
    assert_eq!(why.kind, "EnvUnavailable");
    there.double.is_mac.store(true, Ordering::SeqCst);
    for spec in ["double@b/tmp", "double@b/private/tmp"] {
        assert!(there.home.envs.open(spec).await.unwrap().available());
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn a_terminal_there_is_typed_at_resized_and_killed() {
    let there = there("b").await;
    let argv = ["bash", "--norc", "--noprofile"]
        .map(str::to_owned)
        .to_vec();
    let pty = there.env.pty(Some(argv.clone()), 90, 30).await.unwrap();

    pty.write(b"stty size; pwd\n").await;
    let said = says(&pty, there.home.work().to_str().unwrap()).await;
    assert!(said.contains("30 90"), "{said}");
    pty.resize(70, 20).await;
    pty.write(b"stty size\n").await;
    says(&pty, "20 70").await;
    pty.write(b"exit 5\n").await;
    assert_eq!(pty.wait().await, 5);

    let pty = there.env.pty(Some(argv), 80, 24).await.unwrap();
    pty.write(b"echo $$ >pid\n").await;
    let pid = there.home.pid("pid").await;
    pty.kill().await;
    assert_eq!(pty.wait().await, 137);
    ends(pid).await;
}

/// A machine is asked to read no more of a terminal nobody reads here, and to go on once somebody
/// does, and none of what it wrote is lost.
#[tokio::test(flavor = "multi_thread")]
async fn a_terminal_nobody_reads_is_held_there() {
    let there = there("b").await;
    let argv = [
        "sh",
        "-c",
        "head -c 3000000 /dev/zero | tr '\\0' x; echo; echo end",
    ];
    let argv = argv.map(str::to_owned).to_vec();
    let pty = there.env.pty(Some(argv), 80, 24).await.unwrap();
    let holds = || there.double.asked("exec.hold");
    let holds = || {
        holds()
            .iter()
            .map(|one| one["held"] == true)
            .collect::<Vec<_>>()
    };
    soon(async {
        while holds() != [true] {
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
    })
    .await;
    let over = tokio::time::timeout(Duration::from_millis(100), pty.wait()).await;
    assert!(over.is_err(), "it ended with what it wrote unread");

    let held = soon(reads(&pty)).await;
    assert_eq!(pty.wait().await, 0);

    assert_eq!(held.iter().filter(|one| **one == b'x').count(), 3_000_000);
    assert!(held.ends_with(b"end\r\n"));
    // Each time it was held, it was let go on.
    let each: Vec<_> = holds().chunks(2).map(<[bool]>::to_vec).collect();
    assert!(each.iter().all(|one| one == &[true, false]), "{each:?}");
}

#[tokio::test(flavor = "multi_thread")]
async fn closing_kills_what_runs_there_and_lets_go_of_every_anchor() {
    let there = there("b").await;
    there.env.write("file", b"x").await.unwrap();
    let env = there.env.clone();
    let script = Command::Script("echo $$ >pid; sleep 60".into());
    let running = tokio::spawn(async move { env.exec(script, None, &[]).await });
    let pid = there.home.pid("pid").await;

    there.env.close().await;

    let why = running.await.unwrap().unwrap_err();
    assert!(
        why.message
            .ends_with("was killed: its environment was closed"),
        "{why}"
    );
    ends(pid).await;
    // The one of what was killed is let go of beside what is waited for here.
    let opened = there.double.asked("anchors.open").len();
    let closed = || there.double.asked("anchors.close").len();
    let until = Instant::now() + Duration::from_secs(10);
    while closed() < opened && Instant::now() < until {
        tokio::time::sleep(Duration::from_millis(20)).await;
    }
    assert_eq!(closed(), opened);
    there.env.close().await;
    assert_eq!(closed(), opened);
    assert!(there.env.read("file").await.is_err());
    assert!(!there.env.available());
}

/// What a machine has no program for is not among what an environment on it can do.
#[tokio::test(flavor = "multi_thread")]
async fn a_machine_serves_what_it_has_the_programs_of() {
    let double = Arc::<Double>::default();
    let bin = tempfile::TempDir::new().unwrap();
    for one in std::fs::read_dir("/usr/bin").unwrap().flatten() {
        if !["git", "bash"].contains(&&*one.file_name().to_string_lossy()) {
            std::os::unix::fs::symlink(one.path(), bin.path().join(one.file_name())).unwrap();
        }
    }
    *double.path.lock().unwrap() = Some(bin.path().to_str().unwrap().to_owned());
    let over: Arc<dyn Controller> = Arc::new(Over(double));
    let home = Home::with(MACHINES, Some(over));

    let env = home.envs.open(&home.spec("b")).await.unwrap();

    let can = env.capabilities();
    let can: Vec<_> = can.iter().map(String::as_str).collect();
    let kept = [
        "FilesEnvMixin",
        "ScratchDirEnvMixin",
        "ShellEnvMixin",
        "SubdirEnvMixin",
        "TemporaryClonedDirEnvMixin",
    ];
    assert_eq!(can, kept);
    let why = env.worktree(None, Some("../tree")).await.err().unwrap();
    assert_eq!(why.kind, "WorktreeError");
    assert!(why.message.contains("git is not installed"), "{why}");
}

/// A connection that went is no failure of what was asked for over it.
#[tokio::test(flavor = "multi_thread")]
async fn a_lost_connection_is_not_a_scratch_error() {
    let there = there("b").await;
    there.double.breaks();

    let why = there.env.scratch("id").await.err().unwrap();

    assert_eq!(why.kind, "EnvConnectionError");
}

#[tokio::test(flavor = "multi_thread")]
async fn what_is_derived_there_is_worked_in_and_removed() {
    let there = there("b").await;
    let env = &there.env;
    env.write("file", b"one").await.unwrap();
    there
        .runs("git init -q; git add .; git -c user.name=x -c user.email=x commit -qm one")
        .await
        .unwrap();

    let copy = env.temp_clone("id", "me").await.unwrap();
    copy.write("file", b"two").await.unwrap();
    let busy = env.temp_clone("id", "other").await.err().unwrap();
    assert_eq!(busy.kind, "TempCloneBusy");
    let tree = env.worktree(None, Some("../tree")).await.unwrap();
    assert_eq!(tree.read("file").await.unwrap(), b"one");
    let scratch = env.scratch("id").await.unwrap();
    scratch.write("file", b"x").await.unwrap();
    let sub = env.subdir("sub").await.unwrap();
    assert_eq!(sub.read("../file").await.unwrap(), b"one");
    let ran = sub.exec(Command::Script("pwd".into()), None, &[]).await;
    assert!(ran.unwrap().stdout.ends_with("/sub\n"));
    env.destroy_scratch("id").await.unwrap();
    env.destroy_temp_clone("id").await.unwrap();

    let gone = |one: &Arc<dyn EnvDriver>| !std::path::Path::new(one.workdir()).exists();
    assert!(gone(&copy) && gone(&scratch) && !gone(&tree));
    let kept = env.snapshot(Some("one")).await.unwrap();
    env.write("file", b"three").await.unwrap();
    env.rewind(&kept, true).await.unwrap();
    assert_eq!(env.read("file").await.unwrap(), b"one");
}

/// A sandbox at the target `exec` is reached by the command its driver's manifest
/// names, which a command's input, output and status go through as they are.
#[tokio::test(flavor = "multi_thread")]
async fn a_target_of_exec_is_the_command_of_the_manifest() {
    let there = there("e").await;

    let target = there.double.asked("anchors.open")[0]["target"].clone();
    let target = target.as_str().unwrap();
    let (scheme, argv) = target.split_once('?').unwrap();
    assert!(scheme.starts_with("exec://"), "{target}");
    let argv = argv.split('&').map(|one| {
        let one = one.strip_prefix("argv=").unwrap();
        percent_decode_str(one).decode_utf8().unwrap().into_owned()
    });
    let argv: Vec<String> = argv.collect();
    let handle = there.home.heard("env.open")[0]["request"]["name"].clone();
    assert_eq!(Value::from(argv[argv.len() - 2].clone()), handle);
    assert_eq!(argv.last().unwrap(), "--");
    let mut child = tokio::process::Command::new(&argv[0])
        .args(&argv[1..])
        .args(["sh", "-c", "printf %s $SANDBOX; cat; echo no >&2; exit 7"])
        .current_dir("/")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    child
        .stdin
        .take()
        .unwrap()
        .write_all(b"\x00in")
        .await
        .unwrap();
    let ran = child.wait_with_output().await.unwrap();

    let handle = handle.as_str().unwrap();
    assert_eq!(ran.stdout, format!("{handle}\0in").into_bytes());
    assert_eq!(
        (ran.stderr.as_slice(), ran.status.code()),
        (&b"no\n"[..], Some(7))
    );
}

/// A driver whose manifest names no such command reaches nothing at `exec`, and
/// what it brought up for that is taken down.
#[tokio::test(flavor = "multi_thread")]
async fn a_target_of_exec_no_manifest_names_a_command_for_is_refused() {
    let (home, double) = machines();
    let at = home.driver("double").join("hmz.toml");
    let manifest = std::fs::read_to_string(&at).unwrap();
    let named = |one: &&str| !one.starts_with("exec-command");
    let manifest: Vec<&str> = manifest.lines().filter(named).collect();
    std::fs::write(at, manifest.join("\n")).unwrap();

    let why = home.refuses(&home.spec("e")).await;

    assert_eq!(why.kind, "EnvError");
    assert!(why.message.contains("has no exec"), "{why}");
    assert!(double.asked("anchors.open").is_empty());
    assert_eq!(home.heard("env.close").len(), 1);
}

/// A machine said to have no GPU for whoever opened it has none, whatever it
/// reports, and has those it reports where nothing was said.
#[tokio::test(flavor = "multi_thread")]
async fn a_machine_lent_without_its_gpus_has_none() {
    let double = Arc::<Double>::default();
    let bin = tempfile::TempDir::new().unwrap();
    let smi = bin.path().join("nvidia-smi");
    let two = "echo 0, GPU-a, 24576\necho 1, GPU-b, 24576\n";
    script(&smi, two);
    let path = format!("{}:/usr/bin:/bin", bin.path().display());
    *double.path.lock().unwrap() = Some(path);
    let over: Arc<dyn Controller> = Arc::new(Over(double));
    let none = "[machines.double.n.sandbox]\ntarget = \"ssh://box\"\nmanaged = false\n\
                [machines.double.n.sandbox.resources]\ngpu_count = 0\n";
    let home = Home::with(&format!("{MACHINES}{none}"), Some(over));

    let all = home.envs.open(&home.spec("b")).await.unwrap();
    let none = home.envs.open(&home.spec("n")).await.unwrap();

    assert_eq!((all.hardware().gpus, none.hardware().gpus), (2, 0));
}

/// Nothing is answered for a machine there is no way to.
#[tokio::test(flavor = "multi_thread")]
async fn without_a_controller_another_machine_is_unavailable() {
    let home = Home::new(MACHINES);

    let why = home.refuses(&home.spec("m")).await;

    assert_eq!(why.kind, "EnvUnavailable");
    assert_eq!(home.heard("env.close").len(), 1);
}

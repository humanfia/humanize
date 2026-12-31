//! What nobody waits for any more: it is dead before anything that is to come after it is done.
//! Looked at at once, on a runtime of one thread, where nothing else gets on in between.

use std::fs;
use std::future::poll_fn;
use std::path::Path;
use std::process::Command as Program;
use std::sync::Arc;
use std::task::Poll;
use std::time::{Duration, Instant};

use hmz_daemon::seam::env::{Command, EnvDriver};
use hmz_daemon::seam::reach::{Controller, Envs};

use crate::common::processes::APART;
use crate::common::pythons::script;
use crate::controller::{Double, Over};
use crate::home::{Home, LONG, ends, gives_up, is_gone, rewound, soon};

const MACHINES: &str = "
[machines.double.b.sandbox]
target = \"ssh://box\"
managed = false
";
const LATE: Duration = Duration::from_millis(300);
/// The first process of a command, which it is over with.
const LEADS: &str = "ps -o pgid= -p $$";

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
    double.is_late("exec.signal", LATE);
    (home, env, double)
}

/// Has a program of the machine say the pid of the command it is run for, and go on for ever.
fn stalls(home: &Home, double: &Double, program: &str) {
    let bin = home.work().with_file_name("bin");
    let pid = home.work().join("pid");
    let said = format!("{LEADS} >'{}'\nexec sleep 60", pid.display());
    script(&bin.join(program), &said);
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
    let until = Instant::now() + LONG;
    while Instant::now() < until {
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
    // Nor is one left that git keeps for good, as one still being made.
    let kept = fs::read_dir(work.join(".git/worktrees"));
    assert_eq!(kept.map_or(0, Iterator::count), 0);
}

/// A run stopped as it rewinds leaves the repository as one git goes on in.
#[tokio::test]
async fn a_rewind_here_leaves_no_lock_behind() {
    let (home, env) = here().await;
    let work = home.work();
    git(&work, &["init", "-q"]);
    fs::write(work.join(".gitattributes"), "file filter=slow\n").unwrap();
    fs::write(work.join("file"), "held").unwrap();
    git(&work, &["add", "."]);
    git(&work, &["commit", "-qm", "one"]);
    fs::write(work.join("file"), "changed").unwrap();
    let pid = work.with_file_name("pid");
    let slow = format!("{LEADS} >'{}'; exec sleep 60", pid.display());
    git(&work, &["config", "filter.slow.smudge", &slow]);

    let pid = gives_up(env.rewind("HEAD", true), home.pid("../pid")).await;
    soon(env.close()).await;

    assert!(is_gone(pid));
    assert_eq!(beside_the_index(&work), [""; 0]);
    git(&work, &["add", "."]);
}

/// Nor where it is stopped in the instant it has the index locked, there or anywhere.
#[tokio::test]
async fn a_rewind_there_lets_go_of_the_lock_it_has() {
    let (home, env, double) = there().await;
    let work = home.work();
    git(&work, &["init", "-q"]);
    fs::write(work.join("file"), "held").unwrap();
    git(&work, &["add", "."]);
    git(&work, &["commit", "-qm", "one"]);
    stalls(&home, &double, "mv");
    let held = async {
        let pid = home.pid("pid").await;
        assert!(beside_the_index(&work).contains(&"index.lock".to_owned()));
        pid
    };

    let pid = gives_up(env.rewind("HEAD", true), held).await;
    soon(env.close()).await;

    assert!(is_gone(pid));
    assert_eq!(beside_the_index(&work), [""; 0]);
}

/// Nor where git heeds nothing but being killed, by which nothing takes away what it held.
#[tokio::test]
async fn a_rewind_that_had_to_be_killed_leaves_no_lock() {
    for is_there in [false, true] {
        let (home, env) = if is_there {
            let (home, env, _double) = there().await;
            (home, env)
        } else {
            here().await
        };
        let work = home.work();
        git(&work, &["init", "-q"]);
        fs::write(work.join(".gitattributes"), "file filter=slow\n").unwrap();
        fs::write(work.join("file"), "held").unwrap();
        git(&work, &["add", "."]);
        git(&work, &["commit", "-qm", "one"]);
        fs::write(work.join("file"), "changed").unwrap();
        let pid = work.with_file_name("pid");
        // A stopped process hears of no signal but the one.
        let slow = format!(
            "{LEADS} >'{}'; kill -STOP $PPID; exec sleep 60",
            pid.display()
        );
        git(&work, &["config", "filter.slow.smudge", &slow]);

        let pid = gives_up(env.rewind("HEAD", true), home.pid("../pid")).await;
        soon(env.close()).await;

        assert!(is_gone(pid));
        assert!(!work.join(".git/index.lock").exists(), "{is_there}");
        git(&work, &["add", "file"]);
    }
}

/// What there is of a rewind, or of any git, beside the index of a repository.
fn beside_the_index(work: &Path) -> Vec<String> {
    let all = fs::read_dir(work.join(".git")).unwrap();
    all.map(|one| one.unwrap().file_name().into_string().unwrap())
        .filter(|one| one.starts_with("index."))
        .collect()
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

/// One nobody was told of yet, since it was given up as it was being started, is killed once
/// it is known.
#[tokio::test]
async fn a_command_there_that_was_being_started_is_killed_once_it_is_known() {
    let (home, env, double) = there().await;
    double.is_late("exec.start", LATE);

    let pid = gives_up(env.exec(lasting(), None, &[]), home.pid("pid")).await;

    ends(pid).await;
}

/// Closing does not wait for an answer that may never come: it closes the road there, which ends
/// what was started over it.
#[tokio::test]
async fn closing_waits_for_no_answer_of_a_machine_that_gives_none() {
    let never = Duration::from_secs(600);
    for method in ["exec.start", "fs.mkdir", "anchors.open"] {
        let (home, env, double) = there().await;
        double.is_late(method, never);
        let asked = env.clone();
        let waiting = match method {
            "exec.start" => tokio::spawn(async move {
                let ran = asked.exec(lasting(), None, &[]).await;
                ran.map(drop)
            }),
            "fs.mkdir" => tokio::spawn(async move { asked.scratch("id").await.map(drop) }),
            _ => {
                double.breaks();
                let lost = soon(env.exec(lasting(), None, &[])).await;
                assert_eq!(lost.unwrap_err().kind, "EnvConnectionError");
                tokio::spawn(async move { asked.exec(lasting(), None, &[]).await.map(drop) })
            }
        };
        let asks = double.asked(method).len();
        soon(async {
            while double.asked(method).len() == asks {
                tokio::time::sleep(Duration::from_millis(10)).await;
            }
        })
        .await;

        let began = Instant::now();
        soon(env.close()).await;

        assert!(began.elapsed() < Duration::from_secs(5), "{method}");
        assert!(soon(waiting).await.unwrap().is_err(), "{method}");
        if method == "exec.start" {
            ends(home.pid("pid").await).await;
        }
    }
}

/// Waits until a machine is asked something once more than it was.
async fn asks(double: &Double, method: &str, was: usize) {
    soon(async {
        while double.asked(method).len() <= was {
            tokio::time::sleep(Duration::from_millis(5)).await;
        }
    })
    .await;
}

/// Loses the machine, late to be reached again; answers what waits until it is being reached.
async fn goes(env: &Arc<dyn EnvDriver>, double: &Double) -> impl Future<Output = i32> {
    double.breaks();
    let lost = soon(env.read("/etc/hosts")).await.unwrap_err();
    assert_eq!(lost.kind, "EnvConnectionError");
    double.is_late("anchors.open", LATE);
    let opened = double.asked("anchors.open").len();
    async move {
        asks(double, "anchors.open", opened).await;
        0
    }
}

/// Gives up what is asked for, or closes its environment, as the machine is being reached; and
/// waits until it is long back.
async fn leaves(
    env: &Arc<dyn EnvDriver>,
    closes: bool,
    asking: impl Future<Output = ()> + Send + 'static,
    again: impl Future<Output = i32>,
) {
    if closes {
        let asking = tokio::spawn(asking);
        soon(again).await;
        soon(env.close()).await;
        soon(asking).await.unwrap();
    } else {
        gives_up(asking, again).await;
    }
    tokio::time::sleep(LATE * 3).await;
}

/// What a machine that is reached again is not asked for: what was given up, or whose environment
/// was closed, while it was not reached.
#[tokio::test]
async fn nothing_given_up_is_done_once_the_machine_is_back() {
    for closes in [false, true] {
        for what in ["exec", "pty"] {
            let (home, env, double) = there().await;
            let made = home.work().join("made");
            let again = goes(&env, &double).await;
            let said = "echo x >made";
            let argv = ["sh", "-c", said].map(str::to_owned).to_vec();
            let asked = env.clone();
            let asking = async move {
                match what {
                    "exec" => drop(asked.exec(Command::Argv(argv), None, &[]).await),
                    _ => drop(asked.pty(Some(argv), 80, 24).await),
                }
            };
            leaves(&env, closes, asking, again).await;

            assert!(!made.exists(), "{what}, {closes}");
            let started = double.asked("exec.start");
            let ours = |one: &&serde_json::Value| one["argv"].to_string().contains(said);
            assert_eq!(started.iter().filter(ours).count(), 0, "{what}, {closes}");
        }
    }
}

/// It is looked at twice before it is removed, and the machine goes at either.
#[tokio::test]
async fn nothing_given_up_is_removed_once_the_machine_is_back() {
    for closes in [false, true] {
        for looks in [0, 1] {
            let (home, env, double) = there().await;
            fs::write(home.work().join("file"), "held").unwrap();
            double.is_late("fs.stat", LATE);
            let was = double.asked("fs.stat").len();
            let asked = env.clone();
            let mut asking = Box::pin(async move { drop(asked.remove("file").await) });
            tokio::select! {
                () = &mut asking => panic!("it was over before it was given up"),
                () = asks(&double, "fs.stat", was + looks) => {}
            }
            let again = goes(&env, &double).await;

            leaves(&env, closes, asking, again).await;

            assert!(home.work().join("file").exists(), "{looks}, {closes}");
            assert!(double.asked("fs.unlink").is_empty(), "{looks}, {closes}");
        }
    }
}

/// The machine goes while it waits for another to be done with the directory.
#[tokio::test]
async fn no_scratch_directory_given_up_is_made_once_the_machine_is_back() {
    for closes in [false, true] {
        let (_home, env, double) = there().await;
        double.is_late("fs.mkdir", LATE);
        let was = double.asked("fs.mkdir").len();
        let first = tokio::spawn({
            let env = env.clone();
            async move { env.scratch("id").await.map(drop) }
        });
        asks(&double, "fs.mkdir", was).await;
        let asked = env.clone();
        let mut asking = Box::pin(async move { drop(asked.scratch("id").await) });
        assert!(poll_fn(|cx| Poll::Ready(asking.as_mut().poll(cx).is_pending())).await);
        let again = goes(&env, &double).await;

        leaves(&env, closes, asking, again).await;

        soon(first).await.unwrap().unwrap();
        assert_eq!(double.asked("fs.mkdir").len(), was + 1, "{closes}");
    }
}

/// Killed once its start is answered, for which closing waits a while: the road there stays open
/// where the environment is a derived one.
#[tokio::test]
async fn what_was_being_started_there_is_dead_as_closing_is_over() {
    for derived in [false, true] {
        for what in ["exec", "pty"] {
            let (home, env, double) = there().await;
            let closes = match derived {
                true => soon(env.subdir(".")).await.unwrap(),
                false => env.clone(),
            };
            double.is_late("exec.start", LATE);
            let asked = closes.clone();
            let waiting = tokio::spawn(async move {
                let argv = ["sh", "-c", "echo $$ >pid; sleep 60"];
                let argv = argv.map(str::to_owned).to_vec();
                match what {
                    "exec" => asked.exec(lasting(), None, &[]).await.map(drop),
                    _ => asked.pty(Some(argv), 80, 24).await.map(drop),
                }
            });
            let pid = home.pid("pid").await;

            soon(closes.close()).await;

            assert!(is_gone(pid), "{what}, {derived}");
            assert!(soon(waiting).await.unwrap().is_err(), "{what}, {derived}");
        }
    }
}

/// As for whoever gives it up and goes on where giving up is waiting for the end.
#[tokio::test]
async fn a_command_given_up_is_dead_before_anything_else_is_done() {
    for what in ["exec", "rewind", "write", "read", "remove", "worktree"] {
        let (home, env, _double) = there().await;
        let work = home.work();
        git(&work, &["init", "-q"]);
        fs::write(work.join("file"), "held").unwrap();
        git(&work, &["add", "."]);
        git(&work, &["commit", "-qm", "one"]);
        let sub = soon(env.subdir(".")).await.unwrap();
        let pid = gives_up(env.exec(lasting(), None, &[]), home.pid("pid")).await;

        // Here, or in one that is derived from it.
        let env = if what == "write" { sub } else { env };
        let done = async {
            match what {
                "exec" => env
                    .exec(Command::Script(":".into()), None, &[])
                    .await
                    .map(drop),
                "rewind" => env.rewind("HEAD", true).await,
                "write" => env.write("other", b"held").await,
                "read" => env.read("file").await.map(drop),
                "remove" => env.remove("file").await,
                _ => env.worktree(None, None).await.map(drop),
            }
        };
        rewound(done).await.unwrap();

        assert!(is_gone(pid), "{what}");
    }
}

/// Nor is anybody told that an environment is closed before what was given up in it is dead.
#[tokio::test]
async fn a_command_given_up_is_dead_before_a_closing_environment_answers() {
    let (home, env, _double) = there().await;
    let pid = gives_up(env.exec(lasting(), None, &[]), home.pid("pid")).await;
    let mut closes = env.close();
    assert!(poll_fn(|cx| Poll::Ready(closes.as_mut().poll(cx).is_pending())).await);

    soon(env.stat(".")).await.unwrap_err();

    assert!(is_gone(pid));
    soon(closes).await;
}

/// It is dead, but not known to be until what it left running lets go of what it wrote to: that
/// holds up the environment it was given up in, and no other of the machine.
#[tokio::test]
async fn a_command_given_up_holds_up_no_other_environment() {
    let (home, env, _double) = there().await;
    let (one, other) = (
        soon(env.subdir("one")).await,
        soon(env.subdir("other")).await,
    );
    let (one, other) = (one.unwrap(), other.unwrap());
    let said = format!("{APART} sh -c 'echo $$ >pid; exec sleep 60' & wait");
    let left = gives_up(
        one.exec(Command::Script(said), None, &[]),
        home.pid("one/pid"),
    );
    let left = left.await;
    let mut held = one.read("pid");
    assert!(poll_fn(|cx| Poll::Ready(held.as_mut().poll(cx).is_pending())).await);

    let began = Instant::now();
    for free in [&other, &env] {
        soon(free.write("file", b"held")).await.unwrap();
        let ran = soon(free.exec(Command::Script(":".into()), None, &[])).await;
        assert_eq!(ran.unwrap().status, 0);
    }
    let took = began.elapsed();
    let waits = poll_fn(|cx| Poll::Ready(held.as_mut().poll(cx).is_pending())).await;

    let left = nix::unistd::Pid::from_raw(left);
    nix::sys::signal::kill(left, nix::sys::signal::Signal::SIGKILL).unwrap();
    // Held up, they would have waited for as long as a command that was killed may: ten seconds.
    assert!(took < Duration::from_secs(8), "{took:?}");
    assert!(waits);
    soon(held).await.unwrap();
}

/// Neither a command that is still wanted, nor one that was given up as it was being started and
/// that no answer came for.
#[tokio::test]
async fn nothing_else_is_waited_for() {
    let (home, env, double) = there().await;
    let asked = env.clone();
    let wanted = tokio::spawn(async move { asked.exec(lasting(), None, &[]).await.map(drop) });
    let pid = home.pid("pid").await;
    double.is_late("exec.start", Duration::from_secs(600));
    let was = double.asked("exec.start").len();
    let again = async {
        asks(&double, "exec.start", was).await;
        0
    };
    gives_up(env.exec(lasting(), None, &[]), again).await;

    let began = Instant::now();
    soon(env.write("other", b"held")).await.unwrap();

    // Waited for, either would have held it up until it was given up on, after twenty seconds.
    assert!(began.elapsed() < Duration::from_secs(8));
    assert!(!is_gone(pid));
    soon(env.close()).await;
    assert!(soon(wanted).await.unwrap().is_err());
    soon(double.is_quiet()).await;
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
        // Once, so that it is asked for, and not again, so that it hears nothing of it.
        let polled = poll_fn(|cx| Poll::Ready(opening.as_mut().poll(cx).is_pending()));
        assert!(polled.await);
        let pid = home.pid("pid").await;

        drop(opening);

        ends(pid).await;
    }
}

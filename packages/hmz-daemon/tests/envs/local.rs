//! Directories of this machine: what random trees do not show of them, which
//! `tests/envs_compared.rs` holds to what the Python daemon did.

use std::fs;
use std::os::unix::fs::{PermissionsExt, symlink};
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};

use hmz_daemon::seam::Failure;
use hmz_daemon::seam::env::{Command, EnvDriver, Ran};
use hmz_daemon::seam::reach::Envs;
use nix::sys::signal::{Signal, killpg};
use nix::unistd::Pid;
use proptest::prelude::*;

use crate::common::processes::APART;
use crate::common::pythons::copied;
use crate::home::{Home, ends, is_gone, reads, says, soon};

fn script(said: &str) -> Command {
    Command::Script(said.to_owned())
}

pub struct Here {
    pub home: Home,
    pub env: Arc<dyn EnvDriver>,
}

pub async fn here() -> Here {
    let home = Home::new("");
    let env = home.envs.local(&home.work()).await.unwrap();
    Here { home, env }
}

impl Here {
    pub fn at(&self, name: &str) -> PathBuf {
        self.home.work().join(name)
    }
}

pub async fn runs(env: &Arc<dyn EnvDriver>, said: &str) -> Result<Ran, Failure> {
    env.exec(script(said), None, &[]).await
}

#[tokio::test(flavor = "multi_thread")]
async fn it_is_named_by_nothing_and_placed_on_this_machine() {
    let here = here().await;

    let placement = here.env.placement();

    assert_eq!((here.env.driver(), here.env.provider()), ("local", ""));
    assert_eq!(placement.env, "");
    assert_eq!(placement.wire.driver, "local");
    assert_eq!(placement.wire.workdir, here.home.work().to_str().unwrap());
    assert_eq!(placement.wire.anchor, None);
    let has = here.env.hardware();
    assert!(has.cpus >= 1 && has.memory > 0);
    assert!(here.env.available());
    fs::remove_dir(here.home.work()).unwrap();
    assert!(!here.env.available());
}

#[tokio::test(flavor = "multi_thread")]
async fn a_command_has_the_variables_it_is_given_and_none_that_is_unset() {
    let here = here().await;
    let env = [
        ("SET".to_owned(), Some("a b".to_owned())),
        ("PATH".to_owned(), Some("/usr/bin:/bin".to_owned())),
        ("HOME".to_owned(), None),
    ];

    let ran = here
        .env
        .exec(
            script("printf '%s|%s' \"$SET\" \"${HOME-none}\""),
            None,
            &env,
        )
        .await;

    assert_eq!(ran.unwrap().stdout, "a b|none");
    // The system is asked to run it, and no shell where it does not.
    fs::write(here.at("written"), "echo no").unwrap();
    fs::set_permissions(here.at("written"), fs::Permissions::from_mode(0o755)).unwrap();
    copied(&here.at("written"), &here.at("words"));
    let words = Command::Argv(vec!["./words".into()]);
    let why = here.env.exec(words, None, &[]).await.unwrap_err();
    assert!(why.message.ends_with("Exec format error"), "{why}");
    let why = here.env.exec(Command::Argv(Vec::new()), None, &[]).await;
    let why = why.unwrap_err();
    assert_eq!(why.kind, "ValueError");
    assert_eq!(why.message, "a command to run is at least a program");
}

/// A command past its limit is killed with everything it started, and says what it wrote.
#[tokio::test(flavor = "multi_thread")]
async fn a_command_past_its_limit_is_killed_with_all_it_started() {
    let here = here().await;
    let said = "sleep 60 & echo $! >pid; echo out; echo err >&2; wait";

    let limit = Some(Duration::from_millis(500));
    let why = here.env.exec(script(said), limit, &[]).await.unwrap_err();

    assert_eq!(why.kind, "EnvCommandTimeout");
    let work = here.home.work();
    let message = format!(
        "the script '{said}' ran past its timeout of 0.5s in {}, and was killed",
        work.display()
    );
    assert_eq!(why.message, message);
    assert_eq!(
        (&why.fields["stdout"], &why.fields["stderr"]),
        (&"out\n".into(), &"err\n".into())
    );
    ends(here.home.pid("pid").await).await;
}

/// One that left its group and holds the output open is not waited on.
#[tokio::test(flavor = "multi_thread")]
async fn a_command_past_its_limit_is_over_though_something_holds_its_output() {
    let here = here().await;
    let said = format!("{APART} sh -c 'echo $$ >pid; exec sleep 60' & sleep 60");

    let began = Instant::now();
    // Long enough for it to have left.
    let limit = Some(Duration::from_secs(3));
    let why = here.env.exec(script(&said), limit, &[]).await.unwrap_err();

    assert_eq!(why.kind, "EnvCommandTimeout");
    assert!(
        began.elapsed() < Duration::from_secs(25),
        "{:?}",
        began.elapsed()
    );
    let left = here.home.pid("pid").await;
    let _ = nix::sys::signal::kill(
        nix::unistd::Pid::from_raw(left),
        nix::sys::signal::Signal::SIGKILL,
    );
}

#[tokio::test(flavor = "multi_thread")]
async fn a_command_nobody_waits_for_any_more_is_killed() {
    let here = here().await;
    let env = here.env.clone();

    let running = tokio::spawn(async move { runs(&env, "echo $$ >pid; sleep 60").await });
    let pid = here.home.pid("pid").await;
    running.abort();

    ends(pid).await;
}

#[tokio::test(flavor = "multi_thread")]
async fn closing_a_derived_one_stops_its_own_commands_and_closing_the_first_all() {
    let here = here().await;
    let sub = here.env.subdir("sub").await.unwrap();
    let (root, within) = (here.env.clone(), sub.clone());
    let one = tokio::spawn(async move { runs(&root, "echo $$ >one; sleep 60").await });
    let two = tokio::spawn(async move { runs(&within, "echo $$ >../two; sleep 60").await });
    let (first, second) = (here.home.pid("one").await, here.home.pid("two").await);

    sub.close().await;
    let why = two.await.unwrap().unwrap_err();
    let killed = "the script 'echo $$ >../two; sleep 60' was killed: its environment was closed";
    assert_eq!(
        (why.kind.as_str(), why.message.as_str()),
        ("EnvError", killed)
    );
    ends(second).await;
    assert!(!one.is_finished());
    here.env.close().await;
    assert!(one.await.unwrap().is_err());
    ends(first).await;

    assert!(!here.env.available());
    assert!(here.env.read("one").await.is_err());
    assert!(sub.read("../one").await.is_err());
}

#[tokio::test(flavor = "multi_thread")]
async fn a_terminal_is_typed_at_resized_and_read_to_its_end() {
    let here = here().await;
    let argv = ["bash", "--norc", "--noprofile"]
        .map(str::to_owned)
        .to_vec();
    let pty = here.env.pty(Some(argv), 90, 30).await.unwrap();

    pty.write(b"stty size; echo $TERM; pwd\n").await;
    let work = here.home.work().to_str().unwrap().to_owned();
    let mut said = says(&pty, &work).await;
    // Before it prompts, bash reads the size of its terminal and sets that again: a new one given
    // in between is lost.
    if !said.rsplit(&work).next().unwrap().contains("$ ") {
        said += &says(&pty, "$ ").await;
    }
    assert!(
        said.contains("30 90") && said.contains("xterm-256color"),
        "{said}"
    );
    pty.resize(70, 20).await;
    pty.write(b"stty size\n").await;
    says(&pty, "20 70").await;
    pty.write(b"seq 20000; exit 5\n").await;
    let mut held = Vec::new();
    loop {
        let read = pty.read().await;
        if read.is_empty() {
            break;
        }
        held.extend(read);
    }

    assert_eq!(pty.wait().await, 5);
    assert!(String::from_utf8_lossy(&held).contains("\r\n20000\r\n"));
    assert_eq!(pty.read().await, b"");
    pty.write(b"nobody hears it").await;
    pty.resize(1, 1).await;
}

/// Killing it takes the jobs a shell put in groups of their own.
#[tokio::test(flavor = "multi_thread")]
async fn a_terminal_is_killed_with_every_job_on_it() {
    let here = here().await;
    let at_home = format!("HOME={}", here.home.work().display());
    let argv = ["env", &at_home, "bash", "--norc", "--noprofile", "-i"]
        .map(str::to_owned)
        .to_vec();
    let pty = here.env.pty(Some(argv), 80, 24).await.unwrap();
    pty.write(b"sleep 60 &\n").await;
    pty.write(b"echo $! >job; echo $$ >shell\n").await;
    let (job, shell) = (here.home.pid("job").await, here.home.pid("shell").await);

    pty.kill().await;

    assert_eq!(pty.wait().await, 137);
    ends(job).await;
    ends(shell).await;
}

/// Nor does a job outlive it that the shell left on it as it ended, however deaf to hangups.
#[tokio::test(flavor = "multi_thread")]
async fn a_terminal_is_killed_with_the_jobs_its_shell_left() {
    let here = here().await;
    let shell = ["bash", "--norc", "--noprofile", "-i"];
    let shell = shell.map(str::to_owned).to_vec();
    let pty = here.env.pty(Some(shell), 80, 24).await.unwrap();
    pty.write(b"(trap '' HUP; sh -c 'echo $PPID' >job; sleep 60; :) &\n")
        .await;
    let job = here.home.pid("job").await;
    // Read meanwhile: a Mac has no shell end before what it wrote is.
    let read = tokio::spawn({
        let pty = pty.clone();
        async move { reads(&pty).await }
    });
    pty.write(b"disown; exit 5\n").await;
    assert_eq!(soon(pty.wait()).await, 5);
    if cfg!(target_os = "macos") {
        // Nor is the terminal there without its shell: it ends, taken from the job, which goes on
        // as one does elsewhere that let go of it itself.
        soon(read).await.unwrap();
        soon(pty.kill()).await;
        assert_eq!(soon(pty.wait()).await, 5);
        assert!(!is_gone(job));
        killpg(Pid::from_raw(job), Signal::SIGKILL).unwrap();
        return ends(job).await;
    }

    soon(pty.kill()).await;

    assert_eq!(soon(pty.wait()).await, 5);
    ends(job).await;
}

/// Starts jobs deaf to hangups. The first stays in the group it was started in, and each other goes
/// from there to one of its own and back, as job control moves one once, for as long as there is a
/// group to go back to. Whoever started them says who they are, and then waits, or ends if it is
/// told to.
const MOVES: &str = "
import os, signal, sys, time
signal.signal(signal.SIGHUP, signal.SIG_IGN)
first, jobs = os.getpid(), []
for one in range(5):
    jobs.append(os.fork())
    if not jobs[-1]:
        until = time.monotonic() + 90
        if not one:
            time.sleep(90)
        while time.monotonic() < until:
            os.setpgid(0, 0)
            try:
                os.setpgid(0, first)
            except OSError:
                time.sleep(0.01)
        os._exit(0)
with open('jobs.new', 'w') as said:
    print(*jobs, file=said)
os.rename('jobs.new', 'jobs')
if sys.argv[1] == 'waits':
    signal.pause()
";

/// REQ-DAEMON-033: nor does one that goes to another group as the terminal is killed, whether what
/// started it is there or has ended.
#[tokio::test(flavor = "multi_thread")]
async fn a_terminal_is_killed_with_the_jobs_that_change_their_group_meanwhile() {
    // A Mac takes the terminal from the jobs of a program that ended, which go on.
    let hows: &[&str] = if cfg!(target_os = "macos") {
        &["waits"]
    } else {
        &["waits", "ends"]
    };
    for how in hows {
        for round in 0..10 {
            let here = here().await;
            let argv = ["python3", "-c", MOVES, how].map(str::to_owned).to_vec();
            let pty = here.env.pty(Some(argv), 80, 24).await.unwrap();
            let said = soon(async {
                loop {
                    if let Ok(said) = fs::read_to_string(here.at("jobs")) {
                        break said;
                    }
                    tokio::time::sleep(Duration::from_millis(5)).await;
                }
            });
            let said = said.await;
            let jobs: Vec<i32> = said
                .split_whitespace()
                .map(|one| one.parse().unwrap())
                .collect();
            if *how == "ends" {
                assert_eq!(soon(pty.wait()).await, 0);
            }

            soon(pty.kill()).await;

            // They were told by then, and a machine with much to do may take a while to end them.
            let until = Instant::now() + Duration::from_secs(10);
            while !jobs.iter().all(|one| is_gone(*one)) && Instant::now() < until {
                tokio::time::sleep(Duration::from_millis(10)).await;
            }
            let left: Vec<_> = jobs.into_iter().filter(|one| !is_gone(*one)).collect();
            for one in &left {
                let _ = nix::sys::signal::kill(Pid::from_raw(*one), Signal::SIGKILL);
            }
            assert!(left.is_empty(), "{left:?} go on in round {round}: {how}");
        }
    }
}

/// Holds a lock in a group of its own by a second thread, once its first has ended.
#[cfg(target_os = "linux")]
const LEAVES: &str = "
import ctypes, fcntl, os, signal, threading, time
if os.fork():
    signal.pause()
os.setpgid(0, 0)
signal.signal(signal.SIGHUP, signal.SIG_IGN)
held = open('held', 'w')
fcntl.flock(held, fcntl.LOCK_EX)
def holds():
    while not open('/proc/self/stat').read().rsplit(') ')[1].startswith('Z'):
        time.sleep(0.01)
    open('job', 'w').write(f'{os.getpid()}\\n')
    time.sleep(90)
threading.Thread(target=holds).start()
exits = 60 if os.uname().machine == 'x86_64' else 93
ctypes.CDLL(None).syscall(exits, 0)
";

/// REQ-DAEMON-033: nor one whose first thread has ended, which Linux says of it as of a process
/// that has.
#[cfg(target_os = "linux")]
#[tokio::test(flavor = "multi_thread")]
async fn a_terminal_is_killed_with_a_job_that_goes_on_without_its_first_thread() {
    use nix::fcntl::{Flock, FlockArg};
    let here = here().await;
    let argv = ["python3", "-c", LEAVES].map(str::to_owned).to_vec();
    let pty = here.env.pty(Some(argv), 80, 24).await.unwrap();
    let job = here.home.pid("job").await;
    let is_held = || {
        let held = fs::File::open(here.at("held")).unwrap();
        Flock::lock(held, FlockArg::LockExclusiveNonblock).is_err()
    };
    assert!(is_held());

    soon(pty.kill()).await;

    let until = Instant::now() + Duration::from_secs(10);
    while is_held() && Instant::now() < until {
        tokio::time::sleep(Duration::from_millis(10)).await;
    }
    let goes_on = is_held();
    if goes_on {
        let _ = nix::sys::signal::kill(Pid::from_raw(job), Signal::SIGKILL);
    }
    assert!(!goes_on, "{job} goes on");
}

#[tokio::test(flavor = "multi_thread")]
async fn a_terminal_with_nothing_to_run_or_nowhere_to_is_refused() {
    let here = here().await;

    for (argv, cols, rows) in [(Some(Vec::new()), 80, 24), (None, 0, 24), (None, 80, 0)] {
        let why = here.env.pty(argv, cols, rows).await.err().unwrap();
        assert_eq!(why.kind, "ValueError");
    }
    let missing = Some(vec!["no-such-program".to_owned()]);
    let why = here.env.pty(missing, 80, 24).await.err().unwrap();
    assert_eq!(why.kind, "EnvFileNotFound");
    fs::remove_dir(here.home.work()).unwrap();
    let why = here.env.pty(None, 80, 24).await.err().unwrap();
    assert_eq!(why.kind, "EnvUnavailable");
}

#[tokio::test(flavor = "multi_thread")]
async fn one_copy_is_made_however_many_ask_at_once() {
    let here = here().await;
    here.env.write("file", b"held").await.unwrap();

    let asked = (0..8).map(|_| here.env.temp_clone("id", "me"));
    let made = futures_util::future::join_all(asked).await;

    let made: Vec<_> = made.into_iter().map(|one| one.unwrap()).collect();
    assert!(made.iter().all(|one| one.workdir() == made[0].workdir()));
    assert_eq!(made[0].read("file").await.unwrap(), b"held");
}

/// A copy is of one directory: another's of the same id is another copy. One is never made in what
/// it is a copy of.
#[tokio::test(flavor = "multi_thread")]
async fn a_copy_is_of_one_directory_and_never_within_it() {
    let here = here().await;
    let other = here.at("other");
    fs::create_dir(&other).unwrap();
    let other = here.home.envs.local(&other).await.unwrap();

    let copy = here.env.temp_clone("id", "me").await.unwrap();
    let another = other.temp_clone("id", "you").await.unwrap();
    assert_ne!(copy.workdir(), another.workdir());

    let whole = here.home.places.state.parent().unwrap().parent().unwrap();
    let whole = here.home.envs.local(whole).await.unwrap();
    let why = whole.temp_clone("id", "me").await.err().unwrap();
    assert_eq!(why.kind, "EnvError");
    assert!(why.message.contains("would be made inside it"), "{why}");
}

/// Holds a lock as `flock` does, which a Mac has not.
const HOLDS: &str = "import fcntl, sys, time
held = open(sys.argv[1], 'a')
fcntl.flock(held, fcntl.LOCK_EX)
print('held', flush=True)
time.sleep(60)";

/// A copy is one holder's: against another of this process, and against another process, until
/// what took it is closed.
#[tokio::test(flavor = "multi_thread")]
async fn a_copy_is_held_against_every_other_holder() {
    let here = here().await;
    let copy = here.env.temp_clone("id", "me").await.unwrap();
    copy.write("mine", b"x").await.unwrap();
    let again = here.home.envs.local(&here.home.work()).await.unwrap();

    let why = again.temp_clone("id", "other").await.err().unwrap();
    assert_eq!(why.kind, "TempCloneBusy");
    here.env.close().await;
    let resumed = again.temp_clone("id", "other").await.unwrap();
    assert_eq!(resumed.read("mine").await.unwrap(), b"x");
    again.close().await;

    let lock = format!("{}.lock", copy.workdir());
    let mut other = std::process::Command::new("python3")
        .args(["-c", HOLDS, &lock])
        .stdout(std::process::Stdio::piped())
        .spawn()
        .unwrap();
    std::io::Read::read_exact(other.stdout.as_mut().unwrap(), &mut [0; 5]).unwrap();
    let third = here.home.envs.local(&here.home.work()).await.unwrap();
    let why = third.temp_clone("id", "me").await.err().unwrap();
    assert_eq!(why.kind, "TempCloneBusy");
    third.destroy_temp_clone("id").await.unwrap();
    assert!(
        Path::new(copy.workdir()).is_dir(),
        "another process holds it"
    );
    other.kill().unwrap();
    other.wait().unwrap();
    third.destroy_temp_clone("id").await.unwrap();
    assert!(!Path::new(copy.workdir()).exists());
    assert!(!Path::new(&lock).exists());
}

/// A file is another's to read whole at any moment, the old one or the new.
#[tokio::test(flavor = "multi_thread")]
async fn a_file_is_replaced_at_once() {
    let here = here().await;
    let (old, new) = (vec![b'a'; 1 << 20], vec![b'b'; 1 << 20]);
    here.env.write("file", &old).await.unwrap();
    let (at, over) = (here.at("file"), Arc::new(AtomicBool::new(false)));
    let (done, was) = (over.clone(), old.clone());

    let reads = std::thread::spawn(move || {
        while !done.load(Ordering::SeqCst) {
            let held = fs::read(&at).unwrap();
            assert_eq!(held.len(), was.len());
            assert!(held.iter().all(|one| *one == held[0]), "half of each");
        }
    });
    for _ in 0..40 {
        here.env.write("file", &new).await.unwrap();
        here.env.write("file", &old).await.unwrap();
    }
    over.store(true, Ordering::SeqCst);
    reads.join().unwrap();

    let names: Vec<_> = fs::read_dir(here.home.work()).unwrap().collect();
    assert_eq!(names.len(), 1, "nothing of a write is left");
}

/// A private file's next contents are never anyone else's to read, on the way there either.
#[tokio::test(flavor = "multi_thread")]
async fn a_private_file_is_replaced_by_one_as_private() {
    let here = here().await;
    let work = here.home.work();
    fs::write(here.at("key"), "old").unwrap();
    fs::set_permissions(here.at("key"), fs::Permissions::from_mode(0o600)).unwrap();
    let over = Arc::new(AtomicBool::new(false));
    let done = over.clone();

    let looks = std::thread::spawn(move || {
        while !done.load(Ordering::SeqCst) {
            for one in fs::read_dir(&work).unwrap().flatten() {
                if let Ok(there) = one.metadata() {
                    let mode = there.permissions().mode() & 0o777;
                    assert_eq!(mode, 0o600, "{}", one.path().display());
                }
            }
        }
    });
    let whole = here.at("key");
    for _ in 0..200 {
        here.env.write("key", &[b'x'; 1 << 16]).await.unwrap();
        let whole = whole.to_str().unwrap();
        here.env.write(whole, &[b'y'; 1 << 16]).await.unwrap();
    }
    over.store(true, Ordering::SeqCst);
    looks.join().unwrap();
}

/// Something of a workspace, or beside it: `None` is a link.
#[derive(Debug, Clone)]
struct Thing {
    at: Vec<&'static str>,
    leads: Option<String>,
}

fn part() -> impl Strategy<Value = &'static str> {
    prop::sample::select(vec!["a", "b", "c"])
}

fn walked() -> impl Strategy<Value = Vec<&'static str>> {
    let one = prop_oneof![4 => part(), 1 => Just(".."), 1 => Just("."), 1 => Just("out"), 1 => Just("work")];
    prop::collection::vec(one, 1..6)
}

fn thing() -> impl Strategy<Value = Thing> {
    let at = prop::collection::vec(part(), 1..4);
    let to = (walked(), any::<bool>()).prop_map(|(to, whole)| {
        let to = to.join("/");
        if whole { format!("$B/{to}") } else { to }
    });
    (at, prop::option::of(to)).prop_map(|(at, leads)| Thing { at, leads })
}

fn plants(base: &Path, under: &str, things: &[Thing]) {
    let root = base.join(under);
    fs::create_dir_all(&root).unwrap();
    for one in things {
        let mut at = root.clone();
        let (last, above) = one.at.split_last().unwrap();
        for part in above {
            at.push(part);
            if at.symlink_metadata().is_err() {
                fs::create_dir(&at).unwrap();
            }
            if !at.symlink_metadata().unwrap().is_dir() {
                break;
            }
        }
        if !at.symlink_metadata().unwrap().is_dir() {
            continue;
        }
        at.push(last);
        if at.symlink_metadata().is_ok() {
            continue;
        }
        match &one.leads {
            Some(to) => symlink(to.replace("$B", base.to_str().unwrap()), at).unwrap(),
            None => fs::write(at, under).unwrap(),
        }
    }
}

/// Every path under a directory, and what each holds.
fn held(at: &Path) -> Vec<(PathBuf, String)> {
    let within = walkdir::WalkDir::new(at).sort_by_file_name().into_iter();
    let within = within.map(|one| one.unwrap().into_path());
    within
        .map(|one| {
            let there = one.symlink_metadata().unwrap();
            let held = match () {
                () if there.is_symlink() => format!("{:?}", fs::read_link(&one).unwrap()),
                () if there.is_dir() => String::new(),
                () => fs::read_to_string(&one).unwrap(),
            };
            (one, held)
        })
        .collect()
}

/// REQ-FLOW-019 and the `env.read` and `env.write` of `protocol/flow/openrpc.json`: whatever links
/// there are, a relative path reads and writes nothing outside the workspace, and one that stays
/// in it is answered.
#[test]
fn no_link_leads_a_relative_path_out_of_the_workspace() {
    let runtime = tokio::runtime::Runtime::new().unwrap();
    let home = Home::new("");
    let base = home.work();
    let trees = (
        prop::collection::vec(thing(), 0..10),
        prop::collection::vec(thing(), 0..4),
        prop::collection::vec(walked(), 1..6),
    );
    proptest!(ProptestConfig::with_cases(600), |((within, beside, paths) in trees)| {
        let _ = fs::remove_dir_all(&base);
        plants(&base, "work", &within);
        plants(&base, "out", &beside);
        let outside = held(&base.join("out"));
        let work = base.join("work");
        runtime.block_on(async {
            let env = home.envs.local(&work).await.unwrap();
            for path in &paths {
                let path = path.join("/");
                let leads = fs::canonicalize(work.join(&path));
                let read = env.read(&path).await;
                if let Ok(read) = &read {
                    prop_assert_eq!(read.as_slice(), b"work", "{}", path);
                }
                // A path that never leaves is one whose links, and the `..` after them, all stay:
                // of those without any `..`, one that ends within.
                let plain = |said: &str| !said.contains("..") && !said.contains("$B");
                let stays = plain(&path)
                    && within.iter().all(|one| one.leads.as_deref().is_none_or(plain));
                if stays && leads.is_ok_and(|one| one.is_file()) {
                    prop_assert!(read.is_ok(), "{}: {:?}", path, read);
                }
                let _ = env.write(&path, b"work").await;
                prop_assert_eq!(&held(&base.join("out")), &outside, "{}", path);
            }
            Ok(())
        })?;
        prop_assert_eq!(fs::read_dir(&base).unwrap().count(), 2);
    });
}

/// Has two names of a directory trade what they are of, at once.
fn swap(one: &Path, other: &Path) -> nix::Result<()> {
    use std::os::unix::ffi::OsStrExt;
    let named = |at: &Path| std::ffi::CString::new(at.as_os_str().as_bytes()).unwrap();
    let (one, other) = (named(one), named(other));
    let (one, other) = (one.as_ptr(), other.as_ptr());
    // SAFETY: a plain system call, which musl has no function for, on two paths that end where
    // they should.
    #[cfg(target_os = "linux")]
    let done = unsafe {
        let (here, how) = (libc::AT_FDCWD, libc::RENAME_EXCHANGE);
        libc::syscall(libc::SYS_renameat2, here, one, here, other, how)
    };
    // SAFETY: the same.
    #[cfg(target_os = "macos")]
    let done = unsafe { libc::renamex_np(one, other, libc::RENAME_SWAP) };
    nix::errno::Errno::result(done).map(drop)
}

/// The same, while a directory on the way is one moment a link that leads out.
#[tokio::test(flavor = "multi_thread")]
async fn a_directory_that_becomes_a_link_leads_nowhere() {
    let here = here().await;
    let outside = here.home.work().with_file_name("outside");
    fs::create_dir(&outside).unwrap();
    fs::write(outside.join("file"), "secret").unwrap();
    let (dir, link) = (here.at("dir"), here.at("link"));
    fs::create_dir(&dir).unwrap();
    fs::write(dir.join("file"), "mine").unwrap();
    symlink(&outside, &link).unwrap();
    let over = Arc::new(AtomicBool::new(false));
    let done = over.clone();

    let swaps = std::thread::spawn(move || {
        while !done.load(Ordering::SeqCst) {
            swap(&dir, &link).unwrap();
        }
    });
    let mut read = 0;
    for _ in 0..3000 {
        if let Ok(held) = here.env.read("dir/file").await {
            assert_eq!(held, b"mine");
            read += 1;
        }
        let _ = here.env.write("dir/file", b"mine").await;
    }
    over.store(true, Ordering::SeqCst);
    swaps.join().unwrap();

    assert!((1..3000).contains(&read), "{read} reads met the directory");
    assert_eq!(fs::read(outside.join("file")).unwrap(), b"secret");
    assert_eq!(fs::read_dir(&outside).unwrap().count(), 1);
}

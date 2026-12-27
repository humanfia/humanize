//! A program killed while it starts others as fast as it can, each of which writes and runs on.

use std::path::Path;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

#[cfg(target_os = "linux")]
use super::HERE;
use super::{ASKED, Descent, Here, Machine, Process};

/// How often each kind is killed.
const TIMES: u64 = 5;

/// The machine this runs on, where time goes by this much slower: how long it may all take is for
/// `scripted` to say, and other tests may have the machine meanwhile.
struct Unhurried<'a>(&'a Here, Instant);

impl Machine for Unhurried<'_> {
    fn processes(&self) -> Option<Vec<Process>> {
        self.0.processes()
    }

    fn says(&self, pid: i32, text: &str) -> bool {
        self.0.says(pid, text)
    }

    fn sends(&self, one: &Process, signal: i32) -> bool {
        self.0.sends(one, signal)
    }

    fn rests(&self, long: Duration) {
        self.0.rests(long);
    }

    fn now(&self) -> Instant {
        self.1 + self.1.elapsed() / 20
    }
}

/// A shell that starts one after another, as a hook may.
const SHELL: &str = "n=0; while [ $n -lt 150 ]; do
  /bin/sh -c 'while :; do echo x >>\"$0/said\"; sleep 0.03; done' \"$0\" & n=$((n + 1)); done; wait";

/// What each kind in Python has: a process that writes and runs on, and an end to how many.
const WRITES: &str = "import os, signal, subprocess, sys, threading, time
def writes():
    while True:
        with open(sys.argv[1] + '/said', 'a') as said:
            said.write('x')
        time.sleep(0.03)
";

/// One that is copied, and does the same as its parent, which runs on.
const CHAIN: &str = "for n in range(40):
    if os.fork():
        writes()
writes()";

/// Threads that each start one after another, waiting for each to have become its program.
const THREADS: &str =
    "runs = ['/bin/sh', '-c', 'while :; do echo x >>\"$0/said\"; sleep 0.03; done', sys.argv[1]]
def starts():
    held = [subprocess.Popen(runs) for _ in range(40)]
    writes()
for n in range(4):
    threading.Thread(target=starts).start()";

/// Some that a person stopped, and one that starts others beside them.
const STOPPED: &str = "for n in range(150):
    if not os.fork():
        if n % 2:
            os.kill(os.getpid(), signal.SIGSTOP)
        writes()
writes()";

/// One that left the group it was started in, as `timeout` does.
const APART: &str = "os.setpgid(0, 0)
for n in range(150):
    if not os.fork():
        writes()
writes()";

/// One whose first thread has ended, which has it look as if it had ended itself.
#[cfg(target_os = "linux")]
const HEADLESS: &str = "import ctypes, os
def starts():
    for n in range(150):
        if not os.fork():
            writes()
    writes()
threading.Thread(target=starts).start()
ctypes.CDLL(None).syscall({'x86_64': 60}.get(os.uname().machine, 93), 0)";

/// The processes that name a directory, by what the system says of each: one that has ended names
/// nothing.
fn there(at: &Path) -> Vec<i32> {
    let said = Command::new("ps").args(["-axo", "pid,args"]).output();
    let said = String::from_utf8_lossy(&said.unwrap().stdout).into_owned();
    let at = at.to_str().unwrap();
    let its = said.lines().filter(|one| one.contains(at));
    its.filter_map(|one| one.split_whitespace().next()?.parse().ok())
        .collect()
}

fn is_left_by(on: &Here, kind: &str, runs: &[&str], round: u64) -> Option<String> {
    let home = tempfile::tempdir().unwrap();
    let said = home.path().join("said");
    let mut root = Command::new(runs[0]);
    root.args(&runs[1..]).arg(home.path()).stdin(Stdio::null());
    let mut root = root.spawn().unwrap();
    let since = Instant::now();
    while !said.exists() {
        assert!(since.elapsed().as_secs() < 30, "{kind} starts none");
        std::thread::yield_now();
    }
    // Somewhere else in what it does each time.
    std::thread::sleep(Duration::from_micros(round * 1997 % 20_000));
    // SAFETY: plain system calls.
    let own = unsafe { (libc::getpid(), libc::getpgid(0)) };
    let on = Unhurried(on, Instant::now());
    Descent::new(&on, own, root.id().cast_signed(), None).ends();
    let written = || std::fs::metadata(&said).unwrap().len();
    let (left, before) = (there(home.path()), written());
    std::thread::sleep(Duration::from_millis(100));
    let later = written();
    for one in there(home.path()) {
        // SAFETY: a plain system call on what was started here.
        unsafe { libc::kill(one, libc::SIGKILL) };
    }
    // By its number, as `ps` may name it no more.
    let _ = root.kill();
    let _ = root.wait();
    let is_left = !left.is_empty() || later != before;
    is_left.then(|| {
        format!(
            "{kind}, {round}: {} left, {} written",
            left.len(),
            later - before
        )
    })
}

/// Every way there is to ask for the processes does.
fn leaves_none(kind: &str, runs: &[&str]) {
    #[cfg(target_os = "linux")]
    leaves_none_by(("listed", &HERE), kind, runs);
    leaves_none_by(("asked", &ASKED), kind, runs);
}

fn leaves_none_by((way, on): (&str, &Here), kind: &str, runs: &[&str]) {
    let left = (0..TIMES).filter_map(|round| is_left_by(on, kind, runs, round));
    let left: Vec<String> = left.collect();
    let many = left.len();
    assert!(many == 0, "{way}: {many} of {TIMES}: {}", left.join("; "));
}

/// REQ-DAEMON-050 (A hook that starts one program after another): nothing is left of one killed as
/// it starts others, and nothing is written any more, whatever starts them.
#[test]
fn a_shell_that_goes_on_starting_others_leaves_none() {
    leaves_none("a shell", &["/bin/sh", "-c", SHELL]);
}

#[test]
fn a_chain_of_copies_leaves_none() {
    leaves_none("a chain", &["python3", "-c", &format!("{WRITES}{CHAIN}")]);
}

#[test]
fn threads_that_go_on_starting_others_leave_none() {
    leaves_none("threads", &["python3", "-c", &format!("{WRITES}{THREADS}")]);
}

#[test]
fn what_a_person_stopped_is_left_no_more_than_the_rest() {
    leaves_none("stopped", &["python3", "-c", &format!("{WRITES}{STOPPED}")]);
}

#[test]
fn one_in_a_group_of_its_own_leaves_none() {
    leaves_none("apart", &["python3", "-c", &format!("{WRITES}{APART}")]);
}

#[cfg(target_os = "linux")]
#[test]
fn one_whose_first_thread_has_ended_leaves_none() {
    // Not the other way, which takes such a one to have ended on Linux, where only tests use it.
    let runs = ["python3", "-c", &format!("{WRITES}{HEADLESS}")];
    leaves_none_by(("listed", &HERE), "headless", &runs);
}

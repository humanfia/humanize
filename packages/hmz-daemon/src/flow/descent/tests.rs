use std::process::{Child, Command, Stdio};

#[cfg(target_os = "linux")]
use super::HERE;
use super::{ASKED, Here, Machine, Process, State};

const WAYS: &[Here] = &[
    #[cfg(target_os = "linux")]
    HERE,
    ASKED,
];

#[test]
#[ignore = "what the next one starts, as a Mac tells the environment of no program of its own"]
fn waits_to_be_ended() {
    let _ = std::io::stdin().read_line(&mut String::new());
}

/// Every way there is to ask says the same of a process, and nothing of one that has ended; and
/// signals it, and no other that has its number.
#[test]
fn a_process_is_said_alike_however_it_is_asked_of() {
    let starts = || -> Child {
        let mut one = Command::new(std::env::current_exe().unwrap());
        one.args([
            "--ignored",
            "--exact",
            "flow::descent::tests::waits_to_be_ended",
        ]);
        one.env("SAID_OF_IT", "a word of its own");
        one.stdin(Stdio::piped()).stdout(Stdio::null());
        one.spawn().unwrap()
    };
    let mut one = starts();
    let pid = i32::try_from(one.id()).unwrap();
    let of = |way: &Here| {
        let all = way.processes().unwrap();
        all.into_iter().find(|one| one.pid == pid)
    };
    // SAFETY: plain system calls.
    let (parent, group) = unsafe { (libc::getpid(), libc::getpgid(0)) };
    for way in WAYS {
        let said = of(way).unwrap();
        assert_eq!((said.parent, said.group), (parent, group));
    }
    let began = std::time::Instant::now();
    // It is this program still until it has become the other one.
    let said = "SAID_OF_IT=a word of its own";
    for way in WAYS {
        while !way.says(pid, said) {
            assert!(began.elapsed().as_secs() < 30, "it says its own");
            std::thread::yield_now();
        }
    }
    for way in WAYS {
        let is = |state| of(way).unwrap().state == state;
        let its = of(way).unwrap();
        // Another, by when it started or by its group.
        let other = Process {
            started: its.started + 1,
            group: its.group + 1,
            ..its
        };
        assert!(way.sends(&other, libc::SIGKILL) && way.sends(&its, libc::SIGSTOP));
        while !is(State::Stopped) {
            assert!(began.elapsed().as_secs() < 30, "it is stopped");
            std::thread::yield_now();
        }
        way.sends(&its, libc::SIGCONT);
        while is(State::Stopped) {
            assert!(began.elapsed().as_secs() < 30, "it goes on");
            std::thread::yield_now();
        }
    }
    one.kill().unwrap();
    // Until it is waited for, a process that has ended is there still.
    for way in WAYS {
        while of(way).is_some() {
            assert!(began.elapsed().as_secs() < 30, "it has ended");
            std::thread::yield_now();
        }
    }
    one.wait().unwrap();
}

/// A program of two threads, the second of which waits for a process it starts until that is
/// another program, which it never is. The first ends at once where it is told to.
#[cfg(target_os = "linux")]
const WAITS: &str = "import ctypes, os, signal, sys, threading, time
clone, leaves = {'x86_64': (56, 60)}.get(os.uname().machine, (220, 93))
system = ctypes.CDLL(None).syscall
def starts():
    until_it_is_a_program = 0x4000
    system(clone, until_it_is_a_program | signal.SIGCHLD, 0, 0, 0, 0)
    time.sleep(60)
threading.Thread(target=starts).start()
if sys.argv[1] == 'leaves':
    system(leaves, 0)
time.sleep(60)";

/// A program that is ended with what it started, also where a test fails.
struct Ending(Child);

impl Drop for Ending {
    fn drop(&mut self) {
        super::kills(self.0.id().cast_signed(), None);
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

/// REQ-DAEMON-050: one is stopped only once each of its threads is, whatever is said of the first,
/// as another may be starting a process still.
#[cfg(target_os = "linux")]
#[test]
fn one_is_stopped_once_all_its_threads_are() {
    for first in ["stays", "leaves"] {
        let mut one = Command::new("python3");
        one.args(["-c", WAITS, first]).stdin(Stdio::null());
        let one = Ending(one.spawn().unwrap());
        let pid = one.0.id().cast_signed();
        let of = |is: &dyn Fn(&Process) -> bool| {
            let all = HERE.processes().unwrap();
            all.into_iter().find(|one| is(one))
        };
        let its = || of(&|one| one.pid == pid).unwrap();
        let started = || of(&|one| one.parent == pid);
        let its_first = || {
            let stat = std::fs::read_to_string(format!("/proc/{pid}/stat")).unwrap();
            stat.rsplit_once(") ").unwrap().1.chars().next().unwrap()
        };
        let began = std::time::Instant::now();
        let waits_until = |what: &str, is: &dyn Fn() -> bool| {
            while !is() {
                let is_late = began.elapsed().as_secs() > 30;
                assert!(!is_late, "{first}: {what}: {:?}", its());
                std::thread::yield_now();
            }
        };
        waits_until("it starts one", &|| started().is_some());
        assert!(HERE.sends(&its(), libc::SIGSTOP));
        let ended = if first == "leaves" { 'Z' } else { 'T' };
        waits_until("its first thread is still", &|| its_first() == ended);
        waits_until("the other waits", &|| its().state == State::Waits);
        assert!(HERE.sends(&started().unwrap(), libc::SIGKILL));
        waits_until("both are still", &|| its().state == State::Stopped);
        assert!(HERE.sends(&its(), libc::SIGCONT));
        waits_until("they go on", &|| its().state == State::Goes);
    }
}

/// The machine this runs on, where no time goes by: nothing ends for having had its time.
struct Timeless<'a>(&'a Here, std::time::Instant);

impl Machine for Timeless<'_> {
    fn processes(&self) -> Option<Vec<Process>> {
        assert!(self.1.elapsed().as_secs() < 30, "it is held up");
        self.0.processes()
    }

    fn says(&self, pid: i32, text: &str) -> bool {
        self.0.says(pid, text)
    }

    fn sends(&self, one: &Process, signal: i32) -> bool {
        self.0.sends(one, signal)
    }

    fn rests(&self, long: std::time::Duration) {
        self.0.rests(long);
    }

    fn now(&self) -> std::time::Instant {
        self.1
    }
}

/// REQ-DAEMON-050: a program that was killed is there until it is waited for, which is after this,
/// and it is taken to have ended all the same: nobody is kept for as long as it might take.
#[test]
fn one_that_is_not_waited_for_yet_holds_nothing_up() {
    // SAFETY: plain system calls.
    let own = unsafe { (libc::getpid(), libc::getpgid(0)) };
    for way in WAYS {
        for runs in ["exec sleep 60", "sleep 60 & sleep 60 & wait"] {
            let mut one = Command::new("/bin/sh");
            one.args(["-c", runs]).stdin(Stdio::null());
            let mut one = one.spawn().unwrap();
            let on = Timeless(way, std::time::Instant::now());
            super::Descent::new(&on, own, one.id().cast_signed(), None).ends();
            one.wait().unwrap();
        }
    }
}

/// REQ-DAEMON-050: a Mac says that a process is stopped while it is still starting another. It is
/// taken to be only once no other comes of it.
#[cfg(target_vendor = "apple")]
#[test]
fn one_starts_no_other_once_it_is_stopped_on_a_mac() {
    // None of them stays for long, whatever becomes of this test.
    const STARTS: &str = "import os, time
for n in range(100):
    if not os.fork():
        break
time.sleep(10)";
    for round in 0..12 {
        let mut one = Command::new("python3");
        one.args(["-c", STARTS]).stdin(Stdio::null());
        let one = Ending(one.spawn().unwrap());
        let pid = one.0.id().cast_signed();
        let started = || {
            let mut all = [0_i32; 512];
            let size = size_of_val(&all).try_into().unwrap();
            // SAFETY: a system call that fills no more than that size of what is lent to it here.
            unsafe { libc::proc_listchildpids(pid, all.as_mut_ptr().cast(), size) };
            all.iter().filter(|one| **one > 0).count()
        };
        let began = std::time::Instant::now();
        let waits_until = |what: &str, is: &dyn Fn() -> bool| {
            while !is() {
                assert!(began.elapsed().as_secs() < 30, "{round}: {what}");
                std::thread::yield_now();
            }
        };
        waits_until("it starts some", &|| started() > 0);
        // Somewhere else in starting one each time.
        std::thread::sleep(std::time::Duration::from_micros(round * 997 % 5000));
        assert!(super::tells(pid, libc::SIGSTOP));
        waits_until("it is stopped", &|| {
            super::asked::of_all(pid) == State::Stopped
        });
        let there = started();
        std::thread::sleep(std::time::Duration::from_millis(20));
        assert_eq!(started(), there, "{round}: it went on to start another");
    }
}

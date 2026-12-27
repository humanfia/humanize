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

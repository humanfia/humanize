//! Processes that run, told by what they were given.
#![cfg(target_os = "linux")]

use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

use super::*;

/// A program with this value that does this, once it has begun, and ends as this does.
struct Ran(Child);

impl Ran {
    fn new(mark: &str, does: &str) -> Self {
        let mut shell = Command::new("/bin/sh");
        shell.args(["-c", &format!("{does}; echo; exec sleep 60")]);
        shell.env(super::super::MARK, mark).stdout(Stdio::piped());
        let mut shell = shell.spawn().unwrap();
        let mut said = [0];
        std::io::Read::read_exact(shell.stdout.as_mut().unwrap(), &mut said).unwrap();
        Self(shell)
    }

    fn pid(&self) -> i32 {
        self.0.id() as i32
    }
}

impl Drop for Ran {
    fn drop(&mut self) {
        let mut tree = Tree::new(self.pid(), "none");
        for (one, _) in tree.looks() {
            tree.sends(&one, libc::SIGKILL);
        }
        let _ = self.0.wait();
    }
}

fn value() -> String {
    let half = || hex::encode(uuid::Uuid::new_v4().as_bytes());
    format!("{}{}:/run/s", half(), half())
}

fn learnt(ran: &Ran, marks: &Marks) -> Tree {
    let mut tree = Tree::new(ran.pid(), "none");
    assert!(tree.learns(marks));
    tree
}

fn holds(tree: &mut Tree, count: usize) {
    let since = Instant::now();
    while tree.looks().len() != count {
        assert!(
            since.elapsed() < Duration::from_secs(20),
            "not {count} of it"
        );
    }
}

/// REQ-HRNDRV-058: one with callbacks is told by the value the controller gave it, and so is
/// each program it left behind.
#[test]
fn req_hrndrv_058_what_one_with_callbacks_left_behind_is_told_and_ended() {
    let marks = Marks::default();
    let mut ran = Ran::new(&value(), "(setsid sleep 60 &)");
    let mut tree = learnt(&ran, &marks);
    assert_eq!(lock(&marks).len(), 1);
    holds(&mut tree, 2);
    ran.0.kill().unwrap();
    ran.0.wait().unwrap();
    holds(&mut tree, 1);
    let given = lock(&marks).clone();
    while swept("none", &given) > 0 {}
    holds(&mut tree, 0);
}

/// REQ-DAEMON-104: a process that another program, or a user, starts with a copy of the value
/// is that one's, and is neither told to be of the first nor ended with it.
#[test]
fn req_daemon_104_a_copy_of_the_value_does_not_make_a_process_of_another_its_own() {
    let marks = Marks::default();
    let own = value();
    let first = Ran::new(&own, ":");
    let mut tree = learnt(&first, &marks);
    let copies = format!("HMZ_CALLBACK={own} sleep 60 & :");
    // Of another turn, and of nobody's.
    let others = [Ran::new(&value(), &copies), Ran::new("", &copies)];
    std::thread::sleep(Duration::from_millis(50));
    assert_eq!(tree.looks().len(), 1);
    let given = lock(&marks).clone();
    // It alone is ended.
    assert_eq!(swept("none", &given), 1);
    for one in &others {
        let mut of = Tree::new(one.pid(), "none");
        holds(&mut of, 2);
    }
}

/// REQ-DAEMON-104: a program that says it has the value of another that runs is not believed.
#[test]
fn req_daemon_104_a_program_that_says_the_value_of_another_has_none() {
    let own = value();
    let first = Ran::new(&own, ":");
    std::thread::sleep(Duration::from_millis(50));
    let liar = Ran::new(&own, ":");
    for marks in [Marks::default(), Marks::default()] {
        let mut tree = learnt(&liar, &marks);
        assert_eq!(lock(&marks).len(), 0);
        assert_eq!(tree.looks().len(), 1);
    }
    drop(first);
}

/// A value that is no callback's, or empty, is of nobody: all that has one would be ended.
#[test]
fn what_the_controller_does_not_give_tells_nothing() {
    for odd in ["", ":/s", "abc:/run/s", "none"] {
        let marks = Marks::default();
        let ran = Ran::new(odd, ":");
        let mut tree = Tree::new(ran.pid(), "own");
        assert!(!tree.learns(&marks), "{odd}");
        assert_eq!(lock(&marks).len(), 0);
    }
}
